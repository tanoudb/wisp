"""Réglages minimaux du moteur : racine des fichiers écrits et périmètre des destinations.

Lus dans l'environnement (préfixe `WISP_`). Aucun fichier `.env` n'est chargé ici : c'est à l'application qui
embarque le moteur de le faire.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

# Racine de l'arbre du dépôt ; les fichiers du moteur (identités, signatures, récoltes) sont écrits sous `outputs/`.
RACINE = Path(__file__).resolve().parents[2]


@dataclass(frozen=True)
class Reglages:
    """Ce que le moteur lit de l'extérieur : le périmètre des destinations joignables."""

    hotes_autorises: tuple[str, ...]


def charger() -> Reglages:
    """Périmètre illimité (``*``) par défaut ; `WISP_HOTES_AUTORISES` (liste séparée par des virgules) le durcit."""
    hotes = os.environ.get("WISP_HOTES_AUTORISES", "*")
    return Reglages(hotes_autorises=tuple(h.strip().lower() for h in hotes.split(",") if h.strip()))
