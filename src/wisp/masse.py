"""Orchestrateur de scraping de masse pour 1-2 IP.

Problème : récupérer 30 000 pages sur un site protégé par DataDome avec 1-2 adresses IP.
Solution : maximiser le débit en HTTP (rapide) avec rotation d'empreintes TLS et cookies
farmés par navigateur.

Architecture :

    ┌──────────────┐     cookies     ┌──────────────────────┐
    │   Fermier    │ ──────────────► │    StockCookies      │
    │  (navigateur)│                 │ (thread-safe, par    │
    │  résout les  │ ◄────────────── │  hôte)               │
    │  challenges  │   besoin_de_    └──────┬───────────────┘
    └──────────────┘   farming              │
                                            │ tirer()
                                            ▼
    ┌──────────────────────────────────────────────────┐
    │            Workers HTTP (MoteurRapide)            │
    │                                                  │
    │  Worker 1: Chrome 131 / Windows    ──► page 1    │
    │  Worker 2: Firefox 133 / macOS     ──► page 2    │
    │  Worker 3: Safari 18 / macOS       ──► page 3    │
    │  Worker 4: Chrome 128 / Linux      ──► page 4    │
    │  ...                                             │
    │                                                  │
    │  Chaque worker a :                               │
    │  - une empreinte TLS unique (impersonate)        │
    │  - un User-Agent cohérent                        │
    │  - un cookie farmé du stock                      │
    │  - un compteur de requêtes (rotation forcée      │
    │    toutes les N requêtes)                        │
    └──────────────────────────────────────────────────┘

Paramètres clés pour 1-2 IP :
- debit_max_par_ip : 2-5 req/s (au-delà DataDome bloque l'IP)
- rotation_toutes_les : 50-200 requêtes par empreinte
- workers_simultanes : 3-8 (pipelining HTTP)
- ttl_cookie : 300-1800s selon le WAF
"""

from __future__ import annotations

import asyncio
import logging
import random
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Any

from .ferme_cookies import CookieFarme, StockCookies
from .ipv6 import PrefixeIPv6, RotateurIPv6, detecter_prefixe, preparer_rotation
from .profils.empreintes_tls import EmpreinteTLS, PoolEmpreintes, CATALOGUE, FAMILLES_ANTI_DATADOME, entetes_pour_empreinte
from .profils_tls import retour_requete as _retour_tls
from .transport import COOKIES_DE_DEFI

log = logging.getLogger(__name__)


# ── Classification des erreurs réseau ────────────────────────────────────────

def _erreur_transitoire(exc: Exception) -> bool:
    """Vrai pour une erreur réseau transitoire (timeout, reset, DNS) qui justifie
    un retry rapide sans rotation d'empreinte."""
    nom = type(exc).__name__.lower()
    msg = str(exc).lower()
    transitoires = ("timeout", "timed out", "reset by peer", "connection reset",
                    "temporary failure", "name resolution", "broken pipe",
                    "connection refused", "network unreachable", "no route")
    if any(t in nom or t in msg for t in transitoires):
        return True
    if isinstance(exc, (TimeoutError, ConnectionResetError, ConnectionRefusedError, OSError)):
        return True
    return False


def _erreur_tls(exc: Exception) -> bool:
    """Vrai pour une erreur SSL/TLS qui peut indiquer un rejet par fingerprint."""
    msg = str(exc).lower()
    return any(t in msg for t in ("ssl", "tls", "certificate", "handshake", "alert"))


# ── Détection de soft-blocks (HTTP 200 mais contenu WAF) ──────────────────────

_MARQUEURS_SOFTBLOCK = (
    "captcha-delivery.com",           # DataDome challenge
    "geo.captcha-delivery.com",       # DataDome géo-challenge
    "challenges.cloudflare.com",      # Cloudflare JS challenge
    "cf-chl-bypass",                  # Cloudflare challenge bypass token
    "awswafintegration",              # AWS WAF challenge
    "cdn-cgi/challenge-platform",     # Cloudflare managed challenge
    "Just a moment...",               # Cloudflare waiting page
    "_cf_chl_opt",                    # Cloudflare challenge option
    "px-captcha",                     # PerimeterX CAPTCHA
    "perimeterx.com/captcha",         # PerimeterX challenge redirect
    "/_Incapsula_Resource",           # Imperva/Incapsula challenge
    "b]={};b.sr=function",            # Imperva obfuscated challenge JS
    "ak_bmsc",                        # Akamai Bot Manager cookie setup
    "window._phantom",                # Generic headless detection
    "navigator.webdriver",            # WebDriver detection (page-level)
    "turnstile.cloudflare.com",       # Cloudflare Turnstile CAPTCHA
    "cf-turnstile",                   # Cloudflare Turnstile widget
    "ips.js",                         # Kasada bot mitigation
    "/ips.js?",                       # Kasada loader variant
    "rst.js",                         # Shape Security / F5 bot defense
    "_imp_apg_r_",                    # Shape Security cookie
)


def est_soft_block(statut: int, entetes: dict[str, str], html: str, taille_min: int = 1024) -> bool:
    """Détecte un soft-block : réponse HTTP 200/202 qui est en réalité un challenge WAF.

    Critères (un seul suffit) :
    - Marqueur WAF connu dans le body
    - HTTP 202 avec header AWS WAF
    - Body anormalement petit pour une page HTML (< taille_min)
    - Page JS-only : beaucoup de <script> mais quasi aucun texte visible
    - Meta refresh ou noscript redirect (challenge interstitiel)
    """
    if statut == 202 and "x-amzn-waf-action" in entetes:
        return True
    if statut not in (200, 202):
        return False
    corps = html[:5000]
    corps_bas = corps.lower()
    if any(m in corps for m in _MARQUEURS_SOFTBLOCK):
        return True
    if len(html) < taille_min and "<html" in corps_bas:
        return True
    if "<meta http-equiv" in corps_bas and "refresh" in corps_bas and "url=" in corps_bas:
        return True
    if "<noscript" in corps_bas and ("redirect" in corps_bas or "enable javascript" in corps_bas):
        return True
    if "<html" in corps_bas and taille_min <= len(html) < 5000:
        import re
        sans_scripts = re.sub(r"<script[^>]*>.*?</script>", "", corps_bas, flags=re.DOTALL)
        sans_style = re.sub(r"<style[^>]*>.*?</style>", "", sans_scripts, flags=re.DOTALL)
        sans_balises = re.sub(r"<[^>]+>", "", sans_style).strip()
        if len(sans_balises) < 30:
            return True
    return False


