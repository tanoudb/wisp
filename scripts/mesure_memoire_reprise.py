"""Mesure de la reprise après interruption brutale : `SIGKILL` du processus de récolte en pleine passe, puis
`recolte reprendre`. Rien n'est corrigé : le script constate ce que Wisp fait aujourd'hui.

Pour chaque graine, sur le faux site `paginee` / règles `standard` (conditions d'un vrai lancement : moteur `auto`, une
identité, gestes humains simulés gardés) : une passe de **référence** non interrompue (nombre de requêtes d'une passe
entière) puis une passe lancée dans un processus à part, tuée par `SIGKILL` dès que K pages sont faites (K change avec la
graine), puis reprise. On compte : l'état des pages au moment de la mort, les processus laissés en vie (Chrome), le
verrou, la reprise (code, statut), les pages refaites (déjà faites avant la mort, ou en cours), les requêtes en trop,
les enregistrements perdus ou en trop, la lisibilité de l'état et de la mémoire (contrôle d'intégrité SQLite, `wisp
memoire qualite`), les épisodes que la mort a fait perdre.

    uv run python scripts/mesure_memoire_reprise.py --annoncer
    uv run python scripts/mesure_memoire_reprise.py [--dossier outputs/essais/…]

Intervalles : Wilson pour les taux ; bootstrap par blocs (unité : la graine) pour les moyennes.
"""

# ruff: noqa: E501 — les rangées des tableaux Markdown du document d'essai tiennent chacune sur une ligne

from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
import platform
import random
import signal
import sqlite3
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from _sections import ecrire_section  # noqa: E402
from mesure_memoire import (  # noqa: E402
    DOCUMENT,
    RACINE,
    _ic,
    _moyenne,
    _nb,
    _par_cle,
    _wilson,
    bootstrap_par_blocs,
    chemin_de,
    git,
)
from site_factice import SiteFactice  # noqa: E402

STRUCTURE, REGLES = "paginee", "standard"
POINTS_DE_MORT = (1, 2, 3, 5, 7)  # pages faites au moment du SIGKILL, selon la graine (la passe en compte 10)
DUREE_PAR_GRAINE_S = 150
LIMITE_S = 240  # une passe (ou une reprise) qui dure plus est abandonnée


def environnement(base: Path) -> dict[str, str]:
    env = dict(os.environ)
    env["WISP_HOTES_AUTORISES"] = "127.0.0.1"
    env["WISP_IDENTITES"] = str(base / "identites")
    return env


def commande(*argv: str) -> list[str]:
    return [sys.executable, "-m", "wisp", *argv]


def lire_pages(etat: Path) -> dict[str, list[str]]:
    """Les adresses de la dernière passe par état (`faite`, `en_cours`, `a_faire`, `echec`) ; vide si l'état n'existe pas."""
    if not etat.is_file():
        return {}
    try:
        con = sqlite3.connect(f"{etat.resolve().as_uri()}?mode=ro", uri=True, timeout=0.5)
    except sqlite3.Error:
        return {}
    try:
        numero = con.execute("SELECT MAX(numero) FROM passes").fetchone()[0]
        lignes = con.execute("SELECT etat, adresse FROM pages WHERE passe = ?", (numero,)).fetchall()
    except sqlite3.Error:
        return {}
    finally:
        con.close()
    par_etat: dict[str, list[str]] = {}
    for e, adresse in lignes:
        par_etat.setdefault(e, []).append(adresse)
    return par_etat


def integrite(chemin: Path) -> str:
    """`ok` ou le texte de l'erreur : le contrôle d'intégrité SQLite d'un fichier (lecture seule)."""
    if not chemin.is_file():
        return "absent"
    try:
        con = sqlite3.connect(f"{chemin.resolve().as_uri()}?mode=ro", uri=True, timeout=1)
        try:
            return str(con.execute("PRAGMA integrity_check").fetchone()[0])
        finally:
            con.close()
    except sqlite3.Error as erreur:
        return f"erreur : {erreur}"


def processus_du_groupe(pgid: int) -> list[str]:
    """Les processus encore en vie du groupe (le fils et ses descendants : Chrome, pilote) : leurs noms."""
    sortie = subprocess.run(["ps", "-axo", "pid=,pgid=,command="], capture_output=True, text=True, timeout=10).stdout
    noms = []
    for ligne in sortie.splitlines():
        morceaux = ligne.split(None, 2)
        if len(morceaux) == 3 and int(morceaux[1]) == pgid:
            noms.append(Path(morceaux[2].split(" --")[0].split()[0]).name)
    return noms


