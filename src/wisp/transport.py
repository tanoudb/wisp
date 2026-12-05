"""Le transport du moteur rapide : client HTTP nu ou client à empreinte de Chrome.

- `NU` : un client HTTP ordinaire (`httpx`), sans empreinte de navigateur. Plus rapide (la poignée TLS et le
  protocole sont ceux d'un client simple), et honnête : il s'annonce par un agent qui est le sien, jamais par celui
  de Chrome (un agent de Chrome sur une poignée qui n'est pas celle de Chrome est une incohérence qu'un site voit).
- `EMPREINTE` : `curl_cffi` rejoue la poignée TLS et HTTP/2 de Chrome, avec les en-têtes de l'identité de Chrome.

Le nu n'est choisi que quand le profil ne voit aucun signe de protection (`choisir`). Au premier refus ou à la première
réponse anormale (`refus_du_client_nu`), le moteur monte à l'empreinte pour toute la suite de l'hôte.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field

from .blocage import juger

NU = "nu"
EMPREINTE = "empreinte"
TRANSPORTS = (NU, EMPREINTE)

# Réponses qui parlent d'identité ou d'accès (pas de rythme) : le client nu est écarté. 429 et 503 relèvent du rythme
# (`rythme.DebitHote`), pas de l'empreinte : changer de client n'y changerait rien.
STATUTS_REFUS = frozenset({401, 403, 407, 451})
# En-têtes qu'un site pose quand il a refusé ou défié le client.
ENTETES_DE_DEFI = ("cf-mitigated", "x-datadome", "x-px-blocked", "x-amzn-waf-action", "x-kpsdk-ct")
# Un défi tient dans une petite page : au-delà, on ne lit pas le corps (c'est du temps de processeur sur chaque page).
TAILLE_MAX_JUGEE = 30_000
# Cookies que posent les défis et les gestionnaires de robots (nom, début de nom).
COOKIES_DE_DEFI = re.compile(
    r"^(cf_clearance|__cf_chl\w*|datadome|_px\w*|incap_ses\w*|visid_incap\w*|reese84|__ddg\w*|ak_bmsc|bm_sz|bm_sv|"
    r"kp_uidz|_abck)$",
    re.IGNORECASE,
)
# Fournisseurs que les en-têtes laissent voir et qui vendent une protection contre les robots. `cloudfront` seul est
# un réseau de diffusion sans protection : il n'en fait pas partie.
FOURNISSEURS_ANTI_ROBOT = frozenset(
    {"cloudflare", "akamai", "datadome", "perimeterx", "imperva", "awswaf", "kasada", "sucuri"}
)
PART_TAILLE_PROCHE = 0.05  # le corps du nu et celui de l'empreinte à la même adresse : à 5 % de taille près


def agent_du_client_nu() -> str:
    """L'agent du client nu : le nom du produit et le client réel, jamais un navigateur."""
    import httpx

    return f"Wisp/0.0.1 (client HTTP nu; httpx/{httpx.__version__})"


def refus_du_client_nu(statut: int | None, entetes: Mapping[str, str], html: str) -> str | None:
    """Pourquoi la réponse du client nu est un refus ou une réponse anormale (le moteur monte alors à l'empreinte), ou
    None. `entetes` : clés en minuscules."""
    if statut in STATUTS_REFUS:
        return f"refus {statut}"
    for nom in ENTETES_DE_DEFI:
        if nom in entetes:
            return f"en-tête de défi {nom}"
    if html and len(html) <= TAILLE_MAX_JUGEE and statut != 404:
        verdict = juger(statut, entetes, html, integrite=False)
        if verdict.etat in ("defi", "bloque"):
            return f"page de {'défi' if verdict.etat == 'defi' else 'refus'} ({verdict.motif})"
    return None


@dataclass(frozen=True)
class Choix:
    """Le transport retenu pour la suite de la commande et pourquoi (écrit dans la recette et dans le rapport)."""

    transport: str
    raisons: tuple[str, ...] = field(default_factory=tuple)

    def dire(self) -> str:
        return f"{self.transport} ({' ; '.join(self.raisons)})"


def _taille_proche(a: str, b: str) -> bool:
    plus = max(len(a), len(b))
    return plus == 0 or abs(len(a) - len(b)) / plus <= PART_TAILLE_PROCHE


def choisir(
    *,
    fournisseurs: tuple[str, ...],
    verdict: str | None,
    statut: int | None,
    entetes: Mapping[str, str],
    html: str,
    cookies: list[str],
    lire_nu: Callable[[], tuple[int | None, Mapping[str, str], str]] | None,
) -> Choix:
    """Le nu seulement s'il est prouvé sûr : le profil (réponse du cran à empreinte à l'adresse de départ) ne montre
    aucun signe de protection, et la même adresse lue par le client nu donne la même réponse. Au moindre doute,
    l'empreinte. `lire_nu` : une lecture de l'adresse de départ par le client nu (None : pas de preuve possible)."""
    raisons: list[str] = []
    anti_robot = sorted({f.split(" ")[0] for f in fournisseurs} & FOURNISSEURS_ANTI_ROBOT)
    if anti_robot:
        raisons.append(f"signe de réseau anti-robot : {', '.join(anti_robot)}")
    if verdict not in (None, "ok"):
        raisons.append(f"le profil juge la page « {verdict} »")
    if statut is None or not 200 <= statut < 300:
        raisons.append(f"statut {statut} à l'adresse de départ")
    cookies_de_defi = sorted({c for c in cookies if COOKIES_DE_DEFI.match(c)})
    if cookies_de_defi:
        raisons.append(f"cookie de défi : {', '.join(cookies_de_defi)}")
    if any(nom in entetes for nom in ENTETES_DE_DEFI):
        raisons.append("en-tête de défi")
    if raisons:
        return Choix(EMPREINTE, tuple(raisons))
    if lire_nu is None:
        return Choix(EMPREINTE, ("aucune preuve possible : le client nu n'a pas lu l'adresse de départ",))
    try:
        statut_nu, entetes_nu, html_nu = lire_nu()
    except Exception as erreur:  # noqa: BLE001 — le nu est un bonus : sa panne n'est jamais une raison d'arrêter
        return Choix(EMPREINTE, (f"le client nu n'a pas pu lire l'adresse de départ ({type(erreur).__name__})",))
    pourquoi = refus_du_client_nu(statut_nu, {k.lower(): v for k, v in entetes_nu.items()}, html_nu)
    if pourquoi is not None:
        return Choix(EMPREINTE, (f"le client nu est refusé à l'adresse de départ ({pourquoi})",))
    if statut_nu != statut or not _taille_proche(html, html_nu):
        return Choix(
            EMPREINTE,
            (
                f"réponse différente à l'adresse de départ selon le client "
                f"(empreinte {statut}, {len(html)} o ; nu {statut_nu}, {len(html_nu)} o)",
            ),
        )
    return Choix(
        NU,
        (
            "aucun signe de protection au profil (en-têtes, cookies, page)",
            f"même réponse du client nu à l'adresse de départ ({statut_nu}, {len(html_nu)} o)",
        ),
    )
