"""Les pages que le Chrome d'une commande a lues, et la lecture des fiches derrière un défi.

Quand le site répond à la recherche par un défi, un seul Chrome le passe et lit la liste. Les fiches se lisent par ce
même Chrome (mêmes cookies, même contexte) : jamais un Chrome neuf par fiche. Ce module tient trois choses :

- `PagesLues` : la mémoire des pages lues avec succès par ce Chrome. Une page lue pendant l'essai n'est pas rouverte
  par la fabrique de la recette ni par la récolte de l'échantillon (`--essai`) : un défi de moins, une requête de moins.
- `LecteurDeFiches` : la lecture d'une fiche par ce Chrome, selon un plan de lecture humaine (`lecture.PlanDeLecture`) :
  chaque fiche a sa durée, tirée d'une loi dispersée dont les bornes sont les deux premières valeurs du délai du rythme
  prudent (`rythme.PRUDENT`), même si la commande est en rythme rapide ; elle est lue vite ou en entier selon cette
  durée, et de temps en temps une fiche déjà lue est revue. Derrière un défi, ouvrir six fiches à intervalle égal se
  voit. Rien de tout cela hors ligne (hôte local, rejeu) : ni attente, ni relecture, ni tirage.
- `MoteurDePagesLues` : le moteur « navigateur » prêté à la récolte d'un `--essai`. Il rend les pages que l'essai a
  lues et ne demande rien au site : une adresse qu'il n'a pas lue n'a pas de réponse (statut `None`), jamais un faux
  contenu.

Aucune page n'est écrite ici (`--garder-pages` garde celles que le moteur du navigateur lit). Un défi sur une fiche se
passe par le passage existant du pilote ; une fiche qui reste un défi arrête la lecture (voir `plan.lire_les_fiches`).
"""

from __future__ import annotations

import random
import time
from collections.abc import Callable
from typing import Any

from .lecture import LectureHumaine, PlanDeLecture
from .parcours import Reponse
from .rythme import PRUDENT

NOM = "navigateur"
# Les deux premières valeurs du délai prudent (minimum, médiane) : la pause entre deux fiches, en secondes.
PAUSE_ENTRE_FICHES_S: tuple[float, float] = (PRUDENT.delai_s[0], PRUDENT.delai_s[1])
# Le plan des fiches : même échelle qu'avant (3 à 8 s par fiche), mais dispersée (loi log-normale de `lecture.py`,
# médiane 5 s) et lue vite sous `seuil_leger_s`. Un seul retour (la fiche revue) est permis par lecture.
LECTURE_DES_FICHES = LectureHumaine(duree_s=(PAUSE_ENTRE_FICHES_S[0], 5.0, PAUSE_ENTRE_FICHES_S[1]))
# Ce que l'interaction du pilote prend déjà de la durée d'une fiche (mesuré le 16/11, `lecture.py`) : légère, complète.
INTERACTION_LEGERE_S = 2.8
INTERACTION_COMPLETE_S = 7.2
REVUES_MAX = 1


def plan_des_fiches(graine: int | str) -> PlanDeLecture:
    """Le plan de lecture des fiches d'une commande. La graine (l'hôte de la liste) fixe les durées : deux lectures du
    même site font les mêmes attentes. Une chaîne est une graine stable (pas le `hash` de Python)."""
    return PlanDeLecture(LECTURE_DES_FICHES, random.Random(f"fiches:{graine}"))


class PagesLues:
    """La mémoire des pages que le Chrome de la commande a lues avec succès (2xx), dans l'ordre de lecture."""

    def __init__(self) -> None:
        self._pages: dict[str, Reponse] = {}

    def __len__(self) -> int:
        return len(self._pages)

    def adresses(self) -> list[str]:
        return list(self._pages)

    def donner(self, adresse: str) -> Reponse | None:
        return self._pages.get(adresse)

    def noter(self, adresse: str, reponse: Reponse) -> None:
        """Garde une réponse de succès ; une réponse d'erreur (refus, défi, absence) n'est jamais gardée."""
        if reponse.statut is not None and 200 <= reponse.statut < 300:
            self._pages.setdefault(adresse, reponse)

    def garder(self, lire: Callable[[str], Reponse]) -> Callable[[str], Reponse]:
        """La même lecture, mais une adresse déjà lue avec succès n'est pas redemandée au site."""

        def lue(adresse: str) -> Reponse:
            deja = self._pages.get(adresse)
            if deja is not None:
                return deja
            reponse = lire(adresse)
            self.noter(adresse, reponse)
            return reponse

        return lue


