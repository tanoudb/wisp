"""Le contrat d'un solveur de défi : optionnel, désactivé par défaut, clé fournie par l'utilisateur.

Un solveur est un adaptateur vers un service de résolution externe (SurSolver, CapSolver) : il reçoit un
`DeFi` et rend une `Resolution` (un jeton ou un cookie, ou un échec dont la cause est nommée). Aucun solveur
n'est dans le chemin critique du moteur : le paquet est importé paresseusement, l'option est fausse par
défaut, et sans clé rien n'est appelé. Un échec est toujours un `Resolution` avec `reussie=False` et une
cause lisible, jamais une exception qui sortirait de la récolte.

Ce module ne fait aucune requête : il définit le contrat. Les adaptateurs concrets (`sursolver`,
`capsolver`) l'implémentent.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from ..defis.descripteur import DeFi


@dataclass(frozen=True)
class Resolution:
    """Le résultat d'un appel de solveur. `reussie=False` porte toujours une `cause` nommée (jamais un secret)."""

    reussie: bool
    jeton: str = ""  # le jeton de validation du défi (Turnstile, reCAPTCHA…), vide si cookie
    cookie: str = ""  # le cookie de session rendu (DataDome), vide si jeton
    cause: str = ""  # "sans_cle", "paquet_absent", "type_non_suivi", "refuse: <Exception>", "solution_vide"

    def en_dict(self) -> dict:
        """Un compte rendu sans secret : on n'écrit jamais le jeton ni le cookie en clair dans un journal."""
        return {
            "reussie": self.reussie,
            "jeton": bool(self.jeton),
            "cookie": bool(self.cookie),
            "cause": self.cause,
        }


class Solveur(Protocol):
    """Le contrat d'un solveur : un nom et une méthode qui rend une `Resolution`."""

    nom: str

    def resoudre(self, defi: DeFi) -> Resolution: ...
