"""Les jeux d'entraînement : rattachement des résultats aux décisions, faits à la date, séparation par hôte et période.

Règles posées d'avance (objectifs v2) :
- une récompense ne repose que sur ce qui s'**observe** : une trajectoire plus courte que l'horizon est **censurée**
  (`resultat` None, exclue), jamais lue comme « aucun incident » ;
- un résultat n'est rattaché qu'aux pages de la **même passe** (et, pour `retrait`, de la même identité) ;
- les faits d'un épisode ne viennent que d'épisodes **strictement antérieurs** (jamais de fuite du futur).
"""

from __future__ import annotations

import dataclasses
from collections import defaultdict
from collections.abc import Sequence

from ..memoire.schema import Episode, LigneDecision
from .banc import (
    COUT_RETRAIT,
    DELAI_DE_BASE_S,
    PAGES_RETRAIT,
    PAGES_RYTHME,
    PAR_SECONDE_DE_DELAI,
    PENALITE_BANNISSEMENT,
    PENALITE_LIMITE,
)


def _pages_suivantes(episodes: Sequence[Episode], apres: float, nombre: int) -> list[list[Episode]]:
    """Les épisodes des `nombre` premières pages (adresses) qui commencent après l'instant `apres`, page par page."""
    pages: dict[str, list[Episode]] = {}
    for e in episodes:
        if e.horodatage > apres:
            if e.adresse_hachee not in pages and len(pages) >= nombre:
                break
            pages.setdefault(e.adresse_hachee, []).append(e)
    return list(pages.values())


def completer_resultats(decisions: Sequence[LigneDecision], episodes: Sequence[Episode]) -> list[LigneDecision]:
    """Remplit `resultat` des décisions `rythme` et `retrait` depuis les épisodes qui suivent, ou le laisse None
    (censure). Les décisions `cran` n'ont pas de résultat ici : leur récompense est celle de leur épisode."""
    par_passe: dict[str, list[Episode]] = defaultdict(list)
    for e in sorted(episodes, key=lambda x: (x.horodatage, x.tentative)):
        par_passe[e.passe].append(e)
    sorties: list[LigneDecision] = []
    for d in decisions:
        resultat = d.resultat
        suite = par_passe.get(d.passe, [])
        if resultat is None and d.point == "rythme":
            pages = _pages_suivantes([e for e in suite if e.hote == d.hote], d.horodatage, PAGES_RYTHME)
            if len(pages) >= PAGES_RYTHME:
                limite = any(e.issue == "limite" for page in pages for e in page)
                ajoute = (float(d.action) - 1.0) * DELAI_DE_BASE_S
                resultat = -PAR_SECONDE_DE_DELAI * ajoute - PENALITE_LIMITE * limite
        elif resultat is None and d.point == "retrait":
            if d.action == "retirer":
                resultat = -COUT_RETRAIT  # observé tout de suite : le coût d'une identité neuve
            else:
                propres = [e for e in suite if e.hote == d.hote and e.identite == d.identite]
                pages = _pages_suivantes(propres, d.horodatage, PAGES_RETRAIT)
                banni = any(e.motif == "bannissement" for page in pages for e in page)
                if banni:
                    resultat = -PENALITE_BANNISSEMENT
                elif len(pages) >= PAGES_RETRAIT:
                    resultat = 0.0
        sorties.append(dataclasses.replace(d, resultat=resultat))
    return sorties
