"""Collecte d'épisodes avec exploration journalisée, dans une mémoire à part, puis gel d'un instantané.

    uv run python scripts/collecte_exploration.py --mode simule --hotes 20 --jours 0-5 --epsilon 0.15 --graine 1 \
        --sortie outputs/essais/collecte-essai

Écrit `<sortie>/memoire/sites.sqlite3` (partition `banc` : jamais la mémoire de l'utilisateur) et gèle l'instantané
`collecte-g<graine>` (épisodes et décisions, empreinte commune). Seul le simulateur sans réseau est branché ici ; la
collecte avec le vrai moteur et un vrai Chrome sur le faux site est dans `scripts/mesure_decision.py`.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE / "src"))

from wisp.ia.banc import generer_hotes  # noqa: E402
from wisp.ia.collecte import Collecte, collecter  # noqa: E402
from wisp.memoire import base  # noqa: E402
from wisp.memoire.instantanes import geler  # noqa: E402
from wisp.memoire.qualite import Filtres  # noqa: E402


def lire_jours(texte: str) -> range:
    debut, _, fin = texte.partition("-")
    return range(int(debut), int(fin or debut) + 1)


def ecrire(collecte: Collecte, dossier: Path, nom: str):
    """Écrit la collecte dans la mémoire à part de `dossier` et gèle l'instantané `nom` ; rend son manifeste."""
    racine = dossier / "memoire"
    con = base.ouvrir(racine / "sites.sqlite3")
    try:
        for p in collecte.passes:
            if p.episodes:
                base.debut_passe(con, p.episodes[0].passe, p.episodes[0].mission, p.episodes[0].horodatage, False)
                base.fin_passe(con, p.episodes[0].passe, p.episodes[-1].horodatage)
        base.inserer(con, collecte.episodes)
        base.inserer_decisions(con, collecte.decisions)
        return geler(con, nom, Filtres(sources=("synthetique",)), racine=racine)
    finally:
        con.close()


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--mode", choices=("simule",), default="simule")
    p.add_argument("--hotes", type=int, default=20)
    p.add_argument("--premier-hote", type=int, default=0)
    p.add_argument("--jours", default="0-5")
    p.add_argument("--pages", type=int, default=40)
    p.add_argument("--epsilon", type=float, default=0.15)
    p.add_argument("--graine", type=int, default=1)
    p.add_argument("--sortie", required=True)
    args = p.parse_args(argv)
    hotes = generer_hotes(args.graine, args.hotes, premier=args.premier_hote)
    collecte = collecter(hotes, lire_jours(args.jours), pages=args.pages, epsilon=args.epsilon, graine=args.graine)
    manifeste = ecrire(collecte, Path(args.sortie), f"collecte-g{args.graine}")
    print(f"{len(collecte.episodes)} épisodes, {len(collecte.decisions)} décisions ; instantané {manifeste.nom} "
          f"(empreinte {manifeste.empreinte}, décisions {manifeste.empreinte_decisions or 'aucune'}).")  # fmt: skip
    return 0


if __name__ == "__main__":
    sys.exit(main())
