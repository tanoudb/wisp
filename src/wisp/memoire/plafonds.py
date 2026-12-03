"""Le plafond de pages lues en même temps que retient la mémoire, par hôte : le plus haut niveau sûr trouvé.

Quand un site répond 429 ou 503 à une récolte qui lit plusieurs pages à la fois (`concurrence`), le parcours divise
son plafond par deux (`Parcours._reduire_le_plafond`) et le **gèle** : il ne le remonte jamais de lui-même. Ce
module garde la valeur, pour que la passe suivante parte directement au niveau sûr au lieu de le chercher à coups de
refus. Un plafond est une valeur par (hôte, partition, empreinte de la recette), pas un épisode : il n'entre ni dans
les jeux d'entraînement ni dans les faits. Même expiration que les faits (30 jours), même fichier que la mémoire, mêmes
partitions (réel, banc). Une mémoire illisible ne rend rien : la récolte part de la concurrence de la recette.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

from ..hotes import normaliser
from . import base
from .faits import EXPIRATION_J

_DDL = """
CREATE TABLE IF NOT EXISTS plafonds_hote (
    hote TEXT NOT NULL,
    partition TEXT NOT NULL,
    empreinte_recette TEXT NOT NULL,
    plafond INTEGER NOT NULL CHECK (plafond >= 1),
    horodatage REAL NOT NULL,
    PRIMARY KEY (hote, partition, empreinte_recette)
);
"""


def lire(
    con: sqlite3.Connection | None,
    hote: str,
    partition: str,
    empreinte_recette: str,
    maintenant: float,
    expiration_j: int = EXPIRATION_J,
) -> int | None:
    """Le plafond retenu pour cet hôte, ou None (rien de retenu, expiré, table absente, mémoire illisible)."""
    if con is None:
        return None
    try:
        ligne = con.execute(
            "SELECT plafond FROM plafonds_hote WHERE hote = ? AND partition = ? AND empreinte_recette = ?"
            " AND horodatage >= ?",
            (normaliser(hote), partition, empreinte_recette, maintenant - expiration_j * 86400),
        ).fetchone()
    except sqlite3.Error:
        return None
    return None if ligne is None else int(ligne[0])


def retenir(chemin: Path, hote: str, partition: str, empreinte_recette: str, plafond: int, maintenant: float) -> bool:
    """Écrit le plafond (il remplace le précédent : le dernier niveau sûr connu). Rend faux, sans lever, si la mémoire
    ne s'écrit pas (verrou tenu, disque en lecture seule) : une récolte n'attend jamais après elle."""
    con = None
    try:
        con = base.ouvrir(chemin)
        with con:
            con.execute(_DDL)
            con.execute(
                "INSERT OR REPLACE INTO plafonds_hote (hote, partition, empreinte_recette, plafond, horodatage)"
                " VALUES (?, ?, ?, ?, ?)",
                (normaliser(hote), partition, empreinte_recette, max(1, int(plafond)), maintenant),
            )
        return True
    except (sqlite3.Error, OSError):
        return False
    finally:
        if con is not None:
            con.close()
