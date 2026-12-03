"""Deux règles simples tirées des faits, sans aucun modèle : le cran de départ, et un ralentissement.

Elles ne s'appliquent qu'avec `--cerveau` (ou `cerveau: true` dans la recette ; `--sans-cerveau` l'emporte) et ne
touchent à aucune garde : le cran de départ ne fait que monter plus tôt (jamais redescendre vers un cran refusé), et
le multiplicateur de rythme est toujours ≥ 1 (il allonge le délai calculé, jamais ne le raccourcit). Sans fait
utilisable, elles rendent la main aux règles fixes.
"""

from __future__ import annotations

from collections.abc import Sequence

from .faits import Faits
from .schema import CRANS

# La version de chaque politique, écrite ici : on l'incrémente quand la façon de choisir change (jamais le commit).
# `regles-fixes` : la montée par cran du moteur `auto` (`escalade.py`) ; `regles-memoire` : le cran de départ de
# `cran_de_depart` ci-dessous.
# `collecte-eps` : la collecte à exploration ε (`wisp.ia.exploration`) ; `bandit-reference` : la version réelle est
# celle du modèle, passée à l'écriture (`Avant.version_politique`).
VERSIONS_POLITIQUE = {"regles-fixes": "1", "regles-memoire": "1", "collecte-eps": "1", "bandit-reference": "dynamique"}

MULTIPLICATEUR_MAX = 4.0
PAR_LIMITE = 0.5  # chaque limite de débit récente allonge le délai de moitié
PAR_DEFI = 0.25  # chaque défi récent, d'un quart


def _rang(cran: str) -> int:
    return CRANS.index(cran) if cran in CRANS else -1


def cran_de_depart(faits: Faits | None, crans_disponibles: Sequence[str]) -> str | None:
    """Le cran qui a suffi s'il est disponible ; sinon le plus haut cran disponible qui n'est pas plus haut que lui
    (un cran avec identité, sans identité fournie, retombe sur `navigateur`) ; None : les règles fixes."""
    if faits is None or faits.cran_qui_suffit is None or faits.cran_qui_suffit not in CRANS:
        return None
    if faits.cran_qui_suffit in crans_disponibles:
        return faits.cran_qui_suffit
    plafond = _rang(faits.cran_qui_suffit)
    possibles = [c for c in crans_disponibles if 0 <= _rang(c) <= plafond]
    return max(possibles, key=_rang) if possibles else None


def multiplicateur_rythme(faits: Faits | None) -> float:
    """≥ 1 ; 1 sans faits ; plus de limites et de défis récents ralentissent, au plus ×4."""
    if faits is None:
        return 1.0
    brut = 1.0 + PAR_LIMITE * max(0, faits.limites_recentes) + PAR_DEFI * max(0, faits.defis_recents)
    return min(MULTIPLICATEUR_MAX, max(1.0, brut))
