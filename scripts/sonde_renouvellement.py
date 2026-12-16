#!/usr/bin/env python
"""Sonde : le test des 15 pages / 3 Chrome et son journal d'étapes (`wisp.moteur`).

Rejoue le scénario de `tests/test_renouvellement_navigateur.py` :
`test_quinze_pages_avec_trois_chrome_ne_dorment_pas_30_secondes` — faux site local (12 annonces, 5 par page,
aucun réseau hors du poste), 3 identités (`nav-1,nav-2,nav-3`, un vrai Chrome chacune), `--pages-visite 5`,
et le plan de lecture que le test pose (`LECTURE_PARTAGEE` : durées nulles, aucun retour ni relecture aléatoires).
Les identités vivent en **fils** (`partagee.EN_FILS = True`) au lieu de processus : le journal `wisp.moteur`
est alors lu dans ce processus et chaque étape y est comptée.

    .venv/bin/python scripts/sonde_renouvellement.py            # une passe
    .venv/bin/python scripts/sonde_renouvellement.py --passes 3

Une passe imprime : sa durée, les pages faites, les lectures et sessions du journal (compte, durées des étapes
`goto`, `interaction`, `interaction_defi`, `défis`, `statut`, `fermeture_contexte`, `fermeture_navigateur`,
`fermeture_pilote`), et le résumé de la passe (`lecture_humaine`, `lancement`). Le journal `wisp.moteur` est
réglé en `debug` pendant toute la sonde. Rien n'est écrit dans un dépôt : les dossiers (identités, état, sortie,
mémoire, méthodes, modèles) sont temporaires sous `--dossier` (défaut : `$TMPDIR` ou `/tmp`).
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

RACINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RACINE / "tests"))


class Journal(logging.Handler):
    """Le journal `wisp.moteur` en `debug` : chaque lecture, session, ouverture et fermeture, comptée par étape."""

    def __init__(self) -> None:
        super().__init__(level=logging.DEBUG)
        self.lectures: list[dict[str, float]] = []
        self.adresses: list[str] = []  # l'adresse de chaque lecture (une relue est comptée deux fois)
        self.sessions: list[dict[str, float]] = []
        self.ouvertures: list[dict[str, float]] = []
        self.fermetures: list[dict[str, float]] = []
        self.autres: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        if record.name != "wisp.moteur":
            return
        message = record.getMessage()
        for debut, cible in (
            ("moteur : lecture de ", self.lectures),
            ("moteur : nouvelle session en ", self.sessions),
            ("moteur : ouverture en ", self.ouvertures),
            ("moteur : fermeture en ", self.fermetures),
        ):
            if debut in message:
                cible.append(_etapes(message))
                if cible is self.lectures:
                    self.adresses.append(message[len(debut) :].split(" en ")[0])
                return
        self.autres.append(message)

    @staticmethod
    def somme(etapes: list[dict[str, float]]) -> dict[str, float]:
        total: dict[str, float] = {}
        for durees in etapes:
            for nom, duree in durees.items():
                total[nom] = total.get(nom, 0.0) + duree
        return total


def _etapes(message: str) -> dict[str, float]:
    """Les étapes d'une ligne du journal : `… en 123 ms (goto 8 ms, interaction 6900 ms, …)` → {nom: ms}."""
    debut = message.rfind("(")
    fin = message.rfind(")")
    if debut < 0 or fin < debut:
        return {}
    durees: dict[str, float] = {}
    for morceau in message[debut + 1 : fin].split(", "):
        nom, _, reste = morceau.partition(" ")
        nombre = reste.replace(" ms", "").strip()
        try:
            durees[nom] = float(nombre)
        except ValueError:
            continue
    return durees


def _dire(nom: str, etapes: list[dict[str, float]], journal: Journal) -> None:
    if not etapes:
        print(f"  {nom} : aucune")
        return
    total = journal.somme(etapes)
    par_etape = ", ".join(f"{etape} {duree:.0f} ms" for etape, duree in sorted(total.items(), key=lambda e: -e[1]))
    print(f"  {nom} : {len(etapes)}, total {sum(sum(d.values()) for d in etapes) / 1000:.1f} s ({par_etape})")