def detecter_waf(hote: str, *, proxy: str | None = None, timeout: float = 10.0) -> str | None:
    """Détecte le WAF d'un site en envoyant une requête Chrome.

    Retourne ``"datadome"``, ``"datadome_strict"``, ``"cloudflare"``, ``"cloudflare_strict"``,
    ``"akamai"``, ``"aws_waf"``, ``"perimeterx"``, ``"imperva"``, ``"kasada"``,
    ``"shape"``, ``"reblaze"`` ou ``None``.

    ``datadome_strict`` : le site exige l'exécution de tags.js AVANT de servir du
    contenu (Fnac, Seloger). Différent du DataDome classique (LeBonCoin) où un profil
    TLS non bloqué obtient directement le contenu.
    """
    try:
        from curl_cffi import requests as cr
        kwargs: dict[str, Any] = {"impersonate": "chrome131", "timeout": timeout}
        if proxy:
            kwargs["proxies"] = {"https": proxy, "http": proxy}
        r = cr.get(f"https://{hote}/", **kwargs)
        headers_lower = {k.lower(): v for k, v in r.headers.items()}
        body = r.text[:5000]

        cookies_brut = headers_lower.get("set-cookie", "")
        if "x-datadome" in headers_lower or "captcha-delivery" in body or "datadome" in headers_lower.get("server", "") or "datadome" in cookies_brut.lower():
            # Distinguer DataDome strict : si la réponse est un challenge (403 + peu de contenu)
            # ou si le body ne contient que le loader DataDome (pas de contenu réel)
            est_strict = (
                r.status_code == 403
                or len(r.text) < 2000
                or "dd.js" in body
                or "geo.captcha-delivery" in body
            )
            return "datadome_strict" if est_strict else "datadome"
        cf_mitigated = headers_lower.get("cf-mitigated", "")
        is_cloudflare = "cf-ray" in headers_lower or "cloudflare" in headers_lower.get("server", "")
        if is_cloudflare:
            if cf_mitigated == "challenge" or r.status_code == 403 or "Just a moment" in body:
                return "cloudflare_strict"
            return "cloudflare"
        if "_abck" in cookies_brut or "akamaihd" in body.lower() or "ak_bmsc" in cookies_brut:
            return "akamai"
        if "x-amzn-waf-action" in headers_lower or "awswafintegration" in body.lower():
            return "aws_waf"
        if "_px" in headers_lower.get("set-cookie", "") or "perimeterx" in body.lower():
            return "perimeterx"
        if "x-iinfo" in headers_lower or "incapsula" in body.lower():
            return "imperva"
        if "ips.js" in body or "x-kpsdk-ct" in headers_lower or "x-kpsdk-cd" in headers_lower:
            return "kasada"
        if "rst.js" in body or "_imp_apg_r_" in cookies_brut:
            return "shape"
        if "rbzid" in cookies_brut or "x-rbz-sid" in headers_lower:
            return "reblaze"
    except Exception:
        pass
    return None


def _proxy_avec_famille(proxy: str, famille: str) -> str:
    """Injecte la famille TLS comme username SOCKS5 pour le TCP spoofing.

    ``socks5://192.168.1.51:1080`` + ``safari`` → ``socks5://safari@192.168.1.51:1080``
    Si un username est déjà présent, il est remplacé.
    """
    from urllib.parse import urlparse, urlunparse

    parsed = urlparse(proxy)
    # Remplacer ou ajouter le username
    netloc = f"{famille}@{parsed.hostname}"
    if parsed.port:
        netloc += f":{parsed.port}"
    return urlunparse((parsed.scheme, netloc, parsed.path, "", "", ""))


def moteur_rapide_depuis_empreinte(
    empreinte: EmpreinteTLS,
    hotes: tuple[str, ...],
    *,
    cookie: CookieFarme | None = None,
    timeout: float = 30.0,
    cafile: str | None = None,
    ipv6_source: str | None = None,
    proxy: str | None = None,
    doh_url: str | None = None,
) -> Any:
    """Crée un MoteurRapide configuré avec une empreinte TLS spécifique.

    C'est le pont entre le pool d'empreintes et le moteur HTTP existant :
    - `impersonate` vient de l'empreinte (détermine le JA3/JA4)
    - `entetes` contient le User-Agent et les Client Hints cohérents
    - les cookies farmés sont injectés dans la session
    - `ipv6_source` : adresse IPv6 source pour cette session (rotation IPv6)
    - `proxy` : proxy SOCKS5/HTTP (ex: ``socks5h://192.168.1.51:1080``)

    Import tardif pour éviter les cycles.
    """
    from .rapide import MoteurRapide, EMPREINTE

    entetes = entetes_pour_empreinte(empreinte)

    moteur = MoteurRapide(
        hotes_autorises=hotes,
        hotes_recette=hotes,
        impersonate=empreinte.impersonate,
        timeout=timeout,
        cafile=cafile,
        entetes=entetes,
        transport=EMPREINTE,
        doh_url=doh_url,
    )
    moteur.ouvrir()

    # Proxy SOCKS5 avec TCP spoofing : injecter la famille TLS dans le username
    # Le proxy lit le username pour appliquer le profil TCP/IP cohérent (safari→macOS, chrome→Windows)
    if proxy:
        proxy_url = _proxy_avec_famille(proxy, empreinte.famille)
        moteur.session.proxies = {"https": proxy_url, "http": proxy_url}

    # Rotation IPv6 : lier la session à une adresse source spécifique
    if ipv6_source:
        from curl_cffi import CurlOpt
        moteur.session.curl_options[CurlOpt.INTERFACE] = ipv6_source.encode()

    # Injecter les cookies farmés dans la session curl_cffi, scopés au domaine cible
    if cookie and cookie.frais:
        for nom, valeur in cookie.cookies.items():
            moteur.session.cookies.set(nom, valeur, domain=cookie.hote)

    return moteur


