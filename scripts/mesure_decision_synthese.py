"""Synthèse du rapport de la partie 2 : estimateurs hors politique contre la valeur vraie, couverture après exploration,
limites, et le tableau « tenu / non tenu » des critères C1 à C9.

    uv run python scripts/mesure_decision_synthese.py --tests "1843 passés, 0 échoués" --chrome outputs/essais/<dossier>/resultats.json

Écrit la section `limites` de `docs/essais/decision-partie2-<date>.md` (jamais retouchée à la main). Les estimateurs sont
mesurés sur les hôtes du lot de validation (60 à 74, graines 1 à 5), jamais sur le lot final : aucun modèle n'y est lu.
Les critères C1 à C7 et C9 viennent du JSON du lot final, C2 aussi du JSON de la mesure Chrome, C8 de `--tests`.
"""

# ruff: noqa: E501 — textes de rapport et tableaux

from __future__ import annotations

import argparse
import json
import re
import statistics
import sys
from collections import Counter
from datetime import date
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from _sections_decision import ecrire_section  # noqa: E402

from wisp.ia.banc import Simulateur, generer_hotes  # noqa: E402
from wisp.ia.collecte import collecter  # noqa: E402
from wisp.ia.contexte import ContexteV1  # noqa: E402
from wisp.ia.hors_politique import (  # noqa: E402
    doublement_robuste,
    ipw,
    politique_deterministe,
    snipw,
    valeur_immediate_vraie,
)
from wisp.ia.jeux import echantillons_cran  # noqa: E402
from wisp.memoire.producteur import commit_de_wisp  # noqa: E402
from wisp.memoire.schema import CRANS  # noqa: E402

MONDE, EPSILON, PAGES, GRAINES = 1, 0.15, 40, range(1, 6)
CRITERES = ("C1", "C2", "C3", "C4", "C5", "C6", "C7", "C8", "C9")


def _oracle(sim):
    def choisir(e):
        suffisant = CRANS.index(sim.cran_suffisant(e.hote, e.type_page, e.jour))
        return next(a for a in e.possibles if CRANS.index(a) >= suffisant)

    return politique_deterministe(choisir)


def estimateurs() -> list[str]:
    """Chaque estimateur contre la valeur vraie du simulateur, sur les mêmes contextes, 5 simulations (graines 1 à 5)."""
    ctx = ContexteV1()
    politiques = {
        "oracle (cran suffisant)": lambda sim: _oracle(sim),
        "toujours le plus bas": lambda sim: politique_deterministe(lambda e: e.possibles[0]),
    }
    lignes = [
        "| Politique évaluée | Estimateur | Écrêtage | Écart absolu moyen à la valeur vraie | IC95 contient la vérité | ESS moyen / n | Poids écrêtés (moyenne) |",
        "|---|---|---|---|---|---|---|",
    ]
    hotes = generer_hotes(MONDE, 15, premier=60)
    mondes = []
    for g in GRAINES:
        collecte = collecter(hotes, range(3, 6), pages=PAGES, epsilon=EPSILON, graine=g)
        mondes.append((Simulateur(hotes, MONDE), echantillons_cran(collecte.episodes, ctx)))
    for nom, fabrique in politiques.items():
        for nom_est, fonction in (("IPW", ipw), ("SNIPW", snipw), ("DR", doublement_robuste)):
            for ecretage, clip in (("écrêté à 20", 20.0), ("non écrêté", None)):
                ecarts, dedans, ess, ecretes = [], [], [], []
                for sim, ech in mondes:
                    politique = fabrique(sim)
                    vraie = valeur_immediate_vraie(sim, ech, politique)
                    est = fonction(ech, politique, clip=clip)
                    ecarts.append(abs(est.valeur - vraie))
                    dedans.append(est.ic95[0] <= vraie <= est.ic95[1])
                    ess.append(est.ess / est.n)
                    ecretes.append(est.ecretes)
                lignes.append(
                    f"| {nom} | {nom_est} | {ecretage} | {statistics.mean(ecarts):.4f} | {sum(dedans)}/{len(dedans)} | "
                    f"{statistics.mean(ess):.2f} | {statistics.mean(ecretes):.0f} |"
                )
    return lignes


