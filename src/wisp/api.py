"""Façade de bibliothèque : les capacités de Wisp appelables depuis un projet, sans passer par la CLI.

Le moteur complet (profiler → plan → récolter) reste derrière la commande `wisp` ; cette façade expose les
briques réutilisables par les projets qui construisent leur propre collecte. Elle ne remplace pas le moteur :
elle mutualise le geste le plus répété par les projets (charger une page en Chrome headful derrière un défi,
avec un proxy), pour qu'aucun projet ne le réécrive.

Deux niveaux, le même geste : `lire_page` rend le contenu (un `str`, compatible avec ce que les projets
appellent déjà) ; `lire_page_detail` rend la `Reponse` du moteur (`statut`, `adresse_finale`, `entetes`,
`html`, `corps`, `location`, `tronque`), de quoi décider — un 404 ne passe plus pour une page lue.

Un troisième geste, pour un lot : `lire_pages(urls, workers=N)` lit N adresses dans UN Chrome (une fenêtre,
un onglet par adresse, `workers` lectures de front) et rend N résultats, dans l'ordre — la `Reponse` de
chaque adresse, ou l'exception qui l'a empêchée. Le parcours d'une recherche et de ses 153 annonces ne paie
plus 153 lancements de Chrome : une page coûte alors une page, pas un navigateur. Le moteur y est asynchrone
(l'API synchrone de Playwright ne rend pas la main pendant une lecture, elle ne peut pas tenir deux onglets).

Le même lot sur une session (`lire_pages(urls, session="nom")`) lit N adresses dans le seul Chrome du profil
persistant de la session (`wisp.sessions`) : un onglet par adresse, `workers` lectures de front, verrou du
profil pris une fois pour tout le lot et rendu à la fin. C'est le lot d'un login fait à la main : une page
de compte se lit alors avec la même vitesse qu'une page ordinaire, sans rouvrir Chrome par adresse.

Deux gestes de plus, hors du moteur, promis ici comme le reste : la lecture des `robots.txt`
(`LecteurRobots`, `LectureRobots` — le seul chemin par lequel Wisp lit un `robots.txt`, jamais le Chrome
d'une identité), les dossiers du moteur (`racine()`, `outputs()`, `seuils()`, `racine_d_etat()`,
`est_installe()` — les mêmes que `wisp.reglages`, lus à chaque appel) et la lecture des sitemaps
(`lire_sitemap`, `Resultat`, `Entree`, `Fichier`, `decompresser` — la même brique que `wisp.sitemap` et le
même moisson que la Veille). Un projet qui construit sa collecte lit ainsi un `robots.txt`, moissonne un
sitemap et vérifie que `WISP_RACINE`/`WISP_SEUILS` atteignent le moteur par `wisp.api` seul : ces noms
faisaient déjà partie de la roue, ils sont désormais du contrat.
"""

from __future__ import annotations

import asyncio
import logging
import os
import re
import sys
import threading
import time
import traceback
import unicodedata
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

from . import reglages, sessions
from .parcours import Reponse
from .robots_lecteur import LecteurRobots, LectureRobots
from .rythme import ATTENTE_MAX_S, delai_backoff, lire_retry_after
from .sentinelle import detecter_blocage, detecter_defi
from .sitemap import Entree, Fichier, Resultat, decompresser, lire_sitemap

if TYPE_CHECKING:  # le type du proxy de Patchright : lui s'importe à la lecture
    from patchright.sync_api import ProxySettings

# Titres de la page de défi (Cloudflare/DataDome) : tant que le titre en porte un, la page n'est pas encore lue.
# « Attention Required! | Cloudflare » n'en est pas un : c'est le titre d'un blocage (`sentinelle.detecter_blocage`),
# rendu tout de suite sans attendre le délai de défi.
_TITRES_DEFI = ("un instant", "just a moment", "vérification", "verification")
# Le titre ne dit pas tout : une vérification s'intitule parfois « Accueil » ou « Fiche ». Les libellés du texte
# visible (sans accents, en minuscules) le disent alors, mais seulement sur une page courte (`TEXTE_DEFI_COURT`) :
# une vraie page (article, mode d'emploi) parle de vérification sans en être une.
_LIBELLES_DEFI = (
    "verification de securite",
    "verification de votre navigateur",
    "verifiez que vous etes humain",
    "veuillez patienter pendant la verification",
    "checking your browser",
    "checking if the site connection is secure",
    "verify you are human",
    "verifying you are human",
    "complete the security check",
    "unusual traffic from your computer network",
    "enable javascript and cookies to continue",
)
TEXTE_DEFI_COURT = 4_000
# Le `<noscript>` d'une vérification dit pourquoi elle s'affiche (JavaScript désactivé, contrôle à passer) ; le
# `<noscript>` d'une page ordinaire parle de JavaScript sans nommer de vérification.
_NOSCRIPT_DEFI = re.compile(
    r"<noscript\b[^>]{0,300}>[\s\S]{0,800}?(?:vérification|verification|verifying|checking your browser"
    r"|challenge-platform|challenges\.cloudflare\.com|complete the security check)",
    re.IGNORECASE,
)
# La sous-ressource d'une vérification Cloudflare, demandée au chargement de la page (voir `_demandes_de`).
_SOUS_RESSOURCE_DEFI = re.compile(r"challenges\.cloudflare\.com/", re.IGNORECASE)

# Sensibilité du contrôle (`sensibilite_defi`) : `fort` (défaut) regarde le titre ET le contenu ; `titre` ne
# regarde que le titre (l'ancien geste, pour un site dont une vraie page porte un libellé de vérification). Elle
# n'est jamais éteinte : une page dont le titre est un défi n'est jamais rendue comme lue.
SENSIBILITES_DEFI = ("fort", "titre")
SENSIBILITE_DEFI_DEFAUT = "fort"
# Le délai du défi (`delai_defi_s`) : combien de temps la façade attend qu'une page de vérification cesse de
# l'être. Il reste **30 s**, mesuré le 14/12/2026 : le 32,1 s d'une lecture (13/12) n'était pas le défi — la
# fermeture du navigateur, elle, attend 30 s un Chrome qui ne sort pas (`docs/essais/lecture-lente-2026-12-14.md`) —
# et la page `403` « Attention Required! | Cloudflare » servie pour le même sitemap n'a pas cessé de l'être à 45 s
# (47,3 s) ni à 60 s (62,2 s) : relever le délai n'y lit aucune page et coûte 15 s de plus par page bloquée
# (`docs/essais/defi-par-defaut-2026-12-14.md`). Un relèvement demande une mesure, jamais une impression.
DELAI_DEFI_S_DEFAUT = 30
# Attente avant le rendu (`delai_attente_s`) : le délai maximal commun au sélecteur, au texte et au réseau au
# repos. Il ne remplace pas `delai_defi_s` (le défi, 30 s par défaut) : les deux attentes sont indépendantes.
DELAI_ATTENTE_S_DEFAUT = 30.0
# La pose d'après-chargement (`delai_pose_s`) : le temps laissé à la page pour finir de se poser avant d'être
# lue. Elle se juge en deux temps et ne coupe jamais une requête en cours : d'abord le réseau au repos
# (`networkidle`, ce que Playwright exige : 500 ms sans requête), puis le DOM immobile depuis `QUIETTE_MS`.
# Une page statique rend la main en ~0,65 s au lieu de 1,5 s ; une page qui charge encore ses données garde
# le délai entier (le budget est commun aux deux temps). `0` ne pose pas (une page que l'appelant sait prête).
DELAI_POSE_S_DEFAUT = 1.5
QUIETTE_MS = 150  # le DOM est immobile quand rien n'a bougé depuis 150 ms
PAS_POSE_MS = 100  # ce que la pose attend entre deux regards sur le DOM
# Plafond 7 (protocole v6) : ne poser que si la réponse ne porte aucun indice de suite (lien suivant,
# `rel=next`, jeton `next`/`suivant` non vide) ; une réponse vide n'en porte jamais : la pose reste. Mesuré le
# 15/12/2026 (`scripts/mesure_regime_rapide_plafonds.py`, rapport `docs/essais/regime-rapide-plafonds-2026-12-15.md`)
# sur 40 pages de liste (20 statiques, 20 différées) : +1,62 page/s, IC 95 % [+0,68 ; +2,40], défis/403/
# exactitude inchangés → gardé.
POSE_SEULEMENT_SANS_SUITE = True
_INDICE_SUITE_HTML = re.compile(
    r"""<a\b[^>]*(?:rel\s*=\s*["']next["']|class\s*=\s*["'][^"']*\bsuivante\b)"""
    r"""|<link\b[^>]*rel\s*=\s*["']next["']""",
    re.IGNORECASE,
)
_INDICE_SUITE_JSON = re.compile(r'"(?:next|suivant)"\s*:\s*"(?:[^"\\]|\\.)*"')


def _indice_de_suite_dans(contenu: str | None) -> bool:
    """Vrai si le contenu porte un indice de suite (lien ou jeton suivant non vide) ; un corps vide : False."""
    if not contenu or not contenu.strip():
        return False
    return bool(_INDICE_SUITE_HTML.search(contenu) or _INDICE_SUITE_JSON.search(contenu))


def _indice_de_suite(page) -> bool:
    """Lit le contenu de la page avant la pose : un contenu illisible ne porte aucun indice (la pose reste)."""
    try:
        contenu = page.content()
    except Exception:  # noqa: BLE001 — une page qui ne se lit pas reçoit la pose, jamais l'inverse
        return False
    return _indice_de_suite_dans(contenu)


async def _indice_de_suite_async(page) -> bool:
    """`_indice_de_suite` en asynchrone : même lecture, même repli (pose gardée)."""
    try:
        contenu = await page.content()
    except Exception:  # noqa: BLE001
        return False
    return _indice_de_suite_dans(contenu)


# Les lectures menées à la fois par `lire_pages` (une par onglet) : borné, et documenté plutôt que subi.
# Le changement 4 → 8 du 15/12/2026 (protocole v6, faux site) est annulé le 17/12/2026 par la mesure sur le
# réseau réel (Vinted, protocole v8, `docs/essais/regime-rapide-v8-2026-12-17.md`) : verdict « annulé ».
# Mais le verdict v8 reposait sur un faux négatif de la façade (17/12 : la vérification Cloudflare de la
# rafale initiale passe seule en ~3 s et pose `cf_clearance` ; l'en-tête `cf-mitigated: challenge` de la
# première réponse, gardé à chaque tour, la disait « non passée » après 30 s —
# `docs/essais/banc-api-vinted-defi-2026-12-17.md`). Avec la façade corrigée (`_suivre_le_document`), la
# mesure v9 du 17/12/2026 (`docs/essais/regime-rapide-v9-2026-12-17.md`) rend « non démontré » : écart de
# vitesse −0,13 fiches/s [−0,45 ; +0,21], 429 +18,75 points [−2,08 ; +45,83] (19/96 à `workers=8`, tous aux
# blocs 1 et 2, contre 1/96 à `workers=4`), exactitude −17,71 points [−43,75 ; +2,08]. Le défaut reste 4
# (le changement 4 → 8 est annulé) ; le geste 429 reste en place.
TRAVAUX_DEFAUT = 4

# Un HTTP 429 (limite de débit) sur une adresse du lot : la même réponse est redemandée après l'attente
# (`Retry-After` s'il est donné, sinon `delai_backoff` du cran rapide : 2 s, puis 4 s, avec gigue), au plus
# `ESSAIS_LIMITE` fois, et la porte du lot passe à une seule lecture à la fois (`_Porte.resserrer`) pour
# le reste du lot. Mesuré le 16/12/2026 sur la cible réelle (Vinted, `lot --workers 4`, 96 adresses) :
# 67–69 HTTP 429 sur 96 sans ce geste (43,2–43,7 s, 27–29 fiches lues) ; avec l'attente et la porte resserrée
# au premier 429 : 96/96 fiches en 227,07 s (2,365 s la fiche), 0 erreur — contre 96/96 en 253,7–265,3 s à
# `workers=1`. Un `Retry-After` au-delà de `ATTENTE_MAX_S` (600 s) n'est pas attendu : la réponse 429 est rendue.
ESSAIS_LIMITE = 2

