"""Option `lecture_humaine` (sans navigateur) : tracé de souris courbe et plan du séjour dans une page."""

from __future__ import annotations

import math
import random
import statistics
from collections import Counter

import pytest

from wisp.comportement import souris
from wisp.sejour import GESTES_MIN, duree_du_sejour, plan_du_sejour


def _rectitude(pts) -> float:
    chemin = sum(math.hypot(b.x - a.x, b.y - a.y) for a, b in zip(pts, pts[1:], strict=False))
    return math.hypot(pts[-1].x - pts[0].x, pts[-1].y - pts[0].y) / chemin


def _angles(pts) -> list[float]:
    return [math.atan2(b.y - a.y, b.x - a.x) for a, b in zip(pts, pts[1:], strict=False)]


def _entropie(valeurs: list[float], cases: int = 16) -> float:
    c = Counter(int(((v + math.pi) / (2 * math.pi)) * cases) % cases for v in valeurs)
    n = len(valeurs)
    return -sum(k / n * math.log2(k / n) for k in c.values())


def _droit(x0, y0, x1, y1, pas=8):
    """Le repli `mouse.move(x, y, steps=8)` : interpolation linéaire."""
    return [souris.PointSouris(x0 + (x1 - x0) * i / pas, y0 + (y1 - y0) * i / pas, 0.0) for i in range(pas + 1)]


def test_le_repli_droit_a_une_rectitude_de_1_et_une_entropie_d_angle_nulle():
    pts = _droit(100, 100, 700, 400)
    assert _rectitude(pts) > 0.999999
    assert _entropie(_angles(pts)) < 0.01


def test_la_trajectoire_courbe_n_est_jamais_une_ligne_droite():
    random.seed(1234)
    rectitudes, entropies = [], []
    for _ in range(300):
        x0, y0 = random.uniform(50, 900), random.uniform(50, 600)
        x1, y1 = random.uniform(50, 900), random.uniform(50, 600)
        if math.hypot(x1 - x0, y1 - y0) < 150:
            continue
        pts = souris.trajectoire(x0, y0, x1, y1)
        rectitudes.append(_rectitude(pts))
        entropies.append(_entropie(_angles(pts)))
    assert len(rectitudes) > 200
    assert max(rectitudes) < 0.999  # aucun tracé n'est une droite parfaite
    assert statistics.median(rectitudes) < 0.98  # et la plupart sont nettement courbes
    assert statistics.median(entropies) > 0.8  # angles dispersés, pas un seul cap


def test_les_segments_de_la_trajectoire_ne_sont_pas_alignes():
    random.seed(7)
    pts = souris.trajectoire(100, 100, 800, 500)
    angles = _angles(pts)
    ecarts = [abs(b - a) for a, b in zip(angles, angles[1:], strict=False)]
    assert sum(e > 0.01 for e in ecarts) >= len(ecarts) * 0.8


def test_le_sejour_donne_des_durees_dispersees():
    alea = random.Random(42)
    durees = [duree_du_sejour(alea) for _ in range(400)]
    assert 4.0 <= min(durees) and max(durees) <= 40.0
    assert statistics.pstdev(durees) / statistics.mean(durees) > 0.4  # loin d'une pause uniforme
    assert 0.3 < sum(d > 10 for d in durees) / len(durees) < 0.7  # une bonne part dépasse les 10 s du bilan


def test_le_sejour_contient_des_gestes_dans_la_page_dans_un_ordre_varie():
    ordres = set()
    for graine in range(60):
        plan = plan_du_sejour(random.Random(graine), duree_s=25.0)
        gestes = [e.genre for e in plan if e.genre != "pause"]
        assert len(gestes) >= GESTES_MIN
        assert gestes.count("souris") >= 3
        assert any(e.genre == "defiler" and e.dx > 0 for e in plan)
        assert plan[0].genre == "pause"  # on lit avant de bouger
        assert sum(e.duree_s for e in plan if e.genre == "pause") == pytest.approx(25.0)
        ordres.add(tuple(gestes))
    assert len(ordres) > 30  # l'ordre change d'une page à l'autre


def test_les_pauses_d_un_sejour_sont_dispersees_et_les_gestes_repartis():
    plan = plan_du_sejour(random.Random(5), duree_s=20.0)
    pauses = [e.duree_s for e in plan if e.genre == "pause"]
    assert statistics.pstdev(pauses) / statistics.mean(pauses) > 0.3
    # le dernier geste n'est pas collé au début : plus de la moitié du temps s'écoule avant lui
    avant_dernier = sum(e.duree_s for e in plan[: max(i for i, e in enumerate(plan) if e.genre != "pause")])
    assert avant_dernier > 10.0
