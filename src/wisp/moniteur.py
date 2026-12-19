"""Moniteur continu : détection de nouveautés sur un site.

Scrape un site en boucle, compare avec la passe précédente, et signale
les nouvelles entrées (annonces, produits, offres).

Usage type — Vinted, nouvelles annonces toutes les 30 secondes :

    moniteur = Moniteur(
        nom="vinted-robes",
        url="https://www.vinted.fr/catalog?search_text=robe&order=newest_first",
        extracteur=extraire_ids_vinted,
        proxy="socks5://192.168.1.51:1080",
        waf="cloudflare",
        intervalle_s=30,
    )
    async for nouveautes in moniteur.boucle():
        print(f"{len(nouveautes)} nouvelles annonces !")
        for n in nouveautes:
            traiter(n)

Le module ne dépend PAS du navigateur (patchright) : il utilise MoteurRapide (curl_cffi)
avec rotation d'empreintes TLS et le proxy SOCKS5 avec TCP spoofing.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import time
from collections import OrderedDict
from dataclasses import dataclass, field
from typing import Any, AsyncIterator, Callable

from .masse import _proxy_avec_famille, moteur_rapide_depuis_empreinte
from .profils.empreintes_tls import EmpreinteTLS, PoolEmpreintes

log = logging.getLogger(__name__)


@dataclass
class Nouveaute:
    """Une entrée détectée comme nouvelle."""

    id: str
    url: str | None = None
    donnees: dict[str, Any] = field(default_factory=dict)
    detecte_a: float = field(default_factory=time.time)


@dataclass
class StatsMoniteur:
    """Statistiques du moniteur."""

    debut: float = field(default_factory=time.time)
    passes: int = 0
    pages_ok: int = 0
    pages_err: int = 0
    nouveautes_total: int = 0
    derniere_passe: float = 0.0

    @property
    def duree_s(self) -> float:
        return time.time() - self.debut

    def rapport(self) -> dict[str, Any]:
        return {
            "duree_s": round(self.duree_s, 1),
            "passes": self.passes,
            "pages": {"ok": self.pages_ok, "err": self.pages_err},
            "nouveautes": self.nouveautes_total,
        }


Extracteur = Callable[[str], list[dict[str, Any]]]
"""Fonction qui extrait une liste d'entrées depuis le HTML d'une page.

