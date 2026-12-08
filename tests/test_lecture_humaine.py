"""Le plan de lecture humaine (`lecture.py`) : source de durées injectable, modèle par défaut."""

from __future__ import annotations

import random

from wisp.lecture import LectureHumaine, PlanDeLecture


def test_une_source_de_durees_injectee_remplace_le_modele():
    """Plus tard, de vraies durées observées peuvent nourrir le plan : même interface, le modèle reste le défaut."""

    class Source:
        def __init__(self) -> None:
            self.valeurs = iter([1.0, 2.0, 3.0])

        def duree_suivante(self) -> float:
            return next(self.valeurs)

    plan = PlanDeLecture(LectureHumaine(), random.Random(1), source=Source())
    assert [plan.duree_suivante() for _ in range(3)] == [1.0, 2.0, 3.0]
    assert plan.legere(1.0) and not plan.legere(9.0)
    modele = PlanDeLecture(LectureHumaine(), random.Random(1))
    assert modele.duree_suivante() == PlanDeLecture(LectureHumaine(), random.Random(1)).duree_suivante()
