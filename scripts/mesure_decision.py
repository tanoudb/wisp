"""Mesure de la décision apprise avec le **vrai moteur** et un **vrai Chrome**, sur le faux site local à hôtes simulés.

Protocole (écrit avant la mesure : `docs/ia/objectifs-et-metriques-v2.md` C2, plan de la tâche 14). Une **unité** = un
hôte simulé (`chrome-NNN.localhost`, exclu du test final) et une graine. Pour chaque unité : une préparation (l'identité
devient un visiteur connu), puis trois passes dans un état de site neuf (compteurs remis à zéro), mémoire de l'unité :
`regles_fixes` (la passe d'apprentissage, `--sans-modele`), `regles_memoire` (`--cerveau --sans-modele`) et `bandit`
(`--cerveau`, le candidat actif **d'un registre de test**, jamais celui de l'utilisateur).

Le candidat est entraîné une fois, avant les unités : la collecte simulée (hôtes 0-59, jours 0-2) plus une collecte
réelle d'exploration (`--exploration 0,15`) du vrai moteur sur six hôtes d'entraînement du faux site. Aucune exploration
sur un site réel : seuls le faux site (`*.localhost`) et le simulateur. Aucun réseau hors de cette machine.

    uv run python scripts/mesure_decision.py --repetitions 5 --graine 1 --par-lancement 2
    uv run python scripts/mesure_decision.py --repetitions 5 --graine 1 --par-lancement 2 --dossier outputs/essais/…

Chaque lancement s'arrête après `--par-lancement` unités (ou avant `--duree-max-s`) ; le rapport n'est écrit qu'à la fin.
Les comptes (requêtes, pages) valent ; les durées, le processeur et la mémoire sont indicatifs (machine partagée).
"""

# ruff: noqa: E501 — tableaux et textes de rapport

from __future__ import annotations

