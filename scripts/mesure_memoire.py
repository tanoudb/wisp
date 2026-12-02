"""Mesure du critère de fin de la mémoire, partie 1, sur le banc à règles cachées du faux site local.

Protocole (écrit avant la mesure : `docs/ia/objectifs-et-metriques.md` § 2) : pour chaque répétition, une mémoire
neuve et trois passes, chacune dans un état de récolte neuf, `--sans-cache`, sans incrémental, moteur `auto` avec une
identité : une passe **sans mémoire** (`--sans-memoire`), une passe d'**apprentissage** (mémoire, règles fixes) puis une
passe **avec** les règles de mémoire (`--cerveau`). Mesures M1 à M5 ; écrit le document d'essai et les données brutes.

Avant les répétitions, l'identité devient un visiteur connu du site (une passe d'une page, sans mémoire, puis le site
change de session) : sans cela, la vérité du banc (`zone` demande `navigateur-identite`) ne tiendrait pas.

    uv run python scripts/mesure_memoire.py --repetitions 5 --graine 1
    uv run python scripts/mesure_memoire.py --repetitions 5 --graine 1 --par-lancement 2   # puis, autant que dit :
    uv run python scripts/mesure_memoire.py --repetitions 5 --graine 1 --par-lancement 2 --dossier outputs/essais/…

Le document n'est écrit qu'une fois toutes les répétitions faites.

Aucun réseau hors de la machine : le site est sur 127.0.0.1 et `WISP_HOTES_AUTORISES` est réduit à lui. Un vrai Chrome
s'ouvre (crans navigateur). La graine fixe le module `random` de Python et le nom de l'identité ; le rendu de Chrome et
l'horloge ne sont pas tirés (les coûts en secondes varient d'une exécution à l'autre).
"""

# ruff: noqa: E501 — les rangées des tableaux Markdown du document d'essai tiennent chacune sur une ligne

from __future__ import annotations

import argparse
import json
import os
import platform
import random
import re
import sqlite3
import statistics
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE / "tests"))

from site_factice import VERITE_CRANS, SiteFactice  # noqa: E402

CRANS = ("rapide", "navigateur", "navigateur-identite")
MODES = (("sans_memoire", ["--sans-memoire"]), ("apprentissage", []), ("cerveau", ["--cerveau"]))
TYPES = (
    ("liste", re.compile(r"^/rc/liste\?")),
    ("fiche", re.compile(r"^/rc/fiche/")),
    ("zone", re.compile(r"^/rc/zone/")),
)
DOCUMENT = RACINE / "docs" / "essais" / "memoire-partie1-2026-12-02.md"


def chemin_de(adresse: str) -> str:
    morceaux = urlsplit(adresse)
    return morceaux.path + (f"?{morceaux.query}" if morceaux.query else "")


def type_de(adresse: str) -> str | None:
    chemin = chemin_de(adresse)
    return next((nom for nom, motif in TYPES if motif.search(chemin)), None)


def mesurer(dossier: Path, journal: list[tuple[float, str, int, int]], secondes: float, code: int) -> dict:
    """M1 à M4 d'une passe et ses enregistrements (pour M5)."""
    from wisp.ia.metriques import wilson

    resume = json.loads((dossier / "passe-001" / "resume.json").read_text(encoding="utf-8"))
    montees = resume.get("escalade", {}).get("montees", [])
    inutiles = [
        m
        for m in montees
        if (t := type_de(m["adresse"])) is not None and CRANS.index(m["de"]) < CRANS.index(VERITE_CRANS[t])
    ]
    con = sqlite3.connect(f"{(dossier / 'etat.sqlite3').resolve().as_uri()}?mode=ro", uri=True)
    try:
        pages = con.execute(
            "SELECT adresse, etat, rang_lecture, enregistrements FROM pages ORDER BY rang_lecture"
        ).fetchall()
        enregistrements = {
            f"{collection}:{cle}": json.loads(donnees)
            for collection, cle, donnees in con.execute("SELECT collection, cle, donnees FROM enregistrements")
        }
    finally:
        con.close()
    # M2 : les requêtes au site (pages et montées, `/rc/` seulement : ni robots.txt ni favicon) jusqu'à la dernière
    # tentative de la première page qui a donné un enregistrement (ses tentatives se suivent dans le journal).
    premiere = next((p for p in pages if p[2] is not None and p[3] > 0), None)
    m2 = None
    if premiere is not None:
        cible = chemin_de(premiere[0])
        debut = next(i for i, (_, c, _, _) in enumerate(journal) if c == cible)
        fin = debut
        while fin + 1 < len(journal) and journal[fin + 1][1] == cible:
            fin += 1
        m2 = fin + 1
    faites = sum(1 for p in pages if p[1] == "faite")
    lues = sum(1 for p in pages if p[1] in ("faite", "echec"))
    bas, haut = wilson(faites, lues)
    return {
        "code": code,
        "statut": resume.get("statut"),
        "arret": resume.get("arret"),
        "M1": len(inutiles),
        "montees": [{k: m[k] for k in ("adresse", "de", "vers", "verdict")} for m in montees],
        "departs_conseilles": resume.get("escalade", {}).get("departs_conseilles", []),
        "M2": m2,
        "M3": {"faites": faites, "lues": lues, "taux": faites / lues if lues else None, "wilson95": [bas, haut]},
        "M4": {"requetes": len(journal), "octets": sum(o for *_, o in journal), "secondes": round(secondes, 2)},
        "enregistrements": enregistrements,
    }