# Une lecture de la façade dure 1,6 s (mesuré le 14/12/2026) ; elle dure parfois ~31 s et réussit, sans qu'aucune
# trace ne dise où sont passées les 30 s : ni le lancement, ni la pose, ni un délai. Chaque étape d'une lecture est
# donc chronométrée (`_Chrono`) : ses durées sont rendues avec la `Reponse` (`Reponse.etapes_ms`), une étape au-delà
# de `SEUIL_ETAPE_S` est dite au journal (`wisp.api`) avec la pile qui l'a attendue, et une lecture entière au-delà
# de `SEUIL_LECTURE_S` y est dite avec le détail de ses étapes. Un chronomètre ne mesure que le temps (aucune
# requête, aucune écriture hors journal) : une lecture de 1,6 s ne paie que des appels à `time.perf_counter`.
#
# Une attente RÉGLÉE PAR L'APPELANT (`ATTENTES_REGLEES` : `défi` par `delai_defi_s`, `attente` par
# `delai_attente_s`, `pose` par `delai_pose_s`) sort de ces seuils : son délai lui est propre, et son échec a déjà sa
# trace (`DefiNonPasse`, `AttenteDepassee`). Mesuré le 18/12/2026 sur la cible réelle (eWRC `/final-results`,
# Vinted, `wisp 0.2.3`, relais local, carte `t_911aeaec`) : avant, 6/6 lectures réussies disaient « lecture lente »
# (total 5 876–7 333 ms ; `défi` 487–3 283 ms, `pose` 1 015–2 246 ms ; le `défi` de 2 181–3 201 ms sur la carte
# `t_52345934` franchissait `SEUIL_ETAPE_S`). Après : 6/6 lectures 200 sans avertissement (total 4 467–6 036 ms ;
# `défi` 2 142–2 165 ms sur eWRC, 366–373 ms sur Vinted ; `pose` 1 256–1 503 ms), **hors attentes réglées
# 1 911–3 613 ms** et aucune étape ne dépasse 2 541 ms (`goto`) : les seuils restent 3 s et 5 s
# (`docs/essais/lecture-lente-defi-2026-12-18.md`). L'étape `indice` (le contenu lu pour l'indice de suite,
# `page.content()`, mesurée 53–290 ms) est hors du budget de pose et reste jugée par `SEUIL_ETAPE_S`.
SEUIL_ETAPE_S = 3.0
SEUIL_LECTURE_S = 5.0
ATTENTES_REGLEES = frozenset({"défi", "attente", "pose"})
_JOURNAL = logging.getLogger("wisp.api")


def _pile_de_la_lecture() -> str:
    """La pile d'appels de la lecture : dit OÙ une étape a attendu, cadre par cadre (« File … », ligne).

    La lecture de la façade tient dans un seul fil (l'API synchrone de Playwright) : la pile du fil courant dit
    donc l'appel qui attend. Le cadre de `_pile_de_la_lecture` en est retiré : la première ligne utile est celle de
    `_Chrono.marquer`, puis la lecture.
    """
    return "".join(traceback.format_stack()[:-1])


class _Chrono:
    """Les durées des étapes d'une lecture, en millisecondes ; `marquer` ferme l'étape ouverte.

    `marquer(nom)` note, sous ce nom, le temps écoulé depuis le marque précédent, et le rend. Une étape au-delà de
    `SEUIL_ETAPE_S` est dite au journal (`warning`) avec la pile : une lecture de 30 s muettes laisse désormais
    une trace nommée (`lancement`, `goto`, `pose`, `fermeture`…), au lieu de « une lecture a pris 31 s ».
    Une attente réglée par l'appelant (`ATTENTES_REGLEES` : `défi`, `attente`, `pose`) n'y est jamais dite : son
    délai lui est propre (`delai_defi_s`, `delai_attente_s`, `delai_pose_s`). `total_ms` dit le temps jusqu'au
    dernier marque, `lenteur_ms` le même sans ces attentes (`SEUIL_LECTURE_S` juge celui-là), `detail()` le détail
    (« lancement 350 ms, goto 480 ms »).
    """

    def __init__(self) -> None:
        self.debut = self.dernier = time.perf_counter()
        self.etapes_ms: dict[str, float] = {}

    def marquer(self, nom: str, *, annoncer: bool = True) -> float:
        """Ferme l'étape ouverte sous `nom`, la note dans `etapes_ms` et rend sa durée en millisecondes.

        `annoncer` : une étape déjà annoncée pendant qu'elle attend (`_surveiller_la_fermeture`) n'est pas dite deux
        fois — sa durée reste notée. Une attente réglée par l'appelant (`ATTENTES_REGLEES`) n'est jamais dite :
        une vérification Cloudflare de 3 s n'est pas une lenteur de Wisp.
        """
        maintenant = time.perf_counter()
        duree_ms = (maintenant - self.dernier) * 1000
        self.dernier = maintenant
        self.etapes_ms[nom] = duree_ms
        if annoncer and nom not in ATTENTES_REGLEES and duree_ms > SEUIL_ETAPE_S * 1000:
            _JOURNAL.warning(
                "lecture lente : étape %s de %.0f ms (seuil %.0f ms), pile :\n%s",
                nom,
                duree_ms,
                SEUIL_ETAPE_S * 1000,
                _pile_de_la_lecture(),
            )
        return duree_ms

    @property
    def total_ms(self) -> float:
        """Le temps écoulé jusqu'au dernier marque, en millisecondes (fermeture comprise si elle est marquée)."""
        return (self.dernier - self.debut) * 1000

    @property
    def lenteur_ms(self) -> float:
        """Le temps que juge `SEUIL_LECTURE_S` : `total_ms` sans les attentes réglées par l'appelant.

        `défi` (`delai_defi_s`), `attente` (`delai_attente_s`) et `pose` (`delai_pose_s`) ne comptent pas : la
        lecture d'une page derrière Cloudflare dure 4,5–6,0 s dont 0,4–2,2 s de défi et 1,3–1,5 s de pose
        (mesuré le 18/12/2026), ce n'est pas une lenteur de Wisp. Leur durée reste dans `etapes_ms` et `detail()`.
        """
        return self.total_ms - sum(self.etapes_ms.get(nom, 0.0) for nom in ATTENTES_REGLEES)

    def detail(self) -> str:
        """Les étapes et leurs durées, dans l'ordre mesuré : « lancement 350 ms, goto 480 ms, … »."""
        return ", ".join(f"{nom} {duree:.0f} ms" for nom, duree in self.etapes_ms.items())


def _etapes_de(reponse: Reponse, chrono: _Chrono) -> Reponse:
    """La `Reponse` avec les durées mesurées (`etapes_ms`, fermeture comprise) : la même réponse, jamais une copie
    qui perd ses octets ni ses en-têtes."""
    reponse.etapes_ms = dict(chrono.etapes_ms)
    return reponse


def _journaliser_lecture(url: str, chrono: _Chrono) -> None:
    """Dit une lecture au journal : son détail toujours (`debug`), l'ensemble (`warning`) quand elle est lente.

    Une lecture au-delà de `SEUIL_LECTURE_S`, hors attentes réglées par l'appelant (`chrono.lenteur_ms` : `défi`,
    `attente`, `pose` ne comptent pas), est dite même quand le journal n'est pas en `debug` : c'est la trace que la
    prochaine occurrence de ~31 s laisse (l'étape qui a attendu y est nommée), et `Reponse.etapes_ms` la porte aussi,
    pour les projets qui lisent la réponse. Le `debug` et le `warning` disent toujours le total et le détail.
    """
    total_ms = chrono.total_ms
    if _JOURNAL.isEnabledFor(logging.DEBUG):
        _JOURNAL.debug("lecture de %s : %.0f ms (%s)", url, total_ms, chrono.detail())
    lenteur_ms = chrono.lenteur_ms
    if lenteur_ms > SEUIL_LECTURE_S * 1000:
        _JOURNAL.warning(
            "lecture lente de %s : %.0f ms hors attentes réglées (défi, attente, pose), %.0f ms au total (%s)",
            url,
            lenteur_ms,
            total_ms,
            chrono.detail(),
        )


def _pile_du_fil_principal() -> str:
    """La pile du fil principal, lue depuis un autre fil : la lecture qui attend, même pendant son attente."""
    fil = threading.main_thread().ident
    cadre = sys._current_frames().get(fil) if fil is not None else None
    return "".join(traceback.format_stack(cadre)) if cadre is not None else ""


def _surveiller_la_fermeture(attente_s: float, fin: threading.Event) -> None:
    """Dit la fermeture qui n'en finit pas : au bout de `attente_s`, l'étape `fermeture` continue encore.

    Mesuré le 14/12/2026 : `nav.close()` attend **30 022–30 025 ms** quand le navigateur ne sort pas (gelé), puis
    rend la main — la lecture, elle, était déjà faite. La borne de 30 s est celle de Playwright, qu'aucun paramètre
    ne règle : cette veille dit donc, à `SEUIL_ETAPE_S`, où la lecture attend, au lieu de 30 s muettes.
    """
    if fin.wait(attente_s):
        return
    _JOURNAL.warning(
        "lecture lente : étape fermeture toujours en cours après %.0f ms (Playwright attend 30 s de son côté), "
        "pile :\n%s",
        attente_s * 1000,
        _pile_du_fil_principal(),
    )


def _fermer(nav, chrono: _Chrono) -> None:
    """Ferme le navigateur, en disant au journal la fermeture qui n'en finit pas (`fermeture`).

    `nav.close()` n'a pas de borne réglable : Playwright y attend 30 s un navigateur qui ne sort pas (mesuré le
    14/12/2026, 30 022–30 025 ms, la page déjà lue). La fermeture n'est donc pas coupée par la façade : elle est
    annoncée à `SEUIL_ETAPE_S` par `_surveiller_la_fermeture`, et sa durée est marquée (`fermeture`) dans le
    chronomètre, donc rendue avec la `Reponse` (`etapes_ms`). Une fermeture qui n'attend pas ne coûte qu'un fil
    endormi puis réveillé, et un marque.
    """
    fin = threading.Event()
    veille = threading.Thread(target=_surveiller_la_fermeture, args=(SEUIL_ETAPE_S, fin), daemon=True)
    veille.start()
    try:
        nav.close()
    finally:
        fin.set()
        veille.join(timeout=1.0)
        chrono.marquer("fermeture", annoncer=False)


async def _fermer_async(nav, chrono: _Chrono) -> None:
    """`_fermer` en asynchrone : le même geste (veille de la fermeture, durée marquée), le `await` en plus.

    `nav` : un navigateur lancé (`_fermer`) ou le contexte d'un profil persistant (`_lire_en_lot_en_session`) —
    les deux n'ont pas de borne de fermeture réglable, et sont donc annoncés de la même façon.
    """
    fin = threading.Event()
    veille = threading.Thread(target=_surveiller_la_fermeture, args=(SEUIL_ETAPE_S, fin), daemon=True)
    veille.start()
    try:
        await nav.close()
    finally:
        fin.set()
        veille.join(timeout=1.0)
        chrono.marquer("fermeture", annoncer=False)


def _fermer_contexte(contexte, pilote, chrono: _Chrono) -> None:
    """Ferme le contexte et le pilote d'une session, en annonçant la fermeture qui n'en finit pas.

    Mesuré le 14/12/2026 (navigateur gelé) : `contexte.close()` attend **plus de 120 s** — la fermeture d'un
    contexte n'a, elle, aucune borne connue, contrairement à `nav.close()` (30 s). Elle est donc annoncée à
    `SEUIL_ETAPE_S` et notée (`fermeture`), comme celle du navigateur (`_fermer`).
    """
    fin = threading.Event()
    veille = threading.Thread(target=_surveiller_la_fermeture, args=(SEUIL_ETAPE_S, fin), daemon=True)
    veille.start()
    try:
        contexte.close()
        pilote.stop()
    finally:
        fin.set()
        veille.join(timeout=1.0)
        chrono.marquer("fermeture", annoncer=False)


def canal_de_lancement(channel: str | None) -> str | None:
    """Le canal que Patchright reçoit vraiment : celui que le moteur calcule (`moteur.canal_pour_la_machine`),
    avec l'hôte réel et la présence réelle de Google Chrome, l'avertissement de repli écrit au journal.

    Sans ce calcul, la façade ne tournait pas là où le moteur tourne : sous Linux sans Google Chrome (image
    Docker, serveur arm64), `chrome` échouait au lancement alors que le moteur, lui, retombait sur le Chromium
    de Patchright. `channel=None` ne demande aucun Chrome : il lance le Chromium embarqué."""
    from .moteur import canal_pour_la_machine

    return canal_pour_la_machine(channel)


# L'observateur de mutations de la pose, posé une fois par page (`window.__wisp_pose`) : il note l'instant de
# la dernière mutation, et la pose est finie quand rien n'a bougé depuis `quiette_ms`. Un observateur plutôt
# qu'une empreinte du HTML : une page qui réécrit un texte sans changer de longueur le dit quand même.
_QUIETTE_JS = """(quiette_ms) => {
  const cle = '__wisp_pose';
  if (!window[cle]) {
    const etat = {derniere: Date.now()};
    new MutationObserver(() => { etat.derniere = Date.now(); })
      .observe(document.documentElement, {subtree: true, childList: true, attributes: true, characterData: true});
    window[cle] = etat;
  }
  return Date.now() - window[cle].derniere >= quiette_ms;
}"""


