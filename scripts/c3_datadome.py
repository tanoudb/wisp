"""Kit de mesure C3 : A/B du levier `lecture_humaine` contre le bac à sable DataDome autorisé, rang du défi relevé.

    uv run python scripts/c3_datadome.py lancer --a-blanc              # affiche les commandes, ne lance rien
    uv run python scripts/c3_datadome.py lancer --serie s1             # 8 par bras, ALTERNÉES (base, levier…)
    uv run python scripts/c3_datadome.py lancer --serie s1 --ordre base-puis-levier   # l'ancien ordre (déconseillé)
    uv run python scripts/c3_datadome.py bilan outputs/c3-datadome/<série>

Le protocole est celui de `docs/recherche/c3-c4-mesures-arena-2026-12-08.md` (dépôt du labo) : critère unique = le
rang de la page où le défi apparaît ; UN SEUL levier change entre les deux bras (`--lecture-humaine`, option
C2) ; même recette, même rythme, même nombre de pages, mémoire et modèle coupés (rien n'est appris d'un run à l'autre).
Guide : docs/c3-datadome.md.

Option `--godmode`  : retire `--robots` et passe `--godmode` à `wisp recolte lancer` (lève robots.txt, rythme,
plafonds et abandons mous ; les défis restent `--defis non`, aucun solveur). Noté dans serie.json.

ON MESURE, ON NE FRANCHIT PAS : chaque run passe `--defis non` (jamais un clic sur un défi), aucun solveur, aucun jeton
fabriqué (règle : aucun solveur de CAPTCHA ni forge de jeton). La passe s'arrête au défi et le rang est noté.
Une seule IP à la fois, aucune rotation automatique (le cap : furtivité, pas de pool massif). Faible volume.

Protocole v2 (indépendance des runs) : les runs sont ALTERNÉS (base, levier, base, levier…) et chacun exige une IP
FRAÎCHE : si l'IP d'un run est celle du run précédent de la série, le lanceur refuse (code 2, rien n'est lancé) ; on
bascule la 4G (mode avion ON puis OFF), puis on relance la MÊME commande, qui reprend là où elle s'est arrêtée.
`--meme-ip-ok` outrepasse ce refus (runs très espacés sur une même IP). Une IP qu'on ne peut pas lire (« inconnue »)
n'est pas vérifiable : refusée de la même façon. Le premier run d'une série n'a pas de précédent : jamais refusé.
Métrique : pages tenues avant blocage ; un run sans blocage est censuré à ses pages lues (gardé, jamais exclu).

Sortie : `outputs/c3-datadome/<série>/` :
  releve.csv, releve.jsonl   une ligne par run (grille de relevé, voir `COLONNES`)
  serie.json                 les réglages de la série (reproductibilité)
  <bras>-<NN>/               la sortie de `wisp recolte lancer` du run (resume.json, etat.sqlite3, journal.txt)

Ce script ne fait AUCUNE requête lui-même, sauf la détection de l'IP de sortie (`--ip auto`, un seul GET vers un service
« quelle est mon adresse »). Il refuse toute recette dont un hôte n'est pas la cible C3 (ou local, pour le faux site des
tests). Code de sortie : 0 série finie, 2 usage faux ou refus avant toute requête.
"""

from __future__ import annotations

import argparse
import csv
import datetime
import hashlib
import itertools
import json
import random
import re
import sqlite3
import statistics
import subprocess
import sys
import time
import urllib.request
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

RACINE = Path(__file__).resolve().parent.parent
RECETTE_PAR_DEFAUT = RACINE / "exemples" / "c3-datadome-bounty.yaml"
SORTIES = RACINE / "outputs" / "c3-datadome"
HOTE_CIBLE = "bounty-nodejs.datashield.co"
HOTES_LOCAUX = frozenset({"127.0.0.1", "localhost", "::1"})
COMMANDE_WISP = [sys.executable, "-m", "wisp.cli"]  # la commande `wisp` de l'environnement qui lance ce script
SERVICE_IP = "https://api.ipify.org"

BRAS = ("base", "levier")
N_PAR_DEFAUT = 8
PAGES_MAX_PAR_DEFAUT = 150  # le plafond de la recette (`bornes.pages_max`) ; la plus basse des deux gagne
PAUSE_PAR_DEFAUT_S = 300.0  # entre deux runs : ne pas « chauffer » l'IP en enchaînant (le vrai mur, c'est l'IP)
DELAI_RUN_PAR_DEFAUT_S = 1800.0