def recevoir_cookies_dans_moteur(moteur: Any, cookie: CookieFarme) -> None:
    """Injecte un cookie farmé dans un moteur rapide déjà ouvert."""
    if not cookie.frais:
        return
    for nom, valeur in cookie.cookies.items():
        moteur.session.cookies.set(nom, valeur, domain=cookie.hote)


@dataclass(frozen=True)
class ConfigMasse:
    """Configuration d'une campagne de scraping de masse."""

    # Débit
    debit_max_par_ip: float = 3.0  # requêtes par seconde par IP (sans IPv6)
    workers_simultanes: int = 4  # workers HTTP en parallèle
    rotation_toutes_les: int = 100  # requêtes avant rotation d'empreinte

    # Cookies
    ttl_cookie_s: float = 1500.0  # durée de vie d'un cookie (25 min, conservateur)
    seuil_refarm: int = 1  # nombre minimum de cookies frais dans le stock

    # Empreintes
    familles_tls: tuple[str, ...] | None = None  # None = toutes
    diversite: int = 10  # fenêtre de non-répétition des empreintes

    # IPv6 — FAILLE PRINCIPALE
    # Avec un préfixe /64, chaque requête vient d'une IP différente.
    # Le débit par IP ne s'applique plus : c'est le serveur distant qui est le goulot.
    prefixe_ipv6: str | None = None  # ex: "2001:db8:abcd:1234::/64"
    ipv6_par_worker: bool = True  # une IPv6 différente par worker (True) ou par requête (False)
    debit_max_ipv6: float = 100.0  # req/s max TOTAL avec IPv6 (pas par IP — chaque req a sa propre IP)

    # HTTP/2 multiplexing — FAILLE #2
    # Certains WAF comptent les connexions TCP, pas les streams HTTP/2.
    # curl_cffi impersonate Chrome = HTTP/2 par défaut. On peut envoyer N requêtes
    # sur 1 connexion TCP : le WAF voit 1 visiteur au lieu de N.
    streams_par_connexion: int = 6  # max de requêtes simultanées par connexion H2

    # Démarrage progressif
    warmup_s: float = 2.0  # délai max entre chaque lancement de worker (0 = tous en même temps)

    # Résilience
    max_echecs_consecutifs: int = 10  # arrêt après N échecs de suite
    pause_apres_challenge_s: float = 30.0  # pause quand un challenge est reçu
    pause_apres_ban_s: float = 300.0  # pause quand un ban est détecté (5 min)

    # WAF — sélection automatique de la stratégie TLS
    # "datadome" → Safari/Firefox seulement (bypass challenge JS)
    # "cloudflare" → toutes familles (IPv6 fait le travail)
    # None → auto-détection au démarrage
    waf: str | None = None

    # Proxy SOCKS5 avec TCP spoofing (ex: "socks5://192.168.1.51:1080")
    # La famille TLS est automatiquement injectée comme username SOCKS5
    # pour que le proxy applique le profil TCP/IP cohérent (safari→macOS TTL 64, chrome→Windows TTL 128)
    proxy: str | None = None

    # Session authentifiée — nom d'une session ouverte (sessions.py)
    # Les cookies du navigateur sont extraits et injectés dans les workers HTTP.
    # Permet le scraping de masse avec un compte connecté (veille, contenu payant).
    session_auth: str | None = None

    # DNS
    doh_url: str | None = None  # DNS-over-HTTPS (ex: "https://dns.google/dns-query")

    # Scraping
    timeout_requete_s: float = 30.0
    tentatives: int = 2
    max_requeue: int = 1  # nombre de remises en file après échec (0 = pas de retry global)

    @property
    def utilise_ipv6(self) -> bool:
        return self.prefixe_ipv6 is not None

    def estimer_duree(self, pages: int, ips: int = 1) -> float:
        """Estimation de la durée en secondes pour `pages` pages avec `ips` IP."""
        if self.utilise_ipv6:
            # Avec IPv6, chaque requête a sa propre IP — le goulot est le serveur
            debit_effectif = min(self.debit_max_ipv6, self.workers_simultanes * self.streams_par_connexion)
        else:
            debit_total = self.debit_max_par_ip * ips
            debit_effectif = min(debit_total, self.workers_simultanes)
        return pages / debit_effectif


@dataclass
class WorkerHTTP:
    """Un worker HTTP avec son empreinte TLS et ses compteurs."""

    id: int
    empreinte: EmpreinteTLS
    ipv6_source: str | None = None  # adresse IPv6 source (rotation)
    cookie: CookieFarme | None = None
    requetes: int = 0
    succes: int = 0
    echecs: int = 0
    challenges: int = 0
    dernier_succes: float = 0.0
    dernier_url_ok: str | None = None
    debut: float = field(default_factory=time.time)

    @property
    def taux_succes(self) -> float:
        return self.succes / self.requetes if self.requetes > 0 else 1.0

    @property
    def doit_tourner(self) -> bool:
        """Vrai si le worker doit changer d'empreinte (rotation préventive)."""
        return False  # géré par le régulateur


