"""L'ordre de résolution d'un défi : clic natif → solveur optionnel → pause humaine → arrêt propre.

Fonction pure, sans navigateur ni réseau : le moteur (`DriverWisp`) la consulte quand son clic natif sur la
case d'un défi n'a pas suffi. Elle rend l'action suivante et son motif — le solveur n'est qu'une option
explicite de l'utilisateur, la pause humaine une autre, l'arrêt propre le dernier recours. Elle ne fait rien
elle-même : c'est le moteur qui agit.

C'est la source unique de l'ordre de la ligne dure (plan Wisp Ultimate § 6.2) : on ne délègue jamais la
résolution à un service tiers sans qu'une clé l'ait explicitement demandé, et on s'arrête proprement plutôt
que d'inventer un succès.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class Action(StrEnum):
    """La prochaine étape face à un défi que le clic natif n'a pas résolu."""

    SOLVEUR = "solveur"
    HUMAIN = "humain"
    ARRET = "arret"


@dataclass(frozen=True)
class Decision:
    """L'action à tenter et son motif lisible (à tracer dans le journal / `resume.json`)."""

    action: Action
    motif: str


def prochaine_action(*, solveur_present: bool, humain_disponible: bool) -> Decision:
    """La prochaine action après que le clic natif n'a pas résolu le défi.

    L'ordre est figé : d'abord le solveur (si l'utilisateur en a fourni un, avec clé), puis la pause pour une
    personne (si une fenêtre est visible), enfin l'arrêt propre.
    """
    if solveur_present:
        return Decision(Action.SOLVEUR, "un solveur optionnel est fourni (clé de l'utilisateur)")
    if humain_disponible:
        return Decision(Action.HUMAIN, "une personne peut résoudre le défi (fenêtre visible)")
    return Decision(Action.ARRET, "aucun solveur ni personne : arrêt propre")
