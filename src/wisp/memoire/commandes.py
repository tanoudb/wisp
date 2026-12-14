"""Le travail des commandes `wisp memoire` : voir, qualite, geler, oublier, exporter, juger.

`cli.memoire` lit les arguments et affiche ; ce module rend des données (des dictionnaires prêts pour JSON,
ou des lignes JSON Lines). Une entrée invalide lève `MemoireRefusee` (ou `InstantaneRefuse`) : code de sortie 2.

Lecture : la mémoire partagée est ouverte en lecture seule (rien n'est créé quand elle n'existe pas encore). Seuls
`geler` et `oublier` l'écrivent. Les épisodes d'une passe sensible ne sortent jamais par `exporter` sans
`--sensible <identifiant>`, et seulement depuis la mémoire privée de cette mission.
"""

from __future__ import annotations

import json
import re
import sqlite3
import time
from collections import Counter
from collections.abc import Iterator
from dataclasses import asdict, dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any

from ..hotes import normaliser
from ..ia.juge import evaluer
from ..ia.temoins import FrequenceGlobale, FrequenceHote
from . import NOM_PARTAGEE, base, racine
from .faits import faits
from .instantanes import (
    InstantaneRefuse,
    episode_de_dict,
    episode_en_dict,
    lire_decisions,
    lire_episodes,
    lire_manifeste,
)
from .instantanes import geler as geler_instantane
from .instantanes import oublier as oublier_instantanes
from .qualite import Filtres, _incompletes, _trajectoires, rapport
from .schema import SOURCES, Episode, valider

FORMATS = ("episodes", "sequences", "decisions")
IDENTIFIANT_SENSIBLE = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}")


class MemoireRefusee(ValueError):
    """Une entrée invalide pour une commande `wisp memoire` (date illisible, instantané absent, jugement refusé…)."""


# ── Ouverture ────────────────────────────────────────────────────────
def _partagee() -> Path:
    return racine() / NOM_PARTAGEE


def _lire(chemin: Path | None = None) -> sqlite3.Connection:
    """La mémoire en lecture seule ; une mémoire qui n'existe pas encore est vide (rien n'est créé sur le disque)."""
    chemin = chemin or _partagee()
    if chemin.is_file():
        return base.ouvrir(chemin, lecture_seule=True)
    return base.ouvrir(Path(":memory:"))


def date_en_horodatage(texte: str | None, option: str) -> float | None:
    """`AAAA-MM-JJ` ou une date-heure ISO 8601 (heure locale si sans fuseau) → secondes depuis l'époque."""
    if texte is None:
        return None
    try:
        return datetime.fromisoformat(texte).timestamp()
    except ValueError:
        raise MemoireRefusee(f"{option} : une date AAAA-MM-JJ ou AAAA-MM-JJTHH:MM attendue, pas {texte!r}") from None


def filtres(
    sources: list[str] | None = None,
    hotes: list[str] | None = None,
    depuis: str | None = None,
    jusqu_a: str | None = None,
    missions: list[str] | None = None,
) -> Filtres:
    """Les filtres de la ligne de commande (chaque option peut être répétée)."""
    try:
        hotes_normalises = tuple(normaliser(h) for h in hotes or ())
    except ValueError as erreur:
        raise MemoireRefusee(f"--hote : {erreur}") from None
    return Filtres(
        sources=tuple(sources or ()),
        hotes=hotes_normalises,
        depuis=date_en_horodatage(depuis, "--depuis"),
        jusqu_a=date_en_horodatage(jusqu_a, "--jusqu-a"),
        missions=tuple(missions or ()),
    )


# ── voir ─────────────────────────────────────────────────────────────
def voir(hote: str, maintenant: float | None = None) -> dict[str, Any]:
    """Les effectifs d'un hôte, ses faits dérivés (par type de page et recette) et la dernière dérive mesurée."""
    try:
        h = normaliser(hote)
    except ValueError as erreur:
        raise MemoireRefusee(f"hôte : {erreur}") from None
    maintenant = time.time() if maintenant is None else maintenant
    con = _lire()
    try:
        choix = Filtres(hotes=(h,))
        clause, parametres = choix.sql()
        liste = list(base.lire_episodes(con, clause, parametres))
        cles = sorted({(e.type_page, e.empreinte_recette) for e in liste})
        vus = []
        for type_page, empreinte in cles:
            f = faits(con, None, h, type_page, empreinte, maintenant)
            if f is not None:
                d = asdict(f)
                d["crans_perdants"] = sorted(f.crans_perdants)
                vus.append({"type_page": type_page, "empreinte_recette": empreinte, **d})
        derive = rapport(con, choix).derive
    finally:
        con.close()
    return {
        "hote": h,
        "effectifs": {
            "total": len(liste),
            "par_source": dict(sorted(Counter(e.source for e in liste).items())),
            "par_action": dict(sorted(Counter(e.action for e in liste).items())),
            "par_issue": dict(sorted(Counter(str(e.issue) for e in liste).items())),
        },
        "faits": vus,
        "derive": derive,
    }


