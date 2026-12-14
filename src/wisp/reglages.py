"""Réglages minimaux du moteur : racine des fichiers écrits et périmètre des destinations.

Lus dans l'environnement (préfixe `WISP_`). Aucun fichier `.env` n'est chargé ici : c'est à l'application qui
embarque le moteur de le faire.

Le moteur vit à la racine de son dépôt (`RACINE`, le code : recettes livrées, scripts, seuils écrits) et écrit ses
fichiers dans un **dossier de travail** (`racine()`), qui n'est pas forcément celui du code : une application qui
embarque le moteur (sous-module, subtree, paquet installé) donne `WISP_RACINE`, sinon un paquet installé écrit dans
l'état de l'utilisateur (`racine_d_etat()`), jamais dans `site-packages`. Les dossiers se lisent à chaque appel,
jamais à l'import : un projet peut les changer entre deux commandes.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path

# Racine du dépôt : le code (recettes livrées, scripts, seuils écrits à la main). Les fichiers du moteur (identités,
# signatures, récoltes) vont sous `racine()`, pas ici.
RACINE = Path(__file__).resolve().parents[2]
PAQUET = Path(__file__).resolve().parent  # le dossier du code : `<dépôt>/src/wisp` ou `<env>/lib/…/site-packages/wisp`


def _dossier(variable: str) -> Path | None:
    """Le dossier donné par une variable d'environnement (`~` développé, chemin absolu), ou `None` si elle est vide."""
    valeur = os.environ.get(variable, "").strip()
    return Path(valeur).expanduser().resolve() if valeur else None


def racine_d_etat() -> Path:
    """Le dossier d'état de l'utilisateur : `XDG_STATE_HOME/wisp`, sinon `~/.local/state/wisp`.

    C'est là qu'écrit un Wisp **installé** (paquet dans `site-packages`) quand le projet ne donne pas `WISP_RACINE` :
    jamais dans `site-packages` ni dans l'environnement Python.
    """
    valeur = os.environ.get("XDG_STATE_HOME", "").strip()
    base = Path(valeur).expanduser().resolve() if valeur else Path.home() / ".local" / "state"
    return base / "wisp"


def est_installe() -> bool:
    """Le code est-il installé dans un environnement (`site-packages`), donc hors de son dépôt ?"""
    return "site-packages" in PAQUET.parts


def racine() -> Path:
    """Le dossier de travail du moteur : `WISP_RACINE`, sinon la racine du dépôt, sinon l'état de l'utilisateur.

    Une application qui embarque le moteur (sous-module, subtree, paquet installé) le donne, avec ses `outputs/` et ses
    seuils, pour que le moteur n'écrive jamais dans son propre paquet. Un paquet installé (`site-packages`) sans
    variable écrit dans `racine_d_etat()` : jamais dans l'environnement Python. Un chemin relatif part du dossier
    courant.
    """
    if (donne := _dossier("WISP_RACINE")) is not None:
        return donne
    return racine_d_etat() if est_installe() else RACINE


def outputs() -> Path:
    """Le dossier où le moteur écrit (identités, signatures, récoltes, journaux) : `WISP_OUTPUTS`, sinon
    `<racine()>/outputs` (ignoré par git). Rien n'est créé ici : chaque écriture crée son dossier."""
    return _dossier("WISP_OUTPUTS") or racine() / "outputs"


def _seuils_livres() -> Path:
    """Les seuils livrés avec le **code** : `<paquet>/seuils` quand la roue les emporte, sinon
    `<RACINE>/docs/essais` (le dépôt, et donc aussi le sous-module `vendor/wisp` d'un projet qui embarque le moteur)."""
    livres = PAQUET / "seuils"
    return livres if livres.is_dir() else RACINE / "docs" / "essais"


def _seuils_recherches() -> list[tuple[str, Path | None]]:
    """Les dossiers des seuils, dans l'ordre où ils se lisent, avec leur origine : `WISP_SEUILS`, les seuils livrés
    avec le code, le dossier de travail. Sert aux messages : aucun dossier n'est créé ni lu (seulement `is_dir`)."""
    return [
        ("WISP_SEUILS", _dossier("WISP_SEUILS")),
        ("seuils livrés avec le code", _seuils_livres()),
        ("dossier de travail", racine() / "docs" / "essais"),
    ]


def seuils() -> Path:
    """Le dossier des seuils écrits (`seuils-qualite-<date>.json`, `seuils-plan-<date>.json`) : `WISP_SEUILS`, sinon
    les seuils **livrés avec le code** (`<paquet>/seuils` d'une roue qui les emporte, sinon
    `<RACINE>/docs/essais` du dépôt ou du sous-module `vendor/wisp`), sinon `<racine()>/docs/essais` (le dossier de
    travail). Un moteur embarqué lit donc ses seuils livrés **sans variable**, même quand
    `<racine()>/docs/essais` n'existe pas. Un dossier absent : le moteur le dit, il ne devine aucun seuil."""
    if (donne := _dossier("WISP_SEUILS")) is not None:
        return donne
    livres = _seuils_livres()
    return livres if livres.is_dir() else racine() / "docs" / "essais"


def origine_seuils() -> str:
    """D'où viennent les seuils que `seuils()` rend : « WISP_SEUILS », « les seuils livrés avec la roue », « les seuils
    livrés avec le code » (le dépôt, ou le sous-module `vendor/wisp`), sinon « le dossier de travail ». Pour les
    messages qui disent lequel a été lu."""
    if _dossier("WISP_SEUILS") is not None:
        return "WISP_SEUILS"
    if (PAQUET / "seuils").is_dir():
        return "les seuils livrés avec la roue"
    if (RACINE / "docs" / "essais").is_dir():
        return "les seuils livrés avec le code"
    return "le dossier de travail"


def message_sans_seuils(motif: str) -> str:
    """Le message quand aucun fichier `motif` n'est trouvé dans `seuils()` : le dossier lu et son origine, puis les
    dossiers cherchés dans l'ordre (présent ou absent), pour qu'un projet sache lequel poser ou quel fichier manque."""
    cherches = []
    for origine, chemin in _seuils_recherches():
        if chemin is None:
            cherches.append(f"{origine} (non posée)")
        else:
            cherches.append(f"{origine} ({chemin}, {'présent' if chemin.is_dir() else 'absent'})")
    return f"aucun fichier {motif} dans {seuils()} ({origine_seuils()}) ; cherché : {', '.join(cherches)}"


@dataclass(frozen=True)
class Reglages:
    """Ce que le moteur lit de l'extérieur : le périmètre des destinations joignables et le magasin de CA.

    `cafile` : le magasin de CA de la vérification TLS nommé par la commande (`--cafile`), ou `None` : le moteur
    prend alors `WISP_CAFILE`, sinon celui du venv (`certifi`). La vérification n'est jamais coupée (voir
    `magasins.py`) : un site correct dont la racine manque au magasin de `curl_cffi` se lit quand le magasin est
    nommé."""

    hotes_autorises: tuple[str, ...]
    cafile: str | None = None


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
