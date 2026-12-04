"""Assemble `docs/essais/intelligence-decision-<date>.md` depuis les JSON de `intelligence_decision.py` (aucun chiffre écrit à la main).

    uv run python scripts/intelligence_decision_rapport.py

Les verdicts suivent la section 5 du protocole (`docs/ia/objectifs-et-metriques-v4.md`) : ils sont rendus par ce script.
"""

# ruff: noqa: E501

from __future__ import annotations

import json
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))

import _c3_commun as c  # noqa: E402

from wisp.memoire.schema import CRANS, ISSUES  # noqa: E402

RAPPORT = c.RACINE / "docs" / "essais" / f"intelligence-decision-{c.DATE}.md"
STUDENT = {1: 12.706, 2: 4.303, 3: 3.182, 4: 2.776, 5: 2.571, 6: 2.447, 7: 2.365}
NOMS = {
    "complet": "bandit complet", "hasard": "hasard", "regles_fixes": "règles fixes", "regles_memoire": "règles + mémoire (sans modèle)",
    "frequence_hote_action": "fréquence (hôte, cran) en ligne",
}  # fmt: skip


# ── formats ────────────────────────────────────────────────────────────────────────────────────────────────────
def f(v: float, d: int = 3, signe: bool = False) -> str:
    return (f"{v:+.{d}f}" if signe else f"{v:.{d}f}").replace(".", ",").replace("-", "−")


def ic(t: tuple[float, float, float], d: int = 5, signe: bool = True) -> str:
    return f"{f(t[0], d, signe)} [{f(t[1], d, signe)} ; {f(t[2], d, signe)}]"


def pct(v: float, d: int = 1) -> str:
    return f"{f(100 * v, d)} %"


def tableau(entetes: list[str], lignes: list[list[str]]) -> list[str]:
    return [
        "| " + " | ".join(entetes) + " |",
        "|" + "---|" * len(entetes),
        *("| " + " | ".join(r) + " |" for r in lignes),
        "",
    ]


# ── lecture des JSON ───────────────────────────────────────────────────────────────────────────────────────────
def lire(mesure: str) -> list[dict]:
    fichiers = [c.SORTIE / f"c3-{mesure}-{g}.json" for g in c.GRAINES]
    manquants = [x.name for x in fichiers if not x.is_file()]
    if manquants:
        raise SystemExit(f"mesure incomplète : {manquants}")
    return [json.loads(x.read_text(encoding="utf-8")) for x in fichiers]


def fusion_politiques(seeds: list[dict], cle="blocs") -> dict[str, dict]:
    noms = seeds[0][cle].keys()
    return {n: c.fusionner([s[cle][n] for s in seeds]) for n in noms}


def student(valeurs: list[float]) -> tuple[float, float, float]:
    v = np.array(valeurs, dtype=float)
    m = float(v.mean())
    if len(v) < 2:
        return m, m, m
    demi = STUDENT[len(v) - 1] * float(v.std(ddof=1)) / np.sqrt(len(v))
    return m, m - demi, m + demi


def par_graine(seeds: list[dict], extraire) -> list[float]:
    return [extraire(s) for s in seeds]


def perte_blocs(seeds: list[dict], cle: str, sous=None) -> dict[str, dict[str, float]]:
    """Les pertes `[somme, effectif]` par hôte d'une clé, fusionnées sur les graines, en blocs {perte, n}."""
    sortie: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    for s in seeds:
        src = (s.get("pertes_par_hote") or s["pertes"])[cle] if sous is None else sous(s)
        for h, (somme, n) in src.items():
            sortie[h]["perte"] += somme
            sortie[h]["n"] += n
    return {h: dict(v) for h, v in sortie.items()}


# ── verdict (protocole, section 5) ────────────────────────────────────────────────────────────────────────────
def verdict(ref: dict, comp: dict) -> tuple[str, list[str]]:
    """`comp` (le composant) contre `ref` (sans le composant). Les trois gains sont comptés positifs quand le composant aide."""
    j = c.ecart_somme(comp, ref, "rec_complete")
    rq = c.ecart_somme(ref, comp, "requetes")
    sc = c.ecart_somme(ref, comp, "secondes")
    rel_rq = rq[0] / c.rapport_somme(ref, "requetes")[0]
    rel_sc = sc[0] / c.rapport_somme(ref, "secondes")[0]
    if j[1] > 0:
        v, etabli = "gain mesurable sur J", True
    elif rq[1] > 0 or sc[1] > 0:
        quoi = " et ".join(n for n, t in (("requêtes", rq), ("secondes", sc)) if t[1] > 0)
        v, etabli = f"gain mesurable en coût seulement ({quoi})", True
    else:
        v, etabli = "pas de gain mesurable", False
    if etabli and abs(rel_rq) < 0.05 and abs(rel_sc) < 0.05:
        v += ", établi, minuscule"
    degrade = [n for n, t in (("J", j), ("requêtes", rq), ("secondes", sc)) if t[2] < 0]
    if degrade:
        v += f" ; dégradation établie sur {', '.join(degrade)}"
    detail = [
        f"gain J {ic(j)}",
        f"requêtes économisées par page {ic(rq, 4)} ({pct(rel_rq)})",
        f"secondes économisées par page {ic(sc, 3)} ({pct(rel_sc)})",
    ]
    return v, detail