import argparse
import dataclasses
import json
import os
import platform
import random
import statistics
import sys
import time
from datetime import date, datetime
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE / "src"))
sys.path.insert(0, str(RACINE / "tests"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from _sections_decision import ecrire_section  # noqa: E402

MODES = (
    ("regles_fixes", ["--sans-modele"]),
    ("regles_memoire", ["--cerveau", "--sans-modele"]),
    ("bandit", ["--cerveau"]),
)
MONDE_CHROME = 2  # un autre monde que celui du banc : ces hôtes ne sont jamais ceux du test final
PREMIER_HOTE_UNITE, PREMIER_HOTE_ENTRAINEMENT, HOTES_ENTRAINEMENT = 200, 300, 6
JOUR_DE_MESURE = 3  # la période de règles qui commence au jour 3 (après le changement)
EPSILON = 0.15
DUREE_UNITE_S = 120  # estimation avant mesure ; la plus longue vue la remplace


# ── La logique pure (testée sans Chrome) ────────────────────────────────────────────────────────────
def decouper(repetitions: int, graine: int) -> list[tuple[int, int]]:
    """Les unités : (rang de l'hôte, graine). Une graine par unité, consécutives à partir de `graine`."""
    return [(i, graine + i) for i in range(repetitions)]


def nom_unite(rang: int, graine: int) -> str:
    return f"chrome-{rang:03d}-g{graine}"


def a_faire(unites: list[tuple[int, int]], base: Path) -> list[tuple[int, int]]:
    """Les unités sans `mesure.json`. Un dossier d'unité sans mesure est une unité **incomplète** : refus (une unité ne se
    reprend pas à moitié ; on la supprime à la main après l'avoir regardée)."""
    restantes = []
    for u in unites:
        dossier = base / nom_unite(*u)
        if (dossier / "mesure.json").is_file():
            continue
        if dossier.exists():
            raise ValueError(f"{dossier} est incomplet (lancement coupé) ; une unité ne se reprend pas")
        restantes.append(u)
    return restantes


def defauts_de_passe(episodes: list, decisions: list) -> dict[str, int]:
    """Ce que le journal d'une passe contient de contraire aux règles : épisodes `bandit-reference` sans version,
    décisions invalides, multiplicateurs sous 1 (une garde franchie, comptée comme défaut)."""
    from wisp.memoire.schema import valider_decision

    sans_version = sum(1 for e in episodes if e.politique == "bandit-reference" and not e.version_politique)
    invalides = sum(1 for d in decisions if valider_decision(d))
    sous_un = sum(1 for d in decisions if d.point == "rythme" and float(d.action) < 1.0)
    return {
        "episodes_bandit": sum(1 for e in episodes if e.politique == "bandit-reference"),
        "episodes_sans_version": sans_version,
        "decisions_invalides": invalides,
        "multiplicateurs_sous_un": sous_un,
        "gardes_franchies": invalides + sous_un,
    }


def agreger(unites: list[dict]) -> dict:
    """C2 sur le vrai moteur : taux de pages récoltées et requêtes par page, bandit contre règles fixes (et contre les
    règles de mémoire, publié sans seuil). Le critère : taux du bandit ≥ taux des règles fixes **et** requêtes par page
    médianes du bandit strictement plus basses. Cinq unités ne font pas un intervalle : les différences sont publiées
    unité par unité."""
    sortie: dict = {"unites": len(unites), "modes": {}}
    for mode, _ in MODES:
        taux = [u[mode]["taux"] for u in unites]
        rpp = [u[mode]["requetes_par_page"] for u in unites if u[mode]["requetes_par_page"] is not None]
        lues = sum(u[mode]["lues"] for u in unites)
        faites = sum(u[mode]["faites"] for u in unites)
        sortie["modes"][mode] = {
            "taux_global": faites / lues if lues else None,
            "taux_mediane": statistics.median(taux) if taux else None,
            "requetes_par_page_mediane": statistics.median(rpp) if rpp else None,
            "requetes_par_page_moyenne": statistics.fmean(rpp) if rpp else None,
            "montees_evitables": sum(u[mode]["M1"] for u in unites),
            "secondes": sum(u[mode]["secondes"] for u in unites),
            "cpu_s": sum(u[mode]["ressources"]["cpu_s"] for u in unites),
            "pic_rss_mo": max((u[mode]["ressources"]["pic_rss_mo"] for u in unites), default=0),
        }
    b, f = sortie["modes"]["bandit"], sortie["modes"]["regles_fixes"]
    taux_ok = b["taux_global"] is not None and f["taux_global"] is not None and b["taux_global"] >= f["taux_global"]
    requetes_ok = (
        b["requetes_par_page_mediane"] is not None
        and f["requetes_par_page_mediane"] is not None
        and b["requetes_par_page_mediane"] < f["requetes_par_page_mediane"]
    )
    sortie["c2_chrome"] = {
        "tenu": bool(taux_ok and requetes_ok),
        "taux_ok": taux_ok,
        "requetes_ok": requetes_ok,
        "differences_par_unite": [
            {
                "unite": u["nom"],
                "requetes_par_page": (u["bandit"]["requetes_par_page"] or 0)
                - (u["regles_fixes"]["requetes_par_page"] or 0),
                "taux": u["bandit"]["taux"] - u["regles_fixes"]["taux"],
            }
            for u in unites
        ],
    }
    defauts = [u["bandit"]["defauts"] for u in unites]
    sortie["defauts_bandit"] = {k: sum(d[k] for d in defauts) for k in defauts[0]} if defauts else {}
    sortie["calibration_s_par_cran"] = _calibration(unites)
    return sortie


def _calibration(unites: list[dict]) -> dict[str, dict]:
    """Les secondes réelles par tentative et par cran (toutes les passes) contre les constantes du simulateur."""
    from wisp.ia.calibration import ANCIENNE, charger

    par_cran: dict[str, list[float]] = {}
    for u in unites:
        for mode, _ in MODES:
            for cran, valeurs in u[mode].get("cout_ms_par_cran", {}).items():
                par_cran.setdefault(cran, []).extend(valeurs)
    return {
        cran: {
            "reel_s": statistics.fmean(v) / 1000 if v else None,
            "simulateur_s": ANCIENNE.secondes[cran],  # la constante d'avant (clé du rapport inchangée)
            "simulateur_calibre_s": charger().secondes[cran],
            "tentatives": len(v),
        }
        for cran, v in sorted(par_cran.items())
    }


def _pc(x: float | None) -> str:
    return "—" if x is None else f"{100 * x:.1f} %"


def _nb(x: float | None, chiffres: int = 3) -> str:
    return "—" if x is None else f"{x:.{chiffres}f}"


def rendre_section(resultats: dict, unites: list[dict], agr: dict) -> str:
    """Le texte de la section `chrome` : tout vient des mesures gardées, rien n'est retouché à la main."""
    c2 = agr["c2_chrome"]
    L = [
        f"## Mesure avec le vrai moteur et un vrai Chrome (faux site à hôtes simulés), {resultats['date'][:10]}",
        "",
        f"Commit {resultats['commit']}{' (arbre modifié)' if resultats.get('arbre_modifie') else ''} ; {agr['unites']} unités "
        f"(un hôte `chrome-NNN.localhost` et une graine chacune, graines {resultats['plan']['graine']} à "
        f"{resultats['plan']['graine'] + resultats['plan']['repetitions'] - 1}) ; période de règles du jour {JOUR_DE_MESURE} ; "
        f"{resultats['lancements']} lancement(s) ; {resultats['python']}, {resultats['systeme']}. Candidat : version "
        f"`{resultats['candidat']['version']}`, empreinte des poids `{resultats['candidat']['empreinte_poids'][:19]}…`, "
        f"instantané `{resultats['candidat']['instantane']}` (empreinte `{resultats['candidat']['empreinte_instantane'][:19]}…`, "
        f"{resultats['candidat']['episodes']} épisodes dont {resultats['candidat']['episodes_reels']} du vrai moteur), graine {resultats['candidat']['graine']}.",
        "",
        "Trois passes par unité, chacune dans un état de site neuf, `--sans-cache`, moteur `auto`, une identité : "
        "`regles_fixes` (apprentissage de la mémoire), `regles_memoire` (`--cerveau`), `bandit` (`--cerveau` et le candidat "
        "actif du registre de test). **Les durées, le processeur et la mémoire sont indicatifs** (machine non isolée) ; les "
        "comptes de requêtes et de pages valent.",
        "",
        "| Passe | Pages récoltées | Requêtes par page (médiane) | Requêtes par page (moyenne) | Montées évitables (M1) | Secondes | CPU (s) | Pic mémoire (Mo) |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for mode, _ in MODES:
        m = agr["modes"][mode]
        L.append(
            f"| {mode} | {_pc(m['taux_global'])} | {_nb(m['requetes_par_page_mediane'])} | {_nb(m['requetes_par_page_moyenne'])} | "
            f"{m['montees_evitables']} | {m['secondes']:.0f} | {m['cpu_s']:.0f} | {m['pic_rss_mo']:.0f} |"
        )
    L += [
        "",
        "Différences bandit − règles fixes, unité par unité :",
        "",
        "| Unité | Requêtes par page | Taux de pages récoltées |",
        "|---|---|---|",
    ]
    for d in c2["differences_par_unite"]:
        L.append(f"| {d['unite']} | {d['requetes_par_page']:+.3f} | {100 * d['taux']:+.1f} points |")
    L += [
        "",
        f"**C2 (partie Chrome réel) : {'tenu' if c2['tenu'] else 'non tenu'}** : taux du bandit "
        f"{_pc(agr['modes']['bandit']['taux_global'])} contre {_pc(agr['modes']['regles_fixes']['taux_global'])} pour les règles fixes "
        f"({'≥ : tenu' if c2['taux_ok'] else '< : non tenu'}) ; requêtes par page médianes {_nb(agr['modes']['bandit']['requetes_par_page_mediane'])} "
        f"contre {_nb(agr['modes']['regles_fixes']['requetes_par_page_mediane'])} ({'strictement plus basses : tenu' if c2['requetes_ok'] else 'pas strictement plus basses : non tenu'}). "
        f"Cinq unités ne donnent pas d'intervalle de bootstrap : le critère se lit sur les médianes et sur les différences ci-dessus.",
        "",
        f"Journal du bandit sur le vrai moteur : {agr['defauts_bandit'].get('episodes_bandit', 0)} épisodes écrits par `bandit-reference`, "
        f"{agr['defauts_bandit'].get('episodes_sans_version', 0)} sans `version_politique` ; gardes franchies "
        f"{agr['defauts_bandit'].get('gardes_franchies', 0)} (décisions invalides {agr['defauts_bandit'].get('decisions_invalides', 0)}, "
        f"multiplicateurs sous 1 : {agr['defauts_bandit'].get('multiplicateurs_sous_un', 0)}).",
        "",
        f"### Calibration des coûts du simulateur (tableau daté {resultats['date'][:10]})",
        "",
        "Secondes réelles par tentative et par cran sur ces passes (Chrome réel), contre les constantes du simulateur. Elles "
        "préparent une version 3 des objectifs ; **la version 2 n'est pas retouchée**.",
        "",
        "| Cran | Tentatives mesurées | Secondes réelles par tentative | Constante du simulateur |",
        "|---|---|---|---|",
    ]
    for cran, c in agr["calibration_s_par_cran"].items():
        L.append(f"| {cran} | {c['tentatives']} | {_nb(c['reel_s'])} | {c['simulateur_s']} |")
    return "\n".join(L)


# ── L'orchestration (vrai moteur, vrai Chrome) ──────────────────────────────────────────────────────
def hotes_chrome(premier: int, nombre: int, prefixe: str, empreinte_gel: str | None = None):
    """Les hôtes du faux site. Avec `empreinte_gel` : un jeu neuf tiré depuis le gel du modèle, fournisseur indépendant
    de la famille (consolidation C2) ; sans : le monde d'avant, fournisseur lié à la famille."""
    from wisp.ia.banc import generer_hotes, generer_hotes_apres_gel

    hotes = (
        generer_hotes_apres_gel(empreinte_gel, nombre, premier=premier)
        if empreinte_gel
        else generer_hotes(MONDE_CHROME, nombre, premier=premier)
    )
    return [dataclasses.replace(h, nom=f"{prefixe}-{i:03d}.localhost") for i, h in enumerate(hotes)]


def _remettre_en_service(identite: str) -> None:
    """La préparation d'une identité peut finir sur le 403 voulu du site (visiteur inconnu) : la sentinelle met alors
    l'identité en alerte pour une heure (ou la bannit). Le 403 a bien posé le cookie dans le profil Chrome ; on retire l'alerte ou le bannissement (état
    `ok`) pour que les passes mesurées puissent servir cette identité, sans changer le profil."""
    fichier = Path(os.environ["WISP_IDENTITES"]) / identite / "identite.json"
    if not fichier.exists():
        return
    donnees = json.loads(fichier.read_text(encoding="utf-8"))
    if donnees.get("etat") in ("alerte", "banni"):
        donnees = {k: v for k, v in donnees.items() if k not in ("alerte_le", "banni_le", "raison")} | {"etat": "ok"}
        fichier.write_text(json.dumps(donnees, ensure_ascii=False, indent=2), encoding="utf-8")


def _passes_connues(racine_memoire: Path) -> set[str]:
    """Les passes déjà écrites dans la mémoire de l'unité (avant la passe mesurée)."""
    if not (racine_memoire / "sites.sqlite3").is_file():
        return set()
    return {e.passe for e in _passes_de(racine_memoire)[0]}


def _passes_de(racine_memoire: Path):
    from wisp.memoire import NOM_PARTAGEE, base

    con = base.ouvrir(racine_memoire / NOM_PARTAGEE, lecture_seule=True)
    try:
        return list(base.lire_episodes(con)), list(base.lire_decisions(con))
    finally:
        con.close()


def entrainer_candidat(base: Path, args: argparse.Namespace, cli) -> dict:
    """Collecte simulée + collecte réelle d'exploration, gel de l'instantané, entraînement, activation dans un registre de test."""
    from site_factice import SiteFactice

    from wisp.encodeurs import registre
    from wisp.ia import commandes
    from wisp.ia.banc import generer_hotes
    from wisp.ia.collecte import collecter
    from wisp.memoire import NOM_PARTAGEE
    from wisp.memoire import base as memoire_base
    from wisp.memoire.instantanes import geler
    from wisp.memoire.qualite import Filtres

    racine = base / "entrainement" / "memoire"
    sim = collecter(generer_hotes(1, 60), range(0, 3), pages=40, epsilon=EPSILON, graine=args.graine)
    con = memoire_base.ouvrir(racine / NOM_PARTAGEE)
    try:
        for p in sim.passes:
            if p.episodes:
                memoire_base.debut_passe(
                    con, p.episodes[0].passe, p.episodes[0].mission, p.episodes[0].horodatage, False
                )
                memoire_base.fin_passe(con, p.episodes[0].passe, p.episodes[-1].horodatage)
        memoire_base.inserer(con, sim.episodes)
        memoire_base.inserer_decisions(con, sim.decisions)
    finally:
        con.close()
    os.environ["WISP_MEMOIRE"] = str(racine)
    hotes = hotes_chrome(PREMIER_HOTE_ENTRAINEMENT, HOTES_ENTRAINEMENT, "chrome-t")
    with SiteFactice(rc_structure="catalogue", hotes_simules=hotes) as site:
        site.avancer_jour(JOUR_DE_MESURE)
        for h in hotes:
            recette = base / "entrainement" / f"{h.nom}.yaml"
            recette.write_text(site.recette_hotes(h.nom), encoding="utf-8")
            identite = f"banc-{h.nom.split('.')[0]}"
            random.seed(args.graine)
            cli.main(["recolte", "lancer", str(recette), "--moteur", "navigateur", "--identite", identite, "--sortie",
                      str(base / "entrainement" / f"prep-{h.nom}"), "--sans-memoire", "--sans-cache", "--pages-max", "1"])  # fmt: skip
            _remettre_en_service(identite)
            site.nouvelle_session()
            site.remettre_a_zero_les_hotes()
            cli.main(["recolte", "lancer", str(recette), "--moteur", "auto", "--identite", identite, "--sortie",
                      str(base / "entrainement" / f"exploration-{h.nom}"), "--sans-cache", "--sans-modele",
                      "--exploration", str(EPSILON)])  # fmt: skip
    con = memoire_base.ouvrir(racine / NOM_PARTAGEE)
    try:
        manifeste = geler(con, "chrome-entrainement", Filtres(), avec_incompletes=True, racine=racine)
    finally:
        con.close()
    candidat = commandes.entrainer(
        "chrome-entrainement", graine=args.graine, racine_memoire=racine, racine=base / "modeles"
    )
    registre.activer(base / "modeles", "modele", candidat["nom"], candidat["version"])
    reels = [
        e
        for e in memoire_base.lire_episodes(memoire_base.ouvrir(racine / NOM_PARTAGEE, lecture_seule=True))
        if e.source == "synthetique" and e.hote.startswith("chrome-t")
    ]
    return {
        "version": candidat["version"], "empreinte_poids": candidat["empreinte_poids"], "graine": args.graine,
        "instantane": "chrome-entrainement", "empreinte_instantane": manifeste.empreinte,
        "episodes": manifeste.effectifs["total"],"episodes_reels": len(reels),
    }  # fmt: skip


def principal(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--repetitions", type=int, default=5)
    parser.add_argument("--graine", type=int, default=1)
    parser.add_argument("--par-lancement", type=int, default=2, help="unités par lancement")
    parser.add_argument("--dossier", type=Path, help="continuer la mesure de ce dossier (mêmes commit et plan)")
    parser.add_argument("--duree-max-s", type=int, default=540, help="ne pas commencer une unité au-delà de ce temps")
    parser.add_argument("--document", type=Path, default=None)
    parser.add_argument("--interaction-humaine", action="store_true")
    parser.add_argument(
        "--premier-hote", type=int, default=PREMIER_HOTE_UNITE,
        help="indice (monde Chrome) du premier hôte d'unité ; un nouveau lot de mesure prend d'autres hôtes et d'autres graines",
    )  # fmt: skip
    parser.add_argument(
        "--hotes-apres-gel", type=Path, default=None,
        help="fichier de gel (mesure_decision_calibre.py geler) : les hôtes mesurés en sont tirés, fournisseur indépendant",
    )  # fmt: skip
    parser.add_argument(
        "--section", default="chrome", help="section du rapport où écrire (un autre lot : une autre section)"
    )
    args = parser.parse_args(argv)
    debut_lancement = time.monotonic()
    base = (
        args.dossier.resolve()
        if args.dossier
        else RACINE / "outputs" / "essais" / f"decision-chrome-{datetime.now():%Y%m%d-%H%M%S}"
    )
    base.mkdir(parents=True, exist_ok=True)
    document = args.document or RACINE / "docs" / "essais" / f"decision-partie2-{date.today().isoformat()}.md"
    os.environ["WISP_HOTES_AUTORISES"] = "*.localhost"
    os.environ["WISP_IDENTITES"] = str(base / "identites")
    os.environ["WISP_MODELES"] = str(base / "modeles")
    from site_factice import SiteFactice

    from wisp import cli
    from wisp.memoire.producteur import commit_de_wisp

    if not args.interaction_humaine:
        from wisp import navigateur

        d_origine = navigateur.options_navigateur
        navigateur.options_navigateur = lambda *a, **k: {**d_origine(*a, **k), "interaction_post_page": False}
    plan = {"repetitions": args.repetitions, "graine": args.graine}
    gel = (
        json.loads(args.hotes_apres_gel.read_text(encoding="utf-8"))["empreinte_commune"]
        if args.hotes_apres_gel
        else None
    )
    fichier = base / "conditions.json"
    if fichier.is_file():
        resultats = json.loads(fichier.read_text(encoding="utf-8"))
        if resultats["plan"] != plan or resultats.get("premier_hote", PREMIER_HOTE_UNITE) != args.premier_hote:
            print("Refus : le plan (répétitions, graine) diffère de celui de la mesure en cours.")
            return 2
        if resultats["commit"] != commit_de_wisp() and a_faire(decouper(**plan), base):
            print("Refus : le commit a changé depuis le début de la mesure en cours.")
            return 2
    else:
        import subprocess

        arbre = subprocess.run(
            ["git", "status", "--porcelain", "--untracked-files=no"], cwd=RACINE, capture_output=True, text=True
        ).stdout.strip()
        resultats = {
            "commit": commit_de_wisp(), "arbre_modifie": bool(arbre), "plan": plan, "premier_hote": args.premier_hote,
            "hotes_apres_gel": gel, "date": datetime.now().isoformat(timespec="seconds"), "python": platform.python_version(),
            "systeme": f"{platform.system()} {platform.release()} {platform.machine()}", "lancements": 0,
        }  # fmt: skip
    unites = decouper(**plan)
    try:
        restantes = a_faire(unites, base)
    except ValueError as erreur:
        print(f"Refus : {erreur}")
        return 2
    resultats["lancements"] += 1
    if "candidat" not in resultats:
        resultats["candidat"] = entrainer_candidat(base, args, cli)
        fichier.write_text(json.dumps(resultats, ensure_ascii=False, indent=2), encoding="utf-8")
    from mesure_memoire import Releve, lancer, mesurer

    duree_max_unite = max(resultats.get("duree_unites_s", []), default=DUREE_UNITE_S)
    faites_ce_lancement = 0
    for rang, graine in restantes:
        if (
            faites_ce_lancement >= args.par_lancement
            or time.monotonic() - debut_lancement + duree_max_unite > args.duree_max_s
        ):
            break
        hote = hotes_chrome(args.premier_hote + rang, 1, "chrome", gel)[0]
        hote = dataclasses.replace(hote, nom=f"chrome-{rang:03d}.localhost")
        nom = nom_unite(rang, graine)
        dossier_unite = base / nom
        debut_unite = time.monotonic()
        unite: dict = {"nom": nom, "hote": hote.nom, "graine": graine, "lancement": resultats["lancements"]}
        with SiteFactice(rc_structure="catalogue", hotes_simules=[hote]) as site:
            site.avancer_jour(JOUR_DE_MESURE)
            recette = dossier_unite / "recette.yaml"
            recette.parent.mkdir(parents=True, exist_ok=True)
            recette.write_text(site.recette_hotes(hote.nom), encoding="utf-8")
            verite = dict(hote.regles_au_jour(JOUR_DE_MESURE).regles)
            identite = f"banc-{rang}"
            random.seed(graine)
            os.environ["WISP_MEMOIRE"] = str(dossier_unite / "preparation" / "memoire")
            cli.main(["recolte", "lancer", str(recette), "--moteur", "navigateur", "--identite", identite, "--sortie",
                      str(dossier_unite / "preparation" / "recolte"), "--sans-memoire", "--sans-cache", "--pages-max", "1"])  # fmt: skip
            _remettre_en_service(identite)
            site.nouvelle_session()
            os.environ["WISP_MEMOIRE"] = str(dossier_unite / "memoire")
            for mode, options in MODES:
                _remettre_en_service(identite)  # l'alerte d'une passe (429) ne doit pas bloquer la suivante
                site.remettre_a_zero_les_hotes()
                avant = len(site.journal_rc)
                connues = _passes_connues(dossier_unite / "memoire")
                sortie = dossier_unite / mode
                with Releve() as releve:
                    code, secondes = lancer(cli, recette, identite, sortie, options)
                mesure = mesurer(sortie, list(site.journal_rc[avant:]), secondes, code, verite)
                lues = mesure["M3"]["lues"]
                episodes, decisions = _passes_de(dossier_unite / "memoire")
                nouvelles = {e.passe for e in episodes} - connues
                episodes = [e for e in episodes if e.passe in nouvelles]
                decisions = [d for d in decisions if d.passe in nouvelles]
                cout: dict[str, list[float]] = {}
                for e in episodes:
                    cout.setdefault(e.action, []).append(e.cout_ms)
                unite[mode] = {
                    "code": code, "taux": mesure["M3"]["taux"] or 0.0, "faites": mesure["M3"]["faites"], "lues": lues,
                    "requetes": mesure["M4"]["requetes"],
                    "requetes_par_page": mesure["M4"]["requetes"] / lues if lues else None,
                    "M1": mesure["M1"], "secondes": mesure["M4"]["secondes"],
                    "ressources": {"cpu_s": releve.cpu_s, "pic_rss_mo": releve.pic_mo},
                    "defauts": defauts_de_passe(episodes, decisions),
                    "cout_ms_par_cran": cout,
                }  # fmt: skip
        unite["duree_s"] = round(time.monotonic() - debut_unite, 1)
        (dossier_unite / "mesure.json").write_text(json.dumps(unite, ensure_ascii=False, indent=2), encoding="utf-8")
        resultats.setdefault("duree_unites_s", []).append(unite["duree_s"])
        duree_max_unite = max(duree_max_unite, unite["duree_s"])
        fichier.write_text(json.dumps(resultats, ensure_ascii=False, indent=2), encoding="utf-8")
        faites_ce_lancement += 1
        print(f"{nom} ({unite['duree_s']} s) : " + ", ".join(
            f"{m} {unite[m]['requetes_par_page']:.2f} req/page, {100 * unite[m]['taux']:.0f} %" for m, _ in MODES if unite[m]["requetes_par_page"] is not None))  # fmt: skip
    fichier.write_text(json.dumps(resultats, ensure_ascii=False, indent=2), encoding="utf-8")
    restantes = a_faire(unites, base)
    if restantes:
        print(f"Mesure en cours : {len(restantes)} unité(s) à faire sur {len(unites)}. Reprendre : --repetitions "
              f"{args.repetitions} --graine {args.graine} --par-lancement {args.par_lancement} --dossier {base}")  # fmt: skip
        return 0
    mesures = [json.loads((base / nom_unite(*u) / "mesure.json").read_text(encoding="utf-8")) for u in unites]
    agr = agreger(mesures)
    resultats["agregat"] = agr
    (base / "resultats.json").write_text(json.dumps(resultats, ensure_ascii=False, indent=2), encoding="utf-8")
    ecrire_section(document, args.section, rendre_section(resultats, mesures, agr), date.today().isoformat())
    print(f"Document : {document}\nDonnées brutes : {base / 'resultats.json'}")
    print(f"C2 (Chrome) : {'tenu' if agr['c2_chrome']['tenu'] else 'non tenu'}")
    return 0


if __name__ == "__main__":
    sys.exit(principal())
