"""Le groupe `wisp recette` : un brouillon de recette écrit par un modèle local (`docs/recettes.md`).

`_proposer` lit UNE page de liste (et UNE fiche avec `--fiche`), demande au modèle local seulement des sélecteurs
(un appel, jamais d'autre serveur que la machine), écrit un BROUILLON (`autorisation` à remplir par un humain) et montre
ce que `recolte essayer` en tire ; `_lire_pour_proposer` lit les pages sous robots.txt, par le lecteur à part
(`wisp.robots_lecteur`). `_ajouter_groupe_recette` décrit la commande.
"""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from ..hotes import correspond, hotes_du_site
from ..parcours import (
    Moteur,
    RefusParcours,
    essayer,
    nettoyer,
)
from ..profil import signes_js
from ..recette_llm import MODELE_DEFAUT, POINT_DEFAUT, ClientOpenAI, ErreurLLM, PointRefuse, RecetteLLMEchec, proposer
from ..reglages import Reglages, outputs
from ..robots_lecteur import LecteurRobots
from . import moteurs
from .commun import (
    ALERTE,
    MOTEURS,
    _afficher_essai,
    _dire_sensible,
    _err,
    _hotes_de_la_ligne,
    _identifiant_sensible,
    _lignes_nettoyees,
    _recette_de_profil,
)
from .options import (
    EPILOGUE,
    _ajouter_hote,
    _ajouter_lecture_robots,
    _ajouter_magasin_ca,
    _ajouter_robots,
    _ajouter_sensible,
    _formatter,
)


def _ajouter_groupe_recette(groupes: Any) -> None:
    recette = groupes.add_parser(
        "recette",
        formatter_class=_formatter,
        help="faire écrire un brouillon de recette par un modèle local",
        description="Écrit un BROUILLON de recette avec un modèle local : un appel par site, aucun par page.",
        epilog=EPILOGUE,
    )
    proposition = recette.add_subparsers(dest="action", metavar="<action>", required=True).add_parser(
        "proposer",
        formatter_class=_formatter,
        help="proposer une recette pour un site à partir d'une page de liste (et d'une fiche)",
        description="Lit UNE page de liste (et UNE fiche avec --fiche) du site, demande au modèle local seulement des "
        "sélecteurs (un appel, jamais d'autre serveur que la machine), construit la recette (l'hôte est celui de "
        "l'adresse, jamais celui du modèle ; rythme courtois ; `autorisation` à remplir par un humain), la contrôle "
        "contre les pages lues et l'écrit en brouillon. Montre ce que `recolte essayer` en tire. Rien n'est récolté.",
        epilog=EPILOGUE,
    )
    proposition.add_argument("adresse", metavar="URL", help="une page de liste du site")
    proposition.add_argument("--fiche", metavar="URL", help="une page fiche du même site (les données s'y lisent)")
    proposition.add_argument(
        "--sortie",
        metavar="FICHIER.yaml",
        help="où écrire le brouillon (défaut : outputs/recettes-proposees/<nom>.yaml)",
    )
    proposition.add_argument("--ecraser", action="store_true", help="remplacer le fichier de sortie s'il existe")
    _ajouter_hote(proposition)
    proposition.add_argument(
        "--modele", default=MODELE_DEFAUT, metavar="NOM", help=f"identifiant du modèle ({MODELE_DEFAUT})"
    )
    proposition.add_argument(
        "--point",
        default=POINT_DEFAUT,
        metavar="URL",
        help=f"serveur compatible OpenAI, sur la machine ({POINT_DEFAUT})",
    )
    proposition.add_argument(
        "--moteur", choices=MOTEURS, default="http", help="moteur qui lit les pages (http par défaut)"
    )
    _ajouter_robots(proposition)
    _ajouter_magasin_ca(proposition)
    _ajouter_lecture_robots(proposition)
    _ajouter_sensible(proposition)


