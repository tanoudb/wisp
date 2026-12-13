"""L'exploration bornée : jamais sur une vraie récolte, seulement sur le faux site, le laboratoire local et les sites
listés avec leur autorisation écrite (`experiences/sites-autorises.yaml`).

`hote_d_experience` est le **seul** endroit qui décide si un hôte peut servir d'expérience. La politique de collecte
mélange la décision de base et le hasard : `π(a) = (1 − ε) × base(a) + ε / n`, puis tire l'action **dans** `π` : la
propension écrite est exactement la probabilité du tirage. Sur un hôte hors expérience, rien n'est tiré : la décision
de base passe telle quelle.
"""

from __future__ import annotations

import os
import random
from collections.abc import Mapping, Sequence
from pathlib import Path

import yaml

from ..hotes import normaliser
from ..reglages import racine
from .decision import Decision

EPSILON_MAX = 0.3
EPSILON_HASARD = 1.0  # tirage uniforme : seulement par `--generation hasard`, jamais par `--exploration`
HOTES_LOCAUX = frozenset({"127.0.0.1", "localhost", "::1"})
VARIABLE = "WISP_EXPERIENCES"
VERSION_COLLECTE = "collecte-eps@1"


class ExperienceRefusee(ValueError):
    """La liste des sites d'expérience est mal formée, ou une exploration est demandée hors des hôtes autorisés."""


def chemin_par_defaut() -> Path:
    """La liste d'expérience du projet qui embarque le moteur : `<racine de travail>/experiences/sites-autorises.yaml`
    (`WISP_RACINE`), sinon celle du dépôt. Absent : aucune exploration (`WISP_EXPERIENCES` le déplace)."""
    return racine() / "experiences" / "sites-autorises.yaml"


def charger_sites_autorises(chemin: Path | None = None) -> dict[str, str]:
    """Hôte normalisé → texte de l'autorisation. Un fichier absent ou une liste vide : aucun site."""
    if chemin is None:
        voulu = os.environ.get(VARIABLE)
        chemin = Path(voulu) if voulu else chemin_par_defaut()
    if not Path(chemin).is_file():
        return {}
    contenu = yaml.safe_load(Path(chemin).read_text(encoding="utf-8")) or {}
    sites = contenu.get("sites") or []
    if not isinstance(sites, list):
        raise ExperienceRefusee("sites-autorises : `sites` doit être une liste")
    resultat: dict[str, str] = {}
    for ligne in sites:
        hote = normaliser(str(ligne.get("hote", ""))) if isinstance(ligne, dict) else ""
        autorisation = str(ligne.get("autorisation", "")).strip() if isinstance(ligne, dict) else ""
        if not hote or not autorisation:
            raise ExperienceRefusee("sites-autorises : chaque site porte un hôte et une `autorisation` non vide")
        resultat[hote] = autorisation
    return resultat


def hote_d_experience(hote: str, sites: Mapping[str, str]) -> bool:
    """Vrai pour le bouclage, `localhost` et tout `*.localhost`, ou un hôte de `sites` ; faux sinon."""
    h = normaliser(hote)
    return h in HOTES_LOCAUX or h.endswith(".localhost") or h in sites


class Exploration:
    def __init__(self, epsilon: float, graine: int, sites: Mapping[str, str]) -> None:
        if not (0.0 <= epsilon <= EPSILON_MAX or epsilon == EPSILON_HASARD):
            raise ExperienceRefusee(f"epsilon hors de [0, {EPSILON_MAX}] : {epsilon}")
        self.epsilon = epsilon
        self._rng = random.Random(f"exploration:{graine}")
        self._sites = dict(sites)
        self._arretes: set[str] = set()
        self._explorations = 0

    def permise(self, hote: str) -> bool:
        """Exploration permise sur cet hôte maintenant ? À demander **avant** tout tirage (décideur compris)."""
        return normaliser(hote) not in self._arretes and hote_d_experience(hote, self._sites)

    def hote_arrete(self, hote: str) -> None:
        """Un refus explicite ou un bannissement : plus aucune exploration sur cet hôte pour la passe."""
        self._arretes.add(normaliser(hote))

    def explorations(self) -> int:
        return self._explorations

    def choisir(self, point: str, hote: str, base: Decision | None, possibles: Sequence) -> Decision | None:
        """La décision de collecte. Hors expérience : `base` telle quelle (ou None). Sinon : un tirage dans la
        distribution mélangée, propension exacte."""
        if not self.permise(hote) or not possibles:
            return base
        cles = [str(a) for a in possibles]
        n = len(cles)
        base_dist = (
            {c: 1.0 / n for c in cles} if base is None else {c: float(base.distribution.get(c, 0.0)) for c in cles}
        )
        pi = {c: (1.0 - self.epsilon) * base_dist[c] + self.epsilon / n for c in cles}
        total = sum(pi.values())
        pi = {c: p / total for c, p in pi.items()}
        u = self._rng.random()
        cumul, choisi = 0.0, cles[-1]
        for c in cles:
            cumul += pi[c]
            if u < cumul:
                choisi = c
                break
        if pi[choisi] <= 0.0:  # arrondi en bout de course : le dernier cran de probabilité non nulle
            choisi = next(c for c in reversed(cles) if pi[c] > 0.0)
        action = possibles[cles.index(choisi)]
        if base is not None and str(base.action) != choisi:
            self._explorations += 1
        return Decision(
            point=point,
            action=action,
            possibles=tuple(possibles),
            politique="collecte-eps",
            version_politique=VERSION_COLLECTE,
            propension=pi[choisi],
            distribution=pi,
            contexte={} if base is None else dict(base.contexte),
        )
