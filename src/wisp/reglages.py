"""Réglages minimaux du moteur : racine des fichiers écrits et périmètre des destinations.

Lus dans l'environnement (préfixe `WISP_`). Aucun fichier `.env` n'est chargé ici : c'est à l'application qui
embarque le moteur de le faire.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path

# Racine de l'arbre du dépôt ; les fichiers du moteur (identités, signatures, récoltes) sont écrits sous `outputs/`.
RACINE = Path(__file__).resolve().parents[2]


@dataclass(frozen=True)
class Reglages:
    """Ce que le moteur lit de l'extérieur : le périmètre des destinations joignables."""

    hotes_autorises: tuple[str, ...]


def argument_position_fenetre() -> list[str]:
    """`WISP_FENETRE_POSITION` (`"x,y"`, entiers, négatifs permis : écran secondaire à gauche ou au-dessus) devient
    `--window-position=x,y` pour un Chrome à fenêtre ; absent ou vide : rien. Valeur invalide : `ValueError`."""
    brut = os.environ.get("WISP_FENETRE_POSITION", "").strip()
    if not brut:
        return []
    morceaux = [m.strip() for m in brut.split(",")]
    if len(morceaux) != 2 or not all(re.fullmatch(r"[+-]?\d+", m) for m in morceaux):
        raise ValueError(f"WISP_FENETRE_POSITION invalide ({brut!r}) : attendu « x,y » en entiers, par exemple -1680,0")
    return [f"--window-position={int(morceaux[0])},{int(morceaux[1])}"]


def charger() -> Reglages:
    """Périmètre illimité (``*``) par défaut ; `WISP_HOTES_AUTORISES` (liste séparée par des virgules) le durcit."""
    hotes = os.environ.get("WISP_HOTES_AUTORISES", "*")
    return Reglages(hotes_autorises=tuple(h.strip().lower() for h in hotes.split(",") if h.strip()))