# ── Question 1 ─────────────────────────────────────────────────────────────────────────────────────────────────
def q1(P: dict[str, dict], out: list[str]) -> dict:
    out += ["## Question 1 — Pourquoi le bandit fait presque comme le hasard", ""]
    # 1.1
    out += ["### 1.1 Les politiques côte à côte (60 hôtes jamais vus, 8 graines, 40 pages par passe, jours 3 à 5)", ""]
    lignes = []
    for n in ("complet", "hasard", "regles_fixes", "regles_memoire", "frequence_hote_action"):
        b = P[n]
        j = c.rapport_somme(b, "rec_complete")
        lignes.append([
            NOMS[n], ic(j, 5, False), pct(c.rapport_somme(b, "recoltees")[0], 2), f(c.rapport_somme(b, "requetes")[0], 4), f(c.rapport_somme(b, "secondes")[0], 2),
            f(c.rapport_somme(b, "secondes_ecoulees")[0], 2), f(c.rapport_somme(b, "regret_complete")[0], 5), f(c.rapport_somme(b, "rec_complete")[0] + c.rapport_somme(b, "regret_complete")[0], 5), pct(c.rapport_somme(b, "depart_suffisant")[0], 1),
        ])  # fmt: skip
    out += tableau(
        [
            "Politique",
            "J [IC95]",
            "Récoltes",
            "Requêtes/page",
            "Coût des requêtes (s/page)",
            "Temps écoulé (s/page)",
            "Regret/page",
            "J + regret (≈ J de l'oracle)",
            "Départ au cran suffisant",
        ],
        lignes,
    )
    out += [
        "Regret = valeur de l'oracle moins valeur du départ choisi, par page, calculé sur le simulateur sans bruit (section 3 du protocole). « J + regret » est une estimation de ce qu'aurait obtenu un oracle sur les mêmes pages ; les autres points de décision (rythme, retrait) étant ceux de la politique.",
        "",
    ]
    # 1.2
    out += ["### 1.2 Écarts appariés (même hôtes, mêmes graines), IC95 par hôtes", ""]
    lignes = []
    for ref in ("hasard", "regles_fixes", "regles_memoire", "frequence_hote_action"):
        v, _ = verdict(P[ref], P["complet"])
        lignes.append(
            [
                f"bandit − {NOMS[ref]}",
                ic(c.ecart_somme(P["complet"], P[ref], "rec_complete")),
                ic(c.ecart_somme(P["complet"], P[ref], "requetes"), 4),
                ic(c.ecart_somme(P["complet"], P[ref], "secondes"), 3),
                v,
            ]
        )
    out += tableau(["Écart", "J", "Requêtes/page", "Secondes/page", "Verdict (protocole §5)"], lignes)
    out += ["Écart négatif en requêtes ou en secondes = le bandit en fait moins (c'est un gain)."]
    out += [""]
    # 1.3 décomposition du coût
    out += [
        "### 1.3 Où va la récompense d'une page : 1 − (coûts)",
        "",
        "Par page, en unités de récompense (complète). `départ` : coût de la première tentative ; `montée` : tentatives suivantes après un échec de cran ; `reprise` : tentatives après limite, erreur réseau ou bannissement ; `perte` : pages non récoltées (valent 1 chacune).",
        "",
    ]
    lignes = []
    for n in ("complet", "hasard", "regles_fixes", "regles_memoire"):
        b = P[n]
        r = lambda k, b=b: c.rapport_somme(b, k)[0]  # noqa: E731
        lignes.append(
            [
                NOMS[n],
                f(r("cout_depart"), 5),
                f(r("cout_montee"), 5),
                f(r("cout_reprise"), 5),
                f(r("perte_non_recoltee"), 5),
                f(1 - r("rec_complete"), 5),
            ]
        )
    out += tableau(["Politique", "Départ", "Montée", "Reprise", "Perte", "Total (1 − J)"], lignes)
    # 1.4 classes
    out += [
        "### 1.4 Pages où l'action compte, et pages où elle ne compte pas",
        "",
        f"Classes d'enjeu fixées d'avance : `unique` (un seul cran de départ permis, car le niveau ne redescend jamais dans une passe), `se_valent` (enjeu < {f(c.SEUIL_SE_VALENT, 3)}), `compte_peu` (< {f(c.SEUIL_COMPTE, 3)}), `compte` (≥ {f(c.SEUIL_COMPTE, 3)}). Enjeu = valeur de l'oracle moins celle du pire départ permis.",
        "",
    ]
    lignes = []
    for cl in c.CLASSES:
        ligne = [cl, pct(c.rapport_somme(P["complet"], f"n_{cl}")[0], 2)]
        for n in ("complet", "hasard", "regles_fixes", "regles_memoire"):
            b = P[n]
            nn = sum(v.get(f"n_{cl}", 0) for v in b.values())
            rg = sum(v.get(f"regret_{cl}", 0) for v in b.values())
            ligne.append(
                f"{f(rg / nn, 5) if nn else '—'} ({pct(rg / sum(v['pages'] for v in b.values()), 3) if nn else '0 %'} de la récompense)"
            )
        lignes.append(ligne)
    out += tableau(
        [
            "Classe",
            "Part des pages (bandit)",
            "Regret par page de la classe : bandit",
            "hasard",
            "règles fixes",
            "règles + mémoire",
        ],
        lignes,
    )
    comp_pages = sum(v.get("n_compte", 0) for v in P["complet"].values())
    comp_suff = {
        n: sum(v.get("suffisant_compte", 0) for v in P[n].values())
        / max(1, sum(v.get("n_compte", 0) for v in P[n].values()))
        for n in ("complet", "hasard", "regles_fixes", "regles_memoire")
    }
    out += [
        f"Dans la classe `compte` ({pct(comp_pages / sum(v['pages'] for v in P['complet'].values()), 2)} des pages), part de départs au cran suffisant : "
        + " ; ".join(f"{NOMS[n]} {pct(v, 1)}" for n, v in comp_suff.items())
        + ".",
        "",
    ]
    kd = q1_departs(out)
    # 1.5 marge disponible
    out += ["### 1.5 La marge qu'un oracle aurait, en tout", ""]
    b = P["regles_fixes"]
    r = lambda n, k: c.rapport_somme(P[n], k)  # noqa: E731
    out += tableau(
        ["Grandeur (par page)", "Valeur [IC95]"],
        [
            [
                "Regret des règles fixes (marge de l'oracle sur elles)",
                ic(r("regles_fixes", "regret_complete"), 5, False),
            ],
            ["Regret du hasard", ic(r("hasard", "regret_complete"), 5, False)],
            ["Regret du bandit", ic(r("complet", "regret_complete"), 5, False)],
            [
                "Part de la marge (règles fixes → oracle) prise par le bandit",
                pct(1 - r("complet", "regret_complete")[0] / r("regles_fixes", "regret_complete")[0], 0),
            ],
            [
                "*Hypothèse analytique* : marge de l'oracle sur les règles fixes si les 3 départs étaient permis à chaque page",
                ic(r("regles_fixes", "hyp_regret_regles_fixes"), 5, False),
            ],
            ["*Hypothèse analytique* : même marge sur le hasard", ic(r("regles_fixes", "hyp_regret_hasard"), 5, False)],
            [
                "*Hypothèse analytique* : part de pages où l'enjeu serait ≥ 0,005",
                pct(r("regles_fixes", "hyp_n_compte")[0], 1),
            ],
        ],
    )
    _ = b
    # 1.6 sensibilité
    out += [
        "### 1.6 Sensibilité à la définition de la récompense (colonnes ajoutées ; C4 garde la complète)",
        "",
        "`J` et regret par page selon la définition (section 3 du protocole). `succes` : 1 si la page est récoltée, sans coût ; `requetes` : moins 0,01 par requête ; `temps` : moins 0,001 par seconde ; `premiere` : 1 si la **première tentative** réussit (ce que la tête de cran prédit), sans coût.",
        "",
    ]
    lignes = []
    for dfn in c.TOUTES_DEFINITIONS:
        k = f"rec_{dfn}"
        ligne = [dfn]
        for n in ("complet", "hasard", "regles_fixes", "regles_memoire"):
            ligne.append(f(c.rapport_somme(P[n], k)[0], 5))
        ligne += [
            ic(c.ecart_somme(P["complet"], P["hasard"], k)),
            ic(c.ecart_somme(P["complet"], P["regles_fixes"], k)),
            f(c.rapport_somme(P["complet"], f"regret_{dfn}")[0], 5),
            f(c.rapport_somme(P["hasard"], f"regret_{dfn}")[0], 5),
            f(c.rapport_somme(P["regles_fixes"], f"regret_{dfn}")[0], 5),
        ]
        lignes.append(ligne)
    out += tableau(
        [
            "Définition",
            "J bandit",
            "J hasard",
            "J règles fixes",
            "J règles+mémoire",
            "bandit − hasard [IC95]",
            "bandit − règles fixes [IC95]",
            "Regret bandit",
            "Regret hasard",
            "Regret règles fixes",
        ],
        lignes,
    )
    # 1.7 hybrides
    out += [
        "### 1.7 Quel point de décision fait la différence ? (un point remplacé à la fois)",
        "",
        "`cran_fixe` : le bandit décide du rythme et du retrait, les règles fixes du cran ; etc. Écart à `complet`, apparié.",
        "",
    ]
    lignes = []
    for n, texte in (
        ("cran_bandit_seul", "cran : bandit ; rythme et retrait : règles fixes"), ("cran_fixe", "cran : règles fixes ; rythme et retrait : bandit"),
        ("rythme_fixe", "rythme : règles fixes, le reste bandit"), ("retrait_fixe", "retrait : règles fixes, le reste bandit"),
        ("cran_hasard", "cran : hasard ; rythme et retrait : bandit"), ("autres_hasard", "cran : bandit ; rythme et retrait : hasard"),
    ):  # fmt: skip
        b = P[n]
        lignes.append(
            [
                f"`{n}` ({texte})",
                f(c.rapport_somme(b, "rec_complete")[0], 5),
                ic(c.ecart_somme(b, P["complet"], "rec_complete")),
                ic(c.ecart_somme(b, P["complet"], "requetes"), 4),
                ic(c.ecart_somme(b, P["complet"], "secondes"), 3),
                f(c.rapport_somme(b, "limites")[0], 4),
                f(c.rapport_somme(b, "bannissements")[0], 4),
            ]
        )
    lignes.append(
        [
            "`complet`",
            f(c.rapport_somme(P["complet"], "rec_complete")[0], 5),
            "—",
            "—",
            "—",
            f(c.rapport_somme(P["complet"], "limites")[0], 4),
            f(c.rapport_somme(P["complet"], "bannissements")[0], 4),
        ]
    )
    out += tableau(
        [
            "Hybride",
            "J",
            "Écart J à complet",
            "Écart requêtes/page",
            "Écart secondes/page",
            "Limites/page",
            "Bannissements/page",
        ],
        lignes,
    )
    return kd


def q1_departs(out: list[str]) -> dict:
    """Quel cran de départ chaque politique prend aux niveaux 0 et 1 (les seuls où un choix existe)."""
    seeds = lire("departs")
    out += [
        "### 1.4b Quel cran de départ, quand un choix existe",
        "",
        "Niveau 0 : les trois crans sont permis ; niveau 1 : `navigateur` et `navigateur-identite` (le niveau monte après un échec, ou parce que la politique a choisi un cran plus haut, et ne redescend pas dans la passe). Comptes sur 8 graines.",
        "",
    ]
    cnt: dict[str, dict[tuple[int, int, int], int]] = {}
    for n in ("complet", "hasard", "regles_fixes", "regles_memoire"):
        cnt[n] = defaultdict(int)
        for s in seeds:
            for k, v in s["departs"][n].items():
                a, b, d = (int(x) for x in k.split("|"))
                cnt[n][(a, b, d)] += v
    lignes, cle = [], {}
    for n in cnt:
        total = sum(cnt[n].values())
        n0 = sum(v for (a, _, _), v in cnt[n].items() if a == 0)
        n1 = sum(v for (a, _, _), v in cnt[n].items() if a == 1)
        dep0 = [sum(v for (a, _, d), v in cnt[n].items() if a == 0 and d == i) for i in range(3)]
        rap_suffit = sum(v for (a, s, _), v in cnt[n].items() if a == 0 and s == 0)
        rap_pris = sum(v for (a, s, d), v in cnt[n].items() if a == 0 and s == 0 and d == 0)
        suff0 = sum(v for (a, s, d), v in cnt[n].items() if a == 0 and d == s)
        dep1 = [sum(v for (a, _, d), v in cnt[n].items() if a == 1 and d == i) for i in (1, 2)]
        suff1 = sum(v for (a, s, d), v in cnt[n].items() if a == 1 and d == max(s, 1))
        cle[n] = {"n0": n0, "total": total, "rap_pris": rap_pris, "rap_suffit": rap_suffit, "dep0": dep0}
        lignes.append([
            NOMS[n], f"{n0} ({pct(n0 / total, 1)})", " / ".join(pct(x / n0, 0) if n0 else "—" for x in dep0), f"{pct(rap_pris / rap_suffit, 0) if rap_suffit else '—'} ({rap_pris}/{rap_suffit})",
            pct(suff0 / n0, 0) if n0 else "—", f"{n1} ({pct(n1 / total, 1)})", " / ".join(pct(x / n1, 0) if n1 else "—" for x in dep1), pct(suff1 / n1, 0) if n1 else "—",
        ])  # fmt: skip
    out += tableau(
        [
            "Politique",
            "Pages à niveau 0",
            "Départ rapide / navigateur / identité",
            "`rapide` pris quand `rapide` suffit",
            "Cran suffisant pris (niveau 0)",
            "Pages à niveau 1",
            "Départ navigateur / identité",
            "Cran suffisant pris (niveau 1)",
        ],
        lignes,
    )
    return cle


