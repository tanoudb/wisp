"""Durée des pages de défi d'une session : garder dispersées les durées de page que l'Arena relit.

Défaut mesuré (campagne 156, niveau 07 sans corrélation, 2 passages sur 15 arrêtés ; même signal à la 154, sans arrêt,
et à la 116) : l'Arena relit à chaque empreinte le coefficient de variation (CV) des durées de page déjà reçues
(détecteur `comportement`, signal `duree_pages_reguliere`, poids 0,4, sous 0,2). À la première vraie page, elle n'a
reçu que les relevés des trois pages de défi : PoW (durée du calcul, 1 à 10 s au niveau 07), Turnstile et reCAPTCHA
(durée des widgets de test, environ 5 à 11 s et 5 s). Quand le PoW tombe vers 5 s, les trois se ressemblent : CV de
0,08 à 0,19, score 0,4 au-dessus du seuil 0,3 du niveau 07, arrêt à la page gardée suivante.

Ce module ne fait aucune requête. Sur une page de défi dont il choisit le moment de l'envoi (Turnstile, reCAPTCHA), le
moteur lui donne les durées des pages précédentes de la session et le temps déjà passé sur la page en cours ; le module
répond combien de temps rester encore (`attente`). Seul l'allongement est possible : la page PoW se redirige seule.
Une page, pour le moteur, va d'une navigation du cadre principal à la suivante, comme un relevé de l'observateur de
l'Arena (les défis sont servis sur l'adresse demandée, et le PoW finit souvent pendant l'interaction qui suit le
chargement : seules les navigations donnent les limites des pages).

Règle : une courte hésitation (log-normale, 0,2 à 3 s) sur chaque page réglable. Dès que l'Arena aura au moins trois
durées (deux pages déjà quittées), la page en cours est allongée juste assez pour que le CV, sortie comprise
(`reste_s`), atteigne une cible tirée à chaque fois entre 0,35 et 0,5 : loin de 0,2, car le minuteur du moteur n'est
pas celui de l'observateur, et jamais la même, pour ne pas créer une autre régularité. L'allongement est borné
(`attente_max_s`). Si la cible est hors d'atteinte (une longue session, où une page de plus ne change presque rien) :
aucune attente si le CV est déjà au-dessus de `plancher_cv`, sinon la durée (minimale ou maximale) au meilleur CV.

Banc (`tests/test_duree_defis.py`, modèle : les 45 triplets mesurés au niveau 07, minuteurs décalés d'au plus 0,5 s) :
sans correctif, 7,7 % des débuts de session ont un CV sous 0,2 ; avec, aucun sur 20 000, pour une attente moyenne
d'environ 1,7 s par page réglable.
"""

from __future__ import annotations

import math
import random
from collections.abc import Sequence
from dataclasses import dataclass

from ..lecture import duree_a_quantile


@dataclass(frozen=True)
class ReglagesDurees:
    """`cible_cv` : bornes de la cible tirée ; `plancher_cv` : CV jugé suffisant quand la cible est hors d'atteinte ;
    `hesitation_s` : (minimum, médiane, maximum) de l'hésitation ; `reste_s` : temps estimé entre l'appel et la sortie
    de la page (pause, souris, clic, navigation) ; `pas_s` : pas de la recherche de la durée."""

    cible_cv: tuple[float, float] = (0.35, 0.5)
    plancher_cv: float = 0.3
    hesitation_s: tuple[float, float, float] = (0.2, 0.6, 3.0)
    reste_s: float = 1.0
    attente_max_s: float = 15.0
    pas_s: float = 0.1


def coefficient_de_variation(durees: Sequence[float]) -> float:
    """Écart type (d'échantillon, comme l'Arena) sur moyenne ; infini sous deux valeurs (rien à juger)."""
    n = len(durees)
    if n < 2:
        return math.inf
    moyenne = sum(durees) / n
    if moyenne <= 0:
        return math.inf
    variance = sum((d - moyenne) ** 2 for d in durees) / (n - 1)
    return math.sqrt(variance) / moyenne


class DureesDesDefis:
    """Décide l'attente sur une page de défi réglable. Le hasard est injecté (tests, graine)."""

    def __init__(self, reglages: ReglagesDurees | None = None, alea: random.Random | None = None) -> None:
        self.reglages = reglages or ReglagesDurees()
        self._alea = alea or random.Random()

    def attente(self, precedentes: Sequence[float], ecoule_s: float) -> float:
        """Combien de secondes rester encore sur la page en cours. `precedentes` : durées (s) des pages déjà quittées
        dans la session ; `ecoule_s` : temps déjà passé sur la page en cours."""
        r = self.reglages
        ecoule = max(ecoule_s, 0.0)
        q = min(max(self._alea.random(), 1e-9), 1 - 1e-9)
        depart = ecoule + duree_a_quantile(r.hesitation_s, q)
        anciennes = [d for d in precedentes if d > 0]
        if len(anciennes) < 2:  # l'Arena n'aura pas encore trois durées : rien à disperser
            return depart - ecoule
        cible = self._alea.uniform(*r.cible_cv)
        limite = max(depart, ecoule + r.attente_max_s)

        def cv(t: float) -> float:
            return coefficient_de_variation([*anciennes, t + r.reste_s])

        t = depart
        while t <= limite:
            if cv(t) >= cible:
                return t - ecoule
            t += r.pas_s
        if cv(depart) >= r.plancher_cv:
            return depart - ecoule
        # Le CV d'une valeur ajoutée est minimal près de la moyenne, maximal à un bout.
        return max((depart, limite), key=cv) - ecoule
