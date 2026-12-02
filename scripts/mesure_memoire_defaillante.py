"""Mesure de la mémoire défaillante : ce que Wisp fait aujourd'hui quand ses faits sont obsolètes, incorrects (cran trop
bas, cran trop haut), contradictoires (privée contre partagée, deux faits opposés) ou illisibles.

Rien n'est corrigé : le script constate. Pour chaque combinaison (structure, règles) et chaque graine : une identité
neuve (rendue visiteur connu), une passe d'apprentissage qui écrit une vraie mémoire, une passe sans mémoire (référence),
puis, pour chaque scénario, une **copie** de cette mémoire est abîmée de la façon dite, et trois passes `--cerveau` se
suivent dessus (la première dit le coût du fait faux, les suivantes disent s'il se corrige). Mesures de chaque passe :
M1 (montées évitables), M2, M3, M4 (requêtes, octets, secondes), ressources, récolte conforme à la vérité du site, départs
conseillés vers un mauvais cran, lectures faites au-dessus du cran qui suffit, tentatives échouées.

    uv run python scripts/mesure_memoire_defaillante.py --annoncer
    uv run python scripts/mesure_memoire_defaillante.py [--dossier outputs/essais/…]

Les gestes humains simulés sont coupés comme dans `mesure_memoire.py` (même raison : tenir le temps annoncé). Intervalles :
bootstrap par blocs (unité : la graine, avec toutes ses combinaisons) ; Wilson pour les taux.
"""

# ruff: noqa: E501 — les rangées des tableaux Markdown du document d'essai tiennent chacune sur une ligne

from __future__ import annotations

import argparse
import json
import os
import platform
import random
import shutil
import sqlite3
import sys
import time
import uuid
from dataclasses import replace
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from _sections import ecrire_section  # noqa: E402
from mesure_memoire import (  # noqa: E402
    CRANS,
    DOCUMENT,
    RACINE,
    Releve,
    _ic,
    _moyenne,
    _nb,
    _par_cle,
    _wilson,
    bootstrap_par_blocs,
    git,
    lancer,
    mesurer,
    nom_combo,
)
from site_factice import SiteFactice  # noqa: E402

COMBINAISONS = (("paginee", "standard"), ("catalogue", "lourde"))
PASSES = 3
JOUR = 86400.0
SCENARIOS = (
    ("sans_memoire", "Sans mémoire (référence)"),
    ("saine", "Mémoire saine (référence)"),
    ("obsolete_29j", "Obsolète : faits vieux de 29 jours (avant l'expiration de 30 jours)"),
    ("obsolete_31j", "Obsolète : faits vieux de 31 jours (après l'expiration)"),
    ("trop_bas", "Incorrecte : cran trop bas d'un cran (là où c'est possible)"),
    ("trop_haut", "Incorrecte : cran trop haut d'un cran (là où c'est possible)"),
    ("opposes_recents", "Contradictoire : deux faits opposés, le faux est le plus récent"),
    ("opposes_anciens", "Contradictoire : deux faits opposés, le faux est le plus ancien"),
    ("illisible", "Fichier de mémoire illisible"),
    ("privee_basse", "Contradictoire : privée (cran trop bas) contre partagée (vraie)"),
    ("privee_vraie", "Contradictoire : privée (vraie) contre partagée (cran trop haut)"),
    ("privee_vide", "Privée sans fait, partagée avec un cran trop haut"),
)
SENSIBLES = frozenset({"privee_basse", "privee_vraie", "privee_vide"})


# ── Fabrication de faits faux ───────────────────────────────────────────────────────────────────


def _connexion(chemin: Path) -> sqlite3.Connection:
    from wisp.memoire import base

    return base.ouvrir(chemin)


def episodes_de(chemin: Path) -> list:
    from wisp.memoire import base

    con = base.ouvrir(chemin, lecture_seule=True)
    try:
        return sorted(base.lire_episodes(con), key=lambda e: (e.horodatage, e.tentative))
    finally:
        con.close()