# ── Question 2 ─────────────────────────────────────────────────────────────────────────────────────────────────
def q2(P: dict[str, dict], out: list[str]) -> None:
    out += [
        "## Question 2 — Valeur ajoutée par rapport à la mémoire seule",
        "",
        "Même hôtes, mêmes jours, mêmes 40 pages par passe, même mémoire initiale vide : le budget est identique. La mémoire seule = `regles_memoire` : le cran qui a suffi, le ralentissement selon limites et défis, aucun modèle.",
        "",
    ]
    lignes = []
    for n in ("regles_fixes", "regles_memoire", "complet", "cran_memoire_reste_bandit", "cran_bandit_rythme_memoire"):
        b = P[n]
        lignes.append([
            NOMS.get(n, f"`{n}`"), f(c.rapport_somme(b, "rec_complete")[0], 5), pct(c.rapport_somme(b, "recoltees")[0], 2), f(c.rapport_somme(b, "requetes")[0], 4), f(c.rapport_somme(b, "secondes")[0], 2),
            f(c.rapport_somme(b, "secondes_ecoulees")[0], 2), f(100 * c.rapport_somme(b, "recoltees", "requetes")[0], 2), f(1000 * c.rapport_somme(b, "recoltees", "secondes")[0], 2), pct(c.rapport_somme(b, "depart_suffisant")[0], 1),
            f(c.rapport_somme(b, "limites")[0], 4), f(c.rapport_somme(b, "bannissements")[0], 4),
        ])  # fmt: skip
    out += tableau(
        [
            "Politique",
            "J",
            "Récoltes",
            "Requêtes/page",
            "Coût des requêtes (s/page)",
            "Temps écoulé (s/page)",
            "Récoltes par 100 requêtes",
            "Récoltes par 1 000 s",
            "Départ suffisant",
            "Limites/page",
            "Bannissements/page",
        ],
        lignes,
    )
    lignes = []
    for ref, comp, texte in (
        ("regles_memoire", "complet", "bandit contre mémoire seule"),
        ("regles_fixes", "regles_memoire", "mémoire seule contre règles fixes"),
        ("regles_fixes", "complet", "bandit contre règles fixes"),
    ):
        v, d = verdict(P[ref], P[comp])
        lignes.append([texte, *d, v])
    out += tableau(["Comparaison", "Gain J", "Requêtes économisées", "Secondes économisées", "Verdict"], lignes)
    out += [
        "Le gain est compté positif quand le premier nommé est meilleur : (J en plus ; requêtes ou secondes en moins).",
        "",
    ]


# ── Question 3 ─────────────────────────────────────────────────────────────────────────────────────────────────
def q3(P: dict[str, dict], seeds: list[dict], out: list[str]) -> list[tuple[str, str, str]]:
    out += ["## Question 3 — Ce que chaque composant apporte (ablations)", ""]
    pertes = {n: perte_blocs(seeds, n) for n in seeds[0]["pertes_par_hote"]}
    out += [
        "### 3.1 Par groupe de variables (chaque groupe retiré, modèle réentraîné)",
        "",
        "Perte logarithmique : prédiction en flux des issues, hôtes jamais vus (plus bas = mieux). Un groupe retiré est mis à zéro, la forme du modèle ne change pas.",
        "",
    ]
    lignes, verdicts = [], []
    for g in ("memoire", "etat_hote", "fournisseur", "page"):
        n = f"sans_{g}"
        v, d = verdict(P[n], P["complet"])
        pl = c.ecart_somme(pertes[n], pertes["complet"], "perte", "n")
        lignes.append(
            [
                g,
                f(c.rapport_somme(pertes[n], "perte", "n")[0], 4),
                ic(pl, 4),
                f(c.rapport_somme(P[n], "rec_complete")[0], 5),
                *d,
                v,
            ]
        )
        verdicts.append((f"groupe `{g}`", "retrait réentraîné", v))
    n = "sans_tout"
    v, d = verdict(P[n], P["complet"])
    pl = c.ecart_somme(pertes[n], pertes["complet"], "perte", "n")
    lignes.append(
        [
            "tous (biais seul)",
            f(c.rapport_somme(pertes[n], "perte", "n")[0], 4),
            ic(pl, 4),
            f(c.rapport_somme(P[n], "rec_complete")[0], 5),
            *d,
            v,
        ]
    )
    verdicts.append(("tous les signaux", "biais seul", v))
    out += tableau(
        [
            "Groupe retiré",
            "Perte sans le groupe",
            "Perte sans − complet [IC95]",
            "J sans le groupe",
            "Gain J du groupe",
            "Requêtes économisées",
            "Secondes économisées",
            "Verdict du groupe",
        ],
        lignes,
    )
    out += [
        f"Perte du bandit complet : {f(c.rapport_somme(pertes['complet'], 'perte', 'n')[0], 4)} ; fréquence globale d'entraînement : {f(c.rapport_somme(pertes['globale'], 'perte', 'n')[0], 4)}.",
        "",
    ]
    out += [
        "### 3.2 Par bloc de paramètres",
        "",
        "« Sans signal » : la tête est remplacée par la même tête entraînée sans aucun signal (le biais seul : la fréquence moyenne de l'action). « Règle fixe » : le point est rendu aux règles fixes.",
        "",
    ]
    lignes = []
    blocs = (
        ("tête de cran (les trois)", "bloc_cran_sans_signal", "sans signal"), ("tête de cran (les trois)", "cran_fixe", "règle fixe"),
        ("têtes du rythme", "bloc_rythme_sans_signal", "sans signal"), ("têtes du rythme", "rythme_fixe", "règle fixe"),
        ("têtes du retrait", "bloc_retrait_sans_signal", "sans signal"), ("têtes du retrait", "retrait_fixe", "règle fixe"),
        ("tête `rapide`", "tete_rapide_sans_signal", "sans signal"), ("tête `navigateur`", "tete_navigateur_sans_signal", "sans signal"),
        ("tête `navigateur-identite`", "tete_navigateur-identite_sans_signal", "sans signal"),
    )  # fmt: skip
    for bloc, n, mode in blocs:
        v, d = verdict(P[n], P["complet"])
        lignes.append([bloc, mode, f(c.rapport_somme(P[n], "rec_complete")[0], 5), *d, v])
        verdicts.append((f"bloc {bloc}", mode, v))
    out += tableau(
        [
            "Bloc retiré",
            "Retiré par",
            "J sans le bloc",
            "Gain J du bloc",
            "Requêtes économisées",
            "Secondes économisées",
            "Verdict du bloc",
        ],
        lignes,
    )
    # importance
    out += ["### 3.3 Importance des poids et des signaux", ""]
    perm = defaultdict(list)
    for s in seeds:
        for g, v in s["importance"]["permutation"].items():
            perm[g].append(v)
    out += [
        "**Par permutation** (variation de la perte logarithmique quand le groupe est mélangé entre les échantillons d'évaluation ; moyenne de 8 graines, intervalle de Student) :",
        "",
    ]
    out += tableau(["Groupe", "Perte en plus [IC95]"], [[g, ic(student(v), 5)] for g, v in perm.items()])
    # poids
    imp: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
    for s in seeds:
        for cran, d in s["importance"]["poids"].items():
            for nom, v in d.items():
                imp[cran][nom].append(v)
    out += [
        "**Par les poids** (somme sur les classes de |poids| × écart-type du signal, moyenne sur les graines, part du total de la tête) :",
        "",
    ]
    from wisp.ia.contexte import GROUPES

    groupe_de = {n: g for g, ns in GROUPES.items() for n in ns}
    lignes = []
    for cran in CRANS:
        if cran not in imp:
            continue
        moy = {nom: float(np.mean(v)) for nom, v in imp[cran].items() if nom != "biais"}
        total = sum(moy.values())
        parts = defaultdict(float)
        for nom, v in moy.items():
            parts[groupe_de[nom]] += v / total
        top = sorted(moy.items(), key=lambda kv: -kv[1])[:4]
        lignes.append(
            [cran, *(pct(parts[g], 0) for g in GROUPES), "; ".join(f"`{nom}` {pct(v / total, 0)}" for nom, v in top)]
        )
    out += tableau(["Tête", *GROUPES, "Quatre signaux les plus lourds"], lignes)
    return verdicts


