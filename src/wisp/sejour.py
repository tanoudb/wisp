"""Séjour humain DANS une page (option `lecture_humaine`, désactivée par défaut).

Pourquoi : le tag DataDome mesure le comportement dans la page et n'envoie son bilan qu'une fois par page, 10 s après
le premier événement ou à la sortie (`pagehide`). Un moteur qui quitte la page en 3 s avec deux gestes envoie un bilan
presque vide. Ce module ne touche à aucun navigateur : il décide seulement du PLAN du séjour (une liste d'étapes :
mouvement de souris, défilement, pause), que `moteur.DriverWisp._sejour_humain` exécute avec le tracé courbe de
`comportement/souris.py` et les gestes de `comportement/defilement.py`.

- la durée du séjour est log-normale (`lecture.duree_a_quantile`, même loi que la lecture entre pages), tirée à un
  quantile aléatoire : dispersée d'une page à l'autre ;
- les gestes sont répartis sur toute la durée (jamais tous au début) et l'ordre est tiré au hasard, avec au moins
  un défilement vers le bas et trois mouvements de souris ; un défilement arrière (relecture, retour vers le haut de
  la liste) a lieu de temps en temps. Le retour à la LISTE (navigation) reste décidé par `lecture.PlanDeLecture`.
"""

from __future__ import annotations

from collections.abc import MutableSequence
from dataclasses import dataclass
from typing import Any, Literal, Protocol

from .lecture import duree_a_quantile

# (minimum, médiane, maximum) en secondes : médiane 11 s, donc la moitié des séjours dépasse les 10 s du bilan DataDome.
DUREE_SEJOUR_S: tuple[float, float, float] = (4.0, 11.0, 40.0)
GESTES_MIN = 4

Genre = Literal["souris", "defiler", "pause"]


class Alea(Protocol):
    """Un tirage aléatoire : une instance de `random.Random`, ou le module `random` (son état global)."""

    def random(self) -> float: ...

    def uniform(self, a: float, b: float) -> float: ...

    def gauss(self, mu: float, sigma: float) -> float: ...

    def shuffle(self, x: MutableSequence[Any]) -> None: ...

    def lognormvariate(self, mu: float, sigma: float) -> float: ...


@dataclass(frozen=True)
class Etape:
    genre: Genre
    # souris : décalage (dx, dy) par rapport à la position courante, en pixels ; defiler : distance signée (px,
    # positive = vers le bas) dans `dx` ; pause : durée en secondes dans `duree_s`.
    dx: float = 0.0
    dy: float = 0.0
    duree_s: float = 0.0


def duree_du_sejour(alea: Alea) -> float:
    """Durée voulue du séjour sur une page, en secondes (log-normale bornée)."""
    q = min(max(alea.random(), 1e-9), 1 - 1e-9)
    return duree_a_quantile(DUREE_SEJOUR_S, q)


def plan_du_sejour(alea: Alea, duree_s: float | None = None) -> list[Etape]:
    """Étapes d'un séjour : des gestes dans un ordre varié, séparés de pauses dispersées dont la somme vaut environ la
    durée (le temps pris par les gestes eux-mêmes est retranché par l'exécuteur)."""
    duree = duree_du_sejour(alea) if duree_s is None else duree_s
    n_gestes = max(GESTES_MIN, min(14, round(duree / 2.2)))
    gestes: list[Etape] = [
        Etape("defiler", dx=alea.uniform(250, 700)),
        Etape("souris", dx=alea.gauss(0, 220), dy=alea.gauss(0, 140)),
        Etape("souris", dx=alea.gauss(0, 220), dy=alea.gauss(0, 140)),
        Etape("souris", dx=alea.gauss(0, 220), dy=alea.gauss(0, 140)),
    ]
    while len(gestes) < n_gestes:
        tirage = alea.random()
        if tirage < 0.55:
            gestes.append(Etape("souris", dx=alea.gauss(0, 260), dy=alea.gauss(0, 160)))
        elif tirage < 0.85:
            gestes.append(Etape("defiler", dx=alea.uniform(120, 600)))
        else:  # relecture : un défilement arrière
            gestes.append(Etape("defiler", dx=-alea.uniform(80, 400)))
    alea.shuffle(gestes)
    # pauses : poids log-normaux (un lecteur s'arrête plus ou moins longtemps), répartis sur la durée
    poids = [alea.lognormvariate(0, 0.7) for _ in range(n_gestes + 1)]
    total = sum(poids)
    etapes: list[Etape] = []
    for geste, p in zip([None, *gestes], poids, strict=True):
        etapes.append(Etape("pause", duree_s=duree * p / total))
        if geste is not None:
            etapes.append(geste)
    return etapes