class DefiNonPasse(RuntimeError):
    """La page rendue n'est pas le contenu demandé : une page de vérification (défi non passé) ou un blocage.

    `RuntimeError` : un projet qui attrapait déjà `RuntimeError` continue de le faire ; celui qui veut nommer le
    cas attrape `DefiNonPasse`. Son message dit ce qui l'a reconnue (titre, formulaire, libellé, sous-ressource),
    ou « blocage » (statut, titre) pour un blocage (`sentinelle.detecter_blocage` : `403`/`429` « Attention
    Required! | Cloudflare », « You have been blocked », erreur 1020/1015), rendu tout de suite sans attendre le
    délai de défi : la page bloquée n'est jamais rendue comme lue.
    """


class AttenteDepassee(RuntimeError):
    """Ce qu'on attendait (sélecteur, texte, réseau au repos) n'est pas arrivé dans `delai_attente_s`.

    `RuntimeError`, comme `DefiNonPasse` : un projet qui attrapait déjà `RuntimeError` continue de le faire. Le
    message dit ce qui manquait, l'adresse et le délai : jamais une page rendue à moitié comme si elle était prête.
    """


class ProxyInjoignable(RuntimeError):
    """Le proxy demandé n'a pas répondu (port fermé, tunnel refusé) : la page n'est jamais lue.

    `RuntimeError`, comme `DefiNonPasse` : un projet qui attrapait déjà `RuntimeError` continue de le faire ;
    celui qui veut nommer le cas attrape `ProxyInjoignable`. Le message nomme le proxy et le code de Chrome
    (`proxy http://127.0.0.1:1 joint impossible (net::ERR_PROXY_CONNECTION_FAILED)`) : ni l'adresse de la page
    ni le « Call log » de Playwright n'y entrent, et l'appelant sait que la lecture a échoué à cause du proxy,
    pas à cause de la page ni de son propre code.
    """


# Les codes de Chrome qui disent le proxy en échec (port fermé, tunnel refusé, authentification refusée) :
# une page qui ne répond pas, elle, porte un autre code (`net::ERR_NAME_NOT_RESOLVED`, `ERR_CONNECTION_REFUSED`).
_CODES_PROXY = (
    "net::ERR_PROXY_CONNECTION_FAILED",
    "net::ERR_TUNNEL_CONNECTION_FAILED",
    "net::ERR_PROXY_AUTH_UNSUPPORTED",
    "net::ERR_MANDATORY_PROXY_CONFIGURATION_FAILED",
)


def _sans_accent(texte: str) -> str:
    """Le texte en minuscules, sans accents, espaces réduits : un libellé de défi se cherche ainsi (ni la casse ni un
    accent ne font un autre libellé)."""
    decompose = unicodedata.normalize("NFKD", str(texte).lower())
    return " ".join("".join(c for c in decompose if not unicodedata.combining(c)).split())


def _controle_defi(sensibilite_defi: str) -> bool:
    """Vrai si le contenu de la page est contrôlé (`fort`), faux si le titre seul l'est (`titre`). Une autre valeur
    lève `ValueError` : une faute de frappe ne baisse jamais la sensibilité sans le dire."""
    if sensibilite_defi == "fort":
        return True
    if sensibilite_defi == "titre":
        return False
    raise ValueError(
        f"sensibilite_defi : « {sensibilite_defi} » (valeurs : {', '.join(SENSIBILITES_DEFI)} ;"
        " « fort » contrôle le titre et le contenu, « titre » le titre seul)"
    )


def _proxy_en_echec(erreur: BaseException, proxy: str | None) -> ProxyInjoignable | None:
    """L'erreur Playwright d'un proxy injoignable, traduite ; None si l'échec n'est pas celui du proxy.

    Une page qui ne répond pas (`ERR_NAME_NOT_RESOLVED`, `ERR_CONNECTION_REFUSED`) n'est pas traduite : l'appelant
    voit l'erreur d'origine, jamais un faux « proxy injoignable ».
    """
    texte = str(erreur)
    for code in _CODES_PROXY:
        if code in texte:
            adresse = f"proxy {proxy}" if proxy else "proxy"
            return ProxyInjoignable(f"{adresse} joint impossible ({code})")
    return None


def _demandes_de(page, avant: Iterable[str] = ()) -> list[str]:
    """Les adresses que la page demande (`page.on("request")`), branché AVANT `goto` : la sous-ressource d'une
    vérification (`challenges.cloudflare.com`) s'y voit, même quand son balisage n'est écrit nulle part.

    Une page sans événements (page simulée, moteur qui ne les donne pas) n'en signale aucune : `avant` seul.
    """
    demandes = list(avant)
    brancher = getattr(page, "on", None)
    if not callable(brancher):
        return demandes
    try:
        brancher("request", lambda requete: demandes.append(str(getattr(requete, "url", ""))))
    except Exception:  # noqa: BLE001 — une page sans événements n'est pas une page illisible
        return demandes
    return demandes


def _suivre_le_document(page, entetes: dict[str, str], demandes: list[str]) -> list[Any]:
    """Le document courant de `page` : dernière réponse de navigation, ses en-têtes et ses demandes.

    `entetes` (remplacés) et `demandes` (vidées) suivent la page quand elle se recharge : les en-têtes
    `cf-mitigated: challenge` et la sous-ressource `challenges.cloudflare.com` de la page de vérification
    ne jugent plus le document suivant. Mesuré le 17/12/2026 sur Vinted : la vérification (« Un instant… »,
    `403` + `cf-mitigated: challenge`) passe seule en ~3 s et pose `cf_clearance`, mais la façade la disait
    « contenu (cloudflare) » après 30 s (`docs/essais/banc-api-vinted-defi-2026-12-17.md`). Branché sur
    `response` AVANT `goto` ; rend une liste d'un élément : la dernière réponse de navigation (`None` avant
    `goto`) — la `Reponse` rendue est celle de la page relue, pas celle de la vérification.
    """

    def noter(entetes_a_garder: dict[str, str], nouvelles: Mapping[str, Any]) -> None:
        entetes_a_garder.clear()
        entetes_a_garder.update({str(cle).lower(): str(valeur) for cle, valeur in nouvelles.items()})

    derniere: list[Any] = [None]
    brancher = getattr(page, "on", None)
    if not callable(brancher):
        return derniere

    def sur_reponse(reponse) -> None:
        try:
            requete = reponse.request
            if not requete.is_navigation_request():
                return
            cadre = getattr(requete, "frame", None)
            principal = getattr(page, "main_frame", None)
            if cadre is not None and principal is not None and cadre != principal:
                return
        except Exception:  # noqa: BLE001 — une réponse sans requête ne change pas le document
            return
        noter(entetes, getattr(reponse, "headers", None) or {})
        demandes.clear()
        derniere[0] = reponse

    try:
        brancher("response", sur_reponse)
    except Exception:  # noqa: BLE001 — une page sans événements n'est pas une page illisible
        return derniere
    return derniere


def _html_et_texte_de(page) -> tuple[str, str | None]:
    """Le HTML que la page rend, et le texte visible de son corps (`None` si la page ne le donne pas)."""
    try:
        html = page.content()
    except Exception:  # noqa: BLE001 — une page qui ne rend rien : le titre seul juge
        html = ""
    try:
        texte = page.inner_text("body")
    except Exception:  # noqa: BLE001 — un corps absent (cadre, page sans <body>) : le HTML juge
        texte = None
    return html, texte


def _libelle_de_defi(texte: str | None) -> str | None:
    """Le libellé de défi du texte visible, ou None. Un libellé ne compte seul que sur une page courte."""
    if not texte:
        return None
    plain = _sans_accent(texte)
    if len(plain) > TEXTE_DEFI_COURT:
        return None
    return next((libelle for libelle in _LIBELLES_DEFI if libelle in plain), None)


def _nature_du_defi(html: str, texte: str | None, entetes: Mapping[str, str], demandes: Iterable[str]) -> str | None:
    """Ce qui reconnaît la page de vérification dans son contenu, ou None quand ce contenu n'en est pas une.

    La même reconnaissance que la sentinelle d'abord (`sentinelle.detecter_defi` : en-tête `cf-mitigated`,
    formulaire de vérification, cadre Turnstile/reCAPTCHA/hCaptcha, balise `challenges.cloudflare.com`), puis le
    `<noscript>` de défi, la sous-ressource demandée et les libellés du texte visible.
    """
    nature = detecter_defi(html, entetes)
    if nature is not None:
        return f"contenu ({nature})"
    if _NOSCRIPT_DEFI.search(html):
        return "contenu (<noscript> de défi)"
    demandee = next((adresse for adresse in demandes if _SOUS_RESSOURCE_DEFI.search(adresse)), None)
    if demandee is not None:
        return f"contenu (sous-ressource demandée : {demandee[:120]})"
    libelle = _libelle_de_defi(texte)
    if libelle is not None:
        return f"contenu (libellé « {libelle} »)"
    return None


_BLOCAGE = "blocage"


def _erreur_de_defi(url: str, delai_defi_s: int, nature: str | None) -> DefiNonPasse:
    """`DefiNonPasse` d'une page non lue : un **blocage** dit « blocage » (statut, titre) tout de suite — il ne
    cesse pas de l'être —, une vérification dit le défi restant après `delai_defi_s` secondes. Le message ne se
    recopie pas entre les deux chaînes (synchrone et asynchrone) : il est écrit ici une fois."""
    if nature is not None and nature.startswith(_BLOCAGE + " ("):
        motif = nature[len(_BLOCAGE) + 2 : -1]
        return DefiNonPasse(f"Blocage pour {url} : {motif} — la page bloquée n'est jamais rendue comme lue")
    return DefiNonPasse(
        f"Défi non passé pour {url} (après {delai_defi_s} s) : {nature}"
        " — la page de vérification n'est jamais rendue comme lue"
    )


def _attendre_fin_du_defi(
    page,
    delai_max_s: int,
    *,
    statut: int | None = None,
    entetes: Mapping[str, str],
    demandes: Iterable[str],
    controle: bool,
) -> tuple[bool, str | None]:
    """(défi passé, nature du défi restant ou du blocage) : vrai quand la page n'est plus une page de vérification.

    Un **blocage** (`sentinelle.detecter_blocage` : `403`/`429` « Attention Required! | Cloudflare », « You
    have been blocked », erreur 1020/1015) n'est pas une vérification : la page ne cessera jamais de l'être, il
    est rendu tout de suite `(False, "blocage (statut …, titre « … »)")` sans brûler le délai de défi (30 s,
    mesuré le 14/12/2026 : 35,2 s → 0–1 s). Une vérification (« Just a moment… », formulaire, Turnstile,
    `challenges.cloudflare.com`) garde `delai_max_s` : elle cesse en quelques secondes.

    Le titre est regardé à chaque seconde (`_TITRES_DEFI`) ; dès qu'il est anodin et que la sensibilité le demande,
    le contenu est regardé aussi (une vérification intitulée « Accueil »). La page n'est jamais lue comme du
    contenu tant que l'un des deux porte un défi : `nature` dit ce qui l'a reconnue.
    """
    html: str | None = None
    texte: str | None = None
    if statut is None or statut in (403, 429):
        titre = (page.title() or "").strip()
        html, texte = _html_et_texte_de(page)
        blocage = detecter_blocage(html, titre=titre, statut=statut, entetes=entetes)
        if blocage is not None:
            return False, f"{_BLOCAGE} ({blocage})"
    nature: str | None = None
    for _ in range(delai_max_s):
        titre = (page.title() or "").strip()
        if any(libelle in titre.lower() for libelle in _TITRES_DEFI):
            nature = f"titre « {titre} »"
        elif not controle:
            return True, None  # sensibilité « titre » : l'ancien geste, le contenu ne juge pas
        else:
            if html is None:
                html, texte = _html_et_texte_de(page)
            nature = _nature_du_defi(html, texte, entetes, demandes)
            if nature is None:
                return True, None
        html = texte = None  # le contenu d'un tour ne juge pas le tour suivant
        page.wait_for_timeout(1000)
    return False, nature


def _etat_de(reponse, page, demandee: str) -> tuple[int | None, str, dict[str, str], str | None, bytes | None]:
    """(statut, adresse finale, en-têtes, location, octets) de la réponse de navigation.

    Le statut est celui que le serveur a rendu (`404` compris), l'adresse finale celle de la page une fois les
    redirections suivies, les en-têtes ceux de la réponse (clés en minuscules). `octets` : le corps tel que le
    serveur l'a envoyé (jamais le DOM que le parseur a normalisé). Sans réponse de navigation (un `goto` dans le
    même document, ou une page de test sans moteur), le statut et les octets restent inconnus (`None`) plutôt
    que de laisser croire à un 200.
    """
    adresse = getattr(page, "url", None) or demandee
    if reponse is None:
        return None, adresse, {}, None, None
    entetes = {str(cle).lower(): str(valeur) for cle, valeur in reponse.headers.items()}
    adresse = getattr(reponse, "url", None) or adresse
    try:
        corps = reponse.body()
    except Exception:  # corps non livrable (navigation remplacée, 204, redirection) : jamais une invention
        corps = None
    return reponse.status, adresse, entetes, entetes.get("location"), corps


