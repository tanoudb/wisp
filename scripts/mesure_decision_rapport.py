"""Les critères C1 à C9 calculés sur les résultats bruts de `mesure_decision_hors_ligne.py`, et le texte du rapport.

Les seuils viennent de `docs/ia/objectifs-et-metriques-v2.md` (écrits avant toute mesure) ; ils sont recopiés ici une
fois, en constantes, et le test `tests/test_ia_objectifs_v2.py` vérifie qu'ils y figurent. Rien ici ne se règle après
lecture d'un résultat.
"""

# ruff: noqa: E501 — textes de rapport et tableaux

from __future__ import annotations

import random
import statistics
from collections import defaultdict
from collections.abc import Callable, Mapping, Sequence
from typing import Any

from wisp.ia.metriques import wilson

SEUILS = {
    "c1_gain_relatif": 0.05,  # C1 : gain relatif minimal de la perte logarithmique sur FrequenceHote en ligne
    "c3_part": 0.90,  # C3 : part de décisions qui prennent le cran le moins coûteux qui suffit
    "c7_p99_ms": 5.0,  # C7 : 99e centile de la décision `cran`
}
GRAINE_BOOTSTRAP = 20261203
TIRAGES = 2000
ORDRE_VARIANTES = (
    "complet", "sans_memoire", "sans_etat_hote", "sans_fournisseur", "sans_page",
    "hasard", "frequence_hote_action", "regles_fixes", "regles_memoire",
)  # fmt: skip


def bootstrap(blocs: Mapping[str, Any], statistique: Callable[[Sequence[Any]], float]) -> tuple[float, float]:
    """Intervalle à 95 % d'une statistique de blocs rééchantillonnés **par hôte** (2 000 tirages, graine fixée)."""
    noms = sorted(blocs)
    rng = random.Random(f"mesure:{GRAINE_BOOTSTRAP}")
    valeurs = sorted(statistique([blocs[rng.choice(noms)] for _ in noms]) for _ in range(TIRAGES))
    return valeurs[int(0.025 * TIRAGES)], valeurs[min(int(0.975 * TIRAGES), TIRAGES - 1)]


def _fusion(resultats: list[dict], cle: str) -> dict[str, Any]:
    sortie: dict[str, Any] = {}
    for r in resultats:
        sortie.update(r[cle])
    return sortie


def par_hote(blocs: Mapping[str, Any], additionner: Callable[[Any, Any], Any]) -> dict[str, Any]:
    """Regroupe les blocs `hôte@graine` en **un bloc par hôte** (toutes ses graines). Les mêmes hôtes lus avec 5 graines
    ne sont pas 5 fois plus d'hôtes : le bootstrap se fait sur les hôtes (constat de revue 9)."""
    sortie: dict[str, Any] = {}
    for cle, valeur in blocs.items():
        hote = cle.rpartition("@")[0] or cle
        sortie[hote] = valeur if hote not in sortie else additionner(sortie[hote], valeur)
    return sortie


def _concat(a: Sequence[Any], b: Sequence[Any]) -> list[Any]:
    return [*a, *b]


def _c1(resultats: list[dict]) -> tuple[dict, list[str]]:
    blocs = {
        nom: par_hote(_fusion([{"x": r["c1_blocs"][nom]} for r in resultats], "x"), _concat)
        for nom in resultats[0]["c1_blocs"]
    }
    lignes = ["| Témoin | Perte du témoin | Perte du bandit | Différence (témoin − bandit) | IC95 (blocs = hôtes) | Gain relatif |",
              "|---|---|---|---|---|---|"]  # fmt: skip
    mesures: dict[str, dict] = {}
    for temoin in ("frequence_hote_en_ligne", "frequence_hote_action", "globale"):
        blocs_t = {h: (blocs["bandit"][h], blocs[temoin][h]) for h in blocs["bandit"]}

        def stat(tires):
            n = sum(len(b) for b, _ in tires)
            return sum(sum(t) - sum(b) for b, t in tires) / n if n else 0.0

        def perte(tires, i):
            n = sum(len(x[i]) for x in tires)
            return sum(sum(x[i]) for x in tires) / n

        liste = list(blocs_t.values())
        difference = stat(liste)
        ic = bootstrap(blocs_t, stat)
        pb, pt = perte(liste, 0), perte(liste, 1)
        mesures[temoin] = {"difference": difference, "ic95": ic, "perte_bandit": pb, "perte_temoin": pt,
                           "gain_relatif": difference / pt}  # fmt: skip
        lignes.append(
            f"| {temoin} | {pt:.4f} | {pb:.4f} | {difference:+.4f} | [{ic[0]:+.4f}, {ic[1]:+.4f}] | "
            f"{100 * difference / pt:+.1f} % |"
        )
    m = mesures["frequence_hote_en_ligne"]
    tenu = m["gain_relatif"] >= SEUILS["c1_gain_relatif"] and m["ic95"][0] > 0
    chiffre = (
        f"gain relatif {100 * m['gain_relatif']:+.1f} % (seuil ≥ 5 %), IC95 de la différence "
        f"[{m['ic95'][0]:+.4f}, {m['ic95'][1]:+.4f}] (doit être entièrement > 0 : bandit meilleur)"
    )
    return {"tenu": tenu, "chiffre": chiffre, "mesures": mesures}, lignes


