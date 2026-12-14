"""Le lecteur de robots.txt : LE SEUL chemin par lequel Wisp lit un `robots.txt`.

Pourquoi à part : un `robots.txt` n'est jamais ouvert par un visiteur humain. Lu par le moteur de la récolte, il
partirait avec le navigateur, les cookies et la sortie réseau de l'identité (le site pourrait lier cette lecture à
l'identité). Ici :
- jamais le navigateur, jamais un profil, des cookies, le relais ou le proxy d'une identité : le client HTTP de Wisp
  (`curl_cffi`, empreinte TLS et HTTP/2 de Chrome, comme le cran HTTP de la récolte : une empreinte Python
  reconnaissable se faisait refuser `robots.txt` par des protections), sans cookie, sans variable d'environnement de
  proxy. Aucun en-tête ne porte le nom du produit : le `User-Agent` est celui de Chrome, sauf `robots.user_agent`
  (`--user-agent-robots`). Le nom sous lequel les règles sont lues (`robots.agent`) ne part jamais sur le réseau ;
- sortie réseau : le proxy « robots » s'il est réglé (`robots: {proxy: …}` ou `--proxy-robots`), sinon l'accès direct
  (même adresse IP que la récolte, ce que la passe note une fois) ;
- mêmes gardes qu'à la récolte : périmètre (`hotes.correspond` et `perimetre.verifier_url`), redirections suivies une
  à une et contrôlées, taille bornée ;
- cache sur disque, par origine (schéma + hôte + port), partagé par toutes les commandes et tous les processus.

Les règles de `robots.txt` restent appliquées comme avant (`robots.py`) : seule la façon de lire le fichier change.
"""

from __future__ import annotations

import contextlib
import fcntl
import hashlib
import json
import os
import ssl
import time
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urldefrag, urljoin, urlsplit

import httpx
from curl_cffi.requests.exceptions import RequestException as _ErreurCurl

from . import pages_gardees
from .hotes import correspond, meme_site
from .magasins import magasin
from .perimetre import DestinationRefusee, verifier_url
from .proxy_identite import ProxyInvalide, analyser
from .reglages import outputs
from .robots import TAILLE_MAX_OCTETS, Robots, page_web

CACHE_H_DEFAUT = 24
CACHE_H_MIN = 1
CACHE_H_MAX = 168  # une semaine
REDIRECTIONS_MAX = 5  # RFC 9309 : au moins 5 sauts suivis
DELAI_S = 15.0
IMPERSONATE = "chrome"  # le même que le cran HTTP de la récolte (`rapide.IMPERSONATE_DEFAUT`)
_ERREURS_RESEAU = (httpx.HTTPError, _ErreurCurl)
DOSSIER_CACHE: Path | None = None  # `None` : `<racine de travail>/outputs/robots` (voir `dossier`)

SORTIE_DIRECTE = "direct"
SORTIE_PROXY = "proxy robots"
NOTE_MEME_IP = "même adresse IP que la récolte"


def controler_cache_h(valeur: int) -> int:
    if isinstance(valeur, bool) or not isinstance(valeur, int) or not CACHE_H_MIN <= valeur <= CACHE_H_MAX:
        raise ValueError(f"cache_h : un nombre d'heures entier de {CACHE_H_MIN} à {CACHE_H_MAX}")
    return valeur


def controler_proxy(valeur: str | None) -> str | None:
    """Le proxy « robots » : `http://hote:port`, sans identifiants (ils n'ont pas à vivre dans une recette)."""
    if valeur is None:
        return None
    try:
        proxy = analyser(valeur)
    except ProxyInvalide as erreur:
        raise ValueError(f"proxy robots : {erreur}") from None
    if proxy.schema != "http":
        raise ValueError(
            "proxy robots : http://hote:port seulement (un proxy SOCKS5 demanderait une dépendance de plus)"
        )
    return valeur


