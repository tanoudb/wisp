"""Garder les pages lues, et les rejouer sans réseau.

Pourquoi : quand un essai réel échoue, les traces disent *quoi* (méthode rejetée, 0 ligne) mais pas *pourquoi* : la page
elle-même n'y est pas. Avec `--garder-pages <dossier>`, chaque corps lu (profil, essai de chaque méthode, récolte d'un
`--essai`) est écrit dans le dossier ; avec `--rejouer-pages <dossier>`, Wisp relit ce dossier
**à la place du réseau** : une adresse absente est refusée (`PageAbsente`), jamais demandée.

Le dossier :

```text
index.jsonl                         une ligne par page : n, adresse, étape, moteur, statut, type, octets,
                                    fichier, defi, tronquee
NNN-<étape>-<hôte>.<ext>            le corps (html, json, xml, txt)
```

Une lecture en POST porte aussi l'empreinte de son corps (`corps_requete`) et celle des en-têtes de recette du type
de page (`entetes_requete`, comme `CachePages.cle`) : deux lectures du même POST avec des en-têtes différents (mesuré
sur Viagogo le 18/12 : `accept-language: fr-FR` rend `23/02/2027`, le défaut `02/23/2027`) ne se confondent
pas au rejeu.

Ce qui n'est jamais écrit : un cookie, un en-tête, un jeton. Dans une adresse, la valeur d'un paramètre dont le nom dit
un secret (`token`, `key`, `auth`, `session`, `sig`…) est masquée (`***`) dans l'index, dans le nom de fichier et
dans la clé de recherche du rejeu. Bornes : 200 pages, 5 Mo par page (coupée et notée `tronquee`), 100 Mo au
total ; au-delà, la page n'est pas écrite et l'index le dit.

Le module est un réglage global (une commande à la fois) : `activer_garde`, `activer_rejeu`, `desactiver`. Les moteurs
(`rapide.MoteurRapide`, `parcours.MoteurDriver`) appellent `noter` ; sans réglage, `noter` ne fait rien.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import re
import threading
import unicodedata
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlsplit, urlunsplit

PAGES_MAX = 200
OCTETS_PAR_PAGE_MAX = 5 * 1024 * 1024
OCTETS_TOTAL_MAX = 100 * 1024 * 1024
IGNOREES_MAX = 200  # lignes « non écrite » de l'index : l'index reste petit même sur un site énorme
INDEX = "index.jsonl"
MASQUE = "***"

HTTP = "http"
CHROME = "chrome"
ROBOTS = "robots"
APPEL = "appel"  # un appel d'API que le navigateur a vu pendant le rendu (relevé du profil)
_ETAPES_D_UN_APPEL_OBSERVE = ("essai M1", "essai M2")

# Un nom de paramètre qui dit un secret : la valeur est masquée. Par mots entiers (`key`, `sig`…), pour que `keyword`
# ou `design` gardent leur valeur : deux valeurs différentes ne doivent jamais donner la même adresse masquée.
_MOTS_SECRETS = frozenset(
    "token jeton key cle auth authorization session sessionid sid sig signature secret passwd pwd password credential "
    "credentials bearer csrf xsrf cookie otp apikey".split()
)
_SOUS_CHAINES_SECRETES = ("token", "secret", "password", "apikey", "jeton", "bearer", "credential")


def _nom_de_secret(nom: str) -> bool:
    bas = nom.lower()
    if any(m in bas for m in _SOUS_CHAINES_SECRETES):
        return True
    mots = re.split(r"[^a-z0-9]+", re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", nom).lower())
    return any(m in _MOTS_SECRETS for m in mots)


class PageAbsente(Exception):
    """Le rejeu hors ligne ne connaît pas cette adresse : aucune requête n'est envoyée."""


def masquer_adresse(adresse: str) -> str:
    """L'adresse sans la valeur des paramètres au nom de secret, sans identifiants (`user:mot@`) ni fragment."""
    morceaux = urlsplit(adresse)
    reseau = morceaux.hostname or ""
    if ":" in reseau:
        reseau = f"[{reseau}]"
    if morceaux.port:
        reseau += f":{morceaux.port}"
    requete = morceaux.query
    if requete:
        parts = []
        for part in requete.split("&"):
            nom, egal, _valeur = part.partition("=")
            parts.append(f"{nom}={MASQUE}" if egal and _nom_de_secret(unquote(nom)) else part)
        requete = "&".join(parts)
    return urlunsplit((morceaux.scheme, reseau, morceaux.path, requete, ""))


