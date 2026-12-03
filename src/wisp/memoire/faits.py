"""Faits dérivés : des vues recalculables des épisodes, jamais stockées (changer leur calcul ne migre rien).

Un fait est clé par **hôte normalisé + type de page + empreinte de la recette** : une recette changée ne réutilise
pas les faits de l'ancienne. Rien de plus vieux que l'expiration (30 jours par défaut). La mémoire privée d'une mission
sensible prime sur la partagée : si elle a des épisodes pour la clé, la partagée n'est pas lue.

Pour chaque cran essayé, seule sa **dernière tentative décisive** compte (issue `ok`, `304`, `bloque`, `defi` ou
`vide`) : un site qui change de comportement est suivi. Le cran qui a suffi est le plus léger dont la dernière tentative
décisive a réussi ; les crans perdants sont ceux dont elle a échoué.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass

from ..hotes import normaliser
from . import base
from .schema import CRANS, Episode

EXPIRATION_J = 30
DECISIVES = frozenset({"ok", "304", "bloque", "defi", "vide"})
REUSSIES = frozenset({"ok", "304"})


@dataclass(frozen=True)
class Faits:
    cran_qui_suffit: str | None
    crans_perdants: frozenset[str]
    limites_recentes: int
    defis_recents: int
    age_j: float


def _episodes(con: sqlite3.Connection | None, hote: str, type_page: str, empreinte: str, depuis: float):
    if con is None:
        return []
    try:
        return list(
            base.lire_episodes(
                con, "hote = ? AND type_page = ? AND empreinte_recette = ? AND horodatage >= ?",
                (hote, type_page, empreinte, depuis),
            )
        )  # fmt: skip
    except sqlite3.Error:
        return []  # une mémoire illisible ne donne aucun fait : retour aux règles fixes


def _deduire(episodes: list[Episode], maintenant: float) -> Faits:
    derniers: dict[str, Episode] = {}
    for e in sorted(episodes, key=lambda x: (x.horodatage, x.tentative)):
        if e.issue in DECISIVES:
            # Le cran qui a lu la page, pas l'action décidée : après un repli (le cran tiré ne s'ouvre pas), les deux
            # diffèrent et l'issue est celle du cran qui a réellement lu.
            lu = e.observation_avant.explicite.get("cran", e.action) if e.observation_avant is not None else e.action
            derniers[str(lu)] = e
    reussis = [c for c in CRANS if c in derniers and derniers[c].issue in REUSSIES]
    perdants = frozenset(c for c, e in derniers.items() if e.issue not in REUSSIES)
    recent = max(e.horodatage for e in episodes)
    return Faits(
        cran_qui_suffit=reussis[0] if reussis else None,
        crans_perdants=perdants,
        limites_recentes=sum(1 for e in episodes if e.issue == "limite"),
        defis_recents=sum(1 for e in episodes if e.issue == "defi"),
        age_j=max(0.0, (maintenant - recent) / 86400),
    )


def faits(
    con_partagee: sqlite3.Connection | None,
    con_privee: sqlite3.Connection | None,
    hote: str,
    type_page: str,
    empreinte_recette: str,
    maintenant: float,
    expiration_j: int = EXPIRATION_J,
) -> Faits | None:
    """Les faits de la clé (hôte, type de page, recette), ou None s'il n'y en a aucun d'utilisable."""
    depuis = maintenant - expiration_j * 86400
    hote = normaliser(hote)
    episodes = _episodes(con_privee, hote, type_page, empreinte_recette, depuis)
    if not episodes:
        episodes = _episodes(con_partagee, hote, type_page, empreinte_recette, depuis)
    return _deduire(episodes, maintenant) if episodes else None