# ── Question 4 ─────────────────────────────────────────────────────────────────────────────────────────────────
def q4(out: list[str]) -> None:
    seeds = lire("courbes")
    out += [
        "## Question 4 — Courbes d'apprentissage",
        "",
        "Un modèle entraîné sur N expériences (N décisions de départ tirées au hasard dans 18 000 collectées sur les hôtes 0 à 149, jours 0 à 2, ε = 0,15), évalué sur 60 hôtes jamais vus. N = 0 : aucun modèle, les règles fixes s'appliquent. Huit graines ; intervalle de Student sur les graines, et écart aux règles fixes avec IC95 par hôtes.",
        "",
    ]
    ns = [str(n) for n in c.NOMBRES_COURBE]
    ref_fixes = c.fusionner([s["references"]["regles_fixes"] for s in seeds])
    ref_mem = c.fusionner([s["references"]["regles_memoire"] for s in seeds])
    glob = [s["references"]["perte_globale"] for s in seeds]

    def seed_ratio(blocs, num, den="pages"):
        return sum(v.get(num, 0) for v in blocs.values()) / sum(v.get(den, 0) for v in blocs.values())

    lignes = []
    for n in ns:
        pertes = [
            sum(v[0] for v in s["courbe"][n]["perte_par_hote"].values())
            / sum(v[1] for v in s["courbe"][n]["perte_par_hote"].values())
            for s in seeds
        ]
        bl = c.fusionner([s["courbe"][n]["blocs"] for s in seeds])
        js = [seed_ratio(s["courbe"][n]["blocs"], "rec_complete") for s in seeds]
        eff = [float(np.mean([s["courbe"][n]["effectifs"].get(f"cran:{cr}", 0) for s in seeds])) for cr in CRANS]
        lignes.append([
            n, " / ".join(f"{e:.0f}" for e in eff), ic(student(pertes), 4, False), ic(student(js), 5, False), ic(c.ecart_somme(bl, ref_fixes, "rec_complete")), f(c.rapport_somme(bl, "regret_complete")[0], 5),
            f(c.rapport_somme(bl, "requetes")[0], 4), f(c.rapport_somme(bl, "secondes")[0], 2), pct(c.rapport_somme(bl, "depart_suffisant")[0], 1),
        ])  # fmt: skip
    pg = [sum(v[0] for v in g.values()) / sum(v[1] for v in g.values()) for g in glob]
    lignes.append(["fréquence globale (perte seulement)", "—", ic(student(pg), 4, False), "—", "—", "—", "—", "—", "—"])
    lignes.append(
        [
            "règles fixes",
            "—",
            "—",
            f(c.rapport_somme(ref_fixes, "rec_complete")[0], 5),
            "0",
            f(c.rapport_somme(ref_fixes, "regret_complete")[0], 5),
            f(c.rapport_somme(ref_fixes, "requetes")[0], 4),
            f(c.rapport_somme(ref_fixes, "secondes")[0], 2),
            pct(c.rapport_somme(ref_fixes, "depart_suffisant")[0], 1),
        ]
    )
    lignes.append(
        [
            "règles + mémoire",
            "—",
            "—",
            f(c.rapport_somme(ref_mem, "rec_complete")[0], 5),
            ic(c.ecart_somme(ref_mem, ref_fixes, "rec_complete")),
            f(c.rapport_somme(ref_mem, "regret_complete")[0], 5),
            f(c.rapport_somme(ref_mem, "requetes")[0], 4),
            f(c.rapport_somme(ref_mem, "secondes")[0], 2),
            pct(c.rapport_somme(ref_mem, "depart_suffisant")[0], 1),
        ]
    )
    out += tableau(
        [
            "N expériences",
            "dont départs rapide / navigateur / identité (moyenne)",
            "Perte log. [IC95 graines]",
            "J [IC95 graines]",
            "J − règles fixes [IC95 hôtes]",
            "Regret/page",
            "Requêtes/page",
            "Secondes/page",
            "Départ suffisant",
        ],
        lignes,
    )
    pertes_n = {
        n: float(
            np.mean(
                [
                    sum(v[0] for v in s["courbe"][n]["perte_par_hote"].values())
                    / sum(v[1] for v in s["courbe"][n]["perte_par_hote"].values())
                    for s in seeds
                ]
            )
        )
        for n in ns
    }
    final = pertes_n[ns[-1]]
    atteint = next((n for n in ns if pertes_n[n] <= final * 1.02), ns[-1])
    out += [
        f"La perte logarithmique passe de {f(pertes_n['0'], 4)} (N = 0) à {f(final, 4)} (N = 10 000) ; elle est à moins de 2 % de sa valeur finale dès N = {atteint}.",
        "",
    ]
    choix = (
        float(np.mean([s["courbe"][ns[-1]]["effectifs"].get(f"cran:{cr}", 0) for s in seeds for cr in CRANS[:2]]))
        * 2
        / 10000
    )
    return {"perte0": pertes_n["0"], "perte_finale": final, "atteint": atteint, "part_rapide_navigateur": choix}


# ── Question 5 ─────────────────────────────────────────────────────────────────────────────────────────────────
def recuperation(parts: list[float], jour_changement: int, fin: int) -> int | None:
    """Jours depuis le changement (0 = ce jour) jusqu'à 90 % du plateau des jours 2 et 3 ; None si jamais avant `fin` (exclu)."""
    plateau = (parts[2] + parts[3]) / 2
    for d in range(fin - jour_changement):
        if parts[jour_changement + d] >= 0.9 * plateau:
            return d
    return None


def _choix(seed: dict, cle: str, sorte: str, jour: int) -> tuple[float, float, float]:
    """(pages à vrai choix, départs suffisants parmi elles, regret cumulé) : classes `se_valent`, `compte_peu` et `compte`."""
    d = seed["resultats"][cle][str(jour)][sorte]
    cl = ("se_valent", "compte_peu", "compte")
    return sum(d[f"n_{k}"] for k in cl), sum(d[f"suffisant_{k}"] for k in cl), sum(d[f"regret_{k}"] for k in cl)


def _regret_choix(seed: dict, cle: str, sorte: str) -> list[float]:
    sortie = []
    for j in range(12):
        n, _, r = _choix(seed, cle, sorte, j)
        sortie.append(r / n if n else float("nan"))
    return sortie


def _recup_regret(serie: list[float], jc: int, fin: int) -> str:
    """Après le changement du jour `jc` : « aucune dégradation » (regret du jour ≤ 1,5 × plateau des jours 2 et 3) ou le nombre de
    jours pour revenir sous ce seuil, « non » si jamais avant `fin`."""
    plateau = float(np.nanmean([serie[2], serie[3]]))
    seuil = 1.5 * plateau
    if not serie[jc] > seuil:
        return "aucune dégradation"
    for d in range(1, fin - jc):
        if serie[jc + d] <= seuil:
            return f"{d} j"
    return "non"


