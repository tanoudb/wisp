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
        "politique": "regles-fixes",
        "version_politique": "1",
        "actions_possibles": ("rapide", "navigateur", "navigateur-identite"),
        "propension": 1.0,
        "distribution": None,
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
    if "observation_avant" not in champs:  # le cran qui lit est celui de l'action (hors repli, voir le test du repli)
        base["observation_avant"] = observation(cran=base["action"])
    return Episode(**base)


def remplacer(e: Episode, **champs: Any) -> Episode:
    return dataclasses.replace(e, **champs)


# ── Processus de test (`spawn`) : fonctions de module, sérialisables ────────────────────────────────
def tenir_la_base(chemin: str, secondes: float, pret) -> None:
    """Tient une transaction d'écriture sur la mémoire pendant `secondes` (un autre processus qui écrit)."""
    import sqlite3
    import time

    con = sqlite3.connect(chemin, timeout=5)
    con.execute("BEGIN IMMEDIATE")
    con.execute("INSERT INTO meta (cle, valeur) VALUES ('verrou', 'tenu')")
    pret.set()
    time.sleep(secondes)
    con.rollback()
    con.close()


def ecrire_depuis_un_processus(chemin: str, nombre: int, passe: str) -> None:
    """Écrit `nombre` épisodes d'une passe par un écrivain, comme une récolte dans son processus."""
    from pathlib import Path

    from wisp.memoire.ecrivain import Ecrivain

    ecrivain = Ecrivain(Path(chemin))
    for rang in range(nombre):
        ecrivain.noter(episode(passe=passe, adresse_hachee=f"{rang:016x}"))
    bilan = ecrivain.fermer(delai_s=60)
    assert bilan.perdus == 0 and bilan.ecrits == nombre, bilan


def recolter_en_processus(argv: list[str]) -> None:
    """Une récolte par la ligne de commande, dans son processus (un test la tue net)."""
    from wisp import cli

    cli.main(argv)
