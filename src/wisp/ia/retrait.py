"""Le point `retrait` dans le produit : entre deux visites d'une identité, le modèle peut **avancer** son retrait.

Le contexte est celui que l'identité offre entre deux visites : ses pages lues (`pages_identite`, comme à
l'entraînement) et aucun fait de mémoire (`cran_qui_suffit` = `aucun`) ; le modèle n'explore jamais ici (propension
1,0). La garde est `gardes.retrait_final` (dans `gestionnaire.vie_d_une_identite`) : la règle d'usure qui dit retirer
l'emporte toujours, et un modèle qui dit « garder » ne retarde rien. Chaque décision rendue est journalisée par
`noter` ; un journal qui plante ne change jamais la décision.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from ..usure import compteurs
from .contexte import champs_faits
from .decision import ACTIONS_RETRAIT, Decision


def decideur_de_retrait(decideur: Any, noter: Callable[[Decision], None]) -> Callable[[Mapping[str, Any]], bool | None]:
    """Rend `f(donnees_de_l_identite) -> True (retirer) | False (garder) | None (aucune décision : la règle seule)`."""

    def decider(donnees: Mapping[str, Any]) -> bool | None:
        contexte = {**champs_faits(None), "pages_identite": compteurs(dict(donnees))["pages"]}
        d = decideur.decider("retrait", contexte, ACTIONS_RETRAIT, None, exploration_permise=False)
        if d is None or d.point != "retrait":
            return None
        try:
            noter(d)
        except Exception:  # noqa: BLE001 — la mémoire ne casse jamais une récolte
            pass
        return str(d.action) == "retirer"

    return decider