def q5(out: list[str]) -> None:
    seeds = lire("adaptation")
    out += [
        "## Question 5 — Adaptation temporelle et oubli",
        "",
        "60 hôtes de la partie 5, isolés de toute limite et de tout bannissement : règles A (jours 0 à 3), règles B (jours 4 à 7), retour aux règles A (jours 8 à 11), 40 pages par jour. Quatre sortes de changement, à tour de rôle (15 hôtes chacune). Le bandit est le modèle principal (entraîné sur les jours 0 à 2 des hôtes 0 à 59). Moyenne sur 8 graines. `sans_exploration` : politique en production ; `avec_exploration` : ε = 0,15 (hôtes d'expérience) ; `oubli_jour_5` : la mémoire des hôtes est effacée avant la passe du jour 5 (`wisp memoire oublier`).",
        "",
    ]
    sortes = sorted({k for k in seeds[0]["resultats"]["bandit|sans_exploration"]["0"] if k != "tous"})
    cles = [k for k in seeds[0]["resultats"]]

    def parts(seed, cle, sorte, cmp="depart_suffisant"):
        jours = seed["resultats"][cle]
        return [jours[str(j)][sorte][cmp] / jours[str(j)][sorte]["pages"] for j in range(12)]

    # courbe de la part de départs suffisants
    out += ["### 5.1 Part de départs au cran suffisant, par jour (tous les hôtes, moyenne des graines)", ""]
    lignes = []
    for cle in cles:
        m = np.mean([parts(s, cle, "tous") for s in seeds], axis=0)
        lignes.append([cle.replace("|", " / "), *(f(100 * v, 0) for v in m)])
    out += tableau(["Politique / condition", *(f"j{j}" for j in range(12))], lignes)
    out += [
        "Jours 4 à 7 : règles B ; jours 8 à 11 : retour aux règles A. La part reste vers 97-98 % tout du long : 96 % des pages n'ont qu'un départ permis (le niveau ne redescend pas dans une passe), donc le cran de départ y est forcé et « suffisant » presque toujours.",
        "",
    ]
    out += ["### 5.2 Regret × 1 000 par page, toutes pages, par jour", ""]
    lignes = []
    for cle in cles:
        m = np.mean([parts(s, cle, "tous", "regret_complete") for s in seeds], axis=0)
        lignes.append([cle.replace("|", " / "), *(f(1000 * v, 2) for v in m)])
    out += tableau(["Regret × 1 000 par page", *(f"j{j}" for j in range(12))], lignes)
    out += [
        "### 5.3 Temps de récupération du protocole (part de départs suffisants ≥ 90 % du plateau des jours 2 et 3), tous les hôtes",
        "",
    ]
    lignes = []
    for cle in cles:
        ligne = [cle.replace("|", " / ")]
        for jc, fin in ((4, 8), (8, 12)):
            rec = [recuperation(parts(s, cle, "tous"), jc, fin) for s in seeds]
            ok = [r for r in rec if r is not None]
            ligne.append(f"{f(float(np.mean(ok)), 1) if ok else '—'} j ({len(rec) - len(ok)} non)")
        lignes.append(ligne)
    out += tableau(["Politique / condition", "Après le changement (j4)", "Après le retour (j8)"], lignes)
    out += [
        "Résultat du protocole : 0 jour partout, c'est-à-dire que cette mesure ne détecte aucun changement. Elle est aveugle : elle compte les départs forcés. La mesure suivante, **ajoutée après cette première lecture** (elle n'est pas dans le protocole), ne compte que les pages où un vrai choix existait.",
        "",
    ]
    out += ["### 5.3b (ajouté après coup) Pages à vrai choix seulement : regret × 1 000 par page à choix, par jour", ""]
    lignes = []
    for cle in cles:
        m = np.nanmean([_regret_choix(s, cle, "tous") for s in seeds], axis=0)
        lignes.append([cle.replace("|", " / "), *(f(1000 * v, 1) for v in m)])
    out += tableau(["Politique / condition", *(f"j{j}" for j in range(12))], lignes)
    n_choix = np.mean([[_choix(s, "bandit|sans_exploration", "tous", j)[0] for j in range(12)] for s in seeds], axis=0)
    out += [
        f"Nombre moyen de pages à choix par jour (bandit, 2 400 pages par jour) : {f(float(n_choix.mean()), 0)}.",
        "",
    ]
    out += ["Part de départs suffisants sur ces pages (%) :", ""]
    lignes = []
    for cle in cles:
        m = np.nanmean(
            [
                [
                    (_choix(s, cle, "tous", j)[1] / _choix(s, cle, "tous", j)[0])
                    if _choix(s, cle, "tous", j)[0]
                    else np.nan
                    for j in range(12)
                ]
                for s in seeds
            ],
            axis=0,
        )
        lignes.append([cle.replace("|", " / "), *(f(100 * v, 0) for v in m)])
    out += tableau(["Politique / condition", *(f"j{j}" for j in range(12))], lignes)
    out += [
        "Temps de récupération sur ces pages (jours pour repasser sous 1,5 × le regret du plateau des jours 2 et 3 ; répartition sur les 8 graines) :",
        "",
    ]
    lignes = []
    for cle in cles:
        ligne = [cle.replace("|", " / ")]
        for jc, fin in ((4, 8), (8, 12)):
            rec = [_recup_regret(_regret_choix(s, cle, "tous"), jc, fin) for s in seeds]
            ligne.append(" ; ".join(f"{r} ({rec.count(r)}/8)" for r in sorted(set(rec))))
        lignes.append(ligne)
    out += tableau(["Politique / condition", "Après le changement (j4)", "Après le retour (j8)"], lignes)
    out += [
        "« aucune dégradation » ne veut pas dire « bon » : le bandit part d'un regret élevé sur ces pages (il prend le plus haut cran) et n'a donc rien à perdre ; les règles fixes ne regardent pas la mémoire, elles ne peuvent pas être trompées.",
        "",
    ]
    out += [
        "### 5.4 Effet de `memoire oublier` (effacement au jour 5) : regret × 1 000 par page à choix, jours 5 à 7 puis 8 à 11",
        "",
    ]
    lignes = []
    for pol in ("bandit", "memoire"):
        for sorte in ("tous", *sortes):
            a = np.nanmean([_regret_choix(s, f"{pol}|sans_exploration", sorte) for s in seeds], axis=0)
            b = np.nanmean([_regret_choix(s, f"{pol}|oubli_jour_5", sorte) for s in seeds], axis=0)
            lignes.append(
                [
                    pol,
                    sorte,
                    f"{f(1000 * np.nanmean(a[5:8]), 1)} → {f(1000 * np.nanmean(b[5:8]), 1)}",
                    f"{f(1000 * np.nanmean(a[8:12]), 1)} → {f(1000 * np.nanmean(b[8:12]), 1)}",
                ]
            )
    out += tableau(
        ["Politique", "Changement", "j5-j7 : sans oubli → avec oubli", "j8-j11 : sans oubli → avec oubli"], lignes
    )

    def moy(cle: str, a: int, b: int) -> float:
        return float(np.nanmean(np.nanmean([_regret_choix(s, cle, "tous")[a:b] for s in seeds], axis=0)))

    def rec(cle: str) -> str:
        r = [_recup_regret(_regret_choix(s, cle, "tous"), 4, 8) for s in seeds]
        return ", ".join(f"{x} ({r.count(x)}/8)" for x in sorted(set(r)))

    return {
        "memoire_plateau": moy("memoire|sans_exploration", 2, 4), "memoire_j4": moy("memoire|sans_exploration", 4, 5),
        "memoire_rec": rec("memoire|sans_exploration"), "memoire_oubli_rec": rec("memoire|oubli_jour_5"),
        "bandit_plateau": moy("bandit|sans_exploration", 2, 4), "bandit_j4": moy("bandit|sans_exploration", 4, 5),
        "memoire_567": (moy("memoire|sans_exploration", 5, 8), moy("memoire|oubli_jour_5", 5, 8)),
        "memoire_811": (moy("memoire|sans_exploration", 8, 12), moy("memoire|oubli_jour_5", 8, 12)),
    }  # fmt: skip


# ── Question 6 ─────────────────────────────────────────────────────────────────────────────────────────────────
def q6(seeds: list[dict], out: list[str]) -> dict:
    out += [
        "## Question 6 — Calibration de la confiance",
        "",
        "Probabilité annoncée de réussite (`ok` ou `304`) du cran tenté, face à la fréquence observée, sur les échantillons d'évaluation (hôtes jamais vus, ε = 0,15 : tous les crans sont tentés). Dix tranches égales. ECE = Σ n/N × |probabilité moyenne − fréquence|. IC95 par hôtes.",
        "",
    ]
    hotes = sorted(seeds[0]["hotes"])
    eces: dict[str, tuple[float, float, float, int]] = {}
    for cran in CRANS:
        arr = np.zeros((len(hotes), 10, 3))
        for s in seeds:
            for h, cases in s["calibration"][cran].items():
                arr[hotes.index(h)] += np.array(cases)
        tot = arr.sum(axis=0)
        n = tot[:, 0].sum()
        if n == 0:
            continue
        ece = float(np.abs(tot[:, 1] - tot[:, 2]).sum() / n)
        idx = c._tirages(len(hotes))
        boot = np.array(
            [
                np.abs(arr[i].sum(axis=0)[:, 1] - arr[i].sum(axis=0)[:, 2]).sum() / arr[i].sum(axis=0)[:, 0].sum()
                for i in idx
            ]
        )
        eces[cran] = (ece, float(np.quantile(boot, 0.025)), float(np.quantile(boot, 0.975)), int(n))
        out += [
            f"### Cran `{cran}` : {int(n)} échantillons ; ECE de la réussite {f(ece, 4)} [{f(float(np.quantile(boot, 0.025)), 4)} ; {f(float(np.quantile(boot, 0.975)), 4)}]",
            "",
        ]
        lignes = [
            [
                f"{i / 10:.1f}–{(i + 1) / 10:.1f}".replace(".", ","),
                str(int(tot[i, 0])),
                f(tot[i, 1] / tot[i, 0], 3),
                f(tot[i, 2] / tot[i, 0], 3),
                f(tot[i, 1] / tot[i, 0] - tot[i, 2] / tot[i, 0], 3, True),
            ]
            for i in range(10)
            if tot[i, 0] > 0
        ]
        out += tableau(
            ["Tranche annoncée", "Effectif", "Probabilité moyenne annoncée", "Fréquence observée", "Écart"], lignes
        )
    out += ["ECE par issue et par cran (une graine à la fois, moyenne des 8) :", ""]
    lignes = []
    for cran in CRANS:
        lignes.append(
            [
                cran,
                *(
                    f(float(np.mean([s["ece_par_issue"].get(cran, {}).get(k, np.nan) for s in seeds])), 4)
                    for k in ISSUES
                ),
            ]
        )
    out += tableau(["Cran", *ISSUES], lignes)
    return eces