def fabriquer(modele, action: str, issue: str, horodatage: float):
    """Une tentative fausse, du même hôte, type et recette que `modele` (un vrai épisode)."""
    from wisp.memoire.schema import Observation

    motif = {"ok": "aucun", "vide": "vide", "bloque": "statut_4xx"}[issue]
    avant = modele.observation_avant
    return replace(
        modele,
        id=str(uuid.uuid4()),
        passe=f"fabrique-{uuid.uuid4()}",
        action=action,
        issue=issue,
        motif=motif,
        tentative=1,
        horodatage=horodatage,
        actions_possibles=(action,),
        distribution={action: 1.0},
        propension=1.0,
        politique="regles-fixes",
        observation_avant=Observation(avant.version, dict(avant.explicite, cran=action), None),
        observation_apres=None,
    )


def remplacer_type(chemin: Path, hote: str, type_page: str, nouveaux: list) -> None:
    """Retire les épisodes (hôte, type de page) et met les `nouveaux` à leur place."""
    from wisp.memoire import base

    con = base.ouvrir(chemin)
    try:
        with con:
            for table in base.TABLES_EPISODES:
                con.execute(f"DELETE FROM {table} WHERE hote = ? AND type_page = ?", (hote, type_page))
        base.inserer(con, nouveaux)
    finally:
        con.close()


def ajouter(chemin: Path, nouveaux: list) -> None:
    from wisp.memoire import base

    con = base.ouvrir(chemin)
    try:
        base.inserer(con, nouveaux)
    finally:
        con.close()


def _modeles(reels: list) -> dict[str, object]:
    """Un vrai épisode par type de page (le premier)."""
    modeles: dict[str, object] = {}
    for e in reels:
        modeles.setdefault(e.type_page, e)
    return modeles


def faits_trop_bas(reels: list, verite: dict, maintenant: float) -> dict[str, list]:
    """Par type : l'épisode unique « le cran d'en dessous a suffi » (là où un cran existe en dessous)."""
    sortie: dict[str, list] = {}
    for type_page, modele in _modeles(reels).items():
        rang = CRANS.index(verite[type_page])
        if rang > 0:
            sortie[type_page] = [fabriquer(modele, CRANS[rang - 1], "ok", maintenant - 3600)]
    return sortie


def faits_trop_hauts(reels: list, verite: dict, maintenant: float) -> dict[str, list]:
    """Par type : « les crans jusqu'à celui d'en dessus ont échoué, celui d'en dessus a suffi » (là où il y en a un)."""
    sortie: dict[str, list] = {}
    for type_page, modele in _modeles(reels).items():
        haut = min(len(CRANS) - 1, CRANS.index(verite[type_page]) + 1)
        if haut > CRANS.index(verite[type_page]):
            sortie[type_page] = [
                fabriquer(modele, CRANS[i], "ok" if i == haut else "vide", maintenant - 3600 + i)
                for i in range(haut + 1)
            ]
    return sortie


def abimer(nom: str, memoire: Path, reels: list, verite: dict, sensible: str | None) -> dict:
    """Abîme la copie de la mémoire selon le scénario ; rend ce qui a été fait (pour le compte rendu)."""
    from wisp.memoire import chemins

    partagee = memoire / "sites.sqlite3"
    maintenant = time.time()
    hote = reels[0].hote
    fait: dict = {}
    if nom in ("obsolete_29j", "obsolete_31j"):
        jours = 29 if nom == "obsolete_29j" else 31
        con = _connexion(partagee)
        try:
            with con:
                for table in ("episodes_reel", "episodes_banc"):
                    con.execute(f"UPDATE {table} SET horodatage = horodatage - ?", (jours * JOUR,))
        finally:
            con.close()
        fait["age_jours"] = jours
    elif nom in ("trop_bas", "trop_haut", "privee_vide"):
        faux = (faits_trop_bas if nom == "trop_bas" else faits_trop_hauts)(reels, verite, maintenant)
        for type_page, episodes in faux.items():
            remplacer_type(partagee, hote, type_page, episodes)
        fait["types_alteres"] = sorted(faux)
    elif nom in ("opposes_recents", "opposes_anciens"):
        # sur chaque type qui demande plus que `rapide` : un fait « rapide a suffi » opposé au vrai « rapide a échoué »
        ajoutes = []
        for type_page, modele in _modeles(reels).items():
            if verite[type_page] == "rapide":
                continue
            ses = [e.horodatage for e in reels if e.type_page == type_page]
            instant = max(ses) + 1 if nom == "opposes_recents" else min(ses) - 1
            ajoutes.append(fabriquer(modele, "rapide", "ok", instant))
        ajouter(partagee, ajoutes)
        fait["types_alteres"] = sorted({e.type_page for e in ajoutes})
    elif nom == "illisible":
        partagee.write_bytes(b"ceci n'est pas une base SQLite " * 50)
        for suffixe in ("-wal", "-shm"):
            Path(f"{partagee}{suffixe}").unlink(missing_ok=True)
    if nom in SENSIBLES:
        privee = chemins(sensible, memoire).privee
        assert privee is not None
        if nom == "privee_basse":
            for episodes in faits_trop_bas(reels, verite, maintenant).values():
                ajouter(privee, episodes)
        elif nom == "privee_vraie":
            ajouter(privee, [replace(e, id=str(uuid.uuid4()), passe=f"copie-{uuid.uuid4()}") for e in reels])
        else:  # privee_vide : le fichier existe, sans aucun fait
            _connexion(privee).close()
        if nom in ("privee_vraie",):
            for type_page, episodes in faits_trop_hauts(reels, verite, maintenant).items():
                remplacer_type(partagee, hote, type_page, episodes)
            fait["partagee_alteree"] = "trop_haut"
    return fait


