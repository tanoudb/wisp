"""Métriques de prédiction, de dérive et d'oubli, en code pur (aucune dépendance numérique).

Définitions et seuils : `docs/ia/objectifs-et-metriques.md` (écrits avant toute mesure).
"""

from __future__ import annotations

import bisect
import math
import random
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass

from ..memoire.schema import ISSUES

BORNE_PROBA = 1e-6
EPSILON_PSI = 1e-4
# Seuils de dérive du PSI : < 0,1 stable ; 0,1 à 0,25 à surveiller ; > 0,25 dérive.
PSI_STABLE = 0.1
PSI_DERIVE = 0.25


def _controler(probas: Sequence[Mapping[str, float]], issues: Sequence[str]) -> None:
    if len(probas) != len(issues):
        raise ValueError("autant de distributions que d'issues")
    if not issues:
        raise ValueError("aucune issue à évaluer")


def perte_log(probas: Sequence[Mapping[str, float]], issues: Sequence[str]) -> float:
    """Moyenne de −ln p(issue observée), la probabilité bornée à [1e-6, 1 − 1e-6]."""
    _controler(probas, issues)
    total = 0.0
    for distribution, issue in zip(probas, issues, strict=True):
        p = min(max(float(distribution.get(issue, 0.0)), BORNE_PROBA), 1 - BORNE_PROBA)
        total -= math.log(p)
    return total / len(issues)


def brier(probas: Sequence[Mapping[str, float]], issues: Sequence[str]) -> float:
    """Score de Brier multiclasse : moyenne de la somme, sur les issues de `ISSUES`, de (p − observé)²."""
    _controler(probas, issues)
    total = 0.0
    for distribution, issue in zip(probas, issues, strict=True):
        total += sum((float(distribution.get(k, 0.0)) - (1.0 if k == issue else 0.0)) ** 2 for k in ISSUES)
    return total / len(issues)


@dataclass(frozen=True)
class Calibration:
    """`ece` : écart de calibration attendu ; `points` : (proba moyenne, fréquence observée, effectif) par tranche."""

    ece: float
    points: list[tuple[float, float, int]]


def calibration(
    probas: Sequence[Mapping[str, float]], issues: Sequence[str], issue: str, tranches: int = 10
) -> Calibration:
    """Calibration de la probabilité annoncée pour `issue`, en `tranches` tranches égales de [0, 1]."""
    _controler(probas, issues)
    sommes = [0.0] * tranches
    vues = [0] * tranches
    effectifs = [0] * tranches
    for distribution, observee in zip(probas, issues, strict=True):
        p = min(max(float(distribution.get(issue, 0.0)), 0.0), 1.0)
        rang = min(int(p * tranches), tranches - 1)
        sommes[rang] += p
        vues[rang] += 1 if observee == issue else 0
        effectifs[rang] += 1
    total = len(issues)
    points: list[tuple[float, float, int]] = []
    ece = 0.0
    for rang in range(tranches):
        n = effectifs[rang]
        if n == 0:
            continue
        moyenne, frequence = sommes[rang] / n, vues[rang] / n
        points.append((moyenne, frequence, n))
        ece += n / total * abs(moyenne - frequence)
    return Calibration(ece, points)


def psi(reference: Sequence[float], courant: Sequence[float], tranches: int = 10) -> float:
    """Indice de stabilité de population : tranches par quantiles de la référence, 1e-4 dans les cases vides."""
    if not reference or not courant:
        raise ValueError("deux échantillons non vides attendus")
    tri = sorted(float(v) for v in reference)
    n = len(tri)
    bornes = sorted({tri[min(n - 1, (k * n) // tranches)] for k in range(1, tranches)})

    def parts(valeurs: Sequence[float]) -> list[float]:
        comptes = [0] * (len(bornes) + 1)
        for v in valeurs:
            comptes[bisect.bisect_right(bornes, float(v))] += 1
        return [max(c / len(valeurs), EPSILON_PSI) for c in comptes]

    ref, cour = parts(tri), parts(courant)
    return sum((c - r) * math.log(c / r) for r, c in zip(ref, cour, strict=True))


def niveau_psi(valeur: float) -> str:
    """`stable`, `a_surveiller` ou `derive` selon les seuils écrits d'avance."""
    if valeur < PSI_STABLE:
        return "stable"
    return "a_surveiller" if valeur <= PSI_DERIVE else "derive"


def wilson(succes: int, total: int, z: float = 1.96) -> tuple[float, float]:
    """Intervalle de Wilson d'une proportion ; (0, 1) sans observation."""
    if total <= 0:
        return 0.0, 1.0
    p = succes / total
    z2 = z * z
    centre = (p + z2 / (2 * total)) / (1 + z2 / total)
    demi = z * math.sqrt(p * (1 - p) / total + z2 / (4 * total * total)) / (1 + z2 / total)
    return max(0.0, centre - demi), min(1.0, centre + demi)


def bootstrap_blocs(
    blocs: Mapping[str, object],
    statistique: Callable[[Sequence[object]], float],
    *,
    tirages: int = 2000,
    graine: int | str = 20261203,
) -> tuple[float, float]:
    """Intervalle à 95 % d'une statistique de blocs rééchantillonnés avec remise. Un bloc = **un hôte** avec toutes ses
    graines et tous ses jours : les mesures d'un même hôte ne sont jamais des réplications indépendantes."""
    noms = sorted(blocs)
    if not noms:
        return 0.0, 0.0
    rng = random.Random(f"blocs:{graine}")
    valeurs = sorted(statistique([blocs[rng.choice(noms)] for _ in noms]) for _ in range(tirages))
    return valeurs[int(0.025 * tirages)], valeurs[min(int(0.975 * tirages), tirages - 1)]


def oubli(avant: float, apres: float, plus_haut_est_mieux: bool) -> float:
    """La dégradation d'une métrique sur un même jeu d'évaluation ancien après un nouvel entraînement (≥ 0)."""
    degradation = (avant - apres) if plus_haut_est_mieux else (apres - avant)
    return max(0.0, degradation)