class LecteurDeFiches:
    """Lit une fiche avec le Chrome de la commande. Une fiche déjà lue n'est pas rouverte (et n'attend pas).

    Avec `avec_pause`, le plan de lecture (`plan`) règle chaque fiche ouverte : sa durée est tirée du plan ; la fiche
    est lue vite ou en entier selon cette durée (`lire_selon(adresse, legere)`, sinon `lire`) ; l'attente avant la fiche
    suivante est ce qui reste de la durée une fois l'interaction faite ; et, une fois par lecture au plus, le plan peut
    faire revoir une fiche déjà lue (une vraie requête, jamais rendue au lieu de la première réponse). Une relecture qui
    ne répond pas 2xx arrête tout : la fiche suivante n'est pas ouverte et rend ce refus. `avec_pause` faux (hôte
    local, rejeu hors ligne : rien à ménager) : aucune attente, aucune relecture, le plan n'est jamais consulté, la
    lecture est la simple. `pauses` : les attentes faites ; `revues` : les fiches revues."""

    def __init__(
        self,
        lire: Callable[[str], Reponse],
        pages: PagesLues,
        *,
        avec_pause: bool,
        dormir: Callable[[float], Any] = time.sleep,
        lire_selon: Callable[[str, bool], Reponse] | None = None,
        plan: PlanDeLecture | None = None,
        graine: int | str = 0,
    ) -> None:
        self._lire = lire
        self._lire_selon = lire_selon
        self._pages = pages
        self._avec_pause = avec_pause
        self._dormir = dormir
        self._plan = (plan if plan is not None else plan_des_fiches(graine)) if avec_pause else None
        self._ouvertes = 0
        self._reste = 0.0  # ce qu'il reste à attendre de la durée de la dernière fiche ouverte
        self._lues: list[str] = []  # les fiches lues avec succès, dans l'ordre
        self._refus_revu: Reponse | None = None
        # Ce que le site a répondu à une fiche qui n'a pas été lue avec succès (erreur ou réponse refusée) : rendu tel
        # quel si on la redemande, jamais rouvert (la fabrique relit les fiches que l'essai a lues).
        self._autres: dict[str, Reponse | BaseException] = {}
        self.pauses: list[float] = []
        self.revues: list[str] = []

    def _ouvrir(self, adresse: str, legere: bool | None) -> Reponse:
        if legere is None or self._lire_selon is None:
            return self._lire(adresse)
        return self._lire_selon(adresse, legere)

    def _revoir_peut_etre(self) -> None:
        """Le plan peut faire revoir une fiche déjà lue (jamais la dernière), une fois par lecture au plus.
        Le retour à la liste du plan n'a pas lieu ici : ce lecteur ne connaît que des fiches."""
        assert self._plan is not None
        if len(self.revues) >= REVUES_MAX:
            return
        if self._plan.action(self._ouvertes, None) != "revoir" or len(self._lues) < 2:
            return
        adresse = self._plan.feuille_a_revoir(self._lues)
        self.revues.append(adresse)
        try:
            reponse = self._ouvrir(adresse, True)
        except Exception:  # noqa: BLE001 — une relecture sans réponse n'ajoute rien : la lecture continue
            return
        if not (reponse.statut is not None and 200 <= reponse.statut < 300):
            self._refus_revu = reponse

    def __call__(self, adresse: str) -> Reponse:
        deja = self._pages.donner(adresse)
        if deja is not None:
            return deja
        if adresse in self._autres:
            issue = self._autres[adresse]
            if isinstance(issue, BaseException):
                raise issue
            return issue
        legere: bool | None = None
        duree = 0.0
        if self._plan is not None:
            if self._ouvertes:
                self.pauses.append(self._reste)
                self._dormir(self._reste)
                self._revoir_peut_etre()
                if self._refus_revu is not None:  # le site a refusé une fiche revue : aucune autre fiche n'est ouverte
                    self._autres[adresse] = self._refus_revu
                    return self._refus_revu
            duree = self._plan.duree_suivante()
            legere = self._plan.legere(duree)
        self._ouvertes += 1  # une fiche demandée au site compte, même sans réponse : la suivante attend
        if self._plan is not None:
            self._reste = max(0.0, duree - (INTERACTION_LEGERE_S if legere else INTERACTION_COMPLETE_S))
        try:
            reponse = self._ouvrir(adresse, legere)
        except Exception as erreur:  # noqa: BLE001 — l'issue est gardée puis rendue telle quelle
            self._autres[adresse] = erreur
            raise
        self._pages.noter(adresse, reponse)
        if adresse not in self._pages.adresses():
            self._autres[adresse] = reponse
        else:
            self._lues.append(adresse)
        return reponse


class MoteurDePagesLues:
    """Le moteur de la récolte d'un `--essai` quand Chrome a déjà lu la liste et les fiches : il rend ces pages et n'en
    demande aucune autre. `ouvrir` et `fermer` ne font rien (le Chrome est celui de la commande). `demandees` : les
    adresses que la récolte a voulues sans que l'essai les ait lues."""

    nom = NOM
    note_sa_memoire = False

    def __init__(self, pages: PagesLues) -> None:
        self._pages = pages
        self.demandees: list[str] = []

    def ouvrir(self) -> None:
        return None

    def fermer(self) -> None:
        return None

    def en_memoire(self, adresse: str, corps_post: Any = None, entetes: Any = None) -> bool:
        return corps_post is None and self._pages.donner(adresse) is not None

    def lire(self, adresse: str, *_reste: Any, **_options: Any) -> Reponse:
        lue = self._pages.donner(adresse)
        if lue is not None:
            return lue
        self.demandees.append(adresse)
        return Reponse(None, adresse, "", 0.0)

    def relire(self) -> Reponse | None:
        return None

    def description(self) -> dict[str, Any]:
        return {
            "nom": NOM,
            "pilote": "pages lues pendant l'essai",
            "pages": len(self._pages),
            "note": "aucune page rouverte : celles de l'essai, rien d'autre",
        }
