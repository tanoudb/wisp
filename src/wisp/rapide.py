"""Récupération browserless furtive : fetch HTTP imitant le TLS d'un vrai navigateur + parser adaptatif.

L'équivalent du « StealthyFetcher » de Scrapling, sans navigateur : curl_cffi rejoue la pile TLS/HTTP2
d'un vrai Chrome (`impersonate`), donc on passe la détection au niveau TLS, le tout **sans lancer de
navigateur** → ultra-rapide. Le HTML revient dans un `Analyseur` (css/xpath + extraction adaptative).

Le périmètre est respecté comme pour les moteurs navigateur : chaque saut (y compris les redirections)
est contrôlé par `verifier_url`, jamais suivi à l'aveugle.
"""

from __future__ import annotations

import functools
import ipaddress
import socket
import ssl
import threading
import time
from collections.abc import Callable, Iterable, Mapping
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlsplit

from . import pages_gardees
from .analyseur import Analyseur
from .extraction import Signatures
from .magasins import magasin
from .parcours import Reponse
from .perimetre import verifier_url
from .proxy_environnement import Proxys, montages_httpx
from .proxy_environnement import reglages as reglages_proxy
from .reglages import charger
from .requetes import CachePages, Compteur, HorlogeHote
from .rythme import STATUTS_LIMITE, DebitHote
from .transport import EMPREINTE, NU, TRANSPORTS, agent_du_client_nu, refus_du_client_nu

IMPERSONATE_DEFAUT = "chrome"
REDIRECTIONS_MAX = 10


def _selon_le_crawl_delay(envoi: Callable[..., Any]) -> Callable[..., Any]:
    """Un envoi qui part vraiment vers le site (jamais une page en mémoire) attend l'horloge de son hôte, puis la
    remet à la fin de la réponse : l'écart compte depuis la FIN de la requête précédente, jamais sous le Crawl-delay."""

    @functools.wraps(envoi)
    def envoyer(self: MoteurRapide, adresse: str, *reste: Any, **options: Any) -> Any:
        hote = urlsplit(adresse).hostname or ""
        self.horloge.attendre(hote)
        try:
            return envoi(self, adresse, *reste, **options)
        finally:
            self.horloge.terminer(hote)

    return envoyer


def options_de_connexion() -> dict[Any, Any]:
    """Les options libcurl de chaque session à empreinte. ECH en GREASE : avec l'empreinte de Chrome, libcurl cherche
    sinon l'enregistrement DNS HTTPS (type 65) de l'hôte à chaque nouvelle connexion, et un résolveur qui y répond
    tard retient chaque fil de 2 à 10 s (mesuré : 60 pages à 8 fils, 10 s contre 2,5 s). En GREASE la poignée TLS
    garde la même extension ECH que Chrome sans configuration (ClientHello comparé, `scripts/sonde_clienthello.py`) ;
    seule la recherche DNS disparaît."""
    from curl_cffi import CurlOpt

    return {CurlOpt.ECH: b"grease"}


DUREE_EPINGLE_S = 300.0  # un hôte résolu est gardé 5 min (un site change rarement d'adresse en cours de commande)
DUREE_ECHEC_DNS_S = 30.0  # une résolution qui a échoué n'est pas refaite à chaque page


def resolution_systeme(hote: str, port: int) -> list[str]:
    """Les adresses IP de l'hôte selon le résolveur du système, dans l'ordre rendu (IPv6 sans zone de lien)."""
    infos = socket.getaddrinfo(hote, port, type=socket.SOCK_STREAM)
    return [ip for ip in dict.fromkeys(str(i[4][0]) for i in infos) if "%" not in ip]


def _est_une_ip(hote: str) -> bool:
    try:
        ipaddress.ip_address(hote)
    except ValueError:
        return False
    return True


