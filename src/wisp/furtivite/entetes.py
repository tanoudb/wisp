"""En-têtes d'identité d'un profil : plus aucun « HeadlessChrome » sur le réseau, et `x-client-data` vers Google.

Pourquoi ce module (PLAN.md § 2, « HeadlessChrome fuit sur 16 % des requêtes ») : le moteur ne réécrivait
`User-Agent` / `sec-ch-ua` que dans son filtre réseau (`route`), qui ne voit ni les sauts d'une redirection ni
les envois faits à la fermeture d'une page. On traite la cause en trois couches, la première suffit à elle seule :

1. **Au lancement** : `--user-agent=<UA du profil>` (`argument_user_agent`), donc le navigateur ne connaît plus
   d'autre UA, workers et beacons compris.
2. **Par CDP** : `Emulation.setUserAgentOverride` avec `userAgentMetadata` (`parametres_ua_cdp`). C'est elle qui
   fixe les marques de `sec-ch-ua` et de `navigator.userAgentData`, pour toute requête de la page, redirections
   comprises (la couche réseau du navigateur l'applique, pas un filtre JS).
3. **Filet** : `nettoyer_en_tetes`, appelée par le filtre réseau, remplace ce qui resterait.

JS/CDP seulement, aucun Chromium recompilé.
"""

from __future__ import annotations

import base64
import logging
import re
from collections.abc import Mapping
from urllib.parse import urlsplit

from ..profils.generateur import JETONS_PLATEFORME, ProfilNavigateur, ua_plateforme

log = logging.getLogger(__name__)

MARQUE_HEADLESS = "HeadlessChrome"

# Hôtes vers lesquels un Chrome de série envoie `x-client-data` (identifiants des variations Google). Rien d'autre :
# un site tiers qui le recevrait y verrait un identifiant stable de plus.
HOTES_X_CLIENT_DATA = ("google.com", "gstatic.com", "recaptcha.net")


def sans_headless(valeur: str) -> str:
    """`HeadlessChrome` devient `Chrome` (UA ou `sec-ch-ua`)."""
    return valeur.replace(MARQUE_HEADLESS, "Chrome")


def argument_user_agent(profil: ProfilNavigateur) -> str:
    """Argument de lancement qui fixe l'UA du navigateur entier au UA du profil."""
    return f"--user-agent={profil.user_agent}"


def version_reduite(version_complete: str) -> str | None:
    """`156.0.8078.4` → `156.0.0.0` (réduction d'UA) ; texte inattendu : None."""
    majeure = (version_complete or "").split(".")[0]
    return f"{majeure}.0.0.0" if majeure.isdigit() else None


def ua_sans_marque_headless(version_complete: str, hote_os: str) -> str | None:
    """UA qu'un Chrome de cet OS annonce pour cette version, sans « Headless » : celui d'un Chrome à fenêtre.

    Sert à l'identité native sans interface, où aucun profil ne donne d'UA : Chromium annonce alors
    `HeadlessChrome/<version>` partout (`navigator.userAgent`, `sec-ch-ua*` et les en-têtes), mesuré sur
    Chromium 156. Le lancement reçoit cet UA, la marque tombe donc. Version ou OS inconnu : None.
    """
    jeton = JETONS_PLATEFORME.get(hote_os)  # les jetons de `profils.generateur`, un seul endroit
    version = version_reduite(version_complete)
    if jeton is None or version is None:
        return None
    return ua_plateforme(jeton, version)


# ── Langues (Accept-Language et `navigator.languages`) ──────────────────


def langues(accept_language: str) -> list[str]:
    """`fr-FR,fr;q=0.9,en-US;q=0.8` → `['fr-FR', 'fr', 'en-US']` : les étiquettes de `navigator.languages`.

    `Accept-Language` porte les qualités (`;q=0.9`) ; `navigator.languages` porte les étiquettes seules, dans le
    même ordre. Mesuré : donner l'en-tête sans les étiquettes à Chromium (`--accept-lang`) lui fait lire
    `navigator.languages` d'après l'en-tête, qualités comprises (`['en-US', 'en;q=0.9']`) — un profil qui ne
    ressemble à aucun vrai Chrome.
    """
    sortie = []
    for morceau in (accept_language or "").split(","):
        etiquete = morceau.split(";")[0].strip()
        if etiquete:
            sortie.append(etiquete)
    return sortie


def argument_accept_lang(profil: ProfilNavigateur) -> str:
    """Argument de lancement des langues : `--accept-lang=fr-FR,fr,en-US,en` (étiquettes seules, sans qualité).

    Chromium lit cet argument pour sa préférence de langues : `navigator.languages` rend alors les étiquettes
    seules (mesuré), et l'en-tête `Accept-Language` reste celui que `completer_en_tetes` pose, qualités
    comprises. Donner le même en-tête que la préférence évite la qualité doublée que produit un en-tête
    différent de la préférence (`en-US,en;q=0.9;q=0.9`, mesuré).
    """
    return f"--accept-lang={','.join(langues(profil.accept_language))}"


# ── Marques (client hints) ─────────────────────────────────────────────

_MARQUE = re.compile(r'"([^"]*)"\s*;\s*v="([^"]*)"')


