"""Mesure de contrôle de la consolidation C2 : C1 à C9 avec le simulateur calibré et le jeu de test sans lien fournisseur-famille.

Protocole écrit d'avance : `docs/ia/objectifs-et-metriques-v3.md` (aucun seuil changé). Trois étapes, chacune sous 10 minutes :

    uv run python scripts/mesure_decision_calibre.py geler          # entraîne, écrit le gel (à commiter AVANT la suite)
    uv run python scripts/mesure_decision_calibre.py cellule A      # puis B, C, D (hôtes tirés depuis le gel)
    uv run python scripts/mesure_decision_calibre.py rapport        # assemble docs/essais/decision-partie2-calibre-<date>.md

Les quatre cellules : A = ancien simulateur, fournisseur lié à la famille ; B = ancien, indépendant ; C = calibré, lié ;
D = calibré, indépendant (la mesure demandée). Mêmes hôtes, mêmes graines (501 à 505), hôtes d'évaluation 235 à 264.
Aucun réseau. Les JSON bruts vont dans `outputs/essais/` (ignoré par git).
"""

# ruff: noqa: E501 — textes de rapport et tableaux

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from datetime import date
from pathlib import Path
from types import SimpleNamespace

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from mesure_decision_hors_ligne import mesurer_graine  # noqa: E402
from mesure_decision_rapport import construire  # noqa: E402

from wisp.ia.banc import generer_hotes_apres_gel  # noqa: E402
from wisp.ia.calibration import ANCIENNE, CHEMIN_TABLE, charger  # noqa: E402
from wisp.ia.independance import khi2_independance  # noqa: E402
from wisp.memoire.producteur import commit_de_wisp  # noqa: E402

GRAINES = range(501, 506)
PREMIER_HOTE, NOMBRE_HOTES = 235, 30
EPSILON, PAGES = 0.15, 40
CELLULES = {  # nom → (simulateur, fournisseur)
    "A": ("ancienne", "lie"), "B": ("ancienne", "independant"), "C": ("calibree", "lie"), "D": ("calibree", "independant"),
}  # fmt: skip
DATE = date.today().isoformat()
GEL = RACINE / "docs" / "essais" / f"gel-calibre-{DATE}.json"
SORTIE = RACINE / "outputs" / "essais"
RAPPORT = RACINE / "docs" / "essais" / f"decision-partie2-calibre-{DATE}.md"


def _calibration(nom: str):
    return ANCIENNE if nom == "ancienne" else charger()


def _empreinte_commune(poids: dict) -> str:
    return "sha256:" + hashlib.sha256(json.dumps(poids, sort_keys=True).encode("utf-8")).hexdigest()