def recuperer(
    url: str,
    impersonate: str = IMPERSONATE_DEFAUT,
    signatures: Signatures | None = None,
    hotes: tuple[str, ...] | None = None,
    timeout: float = 30.0,
    cafile: str | Path | None = None,
    debit: DebitHote | None = None,
    essais_limite: int = 2,
    dormir: Callable[[float], None] = time.sleep,
    proxys: Proxys | None = None,
) -> Analyseur:
    """Récupère `url` en HTTP furtif (TLS d'un vrai navigateur, sans JS) et rend un `Analyseur`.

    Les redirections sont suivies **à la main**, chacune re-contrôlée par le périmètre : une URL
    autorisée ne peut pas rediriger hors périmètre sans être refusée. Lève `DestinationRefusee` si une
    destination sort du périmètre, `RuntimeError` au-delà de `REDIRECTIONS_MAX` sauts.

    `hotes` par défaut = le périmètre **configuré** (`WISP_HOTES_AUTORISES`), pour se durcir avec
    la config. `cafile` : le magasin de CA de la vérification TLS (sinon `WISP_CAFILE`, sinon celui du
    venv) ; la vérification reste exigée, seul le magasin se nomme (`magasins.py`), jamais celui de
    `curl_cffi` qui ignore la racine d'un site correct.
    `proxys` : les proxys du poste (sinon ceux de l'environnement, `proxy_environnement.reglages()`) :
    la requête passe par le proxy de son schéma, sauf ce que `NO_PROXY` laisse direct.

    `debit` (facultatif) : l'état de débit par hôte. Avant chaque requête on attend ce qu'il impose ; un 429 ou 503 est
    noté et la requête est refaite, au plus `essais_limite` fois, après `max(Retry-After, base × 2^n)` — sauf si le
    serveur demande une attente trop longue (`Penalite.trop_longue`) : la réponse est alors rendue telle quelle. Sans
    `debit`, rien ne change.
    """
    if hotes is None:
        hotes = charger().hotes_autorises
    proxys = reglages_proxy() if proxys is None else proxys
    from curl_cffi import requests

    verif = magasin(cafile)  # un chemin, jamais un booléen : la vérification n'est jamais coupée
    # Une session pour la lecture : `trust_env=False`, donc libcurl ne lit **aucune** variable de proxy de son
    # côté (ni `http_proxy` en minuscules, ni `no_proxy`) ; seule `proxy_environnement` décide, plus bas.
    with requests.Session(impersonate=impersonate, trust_env=False) as session:
        finale, reprises, sauts = url, 0, 0
        while True:
            verifier_url(finale, hotes)
            hote = urlsplit(finale).hostname or ""
            if debit is not None:
                debit.attendre(hote, dormir)
            proxy = proxys.pour(finale)
            debut = time.perf_counter()
            reponse = session.get(
                finale,
                timeout=timeout,
                verify=verif,  # type: ignore[invalid-argument-type] — un magasin nommé, que la signature dit booléen
                allow_redirects=False,
                **({"proxy": proxy} if proxy is not None else {}),
            )
            if debit is not None:
                penalite = debit.noter(hote, reponse.status_code, dict(reponse.headers), time.perf_counter() - debut)
                if (
                    reponse.status_code in STATUTS_LIMITE
                    and penalite is not None
                    and not penalite.trop_longue
                    and reprises < essais_limite
                ):
                    reprises += 1
                    continue  # l'attente de l'échéance se fait en tête de boucle
            cible = reponse.headers.get("location")
            if reponse.status_code in (301, 302, 303, 307, 308) and cible:
                sauts += 1
                if sauts > REDIRECTIONS_MAX:
                    raise RuntimeError(f"trop de redirections ({finale})")
                finale = urljoin(finale, cible)
                continue
            break
    return Analyseur(reponse.text, url=finale, signatures=signatures)


