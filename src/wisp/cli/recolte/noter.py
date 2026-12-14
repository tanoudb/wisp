"""`wisp recolte noter <nom> --verite FICHIER.jsonl` : une récolte contre une vérité connue.

`noter_recolte` compare les enregistrements récoltés (par la clé de la recette) à la vérité : retrouvés, exacts, en
trop ; `_noter` applique `--seuil` (0 à 1) et rend le code 1 sous le seuil. `_lire_verite` lit le JSON Lines (une
ligne par enregistrement attendu), `_cles_par_collection` dit les champs de la clé de chaque collection.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from ...etat import Etat
from ...parcours import RefusParcours
from ...recettes import Recette
from ...reglages import Reglages
from ..commun import (
    ALERTE,
    OK,
    _pourcent,
)
from ..options import (
    EPILOGUE,
    _ajouter_sortie,
    _formatter,
)
from .etat_de_passe import _passe_de, _recette_de_la_passe


def _cles_par_collection(recette: Recette) -> dict[str, list[str]]:
    """Les champs qui font la clé de chaque collection de la recette."""
    cles: dict[str, list[str]] = {}
    for page in recette.pages.values():
        for regle in page.enregistrements:
            cles[regle.collection] = list(regle.cle)
    return cles


def _lire_verite(chemin: Path) -> list[dict[str, Any]]:
    """Le JSON Lines de vérité : une ligne par enregistrement attendu, `collection` + les champs attendus."""
    try:
        lignes = chemin.read_text(encoding="utf-8").splitlines()
    except OSError as erreur:
        raise RefusParcours(f"vérité introuvable ou illisible : {chemin} ({erreur})") from erreur
    verite: list[dict[str, Any]] = []
    for rang, ligne in enumerate(lignes, 1):
        if not ligne.strip():
            continue
        try:
            donnees = json.loads(ligne)
        except ValueError as erreur:
            raise RefusParcours(f"vérité : ligne {rang} n'est pas du JSON ({erreur})") from erreur
        if not isinstance(donnees, dict) or not isinstance(donnees.get("collection"), str):
            raise RefusParcours(f"vérité : ligne {rang} : un objet avec une clé « collection » est attendu")
        verite.append(donnees)
    if not verite:
        raise RefusParcours(f"vérité vide : {chemin}")
    return verite


def noter_recolte(
    recoltes: dict[str, list[dict[str, Any]]], verite: list[dict[str, Any]], cles: dict[str, list[str]]
) -> dict[str, dict[str, Any]]:
    """Compare les enregistrements récoltés (par collection) à la vérité : combien d'enregistrements attendus sont
    retrouvés (par leur clé), combien de leurs champs sont exacts, combien d'enregistrements sont en trop. Un champ
    absent de la vérité n'est pas noté ; une valeur se compare telle quelle (type compris)."""
    notes: dict[str, dict[str, Any]] = {}
    for collection in sorted({v["collection"] for v in verite}):
        cle = cles.get(collection)
        if cle is None:
            raise RefusParcours(f"vérité : la collection « {collection} » n'existe pas dans la recette")
        attendus = [v for v in verite if v["collection"] == collection]
        absents = sorted({c for v in attendus for c in cle if c not in v})
        if absents:
            raise RefusParcours(f"vérité : la clé « {', '.join(absents)} » manque à des lignes de « {collection} »")
        trouves = {tuple(r.get(c) for c in cle): r for r in recoltes.get(collection, [])}
        retrouves = champs_attendus = champs_exacts = 0
        fautes: dict[str, int] = {}
        for attendu in attendus:
            recolte = trouves.get(tuple(attendu[c] for c in cle))
            champs = [c for c in attendu if c != "collection"]
            champs_attendus += len(champs)
            if recolte is None:
                continue
            retrouves += 1
            for champ in champs:
                if recolte.get(champ) == attendu[champ]:
                    champs_exacts += 1
                else:
                    fautes[champ] = fautes.get(champ, 0) + 1
        cles_attendues = {tuple(a[c] for c in cle) for a in attendus}
        notes[collection] = {
            "attendus": len(attendus),
            "retrouves": retrouves,
            "en_trop": sum(1 for k in trouves if k not in cles_attendues),
            "champs_attendus": champs_attendus,
            "champs_exacts": champs_exacts,
            "erreurs_par_champ": dict(sorted(fautes.items())),
        }
    return notes


def _noter(args: argparse.Namespace, reglages: Reglages) -> int:
    if not 0 < args.seuil <= 1:
        raise RefusParcours("--seuil : un nombre entre 0 (exclu) et 1")
    dossier, passe = _passe_de(args)
    recette, _ = _recette_de_la_passe(passe)
    verite = _lire_verite(Path(args.verite))
    etat = Etat(dossier / "etat.sqlite3")
    try:
        recoltes = {nom: etat.enregistrements(nom) for nom in etat.collections()}
    finally:
        etat.fermer()
    notes = noter_recolte(recoltes, verite, _cles_par_collection(recette))
    attendus = sum(n["attendus"] for n in notes.values())
    retrouves = sum(n["retrouves"] for n in notes.values())
    champs_attendus = sum(n["champs_attendus"] for n in notes.values())
    champs_exacts = sum(n["champs_exacts"] for n in notes.values())
    completude = retrouves / attendus
    exactitude = champs_exacts / champs_attendus if champs_attendus else None
    print(f"Notation de {passe['recette']} (passe {passe['numero']}) contre {args.verite}")
    print(f"  enregistrements {retrouves}/{attendus} ({_pourcent(completude)})")
    for nom, n in notes.items():
        print(
            f"    {nom} {n['retrouves']}/{n['attendus']} · champs {n['champs_exacts']}/{n['champs_attendus']}"
            + (f" · {n['en_trop']} en trop" if n["en_trop"] else "")
            + (f" · erreurs {n['erreurs_par_champ']}" if n["erreurs_par_champ"] else "")
        )
    if exactitude is None:
        print("  champs : rien à comparer, ce n'est pas un succès")
    else:
        print(f"  champs {champs_exacts}/{champs_attendus} ({_pourcent(exactitude)})")
    mesures = {"enregistrements": completude, "champs": exactitude or 0.0}
    sous = [nom for nom, valeur in mesures.items() if valeur < args.seuil]
    if sous:
        print(f"Sous le seuil de {args.seuil * 100:.0f} % : {', '.join(sous)}.")
        return ALERTE
    print(f"Seuil de {args.seuil * 100:.0f} % atteint sur les enregistrements et les champs.")
    return OK


def _ajouter_noter(actions: Any) -> None:  # `add_subparsers()` : un sous-parser par action
    noter = actions.add_parser(
        "noter",
        formatter_class=_formatter,
        help="comparer une récolte à une vérité connue",
        description="Compare les enregistrements d'une récolte à un fichier de vérité (JSON Lines, une ligne par "
        'enregistrement attendu : {"collection": "annonces", "reference": "A-001", "prix": 245000}). Les '
        "enregistrements se retrouvent par la clé de la recette ; les champs écrits dans la vérité sont comparés tels "
        "quels.",
        epilog=EPILOGUE,
    )
    noter.add_argument("nom", help="le nom de la récolte")
    noter.add_argument("--verite", required=True, metavar="FICHIER.jsonl", help="le fichier de vérité")
    noter.add_argument("--seuil", type=float, default=1.0, metavar="X", help="taux à atteindre, de 0 à 1 (défaut : 1)")
    _ajouter_sortie(noter)
