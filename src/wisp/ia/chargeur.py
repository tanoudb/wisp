"""Le chargeur sûr : le modèle **actif** du registre, ou rien. Jamais d'exception, jamais d'attente.

Un fichier absent ou corrompu, une architecture ou un contexte inconnus, des poids qui ne correspondent pas à
l'empreinte du manifeste : `None` et **une alerte** par lancement ; le moteur applique alors ses règles fixes. Le
décideur rendu est enveloppé (`DecideurProtege`) : un appel qui dépasse le budget (5 ms) ou qui lève rend `None` ; après
`COUPURE` dépassements d'affilée, le décideur est coupé pour le reste de la passe.
"""

from __future__ import annotations

import json
import os
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

from ..encodeurs import registre
from ..memoire.faits import Faits
from ..reglages import RACINE
from .bandit import BanditReference
from .decision import Decision

NOM_MODELE = "decision-bandit"
BUDGET_MS = 5.0
COUPURE = 3


def racine_modeles() -> Path:
    """Le registre des modèles : `WISP_MODELES` s'il est posé (tests, autre disque), sinon `outputs/modeles/`."""
    valeur = os.environ.get("WISP_MODELES")
    return Path(valeur) if valeur else RACINE / "outputs" / "modeles"


class DecideurProtege:
    """Enveloppe un décideur : budget de temps, erreurs comptées, coupure après trois dépassements d'affilée."""

    def __init__(self, decideur: Any, budget_ms: float = BUDGET_MS) -> None:
        self._decideur = decideur
        self.budget_ms = budget_ms
        self.nom = decideur.nom
        self.version = decideur.version
        self.depassements = 0  # au total
        self.erreurs = 0
        self._d_affilee = 0
        self.coupe = False

    def decider(
        self,
        point: str,
        contexte: Mapping[str, float | str],
        possibles: Sequence,
        faits: Faits | None = None,
        *,
        exploration_permise: bool = False,
    ) -> Decision | None:
        if self.coupe:
            return None
        debut = time.perf_counter()
        try:
            d = self._decideur.decider(point, contexte, possibles, faits, exploration_permise=exploration_permise)
        except Exception:  # noqa: BLE001 — un modèle qui plante : règles fixes
            self.erreurs += 1
            return None
        if (time.perf_counter() - debut) * 1000.0 > self.budget_ms:
            self.depassements += 1
            self._d_affilee += 1
            if self._d_affilee >= COUPURE:
                self.coupe = True
            return None
        self._d_affilee = 0
        return d


def _alerte_stderr(message: str) -> None:
    print(f"Alerte : {message}", file=sys.stderr)


def _a_reentrainer(nom: str, version: str, racine_memoire: Path | None) -> bool:
    """La lignée (mémoire des sites) dit-elle que ce modèle dépend de données oubliées ? Une mémoire absente ou
    illisible ne dit rien (False) : le modèle n'est pas écarté pour une panne de lecture."""
    try:
        from .. import memoire as memoire_des_sites
        from ..memoire import base as base_memoire
        from ..memoire.instantanes import composant_a_reentrainer

        chemin = (racine_memoire or memoire_des_sites.racine()) / memoire_des_sites.NOM_PARTAGEE
        if not chemin.is_file():
            return False
        con = base_memoire.ouvrir(chemin, lecture_seule=True)
        try:
            return composant_a_reentrainer(con, "modele", nom, version)
        finally:
            con.close()
    except Exception:  # noqa: BLE001
        return False


def charger_decideur(
    racine: Path | None = None,
    *,
    budget_ms: float = BUDGET_MS,
    nom: str = NOM_MODELE,
    alerte: Callable[[str], None] | None = None,
    racine_memoire: Path | None = None,
) -> DecideurProtege | None:
    """Le modèle actif de `nom`, enveloppé ; `None` sans version active, ou si quoi que ce soit est illisible."""
    racine = racine or racine_modeles()
    dire = alerte or _alerte_stderr
    try:
        version = registre.version_active(racine, "modele", nom)
    except Exception:  # noqa: BLE001
        return None
    if version is None:
        return None
    try:
        dossier = registre.dossier_de(racine, "modele", nom, version)
        manifeste = json.loads((dossier / "manifeste.json").read_text(encoding="utf-8"))
        modele = BanditReference.de_dict(json.loads((dossier / "poids.json").read_text(encoding="utf-8")))
        if modele.empreinte_poids() != manifeste.get("empreinte_poids"):
            raise ValueError("les poids ne correspondent pas à l'empreinte du manifeste")
        if _a_reentrainer(nom, version, racine_memoire):
            dire(f"modèle « {nom} » version {version} entraîné sur des données oubliées : à réentraîner, règles fixes")
            return None
    except Exception as erreur:  # noqa: BLE001 — jamais d'exception : règles fixes, une alerte
        dire(f"modèle « {nom} » version {version} illisible ({type(erreur).__name__}) : règles fixes")
        return None
    return DecideurProtege(modele, budget_ms)
