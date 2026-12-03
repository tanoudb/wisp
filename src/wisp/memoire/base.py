"""Le fichier SQLite de la mémoire : épisodes partitionnés (réel, banc), passes, suppressions, instantanés, lignée.

Un fichier séparé de l'état de récolte. Mode WAL (lecteurs et écrivain ne se bloquent pas), attente de verrou courte
(50 ms) : la mémoire ne fait jamais attendre une récolte. Lecture seule par l'URI `mode=ro` (mission sensible : la
mémoire partagée y est ouverte ainsi, toute écriture est refusée par SQLite).

Les épisodes sont en ajout seul : jamais modifiés, seulement retirés par `oublier` (`instantanes.py`). Doublons
impossibles : unicité de (passe, adresse hachée, numéro de tentative).
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import Any

from .schema import PARTITION, VERSION_SCHEMA, Episode, LigneDecision, Observation

ATTENTE_VERROU_MS = 50
TABLES_EPISODES = ("episodes_reel", "episodes_banc")
COLONNES = (
    "id",
    "version_schema",
    "mission",
    "passe",
    "source",
    "code_commit",
    "empreinte_recette",
    "hote",
    "type_page",
    "identite",
    "sequence",
    "adresse_hachee",
    "tentative",
    "observation_avant",
    "action",
    "politique",
    "version_politique",
    "actions_possibles",
    "propension",
    "distribution",
    "issue",
    "motif",
    "cout_ms",
    "cout_octets",
    "cout_requetes",
    "observation_apres",
    "ecart_s",
    "horodatage",
)

_DDL_EPISODES = """
CREATE TABLE IF NOT EXISTS {table} (
    id TEXT PRIMARY KEY,
    version_schema INTEGER NOT NULL,
    mission TEXT NOT NULL,
    passe TEXT NOT NULL,
    source TEXT NOT NULL,
    code_commit TEXT NOT NULL,
    empreinte_recette TEXT NOT NULL,
    hote TEXT NOT NULL,
    type_page TEXT NOT NULL,
    identite TEXT NOT NULL,
    sequence INTEGER NOT NULL,
    adresse_hachee TEXT NOT NULL,
    tentative INTEGER NOT NULL,
    observation_avant TEXT NOT NULL,
    action TEXT NOT NULL,
    politique TEXT NOT NULL,
    version_politique TEXT NOT NULL,
    actions_possibles TEXT NOT NULL,
    propension REAL NOT NULL,
    distribution TEXT,
    issue TEXT,
    motif TEXT NOT NULL,
    cout_ms INTEGER NOT NULL,
    cout_octets INTEGER NOT NULL,
    cout_requetes INTEGER NOT NULL,
    observation_apres TEXT,
    ecart_s REAL,
    horodatage REAL NOT NULL,
    UNIQUE (passe, adresse_hachee, tentative)
);
CREATE INDEX IF NOT EXISTS {table}_hote ON {table} (hote, type_page, horodatage);
CREATE INDEX IF NOT EXISTS {table}_mission ON {table} (mission);
"""

_DDL = """
CREATE TABLE IF NOT EXISTS passes (
    passe TEXT PRIMARY KEY,
    mission TEXT NOT NULL,
    debut REAL NOT NULL,
    fin REAL,
    sensible INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS suppressions (
    portee TEXT NOT NULL,
    valeur TEXT NOT NULL,
    date REAL NOT NULL,
    nombre INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS instantanes (
    nom TEXT NOT NULL,
    version INTEGER NOT NULL,
    empreinte TEXT NOT NULL,
    statut TEXT NOT NULL CHECK (statut IN ('valide', 'obsolete')),
    PRIMARY KEY (nom, version)
);
CREATE TABLE IF NOT EXISTS lignee (
    instantane TEXT NOT NULL,
    version INTEGER NOT NULL,
    type_composant TEXT NOT NULL CHECK (type_composant IN ('encodeur', 'modele')),
    nom TEXT NOT NULL,
    version_composant TEXT NOT NULL,
    statut TEXT NOT NULL CHECK (statut IN ('a_jour', 'a_reentrainer')),
    PRIMARY KEY (instantane, version, type_composant, nom, version_composant)
);
CREATE TABLE IF NOT EXISTS meta (
    cle TEXT PRIMARY KEY,
    valeur TEXT NOT NULL
);
"""


def ouvrir(chemin: Path, lecture_seule: bool = False) -> sqlite3.Connection:
    """La connexion à la mémoire. Écriture : le fichier et ses tables sont créés au besoin. Lecture seule : le fichier
    doit exister, et SQLite refuse toute écriture."""
    attente = ATTENTE_VERROU_MS / 1000
    if lecture_seule:
        con = sqlite3.connect(f"{Path(chemin).resolve().as_uri()}?mode=ro", uri=True, timeout=attente)
        con.execute(f"PRAGMA busy_timeout = {ATTENTE_VERROU_MS}")
        return con
    Path(chemin).parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(chemin, timeout=attente)
    try:
        con.execute(f"PRAGMA busy_timeout = {ATTENTE_VERROU_MS}")
        con.execute("PRAGMA journal_mode = WAL")
        con.execute("PRAGMA synchronous = NORMAL")
        with con:
            for table in TABLES_EPISODES:
                con.executescript(_DDL_EPISODES.format(table=table))
            con.executescript(_DDL)
            creer_tables_decisions(con)
            con.execute("INSERT OR IGNORE INTO meta (cle, valeur) VALUES ('version_schema', ?)", (str(VERSION_SCHEMA),))
    except BaseException:
        con.close()
        raise
    return con


def _observation_json(o: Observation | None) -> str | None:
    if o is None:
        return None
    return json.dumps(
        {"version": o.version, "explicite": o.explicite, "structurel": o.structurel},
        sort_keys=True,
        separators=(",", ":"),
    )


def observation_de(texte: str | None) -> Observation | None:
    if texte is None:
        return None
    donnees = json.loads(texte)
    return Observation(donnees["version"], donnees["explicite"], donnees["structurel"])


def _json(valeur: Any) -> str:
    return json.dumps(valeur, sort_keys=True, separators=(",", ":"))


def ligne_de(e: Episode) -> tuple[Any, ...]:
    return (
        e.id,
        e.version_schema,
        e.mission,
        e.passe,
        e.source,
        e.commit,
        e.empreinte_recette,
        e.hote,
        e.type_page,
        e.identite,
        e.sequence,
        e.adresse_hachee,
        e.tentative,
        _observation_json(e.observation_avant),
        e.action,
        e.politique,
        e.version_politique,
        _json(list(e.actions_possibles)),
        e.propension,
        None if e.distribution is None else _json(e.distribution),
        e.issue,
        e.motif,
        e.cout_ms,
        e.cout_octets,
        e.cout_requetes,
        _observation_json(e.observation_apres),
        e.ecart_s,
        e.horodatage,
    )


def episode_de(ligne: Sequence[Any]) -> Episode:
    v = dict(zip(COLONNES, ligne, strict=True))
    return Episode(
        id=v["id"],
        version_schema=v["version_schema"],
        mission=v["mission"],
        passe=v["passe"],
        source=v["source"],
        commit=v["code_commit"],
        empreinte_recette=v["empreinte_recette"],
        hote=v["hote"],
        type_page=v["type_page"],
        identite=v["identite"],
        sequence=v["sequence"],
        adresse_hachee=v["adresse_hachee"],
        tentative=v["tentative"],
        observation_avant=observation_de(v["observation_avant"]),  # type: ignore[arg-type]
        action=v["action"],
        politique=v["politique"],
        version_politique=v["version_politique"],
        actions_possibles=tuple(json.loads(v["actions_possibles"])),
        propension=v["propension"],
        distribution=None if v["distribution"] is None else json.loads(v["distribution"]),
        issue=v["issue"],
        motif=v["motif"],
        cout_ms=v["cout_ms"],
        cout_octets=v["cout_octets"],
        cout_requetes=v["cout_requetes"],
        observation_apres=observation_de(v["observation_apres"]),
        ecart_s=v["ecart_s"],
        horodatage=v["horodatage"],
    )


def inserer(con: sqlite3.Connection, episodes: Sequence[Episode]) -> int:
    """Insère les épisodes dans leur partition (`PARTITION[source]`) en une transaction ; rend le nombre écrit. Un
    doublon (même passe, adresse hachée et tentative, ou même id) est ignoré : `len(episodes) − rendu` le compte."""
    par_table: dict[str, list[tuple[Any, ...]]] = {}
    for e in episodes:
        par_table.setdefault(f"episodes_{PARTITION[e.source]}", []).append(ligne_de(e))
    places = ", ".join("?" * len(COLONNES))
    avant = con.total_changes
    with con:
        for table, lignes in par_table.items():
            con.executemany(f"INSERT OR IGNORE INTO {table} ({', '.join(COLONNES)}) VALUES ({places})", lignes)
    return con.total_changes - avant


def lire_episodes(
    con: sqlite3.Connection, ou: str = "", parametres: Sequence[Any] = (), tables: Sequence[str] = TABLES_EPISODES
) -> Iterator[Episode]:
    """Les épisodes des partitions demandées, filtrés par la clause `ou` (SQL écrit par Wisp, valeurs en paramètres)."""
    for table in tables:
        clause = f" WHERE {ou}" if ou else ""
        for ligne in con.execute(f"SELECT {', '.join(COLONNES)} FROM {table}{clause}", tuple(parametres)):
            yield episode_de(ligne)


def debut_passe(con: sqlite3.Connection, passe: str, mission: str, debut: float, sensible: bool) -> None:
    with con:
        con.execute(
            "INSERT OR IGNORE INTO passes (passe, mission, debut, fin, sensible) VALUES (?, ?, ?, NULL, ?)",
            (passe, mission, debut, int(sensible)),
        )


def fin_passe(con: sqlite3.Connection, passe: str, fin: float) -> None:
    with con:
        con.execute("UPDATE passes SET fin = ? WHERE passe = ?", (fin, passe))


# ── Journal des décisions (points `rythme` et `retrait`, liaison du point `cran`) ───────────────────────────────
TABLES_DECISIONS = ("decisions_reel", "decisions_banc")
COLONNES_DECISION = (
    "id", "passe", "mission", "source", "hote", "point", "horodatage", "action", "actions_possibles",
    "propension", "distribution", "politique", "version_politique", "contexte", "identite", "id_episode", "jour",
    "resultat",
)  # fmt: skip
_DDL_DECISIONS = """
CREATE TABLE IF NOT EXISTS {table} (
    id TEXT PRIMARY KEY,
    passe TEXT NOT NULL,
    mission TEXT NOT NULL,
    source TEXT NOT NULL,
    hote TEXT NOT NULL,
    point TEXT NOT NULL,
    horodatage REAL NOT NULL,
    action TEXT NOT NULL,
    actions_possibles TEXT NOT NULL,
    propension REAL NOT NULL,
    distribution TEXT NOT NULL,
    politique TEXT NOT NULL,
    version_politique TEXT NOT NULL,
    contexte TEXT NOT NULL,
    identite TEXT NOT NULL,
    id_episode TEXT NOT NULL,
    jour INTEGER NOT NULL,
    resultat REAL
);
CREATE INDEX IF NOT EXISTS {table}_hote ON {table} (hote, point, horodatage);
"""


def creer_tables_decisions(con: sqlite3.Connection) -> None:
    for table in TABLES_DECISIONS:
        con.executescript(_DDL_DECISIONS.format(table=table))


def ligne_de_decision(d: LigneDecision) -> tuple[Any, ...]:
    return (
        d.id, d.passe, d.mission, d.source, d.hote, d.point, d.horodatage, d.action,
        _json(list(d.actions_possibles)), d.propension, _json(d.distribution), d.politique, d.version_politique,
        _json(d.contexte), d.identite, d.id_episode, d.jour, d.resultat,
    )  # fmt: skip


def decision_de(ligne: Sequence[Any]) -> LigneDecision:
    v = dict(zip(COLONNES_DECISION, ligne, strict=True))
    return LigneDecision(
        **{
            **v,
            "actions_possibles": tuple(json.loads(v["actions_possibles"])),
            "distribution": json.loads(v["distribution"]),
            "contexte": json.loads(v["contexte"]),
        }
    )


def inserer_decisions(con: sqlite3.Connection, decisions: Sequence[LigneDecision]) -> int:
    """Insère les décisions dans leur partition ; rend le nombre écrit (un identifiant déjà là est ignoré)."""
    par_table: dict[str, list[tuple[Any, ...]]] = {}
    for d in decisions:
        par_table.setdefault(f"decisions_{PARTITION[d.source]}", []).append(ligne_de_decision(d))
    places = ", ".join("?" * len(COLONNES_DECISION))
    avant = con.total_changes
    with con:
        for table, lignes in par_table.items():
            con.executemany(f"INSERT OR IGNORE INTO {table} ({', '.join(COLONNES_DECISION)}) VALUES ({places})", lignes)
    return con.total_changes - avant


def lire_decisions(
    con: sqlite3.Connection, ou: str = "", parametres: Sequence[Any] = (), tables: Sequence[str] = TABLES_DECISIONS
) -> Iterator[LigneDecision]:
    for table in tables:
        clause = f" WHERE {ou}" if ou else ""
        try:
            lignes = con.execute(f"SELECT {', '.join(COLONNES_DECISION)} FROM {table}{clause}", tuple(parametres))
            yield from (decision_de(ligne) for ligne in lignes.fetchall())
        except sqlite3.OperationalError:  # mémoire de la partie 1, sans table de décisions : aucune décision
            continue