def _delai_attente_s(delai_attente_s: float) -> float:
    """Le délai maximal d'attente en secondes ; une valeur qui n'est pas un nombre positif lève `ValueError`.

    Un zéro ou un négatif ne veut pas dire « n'attends pas » (ce serait `selecteur_attendu=None`) : une faute de
    frappe ne se règle jamais en silence sur une attente nulle.
    """
    try:
        delai_s = float(delai_attente_s)
    except (TypeError, ValueError) as erreur:
        raise ValueError(
            f"delai_attente_s : « {delai_attente_s} » n'est pas un nombre de secondes"
            f" (défaut : {DELAI_ATTENTE_S_DEFAUT:g})"
        ) from erreur
    if delai_s <= 0:
        raise ValueError(
            f"delai_attente_s : {delai_s:g} s (il faut un délai positif ; sans attente, ne passez pas de sélecteur)"
        )
    return delai_s


def _delai_pose_s(delai_pose_s: float) -> float:
    """Le délai maximal de la pose, en secondes ; un nombre négatif ou illisible lève `ValueError`.

    `0` ne veut pas dire « une pose nulle par accident » : c'est la pose qu'on refuse, demandé exprès.
    """
    try:
        delai_s = float(delai_pose_s)
    except (TypeError, ValueError) as erreur:
        raise ValueError(
            f"delai_pose_s : « {delai_pose_s} » n'est pas un nombre de secondes (défaut : {DELAI_POSE_S_DEFAUT:g})"
        ) from erreur
    if delai_s < 0:
        raise ValueError(f"delai_pose_s : {delai_s:g} s (il faut un délai positif ou nul ; 0 : pas de pose)")
    return delai_s


def _poser_la_page(page, delai_pose_s: float = DELAI_POSE_S_DEFAUT) -> None:
    """Laisse la page finir de se poser : réseau au repos, puis DOM immobile depuis `QUIETTE_MS`.

    Bornée par `delai_pose_s` (défaut 1,5 s, `0` ne pose pas), budget commun aux deux temps. Le réseau
    d'abord (`networkidle`) : une requête en cours remplit la page, la pose ne la coupe jamais. Puis le DOM,
    tant qu'il reste du budget : `evaluate(_QUIETTE_JS)` regarde l'observateur de mutations toutes les
    `PAS_POSE_MS`. Une page qui ne sait pas se surveiller (page simulée, moteur sans `evaluate`) reçoit le
    reste du budget en une pose aveugle : l'ancien geste, jamais une page lue plus tôt qu'elle n'est prête.
    """
    budget_ms = _delai_pose_s(delai_pose_s) * 1000
    if budget_ms <= 0:
        return
    debut = time.perf_counter()

    def reste_ms() -> int:
        """Ce qui reste du budget de pose, en millisecondes (zéro quand il est pris)."""
        return max(0, int(budget_ms - (time.perf_counter() - debut) * 1000))

    try:
        page.wait_for_load_state("networkidle", timeout=max(1, reste_ms()))
    except Exception:  # noqa: BLE001 — un long-polling ne se repose jamais : le DOM immobile juge alors
        pass
    surveiller = getattr(page, "evaluate", None)
    if not callable(surveiller):
        page.wait_for_timeout(reste_ms())
        return
    while reste_ms() > 0:
        try:
            immobile = surveiller(_QUIETTE_JS, QUIETTE_MS)
        except Exception:  # noqa: BLE001 — une page qui ne se surveille pas reçoit le reste du budget
            page.wait_for_timeout(reste_ms())
            return
        if immobile:
            return
        page.wait_for_timeout(min(PAS_POSE_MS, reste_ms()))


def _travaux(workers: int) -> int:
    """Le nombre de lectures menées à la fois par `lire_pages` ; zéro, un négatif ou un illisible lève
    `ValueError`. Une borne nulle ne veut pas dire « toutes à la fois » : elle se demande en clair."""
    try:
        nombre = int(workers)
    except (TypeError, ValueError) as erreur:
        raise ValueError(
            f"workers : « {workers} » n'est pas un nombre de lectures à la fois (défaut : {TRAVAUX_DEFAUT})"
        ) from erreur
    if nombre < 1:
        raise ValueError(f"workers : {nombre} (il faut au moins une lecture à la fois ; défaut : {TRAVAUX_DEFAUT})")
    return nombre


def _attendre_le_contenu(
    page,
    url: str,
    *,
    selecteur_attendu: str | None,
    texte_attendu: str | None,
    reseau_au_repos: bool,
    delai_attente_s: float,
) -> None:
    """Attend, dans `delai_attente_s`, ce qui rend la page prête : le sélecteur, le texte, le réseau au repos.

    Dans cet ordre : le sélecteur (`wait_for_selector`, l'élément monté), le texte visible (`wait_for_function` sur
    `innerText`, une page React qui remplit son conteneur), puis le réseau au repos (`networkidle`). Le réseau en
    dernier : une page en long-polling ne le vide jamais, et le texte déjà vu ne doit pas l'attendre. Le délai est
    commun (ce qui reste du budget) : un dépassement lève `AttenteDepassee`, jamais une page rendue à moitié.
    """
    if selecteur_attendu is None and texte_attendu is None and not reseau_au_repos:
        return
    delai_s = _delai_attente_s(delai_attente_s)
    budget_ms = int(delai_s * 1000)
    debut = time.perf_counter()

    def reste_ms() -> int:
        """Ce qui reste du budget commun, en millisecondes : le geste suivant ne repart pas du délai entier."""
        return max(1, budget_ms - int((time.perf_counter() - debut) * 1000))

    def depasse(quoi: str) -> AttenteDepassee:
        return AttenteDepassee(
            f"{quoi} absent de {url} après {delai_s:g} s (delai_attente_s) — la page n'était pas prête, elle n'est"
            " jamais rendue à moitié"
        )

    def budget_epuise() -> bool:
        """Vrai si le budget est pris : il ne reste plus de temps au geste suivant."""
        return reste_ms() <= 1

    if selecteur_attendu:
        try:
            page.wait_for_selector(selecteur_attendu, timeout=reste_ms())
        except Exception as erreur:  # noqa: BLE001 — l'échec d'attente est le résultat, il est nommé plus bas
            raise depasse(f"sélecteur {selecteur_attendu!r}") from erreur
        if budget_epuise() and (texte_attendu or reseau_au_repos):
            raise depasse(f"texte {texte_attendu!r}" if texte_attendu else "réseau au repos")
    if texte_attendu:
        try:
            page.wait_for_function(
                "texte => Boolean(document.body && document.body.innerText.includes(texte))",
                arg=texte_attendu,
                timeout=reste_ms(),
            )
        except Exception as erreur:  # noqa: BLE001 — l'échec d'attente est le résultat, il est nommé plus bas
            raise depasse(f"texte {texte_attendu!r}") from erreur
        if budget_epuise() and reseau_au_repos:
            raise depasse("réseau au repos")
    if reseau_au_repos:
        try:
            page.wait_for_load_state("networkidle", timeout=reste_ms())
        except Exception as erreur:  # noqa: BLE001 — l'échec d'attente est le résultat, il est nommé plus bas
            raise depasse("réseau au repos (networkidle)") from erreur


def _lire_detail(
    page,
    url: str,
    delai_defi_s: int,
    rendu: bool,
    *,
    proxy: str | None = None,
    sensibilite_defi: str = SENSIBILITE_DEFI_DEFAUT,
    selecteur_attendu: str | None = None,
    texte_attendu: str | None = None,
    reseau_au_repos: bool = False,
    delai_attente_s: float = DELAI_ATTENTE_S_DEFAUT,
    delai_pose_s: float = DELAI_POSE_S_DEFAUT,
    chrono: _Chrono | None = None,
) -> Reponse:
    """Charge `url` dans `page`, attend la fin du défi, rend la `Reponse` complète (jamais un `str`).

    `sensibilite_defi` : `fort` (défaut) — la page de vérification est reconnue par son titre ET son contenu
    (libellés de défi, formulaire de vérification, `<noscript>`, sous-ressource `challenges.cloudflare.com`) ;
    `titre` — par son titre seul. Lève `DefiNonPasse` (un `RuntimeError`) plutôt que de rendre une vérification
    comme le contenu demandé.

    Un **blocage** (`sentinelle.detecter_blocage` : `403`/`429` « Attention Required! | Cloudflare », « You have
    been blocked », erreur 1020/1015) n'est pas une vérification : la page ne cessera jamais de l'être. Il lève
    `DefiNonPasse` **tout de suite**, le message dit « blocage » (statut, titre), et le délai de défi n'est pas
    consommé (mesuré le 14/12/2026 : 35,2 s → 0–1 s, voir `docs/essais/defi-par-defaut-2026-12-14.md`). Une
    vérification qui passe (« Just a moment… », formulaire, Turnstile) garde `delai_defi_s` : elle cesse en
    quelques secondes (faux site du banc, `tests/banc_methodes.py`). Elle se recharge alors en une nouvelle
    réponse de navigation : `_suivre_le_document` remplace les en-têtes et vide les demandes du document
    précédent, et la `Reponse` est celle de la page relue (statut, en-têtes, corps) — mesuré le 17/12/2026 sur
    Vinted : `403` + `cf-mitigated: challenge`, « Un instant… », la page passe seule en ~3 s et pose
    `cf_clearance` ; l'en-tête de la première réponse la disait « non passée » après 30 s
    (`docs/essais/banc-api-vinted-defi-2026-12-17.md`).

    `proxy` : l'adresse qui a servi au lancement (`http://hote:port`), nommée dans `ProxyInjoignable` quand elle
    ne répond pas — sans elle, l'erreur Playwright brute (`net::ERR_PROXY_CONNECTION_FAILED`, « Call log ») ne
    dit pas que la lecture a échoué à cause du proxy.

    `attente` avant le rendu, dans `delai_attente_s` (défaut 30 s) : `selecteur_attendu` (CSS à voir apparaître,
    `wait_for_selector`), `texte_attendu` (texte visible à voir apparaître, une page React qui remplit son
    conteneur), `reseau_au_repos` (`networkidle`). Un dépassement lève `AttenteDepassee` (un `RuntimeError`).

    `chrono` : le chronomètre de la lecture (`_Chrono`), celui de la façade quand elle appelle — ses étapes y sont
    marquées (`goto`, `défi`, `chargement`, `attente`, `indice`, `pose`, `état`, `lecture`) et rendues avec la
    `Reponse` (`etapes_ms`). Les attentes réglées par l'appelant (`ATTENTES_REGLEES` : `défi` par `delai_defi_s`,
    `attente` par `delai_attente_s`, `pose` par `delai_pose_s`) y sont mesurées mais ne franchissent pas les seuils
    de lenteur : elles ont leur propre délai. L'étape `indice` est la lecture du contenu (`page.content()`) qui
    cherche l'indice de suite avant la pose : elle est hors du budget de pose et jugée par les seuils (`SEUIL_ETAPE_S`).
    Sans lui, un chronomètre neuf : un appel direct (test, recette) mesure ses étapes, sans `lancement` ni
    `fermeture`, que seul l'appelant qui lance le navigateur connaît.
    """
    controle = _controle_defi(sensibilite_defi)
    chrono = _Chrono() if chrono is None else chrono
    debut = time.perf_counter()
    demandes = _demandes_de(page)  # branché AVANT la navigation : la sous-ressource s'y voit
    entetes_courants: dict[str, str] = {}
    reponses = _suivre_le_document(page, entetes_courants, demandes)  # le document courant, AVANT `goto`
    chrono.marquer("préparation")
    try:
        reponse = page.goto(url, timeout=45000)
    except Exception as erreur:  # noqa: BLE001 — le proxy en échec est nommé, les autres échecs remontent tels quels
        traduction = _proxy_en_echec(erreur, proxy)
        if traduction is None:
            raise
        raise traduction from erreur
    chrono.marquer("goto")
    if reponses[0] is None:  # une page simulée ne signale pas ses réponses : `goto` seule
        reponses[0] = reponse
        entetes_reponse = getattr(reponse, "headers", None) or {}
        entetes_courants.update({str(cle).lower(): str(valeur) for cle, valeur in entetes_reponse.items()})
    passe, nature = _attendre_fin_du_defi(
        page,
        delai_defi_s,
        statut=getattr(reponse, "status", None),
        entetes=entetes_courants,
        demandes=demandes,
        controle=controle,
    )
    chrono.marquer("défi")
    if passe:
        try:
            page.wait_for_load_state("domcontentloaded", timeout=10000)
        except Exception:
            pass  # un long-polling ne doit pas casser la lecture
        chrono.marquer("chargement")
        _attendre_le_contenu(
            page,
            url,
            selecteur_attendu=selecteur_attendu,
            texte_attendu=texte_attendu,
            reseau_au_repos=reseau_au_repos,
            delai_attente_s=delai_attente_s,
        )
        chrono.marquer("attente")
        suite = False
        if POSE_SEULEMENT_SANS_SUITE:
            suite = _indice_de_suite(page)  # page.content() : lu HORS du budget de pose, étape `indice`
            chrono.marquer("indice")
        if not suite:
            _poser_la_page(page, delai_pose_s)  # laisse la page (React) finir de se poser
        chrono.marquer("pose")
    duree_ms = (time.perf_counter() - debut) * 1000
    statut, adresse, entetes, location, corps = _etat_de(reponses[0], page, url)
    chrono.marquer("état")
    contenu = (page.inner_text("body") if rendu else page.content()) if passe else ""
    chrono.marquer("lecture")
    if not passe:
        raise _erreur_de_defi(url, delai_defi_s, nature)
    return _etapes_de(Reponse(statut, adresse, contenu, duree_ms, location, entetes, corps), chrono)


