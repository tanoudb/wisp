"""Mesure de la mémoire, partie 1, sur le banc à règles cachées du faux site local : plusieurs structures de site,
plusieurs jeux de règles cachées, plusieurs graines, avec et sans mémoire.

Protocole (écrit avant la mesure : `docs/ia/objectifs-et-metriques.md` § 2). Une **unité** = une combinaison
(structure, règles) et une graine : une mémoire neuve et trois passes, chacune dans un état de récolte neuf,
`--sans-cache`, sans incrémental, moteur `auto` avec une identité : une passe **sans mémoire** (`--sans-memoire`), une
passe d'**apprentissage** (mémoire, règles fixes) puis une passe **avec** les règles de mémoire (`--cerveau`).
Mesures M1 à M5, plus les ressources de chaque passe (temps processeur, mémoire de pointe).

Avant les unités d'une combinaison, son identité devient un visiteur connu du site (une passe d'une page, sans mémoire,
puis le site change de session) : sans cela, la règle `navigateur-identite` ne tiendrait pas.

Durée : annoncée avant de lancer (`--annoncer`), puis une unité dure environ 15 secondes (190 avec les gestes humains). Chaque lancement s'arrête
avant 9 minutes (`--duree-max-s`) et se reprend avec `--dossier` ; le document n'est écrit qu'à la fin.

    uv run python scripts/mesure_memoire.py --annoncer
    uv run python scripts/mesure_memoire.py --graines 5                        # puis, autant que dit :
    uv run python scripts/mesure_memoire.py --graines 5 --dossier outputs/essais/…

Intervalles : bootstrap par blocs (unité de rééchantillonnage : la graine, avec toutes ses combinaisons) pour les
nombres ; Wilson (95 %) pour les taux. Aucun réseau hors de la machine : le site est sur 127.0.0.1 et
`WISP_HOTES_AUTORISES` est réduit à lui. Un vrai Chrome s'ouvre (crans navigateur).
"""

# ruff: noqa: E501 — les rangées des tableaux Markdown du document d'essai tiennent chacune sur une ligne

from __future__ import annotations

import argparse
import json
import os
import platform
import random
import re
import resource
import sqlite3
import statistics
import subprocess
import sys
import threading
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE / "tests"))

from _sections import ecrire_section  # noqa: E402
from site_factice import REGLES_RC, STRUCTURES_RC, SiteFactice  # noqa: E402

CRANS = ("rapide", "navigateur", "navigateur-identite")
MODES = (("sans_memoire", ["--sans-memoire"]), ("apprentissage", []), ("cerveau", ["--cerveau"]))
NOMS_MODES = {"sans_memoire": "sans mémoire", "apprentissage": "apprentissage", "cerveau": "avec `--cerveau`"}
TYPES = (
    ("liste", re.compile(r"^/rc/liste\?")),
    ("categorie", re.compile(r"^/rc/cat/")),
    ("fiche", re.compile(r"^/rc/fiche/")),
    ("zone", re.compile(r"^/rc/zone/")),
)
DOCUMENT = RACINE / "docs" / "essais" / "memoire-partie1-reference-2026-12-02.md"
DUREE_UNITE_S = 200  # estimation d'une unité avec les gestes humains (mesurée : 191 s sur un essai), avant toute mesure
DUREE_UNITE_SANS_INTERACTION_S = (
    20  # estimation sans eux (mesurée : 13 s sur un essai) ; la plus longue vue la remplace
)
DUREE_UNITE: list[int] = []  # (une seule valeur, posée par les options)
REECHANTILLONS = 10_000
GRAINE_BOOTSTRAP = 20261202


def chemin_de(adresse: str) -> str:
    morceaux = urlsplit(adresse)
    return morceaux.path + (f"?{morceaux.query}" if morceaux.query else "")


def type_de(adresse: str) -> str | None:
    chemin = chemin_de(adresse)
    return next((nom for nom, motif in TYPES if motif.search(chemin)), None)


def git(*argv: str) -> str:
    try:
        return subprocess.run(["git", *argv], cwd=RACINE, capture_output=True, text=True, timeout=10).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


# ── Ressources d'une passe ──────────────────────────────────────────────────────────────────────


