"""Solveurs de défi : sélection et construction, désactivées par défaut.

La porte d'entrée est `solveur_pour` : elle ne rend un solveur que si un nom **et** une clé sont fournis.
Sans clé (ou sans nom), elle rend `None` : aucun appel de service n'est possible. C'est la règle de la ligne
dure — un solveur est une option explicite de l'utilisateur, jamais le cœur du produit.

La clé ne vient jamais d'une recette : c'est l'appelant (la ligne de commande, `WISP_SOLVEUR_CLE` ou un
fichier lisible par le seul utilisateur) qui la fournit ici.
"""

from __future__ import annotations

from .base import Resolution, Solveur

# Les noms connus : la ligne de commande s'en sert pour refuser un nom inconnu (pas de faute de frappe silencieuse).
NOMS: tuple[str, ...] = ("sursolver", "capsolver")


def solveur_pour(nom: str | None, cle: str | None) -> Solveur | None:
    """Le solveur demandé, construit avec la clé de l'utilisateur ; `None` si rien n'est demandé ou sans clé.

    Un nom inconnu rend `None` (aucun service n'est appelé) : l'appelant valide le nom contre `NOMS`.
    """
    if not nom or not cle:
        return None
    if nom == "sursolver":
        from .sursolver import SurSolverSolveur

        return SurSolverSolveur(cle)
    if nom == "capsolver":
        from .capsolver import CapSolverSolveur

        return CapSolverSolveur(cle)
    return None


__all__ = ["NOMS", "Resolution", "Solveur", "solveur_pour"]