def empreinte_du_corps(corps_post: Any | None) -> str | None:
    """Une empreinte du corps d'un POST (jamais le corps) : sert à retrouver la même requête au rejeu. `""` : un POST
    sans corps (aucun corps envoyé) : aucune empreinte, retrouvé par sa méthode seule."""
    if corps_post is None or corps_post == "":
        return None
    texte = json.dumps(corps_post, sort_keys=True, ensure_ascii=True, default=str)
    return hashlib.sha256(texte.encode()).hexdigest()[:16]


def empreinte_des_entetes(entetes: Mapping[str, str] | None) -> str | None:
    """Une empreinte des en-têtes de recette d'une requête (`entetes`), jamais leurs valeurs : la même règle que
    `CachePages.cle` (noms en minuscules, triés, valeurs telles quelles). `None` : aucun en-tête de recette."""
    if not entetes:
        return None
    texte = json.dumps(sorted((str(k).lower(), str(v)) for k, v in entetes.items()), ensure_ascii=True)
    return hashlib.sha256(texte.encode()).hexdigest()[:16]


def _hote_pour_fichier(adresse: str) -> str:
    return re.sub(r"[^A-Za-z0-9.-]", "_", urlsplit(adresse).hostname or "hote")[:60] or "hote"


def _etape_pour_fichier(etape: str) -> str:
    sans_accent = unicodedata.normalize("NFKD", etape).encode("ascii", "ignore").decode()
    return re.sub(r"[^A-Za-z0-9]+", "-", sans_accent).strip("-")[:30] or "etape"


def _extension(type_contenu: str, corps: bytes) -> str:
    t = type_contenu.lower()
    if corps[:2] == b"\x1f\x8b":
        return "gz"
    if "json" in t:
        return "json"
    if "xml" in t:
        return "xml"
    if "html" in t:
        return "html"
    debut = corps[:200].lstrip().lower()
    if debut.startswith((b"{", b"[")):
        return "json"
    if debut.startswith(b"<?xml") or debut.startswith(b"<urlset") or debut.startswith(b"<sitemapindex"):
        return "xml"
    if debut.startswith((b"<!doctype", b"<html")):
        return "html"
    return "txt"


def page_de_defi(statut: int | None, type_contenu: str, texte: str) -> bool:
    """Le détecteur de blocage de Wisp (`blocage.juger`) voit-il un défi dans cette réponse ? Jamais une exception."""
    try:
        from . import blocage

        verdict = blocage.juger(statut, {"content-type": type_contenu}, texte, integrite=False)
        return verdict.etat in ("defi", "bloque")
    except Exception:  # noqa: BLE001 — une trace ne doit jamais faire échouer la commande
        return False


@dataclass(frozen=True)
class PageGardee:
    adresse: str
    statut: int | None
    type_contenu: str
    corps: bytes
    location: str | None
    moteur: str
    etape: str
    tronquee: bool


