"""Les options partagées des parsers de `wisp` et la mise en forme de l'aide.

`EPILOGUE` et `_formatter` sont écrits une fois pour tous les parsers. Les options qui reviennent dans plusieurs
commandes : `--sortie` (`_ajouter_sortie`), `--defis oui|non`, `--sans-defis`, `--humain`, `--attente-humain`
(`_ajouter_defis`), `--robots` (`_ajouter_robots`), `--proxy-robots` et `--user-agent-robots`
(`_ajouter_proxy_robots`), `--cafile` (`_ajouter_magasin_ca`), `--sans-cache` (`_ajouter_lecture_robots`),
`--sans-memoire`, `--source`, `--exploration`, `--sans-modele`, `--cerveau` et `--sans-cerveau`
(`_ajouter_memoire`), `--sensible` (`_ajouter_sensible`), `--hote` (`_ajouter_hote`), `--pages-visite`, `--ecart`,
`--plage`, `--renouveler` et `--seuil-usure` (`_ajouter_rythme`). Chaque groupe décrit ses commandes dans son module.
"""

from __future__ import annotations

import argparse

from ..memoire.schema import SOURCES as SOURCES_MEMOIRE

EPILOGUE = """codes de sortie :
  0  tout s'est bien passé (récolte terminée ou limitée, état affiché, page lue, notation réussie)
  1  alerte ou arrêt : récolte arrêtée ou interrompue (l'état est gardé : `wisp recolte reprendre <nom>`),
     page non lue, notation sous le seuil, erreur inattendue
  2  erreur d'usage, refusée avant toute requête (option, recette, autorisation, robots.txt, verrou, récolte inconnue)
"""


def _formatter(prog: str) -> argparse.HelpFormatter:
    return argparse.RawDescriptionHelpFormatter(prog, max_help_position=34, width=110)


def _ajouter_sortie(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--sortie",
        metavar="DOSSIER",
        help="dossier de la récolte (défaut : outputs/recoltes/<nom> à la racine du dépôt)",
    )


def _ajouter_defis(parser: argparse.ArgumentParser, *, humain: bool = True) -> None:
    groupe = parser.add_argument_group("défis (la recette fixe la valeur de départ ; le clic est vrai par défaut)")
    groupe.add_argument(
        "--defis", choices=("oui", "non"), help="oui : le moteur clique la case d'un défi ; non : jamais"
    )
    groupe.add_argument("--sans-defis", action="store_true", help="comme --defis non")
    if humain:
        groupe.add_argument(
            "--humain",
            action="store_true",
            help="avec --defis non et une fenêtre visible : pause, une personne résout le défi, la récolte reprend",
        )
        groupe.add_argument(
            "--attente-humain", type=float, metavar="S", help="durée maximale de la pause, en secondes (300 par défaut)"
        )


def _ajouter_robots(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--robots",
        action="store_true",
        help="respecter robots.txt : pages interdites et `Crawl-delay` strict (chaque requête vers l'hôte, dès la "
        "première). Sans cette option, robots.txt est ignoré, comme Scrapling et Crawl4AI ; le ralentissement "
        "sur 429, 503 et `Retry-After` reste toujours actif. La recette peut le demander : `robots: {respecter: true}`",
    )


def _ajouter_proxy_robots(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--proxy-robots",
        metavar="http://HOTE:PORT",
        help="la sortie réseau de la lecture de robots.txt (jamais le proxy d'une identité) ; sans lui, la lecture "
        "sort directement, par la même adresse IP que la récolte. Remplace `robots.proxy` de la recette",
    )
    parser.add_argument(
        "--user-agent-robots",
        metavar="TEXTE",
        help="l'en-tête User-Agent de la lecture de robots.txt ; sans lui, celui de httpx (`python-httpx/<version>`), "
        "sans rien de propre à Wisp. Remplace `robots.user_agent` de la recette",
    )