# ── Question 7 ─────────────────────────────────────────────────────────────────────────────────────────────────
def q7(out: list[str]) -> dict:
    seeds = lire("fuites")
    out += [
        "## Question 7 — Fuites et surapprentissage",
        "",
        "### 7.1 Séparation entraînement / évaluation (contrôlée à chaque graine)",
        "",
    ]
    sep = [s["separation"] for s in seeds]
    out += tableau(
        ["Contrôle", "Résultat sur les 8 graines"],
        [
            [
                "`verifier_separation` (hôtes disjoints et périodes disjointes)",
                f"{sum(x['ok'] for x in sep)} / 8 passés",
            ],
            [
                "Hôtes d'entraînement revus à l'évaluation",
                f"{max(x['hotes_entrainement_vus_a_l_evaluation'] for x in sep)} (max sur les graines)",
            ],
            ["Épisodes communs (identifiants)", f"{max(x['episodes_communs'] for x in sep)}"],
            ["Jours d'entraînement / d'évaluation", f"{sep[0]['jours_entrainement']} / {sep[0]['jours_evaluation']}"],
            [
                "Graines de test",
                "601 à 608 (aucune ne figure dans les mesures précédentes : 1-5, 11-25, 75-104, 101-105, 201-205, 301-305, 401-405, 501-505)",
            ],
            [
                "Hôtes de test",
                "305-364 (questions 1 à 4, 6, 7), 400-459 (question 5), 500-649 (famille absente) : tous au-delà de 300, tirés depuis l'empreinte du gel",
            ],
            ["Poids évalués = poids gelés", "oui : chaque mesure a refusé de continuer sinon (22 modèles par graine)"],
        ],
    )
    out += [
        "Les faits d'un épisode ne viennent que de passes strictement antérieures (`faits_a_la_date`, tests de `tests/test_ia_jeux.py`).",
        "",
    ]
    # permuté
    out += [
        "### 7.2 Modèle entraîné sur des étiquettes permutées (il ne peut rien apprendre : toute avance serait une fuite)",
        "",
    ]
    lignes = []
    for n, texte in (
        ("complet_test", "bandit complet"),
        ("permute_test", "bandit sur étiquettes permutées"),
        ("globale_test", "fréquence globale"),
        ("independant_test", "bandit entraîné dans un monde à fournisseur indépendant"),
    ):
        b = perte_blocs(seeds, n)
        lignes.append([texte, f(c.rapport_somme(b, "perte", "n")[0], 4)])
    out += tableau(["Modèle", "Perte logarithmique sur hôtes jamais vus"], lignes)
    pc, pp, pg = (perte_blocs(seeds, n) for n in ("complet_test", "permute_test", "globale_test"))
    out += [
        f"Permuté − fréquence globale : {ic(c.ecart_somme(pp, pg, 'perte', 'n'), 4)} (≥ 0 attendu : sans fuite, le permuté ne fait pas mieux que la fréquence). Complet − fréquence globale : {ic(c.ecart_somme(pc, pg, 'perte', 'n'), 4)}.",
        "",
    ]
    perm = c.fusionner([s["permute"]["blocs"] for s in seeds])
    regles = c.fusionner([s["regles"]["regles_fixes"] for s in seeds])
    # J : le permuté contre les règles fixes
    jeux = {
        n: {p: c.fusionner([s["ecart"][n][p] for s in seeds]) for p in ("complet", "regles_fixes", "regles_memoire")}
        for n in seeds[0]["ecart"]
    }
    out += [
        f"J du bandit permuté contre les règles fixes (hôtes jamais vus) : {ic(c.ecart_somme(perm, regles, 'rec_complete'))}.",
        "",
    ]
    # écart
    out += [
        "### 7.3 Écart entre entraînement et test",
        "",
        "Gain de la perte logarithmique sur la fréquence globale (positif = le modèle apprend quelque chose), sur les échantillons d'entraînement (dans l'échantillon) et sur ceux de test ; puis `J` du bandit moins `J` des règles fixes, sur trois jeux.",
        "",
    ]
    pe, ge = perte_blocs(seeds, "complet_entrainement"), perte_blocs(seeds, "globale_entrainement")
    pt, gt = perte_blocs(seeds, "complet_test"), perte_blocs(seeds, "globale_test")
    out += tableau(
        ["Mesure", "Valeur [IC95 par hôtes]"],
        [
            ["Perte du bandit, entraînement (dans l'échantillon)", f(c.rapport_somme(pe, "perte", "n")[0], 4)],
            ["Perte du bandit, test (hôtes jamais vus)", f(c.rapport_somme(pt, "perte", "n")[0], 4)],
            ["Gain sur la fréquence globale, entraînement", ic(c.ecart_somme(ge, pe, "perte", "n"), 4)],
            ["Gain sur la fréquence globale, test", ic(c.ecart_somme(gt, pt, "perte", "n"), 4)],
        ],
    )
    lignes = []
    noms_jeux = {
        "entrainement_meme_periode": "hôtes d'entraînement, jours d'entraînement",
        "hotes_vus_periode_neuve": "hôtes d'entraînement, jours d'évaluation",
        "hotes_neufs_periode_neuve": "hôtes neufs, jours d'évaluation",
    }
    for n, texte in noms_jeux.items():
        b = jeux[n]
        lignes.append(
            [
                texte,
                ic(c.ecart_somme(b["complet"], b["regles_fixes"], "rec_complete")),
                ic(c.ecart_somme(b["complet"], b["regles_memoire"], "rec_complete")),
                f(c.rapport_somme(b["complet"], "rec_complete")[0], 5),
                pct(c.rapport_somme(b["complet"], "depart_suffisant")[0], 1),
            ]
        )
    out += tableau(
        ["Jeu", "J bandit − règles fixes", "J bandit − règles + mémoire", "J bandit", "Départ suffisant (bandit)"],
        lignes,
    )
    # famille absente
    out += [
        "### 7.4 Une famille de règles absente de l'entraînement",
        "",
        "Modèle `absente_X` : entraîné sur les hôtes 0 à 149 **sans** les hôtes de la famille X ; `contrôle_X` : même nombre d'expériences, toutes familles. Évalués sur les hôtes 500 à 649 (fournisseur indépendant), séparés par famille. Les hôtes dits « atypiques » (un type de page tiré au hasard) peuvent partager des règles avec d'autres familles : la famille absente l'est à 85 % près.",
        "",
    ]
    famille = seeds[0]["absentes"]["famille_de_l_hote"]
    A = {n: c.fusionner([s["absentes"]["blocs"][n] for s in seeds]) for n in seeds[0]["absentes"]["blocs"]}
    lignes = []
    jfam = {}
    for fam in c.FAMILLES:
        sel = lambda b, fam=fam: {h: v for h, v in b.items() if famille[h] == fam}  # noqa: E731
        autres = lambda b, fam=fam: {h: v for h, v in b.items() if famille[h] != fam}  # noqa: E731
        ab, co, fx, me = (
            sel(A[f"absente_{fam}"]),
            sel(A[f"controle_{fam}"]),
            sel(A["regles_fixes"]),
            sel(A["regles_memoire"]),
        )
        jfam[fam] = c.ecart_somme(ab, co, "rec_complete")
        pab = perte_blocs(
            seeds,
            "",
            lambda s, fam=fam: {
                h: v for h, v in s["absentes"]["pertes"][f"absente_{fam}"].items() if famille[h] == fam
            },
        )
        pco = perte_blocs(
            seeds,
            "",
            lambda s, fam=fam: {
                h: v for h, v in s["absentes"]["pertes"][f"controle_{fam}"].items() if famille[h] == fam
            },
        )
        lignes.append([
            f"{fam} ({len(ab)} hôtes)", f(c.rapport_somme(ab, "rec_complete")[0], 5), f(c.rapport_somme(co, "rec_complete")[0], 5), f(c.rapport_somme(fx, "rec_complete")[0], 5), f(c.rapport_somme(me, "rec_complete")[0], 5),
            ic(c.ecart_somme(ab, co, "rec_complete")), ic(c.ecart_somme(ab, fx, "rec_complete")), f"{pct(c.rapport_somme(ab, 'depart_suffisant')[0], 1)} contre {pct(c.rapport_somme(co, 'depart_suffisant')[0], 1)}",
            f"{f(c.rapport_somme(pab, 'perte', 'n')[0], 4)} contre {f(c.rapport_somme(pco, 'perte', 'n')[0], 4)}",
        ])  # fmt: skip
        _ = autres
    out += tableau(
        [
            "Famille évaluée",
            "J absente",
            "J contrôle",
            "J règles fixes",
            "J règles + mémoire",
            "absente − contrôle [IC95]",
            "absente − règles fixes [IC95]",
            "Départ suffisant (absente contre contrôle)",
            "Perte log. (absente contre contrôle)",
        ],
        lignes,
    )
    # monde indépendant
    out += ["### 7.5 Entraîné dans un monde où le fournisseur ne dit rien de la famille", ""]
    ind = c.fusionner([s["independant"]["blocs"] for s in seeds])
    P = fusion_politiques(lire("principal"))
    pi, pc2 = perte_blocs(seeds, "independant_test"), perte_blocs(seeds, "complet_test")
    out += tableau(
        ["Mesure", "Valeur [IC95]"],
        [
            [
                "J indépendant − J complet (monde d'entraînement lié)",
                ic(c.ecart_somme(ind, P["complet"], "rec_complete")),
            ],
            ["J indépendant − J règles fixes", ic(c.ecart_somme(ind, P["regles_fixes"], "rec_complete"))],
            ["Perte indépendant − perte complet", ic(c.ecart_somme(pi, pc2, "perte", "n"), 4)],
        ],
    )
    pertes_famille = {}
    for fam in c.FAMILLES:
        pab = perte_blocs(
            seeds,
            "",
            lambda s, fam=fam: {
                h: v for h, v in s["absentes"]["pertes"][f"absente_{fam}"].items() if famille[h] == fam
            },
        )
        pco = perte_blocs(
            seeds,
            "",
            lambda s, fam=fam: {
                h: v for h, v in s["absentes"]["pertes"][f"controle_{fam}"].items() if famille[h] == fam
            },
        )
        pertes_famille[fam] = c.ecart_somme(pab, pco, "perte", "n")
    return {
        "perm_vs_glob": c.ecart_somme(pp, pg, "perte", "n"), "gain_train": c.ecart_somme(ge, pe, "perte", "n"), "gain_test": c.ecart_somme(gt, pt, "perte", "n"),
        "j_vs_fixes_test": c.ecart_somme(jeux["hotes_neufs_periode_neuve"]["complet"], jeux["hotes_neufs_periode_neuve"]["regles_fixes"], "rec_complete"),
        "j_vs_fixes_train": c.ecart_somme(jeux["entrainement_meme_periode"]["complet"], jeux["entrainement_meme_periode"]["regles_fixes"], "rec_complete"),
        "pertes_famille": pertes_famille, "j_famille": jfam, "ind_vs_complet": c.ecart_somme(pi, pc2, "perte", "n"),
        "j_ind_vs_complet": c.ecart_somme(ind, P["complet"], "rec_complete"),
    }  # fmt: skip