# ── qualite, geler, oublier ──────────────────────────────────────────
def qualite(choix: Filtres) -> dict[str, Any]:
    con = _lire()
    try:
        return rapport(con, choix).en_dict()
    finally:
        con.close()


def geler(nom: str, choix: Filtres, avec_incompletes: bool = False) -> dict[str, Any]:
    con = base.ouvrir(_partagee())
    try:
        return geler_instantane(con, nom, choix, avec_incompletes=avec_incompletes).en_dict()
    finally:
        con.close()


def oublier(hote: str | None = None, mission: str | None = None) -> dict[str, Any]:
    con = base.ouvrir(_partagee())
    try:
        return asdict(oublier_instantanes(con, hote=hote, mission=mission))
    finally:
        con.close()


# ── exporter ─────────────────────────────────────────────────────────
def _instantane(nom: str) -> list[Episode]:
    try:
        return lire_episodes(nom)
    except FileNotFoundError:
        raise MemoireRefusee(f"instantané « {nom} » introuvable") from None


def _sans_passes_sensibles(con: sqlite3.Connection) -> list[Episode]:
    sensibles = {p for (p,) in con.execute("SELECT passe FROM passes WHERE sensible = 1")}
    return [e for e in base.lire_episodes(con) if e.passe not in sensibles]


def _sequences(con: sqlite3.Connection | None, liste: list[Episode]) -> Iterator[dict[str, Any]]:
    """Une trajectoire par (identité, hôte, passe), ses épisodes ordonnés par `sequence`. Sans base (instantané dont la
    mémoire a disparu), la fin des passes n'est pas connue : seuls les trous et les issues manquantes comptent."""
    lue = con if con is not None else _lire(Path(":memory:"))
    try:
        rapport_incompletes, _ = _incompletes(lue, liste)
    finally:
        if con is None:
            lue.close()
    raisons = {(r["passe"], r["identite"], r["hote"]): r["raisons"] for r in rapport_incompletes}
    for (passe, identite, hote), groupe in sorted(
        _trajectoires(liste).items(), key=lambda c: (c[0][1], c[0][2], c[0][0])
    ):
        ordonnes = sorted(groupe, key=lambda e: (e.sequence, e.tentative, e.horodatage))
        motifs = [r for r in raisons.get((passe, identite, hote), []) if con is not None or r != "passe_sans_fin"]
        versions_obs = sorted({o.version for e in ordonnes for o in (e.observation_avant, e.observation_apres) if o})
        versions_schema = sorted({e.version_schema for e in ordonnes})
        yield {
            "identite": identite,
            "hote": hote,
            "passe": passe,
            "debut": min(e.horodatage for e in ordonnes),
            "fin": max(e.horodatage for e in ordonnes),
            "incomplete": bool(motifs),
            "raisons": motifs,
            "version_schema": versions_schema[0] if len(versions_schema) == 1 else versions_schema,
            "version_observation": (versions_obs[0] if len(versions_obs) == 1 else versions_obs) or None,
            "episodes": [episode_en_dict(e) for e in ordonnes],
        }


def exporter(instantane: str | None = None, format: str = "episodes", sensible: str | None = None) -> list[dict]:
    """Les objets à écrire en JSON Lines : des épisodes, ou des trajectoires (`sequences`).

    Source : l'instantané nommé, sinon la mémoire partagée sans aucune passe sensible ; avec `sensible`, la mémoire
    privée de cette mission seulement (jamais mêlée à un instantané)."""
    if format not in FORMATS:
        raise MemoireRefusee(f"--format : {' ou '.join(FORMATS)}")
    if sensible is not None and instantane is not None:
        raise MemoireRefusee("--sensible et --instantane : un instantané ne contient jamais d'épisode sensible")
    con: sqlite3.Connection | None
    if sensible is not None:
        if not IDENTIFIANT_SENSIBLE.fullmatch(sensible):
            raise MemoireRefusee("--sensible : l'identifiant de la mission (minuscules, chiffres, - et _)")
        chemin = racine() / "sensible" / f"{sensible}.sqlite3"
        if not chemin.is_file():
            raise MemoireRefusee(f"aucune mémoire privée pour la mission sensible « {sensible} »")
        con = _lire(chemin)
        liste = list(base.lire_episodes(con))
    elif instantane is not None:
        liste = _instantane(instantane)
        con = _lire() if _partagee().is_file() else None
    else:
        con = _lire()
        liste = _sans_passes_sensibles(con)
    try:
        if format == "decisions":
            if instantane is None:
                raise MemoireRefusee("--format decisions : avec --instantane (les décisions sortent d'un instantané)")
            return [asdict(d) for d in sorted(lire_decisions(instantane), key=lambda d: (d.horodatage, d.id))]
        if format == "episodes":
            return [episode_en_dict(e) for e in sorted(liste, key=lambda e: (e.horodatage, e.id))]
        return list(_sequences(con, liste))
    finally:
        if con is not None:
            con.close()


