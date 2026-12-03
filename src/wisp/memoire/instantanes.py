"""Instantanés figés, suppressions propagées, lignée des composants entraînés.

Un **instantané** est une copie figée d'épisodes choisis (`outputs/memoire/instantanes/<nom>/`) :
- `episodes.jsonl` : un épisode par ligne, trié par `id`, clés triées : deux gels des mêmes épisodes donnent le même
  fichier, donc la même empreinte ;
- `manifeste.json` : nom, version, filtres, effectifs (par source et par hôte), empreinte SHA-256 du fichier, version
  du schéma, commit de Wisp, résumé du rapport de qualité, trajectoires incomplètes exclues, historique des
  suppressions.
Tout entraînement et toute évaluation partent d'un instantané. Un instantané de la mémoire partagée ne contient jamais
d'épisode d'une mission sensible (refus).

**Oublier** un hôte ou une mission retire ses épisodes de la base, note la suppression, puis **réécrit chaque
instantané qui en contenait** (nouvelle version ; l'ancienne empreinte est marquée `obsolete` ; une entrée dans
l'historique) et marque `a_reentrainer` chaque encodeur et chaque modèle de la lignée qui citait cet instantané.
"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from ..hotes import normaliser
from . import base
from . import racine as racine_memoire
from .qualite import Filtres, ids_incomplets, rapport
from .schema import VERSION_SCHEMA, Episode, LigneDecision, Observation

NOM_VALIDE = re.compile(r"[a-z0-9][a-z0-9_.-]{0,63}")
TYPES_COMPOSANT = ("encodeur", "modele")


class InstantaneRefuse(ValueError):
    """Un gel ou une suppression refusé (nom pris ou invalide, épisode sensible, filtre vide…)."""


@dataclass
class Manifeste:
    nom: str
    version: int
    filtres: dict[str, Any]
    effectifs: dict[str, Any]
    empreinte: str
    version_schema: int
    commit: str
    rapport_qualite: dict[str, Any]
    incompletes_exclues: int
    historique: list[dict[str, Any]] = field(default_factory=list)
    # Partie 2 : les décisions journalisées (`decisions.jsonl`), avec leur empreinte propre (vide : aucune décision).
    empreinte_decisions: str = ""
    effectif_decisions: int = 0

    def en_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class BilanOubli:
    episodes_retires: int
    instantanes_reecrits: list[str]
    composants_a_reentrainer: list[str]


def _dossier(racine: Path | None) -> Path:
    return (racine or racine_memoire()) / "instantanes"


def episode_en_dict(e: Episode) -> dict[str, Any]:
    return asdict(e)


def episode_de_dict(d: dict[str, Any]) -> Episode:
    def obs(o: dict[str, Any] | None) -> Observation | None:
        return None if o is None else Observation(o["version"], o["explicite"], o["structurel"])

    return Episode(**{**d, "observation_avant": obs(d["observation_avant"]), "observation_apres": obs(
        d["observation_apres"]), "actions_possibles": tuple(d["actions_possibles"])})  # fmt: skip


def _ligne(e: Episode) -> str:
    return json.dumps(episode_en_dict(e), sort_keys=True, ensure_ascii=True, separators=(",", ":"))


def _ecrire(dossier: Path, episodes: list[Episode]) -> tuple[str, dict[str, Any]]:
    """Écrit `episodes.jsonl` (trié par id) ; rend son empreinte et les effectifs."""
    tries = sorted(episodes, key=lambda e: e.id)
    texte = "".join(_ligne(e) + "\n" for e in tries).encode("ascii")
    temporaire = dossier / "episodes.jsonl.tmp"
    temporaire.write_bytes(texte)
    temporaire.replace(dossier / "episodes.jsonl")
    effectifs: dict[str, Any] = {"total": len(tries), "par_source": {}, "par_hote": {}}
    for e in tries:
        effectifs["par_source"][e.source] = effectifs["par_source"].get(e.source, 0) + 1
        effectifs["par_hote"][e.hote] = effectifs["par_hote"].get(e.hote, 0) + 1
    effectifs["par_source"] = dict(sorted(effectifs["par_source"].items()))
    effectifs["par_hote"] = dict(sorted(effectifs["par_hote"].items()))
    return "sha256:" + hashlib.sha256(texte).hexdigest(), effectifs


def _ligne_decision(d: LigneDecision) -> str:
    return json.dumps(asdict(d), sort_keys=True, ensure_ascii=True, separators=(",", ":"))


def _ecrire_decisions(dossier: Path, decisions: list[LigneDecision]) -> str:
    """Écrit `decisions.jsonl` (trié par id) ; rend son empreinte (vide s'il n'y a aucune décision : pas de fichier)."""
    fichier = dossier / "decisions.jsonl"
    if not decisions:
        if fichier.exists():
            fichier.unlink()
        return ""
    texte = "".join(_ligne_decision(d) + "\n" for d in sorted(decisions, key=lambda d: d.id)).encode("ascii")
    temporaire = dossier / "decisions.jsonl.tmp"
    temporaire.write_bytes(texte)
    temporaire.replace(fichier)
    return "sha256:" + hashlib.sha256(texte).hexdigest()


def lire_decisions(nom: str, racine: Path | None = None) -> list[LigneDecision]:
    """Les décisions d'un instantané (empreinte commune contrôlée), ou une liste vide s'il n'y en a pas."""
    dossier = _dossier(racine) / nom
    manifeste = lire_manifeste(nom, racine)
    fichier = dossier / "decisions.jsonl"
    if not manifeste.empreinte_decisions:
        return []
    octets = fichier.read_bytes()
    if "sha256:" + hashlib.sha256(octets).hexdigest() != manifeste.empreinte_decisions:
        raise InstantaneRefuse(f"instantané « {nom} » : les décisions ne correspondent plus à leur empreinte")
    lues = []
    for ligne in octets.decode("ascii").splitlines():
        if ligne.strip():
            d = json.loads(ligne)
            lues.append(LigneDecision(**{**d, "actions_possibles": tuple(d["actions_possibles"])}))
    return lues


