"""`wisp recolte reprendre <nom>` : continuer la dernière passe, coupée, arrêtée ou limitée.

`_reprendre` relit l'état de la passe (`etat_de_passe._passe_de`), garde son moteur, son identité, ses défis, son
périmètre (`--hote`) et ses options ; il refuse une passe partagée sans ses identités (code 2), une passe neuve avec
`--identites`, et une recette changée depuis le début, sauf `--recette-modifiee`.
"""

from __future__ import annotations

import argparse
from typing import Any

from ...godmode import reglages_ouverts
from ...parcours import (
    Options,
    Parcours,
    RefusParcours,
)
from ...reglages import Reglages
from .. import moteurs
from ..commun import (
    _code,
    _hotes_de_la_ligne,
    _options_reprise,
)
from ..options import (
    EPILOGUE,
    _ajouter_hote,
    _ajouter_memoire,
    _ajouter_rythme,
    _ajouter_sensible,
    _ajouter_sortie,
    _formatter,
)
from .etat_de_passe import (
    _defis_de_la_passe,
    _hotes_de_la_passe,
    _passe_de,
    _passe_en_godmode,
    _passe_en_strict,
    _recette_de_la_passe,
)
from .partagee import _reprendre_partage, _sans_identites


def _reprendre(args: argparse.Namespace, reglages: Reglages) -> int:
    dossier, passe = _passe_de(args)
    if (passe["options"] or {}).get("partagee"):
        return _reprendre_partage(args, reglages, dossier, passe)
    if args.identites is not None:
        raise RefusParcours(
            f"--identites : la passe {passe['numero']} n'est pas partagée entre identités (lancée sans `--identites`)"
        )
    _sans_identites(args)
    if _passe_en_godmode(passe):
        reglages = reglages_ouverts(reglages)
    nouveaux = _hotes_de_la_ligne(args)
    recette, texte = _recette_de_la_passe(passe, en_plus=nouveaux, dire=True)
    nom_garde = str(passe["moteur"]["nom"] or "http")  # un état d'avant ne nomme pas son moteur
    nom_moteur = {"rapide": "http"}.get(nom_garde, nom_garde)
    defis = _defis_de_la_passe(passe, recette)
    moteur = moteurs.construire_moteur(
        nom_moteur, recette, reglages, moteurs.identite_de_la_passe(passe), defis
    )  # même identité
    parcours = Parcours(
        recette, texte, passe["chemin_recette"], moteur, dossier,
        Options(
            defis=defis, hotes_en_plus=_hotes_de_la_passe(passe, nouveaux), memoire=not args.sans_memoire,
            sensible=args.sensible, cerveau=args.cerveau, godmode=_passe_en_godmode(passe),
            strict=_passe_en_strict(passe),
        ),
        options_reprise=_options_reprise(args),
    )  # fmt: skip
    parcours.verifier_avant_reprendre(maintenant=args.maintenant, recette_modifiee=args.recette_modifiee)
    bilan = parcours.reprendre(
        maintenant=args.maintenant, recette_modifiee=args.recette_modifiee, pages_max=args.pages_max
    )
    return _code(bilan)


def _ajouter_reprendre(actions: Any) -> None:  # `add_subparsers()` : un sous-parser par action
    reprendre = actions.add_parser(
        "reprendre",
        formatter_class=_formatter,
        help="continuer la dernière passe (coupée, arrêtée ou limitée)",
        description="Continue la dernière passe avec ses options de départ (moteur, identité, défis).",
        epilog=EPILOGUE,
    )
    reprendre.add_argument("nom", help="le nom de la récolte (le `nom` de la recette)")
    reprendre.add_argument(
        "--maintenant", action="store_true", help="sans attendre la fin du délai qui suit une alerte"
    )
    reprendre.add_argument(
        "--recette-modifiee", action="store_true", help="accepter une recette changée depuis le début de la passe"
    )
    reprendre.add_argument("--pages-max", type=int, metavar="N", help="lire N pages de plus, puis s'arrêter")
    reprendre.add_argument(
        "--identites", metavar="a,b,c", help="récolte partagée : d'autres identités (les bannies sont écartées)"
    )
    _ajouter_hote(reprendre)
    _ajouter_rythme(reprendre)
    _ajouter_memoire(reprendre, source=False)
    _ajouter_sensible(reprendre)
    _ajouter_sortie(reprendre)
