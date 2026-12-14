"""Le groupe `wisp recolte` : lancer, reprendre, décrire, essayer, noter et veiller (`docs/recettes.md`).

Un module par action : `lancer.py` (une passe neuve, `--generation`, `--identites`), `reprendre.py` (la dernière
passe, coupée, arrêtée ou limitée), `etat.py` (pages, enregistrements, alertes, arrêt, escalade), `essayer.py` (UNE
page pour voir ce que la recette y trouve), `noter.py` (une récolte contre une vérité connue) et `veiller.py`
(relancer des recettes et alerter sur nouveauté). `partagee.py` tient la récolte partagée entre identités (une par
processus, à son rythme, avec son renouvellement) ; `etat_de_passe.py` relit l'état gardé d'une passe (recette,
périmètre, défis, godmode).
"""

from __future__ import annotations

import argparse
from typing import Any

from ...reglages import Reglages
from ..options import EPILOGUE, _formatter
from . import essayer, etat, lancer, noter, reprendre, veiller
from .essayer import _essayer
from .etat import _etat
from .lancer import _lancer
from .noter import _noter
from .reprendre import _reprendre
from .veiller import _veiller


def _action_de_recolte(args: argparse.Namespace, reglages: Reglages, moteur_prete: Any | None = None) -> int:
    if args.action == "lancer":
        return _lancer(args, reglages, moteur_prete)
    actions = {
        "lancer": _lancer,
        "reprendre": _reprendre,
        "etat": _etat,
        "essayer": _essayer,
        "noter": _noter,
        "veiller": _veiller,
    }
    return actions[args.action](args, reglages)


def _ajouter_groupe_recolte(groupes: Any) -> None:
    """Le groupe `recolte` et ses six actions, chacune décrite par son module."""
    recolte = groupes.add_parser(
        "recolte",
        formatter_class=_formatter,
        help="récolter un site à partir d'une recette",
        description="Récolter un site à partir d'une recette YAML (format : docs/recettes.md).",
        epilog=EPILOGUE,
    )
    actions = recolte.add_subparsers(dest="action", metavar="<action>", required=True)
    lancer._ajouter_lancer(actions)
    reprendre._ajouter_reprendre(actions)
    etat._ajouter_etat(actions)
    essayer._ajouter_essayer(actions)
    noter._ajouter_noter(actions)
    veiller._ajouter_veiller(actions)