class Releve:
    """Le temps processeur (ce processus et les processus fils déjà terminés : Chrome et son pilote) et la mémoire de
    pointe (somme des RSS de l'arbre de processus de ce script, échantillonnée chaque seconde) d'une passe."""

    def __enter__(self) -> Releve:
        self.pic_ko = 0
        self._arret = threading.Event()
        self._debut = self._cpu()
        self._fil = threading.Thread(target=self._echantillonner, daemon=True)
        self._fil.start()
        return self

    @staticmethod
    def _cpu() -> float:
        soi, fils = resource.getrusage(resource.RUSAGE_SELF), resource.getrusage(resource.RUSAGE_CHILDREN)
        return soi.ru_utime + soi.ru_stime + fils.ru_utime + fils.ru_stime

    def _echantillonner(self) -> None:
        while not self._arret.is_set():
            self.pic_ko = max(self.pic_ko, self._rss_de_l_arbre())
            self._arret.wait(1.0)

    @staticmethod
    def _rss_de_l_arbre() -> int:
        try:
            sortie = subprocess.run(["ps", "-axo", "pid=,ppid=,rss="], capture_output=True, text=True, timeout=5).stdout
        except (OSError, subprocess.SubprocessError):
            return 0
        fils: dict[int, list[int]] = {}
        rss: dict[int, int] = {}
        for ligne in sortie.splitlines():
            morceaux = ligne.split()
            if len(morceaux) == 3:
                pid, ppid, ko = map(int, morceaux)
                fils.setdefault(ppid, []).append(pid)
                rss[pid] = ko
        total, pile = 0, [os.getpid()]
        while pile:
            courant = pile.pop()
            total += rss.get(courant, 0)
            pile.extend(fils.get(courant, []))
        return total

    def __exit__(self, *_exc: object) -> None:
        self._arret.set()
        self._fil.join(timeout=5)
        self.pic_ko = max(self.pic_ko, self._rss_de_l_arbre())
        self.cpu_s = round(self._cpu() - self._debut, 2)
        self.pic_mo = round(self.pic_ko / 1024, 1)


# ── Mesures d'une passe ─────────────────────────────────────────────────────────────────────────


