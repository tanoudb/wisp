"""Orchestrateur du moteur Wisp.

Moteur anti-détection modulaire construit sur Patchright (Chromium patché).
Chaque session utilise un profil navigateur cohérent, des scripts de furtivité
injectés avant tout JS de la page, et des simulateurs de comportement humain.

⚠️  USAGE RESTREINT — Recherche uniquement.
Ce moteur est conçu pour tester nos propres protections
et des domaines que nous contrôlons (voir le périmètre, `perimetre.py`).
"""

from __future__ import annotations

import glob
import importlib.metadata
import itertools
import logging
import os
import platform
import random
import re
import shutil
import subprocess
import sys
import threading
import time
import traceback
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, cast
from urllib.parse import urlsplit

from . import extraction, identite, pages_gardees, sejour
from .analyseur import Analyseur
from .api_json import Releve, ReponseJson, decrire, meme_site
from .base import (
    Driver,
    FonctionIndisponible,
    MesuresSession,
    ResultatNavigation,
    proxy_verrou,
)
from .blocage import juger
from .comportement import humain, tempo
from .comportement.clavier import SimulateurClavier
from .comportement.defilement import SimulateurDefilement
from .comportement.souris import SimulateurSouris
from .config import ConfigWisp
from .defis import bandeau_cookies as defi_bandeau_cookies
from .defis import cloudflare as defi_cloudflare

try:  # module de la session hors board, pas encore suivi par git (19/12/2026) : Wisp s'importe sans lui
    from .defis import datadome as defi_datadome
except ImportError:
    defi_datadome = None  # type: ignore[assignment]
try:  # idem (`defis/hcaptcha.py`)
    from .defis import hcaptcha as defi_hcaptcha
except ImportError:
    defi_hcaptcha = None  # type: ignore[assignment]
from .defis import google_consent as defi_google_consent
from .defis import onetrust as defi_onetrust
from .defis import pow as defi_pow
from .defis import recaptcha as defi_recaptcha
from .defis import turnstile as defi_turnstile
from .defis.duree import DureesDesDefis
from .entetes import entetes_de_page
from .furtivite import entetes as entetes_profil
from .furtivite.patches import injecter as injecter_furtivite
from .hotes import correspond
from .json_embarque import REPONSE_MAX
from .perimetre import est_autorisee
from .profils.generateur import HAUTEUR_FENETRE_HORS_PAGE, ProfilNavigateur, generer_profil
from .profils.stockage import charger_ou_creer
from .proxy_identite import ProxyInvalide, RelaisProxy
from .reglages import argument_position_fenetre, outputs
from .rythme import lire_retry_after
from .sentinelle import MOTIF_NON_LU, RefusRessource, detecter_defi_ressource, motif_de_refus

if TYPE_CHECKING:  # les types de Patchright : lui s'importe au premier lancement (`open()`), pas ici
    from patchright.sync_api import Browser, BrowserContext, Page, Playwright, ProxySettings, ViewportSize

# L'attente d'un `goto` : les quatre valeurs que Playwright accepte (`wait_until`).
AttenteGoto = Literal["commit", "domcontentloaded", "load", "networkidle"]

CORPS_REQUETE_MAX = 20_000  # le corps d'un POST relevé n'est gardé que s'il tient dans une recette (`post.corps`)

log = logging.getLogger(__name__)

_VERSION_CHROMIUM = re.compile(r"(\d+)\.\d+\.\d+\.\d+")


def version_chromium_depuis_sortie(texte: str) -> tuple[str, str] | None:
    """(major, build complet) depuis la sortie de `chromium --version` (« … 156.0.8078.4 »), ou None."""
    m = _VERSION_CHROMIUM.search(texte or "")
    if not m:
        return None
    return m.group(1), m.group(0)


# Le corps d'un refus (403 d'une ressource) n'est lu qu'une fois sa requête finie : Playwright attend sans limite le
# corps d'une requête qui ne finit pas (un refus `no-store` dont la page ne lit pas le corps, course I9). Le
# moteur l'attend au plus ATTENTE_CORPS_MS, par pas de PAS_CORPS_MS, puis le rend « corps non lu ».
ATTENTE_CORPS_MS = 2_000
PAS_CORPS_MS = 100
RELEVE_MAX = 200  # réponses d'appels de données gardées pour le relevé JSON d'une page (une page hostile en fait mille)
ATTENTE_RESEAU_MS = 5_000  # après un clic du profil : attente au plus que le réseau se calme
ATTENTE_DEFI_SEUL_S = 10.0  # au plus : un défi de CDN qui se franchit seul recharge la page en quelques secondes
PAS_DEFI_SEUL_MS = 250
CALME_RESEAU_MS = 600  # silence qui vaut « le réseau est calme » (aucune requête neuve)

# Le moteur ferme ses navigateurs comme la façade : `nav.close()` attend **30 s** un Chrome qui ne sort pas
# (borne interne de Playwright, la page étant déjà lue), et `contexte.close()` prend la même borne (mesuré
# 30 073 ms en mode `identite`, mais pas à chaque visite : 115–258 ms les autres fois). Mesuré le 14/12/2026 par
# `core` (carte `t_876a0710`) : 15 pages sur 3 Chrome paient 68–102 s pour une borne de 60 s, sans aucune
# fermeture de 30 s (toutes à 115–258 ms) : le temps est l'interaction et le nombre de lectures, pas la
# fermeture. Chaque étape d'une lecture (`goto`, `interaction`, `défis`, `statut`) et d'une fermeture
# (`fermeture_navigateur`, `fermeture_contexte`, `fermeture_pilote`) est donc chronométrée (`Chrono`) : une étape
# au-delà de `SEUIL_ETAPE_S` est dite au journal (`wisp.moteur`) avec la pile qui l'a attendue, une fermeture qui
# n'en finit pas est annoncée à `SEUIL_ETAPE_S` pendant qu'elle attend, et les durées sont rendues au
# `ResultatNavigation` (`etapes_ms`), à la `Reponse` du parcours et aux mesures de la session (`fermetures_ms`). Un
# chronomètre ne mesure que le temps (aucune requête, aucune écriture hors journal). Une étape qui attend exprès
# (`interaction` 7,2 s, `défis`, `statut`) est notée sans être annoncée : une lecture du moteur dure ~7–9 s par
# nature, c'est la lecture entière au-delà de `SEUIL_LECTURE_S` qui est dite.
SEUIL_ETAPE_S = 3.0
SEUIL_LECTURE_S = 12.0


def _pile_de_l_attente() -> str:
    """La pile d'appels du fil courant, la lecture en tête (« File … », ligne) : dit OÙ une étape a attendu.

    La lecture du moteur tient dans un seul fil (l'API synchrone de Playwright) : la pile du fil courant dit donc
    l'appel qui attend. Le cadre de `_pile_de_l_attente` en est retiré : la première ligne utile est celle de
    `Chrono.marquer`, puis la lecture.
    """
    return "".join(traceback.format_stack()[:-1])


def _pile_du_fil_principal() -> str:
    """La pile du fil principal, lue depuis un autre fil : la fermeture qui attend, même pendant son attente."""
    fil = threading.main_thread().ident
    cadre = sys._current_frames().get(fil) if fil is not None else None
    return "".join(traceback.format_stack(cadre)) if cadre is not None else ""


class Chrono:
    """Les durées des étapes d'une lecture ou d'une fermeture du moteur, en millisecondes ; `marquer` ferme l'étape.

    `marquer(nom)` note, sous ce nom, le temps écoulé depuis le marque précédent, et le rend. Une étape au-delà de
    `SEUIL_ETAPE_S` est dite au journal (`warning`) avec la pile, sauf si elle attend exprès (`annoncer=False` : une
    interaction humaine, un défi, une fermeture déjà annoncée par sa veille) — sa durée reste notée.
    `total_ms` dit le temps jusqu'au dernier marque, `detail()` le détail (« goto 480 ms, interaction 6900 ms, … »).
    """

    def __init__(self) -> None:
        self.debut = self.dernier = time.perf_counter()
        self.etapes_ms: dict[str, float] = {}

    def marquer(self, nom: str, *, annoncer: bool = True) -> float:
        """Ferme l'étape ouverte sous `nom`, la note dans `etapes_ms` et rend sa durée en millisecondes."""
        maintenant = time.perf_counter()
        duree_ms = (maintenant - self.dernier) * 1000
        self.dernier = maintenant
        self.etapes_ms[nom] = duree_ms
        if annoncer and duree_ms > SEUIL_ETAPE_S * 1000:
            log.warning(
                "moteur lent : étape %s de %.0f ms (seuil %.0f ms), pile :\n%s",
                nom,
                duree_ms,
                SEUIL_ETAPE_S * 1000,
                _pile_de_l_attente(),
            )
        return duree_ms

    @property
    def total_ms(self) -> float:
        """Le temps écoulé jusqu'au dernier marque, en millisecondes (fermeture comprise si elle est marquée)."""
        return (self.dernier - self.debut) * 1000

    def detail(self) -> str:
        """Les étapes et leurs durées, dans l'ordre mesuré : « goto 480 ms, interaction 6900 ms, … »."""
        return ", ".join(f"{nom} {duree:.0f} ms" for nom, duree in self.etapes_ms.items())


def _surveiller_la_fermeture(quoi: str, attente_s: float, fin: threading.Event, pile: str | None = None) -> None:
    """Dit la fermeture qui n'en finit pas : au bout de `attente_s`, la fermeture de `quoi` continue encore.

    Mesuré le 14/12/2026 : `nav.close()` attend **30 022–30 070 ms** et `contexte.close()` **30 073 ms** quand le
    navigateur ne sort pas (gelé, ou par intermittence à vide), puis rendent la main — la lecture, elle, était déjà
    faite. La borne de 30 s est celle de Playwright, qu'aucun paramètre ne règle : cette veille dit donc, à
    `SEUIL_ETAPE_S`, où la fermeture attend, au lieu de 30 s muettes. `pile` : celle qui a demandé la fermeture
    (le fil de la lecture) ; sans elle, la pile du fil principal (l'API synchrone tient dans une `greenlet`, dont la
    pile ne dit que la boucle d'événements).
    """
    if fin.wait(attente_s):
        return
    log.warning(
        "moteur lent : fermeture %s toujours en cours après %.0f ms (Playwright attend 30 s de son côté), pile :\n%s",
        quoi,
        attente_s * 1000,
        pile if pile is not None else _pile_du_fil_principal(),
    )


def _en_fermant(quoi: str, fermer: Callable[[], object], chrono: Chrono, nom: str) -> None:
    """Ferme `quoi` (navigateur, contexte, pilote), sous la veille de sa durée et l'étape `nom`.

    `fermer` n'a pas de borne réglable : Playwright y attend 30 s un navigateur qui ne sort pas (mesuré le 14/12/2026),
    et la fermeture d'un contexte prend la même borne. Elle n'est donc pas coupée : elle est annoncée à
    `SEUIL_ETAPE_S` par `_surveiller_la_fermeture`, avec la pile qui l'a demandée, et sa durée est marquée
    (`annoncer=False` : pas de seconde annonce). Une fermeture qui n'attend pas ne coûte qu'un fil endormi puis
    réveillé, et un marque.
    """
    pile = _pile_de_l_attente()  # la pile du fil qui ferme : la `greenlet` de l'API n'en donnerait que la boucle
    fin = threading.Event()
    veille = threading.Thread(target=_surveiller_la_fermeture, args=(quoi, SEUIL_ETAPE_S, fin, pile), daemon=True)
    veille.start()
    try:
        fermer()
    finally:
        fin.set()
        veille.join(timeout=1.0)
        chrono.marquer(nom, annoncer=False)


def _detecter_hote_os() -> str:
    """OS de la machine qui exécute le moteur (pour la cohérence GPU réel ↔ profil)."""
    return {"Darwin": "macos", "Windows": "windows", "Linux": "linux"}.get(platform.system(), "linux")


_HOTE_OS = _detecter_hote_os()

# Où se trouve un Google Chrome sous Linux : dans le PATH sous l'un de ces noms, ou à l'emplacement du paquet officiel.
NOMS_CHROME_LINUX = ("google-chrome", "google-chrome-stable")
CHEMIN_CHROME_LINUX = "/opt/google/chrome/chrome"


def chrome_installe(
    trouver: Callable[[str], str | None] = shutil.which, existe: Callable[[str], bool] = os.path.exists
) -> bool:
    """Un Google Chrome est-il installé sur cette machine Linux ? (`trouver` et `existe` : donnés par les tests.)"""
    return any(trouver(nom) for nom in NOMS_CHROME_LINUX) or existe(CHEMIN_CHROME_LINUX)


def canal_disponible(
    canal: str | None, hote_os: str, chrome_present: Callable[[], bool] | None = None
) -> tuple[str | None, str | None]:
    """Le canal à lancer et, s'il a changé, l'avertissement à écrire au rapport.

    Seul cas de repli : `channel: chrome` sous Linux sans Chrome (Google n'en publie pas pour Linux arm64) : le Chromium
    que Patchright installe (`patchright install chromium`) est lancé à la place, et le rapport le dit. Sur macOS ou
    Windows, un Chrome absent reste l'erreur franche de Patchright : rien n'est masqué."""
    if canal != "chrome" or hote_os != "linux":
        return canal, None
    if (chrome_present or chrome_installe)():
        return canal, None
    return None, (
        "Google Chrome est absent de cette machine Linux (`channel: chrome`) : repli sur le Chromium de Patchright. "
        "Son empreinte n'est pas celle d'un Chrome de bureau."
    )


