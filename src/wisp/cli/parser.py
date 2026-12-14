"""La ligne de commande entière : le parser des groupes, la liste des groupes et `main`.

`construire_parser()` monte `wisp --version` puis un sous-parser par groupe (`profiler`, `recette`, `recolte`,
`memoire`, `modele`, `mission`), chacun décrit par le module de son groupe (`_ajouter_groupe_*`) ; `GROUPES` est la
liste de ces groupes, gardée d'accord avec le parser par un test. `main` envoie à `construire_parser_demande()` tout
premier mot qui n'est pas un groupe (`wisp "<demande>" <adresse>`, `wisp.cli.demande`), sinon au parser des groupes.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence

from .. import __version__
from ..reglages import charger
from .commun import _executer_protege
from .demande import _demande, construire_parser_demande
from .executer import executer
from .memoire import _ajouter_groupe_memoire
from .mission import _ajouter_groupe_mission
from .modele import _ajouter_groupe_modele
from .options import EPILOGUE, _formatter
from .profiler import _ajouter_groupe_profiler
from .recette import _ajouter_groupe_recette
from .recolte import _ajouter_groupe_recolte


def construire_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="wisp",
        formatter_class=_formatter,
        description="Wisp : moteur d'acquisition de données furtif et adaptatif.\n\n"
        'Une seule commande, de la demande à la recette et à la récolte :  wisp "<demande>" <adresse>\n'
        '  wisp "prix, ville, surface et lien de chaque annonce" https://exemple.fr/annonces\n'
        "  Options : --essai (s'arrêter à la recette et aux 5 premières lignes), --oui, --autorisation TEXTE, "
        '--navigateur,\n  --nom, --pages-max, --sortie. Toutes les options : wisp "<demande>" <adresse> --help.',
        epilog=EPILOGUE,
    )
    parser.add_argument("--version", action="version", version=f"wisp {__version__}")
    groupes = parser.add_subparsers(dest="groupe", metavar="<groupe>", required=True)
    _ajouter_groupe_profiler(groupes)
    _ajouter_groupe_recette(groupes)
    _ajouter_groupe_recolte(groupes)
    _ajouter_groupe_memoire(groupes)
    _ajouter_groupe_modele(groupes)
    _ajouter_groupe_mission(groupes)
    return parser


GROUPES = ("profiler", "recette", "recolte", "memoire", "modele", "mission")  # un test garde cette liste d'accord


def main(argv: Sequence[str] | None = None) -> int:
    ligne = list(sys.argv[1:] if argv is None else argv)
    if ligne and not ligne[0].startswith("-") and ligne[0] not in GROUPES:
        args = construire_parser_demande().parse_args(ligne)
        return _executer_protege(lambda: _demande(args, charger()))
    args = construire_parser().parse_args(ligne)
    return executer(args, charger())
