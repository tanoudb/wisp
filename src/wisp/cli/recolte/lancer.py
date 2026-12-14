"""`wisp recolte lancer <recette>` : une passe neuve, du fichier de recette au code de sortie.

`_lancer` : la recette lue (ou sa copie en godmode), `--generation` (`_appliquer_generation`), les refus avant le
site (code 2), le moteur (`moteurs.construire_moteur`), la construction du parcours, puis la passe. `--exploration`
est refusée hors d'un hôte d'expérience (`_verifier_exploration`) et `--identites` envoie à la récolte partagée
(`partagee._lancer_partage`) ; `--pages-visite`, `--ecart`, `--plage`, `--renouveler` et `--seuil-usure` ne vont
qu'avec `--identites`.
"""

from __future__ import annotations

import argparse
import os
from pathlib import Path
from typing import Any

from ...godmode import reglages_ouverts
from ...pages_lues import MoteurDePagesLues
from ...parcours import (
    Options,
    Parcours,
    RefusParcours,
    proxy_masque_de,
)
from ...reglages import Reglages
from .. import moteurs
from ..commun import (
    MOTEURS,
    _code,
    _defis_de_la_ligne,
    _dire_sensible,
    _dossier,
    _hotes_de_la_ligne,
    _identifiant_sensible,
    _lire_recette,
    _options_reprise,
    _tranche,
    _types_exclus,
    recette_elargie,
)
from ..options import (
    EPILOGUE,
    _ajouter_defis,
    _ajouter_hote,
    _ajouter_magasin_ca,
    _ajouter_memoire,
    _ajouter_proxy_robots,
    _ajouter_robots,
    _ajouter_rythme,
    _ajouter_sensible,
    _ajouter_sortie,
    _formatter,
)
from .partagee import _lancer_partage, _sans_identites


def _appliquer_generation(args: argparse.Namespace) -> bool:
    """`--generation` : remplit les options équivalentes (`wisp.generations`). Vrai pour le hasard (exploration à 1, que
    `--exploration` seul refuse). Un conflit ou un bandit sans modèle actif : refus avant toute requête (code 2)."""
    nom = getattr(args, "generation", None)
    if nom is None:
        return False
    from ...generations import GENERATIONS, conflits

    pris = conflits(args)
    if pris:
        raise RefusParcours(f"--generation {nom} remplace {', '.join(pris)} : donner l'un ou l'autre")
    g = GENERATIONS[nom]
    if g.modele:
        from ...ia.chargeur import charger_decideur

        if charger_decideur(alerte=lambda _: None) is None:
            raise RefusParcours(
                f"--generation {nom} demande un modèle actif (`wisp modele activer`) : aucun, ou illisible"
            )
    args.moteur, args.sans_memoire, args.sans_modele = g.moteur, not g.memoire, not g.modele
    args.cerveau = True if g.cerveau else (False if g.memoire else None)
    args.exploration = g.exploration
    return g.exploration is not None


def _lancer(args: argparse.Namespace, reglages: Reglages, moteur_prete: Any | None = None) -> int:
    if getattr(args, "lecture_humaine", False):
        os.environ["WISP_LECTURE_HUMAINE"] = "1"  # lu par `navigateur.options_navigateur`
    hasard = _appliquer_generation(args)
    chemin = Path(args.recette)
    godmode = getattr(args, "godmode", False)
    if godmode:  # périmètre ouvert, aucune autorisation exigée ; appliqué après la recette et les options
        reglages = reglages_ouverts(reglages)
    recette, texte = _lire_recette(chemin, sans_autorisation=godmode)
    hotes_en_plus = _hotes_de_la_ligne(args)
    recette = recette_elargie(recette, hotes_en_plus)
    if args.pages_max is not None and args.pages_max < 1:
        raise RefusParcours("--pages-max : au moins 1")
    defis = _defis_de_la_ligne(args, recette)
    _verifier_exploration(args, recette, hasard=hasard)
    if args.identites is not None:
        return _lancer_partage(args, reglages, chemin, recette, texte, defis, hotes_en_plus)
    _sans_identites(args)
    nom_moteur = args.moteur or recette.moteur
    options = Options(
        tranche=_tranche(args.tranche),
        pages_max=args.pages_max,
        sans=_types_exclus(args.sans),
        tout_refaire=args.tout_refaire,
        respecter_robots=args.robots,
        sans_cache=args.sans_cache,
        proxy_robots=args.proxy_robots,
        user_agent_robots=args.user_agent_robots,
        defis=defis,
        hotes_en_plus=hotes_en_plus,
        memoire=not args.sans_memoire,
        source=args.source,
        sensible=_identifiant_sensible(args),
        cerveau=args.cerveau,
        exploration=args.exploration,
        sans_modele=args.sans_modele,
        godmode=godmode,
        strict=getattr(args, "strict", False),
    )
    if isinstance(moteur_prete, MoteurDePagesLues) and nom_moteur == "navigateur":
        moteur = moteur_prete  # l'échantillon d'un `--essai` : les pages que Chrome a lues, rien d'autre
    else:
        moteur = moteurs.construire_moteur(  # ne touche pas au réseau
            nom_moteur, recette, reglages, args.identite, defis, rapide_prete=moteur_prete
        )  # `wisp "<demande>"` prête son moteur rapide : même connexion, mêmes pages lues
    parcours = Parcours(
        recette, texte, str(chemin.resolve()), moteur, _dossier(args, recette.nom), options,
        options_reprise=_options_reprise(args),
    )  # fmt: skip
    parcours.verifier_avant_lancer()  # tous les refus qui n'ont pas besoin du site, avant d'ouvrir quoi que ce soit
    parcours.refuser_proxy_robots([proxy_masque_de(args.identite)] if args.identite else [])
    _dire_sensible(options.sensible, ecrit=options.memoire)
    return _code(parcours.lancer())