class MoteurRapide:
    """Le client HTTP rapide derrière l'interface `Moteur` du parcours : une requête par adresse, redirections NON
    suivies (le parcours les suit une à une et contrôle chacune), cookies gardés d'une page à l'autre, périmètre vérifié
    avant chaque requête. Ne reprend jamais seul sur 429 ou 503 : le parcours (`_lire_une`) possède cette reprise.

    La sortie passe par le proxy de l'environnement (`proxy_environnement` : `WISP_PROXY`, `HTTP(S)_PROXY` dans les
    deux casses, `NO_PROXY` pour ce qui reste direct), pour les deux transports du cran : c'est le même choix que
    celui du Chrome du moteur, jamais une variable lue par libcurl seul."""

    nom = "rapide"
    reessaie_les_limites = False
    accepte_conditionnel = True  # `lire(adresse, conditionnel)` : le parcours peut demander « inchangée ? » (304)
    accepte_post = True  # `lire(adresse, corps_post=…)` : une API en POST déclarée par la recette (`""` : sans corps)
    accepte_entetes = True  # `lire(adresse, entetes=…)` : les en-têtes de recette du type de page (fixes ou relevés)
    lecture_parallele = True  # `lire` peut être appelé par plusieurs fils à la fois (`concurrence` de la recette)

    def __init__(
        self,
        hotes_autorises: tuple[str, ...],
        hotes_recette: tuple[str, ...],
        *,
        impersonate: str = IMPERSONATE_DEFAUT,
        timeout: float = 30.0,
        cafile: str | Path | None = None,
        entetes: Mapping[str, str] | None = None,
        cache: CachePages | None = None,
        compteur: Compteur | None = None,
        horloge: HorlogeHote | None = None,
        transport: str = EMPREINTE,
        resoudre: Callable[[str, int], list[str]] = resolution_systeme,
        proxys: Proxys | None = None,
    ) -> None:
        if transport not in TRANSPORTS:
            raise ValueError(f"transport inconnu : « {transport} » (disponibles : {', '.join(TRANSPORTS)})")
        # Le proxy de sortie, lu **une fois** (par moteur) dans l'environnement : `HTTP(S)_PROXY` (les deux
        # casses), `NO_PROXY` et `WISP_PROXY` (voir `proxy_environnement`). Les deux transports du cran
        # rapide s'en servent : la même règle, jamais celle de libcurl ni celle d'`httpx` seules.
        self._proxys = reglages_proxy() if proxys is None else proxys
        # Hôtes résolus une fois pour toute la commande (`_epingler`) : (hôte, port) → (valable jusqu'à, entrée libcurl)
        self._resoudre = resoudre
        self._epingles: dict[tuple[str, int], tuple[float, bytes | None]] = {}
        self._verrou_dns = threading.Lock()
        self.cache, self.compteur = cache, compteur  # débit : pages déjà lues reprises, requêtes comptées
        # Le `Crawl-delay` de chaque hôte : une seule horloge pour tous les départs de la commande (voir `HorlogeHote`).
        self.horloge = horloge if horloge is not None else HorlogeHote()
        self._fins: frozenset[int] = frozenset()  # `statuts_de_fin` de la recette (pas de montée sur ces statuts)
        self._transport = transport  # nu : client HTTP simple d'abord ; il monte à l'empreinte au premier refus
        self.montees: list[dict[str, Any]] = []  # les montées de transport : adresse, statut, raison (rapport)
        self._client_nu: Any = None
        self._verrou_transport = threading.Lock()
        self.hotes_autorises = tuple(hotes_autorises)
        self.hotes_recette = tuple(hotes_recette)
        self._impersonate, self._timeout = impersonate, timeout
        # Le magasin de CA de la vérification TLS : un chemin nommé (sinon `WISP_CAFILE`, sinon celui du venv).
        # Jamais un booléen : la vérification n'est jamais coupée, et jamais le magasin implicite de `curl_cffi`.
        self._magasin = magasin(cafile)
        self._contexte: ssl.SSLContext | None = None  # celui de `httpx` (transport nu), fait une fois
        self._entetes = dict(entetes or {})  # l'identité à présenter à la place de celle du client (moteur `auto`)
        self._session: Any = None
        self._fil_principal: int | None = None  # le fil qui a ouvert la session : il garde `_session`
        self._sessions_des_fils: list[Any] = []  # une session par fil de lecture parallèle (fermées ensemble)
        self._local = threading.local()
        self._verrou_sessions = threading.Lock()
        self.identite = None

    def regler_crawl_delay(self, hote: str, secondes: float | None) -> None:
        """Le `Crawl-delay` du robots.txt de `hote` : dès lors, chaque requête vers lui part au plus tôt ce délai
        après la précédente, quelle que soit l'étape qui la demande."""
        self.horloge.regler_delai(hote, secondes)

    def en_cadence(self, lire: Callable[..., Any]) -> Callable[..., Any]:
        """Une lecture qui ne passe pas par ce moteur (le Chrome du profil) sous la même horloge d'hôte."""

        @functools.wraps(lire)
        def lue(adresse: str, *reste: Any, **options: Any) -> Any:
            hote = urlsplit(adresse).hostname or ""
            self.horloge.attendre(hote)
            try:
                return lire(adresse, *reste, **options)
            finally:
                self.horloge.terminer(hote)

        return lue

    def regler_statuts_de_fin(self, statuts: Iterable[int]) -> None:
        """Les statuts que la recette lit comme « plus de page » (`statuts_de_fin`) : un 403 qui ferme une suite n'est
        pas un refus du client nu, il ne fait pas monter le transport."""
        self._fins = frozenset(statuts)

    @property
    def transport(self) -> str:
        """Le transport qui lit à présent : `nu` tant qu'aucun refus ne l'a fait monter, sinon `empreinte`."""
        return self._transport

    def regler_transport(self, transport: str) -> None:
        """Choisit le transport de départ (la commande, une fois le profil lu). Revenir au nu après une montée est
        refusé : un refus subi ferme le nu pour toute la suite de la passe (pour tous les hôtes de ce moteur)."""
        if transport not in TRANSPORTS:
            raise ValueError(f"transport inconnu : « {transport} »")
        with self._verrou_transport:
            if transport == NU and self.montees:
                return
            self._transport = transport

    @property
    def _contexte_tls(self) -> ssl.SSLContext:
        """Le contexte TLS du client nu (`httpx`) : même magasin (`self._magasin`), vérification et nom d'hôte
        exigés. `httpx` 0.29 déprécie `verify=<chemin>` ; un contexte dit la même chose, sans dépréciation."""
        if self._contexte is None:
            contexte = ssl.create_default_context(cafile=self._magasin)
            contexte.check_hostname = True
            contexte.verify_mode = ssl.CERT_REQUIRED
            self._contexte = contexte
        return self._contexte

    def _client(self) -> Any:
        """Le client nu (httpx) : un seul pour tous les fils, qui partage ses connexions gardées.

        Il ne lit **jamais** l'environnement (`trust_env=False`) : les proxys et ce qui reste direct viennent des
        montages de `proxy_environnement` (la même règle que le transport `empreinte`), jamais d'`urllib` ni des
        réglages de proxy de macOS.
        """
        if self._client_nu is None:
            import httpx

            with self._verrou_transport:
                if self._client_nu is None:
                    limites = httpx.Limits(max_connections=64, max_keepalive_connections=64)
                    self._client_nu = httpx.Client(
                        headers={"User-Agent": agent_du_client_nu(), "Accept": "*/*"},
                        timeout=self._timeout,
                        verify=self._contexte_tls,
                        follow_redirects=False,
                        limits=limites,
                        trust_env=False,  # seule `proxy_environnement` décide de la sortie
                        mounts=montages_httpx(self._proxys, verify=self._contexte_tls, limits=limites),
                    )
        return self._client_nu

    def _monter(self, adresse: str, statut: int | None, raison: str) -> None:
        with self._verrou_transport:
            if self._transport != NU:
                return  # un autre fil vient de monter : rien de plus à noter
            self._transport = EMPREINTE
            if self._session is not None and self._client_nu is not None:  # le même visiteur : ses cookies suivent
                for cookie in self._client_nu.cookies.jar:
                    self._session.cookies.jar.set_cookie(cookie)
            self.montees.append({"adresse": adresse, "statut": statut, "raison": raison, "de": NU, "a": EMPREINTE})

    def lire_nu(self, adresse: str) -> Reponse:
        """Une lecture par le client nu, hors mémoire des pages et sans montée : la preuve que le profil demande avant
        de choisir le nu. Périmètre vérifié, requête comptée."""
        verifier_url(adresse, self.hotes_autorises)
        if pages_gardees.rejeu() is not None:
            return self._rejouer(adresse, None)
        if self.compteur is not None:
            self.compteur.envoyee()
        return self._lire_nu(adresse, None, None)

    @_selon_le_crawl_delay
    def _lire_nu(self, adresse: str, conditionnel: Mapping[str, str] | None, corps_post: Any | None) -> Reponse:
        client = self._client()
        debut = time.perf_counter()
        entetes_http = {"headers": dict(conditionnel)} if conditionnel else {}
        if corps_post is not None:
            if corps_post == "":
                reponse = client.post(adresse, **entetes_http)  # POST sans corps (aucun corps envoyé)
            else:
                reponse = client.post(adresse, json=corps_post, **entetes_http)
        else:
            reponse = client.get(adresse, **entetes_http)
        duree_ms = (time.perf_counter() - debut) * 1000
        entetes = {str(k).lower(): str(v) for k, v in reponse.headers.items()}
        return Reponse(reponse.status_code, adresse, reponse.text, duree_ms, entetes.get("location"), entetes)

    @property
    def session(self) -> Any:
        """La session (une connexion gardée par hôte) : la même sert à tous les accès de la commande."""
        if self._session is None:
            self.ouvrir()
        return self._session

    def ouvrir(self) -> None:
        if self._session is not None:
            return  # déjà ouverte : la connexion gardée est réutilisée
        from curl_cffi import requests

        # `trust_env=False` : libcurl ne lit aucune variable de proxy de son côté (`http_proxy` en minuscules,
        # `no_proxy`) ; seule `proxy_environnement` décide, requête par requête (`_proxy_de`).
        self._session = requests.Session(
            impersonate=self._impersonate,
            headers=self._entetes or None,
            curl_options=options_de_connexion(),
            trust_env=False,
        )
        self._fil_principal = threading.get_ident()

    def _session_du_fil(self) -> Any:
        """La session du fil qui lit. Une session `curl_cffi` n'a qu'une poignée libcurl : elle ne sert qu'un fil à la
        fois. Le fil qui a ouvert garde la sienne ; chaque fil de lecture parallèle (`concurrence` de la recette) a la
        sienne, créée au premier besoin avec les cookies déjà posés, donc une connexion gardée par fil."""
        if self._session is None:
            self.ouvrir()
        principale = self._session
        if principale is None:  # `ouvrir()` la pose : sans elle, faute de programmation
            raise RuntimeError("session pas ouverte")
        if threading.get_ident() == self._fil_principal:
            return principale
        session = getattr(self._local, "session", None)
        if session is None or session not in self._sessions_des_fils:
            from curl_cffi import requests

            session = requests.Session(
                impersonate=self._impersonate,
                headers=self._entetes or None,
                curl_options=options_de_connexion(),
                trust_env=False,
            )
            for cookie in principale.cookies.jar:
                session.cookies.jar.set_cookie(cookie)
            self._local.session = session
            with self._verrou_sessions:
                self._sessions_des_fils.append(session)
        return session

    def _entree_dns(self, hote: str, port: int) -> bytes | None:
        """L'entrée `CURLOPT_RESOLVE` de l'hôte (`hote:port:ip,ip`), résolue une seule fois par le système même quand
        huit fils démarrent ensemble : sinon chaque poignée libcurl résout seule, et ces résolutions simultanées
        attendent 2 à 5 s (mesuré). `None` : résolution impossible, libcurl résoudra seul."""
        with self._verrou_dns:
            gardee = self._epingles.get((hote, port))
            if gardee is not None and time.monotonic() < gardee[0]:
                return gardee[1]
            try:
                ips = self._resoudre(hote, port)
            except Exception:  # noqa: BLE001 — résolveur muet ou hôte inconnu : libcurl essaiera lui-même
                ips = []
            entree = None
            if ips:
                adresses = ",".join(f"[{ip}]" if ":" in ip else ip for ip in ips)
                entree = f"{hote}:{port}:{adresses}".encode()
            duree = DUREE_EPINGLE_S if entree is not None else DUREE_ECHEC_DNS_S
            self._epingles[(hote, port)] = (time.monotonic() + duree, entree)
            return entree

    def _epingler(self, session: Any, adresse: str) -> None:
        """Pose sur la session l'adresse déjà résolue de l'hôte qu'elle va lire (l'hôte reste celui de l'adresse : le
        certificat et l'en-tête Host sont inchangés)."""
        from curl_cffi import CurlOpt

        morceaux = urlsplit(adresse)
        hote = morceaux.hostname or ""
        if not hote or _est_une_ip(hote):
            session.curl_options.pop(CurlOpt.RESOLVE, None)
            return
        port = morceaux.port or (443 if morceaux.scheme == "https" else 80)
        entree = self._entree_dns(hote, port)
        if entree is None:
            session.curl_options.pop(CurlOpt.RESOLVE, None)
        else:
            session.curl_options[CurlOpt.RESOLVE] = [entree]

    def _proxy_de(self, adresse: str) -> dict[str, Any]:
        """Les options de proxy d'une requête : le proxy de son schéma, sauf ce que `NO_PROXY` laisse direct.

        Le proxy vient de `proxy_environnement` (le même choix pour les deux transports) : un hôte que seul le
        proxy résout n'est jamais résolu ici, et une adresse directe ne passe jamais par le proxy.
        """
        proxy = self._proxys.pour(adresse)
        return {} if proxy is None else {"proxy": proxy}

    def _session_pour(self, adresse: str) -> Any:
        """La session du fil, prête à lire cette adresse. Une adresse qui passe par un proxy n'est **pas** épinglée
        (`CURLOPT_RESOLVE` ne concerne que la connexion directe : c'est le proxy qui résout), et l'épingle de la
        lecture d'avant est retirée (l'hôte a pu changer d'un fil à l'autre)."""
        session = self._session_du_fil()
        if self._proxys.pour(adresse) is None:
            self._epingler(session, adresse)
        else:
            from curl_cffi import CurlOpt

            session.curl_options.pop(CurlOpt.RESOLVE, None)
        return session

    def fermer(self) -> None:
        with self._verrou_sessions:
            fils, self._sessions_des_fils = self._sessions_des_fils, []
        for session in fils:
            session.close()
        if self._session is not None:
            self._session.close()
            self._session = None
        if self._client_nu is not None:
            self._client_nu.close()
            self._client_nu = None

    def cookies(self) -> list[dict[str, Any]]:
        """Les cookies que le site a posés à cette session, au format d'un contexte de navigateur : le moteur `auto`
        les passe au Chrome de la montée (même visiteur). Le jeu est celui de la session, donc par hôte."""
        jeux = [s.cookies.jar for s in (self._session, self._client_nu) if s is not None]
        rendus: list[dict[str, Any]] = []
        vus: set[tuple[str, str, str]] = set()
        for cookie in (c for jeu in jeux for c in jeu):
            if not cookie.value or not cookie.domain or (cookie.name, cookie.domain, cookie.path) in vus:
                continue
            vus.add((cookie.name, cookie.domain, cookie.path))
            rendu: dict[str, Any] = {
                "name": cookie.name,
                "value": cookie.value,
                "domain": cookie.domain,
                "path": cookie.path or "/",
                "secure": bool(cookie.secure),
            }
            if cookie.expires:
                rendu["expires"] = float(cookie.expires)
            rendus.append(rendu)
        return rendus

    @_selon_le_crawl_delay
    def _lire_empreinte(self, adresse: str, conditionnel: Mapping[str, str] | None, corps_post: Any | None) -> Reponse:
        session = self._session_pour(adresse)
        debut = time.perf_counter()
        proxy = self._proxy_de(adresse)
        plus = proxy | ({"headers": dict(conditionnel)} if conditionnel else {})
        if corps_post is not None and corps_post != "":
            reponse = session.post(
                adresse,
                json=corps_post,
                timeout=self._timeout,
                verify=self._magasin,
                allow_redirects=False,
                **plus,
            )
        elif corps_post == "":
            reponse = session.post(  # POST sans corps : aucun `json=`, aucun corps envoyé (mesuré, Viagogo 18/12)
                adresse,
                timeout=self._timeout,
                verify=self._magasin,
                allow_redirects=False,
                **plus,
            )
        else:
            reponse = session.get(
                adresse,
                timeout=self._timeout,
                verify=self._magasin,
                allow_redirects=False,
                **plus,
            )
        duree_ms = (time.perf_counter() - debut) * 1000
        entetes = {str(k).lower(): str(v) for k, v in reponse.headers.items()}
        return Reponse(reponse.status_code, adresse, reponse.text, duree_ms, entetes.get("location"), entetes)

    def _rejouer(
        self,
        adresse: str,
        corps_post: Any | None,
        *,
        borne: int | None = None,
        entetes: Mapping[str, str] | None = None,
    ) -> Reponse:
        """Rejeu hors ligne (`pages_gardees`) : la page vient du dossier gardé, jamais du réseau ; absente, elle est
        refusée (`PageAbsente`). Un POST se retrouve par l'empreinte de son corps (`""` : POST sans corps, même
        méthode, aucune empreinte) et par celle des en-têtes de recette (`entetes`) : deux lectures du même POST avec
        des en-têtes différents ne se confondent pas."""
        rejeu = pages_gardees.rejeu()
        assert rejeu is not None
        page = rejeu.trouver(
            adresse,
            moteur=pages_gardees.HTTP,
            methode="POST" if corps_post is not None else "GET",
            corps_post=corps_post,
            entetes=entetes,
        )
        entetes = {"content-type": page.type_contenu} if page.type_contenu else {}
        if page.location:
            entetes["location"] = page.location
        corps = page.corps
        tronque = page.tronquee
        if borne is not None and len(corps) > borne:
            corps, tronque = corps[:borne], True
        texte = corps.decode("utf-8", errors="replace") if not corps.startswith(b"\x1f\x8b") else ""
        if borne is not None:
            return Reponse(page.statut, adresse, texte[:4000], 0.0, page.location, entetes, corps, tronque)
        return Reponse(page.statut, adresse, texte, 0.0, page.location, entetes)

    def _noter(
        self,
        adresse: str,
        rendue: Reponse,
        corps_post: Any | None,
        *,
        corps: bytes | None = None,
        entetes: Mapping[str, str] | None = None,
    ) -> None:
        """Garde la page lue (`--garder-pages`) ; sans garde active, ne fait rien. `entetes` : les en-têtes de recette
        envoyés, dont l'empreinte est gardée dans l'index (jamais leurs valeurs)."""
        pages_gardees.noter(
            adresse,
            moteur=pages_gardees.HTTP,
            statut=rendue.statut,
            type_contenu=rendue.entetes.get("content-type", ""),
            corps=corps if corps is not None else rendue.html,
            location=rendue.location,
            methode="POST" if corps_post is not None else "GET",
            corps_post=corps_post,
            entetes=entetes,
            tronquee_a_la_source=rendue.tronque,
        )

    def _envoyer(
        self,
        adresse: str,
        conditionnel: Mapping[str, str] | None,
        corps_post: Any | None,
        *,
        entetes: Mapping[str, str] | None = None,
    ) -> Reponse:
        if pages_gardees.rejeu() is not None:
            return self._rejouer(adresse, corps_post, entetes=entetes)
        rendue = self._envoyer_reseau(adresse, conditionnel, corps_post)
        self._noter(adresse, rendue, corps_post, entetes=entetes)
        return rendue

    def _envoyer_reseau(self, adresse: str, conditionnel: Mapping[str, str] | None, corps_post: Any | None) -> Reponse:
        """Une requête, par le transport en cours. Le client nu refusé (ou répondant de façon anormale) fait monter le
        transport à l'empreinte, et la même adresse est relue à ce cran : l'appelant ne voit que la bonne réponse."""
        if self._transport == NU:
            if self.compteur is not None:
                self.compteur.envoyee()
            rendue = self._lire_nu(adresse, conditionnel, corps_post)
            pourquoi = (
                None if rendue.statut in self._fins else refus_du_client_nu(rendue.statut, rendue.entetes, rendue.html)
            )
            if pourquoi is None:
                return rendue
            self._monter(adresse, rendue.statut, pourquoi)
        if self.compteur is not None:
            self.compteur.envoyee()
        return self._lire_empreinte(adresse, conditionnel, corps_post)

    def en_memoire(self, adresse: str, corps_post: Any | None = None, entetes: Mapping[str, str] | None = None) -> bool:
        """La page est-elle déjà dans la mémoire des pages (`lire` la rendrait sans requête) ?"""
        if self.cache is None:
            return False
        cle = CachePages.cle("POST" if corps_post is not None else "GET", adresse, corps_post, en_tetes=entetes or None)
        return self.cache.prendre(cle) is not None

    def lire(
        self,
        adresse: str,
        conditionnel: Mapping[str, str] | None = None,
        *,
        corps_post: Any | None = None,
        entetes: Mapping[str, str] | None = None,
    ) -> Reponse:
        """`conditionnel` : les en-têtes `If-None-Match` / `If-Modified-Since` d'une page déjà lue ; le serveur peut
        répondre 304 (sans corps, `html` vide) : la page n'a pas changé. `corps_post` : le corps JSON, écrit dans la
        recette, d'une API en POST (`Content-Type: application/json`) ; `""` : un POST **sans corps** (aucun corps
        envoyé, jamais l'objet vide `{}` : mesuré sur Viagogo le 18/12, `{}` rend la page HTML) ; sans lui (`None`),
        toujours un GET. `entetes` : les en-têtes de recette du type de page, envoyés avec la requête (le conditionnel
        l'emporte) — aussi avec un POST (`corps_post`), jamais sans ; ils entrent dans la
        clé de la mémoire des pages et dans celle des pages gardées (une empreinte, jamais leurs valeurs) : la même
        adresse lue avec d'autres en-têtes peut répondre autrement (mesuré sur Viagogo le 18/12 : `accept-language`
        change la date rendue par un POST), et le rejeu rend la page de SA demande."""
        verifier_url(adresse, self.hotes_autorises)
        cle = None
        supplementaires = {**(entetes or {}), **(conditionnel or {})}
        if self.cache is not None and not conditionnel:
            cle = CachePages.cle(
                "POST" if corps_post is not None else "GET", adresse, corps_post, en_tetes=entetes or None
            )
            gardee = self.cache.prendre(cle)
            if gardee is not None:
                if self.compteur is not None:
                    self.compteur.evitee()
                return gardee
        rendue = self._envoyer(adresse, supplementaires or None, corps_post, entetes=entetes)
        if cle is not None and self.cache is not None:
            self.cache.garder(cle, rendue)
        return rendue

    @_selon_le_crawl_delay
    def _flux_empreinte(self, adresse: str, octets: int) -> tuple[int, dict[str, str], float, list[bytes], bool]:
        session = self._session_pour(adresse)
        debut = time.perf_counter()
        reponse = session.get(
            adresse,
            timeout=self._timeout,
            verify=self._magasin,
            allow_redirects=False,
            stream=True,
            **self._proxy_de(adresse),
        )
        morceaux: list[bytes] = []
        tronque = False
        try:
            lu = 0
            for morceau in reponse.iter_content():
                morceaux.append(morceau)
                lu += len(morceau)
                if lu > octets:
                    tronque = True
                    break
        finally:
            reponse.close()
        entetes = {str(k).lower(): str(v) for k, v in reponse.headers.items()}
        return reponse.status_code, entetes, (time.perf_counter() - debut) * 1000, morceaux, tronque

    @_selon_le_crawl_delay
    def _flux_nu(self, adresse: str, octets: int) -> tuple[int, dict[str, str], float, list[bytes], bool]:
        debut = time.perf_counter()
        morceaux: list[bytes] = []
        tronque = False
        with self._client().stream("GET", adresse) as reponse:
            lu = 0
            for morceau in reponse.iter_bytes():
                morceaux.append(morceau)
                lu += len(morceau)
                if lu > octets:
                    tronque = True
                    break
            entetes = {str(k).lower(): str(v) for k, v in reponse.headers.items()}
            statut = reponse.status_code
        return statut, entetes, (time.perf_counter() - debut) * 1000, morceaux, tronque

    def lire_borne(self, adresse: str, octets: int) -> Reponse:
        """Comme `lire`, mais le corps est lu en flux et jamais au-delà de `octets` (`Reponse.tronque` : il y avait
        plus). Pour un fichier qui vient du site visé (un sitemap) : une réponse énorme ne remplit jamais la mémoire.
        `corps` : les octets reçus ; compressés par le site (`Content-Encoding`), ils arrivent déjà décompressés, et la
        borne les compte tels que lus."""
        verifier_url(adresse, self.hotes_autorises)
        cle = CachePages.cle("GET", adresse, None, octets) if self.cache is not None else None
        if cle is not None and self.cache is not None:
            gardee = self.cache.prendre(cle)
            if gardee is not None:
                if self.compteur is not None:
                    self.compteur.evitee()
                return gardee
        if pages_gardees.rejeu() is not None:
            return self._rejouer(adresse, None, borne=octets)
        if self._transport == NU:
            if self.compteur is not None:
                self.compteur.envoyee()
            statut, entetes, duree_ms, morceaux, tronque = self._flux_nu(adresse, octets)
            pourquoi = refus_du_client_nu(statut, entetes, "")
            if pourquoi is not None:
                self._monter(adresse, statut, pourquoi)
        if self._transport != NU:
            if self.compteur is not None:
                self.compteur.envoyee()
            statut, entetes, duree_ms, morceaux, tronque = self._flux_empreinte(adresse, octets)
        corps = b"".join(morceaux)
        if tronque:
            corps = corps[:octets]
        apercu = "" if corps.startswith(b"\x1f\x8b") else corps[:4000].decode("utf-8", errors="replace")
        rendue = Reponse(statut, adresse, apercu, duree_ms, entetes.get("location"), entetes, corps, tronque)
        self._noter(adresse, rendue, None, corps=corps)
        if cle is not None and self.cache is not None:
            self.cache.garder(cle, rendue)
        return rendue

    def relire(self) -> Reponse | None:
        return None  # pas de JavaScript : la page ne change pas seule

    def description(self) -> dict[str, Any]:
        """La description du moteur (le rapport la garde). Le proxy de sortie n'y est écrit que s'il y en a un :
        masqué (`proxy_environnement.masquer`), jamais avec son identifiant."""
        rendu: dict[str, Any] = {
            "nom": self.nom,
            "impersonate": self._impersonate,
            "perimetre": list(self.hotes_autorises),
            "hotes_recette": list(self.hotes_recette),
        }
        proxy = self._proxys.dire()
        if proxy is not None:
            rendu["proxy"] = proxy
        return rendu


class MoteurPrete:
    """Le moteur rapide d'une commande, prêté à la récolte : `ouvrir` et `fermer` ne font rien (la commande ferme la
    session à la fin), tout le reste est celui du moteur prêté. C'est ainsi que la récolte réutilise la connexion et la
    mémoire des pages du profil et de l'essai."""

    def __init__(self, moteur: MoteurRapide) -> None:
        self._moteur = moteur

    def ouvrir(self) -> None:
        self._moteur.ouvrir()

    def fermer(self) -> None:
        return None

    def __getattr__(self, nom: str) -> Any:
        return getattr(self._moteur, nom)