def geler() -> int:
    """Entraîne les modèles (les deux simulateurs, les cinq graines) et écrit leurs empreintes. Rien n'est évalué."""
    if GEL.exists():
        print(f"Le gel existe déjà ({GEL}) : il ne se refait pas.")
        return 2
    from mesure_decision_hors_ligne import entrainer

    poids: dict[str, dict[str, dict[str, str]]] = {}
    for nom in ("ancienne", "calibree"):
        poids[nom] = {}
        for g in GRAINES:
            _, variantes = entrainer(g, EPSILON, PAGES, _calibration(nom))
            poids[nom][str(g)] = {k: v.empreinte_poids() for k, v in variantes.items() if hasattr(v, "empreinte_poids")}
    gel = {
        "date": DATE, "commit": commit_de_wisp(), "graines": list(GRAINES), "epsilon": EPSILON, "pages": PAGES,
        "entrainement": "hôtes 0 à 59, jours 0 à 2",
        "table_de_calibration_sha256": "sha256:" + hashlib.sha256(CHEMIN_TABLE.read_bytes()).hexdigest(),
        "poids": poids, "empreinte_commune": _empreinte_commune(poids),
    }  # fmt: skip
    GEL.write_text(json.dumps(gel, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"gel écrit : {GEL}\nempreinte commune : {gel['empreinte_commune']}")
    return 0


def _lire_gel() -> dict:
    if not GEL.is_file():
        raise SystemExit("Pas de gel : `geler` d'abord, puis le commiter, avant de tirer les hôtes de test.")
    gel = json.loads(GEL.read_text(encoding="utf-8"))
    if _empreinte_commune(gel["poids"]) != gel["empreinte_commune"]:
        raise SystemExit("Le fichier de gel a été modifié : l'empreinte commune ne correspond plus aux poids.")
    return gel


def _hotes(gel: dict, fournisseur: str):
    return generer_hotes_apres_gel(
        gel["empreinte_commune"], NOMBRE_HOTES, premier=PREMIER_HOTE, fournisseur=fournisseur
    )


def cellule(nom: str) -> int:
    gel = _lire_gel()
    simulateur, fournisseur = CELLULES[nom]
    hotes = _hotes(gel, fournisseur)
    lot = {"premier": PREMIER_HOTE, "nombre": NOMBRE_HOTES}
    args = SimpleNamespace(epsilon=EPSILON, pages=PAGES)
    debut = time.time()
    resultats = []
    for g in GRAINES:
        r = mesurer_graine(g, lot, EPSILON, PAGES, calibration=_calibration(simulateur), hotes_eval=hotes)
        if r["empreintes_variantes"] != gel["poids"][simulateur][str(g)]:
            raise SystemExit(
                f"graine {g} : les poids ne sont pas ceux du gel — le modèle évalué n'est pas le modèle gelé."
            )
        resultats.append(r)
    pooled = construire(resultats, lot_nom=f"calibre-{nom}", premier=PREMIER_HOTE, nombre=NOMBRE_HOTES, args=args)
    khi2 = khi2_independance([(h.famille, h.fournisseur) for h in hotes])
    SORTIE.mkdir(parents=True, exist_ok=True)
    chemin = SORTIE / f"calibre-{nom}-{DATE}.json"
    chemin.write_text(
        json.dumps(
            {
                "cellule": nom,
                "simulateur": simulateur,
                "fournisseur": fournisseur,
                "commit": commit_de_wisp(),
                "duree_s": time.time() - debut,
                "khi2": khi2,
                "criteres": pooled["criteres"],
                "lignes": pooled["lignes"],
                "resultats": resultats,
            },
            indent=1,
            default=str,
            ensure_ascii=False,
        ),  # fmt: skip
        encoding="utf-8",
    )
    for code, c in pooled["criteres"].items():
        print(f"{nom} {code} : {'tenu' if c['tenu'] else 'non tenu'} — {c['chiffre']}")
    print(f"khi2 famille × fournisseur : {khi2}\nJSON brut : {chemin}")
    return 0


def _f(v: float, d: int = 3, signe: bool = False) -> str:
    return f"{v:+.{d}f}".replace(".", ",") if signe else f"{v:.{d}f}".replace(".", ",")


def _cle(c: dict, code: str) -> str:
    """Le chiffre clé d'un critère, pour le tableau côte à côte."""
    if code == "C1":
        m = c["C1"]["mesures"]["frequence_hote_en_ligne"]
        return f"{_f(100 * m['gain_relatif'], 1, True)} % [{_f(m['ic95'][0], 3, True)} ; {_f(m['ic95'][1], 3, True)}]"
    if code == "C4":
        e, r = c["C4"]["ecart_hasard"], c["C4"]["ecart_regles_fixes"]
        return (
            f"au hasard {_f(e['valeur'], 6, True)} [{_f(e['ic95'][0], 6, True)} ; {_f(e['ic95'][1], 6, True)}] "
            f"({'établi' if e['etabli'] else 'non établi'}) ; aux règles fixes {_f(r['valeur'], 6, True)} "
            f"[{_f(r['ic95'][0], 6, True)} ; {_f(r['ic95'][1], 6, True)}] ({'établi' if r['etabli'] else 'non établi'})"
        )
    morceaux = [m.strip() for m in c[code]["chiffre"].split(";")]
    return " ; ".join(morceaux[:2] if code == "C2_simulateur" else morceaux[:1])


def _lecture(cel: dict) -> list[str]:
    """Les phrases de lecture, calculées sur les chiffres (rien n'est écrit à la main)."""
    e = {n: cel[n]["criteres"]["C4"] for n in "ABCD"}
    c1 = {n: cel[n]["criteres"]["C1"]["mesures"]["frequence_hote_en_ligne"]["gain_relatif"] for n in "ABCD"}
    non_tenus = {n: [k for k, v in cel[n]["criteres"].items() if not v["tenu"]] for n in "ABCD"}
    h = {n: e[n]["ecart_hasard"] for n in "ABCD"}
    r = {n: e[n]["ecart_regles_fixes"] for n in "ABCD"}
    p = lambda n: _f(100 * c1[n], 1, True)  # noqa: E731
    return [
        "## 5. Lecture (calculée sur les chiffres ci-dessus)", "",
        f"- **Critères non tenus** : A {non_tenus['A'] or 'aucun'}, B {non_tenus['B'] or 'aucun'}, C {non_tenus['C'] or 'aucun'}, **D {non_tenus['D'] or 'aucun'}**.",
        f"- **Effet des coûts mesurés** (A → C, B → D) : écart au hasard {_f(h['A']['valeur'], 6, True)} → {_f(h['C']['valeur'], 6, True)} (jeu lié) et "
        f"{_f(h['B']['valeur'], 6, True)} → {_f(h['D']['valeur'], 6, True)} (jeu indépendant) ; écart aux règles fixes {_f(r['A']['valeur'], 6, True)} → {_f(r['C']['valeur'], 6, True)} "
        f"(divisé par {_f(r['A']['valeur'] / r['C']['valeur'], 1)}). Gain de C1 : {p('A')} % → {p('C')} % ; cause non élucidée ici (le cran `rapide` insuffisant rend maintenant toujours « défi »).",
        f"- **Effet du jeu sans lien** (A → B, C → D) : écart au hasard {_f(h['A']['valeur'], 6, True)} → {_f(h['B']['valeur'], 6, True)} et {_f(h['C']['valeur'], 6, True)} → {_f(h['D']['valeur'], 6, True)} ; "
        f"gain C1 {p('A')} % → {p('B')} % et {p('C')} % → {p('D')} %. Dans ce banc, retirer le lien fournisseur-famille du jeu de test change peu les résultats.",
        f"- **L'écart au hasard reste minuscule** : {_f(h['D']['valeur'], 6, True)} par page en D (IC95 [{_f(h['D']['ic95'][0], 6, True)} ; {_f(h['D']['ic95'][1], 6, True)}]), sur un `J` d'environ 0,98. "
        "Il est établi (intervalle au-dessus de 0) mais cela ne dit pas qu'il est utile : c'est l'objet du lot suivant (décomposition de la récompense).", "",
        "## 6. Ce qui n'est pas rejoué ou pas vérifié", "",
        "- Le modèle est entraîné dans le monde d'avant (fournisseur lié à la famille) dans les quatre cellules ; un modèle entraîné aussi sur un monde sans lien n'est pas mesuré ici.",
        "- Le jeu de 30 hôtes n'a pas la puissance de montrer une indépendance (effectifs attendus sous 5) ; le générateur est testé sur 3 000 hôtes.",
        "- La partie Chrome de C2 et C8 (suite de tests) : voir le journal et le rapport Chrome cité dans le journal.",
        "- Les limites de la calibration (navigateur sans mesure réelle, `navigateur-identite` extrapolé, limites de débit et bannissements non calibrés) sont dans `calibration-simulateur-2026-12-03.md`.", "",
    ]  # fmt: skip


def rapport() -> int:
    gel = _lire_gel()
    cel = {n: json.loads((SORTIE / f"calibre-{n}-{DATE}.json").read_text(encoding="utf-8")) for n in CELLULES}
    codes = ["C1", "C2_simulateur", "C3", "C4", "C5", "C6", "C7", "C9"]
    L = [
        f"# Mesure de contrôle de la consolidation C2 : simulateur calibré et jeu sans lien fournisseur-famille ({DATE})", "",
        "Document **écrit par** `scripts/mesure_decision_calibre.py` : les chiffres ne se retouchent pas à la main. Protocole écrit d'avance : "
        "`docs/ia/objectifs-et-metriques-v3.md` (commit antérieur à la mesure) ; critères et seuils C1 à C9 : `docs/ia/objectifs-et-metriques-v2.md`, **inchangés**. "
        "Le rapport `decision-partie2-2026-12-03.md` n'est pas touché : il reste la référence de l'ancien banc.", "",
        f"Commit de la mesure {cel['D']['commit']} ; hôtes d'évaluation {PREMIER_HOTE} à {PREMIER_HOTE + NOMBRE_HOTES - 1} ({NOMBRE_HOTES} hôtes, tirés depuis le gel, jamais lus), "
        f"graines {GRAINES[0]} à {GRAINES[-1]} ; entraînement hôtes 0 à 59, jours 0 à 2 (monde d'avant, fournisseur lié) ; évaluation jours 3 à 5 ; ε = {EPSILON} ; {PAGES} pages par passe.",
        f"Gel : empreinte commune `{gel['empreinte_commune'][:23]}…` (fichier `gel-calibre-{gel['date']}.json`, commité avant la mesure ; la mesure a vérifié que chaque poids réentraîné est identique à celui du gel).", "",
        "## 1. Quatre cellules, côte à côte", "",
        "| | fournisseur lié à la famille (comme avant) | fournisseur indépendant |", "|---|---|---|",
        "| **ancien simulateur** | A | B |", "| **simulateur calibré** | C | **D** (la mesure demandée) |", "",
    ]  # fmt: skip
    L += ["| Critère | Seuil | A | B | C | **D** |", "|---|---|---|---|---|---|"]
    seuils = {
        "C1": "gain ≥ 5 %, IC95 > 0",
        "C2_simulateur": "taux ≥ règles fixes et requêtes/page IC95 < 0",
        "C3": "≥ 90 %",
        "C4": "J > hasard et règles fixes",
        "C5": "0",
        "C6": "100 %",
        "C7": "p99 < 5 ms",
        "C9": "égalité",
    }
    for code in codes:
        ligne = [f"| {code} | {seuils[code]}"]
        for n in "ABCD":
            c = cel[n]["criteres"]
            ligne.append(f"{'tenu' if c[code]['tenu'] else '**NON TENU**'} : {_cle(c, code)}")
        L.append(" | ".join(ligne) + " |")
    L += ["", "C2 (partie Chrome) et C8 : voir la section 4.", ""]
    # Écart au hasard
    L += ["## 2. L'écart au hasard (valeur J), avec son intervalle", "",
          "Écart = `J` du modèle complet moins `J` de la politique au hasard, par page ; IC95 : bootstrap par hôtes, 2 000 tirages, graine 20261203. « Établi » : intervalle entièrement au-dessus de 0.", "",
          "| Cellule | Écart au hasard | IC95 | Établi | Écart aux règles fixes | IC95 | Établi |", "|---|---|---|---|---|---|---|"]  # fmt: skip
    for n in "ABCD":
        e, r = cel[n]["criteres"]["C4"]["ecart_hasard"], cel[n]["criteres"]["C4"]["ecart_regles_fixes"]
        L.append(
            f"| {n} | {_f(e['valeur'], 6, True)} | [{_f(e['ic95'][0], 6, True)} ; {_f(e['ic95'][1], 6, True)}] | {'oui' if e['etabli'] else 'non'} | {_f(r['valeur'], 6, True)} | [{_f(r['ic95'][0], 6, True)} ; {_f(r['ic95'][1], 6, True)}] | {'oui' if r['etabli'] else 'non'} |"
        )
    L += [
        "",
        "Référence, ancien banc sur d'autres hôtes (rapport `decision-partie2-2026-12-03.md`, lot final4) : écart au hasard +0,000095, IC95 [+0,000067 ; +0,000125].",
        "",
    ]
    # Décorrélation
    L += ["## 3. Test de décorrélation du jeu de test", "",
          "χ² d'indépendance famille × fournisseur, 4 degrés de liberté, seuil 13,277 (α = 0,01) fixé avant la mesure. Sur 30 hôtes les effectifs attendus sont sous 5 : test peu puissant ; "
          "le générateur est testé sur 3 000 hôtes par `tests/test_ia_independance.py`.", "",
          "| Jeu | Hôtes | χ² | Seuil | V de Cramér | Information mutuelle (nats) | Effectif attendu min. | Indépendant ? |", "|---|---|---|---|---|---|---|---|"]  # fmt: skip
    for n, nom in (("A", "lié (A, C)"), ("B", "indépendant (B, D)")):
        k = cel[n]["khi2"]
        L.append(
            f"| {nom} | {k['n']} | {_f(k['khi2'], 2)} | {_f(k['seuil'], 3)} | {_f(k['v_cramer'], 3)} | {_f(k['information_mutuelle_nats'], 3)} | {_f(k['effectif_attendu_min'], 1)} | {'oui' if k['independant'] else '**non**'} |"
        )
    # Détail
    L += ["", "## 4. Détail de chaque cellule (mêmes calculs que le rapport de référence)", ""]
    for n in "ABCD":
        simulateur, fournisseur = CELLULES[n]
        L += [
            f"### Cellule {n} : simulateur {simulateur}, fournisseur {'lié' if fournisseur == 'lie' else 'indépendant'}",
            "",
            f"Durée de la mesure {cel[n]['duree_s']:.0f} s.",
            "",
            *cel[n]["lignes"],
            "",
        ]
    L += _lecture(cel)
    RAPPORT.write_text("\n".join(L), encoding="utf-8")
    print(f"rapport : {RAPPORT}")
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sous = p.add_subparsers(dest="commande", required=True)
    sous.add_parser("geler")
    sous.add_parser("rapport")
    sous.add_parser("cellule").add_argument("nom", choices=tuple(CELLULES))
    a = p.parse_args(argv)
    return geler() if a.commande == "geler" else rapport() if a.commande == "rapport" else cellule(a.nom)


if __name__ == "__main__":
    sys.exit(main())
