"""Encodeurs : ce qui transforme une observation brute de la mémoire en vecteur de nombres.

Un encodage est **dérivé et recalculable** : il n'est jamais écrit dans un épisode, seulement l'observation brute
versionnée (`memoire.schema.Observation`). Changer d'encodeur ne migre donc rien : on réencode depuis un instantané.

Le contrat (`Encodeur`) : `nom`, `version`, `type` (`classique`, `neuronal` ou `hybride`), `version_observation` (la
version d'observation lue ; une autre lève `VersionInconnue`), `dimension`, `noms` (le nom de chaque dimension, ou
None pour un encodeur dont les dimensions n'ont pas de sens nommé), `encoder(o)` et `encoder_lot(os)`.

Ce qui existe aujourd'hui : `classique.EncodeurClassique` seulement, l'encodeur de référence (énumérations en un parmi
n, nombres par `log1p`, drapeaux). **Aucun encodeur neuronal** n'est écrit, entraîné ni évalué dans cette partie :
le contrat le prévoit, rien de plus. `registre` range les manifestes des composants (encodeurs, modèles) par version,
avec une seule version active et un retour à la précédente.

Frontière : ce paquet n'importe jamais le moteur (`escalade`, `parcours`, `navigateur`, `moteur`, `rapide`,
`gestionnaire`, `cli`) ; `tests/test_frontieres_import.py` le vérifie.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol, runtime_checkable

from ..memoire.schema import Observation

TYPES = ("classique", "neuronal", "hybride")


class VersionInconnue(ValueError):
    """L'observation est d'une version que l'encodeur ne lit pas (jamais de lecture approximative)."""


@runtime_checkable
class Encodeur(Protocol):
    nom: str
    version: str
    type: str
    version_observation: int
    dimension: int
    noms: tuple[str, ...] | None

    def encoder(self, o: Observation) -> list[float]: ...

    def encoder_lot(self, os: Sequence[Observation]) -> list[list[float]]: ...


__all__ = ["TYPES", "Encodeur", "VersionInconnue"]