def _ecrire_manifeste(dossier: Path, manifeste: Manifeste) -> None:
    temporaire = dossier / "manifeste.json.tmp"
    temporaire.write_text(json.dumps(manifeste.en_dict(), ensure_ascii=False, indent=2, sort_keys=True) + "\n",
                          encoding="utf-8")  # fmt: skip
    temporaire.replace(dossier / "manifeste.json")


def lire_manifeste(nom: str, racine: Path | None = None) -> Manifeste:
    donnees = json.loads((_dossier(racine) / nom / "manifeste.json").read_text(encoding="utf-8"))
    return Manifeste(**donnees)


def lire_episodes(nom: str, racine: Path | None = None) -> list[Episode]:
    """Les épisodes d'un instantané (contrôle de l'empreinte : un fichier modifié à la main est refusé)."""
    dossier = _dossier(racine) / nom
    manifeste = lire_manifeste(nom, racine)
    octets = (dossier / "episodes.jsonl").read_bytes()
    if "sha256:" + hashlib.sha256(octets).hexdigest() != manifeste.empreinte:
        raise InstantaneRefuse(f"instantané « {nom} » : le fichier ne correspond plus à son empreinte")
    return [episode_de_dict(json.loads(ligne)) for ligne in octets.decode("ascii").splitlines() if ligne.strip()]


def _passes_sensibles(con: sqlite3.Connection) -> set[str]:
    return {p for (p,) in con.execute("SELECT passe FROM passes WHERE sensible = 1")}


def geler(
    con: sqlite3.Connection,
    nom: str,
    filtres: Filtres,
    avec_incompletes: bool = False,
    racine: Path | None = None,
) -> Manifeste:
    """Fige les épisodes choisis. Refuse un nom existant, et tout épisode d'une mission sensible."""
    from .producteur import commit_de_wisp

    if not NOM_VALIDE.fullmatch(nom or ""):
        raise InstantaneRefuse("nom d'instantané : minuscules, chiffres, ., - et _ (64 caractères au plus)")
    dossier = _dossier(racine) / nom
    if dossier.exists() or con.execute("SELECT 1 FROM instantanes WHERE nom = ?", (nom,)).fetchone():
        raise InstantaneRefuse(f"l'instantané « {nom} » existe déjà : un instantané ne se réécrit jamais à la main")
    clause, parametres = filtres.sql()
    choisis = list(base.lire_episodes(con, clause, parametres))
    sensibles = _passes_sensibles(con)
    if any(e.passe in sensibles for e in choisis):
        raise InstantaneRefuse("des épisodes d'une mission sensible : ils n'entrent dans aucun instantané partagé")
    exclus = 0
    if not avec_incompletes:
        incomplets = ids_incomplets(con, filtres)
        exclus = sum(1 for e in choisis if e.id in incomplets)
        choisis = [e for e in choisis if e.id not in incomplets]
    qualite = rapport(con, filtres)
    decisions = [d for d in base.lire_decisions(con, clause, parametres) if d.passe not in sensibles]
    dossier.mkdir(parents=True)
    empreinte, effectifs = _ecrire(dossier, choisis)
    empreinte_decisions = _ecrire_decisions(dossier, decisions)
    manifeste = Manifeste(
        nom=nom,
        version=1,
        filtres=filtres.en_dict(),
        effectifs=effectifs,
        empreinte=empreinte,
        version_schema=VERSION_SCHEMA,
        commit=commit_de_wisp(),
        rapport_qualite={
            "total": qualite.total,
            "defauts_schema": qualite.defauts_schema,
            "doublons": qualite.doublons,
            "valeurs_hors_bornes": qualite.valeurs_hors_bornes,
            "trajectoires_incompletes": len(qualite.trajectoires_incompletes),
            "taux_incompletes": qualite.taux_incompletes,
            "derive_signalee": qualite.derive.get("signales", []),
        },
        incompletes_exclues=exclus,
        empreinte_decisions=empreinte_decisions,
        effectif_decisions=len(decisions),
    )
    _ecrire_manifeste(dossier, manifeste)
    with con:
        con.execute(
            "INSERT INTO instantanes (nom, version, empreinte, statut) VALUES (?, 1, ?, 'valide')", (nom, empreinte)
        )
    return manifeste


