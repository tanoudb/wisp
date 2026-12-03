"""Les commandes `wisp modele` : entraîner un candidat, lister, revenir. Aucun réseau, aucune écriture hors du registre.

Un modèle entraîné est un **candidat** : il n'est jamais actif tant que `wisp modele activer` (après évaluation) ne le
dit pas. Le manifeste est immuable ; les rapports d'évaluation s'écrivent à côté (`registre.ecrire_rapport`).
"""

from __future__ import annotations

import datetime as dt
from pathlib import Path
from typing import Any

from ..encodeurs import registre
from ..memoire.instantanes import InstantaneRefuse, lire_decisions, lire_episodes, lire_manifeste
from ..memoire.producteur import commit_de_wisp
from . import bandit
from .chargeur import NOM_MODELE, racine_modeles
from .contexte import VERSION_CONTEXTE, ContexteV1
from .jeux import echantillons_cran, echantillons_decisions, jour_de


class ModeleRefuse(ValueError):
    """Une entrée invalide pour `wisp modele` : instantané absent, sensible, trop pauvre ; version inconnue."""


def _charger_instantane(nom: str, racine_memoire: Path | None) -> tuple[list, list]:
    try:
        episodes = lire_episodes(nom, racine_memoire)
        decisions = lire_decisions(nom, racine_memoire)
    except FileNotFoundError:
        raise ModeleRefuse(f"instantané « {nom} » introuvable") from None
    except InstantaneRefuse as erreur:
        raise ModeleRefuse(str(erreur)) from None
    if any(e.mission.startswith("sensible") for e in episodes):
        raise ModeleRefuse(f"instantané « {nom} » : une mission sensible n'entre dans aucun jeu d'entraînement")
    return episodes, decisions


def entrainer(
    instantane: str,
    *,
    nom: str = NOM_MODELE,
    graine: int = 1,
    jour_de_coupure: int | None = None,
    racine_memoire: Path | None = None,
    racine: Path | None = None,
) -> dict[str, Any]:
    """Entraîne un bandit sur un instantané et l'enregistre comme **candidat**. `jour_de_coupure` : seuls les épisodes
    et décisions des jours **avant** lui servent (jours simulés du banc). Rend le manifeste."""
    episodes, decisions = _charger_instantane(instantane, racine_memoire)
    if jour_de_coupure is not None:
        episodes = [e for e in episodes if jour_de(e) < jour_de_coupure]
        decisions = [d for d in decisions if jour_de(d) < jour_de_coupure]
    contexte = ContexteV1()
    modele = bandit.BanditReference(contexte, graine)
    modele.entrainer(
        echantillons_cran(episodes, contexte),
        rythme=echantillons_decisions(decisions, contexte, "rythme"),
        retrait=echantillons_decisions(decisions, contexte, "retrait"),
    )
    if modele.nb_parametres == 0:
        raise ModeleRefuse(
            f"instantané « {instantane} » : pas assez d'exemples (au moins {bandit.MIN_ECHANTILLONS} par action)"
        )
    source = lire_manifeste(instantane, racine_memoire)
    manifeste = {
        "nom": nom,
        "version": modele.version,
        "architecture": bandit.VERSION_ARCHITECTURE,
        "reglages": {
            "lambda": bandit.LAMBDA,
            "iterations": bandit.ITERATIONS,
            "tirages_propension": bandit.TIRAGES_PROPENSION,
            "min_echantillons": bandit.MIN_ECHANTILLONS,
            "groupes": list(contexte.groupes),
        },
        "encodeur": {"nom": contexte.encodeur.nom, "version": contexte.encodeur.version},
        "version_contexte": VERSION_CONTEXTE,
        "instantane": {"nom": instantane, "empreinte": source.empreinte, "jour_de_coupure": jour_de_coupure},
        "graine": graine,
        "commit": commit_de_wisp(),
        "empreinte_poids": modele.empreinte_poids(),
        "cout_par_cran": modele._duree_s,
        "effectifs": modele.effectifs,
        "nb_parametres": modele.nb_parametres,
        "cree_le": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
    }
    try:
        registre.enregistrer(racine or racine_modeles(), "modele", manifeste, {"poids.json": modele.en_dict()})
    except registre.RegistreRefuse as erreur:
        raise ModeleRefuse(str(erreur)) from None
    return manifeste


def lister(nom: str = NOM_MODELE, racine: Path | None = None) -> list[dict[str, Any]]:
    try:
        return registre.lister(racine or racine_modeles(), "modele", nom)
    except registre.RegistreRefuse as erreur:
        raise ModeleRefuse(str(erreur)) from None


def revenir(nom: str = NOM_MODELE, racine: Path | None = None) -> str:
    try:
        return registre.revenir(racine or racine_modeles(), "modele", nom)
    except registre.RegistreRefuse as erreur:
        raise ModeleRefuse(str(erreur)) from None
