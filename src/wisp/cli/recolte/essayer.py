"""`wisp recolte essayer <recette> <adresse>` : lire UNE page et voir ce que la recette y trouve ; rien n'est écrit.

`_essayer` construit le moteur (`moteurs.construire_moteur`), lit la page sous robots.txt (son lecteur à part,
`moteurs._lecteur_de_la_ligne`), affiche ses enregistrements et ses liens (`commun._afficher_essai`).
"""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any

from ...parcours import essayer
from ...reglages import Reglages
from .. import moteurs
from ..commun import (
    MOTEURS,
    _afficher_essai,
    _defis_de_la_ligne,
    _dire_sensible,
    _hotes_de_la_ligne,
    _identifiant_sensible,
    _lire_recette,
    _tranche,
    recette_elargie,
)
from ..options import (
    EPILOGUE,
    _ajouter_defis,
    _ajouter_hote,
    _ajouter_lecture_robots,
    _ajouter_magasin_ca,
    _ajouter_robots,
    _ajouter_sensible,
    _formatter,
)


def _essayer(args: argparse.Namespace, reglages: Reglages) -> int:
    _dire_sensible(_identifiant_sensible(args), ecrit=False)
    recette, _ = _lire_recette(Path(args.recette))
    recette = recette_elargie(recette, _hotes_de_la_ligne(args))
    defis = _defis_de_la_ligne(args, recette)
    moteur = moteurs.construire_moteur(args.moteur or recette.moteur, recette, reglages, defis=defis)
    essai = essayer(
        recette, moteur, args.adresse, type_page=args.type, tranche=_tranche(args.tranche),
        respecter_robots=args.robots, lecteur_robots=moteurs._lecteur_de_la_ligne(args, recette),
    )  # fmt: skip
    return _afficher_essai(essai)


def _ajouter_essayer(actions: Any) -> None:  # `add_subparsers()` : un sous-parser par action
    essai = actions.add_parser(
        "essayer",
        formatter_class=_formatter,
        help="lire une page pour voir ce que la recette y trouve",
        description="Lit UNE page et montre ses enregistrements et ses liens. N'écrit rien.",
        epilog=EPILOGUE,
    )
    essai.add_argument("recette", metavar="RECETTE.yaml")
    essai.add_argument("adresse", help="l'adresse de la page")
    essai.add_argument("--moteur", choices=MOTEURS)
    essai.add_argument(
        "--type", metavar="TYPE", help="imposer le type de page (sinon : celui dont le motif correspond)"
    )
    essai.add_argument("--tranche", action="append", default=[], metavar="NOM=VALEUR")
    _ajouter_robots(essai)
    _ajouter_magasin_ca(essai)
    _ajouter_lecture_robots(essai)
    _ajouter_hote(essai)
    _ajouter_defis(essai, humain=False)
    _ajouter_sensible(essai)
