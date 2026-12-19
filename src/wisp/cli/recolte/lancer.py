"""`wisp recolte lancer <recette>` : une passe neuve, du fichier de recette au code de sortie.

`_lancer` : la recette lue (ou sa copie en godmode), `--generation` (`_appliquer_generation`), les refus avant le
site (code 2), le moteur (`moteurs.construire_moteur`), la construction du parcours, puis la passe. `--exploration`
est refusée hors d'un hôte d'expérience (`_verifier_exploration`) et `--identites` envoie à la récolte partagée
(`partagee._lancer_partage`), sauf avec une recette qui déclare `sources:` (refusée) ; `--pages-visite`, `--ecart`,
`--plage`, `--renouveler` et `--seuil-usure` ne vont qu'avec `--identites`. Une recette qui déclare `sources:` est
jouée par `_lancer_les_sources` : une seule commande multi-source (`boucle.lancer_sources`, budget de volume par
hôte partagé dans `parcours`, puis recoupement des sources retenues). `--budget FICHIER.json` ne va qu'avec une
recette qui déclare `sources:` : le budget de volume se relit au début de la commande (les mesures encore dans la
fenêtre, à l'horloge murale ; absent : un budget neuf) et s'écrit à la fin (écriture atomique, même après un
échec ou un arrêt) ; un fichier illisible est refusé avant toute page (code 2), jamais remplacé.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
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
    if args.budget is not None:  # le budget de volume par hôte : seulement une recette qui déclare `sources:`
        if args.identites is not None:
            raise RefusParcours("--budget ne va pas avec `--identites` (récolte partagée entre identités)")
        if not recette.sources:
            raise RefusParcours("--budget : la recette doit déclarer `sources:` (plusieurs sources)")
    if args.identites is not None:
        if recette.sources:
            raise RefusParcours(
                "--identites ne va pas avec une recette qui déclare `sources:` : lancer la recette sans --identites"
            )
        return _lancer_partage(args, reglages, chemin, recette, texte, defis, hotes_en_plus)
    _sans_identites(args)
    if recette.sources:
        # La recette déclare ses sources (`sources:`) : une seule commande multi-source, au lieu d'une récolte par
        # source (`scripts/recolter_sources.py`).
        return _lancer_les_sources(args, reglages, chemin, recette, texte, hotes_en_plus, hasard=hasard)
    parcours = _construire_parcours(
        args, reglages, chemin, recette, texte, defis, hotes_en_plus, moteur_prete=moteur_prete, hasard=hasard
    )
    parcours.verifier_avant_lancer()  # tous les refus qui n'ont pas besoin du site, avant d'ouvrir quoi que ce soit
    parcours.refuser_proxy_robots([proxy_masque_de(args.identite)] if args.identite else [])
    _dire_sensible(parcours.options.sensible, ecrit=parcours.options.memoire)
    return _code(parcours.lancer())


def _construire_parcours(
    args: argparse.Namespace,
    reglages: Reglages,
    chemin: Path,
    recette: Any,
    texte: str,
    defis: Any,
    hotes_en_plus: tuple[str, ...],
    *,
    moteur_prete: Any | None = None,
    hasard: bool = False,
    budget: Any | None = None,
    ordre_sources: tuple[Any, ...] = (),
    source_courante: str | None = None,
    dossier: Path | None = None,
) -> Parcours:
    """Le parcours d'une recette, prêt à lancer (options de la ligne, moteur) ; aucun refus avant le site n'est
    encore appelé (`verifier_avant_lancer`, `refuser_proxy_robots` : à l'appelant). `budget`, `ordre_sources` et
    `source_courante` : le budget de volume par hôte et les sources candidates de la commande multi-source
    (`Options.budget` / `sources_ordre` / `source_courante`) ; `dossier` : là où écrire l'état de la passe (par
    défaut `_dossier(args, recette.nom)`)."""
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
        godmode=bool(getattr(args, "godmode", False)),
        strict=getattr(args, "strict", False),
        budget=budget,
        sources_ordre=ordre_sources,
        source_courante=source_courante,
    )
    if isinstance(moteur_prete, MoteurDePagesLues) and nom_moteur == "navigateur":
        moteur = moteur_prete  # l'échantillon d'un `--essai` : les pages que Chrome a lues, rien d'autre
    else:
        moteur = moteurs.construire_moteur(  # ne touche pas au réseau
            nom_moteur, recette, reglages, args.identite, defis, rapide_prete=moteur_prete
        )  # `wisp "<demande>"` prête son moteur rapide : même connexion, mêmes pages lues
    return Parcours(
        recette, texte, str(chemin.resolve()), moteur, _dossier(args, recette.nom) if dossier is None else dossier,
        options, options_reprise=_options_reprise(args),
    )  # fmt: skip


def _lignes_items(dossier: Path) -> list[dict[str, Any]]:
    """Les lignes (objets JSON) des exports d'une passe : `items.jsonl` s'il existe (faux lanceur, banc), sinon
    chaque `<collection>.jsonl` exporté (jamais `nouveautes.jsonl`) ; vide s'il n'y en a aucun."""
    if (dossier / "items.jsonl").is_file():
        fichiers = [dossier / "items.jsonl"]
    elif dossier.is_dir():
        fichiers = sorted(p for p in dossier.glob("*.jsonl") if p.name != "nouveautes.jsonl")
    else:
        fichiers = []
    lignes: list[dict[str, Any]] = []
    for chemin in fichiers:
        for texte in chemin.read_text(encoding="utf-8").splitlines():
            if not texte.strip():
                continue
            try:
                ligne = json.loads(texte)
            except ValueError:
                continue
            if isinstance(ligne, dict):
                lignes.append(ligne)
    return lignes


def _resultat_de_source(source: Any, bilan: Any) -> Any:
    """Ce qu'une passe de source a rendu pour `multisource` : le code (0 seulement si la passe est terminée avec des
    données), les pages demandées, les lignes lues et la raison (le seuil, l'alerte ou « aucune donnée »). Une
    passe arrêtée sur le seuil de volume n'est pas retenue : la source suivante est essayée."""
    from ...multisource import ResultatSource

    pages = int((bilan.resume.get("pages") or {}).get("faites", 0))
    if bilan.statut == "budget":
        return ResultatSource(
            source.nom, 1, pages, None, f"à son seuil, laissée ({pages} page{'s' if pages > 1 else ''})"
        )
    if bilan.statut == "terminee" and bilan.code == 0:
        lignes = _lignes_items(bilan.dossier_passe)
        if lignes:
            return ResultatSource(source.nom, 0, pages, lignes, "")
        return ResultatSource(source.nom, 1, pages, None, "aucune donnée")
    if bilan.arret:
        raison = str(bilan.arret.get("detail") or bilan.statut)
    else:
        raison = bilan.statut
    return ResultatSource(source.nom, 1, pages, None, raison[:200])


def _lancer_les_sources(
    args: argparse.Namespace,
    reglages: Reglages,
    chemin: Path,
    recette: Any,
    texte: str,
    hotes_en_plus: tuple[str, ...],
    *,
    hasard: bool = False,
) -> int:
    """`sources:` dans la recette : une seule commande multi-source. Chaque source est récoltée par le même parcours
    (même processus), dans l'ordre de `sources.selectionner`, avec un seul budget de volume par hôte (`Options.budget` :
    chaque page demandée y est comptée ; avant la page suivante, `choisir_source` décide et la source à son seuil
    s'arrête, la suivante étant essayée) ; les sources retenues sont recoupées (`boucle.lancer_sources`).

    `--budget FICHIER.json` : le budget se relit avant la première source (les mesures encore dans la fenêtre, à
    l'horloge murale ; un fichier illisible est refusé, code 2, avant toute page, jamais remplacé) et s'écrit à la fin
    (écriture atomique, même si aucune source ne rend de données ou sur un échec de lecture) ; les plafonds, la fenêtre
    et la marge restent ceux de la recette d'aujourd'hui."""
    from ...boucle import budget_des_sources, lancer_sources, ordre_des_sources, plan_des_sources
    from ...hotes import correspond
    from ...multisource import PlanInvalide, ResultatSource
    from ...recettes import RecetteInvalide
    from ...sources import BudgetIllisible, charger_budget, sauver_budget

    try:
        plan = plan_des_sources(recette, chemin)
    except PlanInvalide as erreur:
        raise RefusParcours(f"sources de la recette : {erreur}") from erreur
    budget = budget_des_sources(plan)
    ordre = ordre_des_sources(plan)
    fichier_budget = Path(args.budget) if getattr(args, "budget", None) is not None else None
    if fichier_budget is not None:
        try:
            repris = charger_budget(fichier_budget, budget)
        except BudgetIllisible as erreur:
            raise RefusParcours(f"budget illisible : {erreur}") from erreur
        if repris:
            print(f"Budget relu : {repris} événement(s) encore dans la fenêtre.")
    dossier_base = _dossier(args, recette.nom)
    godmode = getattr(args, "godmode", False)

    def lancer_une(source: Any) -> Any:
        try:
            recette_source, texte_source = _lire_recette(Path(source.recette), sans_autorisation=godmode)
        except RecetteInvalide as erreur:
            return ResultatSource(source.nom, 1, 0, None, str(erreur).splitlines()[0][:200])
        if recette_source.sources:  # une source ne déclare pas elle-même des sources : pas de commande dans la commande
            return ResultatSource(source.nom, 1, 0, None, "sa recette déclare elle-même `sources:` : refusée")
        if not correspond(source.hote, recette_source.hotes):
            return ResultatSource(source.nom, 1, 0, None, f"hôte déclaré {source.hote} hors des hôtes de sa recette")
        recette_source = recette_elargie(recette_source, hotes_en_plus)
        defis_source = _defis_de_la_ligne(args, recette_source)
        # Le choix avant la page suivante porte sur les sources depuis celle-ci : la bascule vise la suivante.
        depuis = next((tuple(c for c in ordre[i:]) for i, c in enumerate(ordre) if c.nom == source.nom), ordre)
        try:
            parcours = _construire_parcours(
                args, reglages, Path(source.recette), recette_source, texte_source, defis_source, hotes_en_plus,
                hasard=hasard, budget=budget, ordre_sources=depuis, source_courante=source.nom,
                dossier=dossier_base / source.nom,
            )  # fmt: skip
            parcours.verifier_avant_lancer()
            parcours.refuser_proxy_robots([proxy_masque_de(args.identite)] if args.identite else [])
        except RefusParcours as erreur:
            return ResultatSource(source.nom, 1, 0, None, str(erreur)[:200])
        bilan = parcours.lancer()
        return _resultat_de_source(source, bilan)

    if fichier_budget is None:
        return lancer_sources(plan, lancer_une, dossier_base, budget=budget, ecrire=print)
    code = 1
    try:
        code = lancer_sources(plan, lancer_une, dossier_base, budget=budget, ecrire=print)
    finally:
        try:
            sauver_budget(fichier_budget, budget)
        except OSError as erreur:
            print(f"Budget non écrit : {erreur}", file=sys.stderr)
            code = code or 1
    return code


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
        "--budget",
        metavar="FICHIER.json",
        help="garder le budget de volume par hôte d'une commande à l'autre dans ce fichier JSON (relu au début, écrit "
        "à la fin ; la recette doit déclarer `sources:`)",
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