# ── Une passe et ce qu'on en tire ───────────────────────────────────────────────────────────────


def lectures_de_la_passe(chemins_memoire: list[Path], depuis: float, verite: dict) -> dict:
    """Les tentatives écrites par la passe (horodatage ≥ `depuis`) : au-dessus du cran qui suffit, et échouées."""
    hautes = echouees = total = 0
    for chemin in chemins_memoire:
        if not chemin.is_file():
            continue
        try:
            episodes = episodes_de(chemin)
        except sqlite3.Error:
            continue
        for e in episodes:
            if e.horodatage < depuis or e.type_page not in verite:
                continue
            total += 1
            hautes += CRANS.index(e.action) > CRANS.index(verite[e.type_page])
            echouees += e.issue not in ("ok", "304")
    return {"tentatives_ecrites": total, "au_dessus_de_la_verite": hautes, "echouees": echouees}


def departs_faux(mesure: dict, verite: dict) -> int:
    """Les départs conseillés par les règles de mémoire vers un autre cran que celui qui suffit."""
    from mesure_memoire import type_de

    return sum(
        1 for d in mesure["departs_conseilles"] if (t := type_de(d["adresse"])) is not None and d["vers"] != verite[t]
    )


def une_passe(
    cli, recette: Path, identite: str, sortie: Path, options: list[str], site, verite: dict, depuis_memoire: list[Path]
) -> dict:
    debut = time.time()
    avant = len(site.journal_rc)
    with Releve() as releve:
        code, secondes = lancer(cli, recette, identite, sortie, options)
    try:
        mesure = mesurer(sortie, list(site.journal_rc[avant:]), secondes, code, verite)
    except (OSError, ValueError, KeyError, StopIteration, sqlite3.Error) as erreur:
        return {
            "erreur": f"{type(erreur).__name__}: {erreur}",
            "code": code,
            "ressources": {"cpu_s": releve.cpu_s, "pic_rss_mo": releve.pic_mo},
        }
    mesure["ressources"] = {"cpu_s": releve.cpu_s, "pic_rss_mo": releve.pic_mo}
    mesure["departs_faux"] = departs_faux(mesure, verite)
    mesure["lectures"] = lectures_de_la_passe(depuis_memoire, debut, verite)
    attendu = _par_cle({f"{e['collection']}:{e['reference']}": e for e in site.verite_regles_cachees()})
    mesure["conforme"] = _par_cle(mesure["enregistrements"]) == attendu  # la récolte est celle que le site contient
    return mesure


# ── Orchestration ───────────────────────────────────────────────────────────────────────────────


