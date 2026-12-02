"""Le juge : évalue un prédicteur sur des épisodes qu'il n'a jamais vus, avec les métriques écrites d'avance.

Indépendant du prédicteur (spec § 5) : il ne lit que les épisodes d'évaluation et les probabilités rendues ; il refuse
toute évaluation sur un épisode vu à l'entraînement. Les tentatives interrompues (`issue` nulle) ne sont pas jugées.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Protocol

from ..memoire.schema import ISSUES, Episode
from .metriques import brier, calibration, oubli, perte_log


class Predicteur(Protocol):
    ids_entrainement: frozenset[str]

    def predire(self, episode: Episode) -> Mapping[str, float]: ...


@dataclass
class RapportJuge:
    perte_log: float
    brier: float
    ece_par_issue: dict[str, float]
    effectif: int
    hotes: list[str]
    # Avec une référence (le même jeu d'évaluation ancien, jugé avant un nouvel entraînement) : la dégradation.
    oubli: float | None = None
    oubli_detecte: bool = False
    notes: list[str] = field(default_factory=list)

    def en_dict(self) -> dict:
        return {
            "perte_log": self.perte_log,
            "brier": self.brier,
            "ece_par_issue": dict(self.ece_par_issue),
            "effectif": self.effectif,
            "hotes": list(self.hotes),
            "oubli": self.oubli,
            "oubli_detecte": self.oubli_detecte,
            "notes": list(self.notes),
        }


def evaluer(
    predicteur: Predicteur, episodes_eval: Sequence[Episode], reference: RapportJuge | None = None
) -> RapportJuge:
    """Le rapport du juge. `reference` : le rapport du même jeu d'évaluation avant un nouvel entraînement (oubli)."""
    vus = getattr(predicteur, "ids_entrainement", frozenset())
    communs = [e.id for e in episodes_eval if e.id in vus]
    if communs:
        raise ValueError(f"{len(communs)} épisode(s) d'évaluation vus à l'entraînement : jugement refusé")
    jugeables = [e for e in episodes_eval if e.issue is not None]
    if not jugeables:
        raise ValueError("aucun épisode jugeable (issue connue) dans le jeu d'évaluation")
    probas = [dict(predicteur.predire(e)) for e in jugeables]
    issues = [e.issue for e in jugeables]
    rapport = RapportJuge(
        perte_log=perte_log(probas, issues),  # type: ignore[arg-type]
        brier=brier(probas, issues),  # type: ignore[arg-type]
        ece_par_issue={k: calibration(probas, issues, k).ece for k in ISSUES},  # type: ignore[arg-type]
        effectif=len(jugeables),
        hotes=sorted({e.hote for e in jugeables}),
    )
    if reference is not None:
        rapport.oubli = oubli(reference.perte_log, rapport.perte_log, plus_haut_est_mieux=False)
        rapport.oubli_detecte = rapport.oubli > 0
        if rapport.oubli_detecte:
            rapport.notes.append(
                f"oubli : la perte logarithmique sur le jeu ancien passe de {reference.perte_log:.4f} à "
                f"{rapport.perte_log:.4f} (+{rapport.oubli:.4f})"
            )
    return rapport