def canal_pour_la_machine(canal: str | None) -> str | None:
    """Le canal que Chrome reçoit vraiment sur CETTE machine : `canal_disponible` avec l'hôte réel et la présence
    réelle de Google Chrome, l'avertissement de repli écrit au journal.

    La façade `wisp.api` et les sessions passent par ici, comme le moteur (`DriverWisp`), pour qu'un seul calcul
    du canal serve partout : sous Linux sans Chrome, `chrome` devient le Chromium de Patchright au lieu d'un
    échec de lancement (image Docker, serveur Linux arm64) ; `None` reste `None` (le Chromium embarqué)."""
    canal, avertissement = canal_disponible(canal, _HOTE_OS)
    if avertissement is not None:
        log.warning(avertissement)
    return canal


# Hôtes des widgets CAPTCHA — sous-ressources uniquement, jamais cibles de navigation.
HOTES_CHALLENGES = (
    "challenges.cloudflare.com",
    "www.google.com",
    "www.gstatic.com",
    "www.recaptcha.net",
)

# Lancement d'une identité qui a un proxy : l'UDP de WebRTC ignore le proxy et montrerait l'adresse de la machine ;
# cette politique ne laisse sortir que ce qui passe par le proxy. Seul réglage ajouté (l'identité reste native).
# Mesuré sur Chrome 156 (macOS) avec un STUN local : sans cet argument 4 paquets UDP sortent, avec lui 0. Le nom
# `--force-webrtc-ip-handling-policy`, souvent cité, n'a aucun effet sur ce Chrome (4 paquets). Le test WebRTC de
# `test_proxy_identite_chrome.py` garde l'effet : un Chrome qui changerait encore de nom l'échouerait.
ARGUMENT_WEBRTC_PROXY = "--webrtc-ip-handling-policy=disable_non_proxied_udp"
# Identité RÉÉCRITE (profil), hors identité persistante : même fuite, deux cas. Avec un proxy (celui de
# `WISP_PROXY` ou le verrou du mode strict) : la politique de l'identité à proxy, l'UDP ne sort que par lui.
# Sans proxy : l'adresse publique de WebRTC est celle de la sortie HTTP, il n'y a rien à cacher d'autre que les
# adresses du réseau local ; `default_public_interface_only` ne publie que l'interface publique par défaut et laisse
# WebRTC fonctionner (une page qui l'utilise marche toujours). Réglage d'argument de lancement, aucun shim JS : rien à
# détecter dans `RTCPeerConnection`. Non mesuré sur les détecteurs de l'Arena (validation à faire).
ARGUMENT_WEBRTC_SANS_PROXY = "--webrtc-ip-handling-policy=default_public_interface_only"
ARGUMENTS_PROXY_IDENTITE = (ARGUMENT_WEBRTC_PROXY,)  # tous les arguments de lancement imposés par un proxy d'identité

# Identité native : le partitionnement du stockage tiers est rétabli. Playwright et Patchright le coupent par
# défaut : leur `--disable-features=…` liste `ThirdPartyStoragePartitioning` (« playwright/issues/32230 »), et une page
# le lit (rebrowser-bot-detector, test `storagePartitioning`) : une iframe du site B dans une page du site A voit le
# `localStorage` de B, ce qu'un vrai Chrome ne permet pas. Un `--enable-features` n'y change rien (mesuré : le
# `--disable-features` l'emporte) ; un second `--disable-features=…` remplace le premier (le dernier gagne, mesuré sur
# Chrome 156). On le repasse donc avec la liste de Playwright MOINS cette fonction : les autres contournements de
# Playwright (par exemple `BlockOriginHeaderModificationOnRedirect`, que l'interception des requêtes du moteur exige)
# restent coupés. Liste copiée de Patchright 1.64.4 (`chromiumSwitches.ts`, sans `MediaRouter` que Patchright retire) ;
# `tests/test_stockage_tiers_partitionne.py` compare cette copie à l'installé : une mise à jour qui la change échoue là.
FONCTIONS_COUPEES_SANS_PARTITIONNEMENT = (
    "AvoidUnnecessaryBeforeUnloadCheckSync",
    "DestroyProfileOnBrowserClose",
    "DialMediaRouteProvider",
    "GlobalMediaControls",
    "HttpsUpgrades",
    "LensOverlay",
    "PaintHolding",
    "BlockOriginHeaderModificationOnRedirect",
    "AvoidCorsURLLoaderRestartOnRedirect",
    "Translate",
    "AutoDeElevate",
    "OptimizationHints",
    "NetworkTimeServiceQuerying",
    "AimEnabled",
    "msForceBrowserSignIn",
    "msEdgeUpdateLaunchServicesPreferredVersion",
)
ARGUMENT_STOCKAGE_TIERS_PARTITIONNE = "--disable-features=" + ",".join(FONCTIONS_COUPEES_SANS_PARTITIONNEMENT)

# Identité native avec interface sur Linux sans carte graphique : un WebGL présent (mesures du 17/11 dans
# `docs/recherche/webgl-linux-sans-gpu-2026-11-17.md`). On supposait que Chromium se replie sur SwiftShader sur un
# serveur sans GPU : avec Chromium 156, Chrome 157 et 158 lancés par Patchright et une interface, il ne le fait
# pas, WebGL est ABSENT (un Chrome lancé à la main : non essayé). Deux arguments : `--ignore-gpu-blocklist` lève le
# refus du rendu logiciel Mesa (llvmpipe) et donne un moteur de rendu « ANGLE (Mesa, llvmpipe …, OpenGL 4.5) », au
# format des cartes Linux réelles ; mais il active aussi le canvas 2D accéléré, dont la lecture devient instable
# (`getImageData` non déterministe : l'Arena le relève, niveaux 05 et 06 bloqués), d'où
# `--disable-accelerated-2d-canvas`. SwiftShader (`--enable-unsafe-swiftshader`) est écarté : l'Arena le marque
# déjà (`webgl_logiciel`) et c'est le plus connu des rendus logiciels.
ARGUMENTS_WEBGL_SANS_GPU = ("--ignore-gpu-blocklist", "--disable-accelerated-2d-canvas")

# La page peut-elle défiler ? Même calcul que `pageDefilable()` d'`observateur.js` : sur une page plus courte
# que la fenêtre, la molette ne donne aucun événement `scroll`, pour un humain comme pour le moteur.
JS_PAGE_DEFILABLE = (
    "(() => { const r = document.scrollingElement || document.documentElement;"
    " return r.scrollHeight > r.clientHeight; })()"
)


def sans_carte_graphique(hote_os: str | None = None) -> bool:
    """Linux sans carte graphique : aucun nœud DRM (`/dev/dri`, même virtuel) ni pilote NVIDIA (`/dev/nvidia*`).
    Hors Linux la question ne se pose pas : toujours faux."""
    if (hote_os or _HOTE_OS) != "linux":
        return False
    return not (glob.glob("/dev/dri/*") or glob.glob("/dev/nvidia*"))


def arguments_webrtc(*, avec_proxy: bool) -> list[str]:
    """Politique WebRTC de l'identité réécrite (jamais de l'identité native) : voir `ARGUMENT_WEBRTC_SANS_PROXY`."""
    return [ARGUMENT_WEBRTC_PROXY if avec_proxy else ARGUMENT_WEBRTC_SANS_PROXY]


def arguments_natifs(*, headless: bool, hote_os: str, sans_gpu: bool) -> list[str]:
    """Les arguments de lancement imposés en identité native : le partitionnement du stockage tiers et,
    seulement sur Linux sans carte graphique avec une interface, ceux de `ARGUMENTS_WEBGL_SANS_GPU`. Sans
    interface, Chrome a déjà un WebGL (le SwiftShader du « headless shell ») : rien n'est ajouté."""
    arguments = [ARGUMENT_STOCKAGE_TIERS_PARTITIONNE]
    if not headless and hote_os == "linux" and sans_gpu:
        arguments += ARGUMENTS_WEBGL_SANS_GPU
    return arguments


# Identité réécrite sans interface, sans `channel` choisi : le Chromium « complet » en nouveau mode sans interface
# (`channel="chromium"`), pas le « headless shell » que Patchright prend par défaut. Mesuré sur Chromium 156 : le shell
# envoie `sec-ch-ua: …"HeadlessChrome";v="156"` sur TOUTES ses requêtes, y compris les envois à la fermeture d'une
# page (`sendBeacon` au `pagehide`) que ni le filtre réseau ni le CDP (`Emulation.setUserAgentOverride`) ne
# réécrivent ; le Chromium complet annonce « Chromium » seul. L'UA, lui, est fixé par `--user-agent`.
CANAL_SANS_INTERFACE = "chromium"