def _lire(
    page,
    url: str,
    delai_defi_s: int,
    rendu: bool,
    *,
    sensibilite_defi: str = SENSIBILITE_DEFI_DEFAUT,
    selecteur_attendu: str | None = None,
    texte_attendu: str | None = None,
    reseau_au_repos: bool = False,
    delai_attente_s: float = DELAI_ATTENTE_S_DEFAUT,
    delai_pose_s: float = DELAI_POSE_S_DEFAUT,
) -> str:
    """`lire_page` : le seul contenu de `_lire_detail` (compatibilité avec les projets)."""
    return _lire_detail(
        page,
        url,
        delai_defi_s,
        rendu,
        sensibilite_defi=sensibilite_defi,
        selecteur_attendu=selecteur_attendu,
        texte_attendu=texte_attendu,
        reseau_au_repos=reseau_au_repos,
        delai_attente_s=delai_attente_s,
        delai_pose_s=delai_pose_s,
    ).html


def _verifier_la_session(nom: str, urls: Sequence[str], proxy: str | None) -> tuple[Path, dict[str, Any]]:
    """Les refus d'une lecture en session, dits AVANT tout Chrome : session inconnue (jamais ouverte), proxy
    différent de celui noté à l'ouverture, autre site que celui de la session. Rend le dossier et les notes.

    Le lot d'une session (`lire_pages(…, session=…)`) passe par ici aussi : les refus sont les mêmes, dits
    avant le verrou et avant le lancement, jamais un Chrome ouvert pour rien.
    """
    dossier = sessions.dossier_session(nom)
    if not dossier.is_dir():
        raise sessions.SessionRefusee(f"session {nom!r} inconnue : l'ouvrir d'abord avec ouvrir_session")
    notes = sessions.lire_notes(dossier)
    if proxy is not None and sessions.verifier_proxy(proxy) != notes.get("proxy"):
        raise sessions.SessionRefusee(f"session {nom!r} : son proxy est fixé à l'ouverture, un autre est refusé")
    for url in urls:
        sessions.verifier_ou_noter_site(dossier, sessions.hote_de(url))
    return dossier, notes


def _lire_en_session(
    nom: str,
    url: str,
    proxy: str | None,
    channel: str | None,
    delai_defi_s: int,
    rendu: bool,
    *,
    sensibilite_defi: str = SENSIBILITE_DEFI_DEFAUT,
    selecteur_attendu: str | None = None,
    texte_attendu: str | None = None,
    reseau_au_repos: bool = False,
    delai_attente_s: float = DELAI_ATTENTE_S_DEFAUT,
    delai_pose_s: float = DELAI_POSE_S_DEFAUT,
    chrono: _Chrono | None = None,
) -> Reponse:
    """`lire_page_detail` sur le profil persistant `nom` (mêmes cookies). Le site et le proxy sont ceux de la
    session. `chrono` : celui de la lecture (voir `_lire_detail`), marqué `profil` (le profil ouvert, ou son onglet)
    et `fermeture` (l'onglet, ou le profil, refermé)."""
    chrono = _Chrono() if chrono is None else chrono
    dossier, notes = _verifier_la_session(nom, (url,), proxy)
    options: dict[str, Any] = {
        "proxy": notes.get("proxy"),  # l'adresse lancée : nommée si elle ne répond pas
        "sensibilite_defi": sensibilite_defi,
        "selecteur_attendu": selecteur_attendu,
        "texte_attendu": texte_attendu,
        "reseau_au_repos": reseau_au_repos,
        "delai_attente_s": delai_attente_s,
        "delai_pose_s": delai_pose_s,
        "chrono": chrono,
    }
    ouverte = sessions.session_ouverte(nom)
    if ouverte is not None:  # navigateur déjà ouvert ici (login fait) : un nouvel onglet, le même profil
        page = ouverte.contexte.new_page()
        chrono.marquer("profil")
        try:
            return _lire_detail(page, url, delai_defi_s, rendu, **options)
        finally:
            page.close()
            chrono.marquer("fermeture")
    verrou = sessions.prendre_verrou(dossier)
    try:
        pilote, contexte = sessions._lancer_contexte(dossier / "chrome", notes.get("proxy"), channel)
        chrono.marquer("lancement")
        try:
            page = contexte.pages[0] if contexte.pages else contexte.new_page()
            chrono.marquer("onglet")
            return _lire_detail(page, url, delai_defi_s, rendu, **options)
        finally:
            _fermer_contexte(contexte, pilote, chrono)
    finally:
        sessions.liberer_verrou(verrou)


def lire_page_detail(
    url: str,
    *,
    proxy: str | None = None,
    channel: str | None = "chrome",
    delai_defi_s: int = DELAI_DEFI_S_DEFAUT,
    rendu: bool = False,
    session: str | None = None,
    sensibilite_defi: str = SENSIBILITE_DEFI_DEFAUT,
    selecteur_attendu: str | None = None,
    texte_attendu: str | None = None,
    reseau_au_repos: bool = False,
    delai_attente_s: float = DELAI_ATTENTE_S_DEFAUT,
    delai_pose_s: float = DELAI_POSE_S_DEFAUT,
) -> Reponse:
    """Charge `url` en Chrome headful et rend la `Reponse` complète une fois le défi passé.

    De quoi décider, pas seulement de quoi parser : `statut` (un `404` est visible, jamais un succès muet),
    `adresse_finale` (redirections suivies), `entetes` (clés en minuscules), `location`, `corps` (les octets
    envoyés par le serveur, fidèles) et `html` (la page telle que le navigateur la rend : le DOM, ou le texte
    visible avec `rendu=True`). `lire_page` rend le seul `html` de cette réponse : les deux gestes sont le même.

    Le headless est détecté (Cloudflare, DataDome) : on lance toujours en headful, comme le mode `--identite`
    de Wisp. `proxy` : `http://hote:port`, sinon `WISP_PROXY` s'il est défini, sinon connexion directe. Lève
    `DefiNonPasse` (un `RuntimeError`) si le défi ne passe pas : jamais une page rendue à moitié. Un proxy qui
    ne répond pas lève `ProxyInjoignable` (un `RuntimeError`), qui nomme le proxy et le code de Chrome : jamais
    l'erreur Playwright brute avec son « Call log », que l'appelant devrait décoder.

    `channel` : le navigateur lancé, calculé comme le moteur (`moteur.canal_disponible`, avec l'hôte réel et la
    présence réelle de Google Chrome). `chrome` (défaut) : Google Chrome ; sous Linux sans Chrome (image Docker,
    serveur arm64), la façade retombe sur le Chromium de Patchright et le dit au journal, au lieu d'échouer au
    lancement là où le moteur, lui, tourne. `chromium` : le Chromium installé par Patchright (identité de
    Chromium, pas de Google Chrome) ; `None` : le Chromium embarqué, sans aucun Google Chrome.

    `sensibilite_defi` : `fort` (défaut) reconnaît une page de vérification par son titre ET son contenu
    (libellés de défi, formulaire de vérification, `<noscript>` de défi, sous-ressource
    `challenges.cloudflare.com` demandée) ; `titre` ne regarde que le titre (`_TITRES_DEFI`) — l'ancien geste,
    pour un site dont une vraie page porte un libellé de vérification. La sensibilité se règle, elle ne
    s'éteint pas : une page dont le titre est un défi n'est jamais rendue comme lue.

    Le `défi` lui-même, borné par `delai_defi_s` (défaut 30 s, `DELAI_DEFI_S_DEFAUT`) : le temps laissé à une
    page de vérification pour cesser de l'être. Il reste **30 s**, mesuré : une page `403` « Attention
    Required! » n'a pas cessé de l'être à 45 s ni à 60 s (voir `docs/essais/defi-par-defaut-2026-12-14.md`), et
    le ~31 s d'une lecture est la fermeture du navigateur, pas le défi. Un défi plus long lève `DefiNonPasse`
    (un `RuntimeError`), jamais une vérification rendue comme lue. Un **blocage** de ce même `403`/`429` n'attend
    pas ce délai : `DefiNonPasse` est levé tout de suite, le message dit « blocage » (statut, titre).

    `attente` avant le rendu, commune aux trois gestes et bornée par `delai_attente_s` (défaut 30 s) :
    `selecteur_attendu` — un sélecteur CSS à voir apparaître (`wait_for_selector`), quand le conteneur est monté
    après coup ; `texte_attendu` — un texte à voir apparaître dans le texte visible, quand une page React remplit
    un conteneur déjà là (sinon `rendu=True` rend « chargement… ») ; `reseau_au_repos` — le réseau au repos
    (`networkidle`), quand la page charge ses données après coup. Le dépassement lève `AttenteDepassee` (un
    `RuntimeError`) : une page qui n'est pas prête n'est jamais rendue comme lue.

    La `pose` d'après-chargement, bornée par `delai_pose_s` (défaut 1,5 s ; `0` : pas de pose) : réseau au
    repos, puis DOM immobile (`networkidle` + 150 ms sans mutation) — une page statique rend la main en
    ~0,65 s, une page qui charge encore garde le délai entier. Voir `_poser_la_page`.
    """
    if session is not None:
        chrono = _Chrono()
        reponse = _lire_en_session(
            session,
            url,
            proxy,
            channel,
            delai_defi_s,
            rendu,
            sensibilite_defi=sensibilite_defi,
            selecteur_attendu=selecteur_attendu,
            texte_attendu=texte_attendu,
            reseau_au_repos=reseau_au_repos,
            delai_attente_s=delai_attente_s,
            delai_pose_s=delai_pose_s,
            chrono=chrono,
        )
        _journaliser_lecture(url, chrono)
        return _etapes_de(reponse, chrono)
    from patchright.sync_api import sync_playwright

    serveur = proxy or os.environ.get("WISP_PROXY")
    options = {"server": serveur} if serveur else None
    chrono = _Chrono()  # le lancement et la fermeture sont chronométrés aussi : 30 s peuvent s'y passer
    with sync_playwright() as p:
        nav = p.chromium.launch(
            headless=False, channel=canal_de_lancement(channel), proxy=cast("ProxySettings | None", options)
        )
        chrono.marquer("lancement")
        try:
            page = nav.new_page()
            chrono.marquer("onglet")
            reponse = _lire_detail(
                page,
                url,
                delai_defi_s,
                rendu,
                proxy=serveur,
                sensibilite_defi=sensibilite_defi,
                selecteur_attendu=selecteur_attendu,
                texte_attendu=texte_attendu,
                reseau_au_repos=reseau_au_repos,
                delai_attente_s=delai_attente_s,
                delai_pose_s=delai_pose_s,
                chrono=chrono,
            )
        finally:
            _fermer(nav, chrono)
        _journaliser_lecture(url, chrono)
        return _etapes_de(reponse, chrono)


