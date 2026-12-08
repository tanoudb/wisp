"""Compose un lot d'essai hors de git : la liste lue par Chrome d'un lot, les fiches lues en HTTP d'un autre.

    uv run python scripts/composer_lot.py --liste <lot A> --fiches <lot B> --essai <nom> --sortie <dossier neuf> \\
        --fiche <adresse> [--fiche <adresse> …]

Sert à rejouer hors ligne ce qu'un jour de défi (lot A : la recherche répond par un défi, Chrome lit la liste) aurait donné
avec les fiches d'un jour sans défi (lot B : les mêmes annonces, lues en HTTP). Ce n'est **pas** un lot réel : c'est un
montage, dit comme tel dans `COMPOSE.txt` à côté du lot.

- `<sortie>/<nom>/pages/` reprend les pages du lot A (`<lot A>/<nom>/pages/`), puis ajoute chaque `--fiche` prise dans le
  lot B (`<lot B>/<nom>/pages/`, réponse 2xx lue en HTTP) ; l'index les note `chrome` (page rendue, étape `essai M7`) : ce
  sont des réponses servies au navigateur. C'est l'index composé qui change : la règle du rejeu
  (`pages_gardees.Rejeu.trouver`) ne se relâche pas, une fiche indexée `http` reste refusée à un navigateur.
- Seules les adresses données par `--fiche` sont reprises (pas la page 2 d'une recherche, pas un sitemap).
- Aucun des deux lots n'est modifié ; un dossier de sortie qui existe est refusé ; un dossier dans le dépôt aussi (ces
  pages sont des données de tiers, jamais dans git).
- Aucune donnée n'est écrite ici : tous les chemins et toutes les adresses viennent des arguments.

Code de sortie : 0 fait, 2 usage ou refus (rien n'est écrit).
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path
from typing import Any

RACINE = Path(__file__).resolve().parent.parent
INDEX = "index.jsonl"
CHROME = "chrome"
ETAPE = "essai M7"


class Refus(Exception):
    """Un refus d'usage : le message dit pourquoi, rien n'est écrit."""


def _lire_index(pages: Path) -> list[dict[str, Any]]:
    chemin = pages / INDEX
    if not chemin.is_file():
        raise Refus(f"pas de {INDEX} dans {pages}")
    return [json.loads(ligne) for ligne in chemin.read_text(encoding="utf-8").splitlines() if ligne.strip()]


def _dans_le_depot(chemin: Path) -> bool:
    try:
        chemin.resolve().relative_to(RACINE)
    except ValueError:
        return False
    return True


def _entree_de_la_fiche(index: list[dict[str, Any]], adresse: str, pages: Path) -> dict[str, Any]:
    lues = [e for e in index if e.get("adresse") == adresse and e.get("moteur") == "http" and e.get("fichier")]
    if not lues:
        raise Refus(f"{adresse} : aucune lecture HTTP de cette adresse dans {pages}")
    for e in lues:
        statut = e.get("statut")
        if isinstance(statut, int) and 200 <= statut < 300:
            return e
    raise Refus(f"{adresse} : la lecture HTTP gardée n'est pas une réponse 2xx (statut {lues[0].get('statut')})")


def composer(liste: Path, fiches: Path, essai: str, sortie: Path, adresses: list[str]) -> list[dict[str, Any]]:
    """Écrit le lot composé et rend son index. Tout est contrôlé avant la première écriture."""
    if _dans_le_depot(sortie):
        raise Refus(f"{sortie} est dans le dépôt : un lot composé reste hors de git")
    if sortie.exists():
        raise Refus(f"{sortie} existe déjà : un lot composé n'écrase jamais rien")
    pages_liste, pages_fiches = liste / essai / "pages", fiches / essai / "pages"
    index = _lire_index(pages_liste)
    if not adresses:
        raise Refus("aucune --fiche : rien à ajouter")
    index_fiches = _lire_index(pages_fiches)
    reprises = [(adresse, _entree_de_la_fiche(index_fiches, adresse, pages_fiches)) for adresse in adresses]
    cible = sortie / essai / "pages"
    cible.mkdir(parents=True)
    for e in index:
        if e.get("fichier"):
            shutil.copyfile(pages_liste / e["fichier"], cible / e["fichier"])
    resultat = list(index)
    for adresse, source in reprises:
        n = len(resultat) + 1
        suffixe = Path(source["fichier"]).suffix
        nom = f"{n:03d}-essai-M7-fiche-{n}{suffixe}"
        shutil.copyfile(pages_fiches / source["fichier"], cible / nom)
        resultat.append({**source, "moteur": CHROME, "etape": ETAPE, "n": n, "fichier": nom})
    (cible / INDEX).write_text("\n".join(json.dumps(e, ensure_ascii=False) for e in resultat) + "\n", encoding="utf-8")
    (sortie / "COMPOSE.txt").write_text(
        "LOT COMPOSÉ, pas un lot réel.\n"
        f"Essai : {essai}\n"
        f"Pages de la liste (lues par Chrome) : {liste / essai / 'pages'}\n"
        f"Fiches (lues en HTTP, indexées comme des pages rendues par Chrome) : {pages_fiches}\n"
        f"Fiches reprises : {len(reprises)}\n",
        encoding="utf-8",
    )
    return resultat


def main(argv: list[str] | None = None) -> int:
    parseur = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parseur.add_argument("--liste", type=Path, required=True, help="le lot dont Chrome a lu la liste (lot A)")
    parseur.add_argument(
        "--fiches", type=Path, required=True, help="le lot dont les fiches ont été lues en HTTP (lot B)"
    )
    parseur.add_argument("--essai", required=True, help="le nom de l'essai, le même dans les deux lots")
    parseur.add_argument(
        "--sortie", type=Path, required=True, help="le dossier du lot composé (il ne doit pas exister)"
    )
    parseur.add_argument("--fiche", action="append", default=[], help="l'adresse d'une fiche à reprendre du lot B")
    args = parseur.parse_args(argv)
    try:
        index = composer(args.liste, args.fiches, args.essai, args.sortie, args.fiche)
    except Refus as refus:
        print(f"Refus : {refus}", file=sys.stderr)
        return 2
    print(f"Lot composé : {args.sortie} ({len(index)} pages dans l'index, {len(args.fiche)} fiches reprises)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