def couverture() -> list[str]:
    """Les couples (famille de règles, type de page, cran) sans aucun épisode : règles fixes seules, puis avec exploration."""
    hotes = generer_hotes(MONDE, 60)
    famille = {h.nom: h.famille for h in hotes}
    sorties = {}
    for nom, eps in (("règles fixes (ε = 0)", 0.0), (f"exploration (ε = {EPSILON})", EPSILON)):
        collecte = collecter(hotes, range(0, 3), pages=PAGES, epsilon=eps, graine=1)
        ech = echantillons_cran(collecte.episodes, ContexteV1())
        vus = Counter((famille[e.hote], e.type_page, e.action) for e in ech)
        propensions: dict[tuple, float] = {}
        possibles: set[tuple] = set()
        for e in ech:
            possibles.update((famille[e.hote], e.type_page, a) for a in e.possibles)
            cle = (famille[e.hote], e.type_page, e.action)
            propensions[cle] = min(propensions.get(cle, 1.0), e.propension)
        sorties[nom] = (len(possibles), sum(1 for c in possibles if vus[c] == 0), min(propensions.values()), len(ech))
    lignes = [
        "| Collecte | Décisions de départ | Couples (famille, type de page, cran) permis | Couples sans aucun épisode | Propension minimale journalisée |",
        "|---|---|---|---|---|",
    ]
    for nom, (permis, sans, mini, n) in sorties.items():
        lignes.append(f"| {nom} | {n} | {permis} | {sans} | {mini:.3f} |")
    return lignes


def tableau_criteres(final: dict, chrome: dict | None, tests: str) -> tuple[list[str], list[str]]:
    c = final["criteres"]
    chiffres = {
        "C1": c["C1"], "C3": c["C3"], "C4": c["C4"], "C5": c["C5"], "C6": c["C6"], "C7": c["C7"], "C9": c["C9"],
    }  # fmt: skip
    lignes = ["| Critère | Verdict | Chiffre |", "|---|---|---|"]
    non_tenus: list[str] = []
    for code in CRITERES:
        if code == "C2":
            sim = c["C2_simulateur"]
            reel = (chrome or {}).get("agregat", {}).get("c2_chrome", {})
            tenu = bool(sim["tenu"]) and bool(reel.get("tenu"))
            chiffre = f"simulateur : {sim['chiffre']} ; Chrome réel : " + (
                "tenu (taux et requêtes par page, voir la section Chrome)"
                if reel.get("tenu")
                else "non tenu ou non mesuré"
            )
        elif code == "C8":
            tenu = bool(re.search(r"\d+ passés", tests)) and not re.search(r"[1-9]\d* échoués", tests)
            chiffre = tests
        else:
            tenu, chiffre = bool(chiffres[code]["tenu"]), chiffres[code]["chiffre"]
        if not tenu:
            non_tenus.append(code)
        lignes.append(f"| {code} | {'tenu' if tenu else 'non tenu'} | {chiffre} |")
    return lignes, non_tenus


