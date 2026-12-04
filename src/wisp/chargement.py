"""Le chargement par lots d'une page rendue : défilement infini et bouton « voir plus ».

`charger_la_suite(page, regle, element)` fait défiler la page (ou clique le bouton) jusqu'à ce qu'aucun élément nouveau
n'arrive, borné en lots (`lots_max`) et en temps (`secondes_max`). Elle ne sait rien de Chrome : `page` est un
`PageChargeable` (le vrai est `moteur.DriverWisp`, un faux sert aux tests). Rien n'est deviné : la fin est constatée
(le compte des éléments ne bouge plus après deux gestes de suite, ou le bouton a disparu), jamais supposée.

Ce que ça ne fait pas : contourner un défi (la page qui en devient un arrête la lecture, comme toujours), ni lire une
liste qui se vide en défilant (les éléments retirés de la page, « virtualisés », ne sont plus comptés : limite dite
dans `docs/recettes.md`).
"""

from __future__ import annotations

import random
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from .recettes import Chargement

PAS_SONDE_S = 0.25  # intervalle entre deux comptes pendant qu'un lot arrive
ATTENTE_LOT_S = (
    6.0  # un lot qui n'est pas arrivé après ce délai est considéré absent (au geste suivant, un autre essai)
)
ESSAIS_SANS_NOUVEAU = 2  # gestes de suite sans élément nouveau : la liste est finie
PAUSE_ENTRE_LOTS_S = (0.4, 1.2)  # la pause d'un lecteur entre deux lots (tirage uniforme)


class PageChargeable(Protocol):
    def compter(self, selecteur: str) -> int: ...

    def defiler_vers_le_bas(self) -> None: ...

    def cliquer(self, selecteur: str) -> bool:
        """Clique le bouton ; `False` s'il n'y en a plus (absent, invisible ou désactivé)."""
        ...

    def attendre(self, secondes: float) -> None: ...


@dataclass(frozen=True)
class Bilan:
    lots: int  # lots de plus que celui de l'ouverture
    avant: int  # éléments à l'ouverture
    elements: int  # éléments à la fin
    raison: str  # pourquoi le chargement s'est arrêté
    secondes: float

    def decrire(self) -> str:
        return f"{self.lots} lot(s) de plus, {self.avant} → {self.elements} éléments, arrêt : {self.raison}"


def charger_la_suite(
    page: PageChargeable,
    regle: Chargement,
    element: str,
    *,
    horloge: Callable[[], float] = time.monotonic,
) -> Bilan:
    """Joue le chargement demandé sur la page rendue ; rend ce qui s'est passé (jamais d'exception de la boucle)."""
    debut = horloge()
    initial = page.compter(element)
    courant, lots, sans_nouveau = initial, 0, 0

    def fini(raison: str) -> Bilan:
        return Bilan(lots, initial, courant, raison, horloge() - debut)

    while True:
        if lots >= regle.lots_max:
            return fini(f"lots_max atteint ({regle.lots_max})")
        if horloge() - debut >= regle.secondes_max:
            return fini(f"secondes_max atteintes ({regle.secondes_max})")
        if regle.cliquer is not None:
            if not page.cliquer(regle.cliquer):
                return fini("le bouton n'est plus là")
        else:
            page.defiler_vers_le_bas()
        nouveau = _attendre_un_lot(page, element, courant, horloge, debut, regle.secondes_max)
        if nouveau <= courant:
            sans_nouveau += 1
            if sans_nouveau >= ESSAIS_SANS_NOUVEAU:
                return fini("plus d'élément nouveau")
            continue
        sans_nouveau = 0
        lots += 1
        courant = nouveau
        page.attendre(random.uniform(*PAUSE_ENTRE_LOTS_S))


def _attendre_un_lot(
    page: PageChargeable, element: str, courant: int, horloge: Callable[[], float], debut: float, secondes_max: int
) -> int:
    """Le compte d'éléments dès qu'il dépasse `courant`, sinon après `ATTENTE_LOT_S` (ou la borne de temps)."""
    attendu = 0.0
    compte = page.compter(element)
    while compte <= courant and attendu < ATTENTE_LOT_S and horloge() - debut < secondes_max:
        page.attendre(PAS_SONDE_S)
        attendu += PAS_SONDE_S
        compte = page.compter(element)
    return compte