def _verifier_exploration(args: argparse.Namespace, recette, *, hasard: bool = False) -> None:
    """`--exploration` : refusée (code 2) avant toute requête si un hôte de la recette n'est pas d'expérience.
    `hasard` (`--generation hasard`) : l'exploration à 1 est permise, avec les mêmes contrôles d'hôtes."""
    if args.exploration is None:
        return
    from ...ia.exploration import EPSILON_MAX, ExperienceRefusee, charger_sites_autorises, hote_d_experience

    if not hasard and not 0.0 <= args.exploration <= EPSILON_MAX:
        raise RefusParcours(f"--exploration : un nombre de 0 à {EPSILON_MAX}")
    if args.identites is not None:
        raise RefusParcours("--exploration ne va pas encore avec `--identites` (récolte partagée)")
    try:
        sites = charger_sites_autorises()
    except ExperienceRefusee as erreur:
        raise RefusParcours(str(erreur)) from None
    interdits = sorted(h for h in recette.hotes if not hote_d_experience(h, sites))
    if interdits:
        raise RefusParcours(
            f"--exploration refusée : {', '.join(interdits)} n'est pas un hôte d'expérience (faux site, laboratoire "
            "local ou site de experiences/sites-autorises.yaml). Une vraie récolte n'est jamais une expérience."
        )


def _ajouter_lancer(actions: Any) -> None:  # `add_subparsers()` : un sous-parser par action
    lancer = actions.add_parser(
        "lancer",
        formatter_class=_formatter,
        help="lancer une récolte",
        description="Lance une passe neuve. Les refus (recette, autorisation, robots.txt, verrou) viennent avant "
        "toute requête (code 2).",
        epilog=EPILOGUE,
    )
    lancer.add_argument("recette", metavar="RECETTE.yaml", help="la recette du site")
    lancer.add_argument(
        "--moteur", choices=MOTEURS, help="http (rapide), navigateur (Chrome) ou auto (monte d'un cran sur blocage)"
    )
    lancer.add_argument(
        "--identite", metavar="NOM", help="une identité persistante : le même profil Chrome d'une passe à l'autre"
    )
    lancer.add_argument(
        "--identites", metavar="a,b,c", help="plusieurs identités se partagent la récolte (moteur navigateur)"
    )
    lancer.add_argument(
        "--lecture-humaine",
        action="store_true",
        help="séjour humain dans chaque page (durée dispersée, souris courbe, défilements) ; plus lent, off par défaut",
    )
    _ajouter_defis(lancer)
    _ajouter_hote(lancer)
    _ajouter_rythme(lancer)
    lancer.add_argument("--pages-max", type=int, metavar="N", help="s'arrêter après N pages lues (échecs compris)")
    lancer.add_argument(
        "--tranche", action="append", default=[], metavar="NOM=VALEUR", help="valeur d'une variable de la recette"
    )
    lancer.add_argument("--sans", default="", metavar="TYPE,TYPE", help="types de page à ne pas suivre")
    lancer.add_argument(
        "--tout-refaire", action="store_true", help="repartir de zéro : efface les enregistrements connus"
    )
    _ajouter_robots(lancer)
    _ajouter_magasin_ca(lancer)
    lancer.add_argument(
        "--godmode",
        action="store_true",
        help="DANGER, off par défaut : lève les garde-fous configurables (robots.txt même demandé par la "
        "recette, ligne `autorisation` exigée, périmètre, rythme, plafonds de débit et de volume, abandons mous de la "
        "sentinelle). Garde les lignes dures : aucun solveur de CAPTCHA ni forge de jeton, arrêt sur un vrai "
        "défi, un refus ou un bannissement. Ne donne aucun droit : cible à vous ou autorisée. Gardé dans la passe",
    )
    lancer.add_argument(
        "--sans-cache",
        action="store_true",
        help="ne pas demander « inchangée ? » au serveur (ETag, Last-Modified) : toute page relue est retéléchargée ; "
        "robots.txt est relu aussi (sinon il reste en cache sur disque, `robots.cache_h` heures)",
    )
    _ajouter_proxy_robots(lancer)
    _ajouter_memoire(lancer)
    lancer.add_argument(
        "--strict",
        action="store_true",
        help="rendre le code de sortie non nul (1) quand une page attendue n'a rien rendu (échec de lecture, "
        "`echecs.jsonl`), même si la passe est terminée ; off par défaut",
    )
    from ...generations import GENERATIONS

    lancer.add_argument(
        "--generation",
        choices=sorted(GENERATIONS),
        help="une génération de Wisp d'un seul réglage (remplace --moteur, --sans-memoire, --cerveau, --sans-modele "
        "et --exploration ; table dans docs/decision.md)",
    )
    _ajouter_sensible(lancer)
    _ajouter_sortie(lancer)
