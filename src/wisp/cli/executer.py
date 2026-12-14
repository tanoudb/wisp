"""L'aiguillage d'une ligne de commande déjà lue : un groupe, une action, un code de sortie.

`executer(args, reglages, moteur_prete=None)` contrôle `--cafile` avant tout moteur (un fichier absent, illisible ou
sans certificat est refusé, code 2), puis appelle le groupe : `profiler`, `recette`, `recolte`, `memoire`, `modele`
ou `mission`, sous `_executer_protege` (un refus devient le code 2, jamais une trace). `moteur_prete` : le moteur
rapide d'un `wisp "<demande>"`, que sa récolte réutilise au lieu d'en ouvrir un.
"""

from __future__ import annotations

import argparse
from dataclasses import replace
from typing import Any

from ..magasins import controler_cafile
from ..reglages import Reglages
from .commun import (
    USAGE,
    _err,
    _executer_protege,
)
from .memoire import _action_de_memoire
from .mission import _action_de_mission
from .modele import _action_de_modele
from .profiler import _profiler
from .recette import _proposer
from .recolte import _action_de_recolte


def executer(args: argparse.Namespace, reglages: Reglages, moteur_prete: Any | None = None) -> int:
    """`moteur_prete` : le moteur rapide d'une commande `wisp "<demande>"`, que sa récolte réutilise (connexion, mémoire
    des pages) au lieu d'en ouvrir un neuf. `--cafile` : le magasin de CA de la vérification TLS, contrôlé avant tout
    moteur (refusé : code 2)."""
    cafile = getattr(args, "cafile", None)
    if cafile:
        try:
            reglages = replace(reglages, cafile=controler_cafile(cafile))
        except ValueError as erreur:
            _err(f"Refus : {erreur}")
            return USAGE
    if args.groupe == "profiler":
        return _executer_protege(lambda: _profiler(args, reglages))
    if args.groupe == "recette":
        return _executer_protege(lambda: _proposer(args, reglages))
    if args.groupe == "memoire":
        return _executer_protege(lambda: _action_de_memoire(args))
    if args.groupe == "modele":
        return _executer_protege(lambda: _action_de_modele(args))
    if args.groupe == "mission":
        return _executer_protege(lambda: _action_de_mission(args))
    return _executer_protege(lambda: _action_de_recolte(args, reglages, moteur_prete))
