"""Le groupe `wisp mission` : créer, lister et lancer une mission gardée hors du dépôt (`wisp.mission`).

Une mission garde l'objectif (données, cible, rythme) hors du dépôt et le rend lisible ; elle ne donne aucun droit
(`autorisation` obligatoire) et le lancement passe par la même garde que `wisp "<demande>"`. Aucune requête à la
création. `_ajouter_groupe_mission` décrit la commande.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

from .. import mission as missions
from .commun import _json
from .options import (
    EPILOGUE,
    _formatter,
)


def _action_de_mission(args: argparse.Namespace) -> int:
    """Le groupe `wisp mission` : 0 succès, 2 mission invalide ou introuvable. Aucune requête ici."""
    try:
        if args.action == "creer":
            mission = missions.creer(
                args.objectif,
                args.adresse,
                autorisation=args.autorisation,
                nom=args.nom,
                intervalle_s=args.intervalle,
                pages_max=args.pages_max,
                robots=not args.sans_robots,
                sources=args.sources,
                repli=args.repli,
            )
            print(missions.resume(mission), end="")
            return 0
        if args.action == "lister":
            liste = missions.lister()
            if args.json:
                print(_json([mission.en_dict() for mission in liste]))
            else:
                for mission in liste:
                    print(f"{mission.nom:24} {mission.etat:10} {mission.adresse}  {mission.objectif}")
            return 0
        mission = missions.charger(args.nom)
        if args.action == "voir":
            print(_json(mission.en_dict()) if args.json else missions.resume(mission), end="")
            return 0
        return missions.lancer(mission, a_blanc=args.a_blanc)
    except missions.MissionInvalide as erreur:
        print(f"mission : {erreur}", file=sys.stderr)
        return 2


def _ajouter_groupe_mission(groupes: Any) -> None:
    mission = groupes.add_parser(
        "mission",
        formatter_class=_formatter,
        help="créer, lister et lancer une mission (objectif durable, cible autorisée)",
        description="Une mission garde l'objectif (données, cible, rythme) hors du dépôt et le rend lisible. Elle ne "
        "donne aucun droit : l'autorisation est obligatoire, et le lancement passe par la même garde que "
        '`wisp "<demande>"`. Dossier : $WISP_MISSIONS, sinon $XDG_STATE_HOME/wisp/missions, sinon '
        "~/.local/state/wisp/missions. Aucune requête à la création. Codes : 0 succès, 2 mission invalide.",
        epilog=EPILOGUE,
    )
    actions = mission.add_subparsers(dest="action", metavar="<action>", required=True)
    creer = actions.add_parser("creer", formatter_class=_formatter, help="écrire une mission")
    creer.add_argument("objectif", metavar='"<demande>"', help="ce qu'on veut lire (champs, entité)")
    creer.add_argument("adresse", metavar="URL", help="la cible, autorisée")
    creer.add_argument("--nom", help="nom de la mission (défaut : l'hôte)")
    creer.add_argument("--autorisation", required=True, metavar="TEXTE", help="de quel droit cette cible est lue")
    creer.add_argument("--intervalle", type=float, default=3600.0, metavar="S", help="secondes entre deux passes")
    creer.add_argument("--pages-max", type=int, metavar="N", help="pages au plus par passe")
    creer.add_argument("--sans-robots", action="store_true", help="ne pas respecter robots.txt")
    creer.add_argument("--sources", type=Path, metavar="FICHIER", help="plan multi-source (YAML)")
    creer.add_argument("--repli", metavar="TEXTE", help="route de repli si la cible bloque")
    lister = actions.add_parser("lister", formatter_class=_formatter, help="les missions écrites")
    lister.add_argument("--json", action="store_true", help="écrire en JSON")
    voir = actions.add_parser("voir", formatter_class=_formatter, help="une mission en détail")
    voir.add_argument("nom", metavar="NOM")
    voir.add_argument("--json", action="store_true", help="écrire en JSON")
    lancer = actions.add_parser("lancer", formatter_class=_formatter, help="lancer une passe de la mission")
    lancer.add_argument("nom", metavar="NOM")
    lancer.add_argument("--a-blanc", action="store_true", help="afficher la commande, ne rien lancer")