# ── importer (l'interface du laboratoire : du JSON Lines, rien d'autre) ──────────────────────────────
@dataclass
class BilanImport:
    lus: int = 0
    ecrits: int = 0
    doublons: int = 0
    refuses: list[str] = field(default_factory=list)


def importer(chemin: Path, *, source: str = "labo") -> BilanImport:
    """Importe un fichier JSON Lines d'épisodes (même format que `wisp memoire exporter`) dans la partition `banc`.

    Refuse la source `reel` (ligne ou option), tout épisode d'une mission sensible et tout épisode invalide ; ignore
    les doublons. N'ouvre aucune connexion réseau : le laboratoire écrit un fichier, Wisp le lit."""
    if source not in SOURCES or source == "reel":
        raise MemoireRefusee("--source : labo, synthetique ou rejeu (jamais reel : le réel ne s'importe pas)")
    if not Path(chemin).is_file():
        raise MemoireRefusee(f"fichier introuvable : {chemin}")
    bilan = BilanImport()
    acceptes: list[Episode] = []
    for numero, ligne in enumerate(Path(chemin).read_text(encoding="utf-8").splitlines(), start=1):
        if not ligne.strip():
            continue
        bilan.lus += 1
        try:
            brut = json.loads(ligne)
            if brut.get("source") == "reel":
                bilan.refuses.append(f"ligne {numero} : épisode réel refusé")
                continue
            if str(brut.get("mission", "")).startswith("sensible"):
                bilan.refuses.append(f"ligne {numero} : épisode d'une mission sensible refusé")
                continue
            episode = episode_de_dict({**brut, "source": source})
        except (ValueError, KeyError, TypeError) as erreur:
            bilan.refuses.append(f"ligne {numero} : illisible ({type(erreur).__name__})")
            continue
        defauts = valider(episode)
        if defauts:
            bilan.refuses.append(f"ligne {numero} : {defauts[0]}")
            continue
        acceptes.append(episode)
    if acceptes:
        con = base.ouvrir(_partagee())
        try:
            bilan.ecrits = base.inserer(con, acceptes)
        finally:
            con.close()
    bilan.doublons = len(acceptes) - bilan.ecrits
    return bilan


# ── juger ────────────────────────────────────────────────────────────
def _periode(liste: list[Episode]) -> tuple[float, float]:
    return min(e.horodatage for e in liste), max(e.horodatage for e in liste)


def juger(entrainement: str, evaluation: str) -> dict[str, Any]:
    """Les témoins de fréquence (tâche 1) entraînés sur un instantané, jugés sur un autre. Refus (protocole,
    `docs/ia/objectifs-et-metriques.md` § 6) : un hôte commun, une journée commune (les périodes, comptées en jours
    calendaires de l'heure locale, se touchent), un instantané vide ou introuvable."""
    a, b = _instantane(entrainement), _instantane(evaluation)
    if not a or not b:
        raise MemoireRefusee("un instantané vide ne s'entraîne ni ne se juge")
    communs = sorted({e.hote for e in a} & {e.hote for e in b})
    if communs:
        raise MemoireRefusee(f"hôte(s) commun(s) aux deux instantanés : {', '.join(communs)} (évaluation hors hôte)")
    (debut_a, fin_a), (debut_b, fin_b) = (tuple(map(date.fromtimestamp, _periode(x))) for x in (a, b))
    if debut_a <= fin_b and debut_b <= fin_a:
        raise MemoireRefusee(
            "les deux instantanés partagent une période (au moins une journée commune) : l'évaluation doit être hors "
            "période"
        )
    temoins = {}
    for predicteur in (FrequenceGlobale(), FrequenceHote()):
        predicteur.entrainer(a)
        try:
            temoins[predicteur.nom] = evaluer(predicteur, b).en_dict()
        except ValueError as erreur:
            raise MemoireRefusee(str(erreur)) from None

    def decrire(nom: str, liste: list[Episode]) -> dict[str, Any]:
        manifeste = lire_manifeste(nom)
        debut, fin = _periode(liste)
        return {
            "instantane": nom,
            "version": manifeste.version,
            "empreinte": manifeste.empreinte,
            "effectif": len(liste),
            "hotes": sorted({e.hote for e in liste}),
            "debut": debut,
            "fin": fin,
        }

    return {"entrainement": decrire(entrainement, a), "evaluation": decrire(evaluation, b), "temoins": temoins}


__all__ = [
    "FORMATS",
    "BilanImport",
    "importer",
    "InstantaneRefuse",
    "MemoireRefusee",
    "exporter",
    "filtres",
    "geler",
    "juger",
    "oublier",
    "qualite",
    "voir",
]