def tuer_le_groupe(pgid: int) -> None:
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(pgid, signal.SIGKILL)


def episodes_par_passe(memoire: Path) -> dict[str, int]:
    from wisp.memoire import base

    if not memoire.is_file():
        return {}
    con = base.ouvrir(memoire, lecture_seule=True)
    try:
        par_passe: dict[str, int] = {}
        for e in base.lire_episodes(con):
            par_passe[e.passe] = par_passe.get(e.passe, 0) + 1
        return par_passe
    finally:
        con.close()


def passes_sans_fin(memoire: Path) -> int:
    if not memoire.is_file():
        return 0
    con = sqlite3.connect(f"{memoire.resolve().as_uri()}?mode=ro", uri=True, timeout=1)
    try:
        return con.execute("SELECT COUNT(*) FROM passes WHERE fin IS NULL").fetchone()[0]
    finally:
        con.close()


def qualite_de_la_memoire(memoire_dir: Path) -> dict:
    """`wisp memoire qualite` sur cette mémoire : code de sortie et un extrait de la sortie."""
    from wisp import cli

    ancien = os.environ.get("WISP_MEMOIRE")
    os.environ["WISP_MEMOIRE"] = str(memoire_dir)
    tampon = io.StringIO()
    try:
        with contextlib.redirect_stdout(tampon), contextlib.redirect_stderr(tampon):
            code = cli.main(["memoire", "qualite"])
    except SystemExit as sortie:
        code = int(sortie.code or 0)
    except Exception as erreur:  # noqa: BLE001 — on constate
        return {"code": None, "erreur": f"{type(erreur).__name__}: {erreur}"}
    finally:
        if ancien is None:
            os.environ.pop("WISP_MEMOIRE", None)
        else:
            os.environ["WISP_MEMOIRE"] = ancien
    return {"code": code, "extrait": " ".join(tampon.getvalue().split())[:300]}


def lancer_et_attendre(argv: list[str], env: dict, journal: Path) -> tuple[int | None, float]:
    debut = time.monotonic()
    with journal.open("wb") as sortie:
        fils = subprocess.Popen(argv, env=env, stdout=sortie, stderr=subprocess.STDOUT, start_new_session=True)
        try:
            code = fils.wait(timeout=LIMITE_S)
        except subprocess.TimeoutExpired:
            tuer_le_groupe(fils.pid)
            fils.wait()
            code = None
    return code, time.monotonic() - debut


