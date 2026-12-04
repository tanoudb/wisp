"""Mesure hors ligne de la décision apprise sur le simulateur (critères C1 à C9 de `objectifs-et-metriques-v2.md`).

    uv run python scripts/mesure_decision_hors_ligne.py --lot validation     # hôtes 60-74, graines 1-5 (réglages)
    uv run python scripts/mesure_decision_hors_ligne.py --lot final          # hôtes 75-104, graines 101-105 (UNE fois)
    uv run python scripts/mesure_decision_hors_ligne.py --lot final2         # hôtes 105-134, graines 201-205 (UNE fois,
                                                                             # après la revue de code)

Protocole (fixé d'avance) : entraînement sur les hôtes 0-59, jours 0-2 ; évaluation sur d'autres hôtes, jours 3-5 ;
mémoire initiale d'un hôte d'évaluation vide ; chaque graine refait collecte, entraînement et rejeu. Le lot `final` ne
se lit qu'une fois : le script refuse de le rejouer si son JSON existe (`--refaire` pour le dire explicitement).
Aucun réseau. Écrit un JSON brut dans `outputs/essais/` et la section du rapport `docs/essais/decision-partie2-<date>.md`.
"""

# ruff: noqa: E501 — textes de rapport et tableaux

from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
import time
from collections import defaultdict
from datetime import date
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from _sections_decision import ecrire_section  # noqa: E402
from mesure_decision_rapport import construire  # noqa: E402

from wisp.ia.ablations import VARIANTES, Compteur, RegleFixe, entrainer_variante, fenetre_c3, rejouer  # noqa: E402
from wisp.ia.banc import generer_hotes  # noqa: E402
from wisp.ia.bandit import BanditReference  # noqa: E402
from wisp.ia.collecte import collecter  # noqa: E402
from wisp.ia.contexte import ContexteV1  # noqa: E402
from wisp.ia.evaluation import (  # noqa: E402
    FrequenceGlobaleCran,
    FrequenceHoteAction,
    FrequenceHoteEnLigne,
    comparer,
    pertes_par_hote,
)
from wisp.ia.exploration import Exploration  # noqa: E402
from wisp.ia.jeux import echantillons_cran  # noqa: E402
from wisp.memoire.producteur import commit_de_wisp  # noqa: E402
from wisp.memoire.schema import CRANS  # noqa: E402

MONDE = 1  # la graine du monde : les hôtes 0..104 sont les mêmes pour tous les lots et toutes les graines
LOTS = {
    "validation": {"premier": 60, "nombre": 15, "graines": range(1, 6)},
    "final": {"premier": 75, "nombre": 30, "graines": range(101, 106)},
    # Lot de test neuf, après la revue de code : hôtes et graines jamais lus (ni 60-74/1-5, ni 75-104/101-105).
    "final2": {"premier": 105, "nombre": 30, "graines": range(201, 206)},
    # Lot de test neuf, après la seconde revue : hôtes et graines jamais lus (ni les lots précédents).
    "final3": {"premier": 135, "nombre": 30, "graines": range(301, 306)},
    # Lot de test neuf, après la troisième revue : hôtes et graines jamais lus (ni les lots précédents).
    "final4": {"premier": 165, "nombre": 30, "graines": range(401, 406)},
}
JOURS_ENTRAINEMENT, JOURS_EVALUATION = range(0, 3), range(3, 6)


# ── Le registre des lots finaux lus ───────────────────────────────────────────────────────────────────────────
# Un lot final ne se lit qu'une fois. Le registre est un fichier versionné (`docs/essais/lots-lus.json`), à un
# emplacement fixe : il reconnaît le lot par son nom ET par ses hôtes et graines, ni par la date ni par le dossier de
# sortie. (`WISP_LOTS_LUS` : un autre fichier, pour les tests.)
def chemin_registre() -> Path:
    return Path(os.environ.get("WISP_LOTS_LUS") or RACINE / "docs" / "essais" / "lots-lus.json")