def lire_page(
    url: str,
    *,
    proxy: str | None = None,
    channel: str | None = "chrome",
    delai_defi_s: int = DELAI_DEFI_S_DEFAUT,
    rendu: bool = False,
    session: str | None = None,
    sensibilite_defi: str = SENSIBILITE_DEFI_DEFAUT,
    selecteur_attendu: str | None = None,
    texte_attendu: str | None = None,
    reseau_au_repos: bool = False,
    delai_attente_s: float = DELAI_ATTENTE_S_DEFAUT,
    delai_pose_s: float = DELAI_POSE_S_DEFAUT,
) -> str:
    """Charge `url` en Chrome headful (fenêtre visible) et rend la page une fois le défi passé.

    Le contenu seul (compatible avec les projets) ; pour décider — statut, en-têtes, octets, adresse finale —
    appeler `lire_page_detail`, qui fait exactement le même geste et rend la `Reponse` entière.
    `proxy` : `http://hote:port`, sinon `WISP_PROXY` s'il est défini, sinon connexion directe.
    `channel` : celui de `lire_page_detail` — `chrome` (défaut) retombe sur le Chromium de Patchright sous
    Linux sans Google Chrome, `None` lance le Chromium embarqué.
    `rendu` : rend le texte visible (`inner_text`) au lieu du HTML brut — utile quand le champ cherché est
    rendu côté client (React) et absent du HTML initial. Lève `DefiNonPasse` (un `RuntimeError`) si le défi ne
    passe pas : jamais la page de vérification rendue comme le contenu demandé. Lève `ProxyInjoignable` (un
    `RuntimeError`) si le proxy ne répond pas : le message le nomme, au lieu de l'erreur Playwright brute.

    `sensibilite_defi` : `fort` (défaut) reconnaît une page de vérification par son titre ET son contenu ;
    `titre` ne regarde que le titre (voir `lire_page_detail`). Un site dont une vraie page porte un libellé de
    vérification se lit avec `sensibilite_defi="titre"`, jamais en éteignant le contrôle par défaut.
    Un **blocage** (`403`/`429` « Attention Required! », « You have been blocked », erreur 1020/1015) lève
    `DefiNonPasse` tout de suite, sans attendre `delai_defi_s` : voir `lire_page_detail`.

    `attente` avant le rendu (voir `lire_page_detail`), bornée par `delai_attente_s` (défaut 30 s) :
    `selecteur_attendu` (CSS à voir apparaître), `texte_attendu` (texte visible à voir apparaître — une page
    React qui remplit son conteneur après coup), `reseau_au_repos` (`networkidle`). Un dépassement lève
    `AttenteDepassee` (un `RuntimeError`) : « chargement… » n'est jamais rendu comme le contenu demandé.

    `session` : nom d'une session ouverte au moins une fois par `ouvrir_session` (voir `wisp.sessions`) : la page
    est lue avec son profil persistant (cookies du login fait à la main). Le proxy et le site sont ceux de la
    session ; un `proxy` différent, un autre site ou une session prise par un autre processus lèvent
    `SessionRefusee`. Le profil est gardé après la lecture.
    """
    return lire_page_detail(
        url,
        proxy=proxy,
        channel=channel,
        delai_defi_s=delai_defi_s,
        rendu=rendu,
        session=session,
        sensibilite_defi=sensibilite_defi,
        selecteur_attendu=selecteur_attendu,
        texte_attendu=texte_attendu,
        reseau_au_repos=reseau_au_repos,
        delai_attente_s=delai_attente_s,
        delai_pose_s=delai_pose_s,
    ).html


def ouvrir_session(nom: str, *, proxy: str | None = None, channel: str | None = "chrome", url: str | None = None):
    """Voir `wisp.sessions.ouvrir_session` : ouvre le profil persistant, Chrome reste ouvert pour un login à la main."""
    return sessions.ouvrir_session(nom, proxy=proxy, channel=channel, url=url)


def fermer_session(nom: str) -> bool:
    """Voir `wisp.sessions.fermer_session` : ferme Chrome, garde le profil."""
    return sessions.fermer_session(nom)


# ---------------------------------------------------------------------------------------------------
# La lecture des robots.txt, des dossiers du moteur et des sitemaps : le contrat d'un projet qui construit sa
# collecte.
#
# Les projets de l'écosystème n'importent que `wisp.api` (le contrat public) : celui qui lit un `robots.txt`
# dans ses propres tests prenait `wisp.robots_lecteur`, celui qui vérifie que `WISP_RACINE`/`WISP_SEUILS`
# atteignent le moteur prenait `wisp.reglages`, et celui qui moissonne les `sitemap.items-*.xml` d'un site
# prenait `wisp.sitemap` (la Veille, `sitemap_interencheres.py`) — trois imports hors contrat, qui marchaient
# (la roue porte tout le paquet) sans être promis. Ces noms sont donc promis ici, et rien de plus : les classes
# et `lire_sitemap` restent celles du module (une seule définition, aucun emballage, aucun changement de
# comportement), et les fonctions lisent les dossiers à chaque appel, comme `reglages` (`WISP_RACINE` changé
# entre deux appels se voit). Aucun moisson n'est fait ici : le réseau d'un sitemap est celui de l'appelant
# (`lire_sitemap(adresse, lire, hotes, …)`).
# ---------------------------------------------------------------------------------------------------


def racine() -> Path:
    """Le dossier de travail du moteur (voir `wisp.reglages.racine`) : `WISP_RACINE`, sinon la racine du dépôt,
    sinon l'état de l'utilisateur — les `outputs/` et les seuils d'un projet embarqué, jamais son `site-packages`.
    """
    return reglages.racine()


def racine_d_etat() -> Path:
    """Le dossier d'état de l'utilisateur (`$XDG_STATE_HOME/wisp`, sinon `~/.local/state/wisp`) : c'est là qu'écrit
    un Wisp installé sans `WISP_RACINE` (voir `wisp.reglages.racine_d_etat`).
    """
    return reglages.racine_d_etat()


def outputs() -> Path:
    """Le dossier où le moteur écrit (identités, signatures, récoltes, journaux) : `WISP_OUTPUTS`, sinon
    `<racine()>/outputs` (voir `wisp.reglages.outputs`). Rien n'est créé ici.
    """
    return reglages.outputs()


def seuils() -> Path:
    """Le dossier des seuils écrits : `WISP_SEUILS`, sinon les seuils livrés avec le code ou la roue, sinon le dossier
    de travail (voir `wisp.reglages.seuils`). Un Wisp installé lit donc les seuils de son propre paquet.
    """
    return reglages.seuils()


def est_installe() -> bool:
    """Le code est-il installé dans un environnement (`site-packages`), donc hors de son dépôt (voir
    `wisp.reglages.est_installe`) ?
    """
    return reglages.est_installe()


# ---------------------------------------------------------------------------------------------------
# Le lot : un seul Chrome pour N adresses, `workers` lectures à la fois (API asynchrone de Patchright).
#
# Le même geste que `_lire_detail`, mot pour mot, en asynchrone : les décisions (défi, nature, libellé) sont
# les mêmes fonctions pures, seuls la navigation et les attentes changent de temps verbal. C'est ce qui permet
# d'ouvrir un onglet par adresse dans UNE fenêtre et de mener plusieurs lectures à la fois : l'API synchrone
# de Playwright ne rend pas la main pendant une lecture, elle ne peut donc pas tenir deux onglets.
# ---------------------------------------------------------------------------------------------------


async def _poser_la_page_async(page, delai_pose_s: float = DELAI_POSE_S_DEFAUT) -> None:
    """`_poser_la_page` en asynchrone : le même geste (réseau au repos, puis DOM immobile), mêmes bornes."""
    budget_ms = _delai_pose_s(delai_pose_s) * 1000
    if budget_ms <= 0:
        return
    debut = time.perf_counter()

    def reste_ms() -> int:
        return max(0, int(budget_ms - (time.perf_counter() - debut) * 1000))

    try:
        await page.wait_for_load_state("networkidle", timeout=max(1, reste_ms()))
    except Exception:  # noqa: BLE001 — un long-polling ne se repose jamais : le DOM immobile juge alors
        pass
    surveiller = getattr(page, "evaluate", None)
    if not callable(surveiller):
        await page.wait_for_timeout(reste_ms())
        return
    while reste_ms() > 0:
        try:
            # L'`evaluate` d'une page asynchrone est une coroutine (`patchright.async_api`).
            immobile = await cast("Any", surveiller(_QUIETTE_JS, QUIETTE_MS))
        except Exception:  # noqa: BLE001 — une page qui ne se surveille pas reçoit le reste du budget
            await page.wait_for_timeout(reste_ms())
            return
        if immobile:
            return
        await page.wait_for_timeout(min(PAS_POSE_MS, reste_ms()))


async def _html_et_texte_de_async(page) -> tuple[str, str | None]:
    """`_html_et_texte_de` en asynchrone : le HTML que la page rend, et son texte visible (`None` sinon)."""
    try:
        html = await page.content()
    except Exception:  # noqa: BLE001 — une page qui ne rend rien : le titre seul juge
        html = ""
    try:
        texte = await page.inner_text("body")
    except Exception:  # noqa: BLE001 — un corps absent (cadre, page sans <body>) : le HTML juge
        texte = None
    return html, texte


async def _attendre_fin_du_defi_async(
    page,
    delai_max_s: int,
    *,
    statut: int | None = None,
    entetes: Mapping[str, str],
    demandes: Iterable[str],
    controle: bool,
) -> tuple[bool, str | None]:
    """`_attendre_fin_du_defi` en asynchrone : (défi passé, nature du défi restant ou du blocage), même jugement."""
    html: str | None = None
    texte: str | None = None
    if statut is None or statut in (403, 429):
        titre = (await page.title() or "").strip()
        html, texte = await _html_et_texte_de_async(page)
        blocage = detecter_blocage(html, titre=titre, statut=statut, entetes=entetes)
        if blocage is not None:
            return False, f"{_BLOCAGE} ({blocage})"
    nature: str | None = None
    for _ in range(delai_max_s):
        titre = (await page.title() or "").strip()
        if any(libelle in titre.lower() for libelle in _TITRES_DEFI):
            nature = f"titre « {titre} »"
        elif not controle:
            return True, None  # sensibilité « titre » : l'ancien geste, le contenu ne juge pas
        else:
            if html is None:
                html, texte = await _html_et_texte_de_async(page)
            nature = _nature_du_defi(html, texte, entetes, demandes)
            if nature is None:
                return True, None
        html = texte = None  # le contenu d'un tour ne juge pas le tour suivant
        await page.wait_for_timeout(1000)
    return False, nature


async def _attendre_le_contenu_async(
    page,
    url: str,
    *,
    selecteur_attendu: str | None,
    texte_attendu: str | None,
    reseau_au_repos: bool,
    delai_attente_s: float,
) -> None:
    """`_attendre_le_contenu` en asynchrone : sélecteur, texte, réseau au repos, budget commun."""
    if selecteur_attendu is None and texte_attendu is None and not reseau_au_repos:
        return
    delai_s = _delai_attente_s(delai_attente_s)
    budget_ms = int(delai_s * 1000)
    debut = time.perf_counter()

    def reste_ms() -> int:
        return max(1, budget_ms - int((time.perf_counter() - debut) * 1000))

    def depasse(quoi: str) -> AttenteDepassee:
        return AttenteDepassee(
            f"{quoi} absent de {url} après {delai_s:g} s (delai_attente_s) — la page n'était pas prête, elle n'est"
            " jamais rendue à moitié"
        )

    def budget_epuise() -> bool:
        return reste_ms() <= 1

    if selecteur_attendu:
        try:
            await page.wait_for_selector(selecteur_attendu, timeout=reste_ms())
        except Exception as erreur:  # noqa: BLE001 — l'échec d'attente est le résultat, il est nommé plus bas
            raise depasse(f"sélecteur {selecteur_attendu!r}") from erreur
        if budget_epuise() and (texte_attendu or reseau_au_repos):
            raise depasse(f"texte {texte_attendu!r}" if texte_attendu else "réseau au repos")
    if texte_attendu:
        try:
            await page.wait_for_function(
                "texte => Boolean(document.body && document.body.innerText.includes(texte))",
                arg=texte_attendu,
                timeout=reste_ms(),
            )
        except Exception as erreur:  # noqa: BLE001 — l'échec d'attente est le résultat, il est nommé plus bas
            raise depasse(f"texte {texte_attendu!r}") from erreur
        if budget_epuise() and reseau_au_repos:
            raise depasse("réseau au repos")
    if reseau_au_repos:
        try:
            await page.wait_for_load_state("networkidle", timeout=reste_ms())
        except Exception as erreur:  # noqa: BLE001 — l'échec d'attente est le résultat, il est nommé plus bas
            raise depasse("réseau au repos (networkidle)") from erreur


async def _etat_de_async(
    reponse, page, demandee: str
) -> tuple[int | None, str, dict[str, str], str | None, bytes | None]:
    """`_etat_de` en asynchrone : (statut, adresse finale, en-têtes, location, octets)."""
    adresse = getattr(page, "url", None) or demandee
    if reponse is None:
        return None, adresse, {}, None, None
    entetes = {str(cle).lower(): str(valeur) for cle, valeur in reponse.headers.items()}
    adresse = getattr(reponse, "url", None) or adresse
    try:
        corps = await reponse.body()
    except Exception:  # corps non livrable (navigation remplacée, 204, redirection) : jamais une invention
        corps = None
    return reponse.status, adresse, entetes, entetes.get("location"), corps