@dataclass
class StatsMasse:
    """Statistiques en temps réel d'une campagne."""

    debut: float = field(default_factory=time.time)
    pages_total: int = 0
    pages_ok: int = 0
    pages_echec: int = 0
    challenges: int = 0
    bans: int = 0
    cookies_farmes: int = 0
    rotations: int = 0
    redirections_waf: int = 0
    erreurs_reseau: int = 0
    erreurs_tls: int = 0
    requeues: int = 0
    _debit_fenetre: deque = field(default_factory=lambda: deque(maxlen=100))
    _succes_fenetre: deque = field(default_factory=lambda: deque(maxlen=50))

    @property
    def duree_s(self) -> float:
        return time.time() - self.debut

    @property
    def debit_instantane(self) -> float:
        """Débit en pages/seconde sur les 100 dernières requêtes."""
        if len(self._debit_fenetre) < 2:
            return 0.0
        t = self._debit_fenetre[-1] - self._debit_fenetre[0]
        return len(self._debit_fenetre) / t if t > 0 else 0.0

    @property
    def debit_moyen(self) -> float:
        return self.pages_ok / self.duree_s if self.duree_s > 0 else 0.0

    @property
    def taux_succes(self) -> float:
        return self.pages_ok / self.pages_total if self.pages_total > 0 else 1.0

    @property
    def taux_succes_recent(self) -> float:
        """Taux de succès sur les 50 dernières requêtes (détection de dégradation)."""
        if not self._succes_fenetre:
            return 1.0
        return sum(self._succes_fenetre) / len(self._succes_fenetre)

    def noter_requete(self, succes: bool) -> None:
        self.pages_total += 1
        if succes:
            self.pages_ok += 1
        else:
            self.pages_echec += 1
        self._debit_fenetre.append(time.time())
        self._succes_fenetre.append(1 if succes else 0)

    def rapport(self) -> dict[str, Any]:
        return {
            "duree_s": round(self.duree_s, 1),
            "pages": {"total": self.pages_total, "ok": self.pages_ok, "echec": self.pages_echec},
            "debit": {"instantane": round(self.debit_instantane, 2), "moyen": round(self.debit_moyen, 2)},
            "taux_succes": round(self.taux_succes, 3),
            "taux_succes_recent": round(self.taux_succes_recent, 3),
            "challenges": self.challenges,
            "bans": self.bans,
            "cookies_farmes": self.cookies_farmes,
            "rotations": self.rotations,
            "redirections_waf": self.redirections_waf,
            "erreurs_reseau": self.erreurs_reseau,
            "erreurs_tls": self.erreurs_tls,
            "requeues": self.requeues,
        }


class RegulateurDebit:
    """Régulateur de débit adaptatif par IP.

    Le débit commence au maximum configuré et descend quand des challenges ou des 429
    apparaissent. Il remonte lentement quand tout va bien.

    Inspiré du congestion control TCP (AIMD : Additive Increase, Multiplicative Decrease).
    """

    def __init__(self, debit_max: float, ips: int = 1) -> None:
        self._debit_max = debit_max
        self._ips = ips
        self._debit_actuel = debit_max
        self._debit_min = 0.2  # jamais moins de 1 req / 5s
        self._dernier_envoi = 0.0
        self._verrou = asyncio.Lock()

        # AIMD
        self._augmentation = 0.1  # +0.1 req/s par succès
        self._diminution = 0.5  # /2 sur un challenge

    async def attendre(self) -> None:
        """Attend le prochain slot d'envoi avec jitter humain réaliste.

        Simule un pattern de navigation réel : alternance de rafales rapides
        (clic-clic-clic) et de pauses de lecture (l'utilisateur lit la page).
        """
        async with self._verrou:
            maintenant = time.monotonic()
            intervalle = 1.0 / (self._debit_actuel * self._ips)
            # 15 % de chance d'une pause de lecture (2-5× l'intervalle normal)
            if random.random() < 0.15:
                jitter = random.uniform(2.0, 5.0)
            else:
                # Jitter gaussien ±30 % pour le rythme de base
                jitter = random.gauss(1.0, 0.15)
                jitter = max(0.5, min(1.8, jitter))
            intervalle *= jitter
            attente = max(0, self._dernier_envoi + intervalle - maintenant)
            if attente > 0:
                await asyncio.sleep(attente)
            self._dernier_envoi = time.monotonic()

    def succes(self) -> None:
        """Augmente le débit après un succès (Additive Increase)."""
        self._debit_actuel = min(self._debit_max, self._debit_actuel + self._augmentation)

    def challenge(self) -> None:
        """Réduit le débit après un challenge (Multiplicative Decrease)."""
        self._debit_actuel = max(self._debit_min, self._debit_actuel * self._diminution)
        log.warning("débit réduit à %.1f req/s (challenge)", self._debit_actuel)

    def ban(self) -> None:
        """Réduit le débit au minimum après un ban."""
        self._debit_actuel = self._debit_min
        log.warning("débit réduit au minimum (ban)")

    def adapter_au_taux(self, taux_recent: float) -> None:
        """Réduit le débit si le taux de succès récent est trop bas."""
        if taux_recent < 0.3:
            self._debit_actuel = self._debit_min
            log.warning("taux récent %.0f%% → débit au minimum", taux_recent * 100)
        elif taux_recent < 0.6:
            cible = self._debit_actuel * 0.5
            self._debit_actuel = max(self._debit_min, cible)
            log.warning("taux récent %.0f%% → débit réduit à %.1f req/s", taux_recent * 100, self._debit_actuel)

    @property
    def debit_actuel(self) -> float:
        return self._debit_actuel


