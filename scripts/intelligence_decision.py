"""Mesures de la consolidation C3 : l'intelligence de décision de Wisp, mesurée (protocole : `docs/ia/objectifs-et-metriques-v4.md`).

    uv run python scripts/intelligence_decision.py geler                       # entraîne tout, écrit le gel (à commiter AVANT la suite)
    uv run python scripts/intelligence_decision.py principal --graine 601-603  # questions 1, 2, 3 et 6
    uv run python scripts/intelligence_decision.py courbes --graine 601-608    # question 4
    uv run python scripts/intelligence_decision.py adaptation --graine 601-604 # question 5
    uv run python scripts/intelligence_decision.py fuites --graine 601-604     # question 7
    uv run python scripts/intelligence_decision_rapport.py                     # assemble docs/essais/intelligence-decision-<date>.md

`--graine a-b` (ou `a`) choisit les graines, parmi 601 à 608 ; chaque graine écrit son JSON (`outputs/essais/c3-<mesure>-<graine>.json`), de
sorte que tout se rejoue par graine. Aucun réseau, aucun changement du modèle : c'est une mesure. Chaque appel dure moins de 10 minutes.
"""

# ruff: noqa: E501

from __future__ import annotations

import argparse
import sys
import time
from collections import defaultdict
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))

import _c3_commun as c  # noqa: E402

from wisp.ia.ablations import RegleFixe, RegleMemoire, rejouer  # noqa: E402
from wisp.ia.banc import FOURNISSEUR_DE_FAMILLE  # noqa: E402
from wisp.ia.collecte import collecter  # noqa: E402
from wisp.ia.contexte import GROUPES, ContexteV1  # noqa: E402
from wisp.ia.evaluation import FrequenceGlobaleCran  # noqa: E402
from wisp.ia.jeux import echantillons_cran, verifier_separation  # noqa: E402
from wisp.ia.metriques import BORNE_PROBA, calibration  # noqa: E402
from wisp.memoire.producteur import commit_de_wisp  # noqa: E402
from wisp.memoire.schema import CRANS, ISSUES  # noqa: E402

# Les graines et hôtes interdits (déjà lus par les mesures précédentes) : le script refuse d'y toucher.
HOTES_LUS = [(0, 194), (210, 234), (235, 264)]
GRAINES_LUES = [(1, 5), (11, 25), (75, 104), (101, 105), (201, 205), (301, 305), (401, 405), (501, 505)]


CLES_ADAPTATION = (
    "pages", "depart_suffisant", "regret_complete", "requetes", "rec_complete", "recoltees",
    *(f"{k}_{cl}" for cl in ("se_valent", "compte_peu", "compte") for k in ("n", "suffisant", "regret")),
)  # fmt: skip


def controler_graines_et_hotes() -> None:
    assert min(c.GRAINES) > 600, "graines de test au-delà de 600 seulement"
    for nom, (premier, _nombre) in {"test": c.HOTES_TEST, "q5": c.HOTES_Q5, "q7": c.HOTES_Q7}.items():
        assert premier > 300, f"hôtes de test au-delà de 300 seulement ({nom})"
    assert not any(a <= g <= b for g in c.GRAINES for a, b in GRAINES_LUES)


def _graines(texte: str | None) -> list[int]:
    if not texte:
        return list(c.GRAINES)
    debut, _, fin = texte.partition("-")
    voulues = range(int(debut), int(fin or debut) + 1)
    hors = [g for g in voulues if g not in c.GRAINES]
    if hors:
        raise SystemExit(f"graines hors de {c.GRAINES[0]}-{c.GRAINES[-1]} : {hors}")
    return list(voulues)


