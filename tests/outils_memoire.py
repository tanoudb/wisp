"""Fabriques d'épisodes valides pour les tests de la mémoire (aucun réseau)."""

from __future__ import annotations

import dataclasses
import uuid
from typing import Any

from wisp.memoire.schema import VERSION_OBSERVATION, VERSION_SCHEMA, Episode, Observation


def observation(**explicite: Any) -> Observation:
    bloc: dict[str, Any] = {"cran": "rapide", "numero_tentative": 1, "type_page": "fiche", "fournisseur": "aucun"}
    bloc.update(explicite)
    return Observation(VERSION_OBSERVATION, bloc, None)


def structurel(**valeurs: Any) -> dict[str, Any]:
    bloc: dict[str, Any] = {"statut": 200, "octets_corps": 1000, "ms_total": 12, "type_contenu": "html"}
    bloc.update(valeurs)
    return bloc


def episode(**champs: Any) -> Episode:
    """Un épisode valide ; `champs` remplace ce qu'il faut. `adresse_hachee` et `tentative` uniques par défaut."""
    base: dict[str, Any] = {
        "id": str(uuid.uuid4()),
        "version_schema": VERSION_SCHEMA,
        "mission": "essai",
        "passe": "passe-1",
        "source": "synthetique",
        "commit": "abc1234",
        "empreinte_recette": "sha256:00",
        "hote": "exemple.test",
        "type_page": "fiche",
        "identite": "",
        "sequence": 1,
        "adresse_hachee": uuid.uuid4().hex[:16],
        "tentative": 1,
        "observation_avant": observation(),
        "action": "rapide",
        "issue": "ok",
        "motif": "aucun",
        "cout_ms": 10,
        "cout_octets": 1000,
        "cout_requetes": 1,
        "observation_apres": Observation(VERSION_OBSERVATION, {"cran": "rapide"}, structurel()),
        "ecart_s": None,
        "horodatage": 1_800_000_000.0,
    }
    base.update(champs)
    return Episode(**base)


def remplacer(e: Episode, **champs: Any) -> Episode:
    return dataclasses.replace(e, **champs)