def une_graine(base: Path, graine: int, mort_apres: int, reference: int | None) -> dict:
    from wisp import cli

    random.seed(graine)
    dossier = base / f"graine-{graine}"
    dossier.mkdir(parents=True)
    env = environnement(base)
    identite = f"reprise-{graine}"
    sortie = dossier / "recolte"
    memoire = dossier / "memoire"
    env["WISP_MEMOIRE"] = str(memoire)
    resultat: dict = {"graine": graine, "mort_apres_pages": mort_apres}
    with SiteFactice(rc_structure=STRUCTURE, rc_regles=REGLES) as site:
        recette = dossier / "recette.yaml"
        recette.write_text(site.recette_regles_cachees(), encoding="utf-8")
        verite = _par_cle({f"{e['collection']}:{e['reference']}": e for e in site.verite_regles_cachees()})
        os.environ.update({"WISP_HOTES_AUTORISES": "127.0.0.1", "WISP_IDENTITES": str(base / "identites")})
        cli.main(
            ["recolte", "lancer", str(recette), "--moteur", "navigateur", "--identite", identite, "--sortie",
             str(dossier / "preparation"), "--sans-memoire", "--sans-cache", "--pages-max", "1"]
        )  # fmt: skip
        site.nouvelle_session()
        if reference is None:  # la passe de référence : non interrompue, mêmes conditions
            avant = len(site.journal_rc)
            code, duree = lancer_et_attendre(
                commande("recolte", "lancer", str(recette), "--moteur", "auto", "--identite", identite, "--sortie", str(dossier / "reference"), "--sans-cache"),
                env, dossier / "reference.log",
            )  # fmt: skip
            resultat["reference"] = {"code": code, "duree_s": round(duree, 1), "requetes": len(site.journal_rc) - avant}
            site.nouvelle_session()  # ne change rien pour l'identité (elle est déjà connue) ; remet le site à neuf
        # La passe tuée.
        journal_avant = len(site.journal_rc)
        fils = subprocess.Popen(
            commande("recolte", "lancer", str(recette), "--moteur", "auto", "--identite", identite, "--sortie", str(sortie), "--sans-cache"),
            env=env, stdout=(dossier / "tuee.log").open("wb"), stderr=subprocess.STDOUT, start_new_session=True,
        )  # fmt: skip
        etat = sortie / "etat.sqlite3"
        debut = time.monotonic()
        while fils.poll() is None and time.monotonic() - debut < LIMITE_S:
            if len(lire_pages(etat).get("faite", [])) >= mort_apres:
                break
            time.sleep(0.1)
        vivant_a_la_mort = fils.poll() is None
        if vivant_a_la_mort:
            os.kill(fils.pid, signal.SIGKILL)  # le processus de récolte seulement : ni Chrome ni son pilote
            fils.wait()
        time.sleep(1.0)
        requetes_tuee = list(site.journal_rc[journal_avant:])
        pages = lire_pages(etat)
        orphelins = processus_du_groupe(fils.pid)
        resultat["mort"] = {
            "tue_en_vie": vivant_a_la_mort,
            "secondes_avant_la_mort": round(time.monotonic() - debut, 1),
            "pages": {k: len(v) for k, v in pages.items()},
            "requetes_avant_la_mort": len(requetes_tuee),
            "processus_laisses_en_vie": orphelins,
            "etat_integrite": integrite(etat),
            "memoire_integrite": integrite(memoire / "sites.sqlite3"),
            "episodes_ecrits_par_la_passe_tuee": sum(episodes_par_passe(memoire / "sites.sqlite3").values()),
            "passes_sans_fin": passes_sans_fin(memoire / "sites.sqlite3"),
        }
        resultat["mort"]["episodes_perdus"] = len(requetes_tuee) - resultat["mort"]["episodes_ecrits_par_la_passe_tuee"]
        faites_avant = {chemin_de(a) for a in pages.get("faite", [])}
        # La reprise : d'abord telle quelle (processus laissés en vie compris), puis, si elle échoue, après leur nettoyage.
        tentatives = []
        for numero in (1, 2):
            avant = len(site.journal_rc)
            code, duree = lancer_et_attendre(
                commande("recolte", "reprendre", "regles-cachees", "--sortie", str(sortie)),
                env,
                dossier / f"reprise-{numero}.log",
            )
            demandees = [chemin_de(c) for _, c, _, _ in site.journal_rc[avant:]]
            tentatives.append(
                {"code": code, "duree_s": round(duree, 1), "requetes": len(demandees), "demandees": demandees}
            )
            if code == 0 or not orphelins or numero == 2:
                break
            tuer_le_groupe(fils.pid)  # le nettoyage, puis une seconde reprise
            time.sleep(1.0)
        tuer_le_groupe(fils.pid)
        resultat["reprises"] = tentatives
        derniere = tentatives[-1]
        demandees = derniere["demandees"]
        resultat["reprise"] = {
            "nombre_de_tentatives": len(tentatives),
            "reussie_telle_quelle": tentatives[0]["code"] == 0,
            "code_final": derniere["code"],
            "pages_deja_faites_redemandees": sum(1 for c in demandees if c in faites_avant),
            "pages_en_cours_ou_a_faire_demandees": len({c for c in demandees if c not in faites_avant}),
            "requetes_de_la_reprise": derniere["requetes"],
            "requetes_totales": len(requetes_tuee) + sum(t["requetes"] for t in tentatives),
        }
        if reference is not None or "reference" in resultat:
            ref = reference if reference is not None else resultat["reference"]["requetes"]
            resultat["reprise"]["requetes_en_trop"] = resultat["reprise"]["requetes_totales"] - ref
        # Ce que l'état contient maintenant.
        try:
            resume = json.loads((sortie / "passe-001" / "resume.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            resume = {}
        resultat["reprise"]["statut"] = resume.get("statut")
        con = (
            sqlite3.connect(f"{(sortie / 'etat.sqlite3').resolve().as_uri()}?mode=ro", uri=True)
            if (sortie / "etat.sqlite3").is_file()
            else None
        )
        enregistrements = {}
        if con is not None:
            try:
                enregistrements = {
                    f"{c}:{k}": json.loads(d)
                    for c, k, d in con.execute("SELECT collection, cle, donnees FROM enregistrements")
                }
            finally:
                con.close()
        lus = _par_cle(enregistrements)
        resultat["donnees"] = {
            "attendus": len(verite),
            "perdus": sorted(set(verite) - set(lus)),
            "en_trop": sorted(set(lus) - set(verite)),
            "differents": sorted(k for k in set(lus) & set(verite) if lus[k] != verite[k]),
        }
        resultat["apres_la_reprise"] = {
            "etat_integrite": integrite(sortie / "etat.sqlite3"),
            "memoire_integrite": integrite(memoire / "sites.sqlite3"),
            "episodes_par_passe": list(episodes_par_passe(memoire / "sites.sqlite3").values()),
            "passes_sans_fin": passes_sans_fin(memoire / "sites.sqlite3"),
            "qualite": qualite_de_la_memoire(memoire),
        }
    return resultat


def principal() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--document", type=Path, default=DOCUMENT)
    parser.add_argument("--dossier", type=Path)
    parser.add_argument("--duree-max-s", type=int, default=540)
    parser.add_argument("--annoncer", action="store_true")
    args = parser.parse_args()
    graines = list(range(1, len(POINTS_DE_MORT) + 1))
    if args.annoncer:
        total = (len(graines) + 1) * DUREE_PAR_GRAINE_S
        print(
            f"Plan : {len(graines)} graines (SIGKILL après {', '.join(map(str, POINTS_DE_MORT))} pages faites), plus une passe de "
            f"référence. Durée annoncée : environ {total // 60} min (plafond fixé : 2 h), en lancements de {args.duree_max_s // 60} min."
        )
        return 0
    debut_lancement = time.monotonic()
    if args.dossier is None:
        base = RACINE / "outputs" / "essais" / f"memoire-reprise-{datetime.now().strftime('%Y%m%d-%H%M%S')}"
        base.mkdir(parents=True)
    else:
        base = args.dossier.resolve()
    from wisp.memoire.producteur import commit_de_wisp

    fichier = base / "conditions.json"
    if fichier.is_file():
        conditions = json.loads(fichier.read_text(encoding="utf-8"))
        if conditions["commit"] != commit_de_wisp():
            print("Refus : le commit a changé depuis le début de la mesure en cours.")
            return 2
    else:
        conditions = {
            "commit": commit_de_wisp(),
            "arbre_modifie": bool(git("status", "--porcelain", "--untracked-files=no")),
            "date": datetime.now().isoformat(timespec="seconds"),
            "python": platform.python_version(),
            "systeme": f"{platform.system()} {platform.release()} {platform.machine()}",
            "dossier": str(base.relative_to(RACINE)),
            "lancements": 0,
            "reference_requetes": None,
            "durees_s": [],
        }
    conditions["lancements"] += 1
    duree_max = max(conditions["durees_s"], default=DUREE_PAR_GRAINE_S)
    for graine in graines:
        if (base / f"graine-{graine}" / "mesure.json").is_file():
            continue
        if time.monotonic() - debut_lancement + duree_max > args.duree_max_s:
            break
        if (base / f"graine-{graine}").exists():
            print(f"Refus : graine-{graine} est incomplète (lancement coupé) ; une graine ne se reprend pas.")
            return 2
        debut = time.monotonic()
        mesure = une_graine(base, graine, POINTS_DE_MORT[graine - 1], conditions["reference_requetes"])
        if conditions["reference_requetes"] is None and "reference" in mesure:
            conditions["reference_requetes"] = mesure["reference"]["requetes"]
        mesure["duree_s"] = round(time.monotonic() - debut, 1)
        (base / f"graine-{graine}" / "mesure.json").write_text(
            json.dumps(mesure, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        conditions["durees_s"].append(mesure["duree_s"])
        duree_max = max(duree_max, mesure["duree_s"])
        fichier.write_text(json.dumps(conditions, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"graine {graine} ({mesure['duree_s']} s) : tué après {mesure['mort']['pages']}, "
              f"reprise code {mesure['reprise']['code_final']}, perdus {mesure['donnees']['perdus']}")  # fmt: skip
    fichier.write_text(json.dumps(conditions, ensure_ascii=False, indent=2), encoding="utf-8")
    mesures = [base / f"graine-{g}" / "mesure.json" for g in graines]
    if not all(m.is_file() for m in mesures):
        print(
            f"Mesure en cours : {sum(not m.is_file() for m in mesures)} graine(s) à faire. Reprendre : --dossier {base}"
        )
        return 0
    donnees = [json.loads(m.read_text(encoding="utf-8")) for m in mesures]
    (base / "resultats.json").write_text(
        json.dumps({"conditions": conditions, "graines": donnees}, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    ecrire_section(args.document, "reprise", document(conditions, donnees))
    print(f"Document : {args.document}")
    return 0


def document(conditions: dict, graines: list[dict]) -> str:
    blocs = [[g] for g in graines]
    n = len(graines)
    perdu = sum(1 for g in graines if g["donnees"]["perdus"] or g["donnees"]["en_trop"] or g["donnees"]["differents"])
    sans_orphelin = sum(1 for g in graines if not g["mort"]["processus_laisses_en_vie"])
    telle_quelle = sum(1 for g in graines if g["reprise"]["reussie_telle_quelle"])
    finales = sum(1 for g in graines if g["reprise"]["code_final"] == 0 and g["reprise"]["statut"] == "terminee")
    lisibles = sum(
        1
        for g in graines
        if g["apres_la_reprise"]["memoire_integrite"] == "ok"
        and g["apres_la_reprise"]["etat_integrite"] == "ok"
        and g["mort"]["memoire_integrite"] == "ok"
        and g["mort"]["etat_integrite"] == "ok"
    )
    qualite = sum(1 for g in graines if g["apres_la_reprise"]["qualite"].get("code") == 0)

    def moy(cle):
        return _moyenne([cle(g) for g in graines if cle(g) is not None])

    def ic(cle):
        return _ic(bootstrap_par_blocs(blocs, lambda t: _moyenne([cle(g) for b in t for g in b if cle(g) is not None])))

    lignes = [
        "## C. Reprise après interruption brutale (`SIGKILL`, puis `recolte reprendre`)",
        "",
        "Rien n'est corrigé : ce qui suit dit ce que Wisp fait aujourd'hui. Le processus de récolte est tué par `SIGKILL` "
        "(lui seul : ni Chrome ni son pilote) en pleine passe, puis la passe est reprise par `recolte reprendre`.",
        "",
        "### Conditions",
        "",
        f"- Commit mesuré : `{conditions['commit']}`"
        + (" (arbre de travail modifié au moment de la mesure)" if conditions["arbre_modifie"] else ""),
        f"- Date : {conditions['date']} ; machine : {conditions['systeme']}, Python {conditions['python']} ; Chrome réel.",
        f"- Faux site `{STRUCTURE}` / règles `{REGLES}` (une passe entière : 10 pages), moteur `auto` avec une identité, **gestes humains "
        "simulés gardés** (conditions d'un vrai lancement), dans un processus à part ; mort après K pages faites (K selon la graine).",
        f"- Référence non interrompue : {conditions['reference_requetes']} requêtes au site pour une passe entière. Durée mesurée : "
        f"{sum(conditions['durees_s']) / 60:.0f} min ; lancements : {conditions['lancements']}.",
        f"- Données brutes : `{conditions['dossier']}/resultats.json` (dossier `outputs/`, non versionné).",
        "",
        "### Taux (Wilson 95 %)",
        "",
        "| Taux | Mesuré |",
        "|---|---|",
        f"| Aucune donnée perdue, en trop ou différente après la reprise | {_wilson(n - perdu, n)} |",
        f"| Reprise réussie (code 0, passe `terminee`) | {_wilson(finales, n)} |",
        f"| Reprise réussie du premier coup (sans nettoyer les processus laissés en vie) | {_wilson(telle_quelle, n)} |",
        f"| Aucun processus laissé en vie après la mort | {_wilson(sans_orphelin, n)} |",
        f"| État et mémoire lisibles (contrôle d'intégrité SQLite `ok`, avant et après la reprise) | {_wilson(lisibles, n)} |",
        f"| `wisp memoire qualite` s'exécute (code 0) après la reprise | {_wilson(qualite, n)} |",
        "",
        "### Coût de la reprise (moyenne sur les graines, bootstrap par blocs)",
        "",
        "| Mesure | Moyenne | IC 95 % |",
        "|---|---|---|",
        f"| Pages déjà faites avant la mort et redemandées à la reprise | {_nb(moy(lambda g: g['reprise']['pages_deja_faites_redemandees']))} | {ic(lambda g: g['reprise']['pages_deja_faites_redemandees'])} |",
        f"| Pages en cours ou à faire au moment de la mort (donc faites à la reprise) | {_nb(moy(lambda g: g['reprise']['pages_en_cours_ou_a_faire_demandees']))} | {ic(lambda g: g['reprise']['pages_en_cours_ou_a_faire_demandees'])} |",
        f"| Requêtes en trop par rapport à la passe non interrompue | {_nb(moy(lambda g: g['reprise'].get('requetes_en_trop')))} | {ic(lambda g: g['reprise'].get('requetes_en_trop'))} |",
        f"| Épisodes de mémoire perdus à la mort (requêtes vues par le site moins épisodes écrits) | {_nb(moy(lambda g: g['mort']['episodes_perdus']))} | {ic(lambda g: g['mort']['episodes_perdus'])} |",
        f"| Passes de mémoire restées sans fin après la reprise | {_nb(moy(lambda g: g['apres_la_reprise']['passes_sans_fin']))} | {ic(lambda g: g['apres_la_reprise']['passes_sans_fin'])} |",
        "",
        "### Détail par graine",
        "",
        "| Graine | Mort après K pages | Pages à la mort (par état) | Requêtes avant la mort | Processus laissés en vie | Reprise (codes) | Redemandées déjà faites | Reprises (en cours / à faire) | Requêtes en trop | Données (perdus / en trop / différents) | Épisodes perdus | Mémoire : intégrité avant → après | `memoire qualite` |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for g in graines:
        r, m, a = g["reprise"], g["mort"], g["apres_la_reprise"]
        lignes.append(
            f"| {g['graine']} | {g['mort_apres_pages']} | {m['pages']} | {m['requetes_avant_la_mort']} | {', '.join(sorted(set(m['processus_laisses_en_vie']))) or 'aucun'} ({len(m['processus_laisses_en_vie'])}) "
            f"| {' puis '.join(str(t['code']) for t in g['reprises'])} | {r['pages_deja_faites_redemandees']} | {r['pages_en_cours_ou_a_faire_demandees']} | {r.get('requetes_en_trop')} "
            f"| {len(g['donnees']['perdus'])} / {len(g['donnees']['en_trop'])} / {len(g['donnees']['differents'])} | {m['episodes_perdus']} | {m['memoire_integrite']} → {a['memoire_integrite']} | code {a['qualite'].get('code')} |"
        )
    lignes += [
        "",
        "### Constats (calculés sur les mesures ci-dessus)",
        "",
        f"- Données : {n - perdu}/{n} reprises sans aucune donnée perdue, en trop ou différente ({sum(len(g['donnees']['perdus']) for g in graines)} enregistrement(s) perdu(s) en tout).",
        f"- Processus laissés en vie par la mort du processus de récolte : {n - sans_orphelin}/{n} graines ; reprise du premier coup : {telle_quelle}/{n}.",
        f"- Pages déjà faites avant la mort et redemandées : {sum(g['reprise']['pages_deja_faites_redemandees'] for g in graines)} en tout ; pages en cours à la mort refaites : "
        f"{sum(g['reprise']['pages_en_cours_ou_a_faire_demandees'] for g in graines)} requêtes de pages distinctes à faire ou refaire.",
        f"- Requêtes en trop par rapport à une passe entière : moyenne {_nb(moy(lambda g: g['reprise'].get('requetes_en_trop')))} (le moteur `auto` repart du premier cran après une reprise : ses montées sont refaites).",
        f"- Épisodes de mémoire perdus à la mort : moyenne {_nb(moy(lambda g: g['mort']['episodes_perdus']))} par mort ; mémoire et état lisibles dans {lisibles}/{n} cas.",
        "",
        "### Limites",
        "",
        "- Un seul faux site, une seule structure : le point de mort (K pages faites) est celui d'un sondage toutes les 0,1 s de l'état, "
        "pas un instant tiré au hasard dans une requête.",
        "- `SIGKILL` ne tue que le processus de récolte : c'est ce que ferait un arrêt brutal de ce processus (mémoire, tueur de "
        "processus), pas une coupure de courant (les écritures SQLite non synchronisées du système ne sont pas éprouvées).",
        "- Chrome et son pilote laissés en vie par la mort sont dits tels quels ; le script les tue après la mesure.",
    ]
    return "\n".join(lignes)


if __name__ == "__main__":
    sys.exit(principal())
