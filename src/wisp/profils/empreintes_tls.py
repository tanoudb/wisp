"""Pool d'empreintes TLS pour le scraping de masse avec peu d'IP.

Chaque empreinte lie un `impersonate` de curl_cffi à un User-Agent et des en-têtes
cohérents. DataDome, Cloudflare et Akamai corrèlent le JA3/JA4 (produit par `impersonate`)
au User-Agent et aux Client Hints : une incohérence (JA3 de Firefox + UA de Chrome) est
un signal fort de bot. Ce module garantit la cohérence.

Avec 1-2 IP, la rotation d'empreintes fait croire que les requêtes viennent de navigateurs
différents. Chaque session HTTP tire une empreinte et la garde pour toute sa vie.

Familles disponibles (curl_cffi 0.17.1+) :
- Chrome : 131, 136, 142, 145, 146, 150, 151, 151_macos, 152, 152_macos
- Firefox : 133, 135, 144, 147, 153, 154, 155
- Safari : 18_0, 18_0_ios, 18_4, 18_4_ios, 26_0, 26_0_ios, 27_0, 27_0_ios
- Edge : 99, 101
- Tor : 145

Failles WAF (découvertes 2026-12-18, proxy SOCKS5 + TCP spoofing) :
- DataDome : Safari 18+ et Firefox passent sans challenge JS (LeBonCoin 18/25 OK).
  Les vieilles versions Safari (15, 17) sont bloquées. Nécessite TCP spoofing macOS
  quand le trafic passe par un proxy Linux (sinon incohérence TCP/TLS détectée).
- Cloudflare : tous les fingerprints passent avec rotation IPv6 (Cdiscount 200/200).
"""

from __future__ import annotations

import random
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class EmpreinteTLS:
    """Une empreinte TLS complète : impersonate + en-têtes cohérents."""

    impersonate: str
    famille: str  # chrome, firefox, safari, edge
    user_agent: str
    entetes: dict[str, str] = field(default_factory=dict)
    poids: float = 1.0  # poids de sélection (les récentes ont un poids plus élevé)