class OrchestraMasse:
    """Orchestrateur principal du scraping de masse.

    Usage depuis le code :

        config = ConfigMasse(debit_max_par_ip=3.0, workers_simultanes=4)
        orchestra = OrchestraMasse(config)

        # Les URLs à scraper
        urls = ["https://exemple.com/page/1", ..., "https://exemple.com/page/30000"]

        # Lancement (bloquant)
        resultats = asyncio.run(orchestra.scraper(urls, hote="exemple.com"))

    Usage avec 2 IP (via WISP_PROXY pour la 2e) :

        config = ConfigMasse(debit_max_par_ip=3.0, workers_simultanes=6)
        orchestra = OrchestraMasse(config, ips=2)
    """

    def __init__(self, config: ConfigMasse | None = None, ips: int = 1) -> None:
        self.config = config or ConfigMasse()
        self.pool = self._creer_pool()
        self.stock = StockCookies()
        self.stats = StatsMasse()
        self._workers: list[WorkerHTTP] = []

        # IPv6 : si un préfixe est configuré, chaque requête sort d'une IP différente
        self.rotateur_ipv6: RotateurIPv6 | None = None
        if self.config.prefixe_ipv6:
            prefixe = PrefixeIPv6(self.config.prefixe_ipv6)
            self.rotateur_ipv6 = RotateurIPv6(prefixe)
            # Avec IPv6, le rate limit par IP ne s'applique plus
            debit = self.config.debit_max_ipv6
            log.info(
                "rotation IPv6 activée : %s (/%d, %d bits d'hôte, débit max %d req/s)",
                prefixe.prefixe, prefixe.longueur_prefixe, 128 - prefixe.longueur_prefixe, debit,
            )
        else:
            debit = self.config.debit_max_par_ip

        self.regulateur = RegulateurDebit(debit, ips if not self.config.utilise_ipv6 else 1)
        self._fermier_stealth: Any = None

    # WAFs qui exigent l'exécution de JS pour passer le défi initial
    WAFS_JS_REQUIS = frozenset({"datadome_strict", "cloudflare_strict", "aws_waf", "akamai"})

    def _demarrer_fermier_stealth(self, hote: str) -> None:
        """Démarre un fermier stealth si le WAF l'exige et qu'aucun n'est actif."""
        if self._fermier_stealth is not None:
            return
        waf = self.config.waf
        if waf not in self.WAFS_JS_REQUIS:
            return
        from .ferme_cookies import FermierStealth
        self._fermier_stealth = FermierStealth(
            self.stock, [hote],
            proxy=self.config.proxy,
            intervalle_s=240.0,
            headless=True,
        )
        self._fermier_stealth.demarrer()
        log.info("fermier stealth démarré pour %s (WAF=%s)", hote, waf)

    def _arreter_fermier_stealth(self) -> None:
        if self._fermier_stealth is not None:
            self._fermier_stealth.arreter()
            self._fermier_stealth = None

    def _creer_pool(self) -> PoolEmpreintes:
        """Crée le pool TLS adapté au WAF cible."""
        waf = self.config.waf
        if waf:
            log.info("WAF %s : pool filtré via pour_waf()", waf)
            return PoolEmpreintes.pour_waf(waf)
        if self.config.familles_tls:
            return PoolEmpreintes(familles=self.config.familles_tls, diversite=self.config.diversite)
        return PoolEmpreintes(diversite=self.config.diversite)

    def creer_worker(self, id_worker: int) -> WorkerHTTP:
        """Crée un worker HTTP avec une empreinte TLS unique et une IPv6 dédiée."""
        empreinte = self.pool.tirer()
        ipv6 = self.rotateur_ipv6.suivante() if self.rotateur_ipv6 else None
        worker = WorkerHTTP(id=id_worker, empreinte=empreinte, ipv6_source=ipv6)
        self._workers.append(worker)
        log.info(
            "worker %d : %s (%s)%s",
            id_worker, empreinte.impersonate, empreinte.famille,
            f" via {ipv6}" if ipv6 else "",
        )
        return worker

    def tourner_worker(self, worker: WorkerHTTP, *, griller: bool = False, hote: str = "") -> None:
        """Rotation d'empreinte d'un worker (préventive ou après challenge).

        `griller=True` retire l'ancienne empreinte du pool (elle a reçu un ban).
        """
        ancienne = worker.empreinte
        if griller:
            self.pool.griller(ancienne)
            if self.pool.disponibles <= 1:
                log.warning("pool TLS critique : %d/%d empreintes disponibles",
                            self.pool.disponibles, self.pool.taille)
        # Invalider le cookie grillé dans le stock (les autres workers arrêtent de l'utiliser)
        if griller and worker.cookie:
            self.stock.invalider(worker.cookie)
        worker.empreinte = self.pool.tirer()
        worker.requetes = 0
        # Tenter de récupérer un cookie frais du stock (non bloquant)
        worker.cookie = self.stock.tirer(hote, timeout_s=0.1) if hote else None
        if worker.cookie:
            self.stats.cookies_farmes += 1
        # Rotation IPv6 : nouvelle IP pour le nouveau "visiteur"
        if self.rotateur_ipv6:
            worker.ipv6_source = self.rotateur_ipv6.suivante()
        worker.dernier_url_ok = None
        self.stats.rotations += 1
        log.info(
            "rotation worker %d : %s → %s%s%s",
            worker.id, ancienne.impersonate, worker.empreinte.impersonate,
            " (grillée)" if griller else "",
            f" via {worker.ipv6_source}" if worker.ipv6_source else "",
        )

    def entetes_du_worker(self, worker: WorkerHTTP) -> dict[str, str]:
        """Les en-têtes HTTP cohérents avec l'empreinte du worker."""
        e = worker.empreinte
        # Base minimale — les headers per-family (e.entetes) remplacent Accept,
        # Accept-Language, Sec-CH-UA etc. selon le navigateur imité
        entetes = {
            "User-Agent": e.user_agent,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
            "Accept-Language": "fr-FR,fr;q=0.9,en-US;q=0.8,en;q=0.7",
            "Accept-Encoding": "gzip, deflate, br",
            # Pas de Connection: keep-alive — interdit en HTTP/2 (RFC 7540 §8.1.2.2)
            # et curl_cffi le gère en interne selon le protocole négocié
            "Upgrade-Insecure-Requests": "1",
        }
        # Les headers per-family (Client Hints, Accept-Language spécifique, Priority)
        entetes.update(e.entetes)
        # Cookie de session authentifiée : utiliser le UA du navigateur d'origine
        # (un cookie posé par Chrome 131 envoyé avec un UA Firefox est détectable)
        if worker.cookie and worker.cookie.frais:
            if worker.cookie.user_agent:
                entetes["User-Agent"] = worker.cookie.user_agent
            entetes["Cookie"] = "; ".join(f"{k}={v}" for k, v in worker.cookie.cookies.items())
        return entetes

    def rapport(self) -> dict[str, Any]:
        """Rapport complet de la campagne en cours."""
        rapport = {
            "config": {
                "waf": self.config.waf,
                "workers": self.config.workers_simultanes,
                "proxy": bool(self.config.proxy),
                "session_auth": self.config.session_auth,
                "warmup_s": self.config.warmup_s,
                "doh": bool(self.config.doh_url),
            },
            "stats": self.stats.rapport(),
            "regulateur": {
                "debit_actuel": round(self.regulateur.debit_actuel, 2),
                "debit_max": round(self.regulateur._debit_max, 2),
            },
            "pool": {
                "disponibles": self.pool.disponibles,
                "total": self.pool.taille,
                "grillees": self.pool.taille - self.pool.disponibles,
                "scores": self.pool.classement(),
            },
            "stock": self.stock.stats(),
            "workers": [
                {
                    "id": w.id,
                    "empreinte": w.empreinte.impersonate,
                    "famille": w.empreinte.famille,
                    "ipv6": w.ipv6_source,
                    "requetes": w.requetes,
                    "succes": w.succes,
                    "echecs": w.echecs,
                    "challenges": w.challenges,
                    "taux_succes": round(w.taux_succes, 3),
                }
                for w in self._workers
            ],
        }
        if self.rotateur_ipv6:
            rapport["ipv6"] = {
                "prefixe": self.rotateur_ipv6.prefixe.prefixe,
                "adresses_utilisees": self.rotateur_ipv6.compteur,
                "mode": "par_worker" if self.config.ipv6_par_worker else "par_requete",
            }
        return rapport

    async def _worker_boucle(
        self,
        worker: WorkerHTTP,
        file: asyncio.Queue[tuple[str, int]],
        hotes: tuple[str, ...],
        resultats: dict[str, Any],
    ) -> None:
        """Boucle d'un worker : prend une URL dans la file, la scrape, gère les erreurs."""
        from .rapide import MoteurRapide, EMPREINTE

        # Tenter de récupérer un cookie frais du stock au démarrage
        if worker.cookie is None and hotes:
            cookie_frais = self.stock.tirer(hotes[0], timeout_s=0.1)
            if cookie_frais:
                worker.cookie = cookie_frais
                self.stats.cookies_farmes += 1
                log.info("worker %d : cookie farmé injecté au démarrage", worker.id)

        moteur = moteur_rapide_depuis_empreinte(
            worker.empreinte, hotes,
            cookie=worker.cookie,
            timeout=self.config.timeout_requete_s,
            ipv6_source=worker.ipv6_source,
            proxy=self.config.proxy,
            doh_url=self.config.doh_url,
        )

        echecs_consecutifs = 0
        challenges_consecutifs = 0

        while True:
            try:
                url, n_requeue = file.get_nowait()
            except asyncio.QueueEmpty:
                break

            # En mode par_requete, chaque requête utilise une IPv6 différente
            if self.rotateur_ipv6 and not self.config.ipv6_par_worker:
                nouvelle_ip = self.rotateur_ipv6.suivante()
                from curl_cffi import CurlOpt
                moteur.session.curl_options[CurlOpt.INTERFACE] = nouvelle_ip.encode()

            # Vérification proactive de la fraîcheur du cookie WAF
            if worker.cookie and not worker.cookie.frais:
                log.info("cookie expiré worker %d (âge=%.0fs) → renouvellement", worker.id, worker.cookie.age_s)
                worker.cookie = self.stock.tirer(hotes[0], timeout_s=0.1) if hotes else None
                if worker.cookie:
                    self.stats.cookies_farmes += 1
                    moteur.fermer()
                    moteur = moteur_rapide_depuis_empreinte(
                        worker.empreinte, hotes,
                        cookie=worker.cookie,
                        timeout=self.config.timeout_requete_s,
                        ipv6_source=worker.ipv6_source,
                        proxy=self.config.proxy,
                        doh_url=self.config.doh_url,
                    )

            await self.regulateur.attendre()

            for tentative in range(self.config.tentatives):
                try:
                    entetes_req = {}
                    if worker.dernier_url_ok:
                        entetes_req["Referer"] = worker.dernier_url_ok
                        entetes_req["Sec-Fetch-Site"] = "same-origin"
                    # Cohérence cookie/UA : un cookie posé par Chrome envoyé avec un UA
                    # Firefox est un signal de détection WAF instantané
                    if worker.cookie and worker.cookie.frais and worker.cookie.user_agent:
                        entetes_req["User-Agent"] = worker.cookie.user_agent
                    from urllib.parse import urljoin, urlsplit
                    if self.config.hotes:
                        hotes_ok = frozenset(h.lower().rstrip(".") for h in self.config.hotes)
                    else:
                        hote_origine = (urlsplit(url).hostname or "").lower().rstrip(".")
                        hotes_ok = frozenset({hote_origine}) if hote_origine else frozenset()
                    url_courante = url
                    reponse = await asyncio.to_thread(
                        moteur.session.get, url_courante, timeout=self.config.timeout_requete_s,
                        headers=entetes_req if entetes_req else None,
                        allow_redirects=False,
                    )
                    url_finale = url
                    nb_redir = 0
                    redirect_bloque = False
                    while reponse.status_code in (301, 302, 303, 307, 308) and nb_redir < 5:
                        location = reponse.headers.get("location", "")
                        if not location:
                            break
                        destination = urljoin(url_courante, location)
                        parts = urlsplit(destination)
                        if parts.scheme not in ("http", "https"):
                            log.warning("redirect protocole interdit : %s (worker %d)", parts.scheme, worker.id)
                            redirect_bloque = True
                            break
                        if not parts.hostname:
                            log.warning("redirect sans hôte bloqué (worker %d)", worker.id)
                            redirect_bloque = True
                            break
                        if (parts.hostname or "").lower().rstrip(".") not in hotes_ok:
                            log.warning(
                                "redirect cross-host bloqué : %s → %s (worker %d)",
                                url, parts.hostname, worker.id,
                            )
                            self.stats.redirections_waf += 1
                            self.stats.challenges += 1
                            worker.challenges += 1
                            challenges_consecutifs += 1
                            redirect_bloque = True
                            break
                        url_courante = destination
                        reponse = await asyncio.to_thread(
                            moteur.session.get, url_courante,
                            timeout=self.config.timeout_requete_s,
                            headers=entetes_req if entetes_req else None,
                            allow_redirects=False,
                        )
                        url_finale = url_courante
                        nb_redir += 1
                    if redirect_bloque or reponse.status_code in (301, 302, 303, 307, 308):
                        continue
                    worker.requetes += 1

                    # Détection d'expiration de session authentifiée (redirection vers login)
                    if self.config.session_auth and url_finale != url:
                        from .sessions import detecter_redirect_login
                        if detecter_redirect_login(url_finale):
                            log.warning(
                                "session %r expirée : redirection vers login %s (worker %d)",
                                self.config.session_auth, url_finale, worker.id,
                            )
                            self.stats.challenges += 1
                            worker.challenges += 1
                            challenges_consecutifs += 3  # forcer rotation immédiate
                            continue

                    if reponse.status_code in (200, 202) and est_soft_block(
                        reponse.status_code,
                        {k.lower(): v for k, v in reponse.headers.items()},
                        reponse.text,
                    ):
                        log.warning("soft-block détecté sur %s (worker %d)", url, worker.id)
                        worker.challenges += 1
                        self.stats.challenges += 1
                        self.regulateur.challenge()
                        self.pool.noter(worker.empreinte, False)
                        _retour_tls(worker.empreinte.impersonate, hotes[0], 403, dict(reponse.headers), reponse.text)
                        challenges_consecutifs += 1
                        if challenges_consecutifs >= 2:
                            self.tourner_worker(worker, griller=challenges_consecutifs >= 3, hote=hotes[0])
                            moteur.fermer()
                            moteur = moteur_rapide_depuis_empreinte(
                                worker.empreinte, hotes,
                                cookie=worker.cookie,
                                timeout=self.config.timeout_requete_s,
                                ipv6_source=worker.ipv6_source,
                                proxy=self.config.proxy,
                                doh_url=self.config.doh_url,
                            )
                            challenges_consecutifs = 0
                        else:
                            await asyncio.sleep(self.config.pause_apres_challenge_s)

                    elif reponse.status_code == 200:
                        worker.succes += 1
                        self.stats.noter_requete(True)
                        self.regulateur.succes()
                        self.pool.noter(worker.empreinte, True)
                        _retour_tls(worker.empreinte.impersonate, hotes[0], 200, dict(reponse.headers), reponse.text)
                        resultats[url] = reponse.text
                        echecs_consecutifs = 0
                        challenges_consecutifs = 0
                        worker.dernier_url_ok = url
                        break

                    elif reponse.status_code == 403:
                        worker.challenges += 1
                        self.stats.challenges += 1
                        self.regulateur.challenge()
                        self.pool.noter(worker.empreinte, False)
                        _retour_tls(worker.empreinte.impersonate, hotes[0], 403, dict(reponse.headers), reponse.text)
                        challenges_consecutifs += 1
                        if challenges_consecutifs >= 2:
                            griller = challenges_consecutifs >= 3
                            log.info("rotation après %d challenges (worker %d)", challenges_consecutifs, worker.id)
                            self.tourner_worker(worker, griller=griller, hote=hotes[0])
                            moteur.fermer()
                            moteur = moteur_rapide_depuis_empreinte(
                                worker.empreinte, hotes,
                                cookie=worker.cookie,
                                timeout=self.config.timeout_requete_s,
                                ipv6_source=worker.ipv6_source,
                                proxy=self.config.proxy,
                                doh_url=self.config.doh_url,
                            )
                            challenges_consecutifs = 0
                        else:
                            await asyncio.sleep(self.config.pause_apres_challenge_s)

                    elif reponse.status_code == 429:
                        self.regulateur.challenge()
                        self.pool.noter(worker.empreinte, False)
                        _retour_tls(worker.empreinte.impersonate, hotes[0], 429, dict(reponse.headers), reponse.text)
                        log.warning("429 sur %s (worker %d), rotation", url, worker.id)
                        self.tourner_worker(worker, hote=hotes[0])
                        moteur.fermer()
                        moteur = moteur_rapide_depuis_empreinte(
                            worker.empreinte, hotes,
                            cookie=worker.cookie,
                            timeout=self.config.timeout_requete_s,
                            ipv6_source=worker.ipv6_source,
                            proxy=self.config.proxy,
                            doh_url=self.config.doh_url,
                        )
                        challenges_consecutifs = 0
                        await asyncio.sleep(self.config.pause_apres_challenge_s * 2)

                    else:
                        worker.echecs += 1
                        self.stats.noter_requete(False)
                        echecs_consecutifs += 1

                except Exception as e:
                    worker.echecs += 1
                    self.stats.noter_requete(False)
                    echecs_consecutifs += 1
                    if _erreur_tls(e):
                        self.stats.erreurs_tls += 1
                        log.warning("erreur TLS worker %d sur %s : %s — rotation d'empreinte", worker.id, url, e)
                        self.pool.noter(worker.empreinte, False)
                        self.tourner_worker(worker, hote=hotes[0])
                        moteur.fermer()
                        moteur = moteur_rapide_depuis_empreinte(
                            worker.empreinte, hotes,
                            cookie=worker.cookie,
                            timeout=self.config.timeout_requete_s,
                            ipv6_source=worker.ipv6_source,
                            proxy=self.config.proxy,
                            doh_url=self.config.doh_url,
                        )
                        challenges_consecutifs = 0
                    elif _erreur_transitoire(e):
                        self.stats.erreurs_reseau += 1
                        log.debug("erreur transitoire worker %d sur %s (tentative %d/%d) : %s",
                                  worker.id, url, tentative + 1, self.config.tentatives, e)
                    else:
                        log.debug("erreur worker %d sur %s (tentative %d/%d) : %s",
                                  worker.id, url, tentative + 1, self.config.tentatives, e)
                    if tentative < self.config.tentatives - 1:
                        delai = 0.5 if _erreur_transitoire(e) else min(2 ** tentative, 8)
                        await asyncio.sleep(delai)
            else:
                # Tentatives épuisées
                if url not in resultats:
                    if n_requeue < self.config.max_requeue:
                        await file.put((url, n_requeue + 1))
                        self.stats.requeues += 1
                        log.info("URL remise en file (requeue %d/%d, worker %d) : %s",
                                 n_requeue + 1, self.config.max_requeue, worker.id, url)
                    else:
                        self.stats.pages_echec += 1
                        log.warning("URL perdue après %d tentatives × %d passes (worker %d) : %s",
                                    self.config.tentatives, n_requeue + 1, worker.id, url)

            # Rotation préventive toutes les N requêtes
            if worker.requetes >= self.config.rotation_toutes_les:
                self.tourner_worker(worker, hote=hotes[0])
                moteur.fermer()
                moteur = moteur_rapide_depuis_empreinte(
                    worker.empreinte, hotes,
                    cookie=worker.cookie,
                    timeout=self.config.timeout_requete_s,
                    ipv6_source=worker.ipv6_source,
                    proxy=self.config.proxy,
                    doh_url=self.config.doh_url,
                )

            # Adaptation du débit au taux de succès récent
            if self.stats.pages_total > 0 and self.stats.pages_total % 20 == 0:
                self.regulateur.adapter_au_taux(self.stats.taux_succes_recent)

            # Arrêt de sécurité
            if echecs_consecutifs >= self.config.max_echecs_consecutifs:
                log.error("worker %d : %d échecs consécutifs, arrêt", worker.id, echecs_consecutifs)
                break

        moteur.fermer()

    async def scraper(self, urls: list[str], hote: str) -> dict[str, Any]:
        """Lance le scraping de masse.

        Args:
            urls: Liste d'URLs à scraper
            hote: Nom d'hôte cible (pour l'autorisation MoteurRapide)

        Returns:
            Dictionnaire {url: contenu_html} pour les pages récupérées avec succès
        """
        hotes = (hote,)
        file: asyncio.Queue[tuple[str, int]] = asyncio.Queue()
        for url in urls:
            await file.put((url, 0))

        resultats: dict[str, Any] = {}

        # Auto-détection WAF si non spécifié
        if not self.config.waf and not self.config.familles_tls:
            waf_detecte = detecter_waf(hote, proxy=self.config.proxy, timeout=self.config.timeout_requete_s)
            if waf_detecte:
                log.info("WAF auto-détecté pour %s : %s", hote, waf_detecte)
                self.config.waf = waf_detecte
                self.pool = PoolEmpreintes.pour_waf(waf_detecte)

        # Créer les workers
        workers = [self.creer_worker(i) for i in range(self.config.workers_simultanes)]

        # Injecter les cookies de session authentifiée si configurée
        if self.config.session_auth:
            from .sessions import cookies_pour_masse, session_ouverte

            session = session_ouverte(self.config.session_auth)
            if session is None:
                log.warning("session %r non ouverte — scraping sans cookies de session", self.config.session_auth)
            else:
                try:
                    cookie_auth = cookies_pour_masse(session, hote)
                    for w in workers:
                        w.cookie = cookie_auth
                    self.stock.deposer(cookie_auth)
                    log.info("cookies de session %r injectés (%d cookies pour %s)", session.nom, len(cookie_auth.cookies), hote)
                except Exception as exc:
                    log.warning("extraction cookies session %r : %s", self.config.session_auth, exc)

        # Fermier stealth pour les WAFs qui exigent du JS
        self._demarrer_fermier_stealth(hote)

        log.info(
            "lancement : %d URLs, %d workers%s%s%s",
            len(urls), len(workers),
            f", IPv6 {self.rotateur_ipv6.prefixe.prefixe}" if self.rotateur_ipv6 else "",
            f", session {self.config.session_auth!r}" if self.config.session_auth else "",
            f", fermier stealth" if self._fermier_stealth else "",
        )

        # Démarrage progressif : échelonner les workers pour éviter un burst
        taches: list[asyncio.Task[None]] = []
        delai_entre_workers = min(self.config.warmup_s, 10.0 / max(len(workers), 1))
        for i, w in enumerate(workers):
            taches.append(asyncio.create_task(self._worker_boucle(w, file, hotes, resultats)))
            if i < len(workers) - 1:
                await asyncio.sleep(delai_entre_workers)
        try:
            await asyncio.gather(*taches)
        finally:
            self._arreter_fermier_stealth()

        log.info(
            "terminé : %d/%d pages (%d challenges, %d bans, %d redir. WAF, "
            "%d err. réseau, %d err. TLS, %d requeues) "
            "en %.1fs — %.1f p/s — taux récent %.0f%% — %d rotations — %d cookies farmés",
            self.stats.pages_ok, self.stats.pages_total,
            self.stats.challenges, self.stats.bans, self.stats.redirections_waf,
            self.stats.erreurs_reseau, self.stats.erreurs_tls, self.stats.requeues,
            self.stats.duree_s, self.stats.debit_moyen,
            self.stats.taux_succes_recent * 100,
            self.stats.rotations, self.stats.cookies_farmes,
        )
        return resultats
