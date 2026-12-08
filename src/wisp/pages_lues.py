"""Les pages que le Chrome d'une commande a lues, et la lecture des fiches derrière un défi.

Quand le site répond à la recherche par un défi, un seul Chrome le passe et lit la liste. Les fiches se lisent par ce
même Chrome (mêmes cookies, même contexte) : jamais un Chrome neuf par fiche. Ce module tient trois choses :

- `PagesLues` : la mémoire des pages lues avec succès par ce Chrome. Une page lue pendant l'essai n'est pas rouverte
  par la fabrique de la recette ni par la récolte de l'échantillon (`--essai`) : un défi de moins, une requête de moins.
- `LecteurDeFiches` : la lecture d'une fiche par ce Chrome, avec une pause entre deux fiches ouvertes. La pause est
  tirée entre les deux premières valeurs du délai du rythme prudent (`rythme.PRUDENT`), même si la commande est en
  rythme rapide : derrière un défi, ouvrir six fiches à la suite se voit.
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

from .parcours import Reponse
from .rythme import PRUDENT

NOM = "navigateur"
# Les deux premières valeurs du délai prudent (minimum, médiane) : la pause entre deux fiches, en secondes.
PAUSE_ENTRE_FICHES_S: tuple[float, float] = (PRUDENT.delai_s[0], PRUDENT.delai_s[1])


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
    Avant chaque fiche ouverte après la première, une pause tirée entre `PAUSE_ENTRE_FICHES_S` ; `avec_pause` faux
    (hôte local, rejeu hors ligne : rien à ménager) n'attend jamais. `pauses` : les attentes faites, en secondes."""

    def __init__(
        self,
        lire: Callable[[str], Reponse],
        pages: PagesLues,
        *,
        avec_pause: bool,
        dormir: Callable[[float], Any] = time.sleep,
        tirer: Callable[[float, float], float] = random.uniform,
    ) -> None:
        self._lire = lire
        self._pages = pages
        self._avec_pause = avec_pause
        self._dormir = dormir
        self._tirer = tirer
        self._ouvertes = 0
        # Ce que le site a répondu à une fiche qui n'a pas été lue avec succès (erreur ou réponse refusée) : rendu tel
        # quel si on la redemande, jamais rouvert (la fabrique relit les fiches que l'essai a lues).
        self._autres: dict[str, Reponse | BaseException] = {}
        self.pauses: list[float] = []

    def __call__(self, adresse: str) -> Reponse:
        deja = self._pages.donner(adresse)
        if deja is not None:
            return deja
        if adresse in self._autres:
            issue = self._autres[adresse]
            if isinstance(issue, BaseException):
                raise issue
            return issue
        if self._avec_pause and self._ouvertes:
            pause = self._tirer(*PAUSE_ENTRE_FICHES_S)
            self.pauses.append(pause)
            self._dormir(pause)
        self._ouvertes += 1  # une fiche demandée au site compte, même sans réponse : la suivante attend
        try:
            reponse = self._lire(adresse)
        except Exception as erreur:  # noqa: BLE001 — l'issue est gardée puis rendue telle quelle
            self._autres[adresse] = erreur
            raise
        self._pages.noter(adresse, reponse)
        if adresse not in self._pages.adresses():
            self._autres[adresse] = reponse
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