def controler_user_agent(valeur: str | None) -> str | None:
    """L'en-tête `User-Agent` de la lecture : une ligne non vide (None : celui de `httpx`)."""
    if valeur is None:
        return None
    if not valeur.strip() or "\n" in valeur or "\r" in valeur:
        raise ValueError("user_agent : une ligne de texte non vide")
    return valeur.strip()


def refuser_proxy_d_identite(proxy: str | None, proxys_identites: Iterable[str | None]) -> None:
    """Le proxy « robots » ne peut pas être un proxy déjà donné à une identité : le site verrait la lecture de
    `robots.txt` sortir par l'adresse d'une identité. Compare le serveur (hôte et port) ; `proxys_identites` : les
    adresses (masquées ou non) des proxys des identités."""
    if proxy is None:
        return
    mien = _serveur(proxy)
    for autre in proxys_identites:
        if autre and _serveur(autre) == mien:
            raise ProxyInvalide(
                f"proxy robots : {proxy} est déjà le proxy d'une identité : la lecture de robots.txt sortirait par "
                "l'adresse de l'identité (donner un autre proxy, ou aucun)"
            )


def _serveur(adresse: str) -> tuple[str, int | None]:
    morceaux = urlsplit(adresse)
    return ((morceaux.hostname or "").lower(), morceaux.port)


def _origine(adresse: str) -> str:
    morceaux = urlsplit(adresse)
    return f"{morceaux.scheme}://{morceaux.netloc}".lower()


@dataclass(frozen=True)
class LectureRobots:
    """Ce que le lecteur a rendu pour une origine. `statut` None : aucune réponse (réseau, redirection refusée)."""

    origine: str
    statut: int | None
    texte: str
    source: str  # « réseau » ou « cache »
    sortie: str  # « direct » ou « proxy robots » : la sortie de la lecture réseau (celle d'origine si cache)
    lu_le: float  # date de la lecture réseau (secondes depuis 1970)
    age_s: int = 0
    erreur: str | None = None

    def robots(self, agent: str) -> Robots:
        if self.statut is None:
            return Robots.inaccessible(agent)
        return Robots.depuis_reponse(self.statut, self.texte, agent)

    def texte_permis(self) -> str:
        """Le texte du fichier (lignes `Sitemap:`) : vide sauf réponse 2xx."""
        return self.texte if self.statut is not None and 200 <= self.statut < 300 else ""

    def resume(self) -> dict[str, Any]:
        """Ce que `resume.json` et `recolte etat` disent : lu (date) ou en cache (âge), et la sortie."""
        return {
            "lecture": self.source,
            "lu_le": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(self.lu_le)),
            "age_s": self.age_s,
            "sortie": self.sortie,
        }


