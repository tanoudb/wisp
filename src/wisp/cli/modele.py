"""Le groupe `wisp modele` : entraîner, évaluer, activer et lister les modèles de décision (`docs/decision.md`).

Aucune requête réseau : `_modele_entrainer` écrit un candidat sur un instantané gelé, `_modele_evaluer` recalcule les
critères C1 à C9 (`docs/ia/objectifs-et-metriques-v2.md`) sur un autre instantané, `_modele_activer` rend une version
active, `_modele_lister` et `_modele_revenir` lisent le registre (`wisp.encodeurs.registre`, `wisp.ia.commandes`). Un
modèle entraîné n'est jamais actif sans évaluation et activation explicites.
"""

from __future__ import annotations

import argparse
from typing import Any

from ..ia import commandes as commandes_modele
from ..memoire import commandes as commandes_memoire
from .commun import (
    OK,
    USAGE,
    _err,
    _json,
    _lignes_nettoyees,
)
from .options import (
    EPILOGUE,
    _formatter,
)


def _action_de_modele(args: argparse.Namespace) -> int:
    """Le groupe `wisp modele` : 0 succès, 2 entrée invalide (refus écrit sur la sortie d'erreur)."""
    try:
        return {
            "entrainer": _modele_entrainer,
            "evaluer": _modele_evaluer,
            "activer": _modele_activer,
            "lister": _modele_lister,
            "revenir": _modele_revenir,
        }[args.action](args)
    except (commandes_modele.ModeleRefuse, commandes_memoire.InstantaneRefuse) as erreur:
        _err(f"Refus : {_lignes_nettoyees(str(erreur))}")
        return USAGE


def _modele_entrainer(args: argparse.Namespace) -> int:
    m = commandes_modele.entrainer(
        args.instantane, nom=args.nom, graine=args.graine, jour_de_coupure=args.jour_de_coupure
    )
    print(_lignes_nettoyees(
        f"Candidat « {m['nom']} » version {m['version']} ({m['nb_parametres']} paramètres, graine {m['graine']}). "
        "Il n'est pas actif : `wisp modele evaluer` puis `wisp modele activer`."
    ))  # fmt: skip
    return OK


def _graines(texte: str) -> range:
    debut, _, fin = texte.partition("-")
    try:
        return range(int(debut), int(fin or debut) + 1)
    except ValueError:
        raise commandes_modele.ModeleRefuse(f"graines illisibles : {texte!r} (ex. 1-5)") from None


def _modele_evaluer(args: argparse.Namespace) -> int:
    rapport = commandes_modele.evaluer(
        args.nom, args.version, args.instantane_eval, graines=_graines(args.graines), pages=args.pages, monde=args.monde
    )
    if args.json:
        print(_json(rapport))
        return OK
    for c in rapport["criteres"]:
        etat = "non mesuré" if c["tenu"] is None else "tenu" if c["tenu"] else "non tenu"
        print(_lignes_nettoyees(f"{c['code']}  {etat:<10}  {c['valeur']}  (seuil : {c['seuil']})"))
    print(_lignes_nettoyees(f"Verdict : {rapport['verdict']}" + "".join(f"\n  - {r}" for r in rapport["raisons"])))
    return OK  # un verdict « echoue » est un résultat, pas une erreur


def _modele_activer(args: argparse.Namespace) -> int:
    commandes_modele.activer(args.nom, args.version)
    print(f"Version active : {args.nom} {args.version}")
    return OK


def _modele_lister(args: argparse.Namespace) -> int:
    versions = commandes_modele.lister(args.nom)
    if args.json:
        print(_json(versions))
        return OK
    if not versions:
        print(f"Aucune version de « {args.nom} ».")
    for v in versions:
        verdict = v["verdict"] or "pas évalué"
        print(
            _lignes_nettoyees(f"{v['version']}  {v['statut']:<8}  {verdict:<10}  instantané {v['instantane']['nom']}")
        )
    return OK


def _modele_revenir(args: argparse.Namespace) -> int:
    print(f"Version active rétablie : {commandes_modele.revenir(args.nom)}")
    return OK


def _ajouter_groupe_modele(groupes: Any) -> None:
    modele = groupes.add_parser(
        "modele",
        formatter_class=_formatter,
        help="entraîner, lister et rétablir les modèles de décision",
        description="Les modèles de décision (docs/decision.md). Aucune requête réseau. Un modèle entraîné est un "
        "candidat : il n'est jamais actif sans évaluation et activation explicite. Codes de sortie : 0 succès, "
        "2 entrée invalide.",
        epilog=EPILOGUE,
    )
    actions = modele.add_subparsers(dest="action", metavar="<action>", required=True)
    entrainer = actions.add_parser(
        "entrainer", formatter_class=_formatter, help="entraîner un candidat sur un instantané gelé"
    )
    entrainer.add_argument("--instantane", required=True, metavar="NOM", help="l'instantané d'entraînement")
    entrainer.add_argument("--nom", default="decision-bandit", metavar="NOM")
    entrainer.add_argument("--graine", type=int, default=1)
    entrainer.add_argument(
        "--jour-de-coupure", type=int, default=None, metavar="J", help="n'entraîner que sur les jours avant J (banc)"
    )
    evaluer = actions.add_parser(
        "evaluer",
        formatter_class=_formatter,
        help="évaluer un candidat sur un instantané d'évaluation (hôtes et période absents de l'entraînement)",
        description="Recalcule C1, C3, C4, C5, C6, C7 et C9 (docs/ia/objectifs-et-metriques-v2.md), écrit "
        "rapport.json à côté du manifeste et affiche le verdict. Code 0 même si le verdict est « echoue ».",
    )
    evaluer.add_argument("nom")
    evaluer.add_argument("version")
    evaluer.add_argument("--instantane-eval", required=True, metavar="NOM")
    evaluer.add_argument("--graines", default="1-5", metavar="A-B", help="graines du rejeu (défaut : 1-5)")
    evaluer.add_argument("--pages", type=int, default=40, help="pages par passe du rejeu (défaut : 40)")
    evaluer.add_argument("--monde", type=int, default=1, help="graine du monde simulé des hôtes du banc (défaut : 1)")
    evaluer.add_argument("--json", action="store_true", help="écrire en JSON")
    activer = actions.add_parser(
        "activer",
        formatter_class=_formatter,
        help="rendre une version active (refusé sans rapport « passe » pour ces poids)",
    )
    activer.add_argument("nom")
    activer.add_argument("version")
    lister = actions.add_parser("lister", formatter_class=_formatter, help="les versions, leur statut et leur verdict")
    lister.add_argument("nom", nargs="?", default="decision-bandit")
    lister.add_argument("--json", action="store_true", help="écrire en JSON")
    revenir = actions.add_parser("revenir", formatter_class=_formatter, help="rétablir la version active précédente")
    revenir.add_argument("nom", nargs="?", default="decision-bandit")