def _ajouter_magasin_ca(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--cafile",
        metavar="FICHIER",
        help="le magasin de CA de la vérification TLS du cran HTTP et du lecteur de robots.txt (fichier PEM) ; sans "
        "lui, `WISP_CAFILE`, sinon celui du venv (`certifi`). La vérification n'est jamais coupée : un fichier absent, "
        "illisible ou sans certificat est refusé avant toute requête. L'emporte sur `cafile` de la recette",
    )


def _ajouter_lecture_robots(parser: argparse.ArgumentParser) -> None:
    """Le lecteur de robots.txt à part (profil, essai, brouillon) : sa sortie et son cache."""
    _ajouter_proxy_robots(parser)
    parser.add_argument(
        "--sans-cache",
        action="store_true",
        help="relire robots.txt même s'il est en cache sur disque (`robots.cache_h` heures)",
    )


def _ajouter_memoire(parser: argparse.ArgumentParser, *, source: bool = True) -> None:
    """La mémoire des sites (`docs/memoire.md`) : active par défaut, elle note chaque tentative sans rien changer."""
    parser.add_argument(
        "--sans-memoire",
        action="store_true",
        help="ne rien lire ni écrire dans la mémoire des sites (outputs/memoire/)",
    )
    if source:
        parser.add_argument(
            "--source",
            choices=SOURCES_MEMOIRE,
            help="provenance des épisodes notés (sinon : synthetique pour un hôte local, reel ailleurs)",
        )
    if source:
        parser.add_argument(
            "--exploration",
            type=float,
            metavar="EPSILON",
            help="collecte avec exploration journalisée (0 à 0,3) ; refusée hors faux site, laboratoire local et "
            "sites de experiences/sites-autorises.yaml",
        )
        parser.add_argument(
            "--sans-modele", action="store_true", help="aucun modèle appris, même actif : règles fixes et de mémoire"
        )
    regles = parser.add_mutually_exclusive_group()
    regles.add_argument(
        "--cerveau",
        dest="cerveau",
        action="store_const",
        const=True,
        help="règles de mémoire actives : cran de départ et ralentissement tirés des faits (l'emporte sur la recette)",
    )
    regles.add_argument(
        "--sans-cerveau",
        dest="cerveau",
        action="store_const",
        const=False,
        help="règles de mémoire coupées, même si la recette dit `cerveau: true`",
    )


def _ajouter_sensible(parser: argparse.ArgumentParser) -> None:
    """Mission sensible (`docs/memoire.md`) : rien n'est écrit dans la mémoire partagée, qui n'est que lue."""
    parser.add_argument(
        "--sensible",
        nargs="?",
        const="",
        metavar="NOM",
        help="mission sensible : mémoire à part (outputs/memoire/sensible/<NOM>.sqlite3, nom tiré au hasard sans NOM), "
        "la mémoire partagée n'est que lue",
    )


def _ajouter_hote(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--hote",
        action="append",
        default=[],
        metavar="NOM",
        help="un hôte de plus pour cette commande (`exemple.fr` ou `*.exemple.fr` : tous ses sous-domaines) ; "
        "répétable ; le fichier de la recette n'est pas modifié",
    )


def _ajouter_rythme(parser: argparse.ArgumentParser) -> None:
    groupe = parser.add_argument_group("rythme et renouvellement des identités (avec --identites seulement)")
    groupe.add_argument("--pages-visite", type=int, metavar="N", help="pages par visite (défaut : l'ordonnanceur)")
    groupe.add_argument("--ecart", type=float, metavar="MIN", help="écart entre deux visites, en minutes")
    groupe.add_argument("--plage", metavar="A-B", help="plage horaire des visites, ex. 8-23 ; 0-24 : à toute heure")
    groupe.add_argument(
        "--renouveler",
        type=int,
        metavar="N",
        help="remplacer une identité bannie ou retirée par une neuve, N fois au plus par récolte (0 : jamais ; "
        "clé `renouvellement` de la recette)",
    )
    groupe.add_argument(
        "--seuil-usure",
        type=float,
        metavar="S",
        help="score d'usure à partir duquel une identité est retirée avant d'être bannie (100 par défaut)",
    )
