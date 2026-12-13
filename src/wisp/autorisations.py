"""Le registre des cibles de `wisp "<demande>" <adresse>` : un fichier à part de celui des expériences.

`experiences/sites-autorises.yaml` dit où l'exploration est permise (il reste vide). Ce registre-ci dit où la
commande a le droit de **lire et récolter** : une ligne par hôte, avec le texte de l'accord (repris dans la recette).
Il n'est pas livré dans le dépôt : `autorisations.yaml` à la racine (ou le fichier de `WISP_AUTORISATIONS`), absent
ou vide = aucun hôte. `--autorisation « … »` donne le texte pour une seule commande, sans rien enregistrer.

    sites:
      - hote: exemple.fr
        autorisation: "accord écrit du propriétaire du site, daté, référence ..."
"""

from __future__ import annotations

import os
from pathlib import Path

import yaml

from .hotes import normaliser
from .ia.exploration import ExperienceRefusee
from .reglages import racine

VARIABLE = "WISP_AUTORISATIONS"


def chemin_par_defaut() -> Path:
    """Le registre des autorisations du projet qui embarque le moteur : `<racine de travail>/autorisations.yaml`
    (`WISP_RACINE`), sinon celui du dépôt. Absent : aucun hôte autorisé (`WISP_AUTORISATIONS` le déplace)."""
    return racine() / "autorisations.yaml"


def charger(chemin: Path | None = None) -> dict[str, str]:
    """Hôte normalisé → texte de l'autorisation. Un fichier absent ou une liste vide : aucun hôte."""
    if chemin is None:
        voulu = os.environ.get(VARIABLE)
        chemin = Path(voulu) if voulu else chemin_par_defaut()
    if not Path(chemin).is_file():
        return {}
    contenu = yaml.safe_load(Path(chemin).read_text(encoding="utf-8")) or {}
    sites = contenu.get("sites") or []
    if not isinstance(sites, list):
        raise ExperienceRefusee("autorisations : `sites` doit être une liste")
    resultat: dict[str, str] = {}
    for ligne in sites:
        hote = normaliser(str(ligne.get("hote", ""))) if isinstance(ligne, dict) else ""
        texte = str(ligne.get("autorisation", "")).strip() if isinstance(ligne, dict) else ""
        if not hote or not texte:
            raise ExperienceRefusee("autorisations : chaque site porte un hôte et une `autorisation` non vide")
        resultat[hote] = texte
    return resultat