async def _lire_detail_async(
    page,
    url: str,
    delai_defi_s: int,
    rendu: bool,
    *,
    proxy: str | None = None,
    sensibilite_defi: str = SENSIBILITE_DEFI_DEFAUT,
    selecteur_attendu: str | None = None,
    texte_attendu: str | None = None,
    reseau_au_repos: bool = False,
    delai_attente_s: float = DELAI_ATTENTE_S_DEFAUT,
    delai_pose_s: float = DELAI_POSE_S_DEFAUT,
    chrono: _Chrono | None = None,
) -> Reponse:
    """`_lire_detail` en asynchrone : même geste, même `Reponse`, même `DefiNonPasse`/`AttenteDepassee`.

    Un proxy qui ne répond pas lève `ProxyInjoignable`, comme la version synchrone (le proxy est nommé). `chrono` :
    le chronomètre de la lecture, marqué comme dans `_lire_detail` (`goto`, `défi`, `chargement`, `attente`, `pose`,
    `état`, `lecture`), et rendu avec la `Reponse` (`etapes_ms`).
    """
    controle = _controle_defi(sensibilite_defi)
    chrono = _Chrono() if chrono is None else chrono
    debut = time.perf_counter()
    demandes = _demandes_de(page)  # branché AVANT la navigation : la sous-ressource s'y voit
    entetes_courants: dict[str, str] = {}
    reponses = _suivre_le_document(page, entetes_courants, demandes)  # le document courant, AVANT `goto`
    chrono.marquer("préparation")
    try:
        reponse = await page.goto(url, timeout=45000)
    except Exception as erreur:  # noqa: BLE001 — le proxy en échec est nommé, les autres échecs remontent tels quels
        traduction = _proxy_en_echec(erreur, proxy)
        if traduction is None:
            raise
        raise traduction from erreur
    chrono.marquer("goto")
    if reponses[0] is None:  # une page simulée ne signale pas ses réponses : `goto` seule
        reponses[0] = reponse
        entetes_reponse = getattr(reponse, "headers", None) or {}
        entetes_courants.update({str(cle).lower(): str(valeur) for cle, valeur in entetes_reponse.items()})
    passe, nature = await _attendre_fin_du_defi_async(
        page,
        delai_defi_s,
        statut=getattr(reponse, "status", None),
        entetes=entetes_courants,
        demandes=demandes,
        controle=controle,
    )
    chrono.marquer("défi")
    if passe:
        try:
            await page.wait_for_load_state("domcontentloaded", timeout=10000)
        except Exception:
            pass  # un long-polling ne doit pas casser la lecture
        chrono.marquer("chargement")
        await _attendre_le_contenu_async(
            page,
            url,
            selecteur_attendu=selecteur_attendu,
            texte_attendu=texte_attendu,
            reseau_au_repos=reseau_au_repos,
            delai_attente_s=delai_attente_s,
        )
        chrono.marquer("attente")
        suite = False
        if POSE_SEULEMENT_SANS_SUITE:
            suite = await _indice_de_suite_async(page)  # `page.content()` : lu HORS du budget de pose, `indice`
            chrono.marquer("indice")
        if not suite:
            await _poser_la_page_async(page, delai_pose_s)  # laisse la page (React) finir de se poser
        chrono.marquer("pose")
    duree_ms = (time.perf_counter() - debut) * 1000
    statut, adresse, entetes, location, corps = await _etat_de_async(reponses[0], page, url)
    chrono.marquer("état")
    contenu = (await page.inner_text("body") if rendu else await page.content()) if passe else ""
    chrono.marquer("lecture")
    if not passe:
        raise _erreur_de_defi(url, delai_defi_s, nature)
    return _etapes_de(Reponse(statut, adresse, contenu, duree_ms, location, entetes, corps), chrono)


def _attente_de_limite(reponse: Reponse, essai: int) -> float:
    """L'attente avant de redemander une adresse que le site a limitée (`429`).

    `Retry-After` s'il est donné (`lire_retry_after`, secondes ou date HTTP) ; sinon le recul du cran rapide
    (`delai_backoff` : 2 s au premier, 4 s au second, avec gigue). Un `Retry-After` au-delà de
    `ATTENTE_MAX_S` (600 s) ou illisible n'est pas attendu : 0.0 (aucun réessai).
    """
    entetes = {str(k).lower(): str(v) for k, v in (reponse.entetes or {}).items()}
    retry_after = lire_retry_after(entetes.get("retry-after"))
    if retry_after is not None and retry_after > ATTENTE_MAX_S:
        return 0.0
    return delai_backoff(essai, retry_after)


class _Porte:
    """La porte du lot : au plus `places` lectures à la fois ; un 429 la resserre à une seule, sans la rouvrir.

    `asyncio.Semaphore` ne se resserre pas : une place rendue ne peut pas être reprise. Le 16/12/2026, sur la
    cible réelle (Vinted, `lot --workers 4`, 96 adresses), les lectures de front ont reçu 67–69 HTTP 429 sur 96
    (27–29 fiches lues) ; à 2 de front, 39 erreurs en 126,2 s ; à 1, 96/96 en 253,7–265,3 s, 0 erreur. Au
    premier 429, la porte passe donc à une seule lecture à la fois, pour le reste du lot ; elle ne se rouvre
    jamais (aucune sonde sans fin, chaque essai de dépassement coûterait un refus).
    """

    def __init__(self, places: int) -> None:
        self.places = places
        self.actives = 0
        self._condition = asyncio.Condition()

    async def __aenter__(self) -> _Porte:
        async with self._condition:
            await self._condition.wait_for(lambda: self.actives < self.places)
            self.actives += 1
        return self

    async def __aexit__(self, *_exc: object) -> None:
        async with self._condition:
            self.actives -= 1
            self._condition.notify_all()

    async def resserrer(self, places: int) -> None:
        """`places` lectures à la fois au plus (jamais plus qu'avant) ; les lectures déjà parties finissent."""
        async with self._condition:
            self.places = max(1, min(self.places, places))
            self._condition.notify_all()


async def _lire_une_adresse(
    contexte,
    url: str,
    *,
    porte: _Porte,
    libres: list[Any] | None = None,
    proxy: str | None = None,
    delai_defi_s: int = DELAI_DEFI_S_DEFAUT,
    rendu: bool = False,
    sensibilite_defi: str = SENSIBILITE_DEFI_DEFAUT,
    selecteur_attendu: str | None = None,
    texte_attendu: str | None = None,
    reseau_au_repos: bool = False,
    delai_attente_s: float = DELAI_ATTENTE_S_DEFAUT,
    delai_pose_s: float = DELAI_POSE_S_DEFAUT,
) -> Reponse | Exception:
    """Une adresse du lot : un onglet, ouvert et fermé sous la porte (`workers` à la fois).

    `libres` : les onglets déjà ouverts par le contexte, repris d'abord (le Chrome d'un profil persistant
    s'ouvre avec le sien) — sinon un onglet neuf. Les deux sont refermés ici, jamais gardés. L'échec d'une
    adresse rend son exception à sa place, sans emporter les autres ; le chronomètre de l'onglet (et de sa
    fermeture) est marqué, et la lecture qui dépasse un seuil est dite au journal.
    Un HTTP 429 (le site limite le débit) resserre la porte à une seule lecture (`porte.resserrer(1)`, pour
    le reste du lot), puis l'adresse est attendue (`_attente_de_limite` : `Retry-After` ou le recul du cran
    rapide) et redemandée, au plus `ESSAIS_LIMITE` fois, dans un onglet neuf ; la porte est rendue pendant
    l'attente. Au-delà, la `Reponse` 429 est rendue telle quelle, comme avant. Mesuré le 16/12/2026 sur la
    cible réelle (Vinted, 96 adresses, `workers=4`) : sans ce geste, 67–69 erreurs en 43,2–43,7 s ; réessayer
    seul sans resserrer a rendu 38 erreurs en 121,7 s ; avec l'attente et la porte resserrée au premier 429,
    96/96 fiches en 227,07 s (2,365 s la fiche), 0 erreur (contre 253,7–265,3 s à `workers=1`).
    """
    essai = 0
    while True:
        async with porte:
            chrono = _Chrono()
            page = libres.pop(0) if libres else await contexte.new_page()
            chrono.marquer("onglet")
            try:
                resultat: Reponse | Exception = await _lire_detail_async(
                    page,
                    url,
                    delai_defi_s,
                    rendu,
                    proxy=proxy,
                    sensibilite_defi=sensibilite_defi,
                    selecteur_attendu=selecteur_attendu,
                    texte_attendu=texte_attendu,
                    reseau_au_repos=reseau_au_repos,
                    delai_attente_s=delai_attente_s,
                    delai_pose_s=delai_pose_s,
                    chrono=chrono,
                )
            except Exception as erreur:  # noqa: BLE001 — l'échec d'une adresse ne perd pas les autres
                resultat = erreur
            finally:
                await page.close()
                chrono.marquer("fermeture de l'onglet")
        if isinstance(resultat, Reponse) and resultat.statut == 429:
            await porte.resserrer(1)  # le site demande de ralentir : une seule lecture de front, gelé
            if essai < ESSAIS_LIMITE:
                attente = _attente_de_limite(resultat, essai)
                if attente > 0:
                    _JOURNAL.debug(
                        "HTTP %s sur %s : attente de %.1f s puis réessai %d/%d",
                        resultat.statut,
                        url,
                        attente,
                        essai + 1,
                        ESSAIS_LIMITE,
                    )
                    await asyncio.sleep(attente)
                    essai += 1
                    continue
        if isinstance(resultat, Reponse):
            _journaliser_lecture(url, chrono)
            return _etapes_de(resultat, chrono)
        return resultat


async def _lire_dans_le_contexte(
    urls: Sequence[str],
    *,
    contexte,
    workers: int = TRAVAUX_DEFAUT,
    libres: Sequence[Any] = (),
    proxy: str | None = None,
    delai_defi_s: int = DELAI_DEFI_S_DEFAUT,
    rendu: bool = False,
    sensibilite_defi: str = SENSIBILITE_DEFI_DEFAUT,
    selecteur_attendu: str | None = None,
    texte_attendu: str | None = None,
    reseau_au_repos: bool = False,
    delai_attente_s: float = DELAI_ATTENTE_S_DEFAUT,
    delai_pose_s: float = DELAI_POSE_S_DEFAUT,
) -> list[Reponse | Exception]:
    """Le lot dans un contexte donné : un onglet par adresse, `workers` lectures de front, l'ordre de `urls`.

    Les onglets sont ouverts et fermés ici ; le contexte, lui, ne l'est pas : c'est celui d'une fenêtre
    lancée par `_lire_en_lot`, ou celui du profil persistant d'une session (`_lire_en_lot_en_session`).
    `libres` : les onglets déjà ouverts par ce contexte, repris d'abord.
    """
    liste = [str(url) for url in urls]
    if not liste:
        return []
    porte = _Porte(_travaux(workers))
    attente = list(libres)  # repris un à un par les lectures, sous la porte
    resultats: list[Reponse | Exception] = list(
        await asyncio.gather(
            *(
                _lire_une_adresse(
                    contexte,
                    url,
                    porte=porte,
                    libres=attente,
                    proxy=proxy,
                    delai_defi_s=delai_defi_s,
                    rendu=rendu,
                    sensibilite_defi=sensibilite_defi,
                    selecteur_attendu=selecteur_attendu,
                    texte_attendu=texte_attendu,
                    reseau_au_repos=reseau_au_repos,
                    delai_attente_s=delai_attente_s,
                    delai_pose_s=delai_pose_s,
                )
                for url in liste
            )
        )
    )
    return resultats


async def _lire_en_lot(
    urls: Sequence[str],
    *,
    demarrer,
    workers: int = TRAVAUX_DEFAUT,
    proxy: str | None = None,
    channel: str | None = "chrome",
    delai_defi_s: int = DELAI_DEFI_S_DEFAUT,
    rendu: bool = False,
    sensibilite_defi: str = SENSIBILITE_DEFI_DEFAUT,
    selecteur_attendu: str | None = None,
    texte_attendu: str | None = None,
    reseau_au_repos: bool = False,
    delai_attente_s: float = DELAI_ATTENTE_S_DEFAUT,
    delai_pose_s: float = DELAI_POSE_S_DEFAUT,
) -> list[Reponse | Exception]:
    """Un Chrome, un onglet par adresse, `workers` lectures à la fois ; un résultat par adresse, dans l'ordre.

    `demarrer` : la fabrique de Playwright (`async_playwright`), passée pour que les tests tiennent un faux
    moteur — `lire_pages` passe la vraie. Une adresse en échec (`DefiNonPasse`, `AttenteDepassee`, panne)
    rend son exception à sa place : les autres adresses sont lues quand même. Un Chrome impossible à lancer
    lève, lui : sans fenêtre, aucune adresse n'a de résultat. Rien n'est laissé ouvert (onglets, contexte,
    navigateur) même quand une lecture lève.
    """
    liste = [str(url) for url in urls]
    if not liste:
        return []
    serveur = proxy or os.environ.get("WISP_PROXY")
    options = {"server": serveur} if serveur else None
    lancement = _Chrono()  # le lancement et le contexte sont chronométrés une fois, pas une fois par adresse
    async with demarrer() as p:
        nav = await p.chromium.launch(headless=False, channel=canal_de_lancement(channel), proxy=options)
        lancement.marquer("lancement")
        try:
            contexte = await nav.new_context()
            lancement.marquer("contexte")
            try:
                return await _lire_dans_le_contexte(
                    liste,
                    contexte=contexte,
                    workers=workers,
                    proxy=serveur,
                    delai_defi_s=delai_defi_s,
                    rendu=rendu,
                    sensibilite_defi=sensibilite_defi,
                    selecteur_attendu=selecteur_attendu,
                    texte_attendu=texte_attendu,
                    reseau_au_repos=reseau_au_repos,
                    delai_attente_s=delai_attente_s,
                    delai_pose_s=delai_pose_s,
                )
            finally:
                await contexte.close()
        finally:
            await _fermer_async(nav, lancement)


