"""Prédicteurs témoins : la fréquence observée des issues, globale ou par hôte (lissage de Laplace, α = 1).

Ce ne sont pas des modèles de décision : ce sont les références minimales qu'un futur modèle devra battre (spec § 5,
ablation « modèle remplacé par la fréquence observée »). `entrainer` repart de zéro à chaque appel et retient les
identifiants vus, que le juge refuse en évaluation.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable

from ..memoire.schema import ISSUES, Episode

ALPHA = 1.0


def _distribution(comptes: Counter[str]) -> dict[str, float]:
    total = sum(comptes[k] for k in ISSUES) + ALPHA * len(ISSUES)
    return {k: (comptes[k] + ALPHA) / total for k in ISSUES}


class FrequenceGlobale:
    """La fréquence de chaque issue sur tous les épisodes d'entraînement."""

    nom = "frequence_globale"

    def __init__(self) -> None:
        self.ids_entrainement: frozenset[str] = frozenset()
        self._comptes: Counter[str] = Counter()

    def entrainer(self, episodes: Iterable[Episode]) -> None:
        comptes: Counter[str] = Counter()
        ids: set[str] = set()
        for e in episodes:
            ids.add(e.id)
            if e.issue is not None:
                comptes[e.issue] += 1
        self._comptes, self.ids_entrainement = comptes, frozenset(ids)

    def predire(self, episode: Episode) -> dict[str, float]:
        return _distribution(self._comptes)


class FrequenceHote:
    """La fréquence de chaque issue par hôte ; un hôte inconnu retombe sur la fréquence globale."""

    nom = "frequence_hote"

    def __init__(self) -> None:
        self._globale = FrequenceGlobale()
        self._par_hote: dict[str, Counter[str]] = {}
        self.ids_entrainement: frozenset[str] = frozenset()

    def entrainer(self, episodes: Iterable[Episode]) -> None:
        liste = list(episodes)
        self._globale.entrainer(liste)
        par_hote: dict[str, Counter[str]] = {}
        for e in liste:
            if e.issue is not None:
                par_hote.setdefault(e.hote, Counter())[e.issue] += 1
        self._par_hote, self.ids_entrainement = par_hote, self._globale.ids_entrainement

    def predire(self, episode: Episode) -> dict[str, float]:
        comptes = self._par_hote.get(episode.hote)
        return self._globale.predire(episode) if comptes is None else _distribution(comptes)