def mesurer(
    dossier: Path, journal: list[tuple[float, str, int, int]], secondes: float, code: int, verite: dict
) -> dict:
    """M1 à M4 d'une passe et ses enregistrements (pour M5)."""
    from wisp.ia.metriques import wilson

    resume = json.loads((dossier / "passe-001" / "resume.json").read_text(encoding="utf-8"))
    montees = resume.get("escalade", {}).get("montees", [])
    inutiles = [
        m for m in montees if (t := type_de(m["adresse"])) is not None and CRANS.index(m["de"]) < CRANS.index(verite[t])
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


def lancer(cli, recette: Path, identite: str, sortie: Path, options: list[str]) -> tuple[int, float]:
    debut = time.monotonic()
    code = cli.main(
        ["recolte", "lancer", str(recette), "--moteur", "auto", "--identite", identite, "--sortie", str(sortie),
         "--sans-cache", *options]
    )  # fmt: skip
    return code, time.monotonic() - debut


# ── Plan, orchestration ─────────────────────────────────────────────────────────────────────────


def combinaisons(structures: list[str], regles: list[str]) -> list[tuple[str, str]]:
    return [(s, r) for s in structures for r in regles]


def nom_combo(structure: str, regles: str) -> str:
    return f"{structure}-{regles}"


def annoncer(args: argparse.Namespace) -> None:
    combos = combinaisons(args.structures, args.regles)
    unites = len(combos) * args.graines
    unite_s = DUREE_UNITE[-1] if DUREE_UNITE else DUREE_UNITE_S
    secondes = unites * unite_s + len(combos) * 40
    print(
        f"Plan : {len(combos)} combinaisons ({len(args.structures)} structures × {len(args.regles)} jeux de règles) × "
        f"{args.graines} graines = {unites} unités de 3 passes (sans mémoire, apprentissage, `--cerveau`).\n"
        f"Durée annoncée : environ {secondes / 3600:.1f} h ({secondes // 60} min), en lancements de {args.duree_max_s // 60} min ; "
        "plafond fixé : 2 h."
    )


def principal() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--graines", type=int, default=10, help="nombre de graines par combinaison (1 à N)")
    parser.add_argument("--structures", nargs="+", default=list(STRUCTURES_RC), choices=STRUCTURES_RC)
    parser.add_argument("--regles", nargs="+", default=list(REGLES_RC), choices=sorted(REGLES_RC))
    parser.add_argument("--document", type=Path, default=DOCUMENT)
    parser.add_argument("--dossier", type=Path, help="continuer la mesure de ce dossier (mêmes commit et plan)")
    parser.add_argument("--duree-max-s", type=int, default=540, help="ne pas commencer une unité au-delà de ce temps")
    parser.add_argument("--annoncer", action="store_true", help="dire la durée prévue et s'arrêter")
    parser.add_argument(
        "--interaction-humaine",
        action="store_true",
        help="garder les gestes humains simulés après chaque page (environ 7 s par page ; par défaut coupés ici)",
    )
    args = parser.parse_args()
    if not args.interaction_humaine:
        DUREE_UNITE.append(DUREE_UNITE_SANS_INTERACTION_S)
    if args.annoncer:
        annoncer(args)
        return 0
    debut_lancement = time.monotonic()
    if args.dossier is None:
        base = RACINE / "outputs" / "essais" / f"memoire-reference-{datetime.now().strftime('%Y%m%d-%H%M%S')}"
        base.mkdir(parents=True)
    else:
        base = args.dossier.resolve()
    os.environ["WISP_HOTES_AUTORISES"] = "127.0.0.1"  # aucun autre hôte joignable
    os.environ["WISP_IDENTITES"] = str(base / "identites")
    from wisp import cli
    from wisp.memoire import commandes
    from wisp.memoire.producteur import commit_de_wisp

    if not args.interaction_humaine:
        # Pour tenir en moins de 2 h : le pilote ne simule plus les gestes humains après chaque page (souris, défilement,
        # pauses). Aucune décision de la mémoire ni du moteur `auto` n'en dépend ; seuls les secondes et le processeur
        # (M4, ressources) en sont changés, et le document le dit.
        from wisp import navigateur

        d_origine = navigateur.options_navigateur
        navigateur.options_navigateur = lambda *a, **k: {**d_origine(*a, **k), "interaction_post_page": False}
    plan = {
        "graines": args.graines,
        "structures": args.structures,
        "regles": args.regles,
        "interaction_humaine": args.interaction_humaine,
    }
    fichier_conditions = base / "conditions.json"
    combos = combinaisons(args.structures, args.regles)
    unites = [(s, r, g) for s, r in combos for g in range(1, args.graines + 1)]

    def fichier_mesure(u: tuple[str, str, int]) -> Path:
        return base / nom_combo(u[0], u[1]) / f"graine-{u[2]}" / "mesure.json"

    if fichier_conditions.is_file():
        resultats = json.loads(fichier_conditions.read_text(encoding="utf-8"))
        if resultats["plan"] != plan:
            print("Refus : le plan (graines, structures, règles) diffère de celui de la mesure en cours.")
            return 2
        if all(fichier_mesure(u).is_file() for u in unites):
            # Tout est mesuré : le document se réassemble depuis les mesures gardées, sans aucune passe.
            if commit_de_wisp() != resultats["commit"]:
                resultats["assemble_au_commit"] = commit_de_wisp()
            return assembler(base, resultats, unites, args.document)
        if resultats["commit"] != commit_de_wisp():
            print("Refus : le commit a changé depuis le début de la mesure en cours.")
            return 2
    else:
        resultats = {
            "commit": commit_de_wisp(),
            "arbre_modifie": bool(git("status", "--porcelain", "--untracked-files=no")),
            "plan": plan,
            "date": datetime.now().isoformat(timespec="seconds"),
            "python": platform.python_version(),
            "systeme": f"{platform.system()} {platform.release()} {platform.machine()}",
            "dossier": str(base.relative_to(RACINE)),
            "lancements": 0,
            "preparations": {},
            "duree_unites_s": [],
        }
    resultats["lancements"] += 1
    duree_max_unite = max(resultats["duree_unites_s"], default=DUREE_UNITE[-1] if DUREE_UNITE else DUREE_UNITE_S)
    arret_pour_le_temps = False
    for structure, regles in combos:
        restantes = [u for u in unites if u[:2] == (structure, regles) and not fichier_mesure(u).is_file()]
        if not restantes:
            continue
        nom = nom_combo(structure, regles)
        identite = f"banc-{nom}"
        with SiteFactice(rc_structure=structure, rc_regles=regles) as site:
            recette = base / nom / "recette.yaml"  # réécrite à chaque lancement : le port du site change
            recette.parent.mkdir(parents=True, exist_ok=True)
            recette.write_text(site.recette_regles_cachees(), encoding="utf-8")
            verite = site.verite_crans
            if nom not in resultats["preparations"]:
                if time.monotonic() - debut_lancement + 60 > args.duree_max_s:
                    arret_pour_le_temps = True
                    break
                random.seed(0)
                os.environ["WISP_MEMOIRE"] = str(base / nom / "preparation" / "memoire")
                code = cli.main(
                    ["recolte", "lancer", str(recette), "--moteur", "navigateur", "--identite", identite, "--sortie",
                     str(base / nom / "preparation" / "recolte"), "--sans-memoire", "--sans-cache", "--pages-max", "1"]
                )  # fmt: skip
                resultats["preparations"][nom] = {"code": code, "requetes": len(site.journal_rc)}
                fichier_conditions.write_text(json.dumps(resultats, ensure_ascii=False, indent=2), encoding="utf-8")
            # Le cookie de l'identité vient de la préparation (ce lancement ou un précédent) : visiteur connu.
            site.nouvelle_session()
            for _, _, graine in restantes:
                if time.monotonic() - debut_lancement + duree_max_unite > args.duree_max_s:
                    arret_pour_le_temps = True
                    break
                debut_unite = time.monotonic()
                dossier_unite = base / nom / f"graine-{graine}"
                if dossier_unite.exists():
                    print(f"Refus : {dossier_unite} est incomplet (lancement coupé) ; une unité ne se reprend pas.")
                    return 2
                random.seed(graine)
                os.environ["WISP_MEMOIRE"] = str(dossier_unite / "memoire")
                unite: dict = {
                    "structure": structure,
                    "regles": regles,
                    "graine": graine,
                    "lancement": resultats["lancements"],
                }
                for mode, options in MODES:
                    avant = len(site.journal_rc)
                    sortie = dossier_unite / mode
                    with Releve() as releve:
                        code, secondes = lancer(cli, recette, identite, sortie, options)
                    unite[mode] = mesurer(sortie, list(site.journal_rc[avant:]), secondes, code, verite)
                    unite[mode]["ressources"] = {"cpu_s": releve.cpu_s, "pic_rss_mo": releve.pic_mo}
                    if mode == "apprentissage":  # ce que la passe `--cerveau` lira : figé et cité par son empreinte
                        manifeste = commandes.geler(
                            f"apprentissage-{nom}-{graine}", commandes.filtres(), avec_incompletes=True
                        )
                        unite["instantane"] = {
                            "nom": manifeste["nom"],
                            "empreinte": manifeste["empreinte"],
                            "episodes": manifeste["effectifs"]["total"],
                        }
                sans, avec = unite["sans_memoire"]["enregistrements"], unite["cerveau"]["enregistrements"]
                unite["M5_identiques"] = sans == avec
                unite["duree_s"] = round(time.monotonic() - debut_unite, 1)
                (dossier_unite / "mesure.json").write_text(
                    json.dumps(unite, ensure_ascii=False, indent=2), encoding="utf-8"
                )
                resultats["duree_unites_s"].append(unite["duree_s"])
                duree_max_unite = max(duree_max_unite, unite["duree_s"])
                fichier_conditions.write_text(json.dumps(resultats, ensure_ascii=False, indent=2), encoding="utf-8")
                print(f"{nom} graine {graine} ({unite['duree_s']} s) : M1 {unite['sans_memoire']['M1']} → {unite['cerveau']['M1']}, "
                      f"M2 {unite['sans_memoire']['M2']} → {unite['cerveau']['M2']}, "
                      f"M5 {'identiques' if unite['M5_identiques'] else 'DIFFÉRENTS'}")  # fmt: skip
        if arret_pour_le_temps:
            break
    fichier_conditions.write_text(json.dumps(resultats, ensure_ascii=False, indent=2), encoding="utf-8")
    faites = [u for u in unites if fichier_mesure(u).is_file()]
    if len(faites) < len(unites):
        print(f"Mesure en cours : {len(unites) - len(faites)} unité(s) à faire sur {len(unites)}. Reprendre : "
              f"--graines {args.graines} --dossier {base}")  # fmt: skip
        return 0
    return assembler(base, resultats, unites, args.document)


# ── Statistiques ────────────────────────────────────────────────────────────────────────────────


def bootstrap_par_blocs(blocs: list, statistique, reechantillons: int = REECHANTILLONS) -> tuple[float, float] | None:
    """Intervalle à 95 % (percentiles) d'une statistique des données, en rééchantillonnant les blocs (ici : les graines,
    chacune avec toutes ses mesures) avec remise. `blocs` : une liste de blocs, `statistique` : blocs → nombre ou None."""
    if len(blocs) < 2:
        return None
    hasard = random.Random(GRAINE_BOOTSTRAP)
    valeurs = []
    for _ in range(reechantillons):
        valeur = statistique([blocs[hasard.randrange(len(blocs))] for _ in blocs])
        if valeur is not None:
            valeurs.append(valeur)
    if len(valeurs) < reechantillons // 2:
        return None
    valeurs.sort()
    return valeurs[int(0.025 * len(valeurs))], valeurs[min(len(valeurs) - 1, int(0.975 * len(valeurs)))]


def _moyenne(valeurs: list[float]) -> float | None:
    return statistics.fmean(valeurs) if valeurs else None


def _def_moyenne_mode(mode: str, cle):
    """Statistique : la moyenne de `cle(mesure)` du mode sur les unités de tous les blocs (les `None` sont écartés)."""

    def calcul(blocs: list) -> float | None:
        return _moyenne([v for bloc in blocs for u in bloc if (v := cle(u[mode])) is not None])

    return calcul


def _def_baisse(cle):
    """Statistique : 1 − moyenne(avec) / moyenne(sans), sur les unités des blocs tirés."""

    def calcul(blocs: list) -> float | None:
        sans = [v for bloc in blocs for u in bloc if (v := cle(u["sans_memoire"])) is not None]
        avec = [v for bloc in blocs for u in bloc if (v := cle(u["cerveau"])) is not None]
        if not sans or not avec or statistics.fmean(sans) == 0:
            return None
        return 1 - statistics.fmean(avec) / statistics.fmean(sans)

    return calcul


def _par_graine(unites: list[dict]) -> list[list[dict]]:
    graines = sorted({u["graine"] for u in unites})
    return [[u for u in unites if u["graine"] == g] for g in graines]


def _ic(intervalle: tuple[float, float] | None, f=lambda x: f"{x:.1f}".replace(".", ",")) -> str:
    return "—" if intervalle is None else f"[{f(intervalle[0])} ; {f(intervalle[1])}]"


def _nb(x: float | None, chiffres: int = 1) -> str:
    return "—" if x is None else f"{x:.{chiffres}f}".replace(".", ",")


def _pc(x: float | None) -> str:
    return "—" if x is None else f"{x * 100:.1f} %".replace(".", ",")


def _wilson(k: int, n: int) -> str:
    from wisp.ia.metriques import wilson

    if n == 0:
        return "—"
    bas, haut = wilson(k, n)
    return f"{k}/{n} = {_pc(k / n)} [{_pc(bas)} ; {_pc(haut)}]"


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


def assembler(base: Path, resultats: dict, unites: list[tuple[str, str, int]], chemin_document: Path) -> int:
    """Le critère et le document, depuis les mesures gardées de chaque unité (aucune passe ici)."""
    verite = _par_cle({f"{e['collection']}:{e['reference']}": e for e in SiteFactice().verite_regles_cachees()})
    mesures = []
    for structure, regles, graine in unites:
        u = json.loads(
            (base / nom_combo(structure, regles) / f"graine-{graine}" / "mesure.json").read_text(encoding="utf-8")
        )
        u["conforme_a_la_verite"] = {
            m: _par_cle(u[m]["enregistrements"]) == verite for m in ("sans_memoire", "cerveau")
        }
        mesures.append(u)
    resultats["unites"] = mesures
    resultats["critere"] = juger_le_critere(mesures)
    (base / "resultats.json").write_text(json.dumps(resultats, ensure_ascii=False, indent=2), encoding="utf-8")
    ecrire_section(chemin_document, "elargie", document(resultats))
    print(f"Document : {chemin_document}\nDonnées brutes : {base / 'resultats.json'}")
    return 0 if resultats["critere"]["tenu"] else 1


def juger_le_critere(unites: list[dict]) -> dict:
    """Le critère écrit d'avance, appliqué tel quel à chaque combinaison. M1 : 0 avec mémoire à chaque graine, au moins
    1 sans mémoire à chaque graine. M2 : médiane avec ≤ 70 % de la médiane sans. M5 : identiques à chaque graine."""
    parcombo: dict[str, dict] = {}
    for cle in sorted({(u["structure"], u["regles"]) for u in unites}):
        lot = [u for u in unites if (u["structure"], u["regles"]) == cle]
        m1_sans = [u["sans_memoire"]["M1"] for u in lot]
        m1_avec = [u["cerveau"]["M1"] for u in lot]
        m2_sans = [u["sans_memoire"]["M2"] for u in lot]
        m2_avec = [u["cerveau"]["M2"] for u in lot]
        mesurables = None not in m2_sans and None not in m2_avec
        med_sans = statistics.median(m2_sans) if mesurables else None
        med_avec = statistics.median(m2_avec) if mesurables else None
        baisse = (1 - med_avec / med_sans) if mesurables and med_sans else None
        m1 = all(v == 0 for v in m1_avec) and all(v >= 1 for v in m1_sans)
        m2 = baisse is not None and baisse >= 0.30
        m5 = all(u["M5_identiques"] for u in lot)
        passes_ok = all(u[m]["statut"] == "terminee" for u in lot for m in ("sans_memoire", "apprentissage", "cerveau"))
        parcombo[nom_combo(*cle)] = {
            "M1": {"sans": m1_sans, "avec": m1_avec, "tenu": m1},
            "M2": {"sans": m2_sans, "avec": m2_avec, "mediane_sans": med_sans, "mediane_avec": med_avec, "baisse": baisse, "tenu": m2},
            "M5": {"tenu": m5},
            "passes_terminees": passes_ok,
            "tenu": m1 and m2 and m5 and passes_ok,
        }  # fmt: skip
    return {"combinaisons": parcombo, "tenu": all(c["tenu"] for c in parcombo.values())}


def lecture_du_critere(c: dict) -> list[str]:
    """Ce qui tient et ce qui ne tient pas, dit sans adoucir (le critère n'est pas modifié après la mesure)."""
    combos = c["combinaisons"]
    manques = {n: k for n, k in combos.items() if not k["tenu"]}
    lignes = [
        f"- Critère tenu sur {len(combos) - len(manques)} combinaison(s) sur {len(combos)}. M1 tenu sur "
        f"{sum(k['M1']['tenu'] for k in combos.values())}/{len(combos)}, M2 sur {sum(k['M2']['tenu'] for k in combos.values())}/{len(combos)}, "
        f"M5 sur {sum(k['M5']['tenu'] for k in combos.values())}/{len(combos)}."
    ]
    for nom, k in manques.items():
        raisons = [m for m in ("M1", "M2", "M5") if not k[m]["tenu"]]
        if not k["passes_terminees"]:
            raisons.append("passes non terminées")
        lignes.append(
            f"  - `{nom}` : non tenu par {', '.join(raisons)} (M2 : baisse de {_pc(k['M2']['baisse'])} pour 30 % exigés)."
        )
    lignes.append(
        "- Quand un intervalle se réduit à un point (`[3,0 ; 3,0]`), c'est qu'aucune graine n'a varié : la graine ne change que "
        "les gestes de l'interaction humaine, ici coupés. L'intervalle ne dit alors rien de la variabilité d'un site réel."
    )
    return lignes


def document(res: dict) -> str:
    unites = res["unites"]
    plan = res["plan"]
    c = res["critere"]
    blocs = _par_graine(unites)
    lignes = [
        "## A. Mémoire élargie : structures de site × jeux de règles cachées × graines",
        "",
        "### Conditions",
        "",
        f"- Commit mesuré : `{res['commit']}`"
        + (
            f" ; document assemblé au commit `{res['assemble_au_commit']}` (même mesure, aucune passe relancée)"
            if res.get("assemble_au_commit")
            else ""
        )
        + (" (arbre de travail modifié au moment de la mesure)" if res["arbre_modifie"] else ""),
        f"- Date : {res['date']} ; machine : {res['systeme']}, Python {res['python']} ; Chrome réel (crans navigateur)",
        f"- Plan : {len(plan['structures'])} structures ({', '.join(f'`{s}`' for s in plan['structures'])}) × "
        f"{len(plan['regles'])} jeux de règles ({', '.join(f'`{r}`' for r in plan['regles'])}) × graines 1 à {plan['graines']} "
        f"= {len(unites)} unités de 3 passes ; lancements du script : {res['lancements']}.",
        "- Structures : `paginee` (2 listes paginées → fiches et zones), `plate` (1 liste → tout), `catalogue` (1 liste de "
        "catégories → 2 catégories → fiches et zones ; un type de page de plus, `categorie`). Quatre éléments par site.",
        "- Règles cachées (le cran qui suffit par type de page) :",
    ]
    for r in plan["regles"]:
        lignes.append(f"  - `{r}` : " + ", ".join(f"`{t}` → `{cran}`" for t, cran in REGLES_RC[r].items()))
    lignes += [
        "- Gestes humains simulés après chaque page : "
        + (
            "gardés."
            if plan.get("interaction_humaine")
            else "**coupés pour cette mesure** (pour tenir en moins de 2 h ; environ 7 s par page en moins). Aucune décision "
            "de la mémoire ni du moteur n'en dépend ; les secondes et le processeur (M4, ressources) sont donc plus bas que "
            "ceux d'une récolte réelle."
        ),
        "- Chaque passe : état de récolte neuf, `--sans-cache`, sans incrémental, `--moteur auto --identite`, rythme libre ; "
        "une mémoire neuve par unité ; une identité par combinaison, rendue visiteur connu avant ses unités.",
        f"- Durée mesurée : {sum(res['duree_unites_s']) / 60:.0f} min d'unités (plus les préparations), "
        f"{_nb(statistics.fmean(res['duree_unites_s']) if res['duree_unites_s'] else None)} s par unité en moyenne.",
        "- Graines : fixent `random` de Python (gestes de l'interaction humaine) ; les identités et l'horloge ne sont pas tirées. "
        f"Intervalles : bootstrap par blocs ({REECHANTILLONS} rééchantillons, graine {GRAINE_BOOTSTRAP}, unité = la graine avec toutes "
        "ses combinaisons ; par combinaison, les graines de la combinaison) ; Wilson 95 % pour les taux.",
        f"- Données brutes : `{res['dossier']}/resultats.json` (dossier `outputs/`, non versionné).",
        "",
        "### Critère de fin, par combinaison (écrit avant la mesure)",
        "",
        "| Combinaison | M1 sans (par graine) | M1 avec | M2 médiane sans → avec (baisse) | M5 | Passes terminées | Tenu |",
        "|---|---|---|---|---|---|---|",
    ]
    for nom, k in c["combinaisons"].items():
        lignes.append(
            f"| `{nom}` | {k['M1']['sans']} | {k['M1']['avec']} | {_nb(k['M2']['mediane_sans'])} → {_nb(k['M2']['mediane_avec'])} "
            f"({_pc(k['M2']['baisse'])}) | {'identiques' if k['M5']['tenu'] else 'DIFFÉRENTS'} | {'oui' if k['passes_terminees'] else 'NON'} "
            f"| {'oui' if k['tenu'] else 'NON'} |"
        )
    lignes += [
        "",
        f"**Critère {'TENU' if c['tenu'] else 'NON TENU'}** sur l'ensemble des combinaisons de ce banc (voir la lecture plus bas).",
        "",
        "### M1 à M4, avec et sans mémoire : par combinaison (moyenne sur les graines, intervalle par bootstrap)",
        "",
        "| Combinaison | Mode | M1 montées évitables | M2 requêtes avant 1er enr. | M3 réussies (Wilson) | M4 requêtes | M4 octets | M4 secondes |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for nom in c["combinaisons"]:
        lot = [u for u in unites if nom_combo(u["structure"], u["regles"]) == nom]
        par_graine = _par_graine(lot)
        for mode in ("sans_memoire", "apprentissage", "cerveau"):

            def cellule(cle, mode=mode, par_graine=par_graine, lot=lot):
                moy = _moyenne([v for u in lot if (v := cle(u[mode])) is not None])
                return f"{_nb(moy)} {_ic(bootstrap_par_blocs(par_graine, _def_moyenne_mode(mode, cle)))}"

            faites = sum(u[mode]["M3"]["faites"] for u in lot)
            lues = sum(u[mode]["M3"]["lues"] for u in lot)
            lignes.append(
                f"| `{nom}` | {NOMS_MODES[mode]} | {cellule(lambda m: m['M1'])} | {cellule(lambda m: m['M2'])} "
                f"| {_wilson(faites, lues)} | {cellule(lambda m: m['M4']['requetes'])} | {cellule(lambda m: m['M4']['octets'])} "
                f"| {cellule(lambda m: m['M4']['secondes'])} |"
            )
    lignes += [
        "",
        "### Ensemble des combinaisons : baisse avec mémoire (bootstrap par blocs sur les graines)",
        "",
        "| Mesure | Sans mémoire (moyenne) | Avec `--cerveau` (moyenne) | Baisse 1 − avec/sans | IC 95 % de la baisse |",
        "|---|---|---|---|---|",
    ]
    for nom_mesure, cle in (
        ("M1 montées évitables", lambda m: m["M1"]),
        ("M2 requêtes avant 1er enr.", lambda m: m["M2"]),
        ("M4 requêtes", lambda m: m["M4"]["requetes"]),
        ("M4 secondes", lambda m: m["M4"]["secondes"]),
    ):
        sans = _moyenne([v for u in unites if (v := cle(u["sans_memoire"])) is not None])
        avec = _moyenne([v for u in unites if (v := cle(u["cerveau"])) is not None])
        baisse = _def_baisse(cle)(blocs)
        lignes.append(
            f"| {nom_mesure} | {_nb(sans)} | {_nb(avec)} | {_pc(baisse)} | {_ic(bootstrap_par_blocs(blocs, _def_baisse(cle)), _pc)} |"
        )
    ok_m5 = sum(1 for u in unites if u["M5_identiques"])
    ok_m1 = sum(1 for u in unites if u["cerveau"]["M1"] == 0)
    ok_v = sum(1 for u in unites if u["conforme_a_la_verite"]["cerveau"])
    ok_vs = sum(1 for u in unites if u["conforme_a_la_verite"]["sans_memoire"])
    lignes += [
        "",
        "### Taux (Wilson 95 %)",
        "",
        "| Taux | Mesuré |",
        "|---|---|",
        f"| M5 : récolte avec mémoire identique à la récolte sans mémoire | {_wilson(ok_m5, len(unites))} |",
        f"| Récolte sans mémoire conforme à la vérité du site | {_wilson(ok_vs, len(unites))} |",
        f"| Récolte avec mémoire conforme à la vérité du site | {_wilson(ok_v, len(unites))} |",
        f"| M1 = 0 avec mémoire (aucune montée évitable) | {_wilson(ok_m1, len(unites))} |",
        "",
        "### Ressources de chaque passe (moyenne sur toutes les unités)",
        "",
        "Temps processeur : ce processus et ses fils terminés (Chrome et son pilote) ; mémoire de pointe : somme des RSS de "
        "l'arbre de processus, échantillonnée chaque seconde (une pointe plus courte peut échapper).",
        "",
        "| Mode | Processeur (s) | IC bootstrap | Mémoire de pointe (Mo) | IC bootstrap |",
        "|---|---|---|---|---|",
    ]
    for mode in ("sans_memoire", "apprentissage", "cerveau"):
        cpu = _moyenne([u[mode]["ressources"]["cpu_s"] for u in unites])
        pic = _moyenne([u[mode]["ressources"]["pic_rss_mo"] for u in unites])
        ic_cpu = bootstrap_par_blocs(blocs, _def_moyenne_mode(mode, lambda m: m["ressources"]["cpu_s"]))
        ic_pic = bootstrap_par_blocs(blocs, _def_moyenne_mode(mode, lambda m: m["ressources"]["pic_rss_mo"]))
        lignes.append(f"| {NOMS_MODES[mode]} | {_nb(cpu)} | {_ic(ic_cpu)} | {_nb(pic)} | {_ic(ic_pic)} |")
    lignes += [
        "",
        "### Détail par unité",
        "",
        "| Combinaison | Graine | M1 sans / avec | M2 sans / avec | M5 | Instantané (épisodes) | Durée (s) | Processeur sans / appr. / avec (s) | Pic mémoire sans / appr. / avec (Mo) |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for u in unites:
        s, a, ce = u["sans_memoire"], u["apprentissage"], u["cerveau"]
        lignes.append(
            f"| `{nom_combo(u['structure'], u['regles'])}` | {u['graine']} | {s['M1']} / {ce['M1']} | {s['M2']} / {ce['M2']} "
            f"| {'oui' if u['M5_identiques'] else 'NON'} | `{u['instantane']['empreinte'].removeprefix('sha256:')[:12]}` ({u['instantane']['episodes']}) | {_nb(u['duree_s'])} "
            f"| {s['ressources']['cpu_s']} / {a['ressources']['cpu_s']} / {ce['ressources']['cpu_s']} "
            f"| {s['ressources']['pic_rss_mo']} / {a['ressources']['pic_rss_mo']} / {ce['ressources']['pic_rss_mo']} |"
        )
    lignes += [
        "",
        "### Lecture et limites",
        "",
        *lecture_du_critere(c),
        "- Ce banc est **synthétique** : des faux sites dont la règle de chaque type de page est fixe et connue. Le résultat dit "
        "ce que les règles de mémoire font sur une règle stable d'un site ; il ne dit rien d'un site réel qui change, ni d'un "
        "autre type de blocage.",
        "- Une seule graine ne change que les gestes de l'interaction humaine : les unités d'une combinaison sont des "
        "répétitions presque identiques, donc des intervalles étroits ne prouvent pas que tout un site réel se comporte de même.",
        "- M2 compte les requêtes de pages au site (`/rc/`), montées comprises ; `robots.txt` et le `favicon.ico` que Chrome "
        "demande de lui-même ne sont pas comptés.",
        "- Les secondes (M4) et les ressources dépendent du Chrome réel et de la machine.",
        "- Aucun modèle appris : seules deux règles fixes lisent la mémoire (cran de départ, ralentissement).",
    ]
    return "\n".join(lignes)


if __name__ == "__main__":
    sys.exit(principal())