def _lots_lus() -> list[dict]:
    chemin = chemin_registre()
    return json.loads(chemin.read_text(encoding="utf-8"))["lots"] if chemin.is_file() else []


def _entree(nom: str, lot: dict) -> dict:
    return {
        "nom": nom,
        "hotes": [lot["premier"], lot["premier"] + lot["nombre"] - 1],
        "graines": [min(lot["graines"]), max(lot["graines"])],
    }


def lot_deja_lu(nom: str, lot: dict) -> dict | None:
    """L'entrée du registre qui correspond à ce lot : même nom, ou hôtes et graines qui se recoupent."""
    if not nom.startswith("final"):
        return None
    voulu = _entree(nom, lot)
    for lu in _lots_lus():
        if lu["nom"] == nom:
            return lu
        hotes = lu["hotes"][0] <= voulu["hotes"][1] and voulu["hotes"][0] <= lu["hotes"][1]
        graines = lu["graines"][0] <= voulu["graines"][1] and voulu["graines"][0] <= lu["graines"][1]
        if hotes and graines:
            return lu
    return None


def noter_lot_lu(nom: str, lot: dict, jour: str) -> None:
    if not nom.startswith("final") or any(lu["nom"] == nom for lu in _lots_lus()):
        return
    chemin = chemin_registre()
    chemin.parent.mkdir(parents=True, exist_ok=True)
    lots = [*_lots_lus(), {**_entree(nom, lot), "lu_le": jour}]
    chemin.write_text(json.dumps({"lots": lots}, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")


GRAINE_BOOTSTRAP = 20261203
TIRAGES = 2000


def _par_hote_requetes(resultat) -> dict[str, list[float]]:
    sortie: dict[str, list[float]] = defaultdict(list)
    for p in resultat.passes:
        if p.pages:
            sortie[p.hote].append(p.requetes / p.pages)
    return sortie


def entrainer(g: int, epsilon: float, pages: int, calibration=None):
    """La collecte d'entraînement (hôtes 0 à 59, jours 0 à 2) et les variantes entraînées dessus."""
    train = collecter(
        generer_hotes(MONDE, 60, premier=0), JOURS_ENTRAINEMENT, pages=pages, epsilon=epsilon, graine=g,
        calibration=calibration,
    )  # fmt: skip
    return train, {nom: entrainer_variante(nom, train.episodes, train.decisions, g) for nom in VARIANTES}


def mesurer_graine(g: int, lot: dict, epsilon: float, pages: int, *, calibration=None, hotes_eval=None) -> dict:
    """`calibration` : les coûts du simulateur (défaut : la table versionnée) ; `hotes_eval` : les hôtes d'évaluation
    (défaut : ceux du monde d'avant, `generer_hotes(MONDE, ...)`)."""
    if hotes_eval is None:
        hotes_eval = generer_hotes(MONDE, lot["nombre"], premier=lot["premier"])
    train, variantes = entrainer(g, epsilon, pages, calibration)
    evaluation = collecter(
        hotes_eval, JOURS_EVALUATION, pages=pages, epsilon=epsilon, graine=g, calibration=calibration
    )
    contexte = ContexteV1()
    bandit: BanditReference = variantes["complet"]  # type: ignore[assignment]
    # ── C1 : prédiction en flux sur des hôtes jamais vus ───────────────────────────────────────────
    entr = echantillons_cran(train.episodes, contexte)
    globale = FrequenceGlobaleCran()
    globale.entrainer(entr)
    ech = echantillons_cran(evaluation.episodes, contexte)
    predicteurs = {
        "bandit": lambda e, passe: bandit.predire_echantillon(e),
        "frequence_hote_en_ligne": FrequenceHoteEnLigne(globale).predire,
        "frequence_hote_action": FrequenceHoteAction(globale).predire,
        "globale": globale.predire,
    }
    c1 = comparer(predicteurs, ech, reference="bandit", graine=GRAINE_BOOTSTRAP, tirages=TIRAGES)
    c1_blocs = {
        nom: {f"{h}@{g}": v for h, v in pertes_par_hote(predire, ech).items()} for nom, predire in predicteurs.items()
    }
    # ── C2, C3, C4, C5, C6 : rejeu sans exploration ────────────────────────────────────────────────
    rejeux, compteurs = {}, {}
    for nom, decideur in variantes.items():
        if nom == "regles_fixes":
            decideur = RegleFixe()
        compteurs[nom] = Compteur(decideur)
        rejeux[nom] = rejouer(
            hotes_eval, JOURS_EVALUATION, compteurs[nom], pages=pages, graine=g, calibration=calibration
        )
    complet = rejeux["complet"]
    politique_ecrite = [e for p in complet.passes for e in p.episodes if e.politique == "bandit-reference"]
    lignes = defaultdict(int)
    for p in complet.passes:
        for d in p.decisions:
            lignes[d.point] += 1
    # ── C7 : vitesse de la décision `cran` à trois actions ─────────────────────────────────────────
    contextes = [e.observation_contexte for e in ech][:2000]
    vitesse = {}
    for mode, permise in (("exploitation", False), ("exploration", True)):
        durees = []
        for i in range(2000):
            t = time.perf_counter()
            bandit.decider("cran", contextes[i % len(contextes)], CRANS, exploration_permise=permise)
            durees.append((time.perf_counter() - t) * 1000)
        durees.sort()
        vitesse[mode] = {"p99_ms": durees[int(0.99 * len(durees))], "mediane_ms": statistics.median(durees)}
    # ── C9 : reproductibilité ─────────────────────────────────────────────────────────────────────
    bis = entrainer_variante("complet", train.episodes, train.decisions, g)
    autre = entrainer_variante("complet", train.episodes, train.decisions, g + 1)
    # ── C5 : l'exploration ne sort jamais des hôtes autorisés ─────────────────────────────────────
    exploration = Exploration(0.3, g, {})
    base = None
    sorties_hors_hote = sum(
        exploration.choisir("cran", f"www.exemple-{i}.fr", base, CRANS) is not None for i in range(500)
    )
    return {
        "graine": g,
        "instantane_entrainement": train.empreinte,
        "instantane_evaluation": evaluation.empreinte,
        "echantillons": {"entrainement": len(entr), "evaluation": len(ech)},
        "nb_parametres": bandit.nb_parametres,
        "empreinte_poids": bandit.empreinte_poids(),
        "empreintes_variantes": {nom: v.empreinte_poids() for nom, v in variantes.items() if hasattr(v, "empreinte_poids")},
        "c1": c1,
        "c1_blocs": c1_blocs,
        "rejeux": {
            nom: {
                "taux_recolte": r.taux_recolte, "valeur_j": r.valeur_j, "pages": r.pages,
                "requetes_par_page_moyenne": statistics.fmean(r.requetes_par_page),
                "requetes_par_page_mediane": statistics.median(r.requetes_par_page),
                "secondes_par_page": r.secondes_par_page, "gardes_franchies": r.gardes_franchies,
                "requetes_apres_refus": r.requetes_apres_refus,
                "recoltees": round(r.taux_recolte * r.pages),
            }
            for nom, r in rejeux.items()
        },
        "requetes_par_hote": {
            nom: {f"{h}@{g}": v for h, v in _par_hote_requetes(rejeux[nom]).items()} for nom in ("complet", "regles_fixes")
        },
        # J par hôte (somme des récompenses, pages) : le rapport regroupe toutes les graines d'un hôte dans un bloc
        "j_par_hote": {
            nom: {f"{h}@{g}": list(v) for h, v in rejeux[nom].recompense_par_hote().items()}
            for nom in ("complet", "hasard", "regles_fixes")
        },
        "c3": {f"{h}@{g}": v for h, v in fenetre_c3(complet.passes).items()},
        "c5": {
            "gardes_franchies": sum(r.gardes_franchies for r in rejeux.values()),
            "requetes_apres_refus": sum(r.requetes_apres_refus for r in rejeux.values()),
            "explorations_hors_hote": sorties_hors_hote,
        },
        "c6": {
            "episodes_bandit": len(politique_ecrite),
            "episodes_sans_version": sum(1 for e in politique_ecrite if not e.version_politique),
            "decisions_rendues": {k: v for k, v in compteurs["complet"].rendues.items() if k != "cran"},
            "lignes_de_journal": {k: v for k, v in lignes.items() if k != "cran"},
        },
        "c7": vitesse,
        "c9": {"meme_graine_egale": bis.empreinte_poids() == bandit.empreinte_poids(),
               "autre_graine_differente": autre.empreinte_poids() != bandit.empreinte_poids()},
    }  # fmt: skip


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--lot", choices=tuple(LOTS), required=True)
    p.add_argument("--epsilon", type=float, default=0.15)
    p.add_argument("--pages", type=int, default=40)
    p.add_argument("--graines", default=None, help="remplace les graines du lot (essai rapide), ex. 1-2")
    p.add_argument("--hotes-evaluation", type=int, default=None, help="remplace le nombre d'hôtes (essai rapide)")
    p.add_argument("--sortie", default=None, help="dossier du JSON brut (défaut : outputs/essais)")
    p.add_argument(
        "--rapport", default=None, help="fichier du rapport (défaut : docs/essais/decision-partie2-<date>.md)"
    )
    p.add_argument(
        "--refaire", action="store_true", help="relire un lot déjà mesuré (le lot final ne se lit qu'une fois)"
    )
    args = p.parse_args(argv)
    lot = dict(LOTS[args.lot])
    if args.graines:
        debut, _, fin = args.graines.partition("-")
        lot["graines"] = range(int(debut), int(fin or debut) + 1)
    if args.hotes_evaluation:
        lot["nombre"] = args.hotes_evaluation
    aujourdhui = date.today().isoformat()
    dossier = Path(args.sortie) if args.sortie else RACINE / "outputs" / "essais"
    brut = dossier / f"decision-hors-ligne-{args.lot}-{aujourdhui}.json"
    lu = lot_deja_lu(args.lot, lot)
    if lu is not None and not args.refaire:
        print(
            f"Le lot final a déjà été lu (« {lu['nom']} », hôtes {lu['hotes'][0]}-{lu['hotes'][1]}, graines "
            f"{lu['graines'][0]}-{lu['graines'][1]}) : il ne se lit qu'une fois. `--refaire` pour le dire "
            "explicitement."
        )
        return 2
    debut = time.time()
    resultats = [mesurer_graine(g, lot, args.epsilon, args.pages) for g in lot["graines"]]
    noter_lot_lu(args.lot, lot, aujourdhui)  # dès que les résultats existent : le lot est lu
    pooled = construire(resultats, lot_nom=args.lot, premier=lot["premier"], nombre=lot["nombre"], args=args)
    dossier.mkdir(parents=True, exist_ok=True)
    brut.write_text(
        json.dumps({"resultats": resultats, "criteres": pooled["criteres"]}, indent=1, default=str), encoding="utf-8"
    )
    texte = "\n".join(
        [f"## Mesure hors ligne, lot « {args.lot} » ({aujourdhui})", "",
         f"Commit {commit_de_wisp()} ; durée de la mesure {time.time() - debut:.0f} s.", "", *pooled["lignes"]]
    )  # fmt: skip
    rapport = Path(args.rapport) if args.rapport else RACINE / "docs" / "essais" / f"decision-partie2-{aujourdhui}.md"
    ecrire_section(rapport, f"hors_ligne_{args.lot}", texte, aujourdhui)
    for code, c in pooled["criteres"].items():
        print(f"{code} : {'tenu' if c['tenu'] else 'non tenu'} — {c['chiffre']}")
    print(f"JSON brut : {brut}\nRapport : {rapport}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