Chaque entrée doit avoir au minimum une clé ``"id"`` (str unique).
Clés optionnelles : ``"url"``, ``"titre"``, ``"prix"``, etc.
"""


class Moniteur:
    """Surveille un site et détecte les nouveautés."""

    def __init__(
        self,
        nom: str,
        url: str | list[str],
        extracteur: Extracteur,
        *,
        hote: str | None = None,
        proxy: str | None = None,
        waf: str | None = None,
        intervalle_s: float = 30.0,
        max_connus: int = 10_000,
        impersonate: str = "safari",
        rotation_empreintes: bool = True,
    ) -> None:
        self.nom = nom
        self.urls = [url] if isinstance(url, str) else list(url)
        self.extracteur = extracteur
        self.proxy = proxy
        self.waf = waf
        self.intervalle_s = intervalle_s
        self.impersonate = impersonate
        self.rotation = rotation_empreintes
        self.stats = StatsMoniteur()

        # Hôte extrait de la première URL
        if hote:
            self._hote = hote
        else:
            from urllib.parse import urlparse
            self._hote = urlparse(self.urls[0]).hostname or ""

        # Pool d'empreintes
        if waf == "datadome":
            self._pool = PoolEmpreintes.pour_datadome()
        elif waf == "cloudflare":
            self._pool = PoolEmpreintes.pour_cloudflare()
        else:
            self._pool = PoolEmpreintes()

        # Cache des IDs connus (OrderedDict pour LRU)
        self._connus: OrderedDict[str, float] = OrderedDict()
        self._max_connus = max_connus

    def _tirer_empreinte(self) -> EmpreinteTLS:
        if self.rotation:
            return self._pool.tirer()
        # Sans rotation, utiliser l'impersonate fixe
        for e in self._pool._catalogue:
            if e.impersonate == self.impersonate:
                return e
        return self._pool.tirer()

    async def _scraper_page(self, url: str, empreinte: EmpreinteTLS) -> str | None:
        """Scrape une page via curl_cffi + proxy."""
        from urllib.parse import urljoin, urlsplit

        try:
            moteur = moteur_rapide_depuis_empreinte(
                empreinte,
                (self._hote,),
                proxy=self.proxy,
                timeout=15.0,
            )
            url_courante = url
            reponse = await asyncio.to_thread(
                moteur.session.get, url_courante, timeout=15, allow_redirects=False,
            )
            nb_redirects = 0
            while reponse.status_code in (301, 302, 303, 307, 308) and nb_redirects < 5:
                location = reponse.headers.get("location", "")
                if not location:
                    break
                destination = urljoin(url_courante, location)
                parts = urlsplit(destination)
                if parts.scheme not in ("http", "https"):
                    log.warning("[%s] redirect protocole interdit : %s", self.nom, parts.scheme)
                    break
                if not parts.hostname or parts.hostname != self._hote:
                    log.warning(
                        "[%s] redirect cross-host bloqué : %s → %s",
                        self.nom, self._hote, parts.hostname,
                    )
                    break
                url_courante = destination
                reponse = await asyncio.to_thread(
                    moteur.session.get, url_courante, timeout=15, allow_redirects=False,
                )
                nb_redirects += 1
            moteur.fermer()

            if reponse.status_code == 200:
                self.stats.pages_ok += 1
                return reponse.text
            else:
                self.stats.pages_err += 1
                log.debug(
                    "[%s] %s → %d (%do)",
                    self.nom, url, reponse.status_code, len(reponse.text),
                )
                return None
        except Exception as e:
            self.stats.pages_err += 1
            log.debug("[%s] erreur sur %s : %s", self.nom, url, e)
            return None

    def _detecter_nouveautes(self, entrees: list[dict[str, Any]]) -> list[Nouveaute]:
        """Compare avec le cache et retourne les nouvelles entrées."""
        nouvelles = []
        maintenant = time.time()

        for entree in entrees:
            id_entree = str(entree.get("id", ""))
            if not id_entree:
                continue

            if id_entree not in self._connus:
                nouvelles.append(Nouveaute(
                    id=id_entree,
                    url=entree.get("url"),
                    donnees=entree,
                    detecte_a=maintenant,
                ))

            # Mettre à jour le cache (LRU)
            self._connus[id_entree] = maintenant
            self._connus.move_to_end(id_entree)

        # Élaguer le cache si trop grand
        while len(self._connus) > self._max_connus:
            self._connus.popitem(last=False)

        return nouvelles

    async def passe(self) -> list[Nouveaute]:
        """Exécute une passe de monitoring (scrape toutes les URLs, détecte les nouveautés)."""
        empreinte = self._tirer_empreinte()
        toutes_entrees: list[dict[str, Any]] = []

        for url in self.urls:
            html = await self._scraper_page(url, empreinte)
            if html:
                try:
                    entrees = self.extracteur(html)
                    toutes_entrees.extend(entrees)
                except Exception as e:
                    log.warning("[%s] erreur extracteur : %s", self.nom, e)

        self.stats.passes += 1
        self.stats.derniere_passe = time.time()

        nouvelles = self._detecter_nouveautes(toutes_entrees)

        if nouvelles:
            self.stats.nouveautes_total += len(nouvelles)
            log.info(
                "[%s] passe %d : %d entrées, %d nouvelles (total connu: %d)",
                self.nom, self.stats.passes, len(toutes_entrees),
                len(nouvelles), len(self._connus),
            )
        else:
            log.debug(
                "[%s] passe %d : %d entrées, rien de nouveau",
                self.nom, self.stats.passes, len(toutes_entrees),
            )

        return nouvelles

    async def boucle(self, *, max_passes: int | None = None) -> AsyncIterator[list[Nouveaute]]:
        """Boucle infinie de monitoring.

        Yield uniquement quand il y a des nouveautés (pas de yield vide).
        """
        passe_num = 0
        log.info(
            "[%s] démarrage monitoring : %d URLs, intervalle %ds, proxy=%s",
            self.nom, len(self.urls), self.intervalle_s,
            "oui" if self.proxy else "non",
        )

        while True:
            if max_passes and passe_num >= max_passes:
                break

            nouvelles = await self.passe()
            passe_num += 1

            if nouvelles:
                yield nouvelles

            # Attendre l'intervalle
            await asyncio.sleep(self.intervalle_s)

    def rapport(self) -> dict[str, Any]:
        return {
            "nom": self.nom,
            "urls": self.urls,
            "connus": len(self._connus),
            "stats": self.stats.rapport(),
            "pool": {"disponibles": self._pool.disponibles, "total": self._pool.taille},
        }


# ── Extracteurs intégrés ──────────────────────────────────────────────


def extraire_ids_generique(html: str) -> list[dict[str, Any]]:
    """Extracteur générique : hash du contenu comme ID."""
    h = hashlib.md5(html.encode(), usedforsecurity=False).hexdigest()
    return [{"id": h}]


def extraire_vinted(html: str) -> list[dict[str, Any]]:
    """Extracteur pour Vinted (page de catalogue).

    Vinted injecte les données dans un script __NEXT_DATA__ ou dans le HTML.
    """
    import json
    import re

    entrees = []

    # Méthode 1 : __NEXT_DATA__
    match = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', html, re.DOTALL)
    if match:
        try:
            data = json.loads(match.group(1))
            items = (
                data.get("props", {})
                .get("pageProps", {})
                .get("items", [])
            )
            for item in items:
                entrees.append({
                    "id": str(item.get("id", "")),
                    "url": item.get("url", ""),
                    "titre": item.get("title", ""),
                    "prix": item.get("price", ""),
                    "taille": item.get("size_title", ""),
                    "marque": item.get("brand_title", ""),
                    "photo": item.get("photo", {}).get("url", ""),
                })
        except (json.JSONDecodeError, KeyError):
            pass

    # Méthode 2 : fallback regex sur les liens d'annonces
    if not entrees:
        for m in re.finditer(r'href="/items/(\d+)-', html):
            entrees.append({"id": m.group(1), "url": f"/items/{m.group(1)}"})

    return entrees


def extraire_leboncoin(html: str) -> list[dict[str, Any]]:
    """Extracteur pour LeBonCoin (page de recherche).

    LeBonCoin utilise Next.js avec __NEXT_DATA__.
    """
    import json
    import re

    entrees = []

    match = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', html, re.DOTALL)
    if match:
        try:
            data = json.loads(match.group(1))
            # Naviguer dans la structure LeBonCoin
            ads = (
                data.get("props", {})
                .get("pageProps", {})
                .get("searchData", {})
                .get("ads", [])
            )
            for ad in ads:
                entrees.append({
                    "id": str(ad.get("list_id", "")),
                    "url": ad.get("url", ""),
                    "titre": ad.get("subject", ""),
                    "prix": ad.get("price", [None])[0] if isinstance(ad.get("price"), list) else ad.get("price"),
                    "ville": ad.get("location", {}).get("city", ""),
                    "date": ad.get("first_publication_date", ""),
                })
        except (json.JSONDecodeError, KeyError):
            pass

    # Fallback : regex
    if not entrees:
        for m in re.finditer(r'data-qa-id="aditem_(\d+)"', html):
            entrees.append({"id": m.group(1)})
        if not entrees:
            for m in re.finditer(r'/ad/[^/]+/(\d+)\.htm', html):
                entrees.append({"id": m.group(1)})

    return entrees