def marques(sec_ch_ua: str, version_complete: str | None = None) -> list[dict[str, str]]:
    """`sec-ch-ua` (texte) → liste `{brand, version}` ; avec `version_complete`, la version de chaque marque réelle
    (pas « Not A Brand ») devient la version complète (`fullVersionList`)."""
    liste = []
    for nom, version in _MARQUE.findall(sec_ch_ua):
        if version_complete is not None and not nom.startswith("Not"):
            version = version_complete
        liste.append({"brand": nom, "version": version})
    return liste


def _architecture(profil: ProfilNavigateur) -> str:
    return "arm" if profil.os == "macos" else "x86"


def parametres_ua_cdp(profil: ProfilNavigateur) -> dict:
    """Paramètres de `Emulation.setUserAgentOverride` : UA, langue, plateforme et métadonnées cohérentes."""
    return {
        "userAgent": profil.user_agent,
        # Étiquettes seules : `acceptLanguage` remplit `navigator.languages` en séparant sur « , » ; des
        # qualités y laisseraient `['en-US', 'en;q=0.9']` (mesuré).
        "acceptLanguage": ",".join(langues(profil.accept_language)),
        "platform": profil.platform,
        "userAgentMetadata": {
            "brands": marques(profil.sec_ch_ua),
            "fullVersionList": marques(profil.sec_ch_ua, profil.chrome_full),
            "fullVersion": profil.chrome_full,
            "platform": profil.sec_ch_ua_platform.strip('"'),
            "platformVersion": profil.os_version,
            "architecture": _architecture(profil),
            "model": "",
            "mobile": False,
            "bitness": "64",
            "wow64": False,
        },
    }


def appliquer_ua_cdp(contexte, page, profil: ProfilNavigateur) -> None:
    """Pose l'UA et ses métadonnées sur une page, au niveau du navigateur (CDP). Sans effet, journalisé, si le
    navigateur refuse : le lancement (`--user-agent`) et le filtre réseau restent."""
    try:
        session = contexte.new_cdp_session(page)
        session.send("Emulation.setUserAgentOverride", parametres_ua_cdp(profil))
    except Exception as exc:  # noqa: BLE001 — page déjà fermée, CDP indisponible
        log.warning("UA par CDP non posé : %s", exc)


def surveiller_pages(contexte, profil: ProfilNavigateur) -> None:
    """Pose l'UA par CDP sur chaque page du contexte, présente et à venir (fenêtres ouvertes par la page)."""
    for page in contexte.pages:
        appliquer_ua_cdp(contexte, page, profil)
    contexte.on("page", lambda page: appliquer_ua_cdp(contexte, page, profil))


# ── Filet : filtre réseau ──────────────────────────────────────────────


# `sec-ch-ua*` : tous les en-têtes de client hints portent la marque.
def nettoyer_en_tetes(headers: Mapping[str, str]) -> dict[str, str]:
    """Copie des en-têtes où « HeadlessChrome » est remplacé dans `user-agent` et dans chaque `sec-ch-ua*`."""
    propres = dict(headers)
    for cle, valeur in propres.items():
        bas = cle.lower()
        if (bas == "user-agent" or bas.startswith("sec-ch-ua")) and MARQUE_HEADLESS in valeur:
            propres[cle] = sans_headless(valeur)
    return propres


def contient_headless(headers: Mapping[str, str]) -> bool:
    return any(MARQUE_HEADLESS in valeur for valeur in headers.values())


# ── x-client-data ──────────────────────────────────────────────────────


def est_hote_google(url: str) -> bool:
    """L'hôte de `url` est `google.com`, `gstatic.com` ou `recaptcha.net`, ou un de leurs sous-domaines."""
    hote = (urlsplit(url).hostname or "").lower()
    return any(hote == d or hote.endswith("." + d) for d in HOTES_X_CLIENT_DATA)


def _varint(n: int) -> bytes:
    sortie = bytearray()
    while True:
        octet = n & 0x7F
        n >>= 7
        sortie.append(octet | (0x80 if n else 0))
        if not n:
            return bytes(sortie)


def x_client_data(graine: int) -> str:
    """Valeur plausible et stable pour une graine (celle du profil) : un message protobuf `ClientVariations`
    comme celui d'un Chrome de série (champ 1 répété = identifiants de variations, puis le champ 3 d'un
    identifiant « source »), encodé en base64. Mêmes ordres de grandeur que les valeurs observées (≈ 3,3 millions)."""
    etat = (graine * 2654435761 + 12345) & 0xFFFFFFFF
    ids = []
    for _ in range(4):
        etat = (etat * 1664525 + 1013904223) & 0xFFFFFFFF
        ids.append(3_300_000 + etat % 200_000)
    octets = b"".join(b"\x08" + _varint(i) for i in ids) + b"\x18" + _varint(3_200_000 + etat % 400_000)
    return base64.b64encode(octets).decode("ascii")


def completer_en_tetes(headers: Mapping[str, str], url: str, profil: ProfilNavigateur | None) -> dict[str, str]:
    """Filet complet du filtre réseau : retire « HeadlessChrome » et, vers un hôte Google, pose `x-client-data`
    s'il manque (jamais ailleurs, jamais sans profil)."""
    propres = nettoyer_en_tetes(headers)
    if profil is not None and est_hote_google(url) and "x-client-data" not in {k.lower() for k in propres}:
        propres["x-client-data"] = x_client_data(profil.canvas_seed)
    return propres