class LecteurRobots:
    """Lit les `robots.txt` d'une récolte. Une instance garde en mémoire ce qu'elle a lu (une origine = une lecture)."""

    def __init__(
        self,
        hotes: Iterable[str],
        hotes_autorises: tuple[str, ...] = ("*",),
        *,
        agent: str = "wisp",
        user_agent: str | None = None,
        proxy: str | None = None,
        cache_h: int = CACHE_H_DEFAUT,
        sans_cache: bool = False,
        dossier: Path | None = None,
        cafile: str | Path | None = None,
        transport: httpx.BaseTransport | None = None,
        horloge: Callable[[], float] = time.time,
        alerte: Callable[[str], None] | None = None,
        session: Callable[[], Any] | None = None,
        compteur: Any | None = None,
    ) -> None:
        self._session_partagee = session  # la session de la commande (une connexion gardée par hôte), jamais fermée ici
        self._compteur = compteur
        self.hotes = tuple(hotes)
        self.hotes_autorises = hotes_autorises
        self.agent = agent  # le nom sous lequel les règles sont lues : jamais envoyé au site
        self.user_agent = controler_user_agent(user_agent)  # None : l'en-tête que httpx envoie de lui-même
        self.proxy = controler_proxy(proxy)
        self.cache_h = controler_cache_h(cache_h)
        self.sans_cache = sans_cache
        self._dossier = dossier
        self.magasin = magasin(cafile)  # un chemin, jamais un booléen : la vérification n'est jamais coupée
        self._contexte: ssl.SSLContext | None = None  # celui de `httpx` (transport injecté), fait une fois
        self._transport = transport
        self._horloge = horloge
        self._alerte = alerte or (lambda message: None)
        self._memoire: dict[str, LectureRobots] = {}

    @property
    def _contexte_tls(self) -> ssl.SSLContext:
        """Le contexte TLS de `httpx` : même magasin (`self.magasin`), vérification et nom d'hôte exigés. `httpx`
        0.29 déprécie `verify=<chemin>` ; un contexte dit la même chose, sans dépréciation."""
        if self._contexte is None:
            contexte = ssl.create_default_context(cafile=self.magasin)
            contexte.check_hostname = True
            contexte.verify_mode = ssl.CERT_REQUIRED
            self._contexte = contexte
        return self._contexte

    @property
    def sortie(self) -> str:
        return SORTIE_PROXY if self.proxy else SORTIE_DIRECTE

    @property
    def dossier(self) -> Path:
        """Le dossier du cache : celui donné, sinon `DOSSIER_CACHE` (fixé par un test), sinon `WISP_CACHE_ROBOTS`
        (hérité par les processus des identités), sinon `outputs/robots/` sous la racine de travail du moteur."""
        if self._dossier is not None:
            return self._dossier
        reglé = os.environ.get("WISP_CACHE_ROBOTS")
        if reglé:
            return Path(reglé)
        return DOSSIER_CACHE or outputs() / "robots"

    def lire(self, adresse: str) -> LectureRobots:
        """Le `robots.txt` de l'origine de `adresse`. Lève `DestinationRefusee` si l'origine sort du périmètre ; toute
        autre panne rend une lecture sans statut (rien n'est permis)."""
        origine = _origine(adresse)
        if origine not in self._memoire:
            self._memoire[origine] = self._lire_origine(origine)
        return self._memoire[origine]

    # ── cache ───────────────────────────────────────────────────────────
    def _chemin(self, origine: str) -> Path:
        return self.dossier / f"{hashlib.sha256(origine.encode()).hexdigest()[:32]}.json"

    def _du_cache(self, origine: str) -> LectureRobots | None:
        chemin = self._chemin(origine)
        try:
            brut = chemin.read_text(encoding="utf-8")
        except FileNotFoundError:
            return None
        except OSError as erreur:
            self._alerte(f"cache robots.txt illisible ({chemin.name} : {type(erreur).__name__}) : ignoré")
            return None
        try:
            d = json.loads(brut)
            statut, texte, lu_le = d["statut"], d["texte"], float(d["lu_le"])
            if d["origine"] != origine or not isinstance(texte, str) or not isinstance(statut, int):
                raise ValueError("contenu inattendu")
            sortie = d["sortie"] if d["sortie"] in (SORTIE_DIRECTE, SORTIE_PROXY) else SORTIE_DIRECTE
        except (ValueError, KeyError, TypeError) as erreur:
            self._alerte(f"cache robots.txt illisible ({chemin.name} : {type(erreur).__name__}) : ignoré")
            return None
        age = self._horloge() - lu_le
        if not 0 <= age < self.cache_h * 3600:
            return None  # trop vieux (ou daté du futur : horloge déréglée) : on relit
        return LectureRobots(origine, statut, texte, "cache", sortie, lu_le, int(age))

    def _au_cache(self, lecture: LectureRobots) -> None:
        """Écriture sûre : fichier temporaire du processus, puis remplacement atomique."""
        chemin = self._chemin(lecture.origine)
        temporaire = chemin.with_name(f"{chemin.name}.{os.getpid()}.tmp")
        try:
            temporaire.write_text(
                json.dumps(
                    {
                        "origine": lecture.origine,
                        "statut": lecture.statut,
                        "texte": lecture.texte,
                        "lu_le": lecture.lu_le,
                        "sortie": lecture.sortie,
                    }
                ),
                encoding="utf-8",
            )
            os.replace(temporaire, chemin)
        except OSError as erreur:
            self._alerte(f"cache robots.txt non écrit ({type(erreur).__name__}) : la lecture n'est pas gardée")
            with contextlib.suppress(OSError):
                temporaire.unlink()

    @contextlib.contextmanager
    def _verrou(self, origine: str) -> Iterator[None]:
        """Un verrou par origine : deux processus (identités) qui arrivent ensemble ne lisent qu'une fois."""
        try:
            self.dossier.mkdir(parents=True, exist_ok=True)
            fichier = open(self._chemin(origine).with_suffix(".lock"), "a")  # noqa: SIM115 — fermé ci-dessous
        except OSError as erreur:
            self._alerte(f"cache robots.txt : dossier inutilisable ({type(erreur).__name__}) : pas de cache")
            yield
            return
        try:
            fcntl.flock(fichier, fcntl.LOCK_EX)
            yield
        finally:
            fichier.close()  # libère le verrou

    def _lire_origine(self, origine: str) -> LectureRobots:
        verifier_url(f"{origine}/robots.txt", self.hotes_autorises)
        if not correspond(urlsplit(origine).hostname or "", self.hotes):
            raise DestinationRefusee(f"hôte hors de la recette : {urlsplit(origine).hostname}")
        with self._verrou(origine):
            # Pages gardées : la garde lit le réseau (pour noter robots.txt), le rejeu ne lit que le dossier.
            if not self.sans_cache and pages_gardees.garde() is None and pages_gardees.rejeu() is None:
                gardee = self._du_cache(origine)
                if gardee is not None:
                    return gardee
            lecture = self._depuis_le_reseau(origine)
            if lecture.statut is not None and lecture.statut != 429 and lecture.statut < 500:
                if pages_gardees.rejeu() is None and not page_web(lecture.texte):
                    # une panne, un 5xx ou une page de vérification ne sont jamais gardés : la prochaine passe relit
                    self._au_cache(lecture)
            return lecture

    # ── réseau ──────────────────────────────────────────────────────────
    @contextlib.contextmanager
    def _client(self) -> Iterator[Callable[[str], tuple[int, str | None, str]]]:
        """Le client d'une lecture : une fonction `url -> (statut, location, texte)`. Par défaut le client HTTP de Wisp
        (`curl_cffi`, empreinte TLS et HTTP/2 de Chrome : la même que le cran HTTP de la récolte), jamais une
        empreinte Python reconnaissable ; `httpx` seulement quand un transport est injecté (tests). En rejeu hors ligne
        (`pages_gardees`), le fichier vient du dossier de pages gardées, jamais du réseau (absent : 404, comme un site
        sans robots.txt)."""
        rejeu = pages_gardees.rejeu()
        if rejeu is not None:

            def lire_rejeu(url: str) -> tuple[int, str | None, str]:
                try:
                    page = rejeu.trouver(url, moteur=pages_gardees.ROBOTS)
                except pages_gardees.PageAbsente:
                    return 404, None, ""
                return page.statut or 404, page.location, page.corps.decode("utf-8", errors="replace")

            yield lire_rejeu
            return
        if self._transport is not None:
            entetes = {"Accept": "text/plain, */*;q=0.1"}
            if self.user_agent:
                entetes["User-Agent"] = self.user_agent
            with httpx.Client(
                headers=entetes,
                timeout=DELAI_S,
                follow_redirects=False,
                trust_env=False,
                verify=self._contexte_tls,
                proxy=self.proxy,
                transport=self._transport,
            ) as client:

                def lire_httpx(url: str) -> tuple[int, str | None, str]:
                    with client.stream("GET", url) as reponse:
                        return reponse.status_code, reponse.headers.get("location"), _corps_borne(reponse.iter_bytes())

                yield lire_httpx
            return
        from curl_cffi import requests

        if self._session_partagee is not None and not self.proxy:  # même connexion que le profil et la récolte
            partagee = self._session_partagee()
            entetes_ua = {"User-Agent": self.user_agent} if self.user_agent else None

            def lire_partage(url: str) -> tuple[int, str | None, str]:
                if self._compteur is not None:
                    self._compteur.envoyee("robots.txt")
                reponse = partagee.get(
                    url,
                    headers=entetes_ua,
                    timeout=DELAI_S,
                    verify=self.magasin,
                    allow_redirects=False,
                    stream=True,
                )
                try:
                    return reponse.status_code, reponse.headers.get("location"), _corps_borne(reponse.iter_content())
                finally:
                    reponse.close()

            yield lire_partage
            return
        session = requests.Session(
            impersonate=IMPERSONATE,
            headers={"User-Agent": self.user_agent} if self.user_agent else None,
            proxies={"http": self.proxy, "https": self.proxy} if self.proxy else None,
            trust_env=False,  # aucune variable HTTP_PROXY / netrc du poste ; un `Session` neuf : aucun cookie gardé
        )

        def lire_chrome(url: str) -> tuple[int, str | None, str]:
            if self._compteur is not None:
                self._compteur.envoyee("robots.txt")
            # Le `TypedDict` de curl_cffi dit `bool`, sa fonction accepte aussi un chemin (`bool | str | None`) :
            # `self.magasin` est le chemin du magasin de CA, jamais un booléen.
            reponse = session.get(url, timeout=DELAI_S, verify=self.magasin, allow_redirects=False, stream=True)  # pyright: ignore[reportArgumentType]
            try:
                return reponse.status_code, reponse.headers.get("location"), _corps_borne(reponse.iter_content())
            finally:
                reponse.close()

        try:
            yield lire_chrome
        finally:
            session.close()

    def _depuis_le_reseau(self, origine: str) -> LectureRobots:
        maintenant = self._horloge()

        def lecture(statut: int | None, texte: str = "", erreur: str | None = None) -> LectureRobots:
            return LectureRobots(origine, statut, texte, "réseau", self.sortie, maintenant, 0, erreur)

        courante = f"{origine}/robots.txt"
        try:
            with self._client() as lire:
                for _ in range(REDIRECTIONS_MAX + 1):
                    statut, cible, texte = lire(courante)
                    pages_gardees.noter(
                        courante, moteur=pages_gardees.ROBOTS, statut=statut, type_contenu="text/plain",
                        corps=texte, location=cible,
                    )  # fmt: skip
                    if statut in (301, 302, 303, 307, 308) and cible:
                        courante = urldefrag(urljoin(courante, cible))[0]
                        try:
                            verifier_url(courante, self.hotes_autorises)
                        except DestinationRefusee as erreur:
                            return lecture(None, erreur=f"redirection refusée : {erreur}")
                        # Le même site (schéma et port peuvent changer : http vers https ; un sous-domaine passe :
                        # `www.exemple.test` vers `wwws.exemple.test`), jamais un domaine tiers ni un suffixe partagé.
                        # Le périmètre, lui, est contrôlé juste au-dessus et reste entier.
                        if not meme_site(urlsplit(origine).hostname or "", urlsplit(courante).hostname or ""):
                            return lecture(None, erreur="redirection vers un autre hôte")
                        continue
                    return lecture(statut, texte)
                return lecture(None, erreur=f"plus de {REDIRECTIONS_MAX} redirections")
        except _ERREURS_RESEAU as erreur:
            cause = erreur.__cause__ or erreur.__context__
            detail = type(cause).__name__ if isinstance(cause, ssl.SSLCertVerificationError) else None
            return lecture(None, erreur=f"{type(erreur).__name__} ({detail})" if detail else type(erreur).__name__)


def _corps_borne(morceaux: Iterable[bytes]) -> str:
    """Le texte d'une réponse lue en flux, jamais au-delà de `TAILLE_MAX_OCTETS` (`Robots` note « fichier tronqué »)."""
    corps = bytearray()
    for morceau in morceaux:
        corps += morceau
        if len(corps) > TAILLE_MAX_OCTETS:
            break
    return bytes(corps[: TAILLE_MAX_OCTETS + 1]).decode("utf-8", errors="replace")