def enregistrer_lignee(
    con: sqlite3.Connection, instantane: str, version: int, type_composant: str, nom: str, version_composant: str
) -> None:
    """Un composant (encodeur ou modèle) entraîné sur l'instantané `instantane` (version `version`)."""
    if type_composant not in TYPES_COMPOSANT:
        raise InstantaneRefuse(f"type de composant inconnu : {type_composant!r} ({', '.join(TYPES_COMPOSANT)})")
    with con:
        con.execute(
            "INSERT OR REPLACE INTO lignee (instantane, version, type_composant, nom, version_composant, statut) "
            "VALUES (?, ?, ?, ?, ?, 'a_jour')",
            (instantane, version, type_composant, nom, version_composant),
        )


def composant_a_reentrainer(con: sqlite3.Connection, type_composant: str, nom: str, version_composant: str) -> bool:
    """Vrai si ce composant a été entraîné sur un instantané dont `oublier` a retiré des données."""
    ligne = con.execute(
        "SELECT 1 FROM lignee WHERE type_composant = ? AND nom = ? AND version_composant = ? "
        "AND statut = 'a_reentrainer' LIMIT 1",
        (type_composant, nom, version_composant),
    ).fetchone()
    return ligne is not None


def oublier(
    con: sqlite3.Connection, hote: str | None = None, mission: str | None = None, racine: Path | None = None
) -> BilanOubli:
    """Retire les épisodes d'un hôte (ou d'une mission) de la base et de chaque instantané qui en contenait."""
    if (hote is None) == (mission is None):
        raise InstantaneRefuse("oublier : un hôte ou une mission, pas les deux, pas aucun")
    portee, valeur = ("hote", normaliser(hote)) if hote is not None else ("mission", str(mission))
    vise = (lambda e: e.hote == valeur) if portee == "hote" else (lambda e: e.mission == valeur)
    maintenant = time.time()
    with con:
        retires = 0
        for table in base.TABLES_EPISODES:
            retires += con.execute(f"DELETE FROM {table} WHERE {portee} = ?", (valeur,)).rowcount
        for table in base.TABLES_DECISIONS:
            con.execute(f"DELETE FROM {table} WHERE {portee} = ?", (valeur,))
        con.execute(
            "INSERT INTO suppressions (portee, valeur, date, nombre) VALUES (?, ?, ?, ?)",
            (portee, valeur, maintenant, retires),
        )
    reecrits: list[str] = []
    a_reentrainer: list[str] = []
    dossier_racine = _dossier(racine)
    for dossier in sorted(dossier_racine.iterdir()) if dossier_racine.is_dir() else []:
        if not (dossier / "manifeste.json").is_file():
            continue
        nom = dossier.name
        ancien = lire_manifeste(nom, racine)
        episodes = lire_episodes(nom, racine)
        gardes = [e for e in episodes if not vise(e)]
        decisions = lire_decisions(nom, racine)
        decisions_gardees = [d for d in decisions if not vise(d)]
        if len(gardes) == len(episodes) and len(decisions_gardees) == len(decisions):
            continue
        empreinte, effectifs = _ecrire(dossier, gardes)
        empreinte_decisions = _ecrire_decisions(dossier, decisions_gardees)
        nouveau = Manifeste(
            **{
                **ancien.en_dict(),
                "version": ancien.version + 1,
                "empreinte": empreinte,
                "effectifs": effectifs,
                "empreinte_decisions": empreinte_decisions,
                "effectif_decisions": len(decisions_gardees),
                "historique": [
                    *ancien.historique,
                    {
                        "date": maintenant,
                        "portee": portee,
                        "valeur": valeur,
                        "retires": len(episodes) - len(gardes),
                        "decisions_retirees": len(decisions) - len(decisions_gardees),
                        "ancienne_version": ancien.version,
                        "ancienne_empreinte": ancien.empreinte,
                    },
                ],
            }
        )
        _ecrire_manifeste(dossier, nouveau)
        with con:
            con.execute(
                "UPDATE instantanes SET statut = 'obsolete' WHERE nom = ? AND version <= ?", (nom, ancien.version)
            )
            con.execute(
                "INSERT OR REPLACE INTO instantanes (nom, version, empreinte, statut) VALUES (?, ?, ?, 'valide')",
                (nom, nouveau.version, empreinte),
            )
            lignes = con.execute(
                "SELECT type_composant, nom, version_composant FROM lignee WHERE instantane = ? AND statut = 'a_jour'",
                (nom,),
            ).fetchall()
            con.execute("UPDATE lignee SET statut = 'a_reentrainer' WHERE instantane = ?", (nom,))
        reecrits.append(nom)
        a_reentrainer.extend(f"{t}/{n}/{v}" for t, n, v in lignes)
    return BilanOubli(retires, reecrits, sorted(set(a_reentrainer)))
