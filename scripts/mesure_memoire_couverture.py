"""Couverture des actions pour l'évaluation hors ligne : lit les épisodes réels (vrai Chrome, moteur `auto`) que la
mesure de la mémoire défaillante a écrits à l'apprentissage de chaque unité, et écrit la section « couverture » du
document d'essai. Aucune estimation : des comptes.

    uv run python scripts/mesure_memoire_couverture.py outputs/essais/memoire-defaillante-AAAAMMJJ-HHMMSS
"""

# ruff: noqa: E501 — les phrases du document d'essai tiennent chacune sur une ligne

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from _sections import ecrire_section  # noqa: E402
from mesure_memoire import CRANS, DOCUMENT, RACINE  # noqa: E402


def couvertures(dossier: Path) -> dict[str, list[dict]]:
    """Par combinaison : le rapport de couverture de chaque unité (mémoire de son apprentissage)."""
    from wisp.memoire import base
    from wisp.memoire.qualite import Filtres, rapport

    sortie: dict[str, list[dict]] = defaultdict(list)
    for memoire in sorted(dossier.glob("*/graine-*/appris/memoire/sites.sqlite3")):
        combinaison = memoire.parents[3].name
        con = base.ouvrir(memoire, lecture_seule=True)
        try:
            sortie[combinaison].append(rapport(con, Filtres()).couverture)
        finally:
            con.close()
    return dict(sortie)


def synthese(par_combinaison: dict[str, list[dict]]) -> dict:
    """Par (combinaison, type de page) : effectifs par action sur toutes les unités, nombre d'unités où chaque action a
    été choisie au moins une fois, propension minimale."""
    lignes: dict[tuple[str, str], dict] = {}
    for combinaison, unites in par_combinaison.items():
        for couverture in unites:
            for case in couverture["cases"]:
                ligne = lignes.setdefault(
                    (combinaison, case["type_page"]),
                    {"effectifs": Counter(), "unites_avec": Counter(), "unites": 0, "propension_min": 1.0},
                )
                ligne["unites"] += 1
                ligne["effectifs"].update(case["effectifs"])
                ligne["unites_avec"].update(a for a, n in case["effectifs"].items() if n)
                ligne["propension_min"] = min(ligne["propension_min"], case["propension_min"] or 1.0)
    return lignes


def document(dossier: Path, par_combinaison: dict[str, list[dict]]) -> str:
    lignes = synthese(par_combinaison)
    unites = sum(len(u) for u in par_combinaison.values())
    cases = len(lignes)
    non_couvertes = [(c, t, a) for (c, t), ligne in sorted(lignes.items()) for a in CRANS if not ligne["effectifs"][a]]
    sortie = [
        "## D. Couverture des actions pour l'évaluation hors ligne",
        "",
        f"Source : les épisodes réels (vrai Chrome, moteur `auto`) écrits à l'apprentissage de {unites} unités de "
        f"`{dossier.relative_to(RACINE)}`. Des comptes seulement : rien n'est estimé.",
        "",
        "Colonnes : effectif de chaque action choisie, sur toutes les unités ; « unités » = nombre d'unités où chaque "
        "action a été choisie au moins une fois sur le nombre d'unités où le type de page existe ; propension minimale "
        "de la case (1,0 : l'action choisie l'était avec certitude).",
        "",
        "| Combinaison | Type de page | "
        + " | ".join(f"`{a}`" for a in CRANS)
        + " | Unités (par action) | Propension min |",
        "|---|---|" + "---|" * (len(CRANS) + 2),
    ]
    for (combinaison, type_page), ligne in sorted(lignes.items()):
        effectifs = " | ".join(str(ligne["effectifs"][a]) for a in CRANS)
        unites_avec = " / ".join(f"{ligne['unites_avec'][a]}/{ligne['unites']}" for a in CRANS)
        sortie.append(
            f"| `{combinaison}` | `{type_page}` | {effectifs} | {unites_avec} | {ligne['propension_min']:.1f} |".replace(
                ".", ","
            )
        )
    minimale = min((ligne["propension_min"] for ligne in lignes.values()), default=None)
    sortie += [
        "",
        f"- Propension minimale de l'ensemble : {str(minimale).replace('.', ',')}. Toutes les politiques de Wisp "
        "aujourd'hui (`regles-fixes`, `regles-memoire`) sont déterministes : aucun épisode n'a une propension "
        "inférieure à 1,0.",
        f"- Sur {cases} cases (combinaison, type de page), {len(non_couvertes)} couples (case, action) n'ont **aucun** "
        f"épisode : {', '.join(f'`{c}`/`{t}`/`{a}`' for c, t, a in non_couvertes) or 'aucun'}.",
        "",
        "**Conclusion.** Avec des règles déterministes, une action n'est tentée dans une case que lorsque les règles la "
        "choisissent. Une autre politique, qui choisirait dans une case une action jamais tentée (effectif 0 ci-dessus), "
        "est **non estimable** hors ligne : un estimateur par pondération pèse chaque épisode par la probabilité que la "
        "politique évaluée choisisse son action, divisée par la propension journalisée ; il lui faut une propension "
        "strictement positive pour chaque action que la politique évaluée peut choisir. Ici cette propension vaut 0 "
        "pour toute action jamais tentée (le rapport est indéfini) et aucune donnée ne dit ce qu'elle aurait donné. "
        "Dans une case où une seule action a été tentée (propension 1,0), seule la politique qui choisit cette action "
        "y est estimable. Évaluer hors ligne une autre politique demande d'abord des épisodes à propension strictement "
        "positive pour chaque action qu'elle pourrait choisir (une exploration, hors de cet essai).",
        "",
        "### Limites",
        "",
        "- Banc synthétique, deux combinaisons, un seul hôte par unité : la couverture d'un vrai site n'est pas mesurée.",
        "- Le test `tests/test_memoire_couverture_banc.py` établit la même conclusion sur une passe réelle (propension 1,0, "
        "actions sans effectif).",
    ]
    return "\n".join(sortie)


def principal() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("dossier", type=Path)
    parser.add_argument("--document", type=Path, default=DOCUMENT)
    args = parser.parse_args()
    dossier = args.dossier.resolve()
    par_combinaison = couvertures(dossier)
    if not par_combinaison:
        print(f"Refus : aucune mémoire d'apprentissage dans {dossier}.")
        return 2
    ecrire_section(args.document, "couverture", document(dossier, par_combinaison))
    (dossier / "couverture.json").write_text(
        json.dumps(par_combinaison, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"Document : {args.document}")
    return 0


if __name__ == "__main__":
    raise SystemExit(principal())