# En-têtes HTTP par famille de navigateur (navigation standard vers une page HTML).
# L'ordre et le contenu diffèrent entre navigateurs : un WAF les compare au JA3/JA4.
ENTETES_NAVIGATION: dict[str, dict[str, str]] = {
    "chrome": {
        "Cache-Control": "max-age=0",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,image/apng,*/*;q=0.8,application/signed-exchange;v=b3;q=0.7",
        "Accept-Language": "fr-FR,fr;q=0.9,en-US;q=0.8,en;q=0.7",
        "Accept-Encoding": "gzip, deflate, br, zstd",
        "Upgrade-Insecure-Requests": "1",
        "Sec-Fetch-Dest": "document",
        "Sec-Fetch-Mode": "navigate",
        "Sec-Fetch-Site": "none",
        "Sec-Fetch-User": "?1",
        "Priority": "u=0, i",
    },
    "firefox": {
        "Cache-Control": "max-age=0",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,image/png,image/svg+xml,*/*;q=0.8",
        "Accept-Language": "fr,fr-FR;q=0.8,en-US;q=0.5,en;q=0.3",
        "Accept-Encoding": "gzip, deflate, br, zstd",
        "Upgrade-Insecure-Requests": "1",
        "Sec-Fetch-Dest": "document",
        "Sec-Fetch-Mode": "navigate",
        "Sec-Fetch-Site": "none",
        "Sec-Fetch-User": "?1",
    },
    "safari": {
        "Cache-Control": "max-age=0",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "fr-FR,fr;q=0.9",
        "Accept-Encoding": "gzip, deflate, br",
        "Upgrade-Insecure-Requests": "1",
    },
    "edge": {
        "Cache-Control": "max-age=0",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,image/apng,*/*;q=0.8,application/signed-exchange;v=b3;q=0.7",
        "Accept-Language": "fr-FR,fr;q=0.9,en-US;q=0.8,en;q=0.7",
        "Accept-Encoding": "gzip, deflate, br, zstd",
        "Upgrade-Insecure-Requests": "1",
        "Sec-Fetch-Dest": "document",
        "Sec-Fetch-Mode": "navigate",
        "Sec-Fetch-Site": "none",
        "Sec-Fetch-User": "?1",
        "Priority": "u=0, i",
    },
}


def entetes_pour_empreinte(empreinte: "EmpreinteTLS") -> dict[str, str]:
    """Construit les en-têtes HTTP cohérents avec le profil TLS complet."""
    base = dict(ENTETES_NAVIGATION.get(empreinte.famille, ENTETES_NAVIGATION["chrome"]))
    base["User-Agent"] = empreinte.user_agent
    base.update(empreinte.entetes)
    return base


# ── Sec-CH-UA dynamique (algorithme Chromium réel) ─────────────────────────────

_GREASY_BRANDS = [
    (" Not;A Brand", "8"),
    (" Not A;Brand", "99"),
    ("Not)A;Brand", "24"),
]

_BRAND_ORDERS = [
    (0, 1, 2),  # greasy, browser, chromium
    (1, 0, 2),  # browser, greasy, chromium
    (1, 2, 0),  # browser, chromium, greasy
]


def _sec_ch_ua(version: int, browser: str = "Google Chrome") -> str:
    greasy_name, greasy_ver = _GREASY_BRANDS[version % len(_GREASY_BRANDS)]
    brands = [
        (greasy_name, greasy_ver),
        (browser, str(version)),
        ("Chromium", str(version)),
    ]
    order = _BRAND_ORDERS[version % len(_BRAND_ORDERS)]
    ordered = [brands[i] for i in order]
    return ", ".join(f'"{name}";v="{ver}"' for name, ver in ordered)


# ── Chrome ──────────────────────────────────────────────────────────────────────

def _chrome(version: int, impersonate: str, poids: float = 1.0) -> EmpreinteTLS:
    ua = (
        f"Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        f"(KHTML, like Gecko) Chrome/{version}.0.0.0 Safari/537.36"
    )
    return EmpreinteTLS(
        impersonate=impersonate,
        famille="chrome",
        user_agent=ua,
        entetes={
            "Sec-CH-UA": _sec_ch_ua(version),
            "Sec-CH-UA-Mobile": "?0",
            "Sec-CH-UA-Platform": '"Windows"',
        },
        poids=poids,
    )


def _chrome_mac(version: int, impersonate: str, poids: float = 1.0) -> EmpreinteTLS:
    ua = (
        f"Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
        f"(KHTML, like Gecko) Chrome/{version}.0.0.0 Safari/537.36"
    )
    return EmpreinteTLS(
        impersonate=impersonate,
        famille="chrome",
        user_agent=ua,
        entetes={
            "Sec-CH-UA": _sec_ch_ua(version),
            "Sec-CH-UA-Mobile": "?0",
            "Sec-CH-UA-Platform": '"macOS"',
        },
        poids=poids,
    )


def _chrome_linux(version: int, impersonate: str, poids: float = 1.0) -> EmpreinteTLS:
    ua = (
        f"Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
        f"(KHTML, like Gecko) Chrome/{version}.0.0.0 Safari/537.36"
    )
    return EmpreinteTLS(
        impersonate=impersonate,
        famille="chrome",
        user_agent=ua,
        entetes={
            "Sec-CH-UA": _sec_ch_ua(version),
            "Sec-CH-UA-Mobile": "?0",
            "Sec-CH-UA-Platform": '"Linux"',
        },
        poids=poids,
    )


# ── Firefox ─────────────────────────────────────────────────────────────────────

def _firefox(version: int, impersonate: str, poids: float = 1.0) -> EmpreinteTLS:
    ua = f"Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:{version}.0) Gecko/20100101 Firefox/{version}.0"
    return EmpreinteTLS(
        impersonate=impersonate,
        famille="firefox",
        user_agent=ua,
        entetes={},
        poids=poids,
    )


def _firefox_mac(version: int, impersonate: str, poids: float = 1.0) -> EmpreinteTLS:
    ua = f"Mozilla/5.0 (Macintosh; Intel Mac OS X 10.15; rv:{version}.0) Gecko/20100101 Firefox/{version}.0"
    return EmpreinteTLS(
        impersonate=impersonate,
        famille="firefox",
        user_agent=ua,
        entetes={},
        poids=poids,
    )


# ── Safari ──────────────────────────────────────────────────────────────────────

def _safari(version_courte: str, webkit: str, impersonate: str, poids: float = 1.0) -> EmpreinteTLS:
    ua = (
        f"Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/{webkit} "
        f"(KHTML, like Gecko) Version/{version_courte} Safari/{webkit}"
    )
    return EmpreinteTLS(
        impersonate=impersonate,
        famille="safari",
        user_agent=ua,
        entetes={},
        poids=poids,
    )


def _safari_ios(version_courte: str, webkit: str, impersonate: str, poids: float = 1.0) -> EmpreinteTLS:
    ua = (
        f"Mozilla/5.0 (iPhone; CPU iPhone OS 17_2 like Mac OS X) AppleWebKit/{webkit} "
        f"(KHTML, like Gecko) Version/{version_courte} Mobile/15E148 Safari/{webkit}"
    )
    return EmpreinteTLS(
        impersonate=impersonate,
        famille="safari",
        user_agent=ua,
        entetes={},
        poids=poids,
    )


# ── Edge ────────────────────────────────────────────────────────────────────────

def _edge(version: int, impersonate: str, poids: float = 1.0) -> EmpreinteTLS:
    ua = (
        f"Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        f"(KHTML, like Gecko) Chrome/{version}.0.0.0 Safari/537.36 Edg/{version}.0.0.0"
    )
    return EmpreinteTLS(
        impersonate=impersonate,
        famille="edge",
        user_agent=ua,
        entetes={
            "Sec-CH-UA": _sec_ch_ua(version, browser="Microsoft Edge"),
            "Sec-CH-UA-Mobile": "?0",
            "Sec-CH-UA-Platform": '"Windows"',
        },
        poids=poids,
    )


# ── Le catalogue complet ────────────────────────────────────────────────────────
# Poids : les versions récentes ont un poids plus élevé (plus crédibles, plus fréquentes
# dans la population réelle). Les vieilles versions sont gardées pour la diversité.

CATALOGUE: list[EmpreinteTLS] = [
    # Chrome Windows (versions récentes, poids élevé)
    _chrome(152, "chrome152", 5.0),
    _chrome(151, "chrome151", 4.0),
    _chrome(150, "chrome150", 3.0),
    _chrome(146, "chrome146", 2.5),
    _chrome(145, "chrome145", 2.0),
    _chrome(142, "chrome142", 1.5),
    _chrome(136, "chrome136", 1.0),
    _chrome(131, "chrome131", 0.8),
    # Chrome macOS
    _chrome_mac(152, "chrome152_macos", 4.0),
    _chrome_mac(151, "chrome151_macos", 3.0),
    _chrome_mac(136, "chrome136", 1.0),
    _chrome_mac(131, "chrome131", 0.5),
    # Chrome Linux
    _chrome_linux(152, "chrome152", 2.0),
    _chrome_linux(146, "chrome146", 1.0),
    # Firefox Windows (récentes)
    _firefox(155, "firefox155", 5.0),
    _firefox(154, "firefox154", 4.0),
    _firefox(153, "firefox153", 3.0),
    _firefox(147, "firefox147", 2.0),
    _firefox(144, "firefox144", 1.5),
    _firefox(135, "firefox135", 1.0),
    _firefox(133, "firefox133", 0.5),
    # Firefox macOS
    _firefox_mac(155, "firefox155", 3.0),
    _firefox_mac(153, "firefox153", 2.0),
    _firefox_mac(144, "firefox144", 1.0),
    # Safari macOS (versions récentes — les 15.x/17.x sont bloquées par DataDome)
    _safari("27.0", "605.1.15", "safari270", 5.0),
    _safari("26.0", "605.1.15", "safari260", 4.0),
    _safari("18.4", "605.1.15", "safari184", 3.0),
    _safari("18.0", "605.1.15", "safari18_0", 2.0),
    # Safari iOS
    _safari_ios("27.0", "605.1.15", "safari270_ios", 4.0),
    _safari_ios("26.0", "605.1.15", "safari260_ios", 3.0),
    _safari_ios("18.4", "605.1.15", "safari184_ios", 2.5),
    _safari_ios("18.0", "605.1.15", "safari18_0_ios", 2.0),
    # Edge Windows
    _edge(101, "edge101", 1.0),
    _edge(99, "edge99", 0.5),
]


FAMILLES_ANTI_DATADOME: tuple[str, ...] = ("firefox", "safari")
"""Familles qui passent le mieux contre DataDome (relaxé, avec IPv6)."""

PROFILS_BLOQUES_DATADOME: tuple[str, ...] = ("chrome", "chrome136", "chrome142", "chrome152", "edge")
"""Profils curl_cffi systématiquement bloqués par DataDome."""

# ── Résultats WAF réels (2026-12-19, proxy SOCKS5 IPv6 + rotation) ────────────
# Chaque entrée : WAF → {fingerprint_OK, fingerprint_KO, bypass, notes}
# Testés avec socks5h://chrome@192.168.1.51:1080 (rotation IPv6 /56 Livebox)

FAILLES_WAF: dict[str, dict[str, Any]] = {
    "cloudflare": {
        "bypass": "ipv6_rotation",
        "taux": 1.0,
        "familles_ok": ("chrome", "firefox", "safari", "edge"),
        "notes": (
            "Toutes empreintes passent avec rotation IPv6. "
            "Zalando 3/3 profils OK. Cdiscount 3/3 OK. Idealista firefox/safari OK, chrome bloqué."
        ),
    },
    "cloudflare_strict": {
        "bypass": "ipv6_rotation + profil_correct",
        "taux": 0.7,
        "familles_ok": ("firefox", "safari"),
        "profils_ko": ("chrome", "chrome131", "chrome136", "chrome142", "chrome145",
                        "chrome146", "chrome150", "chrome151", "chrome152", "edge"),
        "notes": (
            "Cloudflare Managed Challenge (cf-mitigated: challenge). "
            "Vinted : Firefox155/Safari passent, tous Chrome bloqués. "
            "Idealista : Firefox/Safari OK, Chrome bloqué."
        ),
    },
    "datadome": {
        "bypass": "ipv6_rotation + profil_correct",
        "taux": 0.85,
        "familles_ok": ("chrome", "firefox", "safari"),
        "familles_ko": ("edge",),
        "profils_ok": ("chrome131", "chrome145", "chrome146", "chrome150", "chrome151",
                       "firefox133", "firefox135", "firefox153", "firefox155", "safari"),
        "profils_ko": ("chrome", "chrome136", "chrome142", "chrome152", "edge", "firefox147", "firefox144"),
        "notes": (
            "Avec IPv6 : LeBonCoin 50/50 163 req/min 0 blocage (chrome131). "
            "Vinted firefox155/safari OK, chrome131 bloqué. "
            "ATTENTION : DataDome strict (Fnac, Seloger) bloque TOUT sans exécution JS "
            "(header x-datadome-log: Validate response status code). "
            "Défaut chrome → chrome131 : le profil 'chrome' est bloqué partout."
        ),
    },
    "datadome_strict": {
        "bypass": "navigateur_stealth",
        "taux": 0.0,
        "familles_ok": (),
        "familles_ko": ("chrome", "firefox", "safari", "edge"),
        "sites": ("fnac.com", "seloger.com"),
        "notes": (
            "Mode strict DataDome : validation côté serveur avant chaque réponse. "
            "Le cookie forgé par le solver headless est accepté (API 200) mais "
            "la confiance est insuffisante. Nécessite navigateur stealth ou "
            "solver avec signaux complets (91 manquants pour v5.11.2)."
        ),
    },
    "akamai": {
        "bypass": "aucun_http",
        "taux": 0.0,
        "familles_ok": (),
        "familles_ko": ("chrome", "firefox", "safari", "edge"),
        "notes": (
            "Nike retourne HTTP 200 mais le body est un SPA vide (challenge Akamai). "
            "Sandbox V8 (PyMiniRacer + web-re-toolkit) ou navigateur stealth nécessaire."
        ),
    },
    "aws_waf": {
        "bypass": "navigateur_stealth",
        "taux": 0.0,
        "familles_ok": (),
        "familles_ko": ("chrome", "firefox", "safari", "edge"),
        "notes": (
            "Booking et Amazon : HTTP 202 + x-amzn-waf-action: challenge. "
            "Le challenge JS est obligatoire, ni TLS ni headers ne suffisent. "
            "Nécessite navigateur stealth."
        ),
        "endpoints_ok": {
            "amazon.fr": ["/dp/", "/gp/product/", "/robots.txt"],
            "booking.com": ["/dealspage", "/robots.txt"],
        },
        "endpoints_ko": {
            "amazon.fr": ["/", "/s?", "/gp/bestsellers/"],
            "booking.com": ["/", "/hotel/", "/searchresults", "/city/", "/region/"],
        },
    },
}


class PoolEmpreintes:
    """Pool d'empreintes avec sélection pondérée et suivi de santé.

    Chaque empreinte tirée est unique dans la fenêtre glissante `diversite` : on ne tire
    pas deux fois la même empreinte avant d'en avoir tiré `diversite` autres. Cela maximise
    la diversité vue par le WAF sur une même IP.
    """

    def __init__(
        self,
        catalogue: list[EmpreinteTLS] | None = None,
        *,
        familles: tuple[str, ...] | None = None,
        diversite: int = 10,
        graine: int | None = None,
    ) -> None:
        source = catalogue or CATALOGUE
        if familles:
            source = [e for e in source if e.famille in familles]
        if not source:
            raise ValueError("aucune empreinte dans le pool après filtrage")
        self._catalogue = list(source)
        self._diversite = min(diversite, len(self._catalogue) - 1)
        self._recentes: deque[int] = deque(maxlen=max(self._diversite, 1))
        self._grillees: set[int] = set()
        self._grillees_a: dict[int, float] = {}  # index → timestamp du gril
        self._cooldown_s = 300.0  # 5 min avant dégel automatique
        self._scores: dict[int, tuple[int, int]] = {}
        self._alea = random.Random(graine)

    @classmethod
    def pour_datadome(cls, *, graine: int | None = None) -> "PoolEmpreintes":
        """Pool restreint Safari/Firefox — bypass le challenge DataDome."""
        return cls(familles=FAMILLES_ANTI_DATADOME, graine=graine)

    @classmethod
    def pour_cloudflare(cls, *, graine: int | None = None) -> "PoolEmpreintes":
        """Pool complet — tous les fingerprints passent Cloudflare avec IPv6."""
        return cls(graine=graine)

    @classmethod
    def pour_waf(cls, waf: str, *, graine: int | None = None) -> "PoolEmpreintes":
        """Sélection automatique du pool selon le WAF détecté."""
        config = FAILLES_WAF.get(waf, {})
        familles_ok = config.get("familles_ok")
        profils_ko = set(config.get("profils_ko", ()))
        source = CATALOGUE
        if familles_ok:
            source = [e for e in source if e.famille in familles_ok]
        if profils_ko:
            source = [e for e in source if e.impersonate not in profils_ko]
        return cls(catalogue=source or None, graine=graine)

    def tirer(self) -> EmpreinteTLS:
        """Tire une empreinte pondérée, en évitant les récentes et les grillées.

        Les poids sont ajustés par le score de succès adaptatif : une empreinte
        qui réussit souvent est favorisée, une qui échoue est pénalisée.
        Auto-dégel après cooldown ; fallback sur la moins mauvaise si tout est grillé.
        """
        self._degeler_expirees()
        candidats = [
            (i, e) for i, e in enumerate(self._catalogue)
            if i not in self._recentes and i not in self._grillees
        ]
        if not candidats:
            candidats = [
                (i, e) for i, e in enumerate(self._catalogue)
                if i not in self._grillees
            ]
        if not candidats:
            # Tout est grillé et le cooldown n'a rien libéré → dégel forcé total
            self._grillees.clear()
            self._grillees_a.clear()
            candidats = list(enumerate(self._catalogue))
        poids = [e.poids * self._score_adaptatif(i) for i, e in candidats]
        (index, empreinte), = self._alea.choices(candidats, weights=poids, k=1)
        self._recentes.append(index)
        return empreinte

    def noter(self, empreinte: EmpreinteTLS, succes: bool) -> None:
        """Enregistre un résultat (succès/échec) pour ajuster le poids adaptatif."""
        for i, e in enumerate(self._catalogue):
            if e is empreinte:
                s, t = self._scores.get(i, (0, 0))
                self._scores[i] = (s + int(succes), t + 1)
                break

    def _score_adaptatif(self, index: int) -> float:
        """Score Thompson-simplifié : Beta(succès+1, échecs+1) → moyenne."""
        s, t = self._scores.get(index, (0, 0))
        alpha = s + 1
        beta = (t - s) + 1
        return alpha / (alpha + beta)

    def griller(self, empreinte: EmpreinteTLS) -> None:
        """Marque une empreinte comme grillée (bannissement détecté)."""
        for i, e in enumerate(self._catalogue):
            if e is empreinte:
                self._grillees.add(i)
                self._grillees_a[i] = time.monotonic()
                break

    def _degeler_expirees(self) -> None:
        """Dégèle les empreintes grillées depuis plus de `_cooldown_s` secondes."""
        if not self._grillees:
            return
        maintenant = time.monotonic()
        expirees = {
            i for i in self._grillees
            if maintenant - self._grillees_a.get(i, 0) >= self._cooldown_s
        }
        if expirees:
            self._grillees -= expirees
            for i in expirees:
                self._grillees_a.pop(i, None)
                s, t = self._scores.get(i, (0, 0))
                self._scores[i] = (max(s // 2, 0), max(t // 2, 1))

    @property
    def disponibles(self) -> int:
        return len(self._catalogue) - len(self._grillees)

    @property
    def taille(self) -> int:
        return len(self._catalogue)

    def classement(self) -> list[dict[str, Any]]:
        """Top des empreintes par score adaptatif, pour le rapport de campagne."""
        lignes = []
        for i, e in enumerate(self._catalogue):
            s, t = self._scores.get(i, (0, 0))
            if t == 0:
                continue
            lignes.append({
                "profil": e.impersonate,
                "succes": s,
                "total": t,
                "taux": round(s / t, 3) if t else 0,
                "score": round(self._score_adaptatif(i), 3),
                "grille": i in self._grillees,
            })
        lignes.sort(key=lambda x: x["score"], reverse=True)
        return lignes