# Les trois issues, et les types de défi. `defi_a_classer` : un défi est là mais Wisp ne dit pas sa forme (surimpression
# ou interstitiel) : à confirmer à l'œil par l’équipe (colonne `type_defi_confirme`, ou `--demander-type`).
ISSUES = ("passe_sans_defi", "defi_affiche", "bloque", "erreur")
TYPES_DEFI = ("aucun", "surimpression", "interstitiel", "device_check", "blocage_dur", "defi_a_classer")
RACCOURCIS_TYPE = {"s": "surimpression", "i": "interstitiel", "d": "device_check", "b": "blocage_dur"}

COLONNES = (
    "serie", "run", "bras", "repetition", "horodatage_debut", "horodatage_fin", "duree_s", "ip", "lecture_humaine",
    "rang_page", "rang_fiche", "pages_lues", "issue", "type_defi", "type_defi_confirme", "signe", "detail",
    "statut_http", "adresse_alerte", "code_sortie", "dossier",
)  # fmt: skip


class Refus(ValueError):
    """Usage faux ou cible hors périmètre : refusé avant toute requête (code 2)."""


# ── Lecture d'un run : le rang du défi ───────────────────────────────────────────────────────────────────────────────


def trouver_resume(sortie: Path) -> Path | None:
    """Le `resume.json` de la dernière passe écrite dans la sortie d'un run, ou None (la commande n'a rien écrit)."""
    candidats = sorted(sortie.glob("passe-*/resume.json"))
    return candidats[-1] if candidats else None


def _type_de_la_page(sortie: Path, passe: int | None, adresse: str | None) -> str | None:
    """Le type de page (liste, fiche) de l'adresse où l'alerte est tombée, lu dans l'état du run (lecture seule)."""
    base = sortie / "etat.sqlite3"
    if not base.is_file() or not adresse or passe is None:
        return None
    try:
        cx = sqlite3.connect(f"file:{base}?mode=ro", uri=True)
        try:
            ligne = cx.execute(
                "SELECT type FROM pages WHERE passe = ? AND adresse = ? ORDER BY id LIMIT 1", (passe, adresse)
            ).fetchone()
        finally:
            cx.close()
    except sqlite3.Error:
        return None
    return str(ligne[0]) if ligne else None


def classer_issue(resume: dict[str, Any]) -> str:
    """`defi_affiche` (signe `defi`), `bloque` (tout autre signe d'alerte : 403 sans défi, 429, hors site…) ou
    `passe_sans_defi` (aucune alerte : passe terminée ou limitée)."""
    arret = resume.get("arret")
    if not arret:
        return "passe_sans_defi"
    return "defi_affiche" if arret.get("signe") == "defi" else "bloque"


def classer_type_defi(resume: dict[str, Any]) -> str:
    """Le type du défi, d'après ce que Wisp écrit dans l'alerte. Wisp ne garde pas le corps de la page : seuls les mots
    de l'alerte sont lus (« interstitial », « device »). Un défi sans ces mots : `defi_a_classer` (à confirmer à l'œil).
    Un refus qui n'est pas un défi (403 sans page de défi, 429, 503…) : `blocage_dur`. Rien : `aucun`."""
    arret = resume.get("arret")
    if not arret:
        return "aucun"
    texte = f"{arret.get('detail', '')}".lower()
    if arret.get("signe") != "defi":
        return "blocage_dur"
    if "device" in texte:
        return "device_check"
    if "interstitial" in texte:
        return "interstitiel"
    return "defi_a_classer"


