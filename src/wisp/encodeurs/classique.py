"""L'encodeur classique de référence (nom `classique`, version `1`), sur l'observation de version 1.

Règles, fixes et sans apprentissage :
- une énumération (`cran`, `fournisseur`, `type_contenu`) : un parmi n sur le vocabulaire fixe du schéma, plus une
  case `inconnu` (valeur absente ou hors vocabulaire) ;
- un drapeau (`json_vu`, `api_vue`, chaque `entete_*`) : 1 s'il est positif, sinon 0 ;
- tout autre nombre : `log1p(max(0, valeur))` (borné à 0 en dessous ; une valeur absente vaut 0) ;
- le bloc structurel absent (tentative sans réponse) : toutes ses dimensions à 0, et `structurel_absent` à 1.

`type_page` n'est pas encodé : c'est un nom choisi par chaque recette, sans vocabulaire fixe.
Les noms des dimensions : `explicite.<signal>`, `explicite.<signal>=<valeur>`, `structurel.<signal>`,
`structurel.<signal>=<valeur>`, `structurel_absent`. Même observation, même vecteur, toujours.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence

from ..memoire.schema import (
    ENTETES_SUIVIS_V1,
    EXPLICITES_ENUMERES,
    EXPLICITES_V1,
    STRUCTURELS_ENUMERES,
    STRUCTURELS_V1,
    VERSION_OBSERVATION,
    Observation,
)
from . import VersionInconnue

INCONNU = "inconnu"
NON_ENCODES = frozenset({"type_page"})
DRAPEAUX = frozenset({"json_vu", "api_vue", *(f"entete_{nom}" for nom in ENTETES_SUIVIS_V1)})


def _plan(
    bloc: str, signaux: Sequence[str], enumeres: Mapping[str, Sequence[str]]
) -> list[tuple[str, str, str | None]]:
    """(nom de dimension, signal, valeur d'énumération ou None) pour chaque dimension du bloc, dans l'ordre."""
    plan: list[tuple[str, str, str | None]] = []
    for signal in signaux:
        if signal in NON_ENCODES:
            continue
        if signal in enumeres:
            for valeur in (*enumeres[signal], INCONNU):
                plan.append((f"{bloc}.{signal}={valeur}", signal, valeur))
        else:
            plan.append((f"{bloc}.{signal}", signal, None))
    return plan


def _nombre(signal: str, valeur: object) -> float:
    if isinstance(valeur, bool) or not isinstance(valeur, int | float) or not math.isfinite(float(valeur)):
        return 0.0
    if signal in DRAPEAUX:
        return 1.0 if valeur > 0 else 0.0
    return math.log1p(max(0.0, float(valeur)))


def _encoder_bloc(plan: list[tuple[str, str, str | None]], bloc: Mapping[str, object], enumeres) -> list[float]:
    vecteur: list[float] = []
    for _, signal, valeur in plan:
        brut = bloc.get(signal)
        if valeur is None:
            vecteur.append(_nombre(signal, brut))
        else:
            connue = brut if brut in enumeres[signal] else INCONNU
            vecteur.append(1.0 if connue == valeur else 0.0)
    return vecteur


class EncodeurClassique:
    nom = "classique"
    version = "1"
    type = "classique"
    version_observation = VERSION_OBSERVATION

    def __init__(self) -> None:
        self._explicite = _plan("explicite", EXPLICITES_V1, EXPLICITES_ENUMERES)
        self._structurel = _plan("structurel", STRUCTURELS_V1, STRUCTURELS_ENUMERES)
        self.noms: tuple[str, ...] = (
            *(n for n, _, _ in self._explicite),
            *(n for n, _, _ in self._structurel),
            "structurel_absent",
        )
        self.dimension = len(self.noms)

    def encoder(self, o: Observation) -> list[float]:
        if o.version != self.version_observation:
            raise VersionInconnue(f"observation de version {o.version} : l'encodeur classique lit la version 1")
        vecteur = _encoder_bloc(self._explicite, o.explicite, EXPLICITES_ENUMERES)
        if o.structurel is None:
            return vecteur + [0.0] * len(self._structurel) + [1.0]
        return vecteur + _encoder_bloc(self._structurel, o.structurel, STRUCTURELS_ENUMERES) + [0.0]

    def encoder_lot(self, os: Sequence[Observation]) -> list[list[float]]:
        return [self.encoder(o) for o in os]