async def _lire_en_lot_en_session(
    urls: Sequence[str],
    *,
    demarrer,
    profil: Path,
    workers: int = TRAVAUX_DEFAUT,
    proxy: str | None = None,
    channel: str | None = "chrome",
    delai_defi_s: int = DELAI_DEFI_S_DEFAUT,
    rendu: bool = False,
    sensibilite_defi: str = SENSIBILITE_DEFI_DEFAUT,
    selecteur_attendu: str | None = None,
    texte_attendu: str | None = None,
    reseau_au_repos: bool = False,
    delai_attente_s: float = DELAI_ATTENTE_S_DEFAUT,
    delai_pose_s: float = DELAI_POSE_S_DEFAUT,
) -> list[Reponse | Exception]:
    """`_lire_en_lot` sur le profil persistant `profil` : UN Chrome sur le profil, un onglet par adresse.

    `demarrer` : la fabrique de Playwright, comme `_lire_en_lot`. Le profil s'ouvre en 0700
    (`sessions.dossier_session`) : le Chrome qui le tient est lancé une fois pour tout le lot, refermé à la
    fin (même si une lecture lève). Le verrou du profil, lui, n'est ni pris ni rendu ici : c'est l'appelant
    qui le tient pour tout le lot (`_lire_pages_en_session`) ; le Chrome du profil s'ouvre avec son premier
    onglet, qui est repris pour la première adresse. `proxy` : celui noté par la session, nommé s'il ne
    répond pas (`ProxyInjoignable`).
    """
    liste = [str(url) for url in urls]
    if not liste:
        return []
    lancement = _Chrono()
    async with demarrer() as p:
        contexte = await p.chromium.launch_persistent_context(
            str(profil),
            headless=False,
            channel=canal_de_lancement(channel),
            proxy=sessions.options_proxy(proxy),
        )
        lancement.marquer("lancement")
        try:
            return await _lire_dans_le_contexte(
                liste,
                contexte=contexte,
                workers=workers,
                libres=list(getattr(contexte, "pages", ())),  # l'onglet du profil, qui n'a rien lu
                proxy=proxy,
                delai_defi_s=delai_defi_s,
                rendu=rendu,
                sensibilite_defi=sensibilite_defi,
                selecteur_attendu=selecteur_attendu,
                texte_attendu=texte_attendu,
                reseau_au_repos=reseau_au_repos,
                delai_attente_s=delai_attente_s,
                delai_pose_s=delai_pose_s,
            )
        finally:
            await _fermer_async(contexte, lancement)


def _lire_pages_en_session(
    nom: str,
    liste: Sequence[str],
    *,
    demarrer=None,
    workers: int = TRAVAUX_DEFAUT,
    proxy: str | None = None,
    channel: str | None = "chrome",
    delai_defi_s: int = DELAI_DEFI_S_DEFAUT,
    rendu: bool = False,
    sensibilite_defi: str = SENSIBILITE_DEFI_DEFAUT,
    selecteur_attendu: str | None = None,
    texte_attendu: str | None = None,
    reseau_au_repos: bool = False,
    delai_attente_s: float = DELAI_ATTENTE_S_DEFAUT,
    delai_pose_s: float = DELAI_POSE_S_DEFAUT,
) -> list[Reponse | Exception]:
    """`lire_pages` sur le profil persistant de la session `nom` — les refus d'abord, puis le verrou.

    Les refus de `lire_page_detail(session=…)` sont dits ici, avec la même fonction
    (`_verifier_la_session`) : session inconnue, proxy différent de celui noté, autre site — le verrou
    n'est pas pris, aucun Chrome n'est lancé pour rien. Ensuite le verrou du profil est pris UNE fois
    pour tout le lot et rendu à la fin, même si une lecture lève (`finally`) ; un autre processus qui le
    tient est refusé (`SessionRefusee`), comme une page. Une session ouverte dans ce processus tient,
    elle, ce verrou : elle est refusée avec sa porte de sortie (`fermer_session` — le profil garde le
    login), parce que son Chrome est celui de l'API synchrone, qu'un lot asynchrone ne peut pas tenir ;
    le Chrome du lot est ouvert sur le même profil, avec les mêmes cookies.

    `demarrer` : la fabrique de Playwright, pour que les tests tiennent un faux moteur —
    `lire_pages` passe la vraie. `workers` : les lectures de front (au moins 1), déjà validé par
    `lire_pages` (un faux lot le valide ici par `_lire_dans_le_contexte`).
    """
    dossier, notes = _verifier_la_session(nom, liste, proxy)
    if sessions.session_ouverte(nom) is not None:
        raise sessions.SessionRefusee(
            f"session {nom!r} ouverte dans ce processus : le lot ouvre son propre Chrome sur le profil —"
            " la fermer d'abord avec fermer_session (son profil garde le login)"
        )
    if demarrer is None:
        from patchright.async_api import async_playwright

        demarrer = async_playwright
    verrou = sessions.prendre_verrou(dossier)
    try:
        return asyncio.run(
            _lire_en_lot_en_session(
                liste,
                demarrer=demarrer,
                profil=dossier / "chrome",
                workers=workers,
                proxy=notes.get("proxy"),
                channel=channel,
                delai_defi_s=delai_defi_s,
                rendu=rendu,
                sensibilite_defi=sensibilite_defi,
                selecteur_attendu=selecteur_attendu,
                texte_attendu=texte_attendu,
                reseau_au_repos=reseau_au_repos,
                delai_attente_s=delai_attente_s,
                delai_pose_s=delai_pose_s,
            )
        )
    finally:
        sessions.liberer_verrou(verrou)


def lire_pages(
    urls: Iterable[str],
    *,
    workers: int = TRAVAUX_DEFAUT,
    proxy: str | None = None,
    channel: str | None = "chrome",
    delai_defi_s: int = DELAI_DEFI_S_DEFAUT,
    rendu: bool = False,
    session: str | None = None,
    sensibilite_defi: str = SENSIBILITE_DEFI_DEFAUT,
    selecteur_attendu: str | None = None,
    texte_attendu: str | None = None,
    reseau_au_repos: bool = False,
    delai_attente_s: float = DELAI_ATTENTE_S_DEFAUT,
    delai_pose_s: float = DELAI_POSE_S_DEFAUT,
) -> list[Reponse | Exception]:
    """Lit N adresses dans UN Chrome (une fenêtre, un onglet par adresse) et rend N résultats.

    Le même geste que `lire_page_detail`, une page à la fois en apparence : une seule fenêtre est lancée, un
    onglet par adresse, et `workers` lectures sont menées de front (défaut 4). Le coût d'une page n'est plus
    celui d'un lancement de navigateur : mesuré le 13/12 sur le serveur local des sondes, 3 pages en 1670 ms
    au lieu de 1360-1670 ms la page seule (557 ms la page, et 251 ms la page à `workers=8` sur 8 pages) ;
    153 annonces ≈ 38 s à `workers=8` au lieu de 238 s un Chrome par page. Le défaut reste 4 : le changement
    4 → 8 du 15/12/2026 (protocole v6, faux site) est annulé le 17/12/2026 par la mesure sur le réseau réel
    (Vinted, protocole v8, `docs/essais/regime-rapide-v8-2026-12-17.md`) : verdict « annulé ». Mais ce
    verdict reposait sur un faux négatif de la façade : la vérification Cloudflare de la rafale initiale
    passe seule en ~3 s et pose `cf_clearance` ; l'en-tête `cf-mitigated: challenge` de la première réponse,
    gardé à chaque tour, la disait « non passée » après 30 s (`docs/essais/banc-api-vinted-defi-2026-12-17.md`).
    La façade suit maintenant le document courant (`_suivre_le_document` : la `Reponse` est celle de la page
    relue) ; le plafond 2 a été mesuré avec le protocole v9 (`docs/ia/objectifs-et-metriques-v9.md`), le
    Chrome neuf, sans profil persistant ni échauffement : verdict « non démontré »
    (`docs/essais/regime-rapide-v9-2026-12-17.md` — écart de vitesse −0,13 fiches/s [−0,45 ; +0,21], 429
    +18,75 points [−2,08 ; +45,83]), le défaut reste donc 4. `workers` se règle (au moins 1) : il
    borne les onglets ouverts à la fois, et c'est la mémoire de la machine qui le conseille, pas une valeur
    cachée.

    Un résultat par adresse, dans l'ordre de `urls` : la `Reponse` de cette adresse, ou l'exception qui l'a
    empêchée (`DefiNonPasse`, `AttenteDepassee`, panne réseau) — une adresse en échec n'emporte pas les
    autres, et l'appelant voit laquelle a échoué et pourquoi. Les options sont celles de `lire_page_detail`,
    appliquées à chaque adresse. Les onglets, le contexte et la fenêtre sont fermés à la fin, même si une
    lecture lève ; une liste vide ne lance aucun Chrome.

    `session` : le lot se lit sur le profil persistant de cette session (`ouvrir_session`) — UN Chrome sur son
    profil, un onglet par adresse, `workers` lectures de front, verrou du profil pris une fois pour tout le
    lot et rendu à la fin (même si une lecture lève). C'est le lot d'un login fait à la main : une page de
    compte se lit à la vitesse d'une page ordinaire, avec les mêmes cookies, sans rouvrir Chrome par adresse.
    Les refus sont ceux de `lire_page_detail(session=…)` — session inconnue, proxy différent de celui noté à
    l'ouverture, autre site, profil tenu par un autre processus — dits avant tout Chrome, et une session
    déjà ouverte dans ce processus (`ouvrir_session`) est refusée : son Chrome relève de l'API synchrone, que
    le lot ne peut pas tenir, et la fermer (`fermer_session`) laisse le login au profil. Le `proxy` de
    l'appelant n'est qu'une vérification quand `session` est donné : celui de la session est celui du
    lancement.

    `lire_pages` est synchrone, comme les projets qui l'appellent (le moteur interne est asynchrone pour
    tenir plusieurs onglets) : il ne s'appelle pas depuis une boucle `asyncio` déjà lancée (l'appelant y
    passe par `asyncio.to_thread`). `channel` : celui de `lire_page_detail` — `chrome` (défaut) retombe sur
    le Chromium de Patchright sous Linux sans Google Chrome, `None` lance le Chromium embarqué (voir
    `canal_de_lancement`) : le lot ne s'arrête plus faute de Google Chrome là où le moteur tourne.
    """
    liste = list(urls)
    travaux = _travaux(workers)
    if not liste:
        return []
    if session is not None:
        return _lire_pages_en_session(
            session,
            liste,
            workers=travaux,
            proxy=proxy,
            channel=channel,
            delai_defi_s=delai_defi_s,
            rendu=rendu,
            sensibilite_defi=sensibilite_defi,
            selecteur_attendu=selecteur_attendu,
            texte_attendu=texte_attendu,
            reseau_au_repos=reseau_au_repos,
            delai_attente_s=delai_attente_s,
            delai_pose_s=delai_pose_s,
        )
    from patchright.async_api import async_playwright

    return asyncio.run(
        _lire_en_lot(
            liste,
            demarrer=async_playwright,
            workers=travaux,
            proxy=proxy,
            channel=channel,
            delai_defi_s=delai_defi_s,
            rendu=rendu,
            sensibilite_defi=sensibilite_defi,
            selecteur_attendu=selecteur_attendu,
            texte_attendu=texte_attendu,
            reseau_au_repos=reseau_au_repos,
            delai_attente_s=delai_attente_s,
            delai_pose_s=delai_pose_s,
        )
    )


__all__ = [
    "ATTENTES_REGLEES",
    "AttenteDepassee",
    "DefiNonPasse",
    "DELAI_ATTENTE_S_DEFAUT",
    "DELAI_DEFI_S_DEFAUT",
    "DELAI_POSE_S_DEFAUT",
    "Entree",
    "Fichier",
    "ProxyInjoignable",
    "QUIETTE_MS",
    "Resultat",
    "SENSIBILITES_DEFI",
    "SEUIL_ETAPE_S",
    "SEUIL_LECTURE_S",
    "TRAVAUX_DEFAUT",
    "LectureRobots",
    "LecteurRobots",
    "Reponse",
    "canal_de_lancement",
    "decompresser",
    "est_installe",
    "fermer_session",
    "lire_page",
    "lire_page_detail",
    "lire_pages",
    "lire_sitemap",
    "outputs",
    "ouvrir_session",
    "racine",
    "racine_d_etat",
    "seuils",
]