LIMITES = """### Lecture et limites

- **Banc synthétique.** Tout vient du simulateur et du faux site local. Le fournisseur de protection est relié à la famille
  d'hôtes par construction : le bandit peut s'appuyer dessus parce que le banc le permet, ce n'est pas une preuve sur de vrais sites.
- **Différences de valeur séquentielle (J) minuscules** entre le bandit, le hasard et les règles fixes (quatrième décimale) :
  C4 est tenu à la lettre (inégalité stricte du seuil), mais l'intervalle de l'écart au hasard (bootstrap, blocs = hôtes, toutes
  graines d'un hôte ensemble) est publié dans la section C4 : s'il contient 0, il n'y a **pas de supériorité établie sur le
  hasard**, quelle que soit l'inégalité arithmétique.
- **Le critère « requêtes par page » du C2 peut sortir non tenu sur de petites séries** (médiane de différences) ; il est tenu ici
  avec 30 hôtes et 5 graines ; la partie Chrome n'a que 5 unités, sans intervalle : elle se lit sur les médianes.
- **Aucun site réel exploré** (`experiences/sites-autorises.yaml` reste vide) ; pas de Colab. Le passage du simulateur au réel
  n'est mesuré que par la parité des observations et par le faux site avec un vrai Chrome.
- **Points `rythme` et `retrait`** appris sur le seul banc ; leurs récompenses sont des substituts observables (bannissement
  constaté, coût du retrait), pas la perte réelle d'une identité.
- **Estimateurs hors politique** : valeur *immédiate* sur contextes fixes ; la valeur séquentielle se mesure par rejeu.
- **Chrome réel** : durées, processeur et mémoire dépendent de la machine (non isolée). Les identités mises en alerte ou bannies
  par un 403/429 voulu du faux site sont remises en service entre les passes (`_remettre_en_service`) : c'est un artefact du
  banc, pas un comportement du moteur. Dans l'entraînement, une identité bannie par le faux site fait perdre les épisodes de
  cet hôte. Le verrou réseau de Chrome a dû recevoir la règle `localhost` pour joindre les hôtes `*.localhost`
  (`src/wisp/base.py`) ; sans elle, aucune page n'était lue.
- **Seuils** : écrits avant toute mesure, jamais modifiés après un résultat. Le lot final n'a été lu qu'une fois.
"""


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--tests", required=True, help="résultat de la suite complète, ex. « 1843 passés, 0 échoués »")
    p.add_argument("--chrome", type=Path, required=True, help="resultats.json de la mesure Chrome")
    p.add_argument("--final", type=Path, default=None)
    p.add_argument("--document", type=Path, default=None)
    p.add_argument("--section", default="limites", help="`limites_apres` pour la synthèse après la revue de code")
    args = p.parse_args()
    aujourdhui = date.today().isoformat()
    final_json = args.final or RACINE / "outputs" / "essais" / f"decision-hors-ligne-final-{aujourdhui}.json"
    document = args.document or RACINE / "docs" / "essais" / f"decision-partie2-{aujourdhui}.md"
    final = json.loads(final_json.read_text(encoding="utf-8"))
    chrome = json.loads(args.chrome.read_text(encoding="utf-8"))
    tableau, non_tenus = tableau_criteres(final, chrome, args.tests)
    graine = final["resultats"][0]["graine"]
    empreintes = ", ".join(f"{r['graine']} : `{str(r['empreinte_poids'])[:19]}…`" for r in final["resultats"])
    verdict = (
        "**Tous les critères à seuil sont tenus : la partie 2 est terminée sur ce banc.**"
        if not non_tenus
        else f"**Critères non tenus : {', '.join(non_tenus)}. La partie 2 n'est pas annoncée terminée.**"
    )
    corps = "\n".join(
        [
            f"## Synthèse : critères, estimateurs, couverture, limites ({aujourdhui})",
            "",
            f"Commit {commit_de_wisp()} ; graines du lot final {final['resultats'][0]['graine']} à {final['resultats'][-1]['graine']} "
            f"(première : {graine}) ; empreintes des poids : {empreintes}. Estimateurs et couverture : monde {MONDE}, "
            f"hôtes 60 à 74 (estimateurs) et 0 à 59 (couverture), graines {GRAINES.start} à {GRAINES.stop - 1}, ε = {EPSILON}, {PAGES} pages.",
            "",
            "### Critères C1 à C9",
            "",
            *tableau,
            "",
            verdict,
            "",
            "### Estimateurs hors politique contre la valeur vraie du simulateur",
            "",
            *estimateurs(),
            "",
            "### Couverture après exploration",
            "",
            *couverture(),
            "",
            LIMITES,
        ]
    )
    ecrire_section(document, args.section, corps, aujourdhui)
    print(f"Section `{args.section}` écrite dans {document}\n{verdict}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
