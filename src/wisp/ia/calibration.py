"""La calibration du simulateur : les coûts par cran viennent d'une table versionnée, tirée de mesures réelles.

La table (`calibration_simulateur.json`) est écrite par `scripts/calibrer_simulateur.py` ; chaque chiffre y garde sa
source. Le simulateur la lit (`charger`) : il n'a plus de constantes de coût au jugé. `ANCIENNE` rend les constantes
d'avant (objectifs v2, section 3) pour comparer l'ancien simulateur au nouveau ; elle ne sert qu'à cela.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from ..memoire.schema import CRANS

CHEMIN_TABLE = Path(__file__).with_name("calibration_simulateur.json")


@dataclass(frozen=True)
class Calibration:
    """Ce que le simulateur coûte par tentative, et ce qu'un cran insuffisant obtient d'une page protégée."""

    nom: str
    secondes: dict[str, float]  # durée d'une tentative, par cran
    octets: dict[str, int]  # octets reçus par tentative, par cran
    requetes: dict[str, int]  # requêtes journalisées par tentative (Wisp en compte une)
    # Part des tentatives du cran `rapide`, sur une page qui exige mieux, dont l'issue est un défi (et non un
    # refus ou une page vide). 0 : l'ancien comportement (issue décidée par les seules règles).
    defi_si_rapide_insuffisant: float = 0.0

    def __post_init__(self) -> None:
        for nom, table in (("secondes", self.secondes), ("octets", self.octets), ("requetes", self.requetes)):
            if set(table) != set(CRANS):
                raise ValueError(f"calibration « {self.nom} » : `{nom}` doit couvrir exactement {CRANS}")
        if not 0.0 <= self.defi_si_rapide_insuffisant <= 1.0:
            raise ValueError(f"calibration « {self.nom} » : une part doit être entre 0 et 1")


# Les constantes d'avant la calibration (objectifs v2, section 3), gardées pour comparer.
ANCIENNE = Calibration(
    nom="ancienne",
    secondes={"rapide": 0.05, "navigateur": 1.2, "navigateur-identite": 1.4},
    octets={"rapide": 4_000, "navigateur": 60_000, "navigateur-identite": 60_000},
    requetes={"rapide": 1, "navigateur": 1, "navigateur-identite": 1},
)


def lire_table(chemin: Path = CHEMIN_TABLE) -> Calibration:
    """La calibration écrite dans un fichier de table ; refuse un fichier incomplet."""
    brut = json.loads(chemin.read_text(encoding="utf-8"))
    crans = brut["crans"]
    return Calibration(
        nom=f"mesuree-{brut['date']}",
        secondes={c: float(crans[c]["secondes"]) for c in CRANS},
        octets={c: int(crans[c]["octets"]) for c in CRANS},
        requetes={c: int(crans[c]["requetes"]) for c in CRANS},
        defi_si_rapide_insuffisant=float(brut["defi_si_rapide_insuffisant"]),
    )


@lru_cache(maxsize=1)
def charger() -> Calibration:
    """La calibration versionnée du dépôt : celle que le simulateur lit par défaut."""
    return lire_table()