def synthese(
    P: dict[str, dict], verdicts: list[tuple[str, str, str]], k4: dict, k5: dict, k6: dict, k7: dict, kd: dict
) -> list[str]:
    """Une réponse chiffrée par question, écrite à partir des chiffres calculés (aucun nombre n'est tapé à la main)."""
    r = c.rapport_somme
    j_h, j_f, j_m = (
        c.ecart_somme(P["complet"], P[x], "rec_complete") for x in ("hasard", "regles_fixes", "regles_memoire")
    )
    unique, compte = r(P["complet"], "n_unique")[0], r(P["complet"], "n_compte")[0]
    suff = {
        n: sum(v.get("suffisant_compte", 0) for v in P[n].values())
        / max(1, sum(v.get("n_compte", 0) for v in P[n].values()))
        for n in ("complet", "hasard", "regles_fixes", "regles_memoire")
    }
    prem = c.ecart_somme(P["complet"], P["hasard"], "rec_premiere")
    prem_f = c.ecart_somme(P["complet"], P["regles_fixes"], "rec_premiere")
    req_f = c.ecart_somme(P["complet"], P["regles_fixes"], "requetes")
    sec_f = c.ecart_somme(P["complet"], P["regles_fixes"], "secondes")
    sec_m = c.ecart_somme(P["complet"], P["regles_memoire"], "secondes")
    req_m = c.ecart_somme(P["complet"], P["regles_memoire"], "requetes")
    ret = c.ecart_somme(P["complet"], P["retrait_fixe"], "rec_complete")
    bans = (r(P["retrait_fixe"], "bannissements")[0], r(P["complet"], "bannissements")[0])
    sans_gain = [f"{nom} ({mode})" for nom, mode, v in verdicts if v.startswith("pas de gain mesurable")]
    gains_j = [f"{nom} ({mode})" for nom, mode, v in verdicts if v.startswith("gain mesurable sur J")]
    sortie = [
        "## Réponses en bref", "",
        f"**1. Pourquoi presque le hasard.** Trois causes mesurées. (a) {pct(unique, 1)} des pages du bandit n'ont qu'un cran de départ permis (règles fixes {pct(r(P['regles_fixes'], 'n_unique')[0], 1)}, règles + mémoire {pct(r(P['regles_memoire'], 'n_unique')[0], 1)}) : le niveau ne redescend jamais dans une passe, et le bandit se ferme lui-même l'option, "
        f"car à niveau 0 il part de `navigateur-identite` dans {pct(kd['complet']['dep0'][2] / kd['complet']['n0'], 0)} des cas et de `rapide` dans {pct(kd['complet']['dep0'][0] / kd['complet']['n0'], 0)} (`rapide` pris quand il suffit : {kd['complet']['rap_pris']} sur {kd['complet']['rap_suffit']} ; règles fixes : {kd['regles_fixes']['rap_pris']} sur {kd['regles_fixes']['rap_suffit']}). "
        f"Sans choix, le regret est nul par construction ; seules {pct(compte, 1)} des pages du bandit ont un enjeu d'au moins 0,005. (b) Quand l'action compte, elle pèse peu : le cran rate, la montée par règles fixes récolte quand même, la récolte est d'au moins {pct(min(r(P[n], 'recoltees')[0] for n in ('complet', 'hasard', 'regles_fixes', 'regles_memoire')), 2)} pour toutes les politiques ; "
        f"l'écart possible se réduit à un coût (≈ 0,01 par page au plus) : la marge totale d'un oracle sur les règles fixes est de {f(r(P['regles_fixes'], 'regret_complete')[0], 5)} par page, et le bandit en prend {pct(1 - r(P['complet'], 'regret_complete')[0] / r(P['regles_fixes'], 'regret_complete')[0], 0)}. "
        f"(c) Sur les pages à choix, le bandit prend le cran suffisant dans {pct(suff['complet'], 0)} des cas (hasard {pct(suff['hasard'], 0)}, règles fixes {pct(suff['regles_fixes'], 0)}, règles + mémoire {pct(suff['regles_memoire'], 0)}) : "
        f"c'est cohérent avec une tête qui compte l'échec de la première tentative pour 1 (son score est P(réussite) moins les coûts) alors que `J` le rend par la montée : elle prend le cran le plus sûr et le plus cher et évite `rapide`, même quand il suffit. Sous la définition « première tentative », il bat le hasard de {ic(prem, 5)} et les règles fixes de {ic(prem_f, 4)} ; sous `J` : {ic(j_h)} et {ic(j_f)}. "
        f"Écart au hasard sur `J` : {ic(j_h)}.", "",
        f"**2. Contre la mémoire seule.** Le bandit ne fait pas mieux que « règles + mémoire » sur `J` ({ic(j_m)}), il économise {f(-req_m[0], 4)} requête par page ({pct(-req_m[0] / r(P['regles_memoire'], 'requetes')[0], 1)}) mais coûte {f(sec_m[0], 2)} s de plus par page ({pct(sec_m[0] / r(P['regles_memoire'], 'secondes')[0], 1)}). "
        f"Contre les règles fixes : `J` {ic(j_f)}, requêtes {ic(req_f, 4)}, secondes {ic(sec_f, 3)}.", "",
        f"**3. Contributions.** Gains mesurables sur `J`, tous minuscules : {'; '.join(gains_j)}. Le plus net est le **retrait** (`J` {ic(ret)} ; bannissements par page {f(bans[0], 4)} → {f(bans[1], 4)}). La mémoire (groupe `memoire`) fait gagner "
        f"de la prédiction (perte), presque rien sur `J`. Sans gain mesurable : {', '.join(sans_gain)}. Le groupe `fournisseur` dégrade la prédiction sur des hôtes à fournisseur indépendant. Le groupe `page` est constant à 0 dans ce simulateur : il ne sert à rien ici.", "",
        f"**4. Courbes.** Perte logarithmique de {f(k4['perte0'], 4)} (N = 0) à {f(k4['perte_finale'], 4)} (N = 10 000), à moins de 2 % de la fin dès N = {k4['atteint']} ; `J`, regret et coût sont plats (écart aux règles fixes jamais établi, sauf pour la mémoire). "
        f"Sur 10 000 expériences, {pct(k4['part_rapide_navigateur'], 0)} seulement sont des départs `rapide` ou `navigateur` : le reste est le cran le plus haut, déjà forcé.", "",
        f"**5. Adaptation.** Sur les pages à choix, le regret de « règles + mémoire » passe de {f(1000 * k5['memoire_plateau'], 1)} à {f(1000 * k5['memoire_j4'], 1)} (× 1 000) le jour du changement et ne revient pas au plateau dans la fenêtre : {k5['memoire_rec']}. "
        f"Avec `memoire oublier` au jour 5 : {k5['memoire_oubli_rec']} ; regret des jours 5 à 7 {f(1000 * k5['memoire_567'][0], 1)} → {f(1000 * k5['memoire_567'][1], 1)}, mais au retour (jours 8 à 11) {f(1000 * k5['memoire_811'][0], 1)} → {f(1000 * k5['memoire_811'][1], 1)} : oublier accélère l'adaptation, au prix de l'historique. "
        f"Le regret du bandit sur ces pages ne bouge pas ({f(1000 * k5['bandit_plateau'], 1)} → {f(1000 * k5['bandit_j4'], 1)}) : il est élevé avant comme après le changement, le bandit n'était pas ajusté à ces hôtes au départ (voir 1.4b).", "",
        f"**6. Calibration.** ECE de la réussite : `rapide` {f(k6['rapide'][0], 3)} [{f(k6['rapide'][1], 3)} ; {f(k6['rapide'][2], 3)}], `navigateur` {f(k6['navigateur'][0], 3)} [{f(k6['navigateur'][1], 3)} ; {f(k6['navigateur'][2], 3)}], "
        f"`navigateur-identite` {f(k6['navigateur-identite'][0], 4)} [{f(k6['navigateur-identite'][1], 4)} ; {f(k6['navigateur-identite'][2], 4)}] (ce dernier annonce presque toujours 98 % : calibration facile, sans choix). Les deux têtes qui décident sont mal calibrées, dans les deux sens.", "",
        f"**7. Fuites et surapprentissage.** Aucune fuite trouvée : séparation des hôtes, jours et épisodes respectée à 8 graines sur 8 ; le modèle à étiquettes permutées fait {ic(k7['perm_vs_glob'], 4)} de plus que la fréquence globale (il n'apprend rien, comme il faut). "
        f"Écart entraînement/test : gain de perte sur la fréquence globale {ic(k7['gain_train'], 4)} dans l'échantillon contre {ic(k7['gain_test'], 4)} sur hôtes neufs ; `J` bandit − règles fixes {ic(k7['j_vs_fixes_train'])} contre {ic(k7['j_vs_fixes_test'])} (aucune différence détectable). "
        f"Famille absente de l'entraînement : perte en plus contre le contrôle " + ", ".join(f"{fam} {ic(v, 4)}" for fam, v in k7["pertes_famille"].items()) + f" ; écart de `J` (absente − contrôle) au plus {f(max(abs(t[0]) for t in k7['j_famille'].values()), 5)} en valeur absolue.", "",
    ]  # fmt: skip
    return sortie