class Gardeur:
    """Écrit les pages dans un dossier. Sûr entre fils (la récolte lit plusieurs pages à la fois)."""

    def __init__(self, dossier: Path) -> None:
        self.dossier = Path(dossier)
        self.dossier.mkdir(parents=True, exist_ok=True)
        self._verrou = threading.Lock()
        self._n = 0
        self._octets = 0
        self._ignorees = 0
        self.etape = "profil"
        existant = self.dossier / INDEX
        if existant.is_file():  # un dossier déjà commencé : on continue la numérotation, jamais d'écrasement
            for ligne in existant.read_text(encoding="utf-8").splitlines():
                with contextlib.suppress(ValueError):
                    entree = json.loads(ligne)
                    self._n = max(self._n, int(entree.get("n", 0)))
                    self._octets += int(entree.get("octets_ecrits", 0))

    def noter(
        self,
        adresse: str,
        *,
        moteur: str,
        statut: int | None,
        type_contenu: str,
        corps: bytes | str,
        location: str | None = None,
        methode: str = "GET",
        corps_post: Any | None = None,
        entetes: Mapping[str, str] | None = None,
        tronquee_a_la_source: bool = False,
    ) -> None:
        octets = corps.encode("utf-8", errors="replace") if isinstance(corps, str) else bytes(corps)
        taille = len(octets)
        coupee = tronquee_a_la_source or taille > OCTETS_PAR_PAGE_MAX
        ecrits = octets[:OCTETS_PAR_PAGE_MAX]
        masque = masquer_adresse(adresse)
        entree: dict[str, Any] = {
            "adresse": masque,
            "methode": methode,
            "etape": self.etape,
            "moteur": moteur,
            "statut": statut,
            "type": type_contenu,
            "octets": taille,
        }
        empreinte_corps = empreinte_du_corps(corps_post)
        if empreinte_corps is not None:
            entree["corps_requete"] = empreinte_corps
        empreinte_entetes = empreinte_des_entetes(entetes)
        if empreinte_entetes is not None:
            entree["entetes_requete"] = empreinte_entetes
        if location:
            entree["location"] = masquer_adresse(location)
        texte = ecrits.decode("utf-8", errors="replace") if not ecrits.startswith(b"\x1f\x8b") else ""
        entree["defi"] = page_de_defi(statut, type_contenu, texte[:200_000])
        entree["tronquee"] = coupee
        with self._verrou:
            self._n += 1
            entree["n"] = self._n
            raison = None
            if self._n - self._ignorees > PAGES_MAX:
                raison = f"{PAGES_MAX} pages déjà gardées"
            elif self._octets + len(ecrits) > OCTETS_TOTAL_MAX:
                raison = f"{OCTETS_TOTAL_MAX // (1024 * 1024)} Mo déjà gardés"
            if raison is not None:
                self._ignorees += 1
                if self._ignorees > IGNOREES_MAX:
                    return
                entree.update(fichier=None, ignoree=raison)
            else:
                etape = _etape_pour_fichier(self.etape)
                nom = f"{self._n:03d}-{etape}-{_hote_pour_fichier(adresse)}.{_extension(type_contenu, ecrits)}"
                (self.dossier / nom).write_bytes(ecrits)
                self._octets += len(ecrits)
                entree.update(fichier=nom, octets_ecrits=len(ecrits))
            with (self.dossier / INDEX).open("a", encoding="utf-8") as index:
                index.write(json.dumps(entree, ensure_ascii=False) + "\n")


