"""Le groupe `wisp memoire` : lire, contrôler, figer, oublier et exporter la mémoire des sites (`docs/memoire.md`).

Aucune requête réseau : `_memoire_voir`, `_memoire_qualite`, `_memoire_geler`, `_memoire_oublier`,
`_memoire_exporter`, `_memoire_importer` et `_memoire_juger` lisent la base (`wisp.memoire.commandes`) et affichent
(JSON avec `--json`) ; la mémoire des méthodes (étape 8, `wisp.methodes_gardees`) se liste et s'oublie ici aussi
(`_memoire_methodes`, `_memoire_oublier_methodes`). `_ajouter_groupe_memoire` décrit la commande.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from .. import methodes_gardees
from ..memoire import commandes as commandes_memoire
from ..memoire.schema import SOURCES as SOURCES_MEMOIRE
from .commun import (
    OK,
    USAGE,
    _err,
    _json,
    _lignes_nettoyees,
    _pourcent,
)
from .options import (
    EPILOGUE,
    _formatter,
)


def _filtres_memoire(args: argparse.Namespace) -> Any:
    return commandes_memoire.filtres(args.source, args.hote, args.depuis, args.jusqu_a, args.mission)


def _action_de_memoire(args: argparse.Namespace) -> int:
    """Le groupe `wisp memoire` : 0 succès, 2 entrée invalide (refus écrit sur la sortie d'erreur)."""
    try:
        return {
            "voir": _memoire_voir,
            "qualite": _memoire_qualite,
            "geler": _memoire_geler,
            "oublier": _memoire_oublier,
            "exporter": _memoire_exporter,
            "importer": _memoire_importer,
            "juger": _memoire_juger,
            "methodes": _memoire_methodes,
            "oublier-methodes": _memoire_oublier_methodes,
        }[args.action](args)
    except (commandes_memoire.MemoireRefusee, commandes_memoire.InstantaneRefuse) as erreur:
        _err(f"Refus : {_lignes_nettoyees(str(erreur))}")
        return USAGE


def _memoire_methodes(args: argparse.Namespace) -> int:
    """Les méthodes gardées (étape 8) : jamais la recette ni les signatures, de quoi les reconnaître seulement."""
    memoire = methodes_gardees.Memoire()
    souvenirs = [
        s for s in memoire.lister() if not args.hote or s.hote == methodes_gardees.hote_de(f"http://{args.hote}")
    ]
    for ligne in memoire.avertissements_de_liste:
        _err(f"Attention : {_lignes_nettoyees(ligne)}")
    if args.json:
        print(_json([s.resume() for s in souvenirs]))
        return OK
    if not souvenirs:
        print(f"Aucune méthode gardée dans {memoire.racine}")
        return OK
    print(f"{len(souvenirs)} méthode(s) gardée(s) dans {memoire.racine}")
    for s in souvenirs:
        r = s.resume()
        cout = f" ; plan complet : {s.cout['secondes']:.1f} s" if s.cout.get("secondes") is not None else ""
        print(
            _lignes_nettoyees(
                f"  {s.hote} {s.forme} · champs {','.join(s.champs)} · méthode {s.methode} · {s.passes} passe(s) "
                f"· gardée le {s.maj[:10]} · clé {r['empreinte']}{cout}"
            )
        )
    return OK


def _memoire_oublier_methodes(args: argparse.Namespace) -> int:
    memoire = methodes_gardees.Memoire()
    hote = methodes_gardees.hote_de(f"http://{args.hote}")
    retirees = memoire.oublier(hote, empreinte=args.cle)
    if args.json:
        print(_json({"hote": hote, "methodes_retirees": retirees}))
        return OK
    print(_lignes_nettoyees(f"{retirees} méthode(s) oubliée(s) pour {hote}"))
    return OK


def _memoire_voir(args: argparse.Namespace) -> int:
    d = commandes_memoire.voir(args.hote)
    if args.json:
        print(_json(d))
        return OK
    effectifs = d["effectifs"]
    issues = ", ".join(f"{k} {v}" for k, v in effectifs["par_issue"].items()) or "aucune"
    lignes = [f"Hôte {d['hote']} : {effectifs['total']} épisode(s) (issues : {issues})"]
    for f in d["faits"]:
        lignes.append(
            f"  type « {f['type_page']} » (recette {f['empreinte_recette'][:19]}) : cran qui suffit "
            f"{f['cran_qui_suffit'] or 'aucun'} ; crans perdants : {', '.join(f['crans_perdants']) or 'aucun'} ; "
            f"limites {f['limites_recentes']}, défis {f['defis_recents']} ; dernier épisode il y a {f['age_j']:.1f} j"
        )
    if not d["faits"]:
        lignes.append("  aucun fait de moins de 30 jours")
    signales = d["derive"].get("signales") or []
    lignes.append(f"Dérive : {', '.join(map(str, signales)) if signales else 'rien de signalé'}")
    print(_lignes_nettoyees("\n".join(lignes)))
    return OK


def _memoire_qualite(args: argparse.Namespace) -> int:
    d = commandes_memoire.qualite(_filtres_memoire(args))
    if args.json:
        print(_json(d))
        return OK
    signales = d["derive"].get("signales") or []
    print(
        _lignes_nettoyees(
            f"{d['total']} épisode(s) ; défauts de schéma {d['defauts_schema']} ; doublons {d['doublons']} ; "
            f"valeurs hors bornes {d['valeurs_hors_bornes']} ; trajectoires incomplètes "
            f"{len(d['trajectoires_incompletes'])} ({_pourcent(d['taux_incompletes'])}) ; dérive : "
            f"{', '.join(map(str, signales)) if signales else 'rien de signalé'}"
        )
    )
    return OK


def _memoire_geler(args: argparse.Namespace) -> int:
    m = commandes_memoire.geler(args.nom, _filtres_memoire(args), avec_incompletes=args.avec_incompletes)
    print(
        _lignes_nettoyees(
            f"Instantané « {m['nom']} » (version {m['version']}) : {m['effectifs']['total']} épisode(s), empreinte "
            f"{m['empreinte']} ; trajectoires incomplètes exclues : {m['incompletes_exclues']}"
        )
    )
    return OK


def _memoire_oublier(args: argparse.Namespace) -> int:
    d = commandes_memoire.oublier(hote=args.hote, mission=args.mission)
    if args.json:
        print(_json(d))
        return OK
    print(
        _lignes_nettoyees(
            f"{d['episodes_retires']} épisode(s) retiré(s) ; instantanés réécrits : "
            f"{', '.join(d['instantanes_reecrits']) or 'aucun'} ; à réentraîner : "
            f"{', '.join(d['composants_a_reentrainer']) or 'rien'}"
        )
    )
    return OK


def _memoire_exporter(args: argparse.Namespace) -> int:
    objets = commandes_memoire.exporter(args.instantane, args.format, args.sensible)
    texte = "".join(json.dumps(o, ensure_ascii=True, sort_keys=True, separators=(",", ":")) + "\n" for o in objets)
    if args.sortie is None:
        sys.stdout.write(texte)
        return OK
    sortie = Path(args.sortie)
    temporaire = sortie.with_name(sortie.name + ".tmp")
    temporaire.write_text(texte, encoding="ascii")
    temporaire.replace(sortie)
    print(_lignes_nettoyees(f"{len(objets)} ligne(s) écrite(s) dans {sortie}"))
    return OK


def _memoire_importer(args: argparse.Namespace) -> int:
    bilan = commandes_memoire.importer(Path(args.fichier), source=args.source)
    print(_lignes_nettoyees(f"{bilan.lus} ligne(s) lue(s) : {bilan.ecrits} écrite(s), {bilan.doublons} doublon(s), "
                            f"{len(bilan.refuses)} refusée(s)."))  # fmt: skip
    for refus in bilan.refuses[:20]:
        print(_lignes_nettoyees(f"  {refus}"))
    return OK


def _memoire_juger(args: argparse.Namespace) -> int:
    d = commandes_memoire.juger(args.entrainement, args.evaluation)
    if args.json:
        print(_json(d))
        return OK
    e, v = d["entrainement"], d["evaluation"]
    lignes = [
        f"Entraînement : « {e['instantane']} » v{e['version']}, {e['effectif']} épisode(s), {', '.join(e['hotes'])}",
        f"Évaluation : « {v['instantane']} » v{v['version']}, {v['effectif']} épisode(s), {', '.join(v['hotes'])}",
    ]
    for nom, r in d["temoins"].items():
        lignes.append(f"  {nom} : perte log {r['perte_log']:.4f} ; Brier {r['brier']:.4f} ; jugés {r['effectif']}")
    print(_lignes_nettoyees("\n".join(lignes)))
    return OK


def _ajouter_filtres_memoire(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--source", action="append", choices=SOURCES_MEMOIRE, help="source des épisodes (répétable)")
    parser.add_argument("--hote", action="append", metavar="HÔTE", help="un hôte (répétable)")
    parser.add_argument("--depuis", metavar="AAAA-MM-JJ", help="épisodes à partir de cette date (heure locale)")
    parser.add_argument("--jusqu-a", dest="jusqu_a", metavar="AAAA-MM-JJ", help="épisodes jusqu'à cette date")
    parser.add_argument("--mission", action="append", metavar="NOM", help="une mission (répétable)")


def _ajouter_groupe_memoire(groupes: Any) -> None:
    memoire = groupes.add_parser(
        "memoire",
        formatter_class=_formatter,
        help="lire, contrôler, figer, oublier et exporter la mémoire des sites",
        description="La mémoire des sites (docs/memoire.md) : un épisode par tentative. Aucune requête réseau. Codes "
        "de sortie : 0 succès, 2 entrée invalide.",
        epilog=EPILOGUE,
    )
    actions = memoire.add_subparsers(dest="action", metavar="<action>", required=True)
    voir = actions.add_parser(
        "voir", formatter_class=_formatter, help="les faits, effectifs et la dernière dérive d'un hôte"
    )
    voir.add_argument("hote", metavar="HÔTE")
    voir.add_argument("--json", action="store_true", help="écrire en JSON")
    qualite = actions.add_parser(
        "qualite", formatter_class=_formatter, help="le rapport de qualité (défauts, incomplets, dérive)"
    )
    qualite.add_argument("--json", action="store_true", help="écrire en JSON")
    _ajouter_filtres_memoire(qualite)
    geler = actions.add_parser(
        "geler",
        formatter_class=_formatter,
        help="figer des épisodes dans un instantané (jamais réécrit à la main)",
        description="Fige les épisodes choisis dans outputs/memoire/instantanes/<nom>/ (épisodes triés, manifeste, "
        "empreinte SHA-256). Refuse un nom existant et tout épisode d'une mission sensible. Les trajectoires "
        "incomplètes sont exclues, sauf --avec-incompletes.",
    )
    geler.add_argument("nom", metavar="NOM")
    geler.add_argument("--avec-incompletes", action="store_true", help="garder les trajectoires incomplètes")
    _ajouter_filtres_memoire(geler)
    oublier = actions.add_parser(
        "oublier",
        formatter_class=_formatter,
        help="retirer un hôte ou une mission de la base et de chaque instantané",
    )
    portee = oublier.add_mutually_exclusive_group(required=True)
    portee.add_argument("--hote", metavar="HÔTE")
    portee.add_argument("--mission", metavar="NOM")
    oublier.add_argument("--json", action="store_true", help="écrire le bilan en JSON")
    methodes = actions.add_parser(
        "methodes",
        formatter_class=_formatter,
        help='lister les méthodes gagnantes gardées par les commandes `wisp "<demande>" <adresse>`',
        description="Les méthodes gardées après une commande réussie (docs/memoire.md, « La mémoire des méthodes ») : "
        "par site, forme d'adresse et champs demandés. Aucune requête réseau ; ni la recette ni les signatures ne "
        "sont affichées. Dossier : $WISP_METHODES, sinon ~/.local/state/wisp/methodes.",
    )
    methodes.add_argument("hote", metavar="HÔTE", nargs="?", help="ne montrer que ce site")
    methodes.add_argument("--json", action="store_true", help="écrire en JSON")
    oublier_methodes = actions.add_parser(
        "oublier-methodes",
        formatter_class=_formatter,
        help="oublier les méthodes gardées d'un site",
        description="Retire les méthodes gardées d'un site (toutes ses formes d'adresse), ou d'une seule avec --cle. "
        "La commande suivante refait le plan complet. N'efface rien d'autre (ni la mémoire des sites, ni les "
        "recettes).",
    )
    oublier_methodes.add_argument("hote", metavar="HÔTE")
    oublier_methodes.add_argument("--cle", metavar="EMPREINTE", help="une seule méthode (la clé de `methodes`)")
    oublier_methodes.add_argument("--json", action="store_true", help="écrire le bilan en JSON")
    exporter = actions.add_parser(
        "exporter",
        formatter_class=_formatter,
        help="exporter des épisodes ou des trajectoires en JSON Lines",
        description="Exporte en JSON Lines la mémoire partagée (sans aucune passe sensible) ou un instantané. "
        "`sequences` : une trajectoire par identité, hôte et passe, épisodes ordonnés par `sequence`, avec debut, "
        "fin, incomplete, version_schema, version_observation. --sensible <identifiant> : la mémoire privée de "
        "cette mission seulement.",
    )
    exporter.add_argument("--instantane", metavar="NOM", help="exporter cet instantané")
    exporter.add_argument("--format", choices=commandes_memoire.FORMATS, default="episodes")
    exporter.add_argument("--sortie", metavar="FICHIER.jsonl", help="écrire dans ce fichier (défaut : la sortie)")
    exporter.add_argument("--sensible", metavar="IDENTIFIANT", help="la mémoire privée de cette mission sensible")
    importer = actions.add_parser(
        "importer",
        formatter_class=_formatter,
        help="importer des épisodes d'un laboratoire (JSON Lines) dans la partition banc",
        description="Importe un fichier JSON Lines au format de `wisp memoire exporter`. Refuse le réel, les missions "
        "sensibles et les épisodes invalides ; ignore les doublons ; n'ouvre aucune connexion.",
    )
    importer.add_argument("fichier", metavar="FICHIER.jsonl")
    importer.add_argument("--source", choices=("labo", "synthetique", "rejeu"), default="labo")
    juger = actions.add_parser(
        "juger",
        formatter_class=_formatter,
        help="juger les témoins de fréquence (entraînement sur un instantané, évaluation sur un autre)",
        description="Entraîne les témoins de fréquence (globale, par hôte) sur le premier instantané et les juge sur "
        "le second (docs/ia/objectifs-et-metriques.md). Refuse deux instantanés qui partagent un hôte ou une période.",
    )
    juger.add_argument("entrainement", metavar="INSTANTANÉ_ENTRAÎNEMENT")
    juger.add_argument("evaluation", metavar="INSTANTANÉ_ÉVALUATION")
    juger.add_argument("--json", action="store_true", help="écrire en JSON")