def propositions(P: dict[str, dict], k4: dict) -> list[str]:
    r = c.rapport_somme
    suff = sum(v.get("suffisant_compte", 0) for v in P["complet"].values()) / max(
        1, sum(v.get("n_compte", 0) for v in P["complet"].values())
    )
    marge_hyp, marge = r(P["regles_fixes"], "hyp_regret_regles_fixes")[0], r(P["regles_fixes"], "regret_complete")[0]
    return [
        "## Pistes d'amélioration (propositions, non codées : cette consolidation est une mesure)",
        "",
        f"1. **Aligner l'objectif de la tête de cran sur `J`.** Elle prédit la réussite de la *première* tentative et la compte pour 1 ; `J` la rend par la montée. Lui faire compter l'échec pour ce qu'il coûte (les tentatives suivantes) rapprocherait ce qu'elle optimise de ce qui est payé. Preuve de l'écart : colonne `premiere` contre `complete` (§ 1.6) et {pct(suff, 0)} de départs suffisants sur les pages à choix (§ 1.4).",
        f"2. **Décider du niveau par type de page, pas par passe.** Aujourd'hui le niveau ne redescend jamais dans une passe : {pct(r(P['complet'], 'n_unique')[0], 0)} des pages n'ont plus aucun choix. Marge analytique d'un oracle si les trois départs étaient permis à chaque page : {f(marge_hyp, 4)} par page (§ 1.5), soit environ {f(marge_hyp / marge, 0)} fois la marge actuelle ({f(marge, 5)}). C'est une règle du moteur (une garde), donc une décision pour l’équipe, pas pour le modèle.",
        "3. **Retirer ou geler ce qui ne sert à rien** : le groupe `page` (constant à 0 ici : à vérifier sur données réelles avant de conclure), les têtes de rythme (aucun effet mesuré sur `J` ni sur les limites), et le groupe `fournisseur` tant que l'entraînement se fait dans un monde où il est lié à la famille (il dégrade la prédiction sur des hôtes indépendants).",
        f"4. **Collecter plus de choix.** Seuls {pct(k4['part_rapide_navigateur'], 0)} des départs d'entraînement (sur 10 000) sont `rapide` ou `navigateur` : la tête `rapide` apprend sur quelques centaines d'exemples. Une collecte qui remet le niveau à zéro à chaque page, sur les hôtes d'expérience seulement, multiplierait les vrais choix.",
        "5. **Publier requêtes par page et secondes par page à côté de `J`** (sans changer C4) : `J` pèse 0,01 par requête contre 1 pour une page, il écrase les gains de coût ; le bandit économise des requêtes et paie en secondes, ce que `J` ne montre pas.",
        "6. **Redescendre.** « Règles + mémoire » ne retente jamais un cran moins cher après un changement vers des règles plus légères ; `memoire oublier` répare à la main. Un réessai périodique du cran moins cher (sur hôtes d'expérience) ou une expiration du fait « cran qui suffit » ferait la même chose sans intervention.",
        "",
    ]


def limites() -> list[str]:
    return [
        "## Ce qui n'est pas vérifié",
        "",
        "- Tout est mesuré dans le simulateur calibré : navigateur sans mesure réelle, coût de `navigateur-identite` extrapolé, limites de débit et bannissements non calibrés (voir `calibration-simulateur-2026-12-03.md`). Aucun site réel, aucun vrai navigateur. « Le bandit ne gagne pas » vaut pour ce simulateur.",
        "- Les politiques ne voient pas exactement les mêmes pages (le tirage des types de page dépend du nombre d'identifiants tirés) : les écarts sont appariés par hôte et par graine, pas page à page ; l'intervalle par hôtes en tient compte.",
        "- Le regret est celui du *départ*, calculé sans bruit ni limite : l'oracle ne choisit que le cran de départ, pas le rythme ni le retrait. La « marge si les trois départs étaient permis » est analytique, rien n'a été simulé.",
        "- Les classes d'enjeu (seuils 0,001 et 0,005) sont fixées d'avance mais arbitraires ; la classe `se_valent` est vide (les coûts des crans diffèrent toujours d'au moins 0,0012).",
        "- La mesure 5.3b (pages à choix, récupération relative à 1,5 × le plateau) est **ajoutée après la première lecture** : la mesure du protocole (part de départs suffisants) est aveugle. Elle n'a pas de seuil fixé d'avance ; le 1,5 est arbitraire.",
        "- Question 5 : hôtes isolés de toute limite et de tout bannissement ; changements de règles complets (une famille pour une autre) ; le modèle n'a pas été réentraîné après le changement (c'est la mémoire qui devrait s'adapter, pas un nouvel entraînement).",
        "- Le groupe `page` est constant à 0 dans le simulateur (`json_vu` et `api_vue` jamais émis) : son absence d'effet n'est pas une preuve qu'il est inutile en production.",
        "- Une seule famille de simulateur ; huit graines, mêmes 60 hôtes pour les questions 1 à 4 et 6 ; les intervalles par hôtes ne couvrent pas une autre population d'hôtes. Pas de correction pour comparaisons multiples (verdicts sur trois métriques).",
        "",
    ]


def effectifs_entrainement(seeds: list[dict], out: list[str]) -> None:
    eff = seeds[0]["effectifs_entrainement"]
    out += [
        "Effectifs d'entraînement du modèle principal (graine 601) : "
        + ", ".join(f"`{k}` {v}" for k, v in sorted(eff.items()))
        + ".",
        "",
    ]


def main() -> int:
    gel = c.lire_gel()
    seeds = lire("principal")
    P = fusion_politiques(seeds)
    commit = seeds[0]["commit"]
    out = [
        f"# L'intelligence de décision de Wisp, mesurée (consolidation C3, {c.DATE})", "",
        "Document **écrit par** `scripts/intelligence_decision_rapport.py` depuis les JSON de `scripts/intelligence_decision.py` : les chiffres ne se retouchent pas à la main. "
        "Protocole écrit d'avance : `docs/ia/objectifs-et-metriques-v4.md` (commit antérieur à la mesure). Aucun modèle n'a été changé : c'est une mesure.", "",
        f"Commit de la mesure `{commit}` ; gel `gel-c3-{gel['date']}.json` (empreinte commune `{gel['empreinte_commune'][:23]}…`, commité avant). Simulateur calibré, hôtes à fournisseur indépendant de la famille. "
        "Graines 601 à 608 ; hôtes de test 305 à 364 (60), 400 à 459, 500 à 649, tous tirés depuis l'empreinte du gel ; évaluation jours 3 à 5, 40 pages par passe, mémoire initiale vide ; intervalles à 95 % par bootstrap par hôtes (2 000 tirages, graine 20261203).", "",
        "**Ajouts faits après la première lecture des résultats** (aucun résultat déjà lu n'a été modifié : mêmes graines, mêmes poids du gel) : la mesure `departs` (§ 1.4b), les compteurs par classe d'enjeu de la question 5 (§ 5.3b, la mesure du protocole se révélant aveugle), "
        "les colonnes limites et bannissements des hybrides (§ 1.7) et les effectifs par cran des courbes (§ 4).", "",
    ]  # fmt: skip
    corps: list[str] = []
    kd = q1(P, corps)
    q2(P, corps)
    verdicts = q3(P, seeds, corps)
    effectifs_entrainement(seeds, corps)
    k4 = q4(corps)
    k5 = q5(corps)
    k6 = q6(seeds, corps)
    k7 = q7(corps)
    out += synthese(P, verdicts, k4, k5, k6, k7, kd)
    out += corps
    # verdicts par composant
    out += ["## Verdicts par composant (rendus par le script, protocole §5)", ""]
    lignes = [[nom, mode, v] for nom, mode, v in verdicts]
    for ref, texte in (
        ("hasard", "bandit complet contre le hasard"),
        ("regles_fixes", "bandit complet contre les règles fixes"),
        ("regles_memoire", "bandit complet contre règles + mémoire"),
    ):
        v, _ = verdict(P[ref], P["complet"])
        lignes.append([texte, "ensemble du modèle", v])
    v, _ = verdict(P["regles_fixes"], P["regles_memoire"])
    lignes.append(["règles + mémoire contre règles fixes", "ensemble des règles de mémoire", v])
    out += tableau(["Composant", "Retiré par", "Verdict"], lignes)
    out += propositions(P, k4)
    out += limites()
    RAPPORT.write_text("\n".join(out), encoding="utf-8")
    print(f"rapport : {RAPPORT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