class Rejeu:
    """Relit un dossier de pages gardées. Une adresse absente (même méthode, même corps de POST, mêmes en-têtes de
    recette) est refusée."""

    def __init__(self, dossier: Path) -> None:
        self.dossier = Path(dossier)
        chemin = self.dossier / INDEX
        if not chemin.is_file():
            raise PageAbsente(f"rejeu : « {self.dossier} » n'est pas un dossier de pages gardées (pas de {INDEX})")
        self._entrees: list[dict[str, Any]] = []
        for ligne in chemin.read_text(encoding="utf-8").splitlines():
            if not ligne.strip():
                continue
            entree = json.loads(ligne)
            if entree.get("fichier"):
                self._entrees.append(entree)
        self.lues: list[str] = []

    def __len__(self) -> int:
        return len(self._entrees)

    def trouver(
        self,
        adresse: str,
        *,
        moteur: str | None = None,
        methode: str = "GET",
        corps_post: Any | None = None,
        entetes: Mapping[str, str] | None = None,
    ) -> PageGardee:
        masque = masquer_adresse(adresse)
        empreinte = empreinte_du_corps(corps_post)
        empreinte_entetes = empreinte_des_entetes(entetes)
        candidates = [
            e
            for e in self._entrees
            if e["adresse"] == masque
            and e.get("methode", "GET") == methode
            and e.get("corps_requete") == empreinte
            and e.get("entetes_requete") == empreinte_entetes
        ]
        if moteur is not None:
            memes = [e for e in candidates if e["moteur"] == moteur]
            candidates = memes or ([] if moteur == CHROME else candidates)
        if not candidates:
            raise PageAbsente(
                f"rejeu hors ligne : « {masque} » ({methode}"
                f"{', ' + moteur if moteur else ''}) n'est pas dans {self.dossier} : aucune requête n'est envoyée"
            )
        self.lues.append(masque)
        return self._page(adresse, candidates[0])

    def _page(self, adresse: str, entree: dict[str, Any]) -> PageGardee:
        return PageGardee(
            adresse,
            entree.get("statut"),
            entree.get("type", ""),
            (self.dossier / entree["fichier"]).read_bytes(),
            entree.get("location"),
            entree["moteur"],
            entree.get("etape", ""),
            bool(entree.get("tronquee")),
        )

    def appels_observes(self) -> list[PageGardee]:
        """Les appels d'API que le navigateur a vus pendant le rendu de la page (`moteur: appel`, GET seulement ; jamais
        un en-tête ni un cookie : seulement l'adresse masquée, le type et le corps reçu). Un lot gardé avant que ces
        appels soient notés n'en a aucun : ils sont alors retrouvés dans les pages des étapes `essai M1` et `essai M2`
        (le plan n'y lit que l'adresse d'un appel observé, il ne l'invente pas), gardées en JSON par le même lot."""
        notes = [e for e in self._entrees if e["moteur"] == APPEL and e.get("methode", "GET") == "GET"]
        if not notes:
            notes = [
                e
                for e in self._entrees
                if e["moteur"] == HTTP
                and e.get("methode", "GET") == "GET"
                and e.get("etape") in _ETAPES_D_UN_APPEL_OBSERVE
                and "json" in e.get("type", "").lower()
                and not e.get("tronquee")
            ]
        vues: set[str] = set()
        appels = []
        for e in notes:
            if e["adresse"] not in vues:
                vues.add(e["adresse"])
                appels.append(self._page(e["adresse"], e))
        return appels

    def a_l_adresse(self, adresse: str) -> bool:
        masque = masquer_adresse(adresse)
        return any(e["adresse"] == masque for e in self._entrees)


# ── Le réglage de la commande ─────────────────────────────────────────────────────────────────────────────────────────

_gardeur: Gardeur | None = None
_rejeu: Rejeu | None = None


def activer_garde(dossier: Path) -> Gardeur:
    global _gardeur
    _gardeur = Gardeur(dossier)
    return _gardeur


def activer_rejeu(dossier: Path) -> Rejeu:
    global _rejeu
    _rejeu = Rejeu(dossier)
    return _rejeu


def desactiver() -> None:
    global _gardeur, _rejeu
    _gardeur = None
    _rejeu = None


def garde() -> Gardeur | None:
    return _gardeur


def rejeu() -> Rejeu | None:
    return _rejeu


@contextlib.contextmanager
def etape(nom: str) -> Iterator[None]:
    """Les pages lues dans ce bloc portent cette étape (« profil », « essai M3 », « récolte »)."""
    g = _gardeur
    if g is None:
        yield
        return
    avant = g.etape
    g.etape = nom
    try:
        yield
    finally:
        g.etape = avant


def definir_etape(nom: str) -> None:
    if _gardeur is not None:
        _gardeur.etape = nom


def noter(
    adresse: str,
    *,
    moteur: str,
    statut: int | None,
    type_contenu: str,
    corps: bytes | str | None,
    location: str | None = None,
    methode: str = "GET",
    corps_post: Any | None = None,
    entetes: Mapping[str, str] | None = None,
    tronquee_a_la_source: bool = False,
) -> None:
    """Appelé par les moteurs après chaque lecture. Sans garde active : rien. Une erreur d'écriture ne casse jamais la
    commande (la trace est un plus). `entetes` : les en-têtes de recette du type de page, dont l'empreinte (jamais
    leurs valeurs) est écrite dans l'index pour retrouver la page au rejeu."""
    g = _gardeur
    if g is None or corps is None:
        return
    with contextlib.suppress(OSError):
        g.noter(
            adresse,
            moteur=moteur,
            statut=statut,
            type_contenu=type_contenu,
            corps=corps,
            location=location,
            methode=methode,
            corps_post=corps_post,
            entetes=entetes,
            tronquee_a_la_source=tronquee_a_la_source,
        )