def _lire_pour_proposer(
    moteur: Moteur, adresses: list[str], respecter_robots: bool, lecteur: LecteurRobots
) -> list[str]:
    """Le HTML de chaque adresse (même hôte). Avec `--robots` : un robots.txt par origine, lu par le lecteur à part
    (jamais par le moteur) avant que le moteur ne s'ouvre ; puis une requête par page."""
    if respecter_robots:
        for adresse in adresses:
            chemin = urlsplit(adresse)
            robots = lecteur.lire(adresse).robots(lecteur.agent)  # un robots.txt par origine (cache compris)
            if robots.etat == "non lu":  # une page à la place du fichier : rien n'est lu, donc rien n'est permis
                raise RefusParcours(
                    f"robots.txt non lu (page de vérification, statut {robots.statut}) : {adresse} "
                    "(sans `--robots`, robots.txt est ignoré)"
                )
            if robots.etat == "inaccessible" or not robots.permis(
                chemin.path + (f"?{chemin.query}" if chemin.query else "")
            ):
                raise RefusParcours(
                    f"robots.txt ne permet pas cette page : {adresse} (sans `--robots`, robots.txt est ignoré)"
                )
    moteur.ouvrir()
    try:
        pages: list[str] = []
        for adresse in adresses:
            reponse = moteur.lire(adresse)
            if reponse.statut is None or not 200 <= reponse.statut < 300:
                raise RefusParcours(f"page non lue : {adresse} (statut {reponse.statut or 'aucune réponse'})")
            pages.append(reponse.html)
        return pages
    finally:
        moteur.fermer()


def _proposer(args: argparse.Namespace, reglages: Reglages) -> int:
    adresses = [args.adresse] + ([args.fiche] if args.fiche else [])
    for adresse in adresses:
        morceaux = urlsplit(adresse)
        if morceaux.scheme not in ("http", "https") or not morceaux.hostname or "'" in adresse or "\n" in adresse:
            raise RefusParcours(f"adresse http(s) complète attendue, reçu « {nettoyer(adresse)} »")
    en_plus = _hotes_de_la_ligne(args)
    perimetre = [*hotes_du_site(args.adresse), *en_plus]
    if args.fiche and not correspond(urlsplit(args.fiche).hostname or "", perimetre):
        raise RefusParcours(
            "la page fiche doit être sur le même hôte que la page de liste, ou l'un de ses sous-domaines "
            "(`--hote` pour un autre hôte)"
        )
    try:
        client = ClientOpenAI(args.point, args.modele)  # refuse tout autre serveur que la machine, avant tout réseau
    except PointRefuse as erreur:
        raise RefusParcours(str(erreur)) from erreur
    sortie = Path(args.sortie) if args.sortie else None
    if sortie is not None and sortie.exists() and not args.ecraser:
        raise RefusParcours(f"{sortie} existe déjà (`--ecraser` pour le remplacer)")
    _dire_sensible(_identifiant_sensible(args), ecrit=False)
    recette_profil = _recette_de_profil(args.adresse, en_plus)
    moteur = moteurs.construire_moteur(args.moteur, recette_profil, reglages)
    pages = _lire_pour_proposer(moteur, adresses, args.robots, moteurs._lecteur_de_la_ligne(args, recette_profil))
    signes = signes_js(pages[0])
    if signes.probable:
        _err(
            f"Attention : la page semble écrite par JavaScript ({', '.join(signes.signes)}) : "
            "essayer `--moteur navigateur`."
        )
    try:
        brouillon = proposer(
            args.adresse,
            pages[0],
            pages[1] if args.fiche else None,
            client=client,
            url_fiche=args.fiche,
            moteur=args.moteur,
            hotes_en_plus=en_plus,
        )
    except RecetteLLMEchec as erreur:
        _err(f"Aucun brouillon : {_lignes_nettoyees(str(erreur))}")
        return ALERTE
    except ErreurLLM as erreur:
        _err(f"Modèle local : {_lignes_nettoyees(str(erreur))}")
        return ALERTE
    if sortie is None:
        sortie = outputs() / "recettes-proposees" / f"{brouillon.recette.nom}.yaml"
    sortie.parent.mkdir(parents=True, exist_ok=True)
    sortie.write_text(brouillon.texte, encoding="utf-8")
    print(f"Brouillon écrit : {sortie}")
    print(
        f"Modèle {args.modele} : {brouillon.appels} appel(s), {brouillon.jetons} jetons de réponse, "
        f"{brouillon.duree_s:.1f} s. À relire, `autorisation` à remplir, avant de récolter."
    )
    for motif in brouillon.refus:
        print(nettoyer(f"Première réponse refusée : {motif}"))
    for alerte in brouillon.alertes:
        print(nettoyer(f"Alerte du contrôle : {alerte}"))
    code = _afficher_essai(essayer(brouillon.recette, None, args.adresse, type_page="liste", html=pages[0]))
    if args.fiche:
        print()
        code = max(
            code, _afficher_essai(essayer(brouillon.recette, None, args.fiche, type_page="fiche", html=pages[1]))
        )
    return code