def git(*argv: str) -> str:
    try:
        return subprocess.run(["git", *argv], cwd=RACINE, capture_output=True, text=True, timeout=10).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def lancer(cli, recette: Path, identite: str, sortie: Path, options: list[str]) -> tuple[int, float]:
    debut = time.monotonic()
    code = cli.main(
        ["recolte", "lancer", str(recette), "--moteur", "auto", "--identite", identite, "--sortie", str(sortie),
         "--sans-cache", *options]
    )  # fmt: skip
    return code, time.monotonic() - debut


def principal() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--repetitions", type=int, default=5)
    parser.add_argument("--graine", type=int, default=1)
    parser.add_argument("--document", type=Path, default=DOCUMENT)
    parser.add_argument("--dossier", type=Path, help="continuer la mesure de ce dossier (mêmes graine et commit)")
    parser.add_argument("--par-lancement", type=int, help="au plus N répétitions neuves par lancement")
    args = parser.parse_args()
    random.seed(args.graine)
    if args.dossier is None:
        horodatage = datetime.now().strftime("%Y%m%d-%H%M%S")
        base = RACINE / "outputs" / "essais" / f"memoire-p1-graine{args.graine}-{horodatage}"
        base.mkdir(parents=True)
    else:
        base = args.dossier.resolve()
    os.environ["WISP_HOTES_AUTORISES"] = "127.0.0.1"  # aucun autre hôte joignable
    os.environ["WISP_IDENTITES"] = str(base / "identites")
    from wisp import cli
    from wisp.memoire import commandes
    from wisp.memoire.producteur import commit_de_wisp

    identite = f"banc-rc-{args.graine}"
    fichier_conditions = base / "conditions.json"
    faites = [base / f"rep-{r}" / "mesure.json" for r in range(1, args.repetitions + 1)]
    if fichier_conditions.is_file() and all(f.is_file() for f in faites):
        # Toutes les répétitions sont faites : le document se réassemble depuis les mesures gardées, sans aucune passe.
        resultats = json.loads(fichier_conditions.read_text(encoding="utf-8"))
        if commit_de_wisp() != resultats["commit"]:
            resultats["assemble_au_commit"] = commit_de_wisp()
        return assembler(base, resultats, faites, args.document)
    if fichier_conditions.is_file():  # une mesure en cours : mêmes conditions, sinon refus
        resultats = json.loads(fichier_conditions.read_text(encoding="utf-8"))
        if (resultats["commit"], resultats["graine"], resultats["repetitions"]) != (
            commit_de_wisp(),
            args.graine,
            args.repetitions,
        ):
            print("Refus : commit, graine ou nombre de répétitions différents de ceux de la mesure en cours.")
            return 2
    else:
        resultats = {
            "commit": commit_de_wisp(),
            "arbre_modifie": bool(git("status", "--porcelain", "--untracked-files=no")),
            "graine": args.graine,
            "repetitions": args.repetitions,
            "date": datetime.now().isoformat(timespec="seconds"),
            "python": platform.python_version(),
            "systeme": f"{platform.system()} {platform.release()} {platform.machine()}",
            "verite": VERITE_CRANS,
            "dossier": str(base.relative_to(RACINE)),
            "lancements": 0,
        }
    resultats["lancements"] += 1
    neuves = 0
    with SiteFactice() as site:
        recette = base / "recette.yaml"  # réécrite à chaque lancement : le port du site change
        recette.write_text(site.recette_regles_cachees(), encoding="utf-8")
        if "preparation" not in resultats:
            os.environ["WISP_MEMOIRE"] = str(base / "preparation" / "memoire")
            code = cli.main(
                ["recolte", "lancer", str(recette), "--moteur", "navigateur", "--identite", identite, "--sortie",
                 str(base / "preparation" / "recolte"), "--sans-memoire", "--sans-cache", "--pages-max", "1"]
            )  # fmt: skip
            resultats["preparation"] = {"code": code, "requetes": len(site.journal_rc)}
        # Le cookie de l'identité vient d'un lancement précédent du site ou de la préparation : visiteur connu.
        site.nouvelle_session()
        fichier_conditions.write_text(json.dumps(resultats, ensure_ascii=False, indent=2), encoding="utf-8")
        for r in range(1, args.repetitions + 1):
            dossier_rep = base / f"rep-{r}"
            if (dossier_rep / "mesure.json").is_file():
                continue
            if dossier_rep.exists():
                print(f"Refus : {dossier_rep} est incomplet (lancement coupé) ; une répétition ne se reprend pas.")
                return 2
            if args.par_lancement is not None and neuves >= args.par_lancement:
                break
            neuves += 1
            os.environ["WISP_MEMOIRE"] = str(dossier_rep / "memoire")
            repetition: dict = {"numero": r, "lancement": resultats["lancements"]}
            for mode, options in MODES:
                avant = len(site.journal_rc)
                sortie = dossier_rep / mode
                code, secondes = lancer(cli, recette, identite, sortie, options)
                repetition[mode] = mesurer(sortie, list(site.journal_rc[avant:]), secondes, code)
                if mode == "apprentissage":  # ce que la passe `--cerveau` lira : figé et cité par son empreinte
                    manifeste = commandes.geler(f"apprentissage-{r}", commandes.filtres(), avec_incompletes=True)
                    repetition["instantane"] = {
                        "nom": manifeste["nom"],
                        "empreinte": manifeste["empreinte"],
                        "episodes": manifeste["effectifs"]["total"],
                    }
            sans, avec = repetition["sans_memoire"]["enregistrements"], repetition["cerveau"]["enregistrements"]
            repetition["M5_identiques"] = sans == avec
            (dossier_rep / "mesure.json").write_text(
                json.dumps(repetition, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            print(f"répétition {r} : M1 {repetition['sans_memoire']['M1']} → {repetition['cerveau']['M1']}, "
                  f"M2 {repetition['sans_memoire']['M2']} → {repetition['cerveau']['M2']}, "
                  f"M5 {'identiques' if repetition['M5_identiques'] else 'DIFFÉRENTS'}")  # fmt: skip
    if not all(f.is_file() for f in faites):
        reste = sum(1 for f in faites if not f.is_file())
        print(f"Mesure en cours : {reste} répétition(s) à faire. Reprendre : --dossier {base}")
        return 0
    return assembler(base, resultats, faites, args.document)


def _par_cle(enregistrements: dict) -> dict:
    """`collection:clé` → champs, la clé lue comme la vérité l'écrit (l'état la garde en liste JSON : `["REF-001"]`)."""
    lus = {}
    for cle, champs in enregistrements.items():
        collection, _, brute = cle.partition(":")
        try:
            valeur = json.loads(brute)
        except ValueError:
            valeur = brute
        valeur = "|".join(map(str, valeur)) if isinstance(valeur, list) else str(valeur)
        lus[f"{collection}:{valeur}"] = {c: v for c, v in champs.items() if c != "collection"}
    return lus


def assembler(base: Path, resultats: dict, faites: list[Path], chemin_document: Path) -> int:
    """Le critère et le document, depuis les mesures gardées de chaque répétition (aucune passe ici)."""
    verite = _par_cle({f"{e['collection']}:{e['reference']}": e for e in SiteFactice().verite_regles_cachees()})
    resultats["repetition"] = [json.loads(f.read_text(encoding="utf-8")) for f in faites]
    for r in resultats["repetition"]:
        r["conforme_a_la_verite"] = {
            mode: _par_cle(r[mode]["enregistrements"]) == verite for mode in ("sans_memoire", "cerveau")
        }
    resultats["critere"] = juger_le_critere(resultats["repetition"])
    (base / "resultats.json").write_text(json.dumps(resultats, ensure_ascii=False, indent=2), encoding="utf-8")
    chemin_document.parent.mkdir(parents=True, exist_ok=True)
    chemin_document.write_text(document(resultats), encoding="utf-8")
    print(f"Document : {chemin_document}\nDonnées brutes : {base / 'resultats.json'}")
    return 0 if resultats["critere"]["tenu"] else 1


def juger_le_critere(repetitions: list[dict]) -> dict:
    """Le critère écrit d'avance, appliqué tel quel. M1 : 0 avec mémoire à chaque répétition, au moins 1 sans mémoire à
    chaque répétition. M2 : médiane avec ≤ 70 % de la médiane sans. M5 : identiques à chaque répétition."""
    m1_avec = [r["cerveau"]["M1"] for r in repetitions]
    m1_sans = [r["sans_memoire"]["M1"] for r in repetitions]
    m2_sans = [r["sans_memoire"]["M2"] for r in repetitions]
    m2_avec = [r["cerveau"]["M2"] for r in repetitions]
    mesurables = None not in m2_sans and None not in m2_avec
    med_sans = statistics.median(m2_sans) if mesurables else None
    med_avec = statistics.median(m2_avec) if mesurables else None
    baisse = (1 - med_avec / med_sans) if mesurables and med_sans else None
    m1 = all(v == 0 for v in m1_avec) and all(v >= 1 for v in m1_sans)
    m2 = baisse is not None and baisse >= 0.30
    m5 = all(r["M5_identiques"] for r in repetitions)
    passes_ok = all(
        r[m]["statut"] == "terminee" for r in repetitions for m in ("sans_memoire", "apprentissage", "cerveau")
    )
    return {
        "M1": {"sans": m1_sans, "avec": m1_avec, "tenu": m1},
        "M2": {
            "sans": m2_sans,
            "avec": m2_avec,
            "mediane_sans": med_sans,
            "mediane_avec": med_avec,
            "baisse": baisse,
            "tenu": m2,
        },  # fmt: skip
        "M5": {"tenu": m5},
        "passes_terminees": passes_ok,
        "tenu": m1 and m2 and m5 and passes_ok,
    }


def _pc(x: float | None) -> str:
    return "—" if x is None else f"{x * 100:.1f} %".replace(".", ",")


def document(res: dict) -> str:
    c = res["critere"]
    lignes = [
        "# Essai : mémoire des sites, partie 1 — critère de fin (02/12/2026)",
        "",
        "Document **écrit par `scripts/mesure_memoire.py`** à partir de la mesure ; les chiffres ne sont pas retouchés. "
        "Protocole et critère : `docs/ia/objectifs-et-metriques.md` § 2 (écrits avant la mesure).",
        "",
        "## Conditions",
        "",
        f"- Commit mesuré : `{res['commit']}`"
        + (
            f" ; document assemblé au commit `{res['assemble_au_commit']}` (même mesure, aucune passe relancée)"
            if res.get("assemble_au_commit")
            else ""
        )
        + ""
        + (" (arbre de travail modifié au moment de la mesure)" if res["arbre_modifie"] else ""),
        f"- Graine : {res['graine']} ; répétitions : {res['repetitions']} ; date : {res['date']}",
        f"- Machine : {res['systeme']}, Python {res['python']} ; Chrome réel (crans navigateur)",
        "- Banc : faux site local à règles cachées (`tests/site_factice.py`, `/rc/`), vérité "
        + ", ".join(f"`{t}` → `{cran}`" for t, cran in res["verite"].items()),
        "- Chaque passe : état de récolte neuf, `--sans-cache`, sans incrémental, `--moteur auto --identite`, rythme libre ; "
        "une mémoire neuve par répétition (passe sans mémoire, passe d'apprentissage, passe `--cerveau`).",
        f"- Préparation : l'identité lit une page (sans mémoire), puis le site change de session (code {res['preparation']['code']}).",
        f"- Lancements du script : {res['lancements']} (`--par-lancement`, pour tenir chaque commande sous 10 minutes) ; "
        "une répétition ne s'étend jamais sur deux lancements, et chaque lancement vérifie que le commit et la graine "
        "n'ont pas changé.",
        f"- Données brutes : `{res['dossier']}/resultats.json` (dossier `outputs/`, non versionné).",
        "",
        "## Mesures par répétition",
        "",
        "| Rép. | Passe | Statut | M1 montées inutiles | M2 requêtes avant 1er enr. | M3 réussies (IC 95 %) | M4 requêtes | M4 octets | M4 secondes |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for r in res["repetition"]:
        for mode, nom in (
            ("sans_memoire", "sans mémoire"),
            ("apprentissage", "apprentissage"),
            ("cerveau", "avec `--cerveau`"),
        ):
            m = r[mode]
            m3 = m["M3"]
            ic = f"{_pc(m3['taux'])} [{_pc(m3['wilson95'][0])} ; {_pc(m3['wilson95'][1])}]"
            lignes.append(
                f"| {r['numero']} | {nom} | {m['statut']} | {m['M1']} | {m['M2']} | {m3['faites']}/{m3['lues']} = {ic} "
                f"| {m['M4']['requetes']} | {m['M4']['octets']} | {m['M4']['secondes']} |"
            )
    lignes += [
        "",
        "## Instantanés (ce que la passe `--cerveau` a lu)",
        "",
        "| Rép. | Instantané | Épisodes | Empreinte |",
        "|---|---|---|---|",
    ]
    for r in res["repetition"]:
        i = r["instantane"]
        lignes.append(f"| {r['numero']} | `{i['nom']}` | {i['episodes']} | `{i['empreinte']}` |")
    lignes += [
        "",
        "## M5 : récolte identique",
        "",
        "| Rép. | Sans mémoire = avec `--cerveau` | Sans mémoire = vérité du site | Avec `--cerveau` = vérité du site |",
        "|---|---|---|---|",
    ]
    for r in res["repetition"]:
        v = r["conforme_a_la_verite"]
        lignes.append(
            f"| {r['numero']} | {'oui' if r['M5_identiques'] else 'NON'} | {'oui' if v['sans_memoire'] else 'NON'} "
            f"| {'oui' if v['cerveau'] else 'NON'} |"
        )
    lignes += [
        "",
        "## Critère de fin",
        "",
        "| Exigence (écrite avant la mesure) | Mesuré | Tenu |",
        "|---|---|---|",
        f"| M1 = 0 avec mémoire sur chaque répétition, au moins 1 sans | sans : {c['M1']['sans']} ; avec : {c['M1']['avec']} "
        f"| {'oui' if c['M1']['tenu'] else 'NON'} |",
        f"| M2 au moins 30 % plus bas (médiane) | médiane sans {c['M2']['mediane_sans']}, avec {c['M2']['mediane_avec']} ; "
        f"baisse {_pc(c['M2']['baisse'])} | {'oui' if c['M2']['tenu'] else 'NON'} |",
        f"| M5 enregistrements identiques | {'identiques à chaque répétition' if c['M5']['tenu'] else 'différents'} "
        f"| {'oui' if c['M5']['tenu'] else 'NON'} |",
        f"| Toutes les passes terminées | {'oui' if c['passes_terminees'] else 'non'} | {'oui' if c['passes_terminees'] else 'NON'} |",
        "",
        f"**Critère {'TENU' if c['tenu'] else 'NON TENU'}** sur ce banc (la ligne « tous les tests verts » du critère "
        "est vérifiée à part : voir la fin de ce document).",
        "",
        "## Lecture et limites",
        "",
        "- Ce banc est **synthétique** : un faux site dont la règle de chaque type de page est fixe et connue. Le "
        "résultat dit que les règles de mémoire suivent une règle stable d'un site ; il ne dit rien d'un site réel qui "
        "change, ni d'un autre type de blocage.",
        "- M2 compte les requêtes de pages au site (`/rc/`), montées comprises ; `robots.txt` et le `favicon.ico` que "
        "Chrome demande de lui-même ne sont pas comptés.",
        "- Les secondes (M4) dépendent du Chrome réel et de la machine : elles ne sont pas tirées par la graine.",
        "- Aucun modèle appris : seules deux règles fixes lisent la mémoire (cran de départ, ralentissement).",
        "",
    ]
    return "\n".join(lignes)


if __name__ == "__main__":
    sys.exit(principal())