def une_passe(dossier: Path, journal: Journal) -> dict[str, Any] | None:
    """Une passe du test (15 pages, 3 Chrome), dans un dossier `dossier` (identités, état, sortie)."""
    from site_factice import SiteFactice

    from wisp import cli
    from wisp.cli.recolte import partagee
    from wisp.lecture import LectureHumaine

    os.environ["WISP_IDENTITES"] = str(dossier / "identites")
    os.environ["WISP_MEMOIRE"] = str(dossier / "memoire")
    os.environ["WISP_METHODES"] = str(dossier / "methodes")
    os.environ["WISP_MODELES"] = str(dossier / "modeles")
    os.environ["WISP_MISSIONS"] = str(dossier / "missions")
    os.environ["WISP_CACHE_ROBOTS"] = str(dossier / "cache-robots")
    os.environ["WISP_CACHE_MACHINE"] = str(dossier / "cache-machine")
    dossier.mkdir(parents=True, exist_ok=True)
    partagee.EN_FILS = True
    partagee.LECTURE_PARTAGEE = LectureHumaine(duree_s=(0.0, 0.0, 0.0), p_retour=0.0, p_revoir=0.0)
    before = (
        len(journal.lectures),
        len(journal.sessions),
        len(journal.ouvertures),
        len(journal.fermetures),
        len(journal.adresses),
    )
    avant_autres = len(journal.autres)
    with SiteFactice(annonces=12, par_page=5) as site:
        (dossier / "recette.yaml").write_text(site.recette(extra="rythme: libre"), encoding="utf-8")
        debut = time.perf_counter()
        code = cli.main(
            [
                "recolte", "lancer", str(dossier / "recette.yaml"), "--sortie", str(dossier / "sortie"),
                "--moteur", "navigateur", "--identites", "nav-1,nav-2,nav-3",
                "--pages-visite", "5", "--ecart", "0.001", "--plage", "0-24",
            ]
        )  # fmt: skip
        secondes = time.perf_counter() - debut
    import json

    resume = json.loads((dossier / "sortie" / "passe-001" / "resume.json").read_text(encoding="utf-8"))
    print(f"\n15 pages, 3 Chrome : {secondes:.1f} s, code {code}")
    print(f"  pages faites : {resume['pages']['faites']}, enregistrements : {resume['enregistrements']}")
    print(f"  lecture_humaine (dernière visite) : {resume.get('lecture_humaine')}")
    print(f"  lancement (dernière visite) : {resume.get('lancement')}")
    for nom, identite in (resume.get("identites") or {}).items():
        print(f"  identité {nom} : {identite.get('lues')} page(s), {identite.get('visites')} visite(s)")
    apres = (
        len(journal.lectures),
        len(journal.sessions),
        len(journal.ouvertures),
        len(journal.fermetures),
        len(journal.adresses),
    )
    lectures = journal.lectures[before[0] : apres[0]]
    sessions = journal.sessions[before[1] : apres[1]]
    ouvertures = journal.ouvertures[before[2] : apres[2]]
    fermetures = journal.fermetures[before[3] : apres[3]]
    adresses = journal.adresses[before[4] : apres[4]]
    distinctes = sorted(set(adresses))
    print("  journal du moteur :")
    print(
        f"    adresses lues : {len(adresses)} lecture(s) pour {len(distinctes)} adresse(s) distincte(s) "
        f"({len(adresses) - len(distinctes)} relue(s))"
    )
    _dire("lectures", lectures, journal)
    if lectures:
        durees = sorted(sum(d.values()) for d in lectures)
        print(
            f"    par lecture : min {durees[0]:.0f} ms, médiane {durees[len(durees) // 2]:.0f} ms, "
            f"max {durees[-1]:.0f} ms"
        )
    _dire("sessions", sessions, journal)
    _dire("ouvertures", ouvertures, journal)
    _dire("fermetures", fermetures, journal)
    if journal.autres[avant_autres:]:  # pragma: no cover — rien d'autre attendu
        print(f"  autres lignes : {len(journal.autres) - avant_autres} ({journal.autres[avant_autres:][:3]})")
    return {
        "secondes": round(secondes, 2),
        "code": code,
        "pages_faites": resume["pages"]["faites"],
        "lectures": len(lectures),
        "sessions": len(sessions),
        "fermetures": len(fermetures),
        "etapes_lecture_ms": journal.somme(lectures),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--passes", type=int, default=1, help="nombre de passes (défaut : 1)")
    parser.add_argument("--dossier", type=Path, default=None, help="dossier de travail (défaut : temporaire)")
    args = parser.parse_args()
    logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    journal = Journal()
    logging.getLogger("wisp.moteur").addHandler(journal)
    logging.getLogger("wisp.moteur").setLevel(logging.DEBUG)
    base = args.dossier or Path(
        tempfile.mkdtemp(prefix="wisp-sonde-renouvellement-", dir=os.environ.get("PYTEST_DEBUG_TEMPROOT") or None)
    )
    base.mkdir(parents=True, exist_ok=True)
    print(f"dossier : {base}")
    for numero in range(1, args.passes + 1):
        print(f"\n=== passe {numero} ===")
        une_passe(base / f"passe-{numero}", journal)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
