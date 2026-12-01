"""Réglage des défis d'une récolte : cliquer ou non la case d'un défi, et quoi faire quand on ne la clique pas.

Trois valeurs, lues dans la recette (`resoudre_defis`, `intervention_humaine`, `attente_humain_s`) et surchargées par la
ligne de commande (`--defis`, `--humain`, `--attente-humain`) :

- `resoudre` (vrai par défaut, sur toute cible) : le moteur clique la case du défi (Turnstile), comme le font les
  outils du marché. Aucun solveur tiers, aucun jeton fabriqué. Faux : aucun clic, jamais.
- `humain` (faux par défaut) : seulement avec `resoudre` faux et une fenêtre de navigateur visible, un défi met la
  récolte en pause pour qu'une personne le résolve elle-même ; le moteur regarde la page sans rien cliquer.
- `attente_humain_s` : la durée maximale de cette pause (300 s par défaut) ; au-delà, arrêt propre avec alerte.

Ce module ne dépend d'aucun autre module du moteur (la recette, les options et les moteurs le lisent).
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .recettes import Recette

ATTENTE_HUMAIN_DEFAUT_S = 300.0
ATTENTE_HUMAIN_MAX_S = 3600.0  # une heure : au-delà, la pause n'est plus une attente de défi
MOTIF_OPTION_DESACTIVEE = "défi non résolu (option désactivée)"


def controler_attente_humain(valeur: float, nom: str = "attente_humain_s") -> float:
    """La seule règle de `attente_humain_s` (recette, ligne de commande, état d'une passe) : un nombre fini, positif,
    d'une heure au plus. `nan` et `inf` échappent à `<= 0` et rendraient la pause sans fin. Lève `ValueError`."""
    if not math.isfinite(valeur) or not 0 < valeur <= ATTENTE_HUMAIN_MAX_S:
        raise ValueError(f"{nom} : un nombre de secondes fini, positif et d'au plus {ATTENTE_HUMAIN_MAX_S:g}")
    return valeur


@dataclass(frozen=True)
class ReglageDefis:
    resoudre: bool = True
    humain: bool = False
    attente_humain_s: float = ATTENTE_HUMAIN_DEFAUT_S

    @property
    def attend_l_humain(self) -> bool:
        """Vrai si un défi doit être laissé à une personne (jamais quand le moteur clique lui-même)."""
        return self.humain and not self.resoudre

    def en_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def depuis_dict(cls, donnees: dict[str, Any]) -> ReglageDefis:
        return cls(
            resoudre=bool(donnees.get("resoudre", True)),
            humain=bool(donnees.get("humain", False)),
            attente_humain_s=controler_attente_humain(float(donnees.get("attente_humain_s", ATTENTE_HUMAIN_DEFAUT_S))),
        )


def defis_effectifs(
    recette: Recette,
    *,
    resoudre: bool | None = None,
    humain: bool | None = None,
    attente_s: float | None = None,
) -> ReglageDefis:
    """La valeur de la recette, surchargée champ par champ par ce que la ligne de commande a donné (None : rien)."""
    return ReglageDefis(
        resoudre=recette.resoudre_defis if resoudre is None else resoudre,
        humain=recette.intervention_humaine if humain is None else humain,
        attente_humain_s=float(recette.attente_humain_s if attente_s is None else attente_s),
    )