def lire_run(sortie: Path) -> dict[str, Any]:
    """Tout ce que le run dit de lui-même : issue, type, rang. Sans `resume.json` : issue `erreur`, rang vide.

    `rang_page` : le rang, parmi toutes les pages lues du run (listes et fiches), de la page où l'alerte est tombée =
    pages lues avant elle + 1 (la page d'alerte n'est jamais comptée comme lue : Wisp la remet en file). Sans alerte :
    vide (le run est « censuré » : aucun défi sur `pages_lues` pages). `rang_fiche` : idem parmi les seules fiches,
    quand la page d'alerte est une fiche (vide sinon)."""
    fichier = trouver_resume(sortie)
    vide = {
        "issue": "erreur", "type_defi": "aucun", "signe": "", "detail": "", "statut_http": None, "adresse_alerte": "",
        "rang_page": None, "rang_fiche": None, "pages_lues": None,
    }  # fmt: skip
    if fichier is None:
        return vide
    try:
        resume = json.loads(fichier.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return vide
    pages = resume.get("pages") or {}
    lues = int(pages.get("faites", 0)) + int(pages.get("echecs", 0))
    arret = resume.get("arret") or None
    sortie_run: dict[str, Any] = {
        "issue": classer_issue(resume),
        "type_defi": classer_type_defi(resume),
        "signe": (arret or {}).get("signe", ""),
        "detail": (arret or {}).get("detail", ""),
        "statut_http": (arret or {}).get("statut"),
        "adresse_alerte": (arret or {}).get("adresse", ""),
        "pages_lues": lues,
        "rang_page": None,
        "rang_fiche": None,
    }
    if arret:
        sortie_run["rang_page"] = lues + 1
        type_page = _type_de_la_page(sortie, resume.get("passe"), arret.get("adresse"))
        if type_page == "fiche":
            sortie_run["rang_fiche"] = int((pages.get("par_type") or {}).get("fiche", 0)) + 1
    return sortie_run


# ── Lancement d'un run ───────────────────────────────────────────────────────────────────────────────────────────────


def commande_run(
    recette: Path, sortie: Path, bras: str, *, pages_max: int, moteur: str | None, godmode: bool = False
) -> list[str]:
    """La commande `wisp recolte lancer` d'un run, la même aux deux bras sauf `--lecture-humaine` (le levier).
    `godmode` : retire `--robots` et ajoute `--godmode`, aux deux bras ; `--defis non` reste (règle : aucun solveur
    de CAPTCHA ni forge de jeton)."""
    commande = [
        *COMMANDE_WISP, "recolte", "lancer", str(recette),
        "--sortie", str(sortie),
        "--pages-max", str(pages_max),
        "--defis", "non",  # on MESURE : jamais un clic sur un défi (règle : aucun solveur de CAPTCHA ni forge de jeton)
        "--sans-memoire",  # rien appris d'un run à l'autre : seul le levier change
        "--sans-modele",
        "--robots",  # robots.txt respecté (la recette le demande aussi ; ceinture et bretelles)
    ]  # fmt: skip
    if godmode:
        commande.remove("--robots")
        commande.append("--godmode")
    if moteur:
        commande += ["--moteur", moteur]
    if bras == "levier":
        commande.append("--lecture-humaine")
    return commande


def verifier_cible(recette: Path) -> list[str]:
    """Les hôtes de la recette ; refus si l'un n'est ni la cible C3 ni local (faux site des tests)."""
    import yaml

    contenu = yaml.safe_load(recette.read_text(encoding="utf-8")) or {}
    hotes = [str(h).lower() for h in contenu.get("hotes") or []]
    if not hotes:
        raise Refus(f"{recette} : aucun hôte dans la recette")
    hors = [h for h in hotes if h != HOTE_CIBLE and h not in HOTES_LOCAUX]
    if hors:
        raise Refus(f"hôte hors de la cible C3 ({HOTE_CIBLE}) : {', '.join(hors)}. Rien n'est lancé.")
    if not str(contenu.get("autorisation", "")).strip() and any(h == HOTE_CIBLE for h in hotes):
        raise Refus(
            f"{recette} : la cible C3 exige une ligne `autorisation` "
            "(règle : une recette hors de chez nous porte une ligne `autorisation`)"
        )
    return hotes


def recette_avec_depart(recette: Path, depart: str, dossier: Path) -> Path:
    """Une copie de la recette dont la page de départ est `depart` (même hôte que la recette), écrite dans la série."""
    import yaml

    contenu = yaml.safe_load(recette.read_text(encoding="utf-8"))
    hote = (urlsplit(depart).hostname or "").lower()
    if hote not in [str(h).lower() for h in contenu.get("hotes") or []]:
        raise Refus(f"--depart : l'hôte « {hote} » n'est pas un hôte de la recette")
    texte = recette.read_text(encoding="utf-8")
    nouveau, n = re.subn(r"(depart:\s*\n\s*- \{url: )'[^']*'", rf"\1'{depart}'", texte, count=1)
    if n != 1:
        raise Refus("--depart : la ligne `depart` de la recette n'a pas la forme attendue (`- {url: '…', type: …}`)")
    cible = dossier / recette.name
    cible.write_text(nouveau, encoding="utf-8")
    return cible


def detecter_ip(delai_s: float = 5.0, adresse: str = SERVICE_IP) -> str:
    """L'IP de sortie de cette machine (un seul GET vers un service d'écho d'adresse), « inconnue » si ça échoue."""
    try:
        with urllib.request.urlopen(adresse, timeout=delai_s) as r:  # noqa: S310 — adresse fixe https
            valeur = r.read(100).decode("ascii", "replace").strip()
    except (OSError, ValueError):
        return "inconnue"
    return valeur if re.fullmatch(r"[0-9a-fA-F:.]{3,45}", valeur) else "inconnue"


def lancer_run(commande: Sequence[str], sortie: Path, delai_s: float) -> int:
    """Lance la commande ; son affichage va dans `journal.txt` du run. Rend le code de sortie (-1 : délai dépassé)."""
    sortie.mkdir(parents=True, exist_ok=True)
    with (sortie / "journal.txt").open("w", encoding="utf-8") as journal:
        try:
            return subprocess.run(  # noqa: S603
                list(commande), stdout=journal, stderr=subprocess.STDOUT, timeout=delai_s, cwd=RACINE, check=False
            ).returncode
        except subprocess.TimeoutExpired:
            journal.write(f"\n[c3_datadome] délai de {delai_s:g} s dépassé : commande tuée\n")
            return -1


# ── Relevé ───────────────────────────────────────────────────────────────────────────────────────────────────────────


class Releve:
    """Le relevé d'une série : une ligne par run, écrite et vidée tout de suite (un arrêt en route ne perd rien)."""

    def __init__(self, dossier: Path) -> None:
        self.dossier = dossier
        self.csv = dossier / "releve.csv"
        self.jsonl = dossier / "releve.jsonl"

    def ajouter(self, ligne: dict[str, Any]) -> None:
        self.dossier.mkdir(parents=True, exist_ok=True)
        neuf = not self.csv.is_file()
        with self.csv.open("a", encoding="utf-8", newline="") as f:
            ecrivain = csv.DictWriter(f, fieldnames=COLONNES, extrasaction="ignore")
            if neuf:
                ecrivain.writeheader()
            ecrivain.writerow({k: ("" if ligne.get(k) is None else ligne.get(k)) for k in COLONNES})
        with self.jsonl.open("a", encoding="utf-8") as f:
            f.write(json.dumps(ligne, ensure_ascii=False) + "\n")

    def lignes(self) -> list[dict[str, Any]]:
        if not self.jsonl.is_file():
            return []
        return [json.loads(x) for x in self.jsonl.read_text(encoding="utf-8").splitlines() if x.strip()]


def horodatage() -> str:
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def plan_des_runs(bras: Sequence[str], n: int, ordre: str) -> list[tuple[str, int]]:
    """(bras, n° de répétition) dans l'ordre de passage. `base-puis-levier` : tous les runs d'un bras, puis ceux de
    l'autre (protocole du chantier). `alterne` : base, levier, base, levier… (la dérive du site ou de l'IP pèse alors
    autant sur les deux bras)."""
    if ordre == "alterne" and len(bras) == 2:
        return [(b, i) for i in range(1, n + 1) for b in bras]
    return [(b, i) for b in bras for i in range(1, n + 1)]


MESSAGE_MEME_IP = (
    "Même IP que le run précédent : bascule ton 4G (mode avion ON puis OFF) pour une IP fraîche, "
    "puis relance la même commande."
)


def _exiger_ip_fraiche(ip_run: str, precedente: str | None, meme_ip_ok: bool) -> None:
    """Refus (avant toute requête) si l'IP du run est celle du run précédent de la série : deux runs sur la même IP ne
    sont pas indépendants (la réputation DataDome s'accumule). Pas de précédent : jamais refusé. Une IP « inconnue »
    ne se compare pas : refusée aussi (on ne peut pas dire qu'elle est fraîche), sauf `--meme-ip-ok`."""
    if precedente is None or meme_ip_ok:
        return
    if ip_run == "inconnue" or precedente == "inconnue":
        raise Refus(
            "IP illisible (service d'écho injoignable, ou --ip aucune) : impossible de dire si elle est fraîche. "
            "Rétablis la connexion, ou passe --meme-ip-ok si tu sais l'IP fraîche."
        )
    if ip_run == precedente:
        raise Refus(f"{MESSAGE_MEME_IP} (IP {ip_run}) Pour des runs très espacés sur une même IP : --meme-ip-ok.")


def noter_ordre_reel(dossier: Path, bras: str, repetition: int) -> None:
    """Ajoute le run joué à `ordre_reel` de `serie.json` : l'ordre réel de passage, même d'une reprise."""
    fichier = dossier / "serie.json"
    if not fichier.is_file():
        return
    contenu = json.loads(fichier.read_text(encoding="utf-8"))
    contenu.setdefault("ordre_reel", []).append(f"{bras}-{repetition:02d}")
    fichier.write_text(json.dumps(contenu, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _controler_godmode_de_la_serie(dossier: Path, godmode: bool) -> None:
    """Une série reprise garde le `godmode` de son `serie.json` : mélanger deux protocoles fausserait la mesure."""
    fichier = dossier / "serie.json"
    if not fichier.is_file():
        return
    ancien = bool(json.loads(fichier.read_text(encoding="utf-8")).get("godmode", False))
    if ancien != godmode:
        raise Refus(
            f"la série {dossier.name} a été lancée {'avec' if ancien else 'sans'} --godmode : la reprendre "
            f"{'avec' if godmode else 'sans'} mélangerait deux protocoles (autre nom de série, ou même réglage)"
        )


def executer_serie(
    *,
    recette: Path,
    dossier: Path,
    bras: Sequence[str] = BRAS,
    n: int = N_PAR_DEFAUT,
    ordre: str = "alterne",
    pages_max: int = PAGES_MAX_PAR_DEFAUT,
    moteur: str | None = None,
    ip: str = "auto",
    pause_s: float = PAUSE_PAR_DEFAUT_S,
    delai_run_s: float = DELAI_RUN_PAR_DEFAUT_S,
    demander_type: bool = False,
    a_blanc: bool = False,
    godmode: bool = False,
    meme_ip_ok: bool = False,
    lanceur: Callable[[Sequence[str], Path, float], int] = lancer_run,
    detecteur_ip: Callable[[], str] = detecter_ip,
    dormir: Callable[[float], None] = time.sleep,
    ecran: Callable[[str], None] = print,
    questionner: Callable[[str], str] = input,
) -> list[dict[str, Any]]:
    """Joue la série et rend les lignes du relevé. Un run déjà dans le relevé (même bras, même répétition) n'est pas
    rejoué : relancer la même commande reprend là où elle s'est arrêtée."""
    hotes = verifier_cible(recette)
    _controler_godmode_de_la_serie(dossier, godmode)
    releve = Releve(dossier)
    deja = {(x["bras"], x["repetition"]) for x in releve.lignes()}
    runs = [r for r in plan_des_runs(bras, n, ordre) if r not in deja]
    serie = dossier.name
    ecran(
        f"Série {serie} : {len(runs)} run(s) à jouer ({', '.join(bras)}), {n} par bras, ordre {ordre}, hôtes {hotes}."
    )
    if not a_blanc:
        dossier.mkdir(parents=True, exist_ok=True)
        ecrire_serie(dossier, recette, bras, n, ordre, pages_max, moteur, pause_s, godmode)
    lignes: list[dict[str, Any]] = []
    for position, (nom_bras, repetition) in enumerate(runs):
        sortie = dossier / f"{nom_bras}-{repetition:02d}"
        commande = commande_run(recette, sortie, nom_bras, pages_max=pages_max, moteur=moteur, godmode=godmode)
        if a_blanc:
            ecran(f"[à blanc] {nom_bras} {repetition:02d} : {' '.join(commande)}")
            continue
        ip_run = detecteur_ip() if ip == "auto" else ip
        precedent = releve.lignes()[-1]["ip"] if releve.lignes() else None
        _exiger_ip_fraiche(ip_run, precedent, meme_ip_ok)
        if position > 0 and pause_s > 0:
            ecran(f"Pause de {pause_s:g} s avant le run suivant (ne pas chauffer l'IP).")
            dormir(pause_s)
        debut = horodatage()
        t0 = time.monotonic()
        ecran(f"Run {nom_bras} {repetition:02d} (IP {ip_run}) : {' '.join(commande)}")
        code = lanceur(commande, sortie, delai_run_s)
        lu = lire_run(sortie)
        ligne = {
            "serie": serie, "run": len(releve.lignes()) + 1, "bras": nom_bras, "repetition": repetition,
            "horodatage_debut": debut, "horodatage_fin": horodatage(), "duree_s": round(time.monotonic() - t0, 1),
            "ip": ip_run, "lecture_humaine": nom_bras == "levier", **lu, "type_defi_confirme": "",
            "code_sortie": code, "dossier": str(sortie),
        }  # fmt: skip
        if code == -1:
            ligne["issue"], ligne["detail"] = "erreur", "délai dépassé (commande tuée)"
        if demander_type and ligne["issue"] in ("defi_affiche", "bloque"):
            reponse = questionner(
                f"Type de défi vu à l'écran ? [s]urimpression [i]nterstitiel [d]evice_check [b]locage_dur, "
                f"Entrée = ne pas dire (Wisp dit : {ligne['type_defi']}) : "
            )
            ligne["type_defi_confirme"] = RACCOURCIS_TYPE.get(reponse.strip().lower()[:1], "")
        releve.ajouter(ligne)
        lignes.append(ligne)
        noter_ordre_reel(dossier, nom_bras, repetition)
        ecran(
            f"  → {ligne['issue']}, rang de page {ligne['rang_page']}, type {ligne['type_defi']}, "
            f"{ligne['pages_lues']} page(s) lue(s), code {code}, {ligne['duree_s']} s"
        )
    return lignes


def ecrire_serie(
    dossier: Path,
    recette: Path,
    bras: Sequence[str],
    n: int,
    ordre: str,
    pages_max: int,
    moteur: str | None,
    pause_s: float,
    godmode: bool = False,
) -> None:
    """Les réglages de la série, pour la refaire à l'identique (jamais écrasés : une série reprise garde les siens)."""
    fichier = dossier / "serie.json"
    if fichier.is_file():
        return
    fichier.write_text(
        json.dumps(
            {
                "serie": dossier.name,
                "cree": horodatage(),
                "recette": str(recette),
                "recette_sha256": hashlib.sha256(recette.read_bytes()).hexdigest(),
                "cible": HOTE_CIBLE,
                "bras": list(bras),
                "repetitions_par_bras": n,
                "ordre": ordre,
                "ordre_reel": [],  # rempli au fil des runs (`noter_ordre_reel`)
                "ip_fraiche_exigee": True,
                "pages_max": pages_max,
                "moteur": moteur,
                "pause_s": pause_s,
                "levier": "--lecture-humaine (option C2) ; rien d'autre ne change entre les deux bras",
                "godmode": godmode,
                "constantes": [
                    "--defis non",
                    "--sans-memoire",
                    "--sans-modele",
                    "--godmode" if godmode else "--robots",
                ],
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )


# ── Bilan : comparer les deux bras ───────────────────────────────────────────────────────────────────────────────────


def pages_par_bras(lignes: Sequence[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Par bras : « pages tenues avant blocage » de chaque run = ses pages lues (la page de défi n'est jamais comptée
    comme lue). Un run sans blocage est « censuré » : il garde ses pages lues (c'est une borne basse : il aurait
    tenu au moins autant) et n'est PAS exclu ; leur nombre est dit à part. Un run en erreur n'est pas compté."""
    sorties: dict[str, dict[str, Any]] = {}
    for b in BRAS:
        pages: list[int] = []
        censures = erreurs = 0
        for x in lignes:
            if x["bras"] != b:
                continue
            if x["issue"] == "erreur":
                erreurs += 1
                continue
            if x["issue"] == "passe_sans_defi":
                censures += 1
            pages.append(int(x.get("pages_lues") or 0))
        sorties[b] = {"pages": pages, "censures": censures, "erreurs": erreurs}
    return sorties


def test_de_permutation(
    a: Sequence[float], b: Sequence[float], *, graine: int = 1, tirages: int = 200_000
) -> dict[str, float]:
    """Test de permutation sur la différence des moyennes (levier − base) : exact si les groupes sont petits, sinon par
    tirages. Rend la différence observée et les p-valeurs (levier > base, et bilatérale)."""
    observe = statistics.fmean(b) - statistics.fmean(a)
    tout = list(a) + list(b)
    k = len(b)
    n = len(tout)
    differences: list[float] = []
    total = sum(tout)
    from math import comb

    if comb(n, k) <= tirages:
        for idx in itertools.combinations(range(n), k):
            somme_b = sum(tout[i] for i in idx)
            differences.append(somme_b / k - (total - somme_b) / (n - k))
    else:
        hasard = random.Random(graine)
        for _ in range(tirages):
            echantillon = hasard.sample(range(n), k)
            somme_b = sum(tout[i] for i in echantillon)
            differences.append(somme_b / k - (total - somme_b) / (n - k))
    eps = 1e-9
    return {
        "difference_moyennes": observe,
        "p_levier_superieur": sum(d >= observe - eps for d in differences) / len(differences),
        "p_bilateral": sum(abs(d) >= abs(observe) - eps for d in differences) / len(differences),
    }


def resumer(lignes: Sequence[dict[str, Any]]) -> str:
    """Le texte du bilan : pages tenues avant blocage par bras (médiane, dispersion, censurés), recouvrement, test."""
    par_bras = pages_par_bras(lignes)
    sortie = [
        "Pages tenues avant blocage (plus haut = mieux ; un run sans blocage est censuré à ses pages lues)",
        "",
    ]
    for b in BRAS:
        r = par_bras[b]["pages"]
        if not r:
            sortie.append(f"{b:<7}: aucun run")
            continue
        etendue = f"min {min(r)}, max {max(r)}" + (f", écart type {statistics.stdev(r):.1f}" if len(r) > 1 else "")
        sortie.append(
            f"{b:<7}: {len(r)} run(s), pages {sorted(r)} | médiane {statistics.median(r):g}, moyenne "
            f"{statistics.fmean(r):.1f}, {etendue} | censurés (sans blocage) : {par_bras[b]['censures']} sur {len(r)}, "
            f"en erreur : {par_bras[b]['erreurs']}"
        )
    a, b = par_bras["base"]["pages"], par_bras["levier"]["pages"]
    if a and b:
        recouvre = not (min(b) > max(a) or min(a) > max(b))
        t = test_de_permutation(a, b)
        sortie += [
            "",
            f"Distributions qui se recouvrent : {'oui' if recouvre else 'NON (séparées)'}",
            f"Différence des moyennes (levier − base) : {t['difference_moyennes']:+.2f} page(s)",
            f"Permutation : p = {t['p_levier_superieur']:.3f} (levier plus haut), "
            f"p = {t['p_bilateral']:.3f} (bilatéral)",
        ]
        censures = par_bras["base"]["censures"] + par_bras["levier"]["censures"]
        if censures:
            sortie.append(
                f"Attention : {censures} run(s) censuré(s) (aucun blocage) : leurs pages sont des bornes basses, "
                "l'écart réel peut être plus grand ; ne pas lire la moyenne comme un rang de blocage."
            )
        sortie += [
            "",
            "Un gain n'est retenu que s'il sort du bruit : distributions séparées, ou p bas (6 à 10 points par bras).",
            "Une seule condition (un site, une période) ne prouve rien : garder le relevé, ne pas conclure seul.",
        ]
    return "\n".join(sortie)


# ── Ligne de commande ────────────────────────────────────────────────────────────────────────────────────────────────


def construire_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    actions = p.add_subparsers(dest="action", required=True)
    lancer = actions.add_parser("lancer", help="jouer la série A/B (runs alternés, IP fraîche à chaque run)")
    lancer.add_argument(
        "--recette", type=Path, default=RECETTE_PAR_DEFAUT, help="défaut : exemples/c3-datadome-bounty.yaml"
    )
    lancer.add_argument(
        "--depart", metavar="URL", help="remplace la page de départ de la recette (copie dans la série)"
    )
    lancer.add_argument(
        "--serie", metavar="NOM", help="nom de la série (défaut : date et heure) ; la reprendre = mêmes runs sautés"
    )
    lancer.add_argument("--bras", choices=(*BRAS, "les-deux"), default="les-deux")
    lancer.add_argument(
        "-n",
        "--repetitions",
        type=int,
        default=N_PAR_DEFAUT,
        help=f"par bras (défaut {N_PAR_DEFAUT}, de 6 à 10 conseillé)",
    )
    lancer.add_argument(
        "--ordre",
        choices=("base-puis-levier", "alterne"),
        default="alterne",
        help="défaut alterne : base, levier, base, levier… (la dérive du site pèse autant sur les deux bras)",
    )
    lancer.add_argument(
        "--meme-ip-ok",
        action="store_true",
        help="ne pas refuser deux runs de suite sur la même IP (runs très espacés) ; sinon : bascule la 4G entre runs",
    )
    lancer.add_argument(
        "--pages-max", type=int, default=PAGES_MAX_PAR_DEFAUT, help="pages lues au plus par run (faible volume)"
    )
    lancer.add_argument(
        "--moteur", choices=("http", "navigateur", "auto"), help="défaut : celui de la recette (navigateur)"
    )
    lancer.add_argument(
        "--ip",
        default="auto",
        metavar="IP|auto|aucune",
        help="IP de sortie à noter ; auto = un GET vers un service d'écho",
    )
    lancer.add_argument(
        "--pause", type=float, default=PAUSE_PAR_DEFAUT_S, metavar="S", help="secondes entre deux runs (défaut 300)"
    )
    lancer.add_argument(
        "--delai-run",
        type=float,
        default=DELAI_RUN_PAR_DEFAUT_S,
        metavar="S",
        help="un run plus long est tué (défaut 1800)",
    )
    lancer.add_argument(
        "--demander-type",
        action="store_true",
        help="demander à l'écran le type de défi vu (surimpression, interstitiel…)",
    )
    lancer.add_argument(
        "--godmode",
        action="store_true",
        help="DANGER  : retire --robots et passe --godmode à Wisp (robots.txt, rythme, plafonds, abandons mous "
        "levés ; défis toujours --defis non, aucun solveur). Noté dans serie.json ; passe un robots.txt `Disallow: /`",
    )
    lancer.add_argument("--a-blanc", action="store_true", help="afficher les commandes sans rien lancer ni écrire")
    bilan = actions.add_parser("bilan", help="comparer les deux bras d'une série")
    bilan.add_argument("serie", type=Path, help="le dossier de la série, ou son releve.jsonl")
    return p


def main(argv: Sequence[str] | None = None) -> int:
    args = construire_parser().parse_args(argv)
    try:
        if args.action == "bilan":
            fichier = args.serie / "releve.jsonl" if args.serie.is_dir() else args.serie
            lignes = Releve(fichier.parent).lignes() if fichier.name == "releve.jsonl" else []
            if not lignes:
                print(f"Relevé vide ou absent : {fichier}", file=sys.stderr)
                return 2
            print(resumer(lignes))
            return 0
        if args.repetitions < 1:
            raise Refus("-n : au moins 1 répétition par bras")
        if args.pages_max < 1:
            raise Refus("--pages-max : au moins 1")
        nom = args.serie or datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", nom):
            raise Refus("--serie : lettres, chiffres, `.`, `_` et `-` seulement")
        dossier = SORTIES / nom
        recette = args.recette
        if args.depart:
            verifier_cible(recette)
            if not args.a_blanc:
                dossier.mkdir(parents=True, exist_ok=True)
                recette = recette_avec_depart(recette, args.depart, dossier)
        executer_serie(
            recette=recette,
            dossier=dossier,
            bras=BRAS if args.bras == "les-deux" else (args.bras,),
            n=args.repetitions,
            ordre=args.ordre,
            pages_max=args.pages_max,
            moteur=args.moteur,
            ip="inconnue" if args.ip == "aucune" else args.ip,
            pause_s=args.pause,
            delai_run_s=args.delai_run,
            demander_type=args.demander_type,
            a_blanc=args.a_blanc,
            godmode=args.godmode,
            meme_ip_ok=args.meme_ip_ok,
        )
    except Refus as erreur:
        print(f"Refus : {erreur}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