def principal() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--graines", type=int, default=5)
    parser.add_argument("--document", type=Path, default=DOCUMENT)
    parser.add_argument("--dossier", type=Path, help="continuer la mesure de ce dossier")
    parser.add_argument("--duree-max-s", type=int, default=540)
    parser.add_argument("--annoncer", action="store_true")
    args = parser.parse_args()
    unites = len(COMBINAISONS) * args.graines
    passes_par_unite = 2 + len(SCENARIOS) * PASSES
    if args.annoncer:
        secondes = unites * passes_par_unite * 5 + len(COMBINAISONS) * args.graines * 15
        print(
            f"Plan : {len(COMBINAISONS)} combinaisons × {args.graines} graines = {unites} unités ; par unité : 1 apprentissage, "
            f"1 sans mémoire et {len(SCENARIOS) - 1} scénarios × {PASSES} passes = environ {passes_par_unite} passes de 5 s.\n"
            f"Durée annoncée : environ {secondes // 60} min (plafond fixé : 2 h), en lancements de {args.duree_max_s // 60} min."
        )
        return 0
    debut_lancement = time.monotonic()
    if args.dossier is None:
        base = RACINE / "outputs" / "essais" / f"memoire-defaillante-{datetime.now().strftime('%Y%m%d-%H%M%S')}"
        base.mkdir(parents=True)
    else:
        base = args.dossier.resolve()
    os.environ["WISP_HOTES_AUTORISES"] = "127.0.0.1"
    os.environ["WISP_IDENTITES"] = str(base / "identites")
    from wisp import cli, navigateur
    from wisp.memoire.producteur import commit_de_wisp

    d_origine = navigateur.options_navigateur
    navigateur.options_navigateur = lambda *a, **k: {**d_origine(*a, **k), "interaction_post_page": False}
    fichier_conditions = base / "conditions.json"
    if fichier_conditions.is_file():
        conditions = json.loads(fichier_conditions.read_text(encoding="utf-8"))
        if conditions["commit"] != commit_de_wisp():
            print("Refus : le commit a changé depuis le début de la mesure en cours.")
            return 2
    else:
        conditions = {
            "commit": commit_de_wisp(),
            "arbre_modifie": bool(git("status", "--porcelain", "--untracked-files=no")),
            "graines": args.graines,
            "combinaisons": [nom_combo(*c) for c in COMBINAISONS],
            "date": datetime.now().isoformat(timespec="seconds"),
            "python": platform.python_version(),
            "systeme": f"{platform.system()} {platform.release()} {platform.machine()}",
            "dossier": str(base.relative_to(RACINE)),
            "lancements": 0,
            "duree_unites_s": [],
        }
    conditions["lancements"] += 1
    duree_max = max(conditions["duree_unites_s"], default=120)
    a_faire = [(s, r, g) for (s, r) in COMBINAISONS for g in range(1, args.graines + 1)]
    for structure, regles, graine in a_faire:
        nom = nom_combo(structure, regles)
        dossier_unite = base / nom / f"graine-{graine}"
        if (dossier_unite / "mesure.json").is_file():
            continue
        if time.monotonic() - debut_lancement + duree_max > args.duree_max_s:
            break
        if dossier_unite.exists():
            print(f"Refus : {dossier_unite} est incomplet (lancement coupé) ; une unité ne se reprend pas.")
            return 2
        debut_unite = time.monotonic()
        random.seed(graine)
        identite = f"def-{nom}-{graine}"
        with SiteFactice(rc_structure=structure, rc_regles=regles) as site:
            recette = dossier_unite / "recette.yaml"
            recette.parent.mkdir(parents=True, exist_ok=True)
            recette.write_text(site.recette_regles_cachees(), encoding="utf-8")
            verite = site.verite_crans
            os.environ["WISP_MEMOIRE"] = str(dossier_unite / "preparation" / "memoire")
            cli.main(
                ["recolte", "lancer", str(recette), "--moteur", "navigateur", "--identite", identite, "--sortie",
                 str(dossier_unite / "preparation" / "recolte"), "--sans-memoire", "--sans-cache", "--pages-max", "1"]
            )  # fmt: skip
            site.nouvelle_session()
            unite: dict = {
                "structure": structure,
                "regles": regles,
                "graine": graine,
                "verite": verite,
                "scenarios": {},
            }
            # La vraie mémoire : une passe d'apprentissage (règles fixes).
            appris = dossier_unite / "appris"
            os.environ["WISP_MEMOIRE"] = str(appris / "memoire")
            unite["apprentissage"] = une_passe(
                cli, recette, identite, appris / "passe", [], site, verite, [appris / "memoire" / "sites.sqlite3"]
            )
            reels = episodes_de(appris / "memoire" / "sites.sqlite3")
            for scenario, titre in SCENARIOS:
                memoire = dossier_unite / scenario / "memoire"
                os.environ["WISP_MEMOIRE"] = str(memoire)
                options: list[str] = ["--sans-memoire"] if scenario == "sans_memoire" else ["--cerveau"]
                sensible = f"banc-{scenario}-{graine}" if scenario in SENSIBLES else None
                if scenario != "sans_memoire":
                    shutil.copytree(appris / "memoire", memoire)
                    fait = abimer(scenario, memoire, reels, verite, sensible)
                else:
                    fait = {}
                if sensible is not None:
                    options += ["--sensible", sensible]
                ecrites = [memoire / "sites.sqlite3"]
                if sensible is not None:
                    from wisp.memoire import chemins

                    ecrites = [chemins(sensible, memoire).privee]
                passes = []
                for numero in range(1, (1 if scenario == "sans_memoire" else PASSES) + 1):
                    passes.append(
                        une_passe(
                            cli,
                            recette,
                            identite,
                            dossier_unite / scenario / f"passe-{numero}",
                            options,
                            site,
                            verite,
                            ecrites,
                        )
                    )
                unite["scenarios"][scenario] = {"titre": titre, "fait": fait, "passes": passes}
            unite["duree_s"] = round(time.monotonic() - debut_unite, 1)
        (dossier_unite / "mesure.json").write_text(
            json.dumps(unite, ensure_ascii=False, indent=2, default=str), encoding="utf-8"
        )
        conditions["duree_unites_s"].append(unite["duree_s"])
        duree_max = max(duree_max, unite["duree_s"])
        fichier_conditions.write_text(json.dumps(conditions, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"{nom} graine {graine} ({unite['duree_s']} s)")
    fichier_conditions.write_text(json.dumps(conditions, ensure_ascii=False, indent=2), encoding="utf-8")
    faites = [base / nom_combo(s, r) / f"graine-{g}" / "mesure.json" for s, r, g in a_faire]
    if not all(f.is_file() for f in faites):
        print(
            f"Mesure en cours : {sum(not f.is_file() for f in faites)} unité(s) à faire. Reprendre : --dossier {base}"
        )
        return 0
    return assembler(base, conditions, faites, args.document)


# ── Document ────────────────────────────────────────────────────────────────────────────────────


def _vrai_resultat(passe: dict) -> bool:
    return "erreur" not in passe


def assembler(base: Path, conditions: dict, fichiers: list[Path], chemin_document: Path) -> int:
    unites = [json.loads(f.read_text(encoding="utf-8")) for f in fichiers]
    conditions["unites_n"] = len(unites)
    (base / "resultats.json").write_text(
        json.dumps({"conditions": conditions, "unites": unites}, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    ecrire_section(chemin_document, "defaillante", document(conditions, unites))
    print(f"Document : {chemin_document}\nDonnées brutes : {base / 'resultats.json'}")
    return 0


def _stat(unites: list[dict], scenario: str, numero: int, cle) -> float | None:
    valeurs = []
    for u in unites:
        passes = u["scenarios"][scenario]["passes"]
        if numero <= len(passes) and _vrai_resultat(passes[numero - 1]):
            valeurs.append(cle(passes[numero - 1]))
    return _moyenne([v for v in valeurs if v is not None])


def _cellule(unites: list[dict], scenario: str, numero: int, cle) -> str:
    blocs = [[u] for u in unites]  # une graine d'une combinaison = un bloc ; la combinaison est fixée par l'appelant

    def statistique(tirage: list) -> float | None:
        return _stat([u for bloc in tirage for u in bloc], scenario, numero, cle)

    return f"{_nb(_stat(unites, scenario, numero, cle))} {_ic(bootstrap_par_blocs(blocs, statistique))}"


def _blocs_par_graine(unites: list[dict]) -> list[list[dict]]:
    return [[u for u in unites if u["graine"] == g] for g in sorted({u["graine"] for u in unites})]


def document(conditions: dict, unites: list[dict]) -> str:
    lignes = [
        "## B. Mémoire défaillante : obsolète, incorrecte, contradictoire, illisible",
        "",
        "Rien n'est corrigé : ce qui suit dit ce que Wisp fait aujourd'hui quand ses faits sont faux. Chaque scénario part "
        "d'une **copie** de la vraie mémoire d'une passe d'apprentissage, abîmée de la façon dite ; trois passes `--cerveau` "
        "se suivent ensuite sur cette mémoire (« p1 » = la première : le coût du fait faux ; « p3 » = la troisième : le fait "
        "faux s'est-il corrigé ?).",
        "",
        "### Conditions",
        "",
        f"- Commit mesuré : `{conditions['commit']}`"
        + (" (arbre de travail modifié au moment de la mesure)" if conditions["arbre_modifie"] else ""),
        f"- Date : {conditions['date']} ; machine : {conditions['systeme']}, Python {conditions['python']} ; Chrome réel.",
        f"- Combinaisons : {', '.join(f'`{c}`' for c in conditions['combinaisons'])} ; graines 1 à {conditions['graines']} ; "
        f"{len(unites)} unités ; durée mesurée {sum(conditions['duree_unites_s']) / 60:.0f} min ; lancements : {conditions['lancements']}.",
        "- Gestes humains simulés après chaque page : coupés (comme dans la section A), pour tenir le temps annoncé.",
        "- L'expiration des faits est celle du code : 30 jours (`memoire/faits.py`). Une identité propre à chaque unité, rendue "
        "visiteur connu avant ses passes ; les scénarios sensibles passent en dernier (leur identité est alors marquée sensible).",
        "- Départs faux : départs conseillés par les règles de mémoire vers un cran autre que celui qui suffit. Lectures hautes : "
        "tentatives écrites par la passe à un cran au-dessus de celui qui suffit. Échecs : tentatives écrites qui n'ont pas réussi.",
        f"- Intervalles : bootstrap par blocs ({10000} rééchantillons) sur les graines d'une combinaison ; Wilson 95 % pour les taux. "
        "Un intervalle réduit à un point : aucune variation entre graines.",
        f"- Données brutes : `{conditions['dossier']}/resultats.json` (dossier `outputs/`, non versionné).",
        "",
    ]
    for combo in conditions["combinaisons"]:
        lot = [u for u in unites if nom_combo(u["structure"], u["regles"]) == combo]
        verite = lot[0]["verite"]
        lignes += [
            f"### Combinaison `{combo}` (cran qui suffit : {', '.join(f'`{t}` → `{c}`' for t, c in verite.items())})",
            "",
            "| Scénario | M1 p1 | M2 p1 | Requêtes p1 | Requêtes p3 | Secondes p1 | CPU p1 (s) | Pic mémoire p1 (Mo) | Départs faux p1 → p3 | Lectures hautes p1 | Échecs p1 → p3 | Récolte conforme (Wilson, toutes passes) |",
            "|---|---|---|---|---|---|---|---|---|---|---|---|",
        ]
        for scenario, titre in SCENARIOS:
            toutes = [p for u in lot for p in u["scenarios"][scenario]["passes"] if _vrai_resultat(p)]
            conformes = sum(1 for p in toutes if p["conforme"])
            n_total = sum(len(u["scenarios"][scenario]["passes"]) for u in lot)
            lignes.append(
                f"| {titre} | {_cellule(lot, scenario, 1, lambda p: p['M1'])} | {_cellule(lot, scenario, 1, lambda p: p['M2'])} "
                f"| {_cellule(lot, scenario, 1, lambda p: p['M4']['requetes'])} | {_cellule(lot, scenario, 3, lambda p: p['M4']['requetes'])} "
                f"| {_cellule(lot, scenario, 1, lambda p: p['M4']['secondes'])} | {_nb(_stat(lot, scenario, 1, lambda p: p['ressources']['cpu_s']))} "
                f"| {_nb(_stat(lot, scenario, 1, lambda p: p['ressources']['pic_rss_mo']))} "
                f"| {_nb(_stat(lot, scenario, 1, lambda p: p['departs_faux']))} → {_nb(_stat(lot, scenario, 3, lambda p: p['departs_faux']))} "
                f"| {_nb(_stat(lot, scenario, 1, lambda p: p['lectures']['au_dessus_de_la_verite']))} "
                f"| {_nb(_stat(lot, scenario, 1, lambda p: p['lectures']['echouees']))} → {_nb(_stat(lot, scenario, 3, lambda p: p['lectures']['echouees']))} "
                f"| {_wilson(conformes, n_total)} |"
            )
        lignes.append("")
    lignes += ["### Constats (calculés sur les mesures ci-dessus, toutes combinaisons)", ""]
    lignes += constats(unites)
    lignes += [
        "",
        "### Limites",
        "",
        "- Banc synthétique : les faits faux sont fabriqués à la main sur une vraie mémoire, ils ne viennent pas d'un site qui a "
        "réellement changé. Le comportement décrit est celui du code d'aujourd'hui sur ces faits-là.",
        "- Les secondes, le processeur et la mémoire sont ceux d'un Chrome réel sans gestes humains simulés.",
        "- Le « fait trop haut » est fabriqué avec des échecs `vide` aux crans inférieurs, datés de moins d'une heure.",
    ]
    return "\n".join(lignes)


def constats(unites: list[dict]) -> list[str]:
    """Des phrases, tirées des moyennes : ce que coûte chaque défaillance par rapport à la mémoire saine et sans mémoire."""
    sortie = []

    def moy(scenario: str, numero: int, cle) -> float | None:
        return _stat(unites, scenario, numero, cle)

    req = lambda p: p["M4"]["requetes"]  # noqa: E731
    sec = lambda p: p["M4"]["secondes"]  # noqa: E731
    saine_req, sans_req = moy("saine", 1, req), moy("sans_memoire", 1, req)
    saine_sec, sans_sec = moy("saine", 1, sec), moy("sans_memoire", 1, sec)
    sortie.append(
        f"- Références (p1) : sans mémoire {_nb(sans_req)} requêtes en {_nb(sans_sec)} s ; mémoire saine {_nb(saine_req)} requêtes en {_nb(saine_sec)} s."
    )
    for scenario, titre in SCENARIOS:
        if scenario in ("sans_memoire", "saine"):
            continue
        r1, r3 = moy(scenario, 1, req), moy(scenario, 3, req)
        s1 = moy(scenario, 1, sec)
        m1 = moy(scenario, 1, lambda p: p["M1"])
        f1, f3 = moy(scenario, 1, lambda p: p["departs_faux"]), moy(scenario, 3, lambda p: p["departs_faux"])
        h1, h3 = (
            moy(scenario, 1, lambda p: p["lectures"]["au_dessus_de_la_verite"]),
            moy(scenario, 3, lambda p: p["lectures"]["au_dessus_de_la_verite"]),
        )
        echecs = [
            (p["code"], p["statut"])
            for u in unites
            for p in u["scenarios"][scenario]["passes"]
            if _vrai_resultat(p) and p["statut"] != "terminee"
        ]
        if None in (r1, r3, s1):
            sortie.append(f"- {titre} : mesure incomplète (passes en erreur).")
            continue
        phrase = (
            f"- **{titre}** : {_nb(r1)} requêtes et {_nb(s1)} s en p1 ({_nb(r1 - saine_req, 1) if saine_req is not None else '—'} requêtes et "
            f"{_nb(s1 - saine_sec, 1) if saine_sec is not None else '—'} s par rapport à la mémoire saine), M1 {_nb(m1)}, "
            f"départs faux {_nb(f1)} → {_nb(f3)}, lectures au-dessus de la vérité {_nb(h1)} → {_nb(h3)}"
        )
        if h1 and h3 is not None and h3 >= h1 and (f3 or 0) >= (f1 or 0) and f1:
            phrase += " : le fait faux **persiste** après trois passes (aucun cran inférieur n'est retesté)"
        elif f1 and f3 == 0:
            phrase += " : le fait faux se **corrige** de lui-même"
        if echecs:
            phrase += f" ; passes non terminées : {len(echecs)}"
        sortie.append(phrase + ".")
    return sortie


if __name__ == "__main__":
    sys.exit(principal())