def geler(_args) -> int:
    if c.GEL.exists():
        print(f"Le gel existe déjà ({c.GEL}) : il ne se refait pas.")
        return 2
    controler_graines_et_hotes()
    poids = {}
    for g in c.GRAINES:
        t = time.time()
        poids[str(g)] = c.empreintes(c.modeles_de(c.Donnees.faire(g)))
        print(f"graine {g} : {len(poids[str(g)])} modèles ({time.time() - t:.0f} s)")
    import hashlib
    import json

    from wisp.ia.calibration import CHEMIN_TABLE

    gel = {
        "date": c.DATE, "commit": commit_de_wisp(), "graines": list(c.GRAINES), "epsilon": c.EPSILON, "pages": c.PAGES,
        "entrainement_principal": "hôtes 0 à 59, jours 0 à 2", "entrainement_courbes_familles": "hôtes 0 à 149, jours 0 à 2",
        "table_de_calibration_sha256": "sha256:" + hashlib.sha256(CHEMIN_TABLE.read_bytes()).hexdigest(),
        "poids": poids, "empreinte_commune": c.empreinte_commune(poids),
    }  # fmt: skip
    c.GEL.write_text(json.dumps(gel, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"gel écrit : {c.GEL}\nempreinte commune : {gel['empreinte_commune']}")
    return 0


def _flux(modele, echantillons):
    """Les prédictions du modèle sur les échantillons, avec les signaux de son propre contexte."""
    ctx = modele.contexte
    out = []
    for e in echantillons:
        e2 = e if ctx.groupes == tuple(GROUPES) else c.replace(e, contexte=ctx.vectoriser(e.observation_contexte))
        out.append(modele.predire_echantillon(e2))
    return out


def _pertes(probas, echantillons):
    return [
        -np.log(min(max(p.get(e.issue, 0.0), BORNE_PROBA), 1 - BORNE_PROBA))
        for p, e in zip(probas, echantillons, strict=True)
    ]


def _perte_par_hote(probas, echantillons) -> dict[str, list[float]]:
    sortie: dict[str, list[float]] = defaultdict(lambda: [0.0, 0])
    for x, e in zip(_pertes(probas, echantillons), echantillons, strict=True):
        sortie[e.hote][0] += float(x)
        sortie[e.hote][1] += 1
    return {h: list(v) for h, v in sortie.items()}


def _importance_permutation(modele, echantillons, graine: int) -> dict[str, float]:
    base = float(np.mean(_pertes(_flux(modele, echantillons), echantillons)))
    noms = modele.contexte.noms
    rng = np.random.default_rng(graine)
    sortie = {}
    x = np.array([e.contexte for e in echantillons], dtype=float)
    for groupe, colonnes in GROUPES.items():
        cols = [noms.index(n) for n in colonnes]
        deltas = []
        for _ in range(3):
            y = x.copy()
            y[:, cols] = y[rng.permutation(len(y))][:, cols]
            permutes = [c.replace(e, contexte=y[i].tolist()) for i, e in enumerate(echantillons)]
            deltas.append(float(np.mean(_pertes(_flux(modele, permutes), permutes))) - base)
        sortie[groupe] = float(np.mean(deltas))
    return sortie


def _importance_poids(modele, echantillons) -> dict[str, dict[str, float]]:
    """Par tête de cran : Σ_classes |poids| × écart-type du signal, par signal (nom → importance)."""
    x = np.array([e.contexte for e in echantillons], dtype=float)
    ecart = x.std(axis=0)
    sortie = {}
    for cran, tete in modele._cran.items():
        w = np.abs(np.array(tete.poids))
        imp = (w * ecart).sum(axis=0)
        sortie[cran] = {nom: float(v) for nom, v in zip(modele.contexte.noms, imp, strict=True)}
    return sortie


def _calibration(modele, echantillons) -> dict:
    """Question 6 : par cran, la probabilité annoncée de réussite (`ok` ou `304`), en 10 tranches, **par hôte** (pour l'IC)."""
    sortie: dict[str, dict] = {cran: {} for cran in CRANS}
    for e, p in zip(echantillons, _flux(modele, echantillons), strict=True):
        pr = p["ok"] + p["304"]
        tranche = min(int(pr * 10), 9)
        cell = sortie[e.action].setdefault(e.hote, [[0, 0.0, 0.0] for _ in range(10)])[tranche]
        cell[0] += 1
        cell[1] += pr
        cell[2] += e.issue in ("ok", "304")
    return sortie


def principal(args) -> int:
    gel = c.lire_gel()
    controler_graines_et_hotes()
    hotes = c.hotes_de(gel, c.HOTES_TEST)
    for g in _graines(args.graine):
        t0 = time.time()
        d = c.Donnees.faire(g)
        m = c.modeles_de(d, gel)
        contexte = ContexteV1()
        evaluation = collecter(hotes, c.JOURS_EVALUATION, pages=c.PAGES, epsilon=c.EPSILON, graine=g)
        ech = echantillons_cran(evaluation.episodes, contexte)
        entr = echantillons_cran(d.train60.episodes, contexte)
        pol = c.politiques_principales(m, entr, g)
        blocs, resume = {}, {}
        for nom, decideur in pol.items():
            r = rejouer(hotes, c.JOURS_EVALUATION, decideur, pages=c.PAGES, graine=g)
            blocs[nom] = c.blocs_de(r.passes, hotes)
            resume[nom] = {"j": r.valeur_j, "recolte": r.taux_recolte}
        globale = FrequenceGlobaleCran()
        globale.entrainer(entr)
        pertes = {}
        for nom in ("complet", "sans_memoire", "sans_etat_hote", "sans_fournisseur", "sans_page", "sans_tout"):
            pertes[nom] = _perte_par_hote(_flux(m[f"principal:{nom}"], ech), ech)
        pertes["globale"] = _perte_par_hote([globale.predire(e, []) for e in ech], ech)
        complet = m["principal:complet"]
        importance = {
            "permutation": _importance_permutation(complet, ech, g),
            "poids": _importance_poids(complet, ech),
        }
        probas = _flux(complet, ech)
        ece_issue = {
            cran: {k: calibration([p for p, e in zip(probas, ech, strict=True) if e.action == cran], [e.issue for e in ech if e.action == cran], k).ece for k in ISSUES}
            for cran in CRANS if any(e.action == cran for e in ech)
        }  # fmt: skip
        sortie = {
            "graine": g, "commit": commit_de_wisp(), "hotes": [h.nom for h in hotes], "echantillons_eval": len(ech),
            "effectifs_entrainement": complet.effectifs, "blocs": blocs, "j": resume, "pertes_par_hote": pertes,
            "importance": importance, "calibration": _calibration(complet, ech), "ece_par_issue": ece_issue,
            "duree_s": time.time() - t0,
        }  # fmt: skip
        chemin = c.ecrire_json(f"c3-principal-{g}.json", sortie)
        print(
            f"graine {g} : {time.time() - t0:.0f} s ; J complet {resume['complet']['j']:.5f}, hasard {resume['hasard']['j']:.5f}, règles fixes {resume['regles_fixes']['j']:.5f} → {chemin}"
        )
    return 0


def departs(args) -> int:
    """Quel cran de départ chaque politique prend, selon le niveau atteint et le cran suffisant (éclaire la question 1)."""
    gel = c.lire_gel()
    controler_graines_et_hotes()
    hotes = c.hotes_de(gel, c.HOTES_TEST)
    for g in _graines(args.graine):
        t0 = time.time()
        m = c.modeles_de(c.Donnees.faire(g), gel)
        politiques = {
            "complet": m["principal:complet"],
            "hasard": c.Hasard(g),
            "regles_fixes": RegleFixe(),
            "regles_memoire": RegleMemoire(),
        }
        sortie = {
            nom: c.departs_de(rejouer(hotes, c.JOURS_EVALUATION, dec, pages=c.PAGES, graine=g).passes, hotes)
            for nom, dec in politiques.items()
        }
        chemin = c.ecrire_json(f"c3-departs-{g}.json", {"graine": g, "departs": sortie, "duree_s": time.time() - t0})
        print(f"graine {g} : {time.time() - t0:.0f} s → {chemin}")
    return 0


def courbes(args) -> int:
    gel = c.lire_gel()
    controler_graines_et_hotes()
    hotes = c.hotes_de(gel, c.HOTES_TEST)
    for g in _graines(args.graine):
        t0 = time.time()
        d = c.Donnees.faire(g)
        m = c.modeles_de(d, gel)
        contexte = ContexteV1()
        ech = echantillons_cran(
            collecter(hotes, c.JOURS_EVALUATION, pages=c.PAGES, epsilon=c.EPSILON, graine=g).episodes, contexte
        )
        courbe = {}
        for n in c.NOMBRES_COURBE:
            modele = m[f"courbe:{n}"]
            r = rejouer(hotes, c.JOURS_EVALUATION, modele, pages=c.PAGES, graine=g)
            courbe[str(n)] = {
                "effectifs": modele.effectifs, "perte_par_hote": _perte_par_hote(_flux(modele, ech), ech),
                "blocs": c.blocs_de(r.passes, hotes), "j": r.valeur_j,
            }  # fmt: skip
        refs = {}
        for nom, dec in (("regles_fixes", RegleFixe()), ("regles_memoire", RegleMemoire())):
            refs[nom] = c.blocs_de(rejouer(hotes, c.JOURS_EVALUATION, dec, pages=c.PAGES, graine=g).passes, hotes)
        globale = FrequenceGlobaleCran()
        globale.entrainer(echantillons_cran(d.train60.episodes, contexte))
        refs["perte_globale"] = _perte_par_hote([globale.predire(e, []) for e in ech], ech)
        chemin = c.ecrire_json(
            f"c3-courbes-{g}.json", {"graine": g, "courbe": courbe, "references": refs, "duree_s": time.time() - t0}
        )
        print(f"graine {g} : {time.time() - t0:.0f} s → {chemin}")
    return 0


def adaptation(args) -> int:
    gel = c.lire_gel()
    controler_graines_et_hotes()
    hotes = c.hotes_a_regles_changeantes(c.hotes_de(gel, c.HOTES_Q5))
    sorte = {h.nom: c.sorte_de_changement(i) for i, h in enumerate(hotes)}
    jours = range(0, 12)
    for g in _graines(args.graine):
        t0 = time.time()
        d = c.Donnees.faire(g)
        m = c.modeles_de(d, gel)
        politiques = {"bandit": m["principal:complet"], "memoire": RegleMemoire(), "regles_fixes": RegleFixe()}
        conditions = {
            "sans_exploration": (0.0, None),
            "oubli_jour_5": (0.0, {h.nom: 5 for h in hotes}),
            "avec_exploration": (c.EPSILON, None),
        }
        sortie: dict = {}
        for nom_pol, dec in politiques.items():
            for nom_cond, (eps, oublis) in conditions.items():
                if nom_pol == "regles_fixes" and nom_cond == "oubli_jour_5":
                    continue
                passes = c.jouer_jours(hotes, jours, dec, epsilon=eps, graine=g, oublis=oublis)
                par_jour: dict = {}
                for j in jours:
                    blocs = c.blocs_de([p for p in passes if p.jour == j], hotes)
                    cumul: dict = defaultdict(lambda: defaultdict(float))
                    for h, b in blocs.items():
                        for k in CLES_ADAPTATION:
                            cumul[sorte[h]][k] += b.get(k, 0.0)
                            cumul["tous"][k] += b.get(k, 0.0)
                    par_jour[str(j)] = {s: dict(v) for s, v in cumul.items()}
                sortie[f"{nom_pol}|{nom_cond}"] = par_jour
        chemin = c.ecrire_json(
            f"c3-adaptation-{g}.json", {"graine": g, "resultats": sortie, "duree_s": time.time() - t0}
        )
        print(f"graine {g} : {time.time() - t0:.0f} s → {chemin}")
    return 0


def fuites(args) -> int:
    gel = c.lire_gel()
    controler_graines_et_hotes()
    hotes = c.hotes_de(gel, c.HOTES_TEST)
    hotes7 = c.hotes_de(gel, c.HOTES_Q7)
    famille7 = {h.nom: h.famille for h in hotes7}
    for g in _graines(args.graine):
        t0 = time.time()
        d = c.Donnees.faire(g)
        m = c.modeles_de(d, gel)
        contexte = ContexteV1()
        evaluation = collecter(hotes, c.JOURS_EVALUATION, pages=c.PAGES, epsilon=c.EPSILON, graine=g)
        ech = echantillons_cran(evaluation.episodes, contexte)
        entr = echantillons_cran(d.train60.episodes, contexte)
        separation = {"ok": True}
        try:
            verifier_separation(d.train60.episodes, evaluation.episodes, c.JOURS_EVALUATION.start)
            verifier_separation(d.train150.episodes, evaluation.episodes, c.JOURS_EVALUATION.start)
        except Exception as erreur:  # noqa: BLE001 — le contrôle se publie, il ne plante pas
            separation = {"ok": False, "erreur": str(erreur)}
        separation["hotes_entrainement_vus_a_l_evaluation"] = len(
            {e.hote for e in d.train150.episodes} & {e.hote for e in evaluation.episodes}
        )
        separation["jours_entrainement"] = sorted({c.jour_de(e) for e in d.train150.episodes})
        separation["jours_evaluation"] = sorted({c.jour_de(e) for e in evaluation.episodes})
        separation["episodes_communs"] = len({e.id for e in d.train150.episodes} & {e.id for e in evaluation.episodes})
        globale = FrequenceGlobaleCran()
        globale.entrainer(entr)
        complet = m["principal:complet"]
        # écart entraînement / test : perte, et J sur (hôtes d'entraînement, jours d'entraînement), (mêmes hôtes, jours d'évaluation), (hôtes neufs)
        hotes_train = d.hotes150[:60]
        jeux = {
            "entrainement_meme_periode": (hotes_train, c.JOURS_ENTRAINEMENT),
            "hotes_vus_periode_neuve": (hotes_train, c.JOURS_EVALUATION),
            "hotes_neufs_periode_neuve": (hotes, c.JOURS_EVALUATION),
        }
        ecart = {}
        for nom, (hs, js) in jeux.items():
            ecart[nom] = {}
            for pol, dec in (("complet", complet), ("regles_fixes", RegleFixe()), ("regles_memoire", RegleMemoire())):
                ecart[nom][pol] = c.blocs_de(rejouer(hs, js, dec, pages=c.PAGES, graine=g).passes, hs)
        pertes = {
            "complet_entrainement": _perte_par_hote(_flux(complet, entr), entr),
            "complet_test": _perte_par_hote(_flux(complet, ech), ech),
            "globale_entrainement": _perte_par_hote([globale.predire(e, []) for e in entr], entr),
            "globale_test": _perte_par_hote([globale.predire(e, []) for e in ech], ech),
            "permute_entrainement": _perte_par_hote(_flux(m["permute:etiquettes"], entr), entr),
            "permute_test": _perte_par_hote(_flux(m["permute:etiquettes"], ech), ech),
            "independant_test": _perte_par_hote(_flux(m["monde:independant"], ech), ech),
        }
        permute = {
            "blocs": c.blocs_de(
                rejouer(hotes, c.JOURS_EVALUATION, m["permute:etiquettes"], pages=c.PAGES, graine=g).passes, hotes
            )
        }
        independant = {
            "blocs": c.blocs_de(
                rejouer(hotes, c.JOURS_EVALUATION, m["monde:independant"], pages=c.PAGES, graine=g).passes, hotes
            )
        }
        regles = {
            "regles_fixes": c.blocs_de(
                rejouer(hotes, c.JOURS_EVALUATION, RegleFixe(), pages=c.PAGES, graine=g).passes, hotes
            )
        }
        # famille absente : tous les hôtes du lot 500-649, séparés ensuite par famille
        ech7 = echantillons_cran(
            collecter(hotes7, c.JOURS_EVALUATION, pages=c.PAGES, epsilon=c.EPSILON, graine=g).episodes, contexte
        )
        absentes: dict = {"famille_de_l_hote": famille7, "blocs": {}, "pertes": {}}
        politiques7 = {"regles_fixes": RegleFixe(), "regles_memoire": RegleMemoire(), "complet": complet}
        for fam in c.FAMILLES:
            politiques7[f"absente_{fam}"] = m[f"famille:absente_{fam}"]
            politiques7[f"controle_{fam}"] = m[f"famille:controle_{fam}"]
        for nom, dec in politiques7.items():
            absentes["blocs"][nom] = c.blocs_de(
                rejouer(hotes7, c.JOURS_EVALUATION, dec, pages=c.PAGES, graine=g).passes, hotes7
            )
            if hasattr(dec, "predire_echantillon"):
                absentes["pertes"][nom] = _perte_par_hote(_flux(dec, ech7), ech7)
        chemin = c.ecrire_json(
            f"c3-fuites-{g}.json",
            {
                "graine": g, "separation": separation, "ecart": ecart, "pertes": pertes, "permute": permute, "independant": independant,
                "regles": regles, "absentes": absentes, "duree_s": time.time() - t0,
                "effectifs": {k: v.effectifs for k, v in m.items() if k.startswith(("famille", "courbe"))},
                "fournisseur_de_famille": FOURNISSEUR_DE_FAMILLE,
            },
        )  # fmt: skip
        print(f"graine {g} : {time.time() - t0:.0f} s → {chemin}")
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sous = p.add_subparsers(dest="commande", required=True)
    sous.add_parser("geler")
    for nom in ("principal", "departs", "courbes", "adaptation", "fuites"):
        sous.add_parser(nom).add_argument("--graine", default=None, help="a-b ou a, parmi 601 à 608 (défaut : toutes)")
    a = p.parse_args(argv)
    commandes = {
        "geler": geler,
        "principal": principal,
        "departs": departs,
        "courbes": courbes,
        "adaptation": adaptation,
        "fuites": fuites,
    }
    return commandes[a.commande](a)


if __name__ == "__main__":
    sys.exit(main())