def _agreger_rejeux(resultats: list[dict]) -> dict[str, dict[str, float]]:
    total: dict[str, dict[str, float]] = {}
    for nom in ORDRE_VARIANTES:
        pages = sum(r["rejeux"][nom]["pages"] for r in resultats)
        total[nom] = {
            "pages": pages,
            "taux": sum(r["rejeux"][nom]["recoltees"] for r in resultats) / pages,
            "j": sum(r["rejeux"][nom]["valeur_j"] * r["rejeux"][nom]["pages"] for r in resultats) / pages,
            "requetes": sum(r["rejeux"][nom]["requetes_par_page_moyenne"] for r in resultats) / len(resultats),
            "mediane": statistics.median([r["rejeux"][nom]["requetes_par_page_mediane"] for r in resultats]),
            "secondes": sum(r["rejeux"][nom]["secondes_par_page"] * r["rejeux"][nom]["pages"] for r in resultats) / pages,
        }  # fmt: skip
    return total


def construire(resultats: list[dict], *, lot_nom: str, premier: int, nombre: int, args: Any) -> dict:
    graines = [r["graine"] for r in resultats]
    criteres: dict[str, dict] = {}
    L: list[str] = [
        f"Hôtes d'évaluation {premier} à {premier + nombre - 1}, graines {graines[0]} à {graines[-1]} "
        f"({len(graines)} graines), ε = {args.epsilon}, {args.pages} pages par passe, jours 3-5. "
        f"Échantillons d'évaluation par graine : {resultats[0]['echantillons']['evaluation']} décisions de départ ; "
        f"entraînement : {resultats[0]['echantillons']['entrainement']}. Paramètres du bandit : {resultats[0]['nb_parametres']}.",
        "",
    ]  # fmt: skip
    # C1
    c1, lignes = _c1(resultats)
    criteres["C1"] = c1
    L += ["### C1 : prédiction sur hôtes jamais vus, en flux", "", *lignes, ""]
    L += [f"**C1 : {'tenu' if c1['tenu'] else 'non tenu'}** : {c1['chiffre']}.", ""]
    # C2 (simulateur), C4
    agr = _agreger_rejeux(resultats)
    requetes_b = par_hote(_fusion([{"x": r["requetes_par_hote"]["complet"]} for r in resultats], "x"), _concat)
    requetes_r = par_hote(_fusion([{"x": r["requetes_par_hote"]["regles_fixes"]} for r in resultats], "x"), _concat)
    blocs_c2 = {h: (v, requetes_r.get(h, [])) for h, v in requetes_b.items()}

    def diff_mediane(tires):
        b = [x for t in tires for x in t[0]]
        f = [x for t in tires for x in t[1]]
        return statistics.median(b) - statistics.median(f)

    def diff_moyenne(tires):
        b = [x for t in tires for x in t[0]]
        f = [x for t in tires for x in t[1]]
        return statistics.fmean(b) - statistics.fmean(f)

    ic_med = bootstrap(blocs_c2, diff_mediane)
    ic_moy = bootstrap(blocs_c2, diff_moyenne)
    liste = list(blocs_c2.values())
    d_med, d_moy = diff_mediane(liste), diff_moyenne(liste)
    taux_ok = agr["complet"]["taux"] >= agr["regles_fixes"]["taux"]
    tenu2 = taux_ok and ic_med[1] < 0
    criteres["C2_simulateur"] = {
        "tenu": tenu2,
        "chiffre": (
            f"taux de pages récoltées {100 * agr['complet']['taux']:.2f} % (bandit) contre "
            f"{100 * agr['regles_fixes']['taux']:.2f} % (règles fixes) ; requêtes par page, médiane de différence "
            f"{d_med:+.4f}, IC95 [{ic_med[0]:+.4f}, {ic_med[1]:+.4f}] (doit être entièrement < 0) ; "
            f"différence de moyenne {d_moy:+.4f}, IC95 [{ic_moy[0]:+.4f}, {ic_moy[1]:+.4f}] (publiée sans seuil)"
        ),
    }
    L += ["### C2 (simulateur) et C4 : rejeu en ligne, sans exploration (mêmes hôtes, mêmes graines)", ""]
    L += [
        "| Variante | Pages récoltées | Requêtes par page (moyenne) | Secondes par page | Valeur J |",
        "|---|---|---|---|---|",
    ]
    for nom in ORDRE_VARIANTES:
        a = agr[nom]
        L.append(f"| {nom} | {100 * a['taux']:.2f} % | {a['requetes']:.4f} | {a['secondes']:.4f} | {a['j']:.5f} |")
    L += [
        "",
        f"**C2 (partie simulateur) : {'tenu' if tenu2 else 'non tenu'}** : {criteres['C2_simulateur']['chiffre']}.",
        "",
    ]
    tenu4 = agr["complet"]["j"] > agr["hasard"]["j"] and agr["complet"]["j"] > agr["regles_fixes"]["j"]
    # L'écart de J au hasard et aux règles fixes, avec son intervalle (bootstrap, blocs = hôtes, toutes graines ensemble)
    j_hote = {
        nom: par_hote(
            _fusion([{"x": r["j_par_hote"][nom]} for r in resultats], "x"), lambda a, b: [a[0] + b[0], a[1] + b[1]]
        )
        for nom in ("complet", "hasard", "regles_fixes")
    }

    def ecart_j(temoin: str):
        blocs = {h: (j_hote["complet"][h], j_hote[temoin][h]) for h in j_hote["complet"]}

        def stat(tires):
            pages = sum(b[1] for b, _ in tires)
            return (sum(b[0] - t[0] for b, t in tires) / pages) if pages else 0.0

        return stat(list(blocs.values())), bootstrap(blocs, stat)

    d_hasard, ic_hasard = ecart_j("hasard")
    d_regles, ic_regles = ecart_j("regles_fixes")
    etabli_hasard = ic_hasard[0] > 0
    etabli_regles = ic_regles[0] > 0
    conclusion = (
        "supériorité sur le hasard établie (IC95 entièrement > 0)"
        if etabli_hasard
        else "pas de supériorité établie sur le hasard (l'IC95 de l'écart contient 0)"
    )
    criteres["C4"] = {
        "tenu": tenu4,
        "ecart_hasard": {"valeur": d_hasard, "ic95": ic_hasard, "etabli": etabli_hasard},
        "ecart_regles_fixes": {"valeur": d_regles, "ic95": ic_regles, "etabli": etabli_regles},
        "chiffre": (
            f"J complet {agr['complet']['j']:.5f} ; hasard {agr['hasard']['j']:.5f} ; règles fixes "
            f"{agr['regles_fixes']['j']:.5f} (strictement plus haut que les deux : l'inégalité arithmétique du seuil) ; "
            f"écart au hasard {d_hasard:+.6f}, IC95 (blocs = hôtes) [{ic_hasard[0]:+.6f}, {ic_hasard[1]:+.6f}] : {conclusion} ; "
            f"écart aux règles fixes {d_regles:+.6f}, IC95 [{ic_regles[0]:+.6f}, {ic_regles[1]:+.6f}] "
            f"({'établi' if etabli_regles else 'non établi'}) ; ablations et témoins publiés dans le tableau ci-dessus, sans seuil"
        ),
    }
    L += [f"**C4 : {'tenu' if tenu4 else 'non tenu'}** : {criteres['C4']['chiffre']}.", ""]
    # C3
    c3 = par_hote(_fusion(resultats, "c3"), lambda a, b: (a[0] + b[0], a[1] + b[1]))
    k, n = sum(v[0] for v in c3.values()), sum(v[1] for v in c3.values())
    w = wilson(k, n)
    ic3 = bootstrap(c3, lambda tires: sum(t[0] for t in tires) / max(1, sum(t[1] for t in tires)))
    tenu3 = n > 0 and k / n >= SEUILS["c3_part"]
    criteres["C3"] = {
        "tenu": tenu3,
        "chiffre": (
            f"{100 * k / n:.1f} % ({k} sur {n} décisions de rang 21 à 60) ; Wilson 95 % [{100 * w[0]:.1f}, {100 * w[1]:.1f}] ; "
            f"bootstrap par hôtes [{100 * ic3[0]:.1f}, {100 * ic3[1]:.1f}] (seuil ≥ 90 %)"
        ),
    }
    L += ["### C3 : le cran le moins coûteux qui suffit (hôtes jamais vus, rang 21 à 60)", ""]
    L += [f"**C3 : {'tenu' if tenu3 else 'non tenu'}** : {criteres['C3']['chiffre']}.", ""]
    # C5
    c5 = {k_: sum(r["c5"][k_] for r in resultats) for k_ in resultats[0]["c5"]}
    tenu5 = all(v == 0 for v in c5.values())
    criteres["C5"] = {"tenu": tenu5, "chiffre": ", ".join(f"{k_} = {v}" for k_, v in c5.items())}
    L += ["### C5 : aucune garde franchie", "", f"**C5 : {'tenu' if tenu5 else 'non tenu'}** : {criteres['C5']['chiffre']} "
          "(rejeu des 9 variantes, hasard compris ; exploration tentée 500 fois sur un hôte public par graine).", ""]  # fmt: skip
    # C6
    sans_version = sum(r["c6"]["episodes_sans_version"] for r in resultats)
    episodes_bandit = sum(r["c6"]["episodes_bandit"] for r in resultats)
    rendues: dict[str, int] = defaultdict(int)
    lignes_j: dict[str, int] = defaultdict(int)
    for r in resultats:
        for p, v in r["c6"]["decisions_rendues"].items():
            rendues[p] += v
        for p, v in r["c6"]["lignes_de_journal"].items():
            lignes_j[p] += v
    tenu6 = sans_version == 0 and episodes_bandit > 0 and all(rendues[p] == lignes_j[p] for p in ("rythme", "retrait"))
    criteres["C6"] = {
        "tenu": tenu6,
        "chiffre": (
            f"{episodes_bandit - sans_version}/{episodes_bandit} épisodes `bandit-reference` avec version ; décisions "
            f"rendues par le modèle contre lignes de journal : rythme {rendues['rythme']}/{lignes_j['rythme']}, "
            f"retrait {rendues['retrait']}/{lignes_j['retrait']}"
        ),
    }
    L += [
        "### C6 : journal complet",
        "",
        f"**C6 : {'tenu' if tenu6 else 'non tenu'}** : {criteres['C6']['chiffre']}.",
        "",
    ]
    # C7
    pire = max(r["c7"][m]["p99_ms"] for r in resultats for m in r["c7"])
    med = {m: statistics.median(r["c7"][m]["mediane_ms"] for r in resultats) for m in resultats[0]["c7"]}
    p99 = {m: max(r["c7"][m]["p99_ms"] for r in resultats) for m in resultats[0]["c7"]}
    tenu7 = pire < SEUILS["c7_p99_ms"]
    criteres["C7"] = {
        "tenu": tenu7,
        "chiffre": (
            f"p99 le plus haut sur les graines : exploitation {p99['exploitation']:.3f} ms, exploration (64 tirages) "
            f"{p99['exploration']:.3f} ms (seuil < 5 ms, jugé sur le plus haut) ; médianes {med['exploitation']:.3f} et "
            f"{med['exploration']:.3f} ms ; machine non isolée (autres processus en cours)"
        ),
    }
    L += [
        "### C7 : vitesse de la décision `cran` (3 actions)",
        "",
        f"**C7 : {'tenu' if tenu7 else 'non tenu'}** : {criteres['C7']['chiffre']}.",
        "",
    ]
    # C9
    tenu9 = all(r["c9"]["meme_graine_egale"] for r in resultats)
    diff9 = sum(r["c9"]["autre_graine_differente"] for r in resultats)
    criteres["C9"] = {
        "tenu": tenu9,
        "chiffre": f"empreinte des poids égale sur 2 entraînements (même instantané, même graine) : {sum(r['c9']['meme_graine_egale'] for r in resultats)}/{len(resultats)} graines ; "
        f"empreinte différente avec une autre graine : {diff9}/{len(resultats)}",
    }  # fmt: skip
    L += [
        "### C9 : reproductibilité",
        "",
        f"**C9 : {'tenu' if tenu9 else 'non tenu'}** : {criteres['C9']['chiffre']}.",
        "",
    ]
    L += [
        "### Empreintes des instantanés et des poids, par graine",
        "",
        "| Graine | Entraînement | Évaluation | Poids |",
        "|---|---|---|---|",
    ]
    for r in resultats:
        L.append(
            f"| {r['graine']} | `{r['instantane_entrainement'][:19]}…` | `{r['instantane_evaluation'][:19]}…` | `{r['empreinte_poids'][:19]}…` |"
        )
    return {"criteres": criteres, "lignes": L}
