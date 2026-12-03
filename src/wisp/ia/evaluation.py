"""L'évaluation hors ligne en **flux** : chaque épisode est jugé avec le seul passé de son hôte dans le flux.

La mémoire initiale d'un hôte d'évaluation est vide : ses faits ne viennent que de son propre flux. Les témoins par hôte
suivent le même protocole (ils ne comptent que les épisodes **précédents** du même hôte) : comparer un bandit en flux à
un témoin entraîné sur tout l'avenir de l'hôte serait injuste pour le bandit, et inversement.
"""

from __future__ import annotations

import math
import random
from collections import Counter, defaultdict
from collections.abc import Callable, Mapping, Sequence
from typing import Any

from ..memoire.schema import ISSUES
from .jeux import EchantillonCran
from .metriques import BORNE_PROBA, brier, calibration, perte_log
from .temoins import _distribution

Predire = Callable[[EchantillonCran, list[EchantillonCran]], Mapping[str, float]]


class FrequenceGlobaleCran:
    """La fréquence de chaque issue sur les échantillons d'entraînement (le repli des témoins sans passé)."""

    nom = "frequence_globale"

    def __init__(self) -> None:
        self._comptes: Counter[str] = Counter()

    def entrainer(self, echantillons: Sequence[EchantillonCran]) -> None:
        self._comptes = Counter(e.issue for e in echantillons)

    def predire(self, e: EchantillonCran, passe: list[EchantillonCran]) -> dict[str, float]:
        return _distribution(self._comptes)


class FrequenceHoteEnLigne:
    """La fréquence des issues de **cet hôte** avant l'épisode jugé (Laplace α = 1) ; sans passé : la globale."""

    nom = "frequence_hote_en_ligne"

    def __init__(self, globale: FrequenceGlobaleCran) -> None:
        self._globale = globale

    def predire(self, e: EchantillonCran, passe: list[EchantillonCran]) -> dict[str, float]:
        if not passe:
            return self._globale.predire(e, passe)
        return _distribution(Counter(x.issue for x in passe))


class FrequenceHoteAction:
    """Comme `FrequenceHoteEnLigne`, mais par (hôte, cran tenté) : le meilleur témoin simple de la décision."""

    nom = "frequence_hote_action"

    def __init__(self, globale: FrequenceGlobaleCran) -> None:
        self._globale = globale

    def predire(self, e: EchantillonCran, passe: list[EchantillonCran]) -> dict[str, float]:
        memes = [x for x in passe if x.action == e.action]
        if not memes:
            return self._globale.predire(e, passe)
        return _distribution(Counter(x.issue for x in memes))


def predictions_en_ligne(
    predire: Predire, echantillons: Sequence[EchantillonCran]
) -> list[tuple[EchantillonCran, dict[str, float]]]:
    """Les prédictions dans l'ordre du temps : chacune ne voit que les échantillons précédents de son hôte."""
    passes: dict[str, list[EchantillonCran]] = defaultdict(list)
    sortie = []
    for e in sorted(echantillons, key=lambda x: (x.horodatage, x.id_episode)):
        sortie.append((e, dict(predire(e, list(passes[e.hote])))))
        passes[e.hote].append(e)
    return sortie


def perte_log_en_ligne(predire: Predire, echantillons: Sequence[EchantillonCran]) -> list[float]:
    """La perte logarithmique de chaque échantillon (ordre du temps), séquentielle : le passé de l'hôte seul."""
    pertes = []
    for e, p in predictions_en_ligne(predire, echantillons):
        pertes.append(-math.log(min(max(p.get(e.issue, 0.0), BORNE_PROBA), 1 - BORNE_PROBA)))
    return pertes


def pertes_par_hote(predire: Predire, echantillons: Sequence[EchantillonCran]) -> dict[str, list[float]]:
    """Les pertes logarithmiques en flux, regroupées par hôte (dans l'ordre du temps) : les blocs des bootstraps."""
    sortie: dict[str, list[float]] = defaultdict(list)
    for e, p in predictions_en_ligne(predire, echantillons):
        sortie[e.hote].append(-math.log(min(max(p.get(e.issue, 0.0), BORNE_PROBA), 1 - BORNE_PROBA)))
    return dict(sortie)


def _intervalle_par_hotes(par_hote: Mapping[str, tuple[float, int]], graine: int, tirages: int) -> tuple[float, float]:
    """Intervalle à 95 % de la moyenne (somme, effectif) par hôte : bootstrap **par blocs d'hôtes**."""
    hotes = sorted(par_hote)
    rng = random.Random(f"bootstrap:{graine}")
    moyennes = []
    for _ in range(tirages):
        somme = effectif = 0
        for h in (rng.choice(hotes) for _ in hotes):
            somme += par_hote[h][0]
            effectif += par_hote[h][1]
        moyennes.append(somme / effectif if effectif else 0.0)
    moyennes.sort()
    return moyennes[int(0.025 * tirages)], moyennes[min(int(0.975 * tirages), tirages - 1)]


def comparer(
    predicteurs: Mapping[str, Predire],
    echantillons: Sequence[EchantillonCran],
    *,
    reference: str = "bandit",
    graine: int = 20261203,
    tirages: int = 2000,
) -> dict[str, Any]:
    """Chaque prédicteur en flux : perte moyenne, Brier, ECE par issue. Pour chaque témoin, la différence de perte
    (témoin − `reference` : positive quand la référence fait mieux), son intervalle par blocs d'hôtes et le gain
    relatif."""
    if reference not in predicteurs:
        raise ValueError(f"référence « {reference} » absente des prédicteurs")
    if not echantillons:
        raise ValueError("aucun échantillon à évaluer")
    flux = {nom: predictions_en_ligne(p, echantillons) for nom, p in predicteurs.items()}
    rapport: dict[str, Any] = {"effectif": len(echantillons), "hotes": len({e.hote for e in echantillons})}
    pertes = {}
    for nom, lignes in flux.items():
        probas = [p for _, p in lignes]
        issues = [e.issue for e, _ in lignes]
        pertes[nom] = [
            -math.log(min(max(p.get(i, 0.0), BORNE_PROBA), 1 - BORNE_PROBA))
            for p, i in zip(probas, issues, strict=True)
        ]
        rapport[nom] = {
            "perte_log": perte_log(probas, issues),
            "brier": brier(probas, issues),
            "ece_par_issue": {k: calibration(probas, issues, k).ece for k in ISSUES},
        }
    hotes_de = [e.hote for e, _ in flux[reference]]
    for nom in predicteurs:
        if nom == reference:
            continue
        par_hote: dict[str, tuple[float, int]] = {}
        for h, a, b in zip(hotes_de, pertes[nom], pertes[reference], strict=True):
            s, n = par_hote.get(h, (0.0, 0))
            par_hote[h] = (s + (a - b), n + 1)
        difference = sum(s for s, _ in par_hote.values()) / len(hotes_de)
        rapport[nom]["difference_vs_" + reference] = {
            "difference": difference,
            "ic95": _intervalle_par_hotes(par_hote, graine, tirages),
            "gain_relatif": difference / rapport[nom]["perte_log"] if rapport[nom]["perte_log"] else 0.0,
        }
    return rapport
