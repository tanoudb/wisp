"""La mémoire des sites : un jeu de données évolutif d'épisodes (tentatives), isolable et exploitable scientifiquement.

- `schema` : la forme d'un épisode et de son observation (versionnées) ;
- `projection` : la liste blanche qui transforme ce que voit le moteur en nombres, énumérations et empreintes ;
- `base` : le fichier SQLite (partitions réel et banc, passes, suppressions, instantanés, lignée) ;
- `ecrivain` : la file bornée et le fil d'écriture qui ne bloquent ni n'arrêtent jamais une récolte ;
- `producteur` : ce que le moteur `auto` et le parcours appellent à chaque tentative ;
- `qualite`, `instantanes`, `faits`, `regles` : contrôle, gel, vues dérivées et deux règles simples.

Où sont les fichiers : `outputs/memoire/` à la racine du dépôt, ou le dossier de `WISP_MEMOIRE`.
Guide : `docs/memoire.md`.
"""

from __future__ import annotations

import os
import secrets
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from ..reglages import RACINE

NOM_PARTAGEE = "sites.sqlite3"


def racine() -> Path:
    """Le dossier de la mémoire : `WISP_MEMOIRE` s'il est posé (tests, autre disque), sinon `outputs/memoire/`."""
    valeur = os.environ.get("WISP_MEMOIRE")
    return Path(valeur) if valeur else RACINE / "outputs" / "memoire"


@dataclass(frozen=True)
class Chemins:
    """La mémoire partagée, et la mémoire privée d'une mission sensible (None hors mode sensible)."""

    partagee: Path
    privee: Path | None
    identifiant: str | None = None


def identifiant_sensible() -> str:
    """Un identifiant unique de mission sensible : `sensible-<AAAAMMJJ>-<8 hexadécimaux aléatoires>`."""
    return f"sensible-{date.today():%Y%m%d}-{secrets.token_hex(4)}"


def chemins(sensible: str | None, dossier: Path | None = None) -> Chemins:
    """Les fichiers de la mémoire. `sensible` : l'identifiant de la mission sensible (son nom, ou celui que
    `identifiant_sensible` a tiré), None hors mode sensible."""
    base = dossier or racine()
    partagee = base / NOM_PARTAGEE
    if sensible is None:
        return Chemins(partagee, None)
    return Chemins(partagee, base / "sensible" / f"{sensible}.sqlite3", sensible)
