"""L'interface de décision : un modèle reçoit (point, contexte, actions permises) et rend une `Decision` ; le moteur ne
connaît que `Decideur`. Les gardes (`wisp.gardes`) fixent les actions permises avant et filtrent l'action après : aucun
modèle ne les lit ni ne les modifie.

`exploration_permise` est décidé par l'appelant, hors du modèle (`exploration.hote_d_experience`) : sans permission, un
décideur **exploite** (action déterministe, propension 1,0, aucun tirage) ; avec, il rend une distribution explicite
puis tire l'action dedans, si bien que la propension écrite est exactement la probabilité du tirage.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Protocol

from ..memoire.faits import Faits
from ..memoire.schema import CONTEXTE_DECISION, POINTS

ACTIONS_RYTHME = (1.0, 1.5, 2.0, 4.0)
ACTIONS_RETRAIT = ("garder", "retirer")

__all__ = ["ACTIONS_RETRAIT", "ACTIONS_RYTHME", "POINTS", "Decideur", "Decision", "decision_deterministe"]


@dataclass(frozen=True)
class Decision:
    point: str
    action: str | float
    possibles: tuple
    politique: str
    version_politique: str
    propension: float
    distribution: dict[str, float]  # clés : `str(action)`
    contexte: dict[str, float | str]  # le bloc explicite utilisé, sans vecteur

    def __post_init__(self) -> None:
        if self.point not in POINTS:
            raise ValueError(f"point de décision inconnu : {self.point!r}")
        inconnus = [k for k in self.contexte if k not in CONTEXTE_DECISION]
        if inconnus:
            raise ValueError(f"signaux hors liste dans le contexte de la décision : {inconnus}")


class Decideur(Protocol):
    nom: str
    version: str

    def decider(
        self,
        point: str,
        contexte: Mapping[str, float | str],
        possibles: Sequence,
        faits: Faits | None = None,
        *,
        exploration_permise: bool = False,
    ) -> Decision | None:
        """Une décision, ou None (le moteur applique alors ses règles fixes)."""
        ...


def decision_deterministe(
    point: str,
    action: str | float,
    possibles: Sequence,
    contexte: Mapping[str, float | str],
    *,
    politique: str,
    version_politique: str,
) -> Decision:
    """Une décision sans hasard : l'action a la probabilité 1, chaque autre action possible 0."""
    cles = [str(a) for a in possibles]
    return Decision(
        point=point,
        action=action,
        possibles=tuple(possibles),
        politique=politique,
        version_politique=version_politique,
        propension=1.0,
        distribution={c: 1.0 if c == str(action) else 0.0 for c in cles},
        contexte=dict(contexte),
    )