class DriverWisp(Driver):
    name = "wisp"
    runtime = "navigateur"
    executes_javascript = True
    categorie = "anti_detection"
    options_permises = {
        "headless": bool,
        "profil": str,
        "locale": str,
        "simuler_souris": bool,
        "simuler_frappe": bool,
        "simuler_defilement": bool,
        "eviter_pieges": bool,
        "interaction_post_page": bool,
        "resoudre_defis": bool,
        "bloquer_ressources": bool,
        "nb_essais": int,
        # Vrai : séjour humain DANS chaque page (`sejour.py`) : durée dispersée, souris courbe, défilements. Faux par
        # défaut : le comportement et le rythme d'origine ne changent pas.
        "lecture_humaine": bool,
        # Diagnostic seulement : `window.__WISP_PROFIL__` reste dans le monde principal de la page après les
        # scripts de furtivité (`automation.js` le supprime pour qu'aucun script du site ne lise l'empreinte).
        # Faux par défaut : jamais pendant une récolte (un site lirait le nom du moteur).
        "marqueur": bool,
        # Configuration recommandée par Patchright (« Best Practice - use Chrome without Fingerprint
        # Injection ») : un vrai Chrome, et rien d'imposé à son identité.
        "channel": str,
        "identite_native": bool,
        # Nom d'une identité persistante : un dossier (profil Chrome, état, journal, verrou) qui survit entre
        # deux lancements. Exige identite_native et un navigateur avec interface ; aucune nouvelle tentative.
        "identite": str,
        # Vrai : le certificat des sites visités est vérifié. Faux (défaut du labo : certificat local auto-signé) :
        # les erreurs de certificat sont ignorées. La récolte le met vrai hors du labo local.
        "verifier_tls": bool,
    }

    # Types de ressources coupées en mode rapide (gros gain de vitesse sur un vrai site chargé).
    RESSOURCES_LOURDES = frozenset({"image", "media", "font"})
    # Statuts transitoires qui justifient une nouvelle tentative (jamais 4xx client sauf 429).
    STATUTS_TRANSITOIRES = frozenset({429, 500, 502, 503, 504})

    def __init__(self, hotes_autorises: tuple[str, ...], options: dict[str, Any] | None = None) -> None:
        super().__init__(hotes_autorises, options)
        self._config = self._construire_config(self.options)
        canal, self._canal_repli = canal_disponible(self._config.channel, _HOTE_OS)
        if self._canal_repli is not None:
            self._config = replace(self._config, channel=canal)
        self._bloquer_ressources = bool(self.options.get("bloquer_ressources", False))
        self._nb_essais = max(1, int(self.options.get("nb_essais", 1)))
        self._nom_identite: str | None = self._controler_identite(self.options)
        if self._nom_identite is not None:
            self._nb_essais = 1  # une identité qui revient ne réessaie jamais : un 429 n'est pas relancé
        self._identite: identite.Identite | None = None
        # Relais local vers le proxy de l'identité (None sans proxy déclaré) : voir `proxy_identite.py`.
        self._relais: RelaisProxy | None = None
        self._version_chrome: str | None = None
        # Version du Chromium embarqué, lue une fois par `_version_navigateur` (None : pas encore lue).
        self._version_chrome_lue: tuple[str, str] | None = None
        self._pages_visite = 0
        # Hôtes que le cadre principal a le droit de demander (récolte : `hotes` de la recette).
        # None : pas de garde.
        # Réglé par l'appelant, jamais une option de campagne. Ne couvre pas les sous-ressources (voir `_filtrer`).
        self.hotes_navigation: tuple[str, ...] | None = None
        # Lecture rapide de la prochaine page (réglée par le parcours, `lecture.py`) : l'interaction légère au lieu de
        # l'interaction complète. Faux par défaut : aucun autre appelant ne change.
        self.lecture_legere = False
        # Aucun geste de visiteur pour la prochaine page (le profil d'un site sans protection) : ni souris, ni
        # défilement, ni pause. Réglé par `profil.profiler`, jamais pendant une récolte.
        self.lecture_sans_geste = False
        # Une page défilable a-t-elle déjà été défilée pendant cette visite (`_nouvelle_visite`) ? Tant que non, la page
        # défilable suivante l'est, même parcourue vite (`pas_de_scroll`).
        self._defile_dans_la_visite = False
        # Heure de départ (secondes depuis 1970, horloge du navigateur) de chaque navigation du cadre principal de la
        # session : une page, comme un relevé de l'observateur de l'Arena. Sur Turnstile et reCAPTCHA, le moteur reste
        # assez longtemps pour que l'Arena ne lise pas un début de session au rythme régulier (`defis/duree.py`,
        # `duree_pages_reguliere`).
        self._durees_defis = DureesDesDefis()
        self._debuts_pages: list[float] = []
        # Réponses 403 reçues pour des ressources de la page (photo, appel de données) du même hôte, gardées jusqu'à
        # `refus_ressources`, qui lit leur corps ; et l'`id` des requêtes de ces réponses qui ont fini (corps arrivé).
        self._refus_ressources: list[Any] = []
        self._refus_finis: set[int] = set()
        # Les sous-ressources (tout ce qui n'est pas une navigation) que la page a demandées et celles qu'elle s'est vu
        # refuser (403 du même hôte), depuis le début de la dernière navigation : comptées sans rien garder.
        self._n_ressources = 0
        self._n_ressources_refusees = 0
        # Réponses d'appels de données (`fetch`, XHR) reçues par la page, gardées jusqu'à `releve_json`, qui lit le
        # corps de celles du même hôte qui sont du JSON ; et l'`id` des requêtes qui ont fini.
        self._reponse: Any = None  # la dernière réponse de navigation du cadre principal (`_noter_navigation`)
        self._reponses_donnees: list[Any] = []
        self._donnees_finies: set[int] = set()
        self._autres_donnees = 0  # réponses JSON d'appels de données d'un autre hôte, comptées sans être gardées
        self._signatures = extraction.Signatures(outputs() / "signatures_adaptatives.json")
        # Durées des étapes de l'ouverture (`open()`), rendues avec les mesures de la première visite : un lancement de
        # navigateur lent est nommé là aussi, pas seulement une fermeture.
        self._etapes_ouverture: dict[str, float] = {}
        self._profil: ProfilNavigateur | None = None
        self._pw: Playwright | None = None
        self._navigateur: Browser | None = None
        self._contexte: BrowserContext | None = None
        self._page: Page | None = None
        self._souris: SimulateurSouris | None = None
        self._clavier: SimulateurClavier | None = None
        self._defilement: SimulateurDefilement | None = None

    @property
    def _pilote(self) -> Playwright:
        """Le pilote Playwright, démarré par `open()` : sans lui, une faute de programmation."""
        if self._pw is None:
            raise RuntimeError("pilote Playwright pas démarré")
        return self._pw

    @property
    def _onglet(self) -> Page:
        """La page ouverte par `start_session()` : sans elle, une faute de programmation."""
        if self._page is None:
            raise RuntimeError("aucune page ouverte")
        return self._page

    @staticmethod
    def _controler_identite(options: dict[str, Any]) -> str | None:
        """Nom de l'identité demandée, après les refus : hors identité native, ou sans interface."""
        if "identite" not in options:
            return None
        nom = identite.verifier_nom(options["identite"])
        if options.get("identite_native") is not True:
            raise ValueError(
                "option identite : exige identite_native: true (un profil réécrit changerait sous le cookie)"
            )
        if options.get("headless", True) is not False:
            raise ValueError("option identite : exige headless: false (un navigateur sans interface se dénonce)")
        return nom

    @staticmethod
    def _construire_config(options: dict[str, Any]) -> ConfigWisp:
        kwargs: dict[str, Any] = {}
        for cle in ("headless", "locale", "interaction_post_page", "eviter_pieges", "channel", "identite_native"):
            if cle in options:
                kwargs[cle] = options[cle]
        if "profil" in options:
            kwargs["profil"] = options["profil"]
        return ConfigWisp(**kwargs)

    @property
    def _verifier_tls(self) -> bool:
        return bool(self.options.get("verifier_tls", False))

    @classmethod
    def manque(cls) -> str | None:
        try:
            importlib.metadata.version("patchright")
        except importlib.metadata.PackageNotFoundError:
            return "patchright non installé (uv pip install patchright)"
        return None

    # ── Configuration et versions ──────────────────────────────────────

    def _canal_de_lancement(self) -> str | None:
        """Le navigateur à lancer : le `channel` demandé, sinon (sans interface) le Chromium complet.

        Sans interface, le « headless shell » que Patchright prend par défaut annonce `HeadlessChrome` dans
        `sec-ch-ua` et `navigator.userAgentData` de TOUTES ses requêtes (mesuré sur Chromium 156), marque qu'un
        lancement, un en-tête ou un script ne réécrivent pas ; le Chromium complet du même paquet, en nouveau mode
        sans interface, annonce « Chromium » seul. Le moteur lance donc le complet, réécrite comme native.
        """
        cfg = self._config
        if cfg.channel is None and cfg.headless and self._nom_identite is None:
            return CANAL_SANS_INTERFACE
        return cfg.channel

    def _version_navigateur(self) -> tuple[str, str] | None:
        """Version (majeure, build complet) du Chromium embarqué, lue une fois (`--version`), ou None.

        Sert à deux réglages qui doivent suivre le navigateur réellement lancé : l'UA du profil, et l'UA de
        l'identité native sans interface (voir `_ua_natif_sans_interface`).
        """
        if self._version_chrome_lue:
            return self._version_chrome_lue
        if self._pw is None:  # avant `open()` : aucun navigateur à interroger
            return None
        try:
            exe = self._pilote.chromium.executable_path
            sortie = subprocess.run([exe, "--version"], capture_output=True, text=True, timeout=15).stdout
        except Exception as exc:  # noqa: BLE001 — étape best-effort : ne doit jamais empêcher le lancement
            log.warning("Version du Chromium embarqué non lue (%s)", exc)
            return None
        version = version_chromium_depuis_sortie(sortie)
        if version is None:
            log.warning("Version du Chromium embarqué illisible (%r)", sortie.strip()[:80])
            return None
        self._version_chrome_lue = version
        return version

    def _aligner_profil_sur_chromium(self) -> None:
        """Lit la version du Chromium embarqué (`--version`) et aligne l'UA / les client hints du profil dessus.
        Si la lecture échoue, l'UA du profil est gardée (journalisée) : on ne fabrique jamais une fausse version."""
        if self._profil is None:
            return
        version = self._version_navigateur()
        if version is None:
            log.warning("UA du profil gardée : version du Chromium embarqué inconnue")
            return
        self._profil.reconcilier_chrome(*version)
        log.info("Profil aligné sur le Chromium lancé : Chrome/%s", version[0])

    def _ua_natif_sans_interface(self) -> str | None:
        """UA d'un Chrome de cet OS, sans « Headless », pour l'identité native sans interface, ou None.

        Chromium lancé sans interface annonce `HeadlessChrome/<version>` dans son UA, dans `sec-ch-ua*` et dans
        chaque en-tête (mesuré sur Chromium 156) : ce n'est pas la marque d'un vrai Chrome. Le lancement reçoit
        donc l'UA du même navigateur sans cette marque (`--user-agent`), d'où la version lue avant le lancement.
        Version inconnue : None, l'appelant le dit au journal (l'UA du navigateur reste alors le sien).
        """
        version = self._version_navigateur()
        if version is None:
            return None
        return entetes_profil.ua_sans_marque_headless(version[1], _HOTE_OS)

    def configuration(self) -> dict[str, Any]:
        reecrite = not self._config.identite_native  # en identité native, aucun réglage d'empreinte ne s'applique
        conf: dict[str, Any] = {
            "browser": "chromium-patchright",
            "channel": self._config.channel,
            "identite_native": self._config.identite_native,
            # Partitionnement du stockage tiers rétabli dans tous les cas : identité native et identité réécrite.
            # Posé par un argument de lancement (`ARGUMENT_STOCKAGE_TIERS_PARTITIONNE`).
            "stockage_tiers_partitionne": True,
            "headless": self._config.headless,
            "locale": self._config.locale if reecrite else None,
            "viewport": f"{self._config.viewport_width}x{self._config.viewport_height}" if reecrite else None,
            "simuler_souris": self._config.souris.actif,
            "simuler_frappe": self._config.clavier.actif,
            "simuler_defilement": self._config.defilement.actif,
            "lecture_humaine": self.options.get("lecture_humaine") is True,
            # Diagnostic déclaré : un essai qui le demande laisse `window.__WISP_PROFIL__` dans le monde
            # principal (`scripts/mesure_injection_furtivite.py`, test d'intégration) ; une récolte le laisse faux.
            "marqueur": reecrite and self.options.get("marqueur") is True,
            "furtivite_canvas": reecrite and self._config.furtivite.canvas_noise,
            "furtivite_webgl": reecrite and self._config.furtivite.webgl_spoof,
            "furtivite_audio": reecrite and self._config.furtivite.audio_noise,
            "furtivite_navigateur": reecrite and self._config.furtivite.navigator_patches,
            "eviter_pieges": self._config.eviter_pieges,
            "interaction_post_page": self._config.interaction_post_page,
            # Pages de défi Turnstile et reCAPTCHA allongées si besoin pour garder dispersées les durées de page
            # (`defis/duree.py`) ; sans résolution des défis, rien ne s'applique.
            "duree_pages_defi": "dispersee" if self.options.get("resoudre_defis", True) else None,
            "resoudre_defis": bool(self.options.get("resoudre_defis", True)),
            "bloquer_ressources": self._bloquer_ressources,
            "verifier_tls": self._verifier_tls,
        }
        if self._config.identite_native and not self._config.headless and sans_carte_graphique():
            # Réglage imposé : déclaré et enregistré ; la clé n'existe que là où il s'applique.
            conf["webgl_sans_carte_graphique_arguments"] = list(ARGUMENTS_WEBGL_SANS_GPU)
        if reecrite and self._nom_identite is None:
            # Réglage imposé : politique WebRTC de l'identité réécrite (avec proxy ou verrou, ou sans).
            conf["webrtc_politique"] = arguments_webrtc(avec_proxy=self._avec_proxy_navigateur())[0]
        if self._canal_repli is not None:
            conf["canal_repli"] = self._canal_repli  # Chrome absent sous Linux : `canal_disponible`
        if self._canal_de_lancement() != self._config.channel:
            conf["canal_sans_interface"] = self._canal_de_lancement()  # réglage imposé : voir CANAL_SANS_INTERFACE
        if self._nom_identite is not None:
            conf["identite"] = self._nom_identite
            conf["identite_age_jours"] = identite.age_jours(self._nom_identite)
            # Le proxy réellement utilisé si le relais tourne (le fichier a pu changer depuis), sinon celui déclaré.
            # Une campagne enregistre cette configuration avant `open()` : un fichier inutilisable ne la fait pas
            # planter (c'est `open()` qui refuse de démarrer). Le marqueur ne dit rien du fichier : ni valeurs, ni
            # chemin, ni message d'erreur. `OSError` aussi : `lire_proxy` en laisse passer une pour un dossier nommé
            # `proxy.json` (`IsADirectoryError`).
            try:
                proxy = self._relais.amont if self._relais is not None else identite.lire_proxy(self._nom_identite)
            except (ProxyInvalide, OSError):
                conf["identite_proxy"] = "invalide"
            else:
                if proxy is not None:
                    conf["identite_proxy"] = proxy.masque()  # le masque seul : jamais d'identifiant dans les résultats
                    # Réglage imposé par le proxy : déclaré et enregistré avec les résultats.
                    conf["identite_proxy_arguments"] = list(ARGUMENTS_PROXY_IDENTITE)
                    if proxy.adresse_simulee is not None:
                        # l'adresse que l'identité déclare à notre Arena locale (en-tête PROXY), jamais ailleurs
                        conf["identite_adresse_simulee"] = proxy.adresse_simulee
        if self._profil:
            conf["profil"] = self._profil.nom
            conf["profil_os"] = self._profil.os
            conf["profil_gpu"] = self._profil.gpu_renderer
            conf["profil_digest"] = self._profil.digest()
        return conf

    def versions(self) -> dict[str, str]:
        versions = {"patchright": importlib.metadata.version("patchright")}
        if self._navigateur is not None:
            versions["chromium"] = self._navigateur.version
        elif self._version_chrome is not None:
            versions["chromium"] = self._version_chrome
        if self._profil:
            versions["profil"] = self._profil.nom
        return versions

    # ── Cycle de vie ───────────────────────────────────────────────────

    def _avertir_canal_de_repli(self) -> None:
        """Journalise le repli de Chrome sur le Chromium de Patchright (Linux sans Chrome)."""
        if self._canal_repli is not None:
            log.warning(self._canal_repli)

    def _avertir_identite_native_sans_interface(self) -> None:
        """Journalise ce qui reste de l'identité native sans interface (testable sans navigateur).

        L'UA est corrigé au lancement (`--user-agent`, sans « Headless ») : l'avertissement ne reste que pour le
        cas où la version du navigateur est inconnue avant le lancement, où la marque revient.
        """
        if not (self._config.identite_native and self._config.headless):
            return
        if self._ua_natif_sans_interface() is not None:
            return
        log.warning(
            "Identité native sans interface : version du navigateur inconnue avant le lancement, son UA porte "
            "donc « HeadlessChrome » sur toutes ses requêtes. Configuration recommandée : headless: false avec "
            "channel: chrome."
        )

    def open(self) -> None:
        from patchright.sync_api import sync_playwright

        chrono = Chrono()
        if self._navigateur is not None:  # Chrome chaud (plafond 3) : la fenêtre reste ouverte d'une visite à l'autre
            chrono.marquer("lancement")
            self._fin_d_ouverture(chrono)
            return
        if self._nom_identite is not None:
            # Le proxy se lit avant de prendre le verrou : un fichier refusé ne laisse pas l'identité prise.
            proxy = identite.lire_proxy(self._nom_identite)
            # Refus avant tout lancement : identité bannie ou déjà prise. Chrome démarre à start_session().
            self._identite = identite.ouvrir(self._nom_identite)
            try:
                if proxy is not None:
                    self._relais = RelaisProxy(proxy, self.hotes_autorises, HOTES_CHALLENGES)
                    self._relais.demarrer()
                self._pw = sync_playwright().start()
            except BaseException:
                self.close()  # une campagne n'appelle pas `close()` si `open()` échoue : ni verrou ni relais ne restent
                raise
            chrono.marquer("lancement")
            self._profil = None
            self._fin_d_ouverture(chrono)
            return

        # Charger ou générer un profil
        natif = self._config.identite_native
        if natif:
            # Identité native : aucun profil, le navigateur se présente tel qu'il est.
            self._profil = None
            log.info("WISP en identité native (navigateur : %s)", self._config.channel or "Chromium embarqué")
        elif self._config.profil:
            self._profil = charger_ou_creer(self._config.profil)
        else:
            # Profil cohérent avec l'OS de l'hôte : le GPU réel (Metal sur
            # Apple Silicon) correspond alors au renderer WebGL annoncé.
            self._profil = generer_profil(os=_HOTE_OS)
        if self._profil is not None:
            log.info(
                "Profil WISP : %s (OS=%s, GPU=%s)",
                self._profil.nom,
                self._profil.os,
                self._profil.gpu_renderer[:50],
            )
        chrono.marquer("profil")

        # Démarrer Patchright avec verrou réseau
        self._pw = sync_playwright().start()
        chrono.marquer("lancement")
        # Ce qui reste à dire (identité native sans interface, canal de repli) : la version du navigateur se lit
        # maintenant, et c'est elle qui décide si l'UA natif peut être corrigé au lancement.
        self._avertir_identite_native_sans_interface()
        self._avertir_canal_de_repli()
        # Aligner la version Chrome annoncée sur le Chromium réellement lancé (UA figé/réduit comme un vrai Chrome).
        if self._profil is not None and self._canal_de_lancement() in (None, CANAL_SANS_INTERFACE):
            self._aligner_profil_sur_chromium()
        tous_hotes = tuple(self.hotes_autorises) + HOTES_CHALLENGES
        verrou = self._proxy_navigateur(tous_hotes)
        args = [
            "--disable-blink-features=AutomationControlled",
            "--enable-features=NetworkService,NetworkServiceInProcess",
        ]
        # ── GPU / backend graphique : cohérence avec le profil déclaré ──
        profil = self._profil  # `open()` en donne un hors identité native
        if natif:
            # Aucun réglage de lancement ajouté, hors le partitionnement du stockage tiers, les arguments WebGL
            # (Linux sans carte graphique avec interface) et, sans interface, l'UA du navigateur sans la marque
            # « Headless » (`_ua_natif_sans_interface`).
            args = arguments_natifs(headless=self._config.headless, hote_os=_HOTE_OS, sans_gpu=sans_carte_graphique())
            ua_natif = self._ua_natif_sans_interface() if self._config.headless else None
            if ua_natif is not None:
                args.append(f"--user-agent={ua_natif}")
        elif profil is not None and profil.os == "macos" and _HOTE_OS == "macos":
            # macOS + profil macOS : Metal réel, cohérent avec renderer Apple.
            args += ["--use-gl=angle", "--use-angle=metal", "--ignore-gpu-blocklist"]
        elif _HOTE_OS == "linux":
            # Linux serveur : /dev/shm souvent petit (Docker), Chrome crashe sans ceci.
            args += ["--disable-dev-shm-usage"]
            # Pas de --disable-gpu : on laisse Chromium utiliser le GPU si disponible
            # (Mesa/NVIDIA natif), sinon il bascule sur SwiftShader automatiquement.
            # Notre webgl.js détecte SwiftShader et masque ses paramètres distinctifs.

        if not natif:
            args += arguments_webrtc(avec_proxy=verrou is not None)  # pas de fuite d'adresse par WebRTC
            # Partitionnement du stockage tiers rétabli aussi pour l'identité réécrite : sans lui, rebrowser
            # `storagePartitioning` est rouge (Patchright coupe `ThirdPartyStoragePartitioning`). Posé en dernier pour
            # l'emporter sur le `--disable-features` par défaut de Patchright (le dernier gagne).
            args.append(ARGUMENT_STOCKAGE_TIERS_PARTITIONNE)

        if self._profil is not None:
            # Le navigateur entier (workers, envois à la fermeture d'une page, redirections) ne connaît que l'UA du
            # profil : plus de « HeadlessChrome » d'origine (PLAN § 2). Identité native : rien n'est imposé.
            args.append(entetes_profil.argument_user_agent(self._profil))
            # Langues du profil : `navigator.languages` rend les étiquettes seules, dans l'ordre de
            # `Accept-Language` (voir `entetes.argument_accept_lang`), et le formatage des dates suit `--lang`.
            args.append(entetes_profil.argument_accept_lang(self._profil))
            args.append(f"--lang={self._profil.locale}")

        if not self._config.headless:
            args += argument_position_fenetre()  # toujours en dernier : rien ne l'écrase

        self._navigateur = self._pilote.chromium.launch(
            headless=self._config.headless,
            channel=self._canal_de_lancement(),
            proxy=cast("ProxySettings | None", verrou),  # `ProxySettings` : un TypedDict, `server` en tête
            args=args,
            ignore_default_args=None
            if natif
            else [
                "--disable-extensions",
                "--disable-default-apps",
                "--disable-component-extensions-with-background-pages",
                "--enable-automation",
                # Retirés aussi par rebrowser-patches : ces flags sont absents d'un
                # Chrome normal et constituent des signaux d'automatisation.
                "--disable-popup-blocking",
                "--disable-ipc-flooding-protection",
            ],
        )
        chrono.marquer("navigateur")
        self._fin_d_ouverture(chrono)

    def _fin_d_ouverture(self, chrono: Chrono) -> None:
        """Garde les durées de l'ouverture (`open()`), dites au journal en `debug` : un lancement de navigateur lent
        est nommé là aussi, et rendu avec les mesures de la première visite (`start_session`)."""
        self._etapes_ouverture = dict(chrono.etapes_ms)
        if log.isEnabledFor(logging.DEBUG):
            log.debug("moteur : ouverture en %.0f ms (%s)", chrono.total_ms, chrono.detail())

    def close(self) -> None:
        chrono = Chrono()
        if self._relais is not None:  # d'abord : si la suite lève, aucun relais ne survit au pilote
            self._relais.arreter()
            self._relais = None
        if self._navigateur is not None:
            _en_fermant("du navigateur", self._navigateur.close, chrono, "fermeture_navigateur")
            self._navigateur = None
        if self._pw is not None:
            # `pilote.stop()` ferme la connexion : il attend, lui aussi, le navigateur qui ne sort pas (mesuré :
            # `sync_playwright()` sans `nav.close()` rend la main en 30,04 s), d'où la même veille.
            _en_fermant("du pilote", self._pilote.stop, chrono, "fermeture_pilote")
            self._pw = None
        if self._identite is not None:
            self._identite.liberer()
            self._identite = None
        self._profil = None
        self._noter_les_fermetures(chrono)

    def _noter_les_fermetures(self, chrono: Chrono) -> None:
        """Rend les durées d'une fermeture avec les mesures de la visite (`fermetures_ms`) et les dit en `debug`.

        Une fermeture n'est plus muette : `fermeture_navigateur` (Playwright attend 30 s un Chrome qui ne sort pas),
        `fermeture_contexte` (la même borne, mesurée 30 073 ms une fois sur deux à vide) et `fermeture_pilote` y sont
        nommées, avec le total de la fermeture.
        """
        if not chrono.etapes_ms:
            return
        fermetures = self.mesures.details.setdefault("fermetures_ms", {})
        fermetures.update(chrono.etapes_ms)
        if log.isEnabledFor(logging.DEBUG):
            log.debug("moteur : fermeture en %.0f ms (%s)", chrono.total_ms, chrono.detail())

    @property
    def identite_courante(self) -> identite.Identite | None:
        """L'identité ouverte (mode `identite`), ou None : la récolte y note l'état de la sentinelle."""
        return self._identite

    def _lancer_identite(self):
        """Chrome sur le dossier de profil de l'identité, avec le verrou réseau du périmètre (après les options).

        Avec un proxy d'identité, Chrome n'a pour proxy que le relais, sans bypass : Playwright y ajoute `<-loopback>`,
        le local passe donc aussi par le relais, qui est le verrou. Jamais `WISP_PROXY` ni un accès direct."""
        ouverte = self._identite
        if ouverte is None:  # `start_session` l'ouvre avant : sans elle, faute de programmation
            raise RuntimeError("identité pas ouverte")
        # Identité native, toujours avec interface : stockage tiers partitionné, WebGL sans carte.
        arguments = arguments_natifs(headless=False, hote_os=_HOTE_OS, sans_gpu=sans_carte_graphique())
        if self._relais is not None:
            # Le jeton du relais (en mémoire, propre à ce lancement) : Playwright répond au 407 du relais avec lui.
            proxy = {
                "server": self._relais.adresse,
                "username": self._relais.utilisateur,
                "password": self._relais.jeton,
            }
            arguments += ARGUMENTS_PROXY_IDENTITE
        else:
            proxy = self._proxy_navigateur(tuple(self.hotes_autorises) + HOTES_CHALLENGES)
        arguments += argument_position_fenetre()  # toujours en dernier : rien ne l'écrase
        contexte = self._pilote.chromium.launch_persistent_context(
            user_data_dir=str(ouverte.dossier_profil),
            channel=self._config.channel,
            headless=False,
            no_viewport=True,
            ignore_https_errors=not self._verifier_tls,
            proxy=cast("ProxySettings | None", proxy),
            args=arguments,
        )
        self._version_chrome = contexte.browser.version if contexte.browser else None
        self._pages_visite = 0
        ouverte.debut_visite({"chrome": self._version_chrome})
        return contexte

    def _ajuster_fenetre_a_l_ecran(self, profil: ProfilNavigateur) -> None:
        """Ramène la zone d'affichage à la fenêtre que l'OS a réellement ouverte.

        Une fenêtre avec interface ne dépasse pas l'écran de la machine : un profil dont l'écran est plus grand
        que celui de l'hôte (1728x1117 sur un écran de 1680x1050) donne une fenêtre bornée par l'OS, plus
        courte que la zone d'affichage demandée (mesuré : `outerHeight` 1020 pour `innerHeight` 1080) — une
        fenêtre plus petite que sa page. L'écran annoncé reste celui du profil ; seule la zone d'affichage
        suit la fenêtre réelle. Sans interface, aucune fenêtre ne borne (rien à ajuster).
        """
        contexte, page = self._contexte, self._page
        if contexte is None or page is None:  # sans session ouverte, rien à ajuster
            return
        try:
            cdp = contexte.new_cdp_session(page)
            fenetre = cdp.send("Browser.getWindowForTarget")["windowId"]
            bornes = cdp.send("Browser.getWindowBounds", {"windowId": fenetre})["bounds"]
            vp = profil.viewport()
            marge = HAUTEUR_FENETRE_HORS_PAGE[profil.os]
            largeur = min(vp["width"], bornes["width"])
            hauteur = min(vp["height"], bornes["height"] - marge)
        except Exception as exc:  # noqa: BLE001 — étape best-effort : ne doit jamais empêcher la session
            log.warning("Fenêtre non lue (%s) : zone d'affichage du profil gardée", exc)
            return
        if largeur >= vp["width"] and hauteur >= vp["height"]:
            return
        cdp.send(
            "Emulation.setDeviceMetricsOverride",
            {
                "width": largeur,
                "height": hauteur,
                "deviceScaleFactor": profil.device_pixel_ratio,
                "mobile": False,
                "screenWidth": profil.screen_width,
                "screenHeight": profil.screen_height,
            },
        )
        log.info("Fenêtre bornée par l'écran : zone d'affichage %dx%d", largeur, hauteur)

    def _nouvelle_visite(self) -> None:
        """Une session est une visite (un Chrome relancé pour une identité) : rien n'y a encore été défilé, aucune page
        n'y a encore été vue."""
        self._defile_dans_la_visite = False
        self._debuts_pages = []

    def start_session(self) -> None:
        self._nouvelle_visite()
        self.mesures = MesuresSession()
        self.mesures.details["requetes_bloquees"] = 0
        self.mesures.details["ressources_bloquees"] = 0
        self.mesures.details["navigations_retentees"] = 0
        self.mesures.details["defis_resolus"] = []
        # Les étapes de l'ouverture (`open()`) sont rendues avec celles de la visite : un Chrome qui met 5 s à
        # sortir est nommé de la même façon qu'une page qui met 5 s à se lire.
        self.mesures.details["etapes_ms"] = dict(self._etapes_ouverture)
        chrono = Chrono()

        profil = self._profil
        navigateur = self._navigateur
        # Mode `identite` : Chrome est lancé par `_lancer_identite` (contexte persistant), donc aucun `_navigateur`
        # séparé ; les autres modes passent par `open()`, qui le lance.
        if navigateur is None and self._identite is None:
            raise RuntimeError("navigateur pas lancé")
        if self._identite is not None:
            self._identite.verifier_etat()  # avant Chrome : une identité bannie depuis la visite d'avant ne revient pas
            chrono.marquer("identite")
            self._contexte = self._lancer_identite()
        elif navigateur is None:  # le garde ci-dessus, relu pour les types (`_identite` absent)
            raise RuntimeError("navigateur pas lancé")
        elif profil is None:
            # Identité native : rien n'est imposé au navigateur, ni fenêtre, ni User-Agent, ni en-tête, ni
            # script d'empreinte. Seul reste ce que le périmètre exige (certificat local, filtre réseau).
            self._contexte = navigateur.new_context(ignore_https_errors=not self._verifier_tls, no_viewport=True)
        else:
            vp = profil.viewport()

            # Contexte navigateur avec paramètres du profil. Pas de `locale` : Playwright le poserait en
            # `Emulation.setUserAgentOverride(acceptLanguage=<une langue>)`, ce qui ramènerait
            # `navigator.languages` au seul `profil.locale` ; les langues viennent de `--accept-lang` et de la
            # préférence du navigateur (mêmes étiquettes, voir `entetes.argument_accept_lang`), le formatage
            # des dates de `--lang`. `screen` : Playwright posait l'écran égal au viewport (mesuré), il vaut
            # l'écran du profil, et la fenêtre reste dimensionnée sur le viewport.
            self._contexte = navigateur.new_context(
                ignore_https_errors=not self._verifier_tls,
                viewport=cast("ViewportSize", vp),  # un TypedDict de Playwright
                screen={"width": profil.screen_width, "height": profil.screen_height},
                user_agent=profil.user_agent,
                device_scale_factor=profil.device_pixel_ratio,
                timezone_id=profil.timezone,
                extra_http_headers={
                    "sec-ch-ua": profil.sec_ch_ua,
                    "sec-ch-ua-platform": profil.sec_ch_ua_platform,
                    "sec-ch-ua-mobile": "?0",
                    "sec-ch-ua-full-version-list": profil.sec_ch_ua.replace(
                        f'v="{profil.chrome_major}"',
                        f'v="{profil.chrome_full}"',
                    ),
                    "sec-ch-ua-model": '""',
                    "sec-ch-ua-arch": '"x86"' if profil.os != "macos" else '"arm"',
                    "sec-ch-ua-bitness": '"64"',
                    "sec-ch-ua-platform-version": f'"{profil.os_version}"',
                    "accept-language": profil.accept_language,
                },
            )

            # Injecter les scripts de furtivité
            injecter_furtivite(
                self._contexte,
                profil,
                canvas=self._config.furtivite.canvas_noise,
                webgl=self._config.furtivite.webgl_spoof,
                audio=self._config.furtivite.audio_noise,
                navigateur=self._config.furtivite.navigator_patches,
                webgpu_sans_adaptateur=sans_carte_graphique(),
                marqueur=bool(self.options.get("marqueur", False)),
            )

        # Filtre réseau : périmètre + widgets de challenge
        self._contexte.route("**/*", self._filtrer)
        chrono.marquer("contexte")

        # Nouvelle page
        pages_ouvertes = self._contexte.pages if self._identite is not None else []
        self._page = pages_ouvertes[0] if pages_ouvertes else self._contexte.new_page()
        chrono.marquer("onglet")
        if profil is not None and self._identite is None:
            # UA et marques `sec-ch-ua` au niveau du navigateur (CDP) : couvrent redirections et envois tardifs
            entetes_profil.surveiller_pages(self._contexte, profil)
        if profil is not None and not self._config.headless:
            self._ajuster_fenetre_a_l_ecran(profil)
        self._onglet.on("request", lambda _: self._compter("request_count"))
        self._onglet.on("request", self._compter_ressource)
        self._onglet.on("requestfailed", lambda _: self._compter("error_count"))
        self._onglet.on("response", self._noter_reponse)
        self._onglet.on("requestfinished", self._noter_fin_de_requete)
        self._onglet.on("response", self._noter_navigation)
        self._reponse = None
        if profil is None:  # taille réelle de la fenêtre, pour les mouvements de souris
            largeur, hauteur = self._onglet.evaluate("[window.innerWidth, window.innerHeight]")
            vp = {"width": int(largeur), "height": int(hauteur)}

        # Simulateurs de comportement humain
        cfg_s = self._config.souris
        self._souris = SimulateurSouris(
            self._page,
            viewport_w=vp["width"],
            viewport_h=vp["height"],
            a=cfg_s.fitts_a,
            b=cfg_s.fitts_b,
            overshoot_proba=cfg_s.overshoot_proba,
            bruit_vitesse=cfg_s.bruit_vitesse,
        )
        cfg_c = self._config.clavier
        self._clavier = SimulateurClavier(
            self._page,
            wpm_moyen=cfg_c.wpm_moyen,
            proba_erreur=cfg_c.proba_erreur,
            fatigue_par_caractere=cfg_c.fatigue_par_caractere,
        )
        cfg_d = self._config.defilement
        self._defilement = SimulateurDefilement(
            self._page,
            mode=cfg_d.mode,
            pixels_par_tick=cfg_d.pixels_par_tick,
        )
        chrono.marquer("simulateurs")
        self.mesures.details["etapes_ms"].update(chrono.etapes_ms)
        if log.isEnabledFor(logging.DEBUG):
            log.debug(
                "moteur : nouvelle session en %.0f ms (%s)",
                sum(self.mesures.details["etapes_ms"].values()),
                ", ".join(f"{nom} {duree:.0f} ms" for nom, duree in self.mesures.details["etapes_ms"].items()),
            )

    def ajouter_cookies(self, cookies: list[dict[str, Any]]) -> None:
        """Verse des cookies dans le contexte de la session (le moteur `auto` : ceux que le cran HTTP a reçus, pour que
        le navigateur soit le même visiteur). À appeler après `start_session`, avant la première page."""
        if cookies and self._contexte is not None:
            # Les cookies viennent de `curl_cffi` (`list[dict[str, Any]]`) : même forme, pas le `TypedDict`
            # `SetCookieParam` de Playwright.
            self._contexte.add_cookies(cast("Any", cookies))

    def cookies_du_contexte(self) -> list[dict[str, Any]]:
        """Les cookies du contexte navigateur (vide si pas de contexte ouvert)."""
        if self._contexte is None:
            return []
        try:
            return self._contexte.cookies()  # type: ignore[return-value]
        except Exception:
            return []

    def close_session(self) -> None:
        if self._contexte is None:
            return
        chrono = Chrono()
        try:
            self._onglet.goto("about:blank")
        except Exception:
            pass
        # `contexte.close()` n'a aucune borne connue (mesuré > 120 s sur un navigateur gelé) : la veille de
        # `_en_fermant` dit où elle attend, au lieu de laisser un blocage muet.
        _en_fermant("du contexte", self._contexte.close, chrono, "fermeture_contexte")
        if self._identite is not None:
            self._identite.fin_visite(pages=self._pages_visite)  # le statut marqué par la sentinelle, sinon ok
        self._contexte = None
        self._page = None
        self._souris = None
        self._clavier = None
        self._defilement = None
        self._noter_les_fermetures(chrono)

    # ── Filtrage réseau ────────────────────────────────────────────────

    def _filtrer(self, route) -> None:
        url = route.request.url
        # Garde de la récolte : le cadre principal ne demande que les hôtes de la recette. Elle ne voit que ce que
        # `route` intercepte (pas les sauts d'une redirection) ; les sous-ressources (images, scripts, CDN)
        # ne sont pas concernées. Le contrôle de l'adresse où l'on atterrit est refait par le parcours.
        if self.hotes_navigation is not None and route.request.is_navigation_request():
            cadre = route.request.frame
            hote = urlsplit(url).hostname or ""
            if (cadre is None or cadre.parent_frame is None) and not correspond(hote, self.hotes_navigation):
                self.mesures.details["requetes_bloquees"] += 1
                route.abort("blockedbyclient")
                return
        autorise = est_autorisee(url, self.hotes_autorises)
        challenge = not autorise and est_autorisee(url, HOTES_CHALLENGES)

        # Les widgets de challenge ne naviguent jamais en top-level
        if challenge and route.request.is_navigation_request():
            frame = route.request.frame
            if frame is not None and frame.parent_frame is None:
                self.mesures.details["requetes_bloquees"] += 1
                route.abort("blockedbyclient")
                return

        if autorise or challenge:
            # Mode rapide : couper les ressources lourdes (images, médias, polices) sans les télécharger.
            if self._bloquer_ressources and route.request.resource_type in self.RESSOURCES_LOURDES:
                self.mesures.details["ressources_bloquees"] += 1
                route.abort()
                return
            if self._config.identite_native:
                route.continue_()  # la requête repart telle que le navigateur l'a faite
                return
            # Nettoyer les en-têtes qui trahissent Headless
            # Filet (la cause est traitée au lancement et par CDP) + `x-client-data` vers Google seulement.
            headers = entetes_profil.completer_en_tetes(route.request.headers, url, self._profil)
            route.continue_(headers=headers)
        else:
            self.mesures.details["requetes_bloquees"] += 1
            route.abort("blockedbyclient")

    def _noter_reponse(self, reponse) -> None:
        if reponse.request.resource_type in ("fetch", "xhr"):
            if not self._meme_hote(reponse.url) and not self._sous_domaine_declare(reponse.url):
                # un autre hôte (mesure, publicité) : seulement compté, il ne prend aucune des places de la liste
                if "json" in str(reponse.headers.get("content-type", "")).lower():
                    self._autres_donnees += 1
            elif len(self._reponses_donnees) < RELEVE_MAX:
                self._reponses_donnees.append(reponse)  # le corps se lit plus tard, hors du gestionnaire
        if reponse.request.is_navigation_request() and reponse.frame == self._onglet.main_frame:
            self._reponse = reponse
            self._pages_visite += 1
        elif reponse.status == 403 and self._meme_hote(reponse.url):
            # Le corps n'est pas lu ici : l'API synchrone de Playwright ne le permet pas dans un gestionnaire
            # d'événement. Il est lu par `refus_ressources`.
            self._refus_ressources.append(reponse)
            self._n_ressources_refusees += 1

    def _compter_ressource(self, requete) -> None:
        """Événement `request` : une requête qui n'est pas une navigation est une sous-ressource de la page."""
        if not requete.is_navigation_request():
            self._n_ressources += 1

    def ressources_de_la_page(self) -> tuple[int, int]:
        """(demandées, refusées) : les sous-ressources de la dernière navigation (images, scripts, appels de données,
        polices, y compris celles que le mode rapide coupe), et parmi elles celles refusées par un 403 du même hôte.
        Un appel parti après le chargement n'est compté que s'il est arrivé avant la lecture."""
        return self._n_ressources, self._n_ressources_refusees

    def _noter_fin_de_requete(self, requete) -> None:
        """Événement `requestfinished` : si c'est la requête d'un refus gardé, son corps est arrivé et se lit sans
        attendre. Playwright livre `response` avant `requestfinished`."""
        if any(r.request is requete for r in self._refus_ressources):
            self._refus_finis.add(id(requete))
        if any(r.request is requete for r in self._reponses_donnees):
            self._donnees_finies.add(id(requete))

    def _meme_hote(self, url: str) -> bool:
        """`url` est-elle sur le même hôte que la page affichée ?"""
        try:
            hote_page = (urlsplit(self._onglet.url).hostname or "").lower()
        except Exception:  # noqa: BLE001 — page fermée
            return False
        return bool(hote_page) and (urlsplit(url).hostname or "").lower() == hote_page

    def _sous_domaine_declare(self, url: str) -> bool:
        """`url` est-elle sur un sous-domaine du site de la page (`api.<hôte>`) que la recette déclare
        (`hotes_navigation` : l'hôte ou un joker `*.hôte`) ? Sans déclaration, jamais : le sous-domaine n'est alors
        que compté."""
        if not self.hotes_navigation:
            return False
        try:
            hote_page = (urlsplit(self._onglet.url).hostname or "").lower()
        except Exception:  # noqa: BLE001 — page fermée
            return False
        hote = (urlsplit(url).hostname or "").lower()
        return meme_site(hote_page, hote) and correspond(hote, self.hotes_navigation)

    def refus_ressources(self) -> list[RefusRessource]:
        """Les 403 reçus pour des ressources de la page (photo, appel de données du même hôte) depuis le dernier appel :
        (adresse, 403, nature du défi servi à la place ou None, motif lu dans le corps).

        L'API synchrone de Playwright ne livre ses événements que pendant un appel : un appel léger les fait arriver
        avant de lire la liste. Un corps pas encore arrivé est attendu au plus `ATTENTE_CORPS_MS`."""
        if self._page is not None:
            try:
                self._onglet.evaluate("0")
                for _ in range(ATTENTE_CORPS_MS // PAS_CORPS_MS):
                    if all(id(r.request) in self._refus_finis for r in self._refus_ressources):
                        break
                    self._onglet.wait_for_timeout(PAS_CORPS_MS)
            except Exception:  # noqa: BLE001 — page fermée ou en navigation : on rend ce qu'on a
                pass
        refus, self._refus_ressources = self._refus_ressources, []
        finis, self._refus_finis = self._refus_finis, set()
        return [RefusRessource(r.url, 403, *self._lire_le_refus(r, id(r.request) in finis)) for r in refus]

    def releve_json(self, hote: str) -> Releve:
        """Les réponses JSON que la page a reçues (appels `fetch` et XHR) depuis le dernier relevé : celles de `hote`
        sont décrites (adresse, méthode, statut, `Content-Type`, taille, clés), celles d'un autre hôte seulement
        comptées (leur corps n'est jamais demandé). Vide le relevé. Un corps pas encore arrivé est attendu au plus
        `ATTENTE_CORPS_MS` puis la réponse est décrite sans corps."""
        if self._page is not None:
            try:
                self._onglet.evaluate("0")  # l'API synchrone de Playwright ne livre ses événements que pendant un appel
                for _ in range(ATTENTE_CORPS_MS // PAS_CORPS_MS):
                    if all(id(r.request) in self._donnees_finies for r in self._reponses_donnees):
                        break
                    self._onglet.wait_for_timeout(PAS_CORPS_MS)
            except Exception:  # noqa: BLE001 — page fermée ou en navigation : on rend ce qu'on a
                pass
        reponses, self._reponses_donnees = self._reponses_donnees, []
        finies, self._donnees_finies = self._donnees_finies, set()
        decrites: list[ReponseJson] = []
        autres, self._autres_donnees = self._autres_donnees, 0
        for r in reponses:
            entetes = {str(k).lower(): str(v) for k, v in r.headers.items()}
            genre = entetes.get("content-type", "")
            if "json" not in genre.lower():
                continue
            sous_domaine = False
            if (urlsplit(r.url).hostname or "").lower() != hote.lower():
                sous_domaine = self.hotes_navigation is not None and (
                    meme_site(hote, urlsplit(r.url).hostname or "")
                    and correspond(urlsplit(r.url).hostname or "", self.hotes_navigation)
                )
                if not sous_domaine:
                    autres += 1
                    continue
            taille = int(entetes["content-length"]) if entetes.get("content-length", "").isdigit() else None
            corps = None
            if id(r.request) in finies and (taille is None or taille <= REPONSE_MAX):
                try:
                    corps = r.body()
                except Exception:  # noqa: BLE001 — corps oublié par le navigateur, redirection : décrite sans corps
                    corps = None
            corps_requete = None
            if r.request.method.upper() == "POST":
                try:
                    envoye = r.request.post_data  # le corps de la requête, tel que la page l'a envoyé
                except Exception:  # noqa: BLE001 — corps binaire ou oublié : le POST est décrit sans corps (pas rejoué)
                    envoye = None
                if isinstance(envoye, str) and envoye.strip() and len(envoye) <= CORPS_REQUETE_MAX:
                    corps_requete = envoye
            elif corps is not None:  # `--garder-pages` : l'appel observé est gardé (GET seulement, jamais un en-tête)
                pages_gardees.noter(r.url, moteur=pages_gardees.APPEL, statut=r.status, type_contenu=genre, corps=corps)
            decrites.append(
                replace(
                    decrire(
                        r.url,
                        r.request.method,
                        r.status,
                        genre,
                        corps,
                        octets=taille if corps is None else None,
                        corps_requete=corps_requete,
                        entetes_requete=self._entetes_de_la_requete(r.request),
                    ),
                    sous_domaine=sous_domaine,
                )
            )
        return Releve(tuple(decrites), autres)

    @staticmethod
    def _entetes_de_la_requete(requete: Any) -> dict[str, str]:
        """Les en-têtes que le script de la page a ajoutés à son appel (ni ceux du navigateur, ni un compte)."""
        try:
            return entetes_de_page(requete.headers)
        except Exception:  # noqa: BLE001 — requête oubliée par le navigateur : décrite sans en-tête
            return {}

    def cliquer_une_fois(self, selecteur: str) -> None:
        """UN clic sur un élément de la page elle-même (cadre principal : jamais un cadre d'un autre site), puis attend
        que le réseau se calme. Refusé (`ValueError`, avec le motif) si la page est un défi, si rien ne correspond, si
        l'élément est invisible ou est un cadre. Ne clique jamais deux fois et ne résout aucun défi."""
        if detecter_defi_ressource(self._onglet.content(), self.etat_page()[2]) is not None:
            raise ValueError("la page est un défi : aucun clic")
        cible = self._onglet.locator(selecteur).first  # un locator de la page ne voit pas l'intérieur d'un cadre
        if cible.count() == 0:
            raise ValueError(f"aucun élément de la page ne correspond à « {selecteur} »")
        if cible.evaluate("e => e.tagName.toLowerCase()") in ("iframe", "frame"):
            raise ValueError("l'élément est un cadre : on ne clique que sur la page elle-même")
        if not cible.is_visible():
            raise ValueError("l'élément est invisible : on ne clique pas sur un piège")
        # Une bannière de consentement OneTrust intercepte les clics de la page ; elle apparaît en asynchrone, après
        # `_resoudre_defis`. La refuser ici (jamais accepter), puis laisser la bannière se retirer avant le clic.
        if defi_onetrust.est_banniere(self._page):
            defi_onetrust.refuser(self._page, self._souris)
            self._onglet.wait_for_timeout(800)
        # Bandeau de cookies « cookie-compliance-banner » (Viagogo) : même chemin que OneTrust, refus par
        # « Gérer les préférences » puis « Tout rejeter » (jamais « Tout autoriser »).
        if defi_bandeau_cookies.est_banniere(self._page):
            defi_bandeau_cookies.refuser(self._page, self._souris)
            self._onglet.wait_for_timeout(800)
        if self._config.souris.actif and self._souris:
            try:
                self._souris.deplacer_vers_element(selecteur)
                tempo.pause_avant_clic()
            except Exception:  # noqa: BLE001 — le geste est un confort : le clic suit quand même
                pass
        cible.click(timeout=5_000)
        self._attendre_le_calme()

    # ── Chargement par lots (`chargement.PageChargeable`) ──────────────

    def compter(self, selecteur: str) -> int:
        """Combien d'éléments de la page correspondent au sélecteur (0 si la page change au même instant)."""
        try:
            return self._onglet.locator(selecteur).count()
        except Exception:  # noqa: BLE001 — page en navigation : rien de compté
            return 0

    def defiler_vers_le_bas(self) -> None:
        """Descend vers le bas de la page par des gestes de défilement humains (au plus 8 de 1 200 px), ce qui
        réveille un défilement infini."""
        for _ in range(8):
            try:
                reste = self._onglet.evaluate(
                    "document.documentElement.scrollHeight - window.scrollY - window.innerHeight"
                )
            except Exception:  # noqa: BLE001 — page en navigation
                return
            if reste <= 40:
                return
            self.defiler(min(int(reste), 1200))
            self._onglet.wait_for_timeout(150)

    def cliquer(self, selecteur: str) -> bool:
        """Clique le bouton « voir plus » s'il est là, visible et actif ; `False` sinon (ou si la page est un défi)."""
        try:
            cible = self._onglet.locator(selecteur).first
            if cible.count() == 0 or not cible.is_visible() or not cible.is_enabled():
                return False
            # Dans la fenêtre d'abord : le geste de la souris vers un bouton à des milliers de pixels de l'écran (liste
            # longue) n'en finit pas.
            cible.scroll_into_view_if_needed(timeout=5_000)
            self.cliquer_une_fois(selecteur)
        except Exception:  # noqa: BLE001 — défi (ValueError), élément disparu entre-temps : plus de bouton
            return False
        return True

    def est_visible(self, selecteur: str) -> bool:
        """L'élément est-il visible (et non un piège : `display:none`, taille nulle) ?"""
        try:
            return self._est_visible(selecteur)
        except Exception:  # noqa: BLE001 — page en changement : rien n'est visible
            return False

    def attendre(self, secondes: float) -> None:
        self._onglet.wait_for_timeout(int(secondes * 1000))

    def _attendre_le_calme(self) -> None:
        """Après un clic : attend que plus aucune requête ne parte (`CALME_RESEAU_MS` de silence et les réponses de
        données arrivées), `ATTENTE_RESEAU_MS` au plus. L'état « réseau calme » de Playwright ne sert pas : la page l'a
        déjà atteint avant le clic."""
        calme, vues = 0, -1
        try:
            for _ in range(ATTENTE_RESEAU_MS // PAS_CORPS_MS):
                self._onglet.wait_for_timeout(PAS_CORPS_MS)
                arrivees = all(id(r.request) in self._donnees_finies for r in self._reponses_donnees)
                if self.mesures.request_count == vues and arrivees:
                    calme += PAS_CORPS_MS
                    if calme >= CALME_RESEAU_MS:
                        return
                else:
                    calme, vues = 0, self.mesures.request_count
        except Exception:  # noqa: BLE001 — page fermée ou en navigation : on relève ce qui est arrivé
            pass

    @staticmethod
    def _lire_le_refus(reponse, finie: bool) -> tuple[str | None, str | None]:
        """(nature du défi servi à la place de la ressource, motif de l'Arena), lus dans son corps et ses en-têtes
        (`detecter_defi_ressource`, `motif_de_refus`). Requête pas finie : le corps n'est pas demandé (Playwright
        l'attendrait sans fin), `(None, MOTIF_NON_LU)`. Corps illisible (page fermée, corps oublié par le
        navigateur) : `(None, None)`, donc refus franc, comme avant."""
        if not finie:
            return None, MOTIF_NON_LU
        try:
            corps, entetes = reponse.text(), reponse.headers
        except Exception:  # noqa: BLE001 — erreur de Playwright, corps binaire : prudence
            return None, None
        return detecter_defi_ressource(corps, entetes), motif_de_refus(corps)

    def _compter(self, champ: str) -> None:
        setattr(self.mesures, champ, getattr(self.mesures, champ) + 1)

    # ── Navigation ─────────────────────────────────────────────────────

    def _proxy_navigateur(self, tous_hotes: tuple[str, ...]) -> dict[str, str] | None:
        """Proxy de lancement du navigateur.

        - Mode strict : verrou réseau (mandataire bloquant, tout hors liste échoue).
        - Mode illimité : un proxy utilisateur (`WISP_PROXY`, pour scraper via proxy / rotation
          d'IP) s'il est défini, sinon aucun proxy. Le proxy vient de l'environnement, jamais du code.
        """
        verrou = proxy_verrou(tous_hotes)
        if verrou is None:
            proxy_user = os.environ.get("WISP_PROXY")
            if proxy_user:
                return {"server": proxy_user}
        return verrou

    def _avec_proxy_navigateur(self) -> bool:
        """Sort-il par un proxy (verrou du mode strict ou `WISP_PROXY`) ? Même test qu'au lancement."""
        return self._proxy_navigateur(tuple(self.hotes_autorises) + HOTES_CHALLENGES) is not None

    # Au-delà de cette attente demandée par `Retry-After`, le pilote ne dort pas dans la navigation (le navigateur reste
    # ouvert, la session tourne) : il rend la réponse, c'est le parcours (sentinelle, débit par hôte) qui décide.
    RETRY_AFTER_MAX_S = 60.0

    @staticmethod
    def _backoff(essai: int, retry_after: float | None = None) -> float:
        """Attente exponentielle plafonnée, avec gigue (évite les rafales synchronisées) ; un `Retry-After` du serveur
        est obéi en entier s'il est plus long (`max`), la gigue ne fait qu'ajouter."""
        return max(retry_after or 0.0, min(0.5 * (2**essai), 8.0)) + random.uniform(0, 0.3)

    def _naviguer_avec_essais(self, url: str, attente: AttenteGoto):
        """goto avec nouvelles tentatives sur échec transitoire (exception réseau, 429, 5xx)."""
        derniere_exc: Exception | None = None
        for essai in range(self._nb_essais):
            try:
                reponse = self._onglet.goto(url, wait_until=attente)
            except Exception as exc:  # noqa: BLE001 — erreurs réseau Playwright : on retente
                derniere_exc = exc
                if essai + 1 >= self._nb_essais:
                    raise
                self.mesures.details["navigations_retentees"] += 1
                time.sleep(self._backoff(essai))
                continue
            status = reponse.status if reponse is not None else None
            if status in self.STATUTS_TRANSITOIRES and essai + 1 < self._nb_essais:
                en_tetes = getattr(reponse, "headers", None) or {}
                brut = next((str(v) for k, v in en_tetes.items() if str(k).lower() == "retry-after"), None)
                retry_after = lire_retry_after(brut)
                if retry_after is not None and retry_after > self.RETRY_AFTER_MAX_S:
                    return reponse
                self.mesures.details["navigations_retentees"] += 1
                time.sleep(self._backoff(essai, retry_after))
                continue
            return reponse
        if derniere_exc is None:  # pragma: no cover — sans exception, la boucle aurait rendu la réponse
            raise RuntimeError("navigation sans réponse")
        raise derniere_exc  # pragma: no cover

    def navigate(self, url: str) -> ResultatNavigation:
        self.verifier(url)
        chrono = Chrono()
        self._refus_ressources = []  # ceux de la page d'avant ont déjà été lus (ou n'ont plus de sens)
        self._refus_finis = set()
        self._n_ressources = self._n_ressources_refusees = 0
        self._reponses_donnees, self._donnees_finies = [], set()  # ceux de la page d'avant, idem
        self._autres_donnees = 0
        # Mode rapide : DOM prêt suffit (on n'attend pas les ressources, déjà coupées).
        attente: AttenteGoto = "domcontentloaded" if self._bloquer_ressources else "load"
        reponse = self._naviguer_avec_essais(url, attente)
        duree = chrono.marquer("goto")
        self.mesures.navigation_time += duree
        status = reponse.status if reponse is not None else None
        if status is not None and status >= 400:
            self.mesures.error_count += 1

        # Interaction post-chargement (comportement humain) : elle attend exprès (2,8 à 7,2 s), elle est
        # donc notée sans être annoncée.
        if self._config.interaction_post_page:
            self._interaction_selon_lecture()
            chrono.marquer("interaction", annoncer=False)

        # Détection et résolution des défis de l'Arena (une attente voulue : note sans annonce).
        if self.options.get("resoudre_defis", True):
            deja = len(self.mesures.details["defis_resolus"])
            self._resoudre_defis()
            chrono.marquer("defis", annoncer=False)
            # la page finale, arrivée après un défi, n'a encore reçu aucun geste.
            if self._config.interaction_post_page and len(self.mesures.details["defis_resolus"]) > deja:
                self._interaction_selon_lecture()
                chrono.marquer("interaction_defi", annoncer=False)

        status = self._statut_apres_defi(reponse, status)
        chrono.marquer("statut", annoncer=False)
        if log.isEnabledFor(logging.DEBUG):
            log.debug("moteur : lecture de %s en %.0f ms (%s)", url, chrono.total_ms, chrono.detail())
        if chrono.total_ms > SEUIL_LECTURE_S * 1000:
            log.warning("moteur : lecture lente de %s : %.0f ms (%s)", url, chrono.total_ms, chrono.detail())
        self.mesures.details["lecture_ms"] = dict(chrono.etapes_ms)
        return ResultatNavigation(status, self._onglet.url, duree, dict(chrono.etapes_ms))

    def _statut_apres_defi(self, premiere, statut: int | None) -> int | None:
        """Le statut de la page telle qu'elle est maintenant : un défi qui se franchit seul (le navigateur recharge la
        même adresse) rend d'abord son 403, puis un 200 ; garder le premier ferait arrêter la passe sur un défi déjà
        franchi. Sur un 403 ou 503 jugé `défi`, on attend (au plus `ATTENTE_DEFI_SEUL_S`, sans aucun geste) la page qui
        le remplace ; un refus franc, lui, ne fait rien attendre."""
        if statut in (403, 503) and self._reponse is premiere:
            entetes = {k.lower(): v for k, v in (premiere.headers or {}).items()} if premiere is not None else {}
            try:
                defi = juger(statut, entetes, self._onglet.content()).etat == "defi"
            except Exception:  # noqa: BLE001 — la page peut être en train de changer : on garde le statut reçu
                defi = False
            fin = time.monotonic() + ATTENTE_DEFI_SEUL_S
            # Attendre la navigation FINALE : tant que la réponse du cadre est la première ou une redirection (3xx), la
            # page n'est pas arrivée ; puis son DOM (`domcontentloaded`), dans le temps qui reste.
            while defi and time.monotonic() < fin:
                courante = self._reponse
                if courante is not None and courante is not premiere and not 300 <= (courante.status or 0) < 400:
                    break
                self._onglet.wait_for_timeout(PAS_DEFI_SEUL_MS)
            if defi and self._reponse is not premiere:
                try:
                    self._onglet.wait_for_load_state(
                        "domcontentloaded", timeout=max(1.0, (fin - time.monotonic()) * 1000)
                    )
                except Exception:  # noqa: BLE001 — la page peut encore bouger : on garde ce qui est arrivé
                    pass
        if self._reponse is not None and self._reponse is not premiere:
            return self._reponse.status
        return statut

    def _interaction_selon_lecture(self) -> None:
        """Page parcourue vite (`lecture_legere`) : l'interaction légère, mesurée à 2,8 s au lieu de 7,2 s ; sinon
        l'interaction complète. Option `lecture_humaine` : le séjour humain de `sejour.py` à la place."""
        if self.lecture_sans_geste:
            self._attendre_le_calme()  # aucun geste, mais les appels que la page lance après son chargement arrivent
            return
        if self.options.get("lecture_humaine") is True:
            self._sejour_humain()
            return
        if self.lecture_legere:
            self._interaction_post_clic_navigation()
        else:
            self._interaction_post_chargement()

    def _sejour_humain(self) -> None:
        """Option `lecture_humaine` : reste dans la page le temps du plan de `sejour.py`, avec des mouvements de souris
        courbes (`SimulateurSouris`, jamais `mouse.move(steps=…)`) et des défilements. Ainsi, quand le bilan de la page
        part (10 s après le premier événement, ou à la sortie), il porte un comportement réaliste."""
        try:
            debut_total = time.monotonic()
            plan = sejour.plan_du_sejour(random)
            echeance = debut_total + sum(e.duree_s for e in plan if e.genre == "pause")
            for etape in plan:
                if etape.genre == "pause":
                    reste = min(etape.duree_s, max(0.0, echeance - time.monotonic()))
                    time.sleep(reste)
                elif etape.genre == "souris":
                    souris = self._souris_courbe()
                    x, y = souris.position
                    souris.deplacer_vers(
                        max(20.0, min(self._config.viewport_width - 20.0, x + etape.dx)),
                        max(20.0, min(self._config.viewport_height - 20.0, y + etape.dy)),
                        largeur_cible=60.0,
                    )
                elif self._defilement is not None and self._config.defilement.actif:
                    premiere = self._premiere_page_defilable() if etape.dx > 0 else False
                    if etape.dx > 0:
                        self._defilement.defiler_bas(int(etape.dx))
                        self._defile_dans_la_visite |= premiere
                    else:
                        self._defilement.defiler_haut(int(-etape.dx))
        except Exception:  # noqa: BLE001 — un geste raté (page fermée, navigation) n'arrête jamais la récolte
            pass

    def _souris_courbe(self) -> SimulateurSouris:
        """Le simulateur de souris courbe : celui du moteur, sinon un repli (souris simulée désactivée)."""
        if self._souris is not None:
            return self._souris
        if getattr(self, "_souris_repli", None) is None:
            self._souris_repli = SimulateurSouris(self._page, self._config.viewport_width, self._config.viewport_height)
        return self._souris_repli

    def _interaction_post_chargement(self) -> None:
        """Simule un humain qui vient d'arriver sur la page."""
        try:
            tempo.pause_apres_navigation()
            if self._config.souris.actif and self._souris:
                self._souris.mouvement_aleatoire()
                tempo.pause_avant_clic()
            if self._config.defilement.actif and self._defilement:
                premiere = self._premiere_page_defilable()
                self._defilement.defiler_bas()
                self._defile_dans_la_visite |= premiere
                time.sleep(humain.pause_reflexion_ms() / 1000.0)
            # Comportement oisif : 2-4 micro-interactions (lecture + exploration)
            if self._config.souris.actif and self._souris:
                n_idle = random.randint(2, 4)
                for _ in range(n_idle):
                    tempo.pause_reflexion()
                    self._souris.mouvement_aleatoire()
                    if random.random() < 0.3 and self._defilement:
                        self._defilement.defiler_bas()
        except Exception:
            pass

    def _interaction_post_clic_navigation(self) -> None:
        """Comportement après un clic qui déclenche une navigation.

        Plus léger que _interaction_post_chargement (aller()) : l'humain
        connaît déjà le site, il scanne la nouvelle page rapidement
        avant de continuer. Injecte assez de variabilité dans les délais
        et mouvements souris pour tromper le détecteur d'entropie.
        """
        try:
            tempo.pause_apres_navigation()
            if self._config.souris.actif and self._souris:
                self._souris.mouvement_aleatoire()
                # 1-2 micro-interactions de scan
                n_scan = random.randint(1, 2)
                for _ in range(n_scan):
                    tempo.pause_reflexion()
                    self._souris.mouvement_aleatoire()
                if self._config.defilement.actif and self._defilement:
                    # la première page défilable de la visite est défilée ; ensuite, une page sur 2,5 environ.
                    premiere = self._premiere_page_defilable()
                    if premiere or random.random() < 0.4:
                        self._defilement.defiler_bas()
                        self._defile_dans_la_visite |= premiere
                tempo.hesitation(proba=0.20)
        except Exception:
            pass

    def _premiere_page_defilable(self) -> bool:
        """Vrai si aucune page défilable de la visite n'a encore été défilée et que celle-ci peut défiler.

        L'Arena (`pas_de_scroll`) relève une visite dont TOUTES les pages défilables ont été quittées sans un
        seul `scroll` dès qu'elle en compte deux : avec deux pages parcourues vite au début d'une visite (une sur cinq)
        et un défilement sur 2,5 pages légères, une visite sur treize la levait. Un lecteur qui arrive sur une page
        plus haute que la fenêtre la fait défiler au moins une fois. La page n'est lue qu'au début de la visite : une
        fois une page défilée, plus rien n'est demandé au navigateur. Une page plus courte que la fenêtre ne compte
        pas (la molette n'y donne aucun `scroll`)."""
        if self._defile_dans_la_visite:
            return False
        try:
            return bool(self._onglet.evaluate(JS_PAGE_DEFILABLE))
        except Exception:  # noqa: BLE001 — page fermée ou en navigation : on ne sait pas, la loi habituelle s'applique
            return False

    # ── Résolution des défis Arena ─────────────────────────────────────

    def _resoudre_defis(self) -> None:
        """Détecte et résout les défis de protection de l'Arena.

        Détection par URL (redirection vers /lab/defi, /lab/turnstile…) ET par attribut
        ``data-arena`` sur le body (le gardien sert parfois le défi inline, sans redirection).
        """
        url = self._onglet.url
        try:
            arena = self._onglet.evaluate("document.body?.dataset?.arena || ''")
        except Exception:
            arena = ""
        if arena:
            log.debug("_resoudre_defis: url=%s, arena=%s", url[:80], arena)

        # PoW (proof-of-work)
        if "/lab/defi" in url or arena == "defi":
            log.debug("Défi PoW détecté (url=%s, arena=%s)", "/lab/defi" in url, arena)
            if defi_pow.attendre_resolution(self._page):
                self.mesures.details["defis_resolus"].append("pow")
                self._onglet.wait_for_load_state("load")
                self._resoudre_defis()
            return

        # Turnstile
        if "/lab/turnstile" in url or arena == "turnstile":
            log.debug("Défi Turnstile détecté (url=%s, arena=%s)", "/lab/turnstile" in url, arena)
            tempo.pause_reflexion()
            if defi_turnstile.resoudre(self._page, self._souris, avant_envoi=self._patienter_sur_defi):
                self.mesures.details["defis_resolus"].append("turnstile_test")
                try:
                    self._onglet.wait_for_load_state("load", timeout=10000)
                except Exception:
                    pass
                self._resoudre_defis()
            return

        # reCAPTCHA (défi v2 de l'Arena — surtout pas la démo /lab/recaptcha-v3, qui n'est pas un défi)
        if ("/lab/recaptcha" in url and "/lab/recaptcha-v3" not in url) or arena == "recaptcha":
            log.debug("Défi reCAPTCHA détecté (url=%s, arena=%s)", "/lab/recaptcha" in url, arena)
            tempo.pause_reflexion()
            if defi_recaptcha.resoudre(self._page, self._souris, avant_envoi=self._patienter_sur_defi):
                self.mesures.details["defis_resolus"].append("recaptcha_test")
                try:
                    self._onglet.wait_for_load_state("load", timeout=10000)
                except Exception:
                    pass
                self._resoudre_defis()
            return

        # CAPTCHA demo
        if "/lab/captcha" in url or arena == "captcha":
            log.debug("CAPTCHA demo détecté (url=%s, arena=%s)", "/lab/captcha" in url, arena)
            self._resoudre_captcha_demo()
            return

        # Consentement GDPR Google (pas un défi, mais un obstacle à la navigation)
        if defi_google_consent.est_page_consentement(self._page):
            log.debug("Consentement Google détecté (url=%s)", url[:80])
            if defi_google_consent.refuser(self._page, self._souris):
                self.mesures.details["defis_resolus"].append("google_consent")
                self._resoudre_defis()
            return

        # Bandeau de consentement OneTrust (pas un défi, mais il intercepte les clics de la page)
        if defi_onetrust.est_banniere(self._page):
            log.debug("Bandeau OneTrust détecté (url=%s)", url[:80])
            if defi_onetrust.refuser(self._page, self._souris):
                self.mesures.details["defis_resolus"].append("onetrust")
                self._resoudre_defis()
            return

        # Bandeau de cookies « cookie-compliance-banner » (Viagogo, 19/12/2026 ; pas un défi, mais il intercepte
        # les clics de la page). Refus : « Gérer les préférences » puis « Tout rejeter », jamais « Tout autoriser ».
        if defi_bandeau_cookies.est_banniere(self._page):
            log.debug("Bandeau de cookies « cookie-compliance-banner » détecté (url=%s)", url[:80])
            if defi_bandeau_cookies.refuser(self._page, self._souris):
                self.mesures.details["defis_resolus"].append("bandeau_cookies")
                self._resoudre_defis()
                return

        # DataDome GeeTest slider
        if defi_datadome is not None and defi_datadome.est_page_defi(self._page):
            log.debug("Défi DataDome détecté (url=%s)", url[:80])
            if defi_datadome.resoudre(self._page, self._souris):
                self.mesures.details["defis_resolus"].append("datadome")
                try:
                    self._onglet.wait_for_load_state("load", timeout=10000)
                except Exception:
                    pass
                self._resoudre_defis()
            return

        # hCaptcha (case à cocher)
        if defi_hcaptcha is not None and defi_hcaptcha.est_page_defi(self._page):
            log.debug("Défi hCaptcha détecté (url=%s)", url[:80])
            if defi_hcaptcha.resoudre(self._page, self._souris):
                self.mesures.details["defis_resolus"].append("hcaptcha")
                try:
                    self._onglet.wait_for_load_state("load", timeout=10000)
                except Exception:
                    pass
                self._resoudre_defis()
            return

        # Défi Cloudflare (managed ou interactif) sur un site extérieur
        if defi_cloudflare.est_page_defi(self._page):
            log.debug("Défi Cloudflare détecté (url=%s)", url[:80])
            if defi_cloudflare.attendre_resolution(self._page, self._souris):
                self.mesures.details["defis_resolus"].append("cloudflare")
                try:
                    self._onglet.wait_for_load_state("load", timeout=10000)
                except Exception:
                    pass
                self._resoudre_defis()
            return

    def _noter_navigation(self, reponse) -> None:
        """Chaque navigation du cadre principal commence une page (même adresse comprise : un défi servi sur la page
        demandée, puis la page elle-même) ; une redirection fait partie de la navigation qui l'a demandée. L'heure est
        celle du navigateur (`timing.startTime`, en ms depuis 1970) : l'API synchrone ne traite l'événement qu'au
        prochain appel au navigateur, parfois des secondes plus tard."""
        try:
            requete = reponse.request
            if not requete.is_navigation_request() or requete.redirected_from is not None:
                return
            if requete.frame.parent_frame is not None:
                return
            debut_ms = requete.timing.get("startTime") or 0
        except Exception:  # noqa: BLE001 — cadre détaché, requête d'un service worker : pas une page
            return
        self._debuts_pages.append(debut_ms / 1000 if debut_ms > 0 else time.time())

    def _patienter_sur_defi(self) -> None:
        """Juste avant l'envoi d'un défi Turnstile ou reCAPTCHA : rester le temps voulu par `defis/duree.py`, d'après
        les durées des pages déjà quittées dans la session et le temps passé sur celle-ci (horloge murale, celle du
        navigateur)."""
        debuts = sorted(self._debuts_pages)
        precedentes = [fin - debut for debut, fin in itertools.pairwise(debuts)]
        ecoule = time.time() - debuts[-1] if debuts else 0.0
        attente = self._durees_defis.attente(precedentes, ecoule)
        self.mesures.details.setdefault("attentes_defis_s", []).append(round(attente, 2))
        if attente > 0:
            # Pas `time.sleep` : chaque requête de la page passe par le filtre du moteur (`route`), qui ne répond que
            # pendant un appel au navigateur ; la page reste vivante pendant l'attente.
            self._onglet.wait_for_timeout(attente * 1000)

    def _resoudre_captcha_demo(self) -> None:
        """Résout le CAPTCHA demo de l'Arena (addition simple)."""
        try:
            texte = self._onglet.text_content("label[for='reponse']") or ""
            if "+" not in texte:
                return
            parties = texte.replace("?", "").strip().split("+")
            if len(parties) != 2:
                return
            resultat = int(parties[0].strip()) + int(parties[1].strip())

            tempo.pause_reflexion()
            champ = 'input[name="reponse"]'
            if self._config.souris.actif and self._souris:
                self._souris.deplacer_vers_element(champ)
                tempo.pause_avant_clic()

            if self._config.clavier.actif and self._clavier:
                self._clavier.taper_dans(champ, str(resultat))
            else:
                self._onglet.fill(champ, str(resultat))

            tempo.pause_reflexion()

            bouton = 'button[type="submit"]'
            if self._config.souris.actif and self._souris:
                self._souris.deplacer_vers_element(bouton)
                tempo.pause_avant_clic()
            self._onglet.click(bouton)

            try:
                self._onglet.wait_for_load_state("load", timeout=10000)
            except Exception:
                pass
            self.mesures.details["defis_resolus"].append("captcha_demo")
            self._resoudre_defis()
        except Exception as e:
            log.warning("Échec résolution CAPTCHA demo : %s", e)

    # ── Actions sur la page ────────────────────────────────────────────

    def click(self, selector: str) -> None:
        # Évitement des honeypots
        if self._config.eviter_pieges and not self._est_visible(selector):
            log.debug("Honeypot évité : %s", selector)
            return

        # Pause humaine inter-actions (probabilité croissante si clics rapprochés)
        if self._config.souris.actif and self._souris:
            ecart = time.monotonic() - self._souris._derniere_action
            if ecart < 1.0 and random.random() < 0.60:
                self._souris.pause_humaine()
            elif ecart < 2.0 and random.random() < 0.30:
                self._souris.pause_humaine()

        # Mouvement de souris réaliste vers la cible
        if self._config.souris.actif and self._souris:
            self._souris.deplacer_vers_element(selector)
            tempo.pause_avant_clic()

        # Clic avec gestion de navigation
        navigue = self._onglet.eval_on_selector(
            selector, "e => (e.tagName === 'A' && !!e.href) || (e.type === 'submit' && !!e.form)"
        )
        if navigue:
            with self._onglet.expect_navigation(wait_until="load"):
                self._onglet.click(selector)
            # Comportement post-navigation (lecture, mouvement oisif)
            if self._config.interaction_post_page:
                self._interaction_post_clic_navigation()
            # La page cible peut imposer ses propres défis (ex. /lab/espace après login)
            if self.options.get("resoudre_defis", True):
                deja = len(self.mesures.details["defis_resolus"])
                self._resoudre_defis()
                # la page finale, arrivée après un défi, n'a encore reçu aucun geste.
                if self._config.interaction_post_page and len(self.mesures.details["defis_resolus"]) > deja:
                    self._interaction_post_clic_navigation()
        else:
            self._onglet.click(selector)

    def fill(self, selector: str, value: str) -> None:
        if self._config.eviter_pieges and not self._est_visible(selector):
            log.debug("Honeypot évité (fill) : %s", selector)
            return

        if self._config.souris.actif and self._souris:
            ecart = time.monotonic() - self._souris._derniere_action
            if ecart < 2.0 and random.random() < 0.25:
                self._souris.pause_humaine()
            self._souris.deplacer_vers_element(selector)
            tempo.pause_avant_clic()

        if self._config.clavier.actif and self._clavier:
            self._clavier.taper_dans(selector, value)
        else:
            self._onglet.fill(selector, value)

    def select(self, selector: str, value: str) -> None:
        if self._config.souris.actif and self._souris:
            self._souris.deplacer_vers_element(selector)
            tempo.pause_avant_clic()
        self._onglet.select_option(selector, value)

    def wait_for_element(self, selector: str, timeout_ms: int = 5000) -> str | None:
        try:
            element = self._onglet.wait_for_selector(selector, state="attached", timeout=timeout_ms)
        except Exception:
            return None
        return element.text_content() if element is not None else None

    def content(self) -> str:
        return self._reponse.text() if self._reponse is not None else ""

    def etat_page(self) -> tuple[int | None, str, dict[str, str]]:
        """(statut, adresse, en-têtes) de la dernière page du cadre principal, telle que le navigateur en est là
        maintenant : la page peut avoir changé seule (un défi qui se valide) sans que rien ne soit redemandé."""
        reponse = self._reponse
        entetes = {k.lower(): v for k, v in reponse.headers.items()} if reponse is not None else {}
        return (reponse.status if reponse is not None else None), self._onglet.url, entetes

    def dom(self) -> str:
        return self._onglet.content()

    def texts(self, selector: str) -> list[str]:
        return self._onglet.locator(selector).all_text_contents()

    def analyser(self) -> Analyseur:
        """Analyseur rapide (parsel) sur le HTML de la page courante, partageant la mémoire de
        signatures du moteur. Le moteur récolte (furtif), l'analyseur extrait (css/xpath/adaptatif)."""
        return Analyseur(self._onglet.content(), url=self._onglet.url, signatures=self._signatures)

    def extraire_adaptatif(self, selecteur: str, cle: str) -> str | None:
        """Extrait le texte d'un élément. Si le sélecteur a cassé (site changé), relocalise
        l'élément par ressemblance à la signature mémorisée lors d'une extraction réussie.

        `cle` est un nom logique stable (ex. "prix", "titre") sous lequel la signature est rangée.
        """
        domaine = extraction.domaine_de(self._onglet.url)
        try:
            feats = self._onglet.eval_on_selector(selecteur, extraction.CARAC_UN)
        except Exception:  # noqa: BLE001 — sélecteur introuvable : on tentera la relocalisation
            feats = None
        if feats:
            self._signatures.enregistrer(domaine, cle, feats)
            return feats.get("texte")
        # Sélecteur cassé : relocalisation par signature.
        sig = self._signatures.charger(domaine, cle)
        if not sig:
            return None
        try:
            candidats = self._onglet.eval_on_selector_all(sig["tag"], extraction.CARAC_TOUS)
        except Exception:  # noqa: BLE001
            return None
        meilleur, sc = extraction.meilleur_candidat(sig, candidats)
        if meilleur and sc >= extraction.SEUIL_RELOCALISATION:
            self.mesures.details["relocalisations"] = self.mesures.details.get("relocalisations", 0) + 1
            return meilleur.get("texte")
        return None

    def attendre_chargement(self) -> None:
        self._onglet.wait_for_load_state("load")

    def deplacer_souris(self, x: int, y: int) -> None:
        # Tracé courbe par défaut (décision de l’équipe, 08/12) : jamais de ligne droite. La rectitude 1,0 et
        # l'entropie d'angle nulle du repli `mouse.move(steps=8)` sont exactement ce que mesure DataDome (C1).
        # `_souris_courbe()` rend le simulateur du moteur s'il existe, sinon un repli courbe (coût négligeable).
        self._souris_courbe().deplacer_vers(float(x), float(y))

    def defiler(self, hauteur: int) -> None:
        if self._config.defilement.actif and self._defilement:
            if hauteur > 0:
                self._defilement.defiler_bas(hauteur)
            else:
                self._defilement.defiler_haut(abs(hauteur))
        else:
            self._onglet.mouse.wheel(0, hauteur)

    def capture_screenshot(self, path: Path) -> Path:
        path.parent.mkdir(parents=True, exist_ok=True)
        self._onglet.screenshot(path=str(path), full_page=True)
        return path

    def export_trace(self, path: Path) -> Path:
        raise FonctionIndisponible("wisp : pas de trace (interfère avec la furtivité)")

    def collect_metrics(self) -> MesuresSession:
        return self.mesures

    # ── Honeypot : vérification de visibilité ──────────────────────────

    def _est_visible(self, selector: str) -> bool:
        try:
            return bool(
                self._onglet.eval_on_selector(
                    selector,
                    """e => {
                        const s = window.getComputedStyle(e);
                        const r = e.getBoundingClientRect();
                        return s.display !== 'none'
                            && s.visibility !== 'hidden'
                            && parseFloat(s.opacity) > 0.01
                            && r.width > 1
                            && r.height > 1;
                    }""",
                )
            )
        except Exception:
            return True

    # ── Scénario natif (le moteur gère lui-même la cascade de défis) ──

    def scenario_natif(self, nom: str, base: str, jeton: str) -> dict[str, Any] | None:
        return None
