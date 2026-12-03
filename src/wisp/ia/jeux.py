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
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from ..memoire.faits import Faits
from ..memoire.instantanes import lire_episodes
from ..memoire.schema import Episode, LigneDecision
from .banc import (
    COUT_RETRAIT,
    DELAI_DE_BASE_S,
    PAGES_RETRAIT,
    PAGES_RYTHME,
    PAR_SECONDE_DE_DELAI,
    PENALITE_BANNISSEMENT,
    PENALITE_LIMITE,
    recompense_cran,
)
from .collecte import DEBUT_EPOQUE, faits_de_l_historique
from .contexte import ContexteV1, contexte_de


def _pages_suivantes(episodes: Sequence[Episode], apres: float, nombre: int) -> list[list[Episode]]:
    """Les épisodes des `nombre` premières pages (adresses) qui commencent après l'instant `apres`, page par page."""
    pages: dict[str, list[Episode]] = {}
    for e in episodes:
        if e.horodatage > apres:
            if e.adresse_hachee not in pages and len(pages) >= nombre:
                break
            pages.setdefault(e.adresse_hachee, []).append(e)
    return list(pages.values())


def completer_resultats(
    decisions: Sequence[LigneDecision], episodes: Sequence[Episode], *, delai_connu: bool = True
) -> list[LigneDecision]:
    """Remplit `resultat` des décisions `rythme` et `retrait` depuis les épisodes qui suivent, ou le laisse None
    (censure). Les décisions `cran` n'ont pas de résultat ici : leur récompense est celle de leur épisode.
    `delai_connu` : vrai pour le simulateur, dont le délai de base est fixé (`DELAI_DE_BASE_S`) ; faux pour des
    données réelles, où le délai ajouté dépend du rythme configuré et n'est pas journalisé : le résultat d'un
    `rythme` reste alors censuré plutôt que calculé avec un délai inventé."""
    par_passe: dict[str, list[Episode]] = defaultdict(list)
    for e in sorted(episodes, key=lambda x: (x.horodatage, x.tentative)):
        par_passe[e.passe].append(e)
    sorties: list[LigneDecision] = []
    for d in decisions:
        resultat = d.resultat
        suite = par_passe.get(d.passe, [])
        if resultat is None and d.point == "rythme" and delai_connu:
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


# ── Les faits à la date : ceux que Wisp aurait eus au lancement de la passe ────────────────────────────────────
def faits_a_la_date(episodes: Sequence[Episode]) -> Iterator[tuple[Episode, Faits | None]]:
    """Pour chaque épisode, les faits de (hôte, type de page) calculés avec les seuls épisodes des passes
    **strictement antérieures** (le moteur lit ses faits une fois par lancement ; expiration de 30 jours) :
    jamais de fuite du futur."""
    debut_passe: dict[str, float] = {}
    for e in episodes:
        debut_passe[e.passe] = min(debut_passe.get(e.passe, e.horodatage), e.horodatage)
    par_cle: dict[tuple[str, str], list[Episode]] = defaultdict(list)
    for e in episodes:
        par_cle[(e.hote, e.type_page)].append(e)
    cache: dict[tuple[str, str, str], Faits | None] = {}
    for e in episodes:
        cle = (e.hote, e.type_page, e.passe)
        if cle not in cache:
            debut = debut_passe[e.passe]
            # Passe antérieure ET épisode antérieur au lancement : une passe concurrente qui continue après
            # le départ de celle-ci ne fuit pas son futur.
            avant = [x for x in par_cle[(e.hote, e.type_page)] if debut_passe[x.passe] < debut and x.horodatage < debut]
            cache[cle] = faits_de_l_historique(avant, e.hote, e.type_page, debut_passe[e.passe])
        yield e, cache[cle]


def jour_de(e: Episode | LigneDecision) -> int:
    """Le jour simulé d'un épisode du banc (`DEBUT_EPOQUE` + 86 400 s par jour)."""
    return int((e.horodatage - DEBUT_EPOQUE) // 86_400)


# ── Les échantillons du point `cran` ─────────────────────────────────────────────────────────────────────────
@dataclass(frozen=True)
class EchantillonCran:
    id_episode: str
    hote: str
    type_page: str
    horodatage: float
    jour: int
    contexte: list[float]
    action: str
    issue: str
    recompense: float
    propension: float
    distribution: dict[str, float] | None
    possibles: tuple[str, ...]
    observation_contexte: Mapping[str, float | str]
    cout_requetes: int = 1
    cout_ms: int = 0
    motif: str = "aucun"


def recompense_episode(e: Episode) -> float:
    return recompense_cran(str(e.issue), e.cout_requetes, e.cout_ms)


def echantillons_cran(
    episodes: Sequence[Episode],
    contexte: ContexteV1,
    cout: Callable[[Episode], float] = recompense_episode,
) -> list[EchantillonCran]:
    """Les décisions de départ : seulement `tentative == 1`, issue connue (les interrompues sont exclues). Les montées
    qui suivent sont des règles fixes déterministes : elles n'entrent pas dans l'évaluation hors politique."""
    sortie: list[EchantillonCran] = []
    for e, faits in faits_a_la_date(sorted(episodes, key=lambda x: (x.horodatage, x.tentative))):
        if e.tentative != 1 or e.issue is None:
            continue
        ctx = contexte_de(e.observation_avant, faits)
        sortie.append(
            EchantillonCran(
                id_episode=e.id, hote=e.hote, type_page=e.type_page, horodatage=e.horodatage, jour=jour_de(e),
                contexte=contexte.vectoriser(ctx), action=e.action, issue=e.issue, recompense=cout(e),
                propension=e.propension, distribution=e.distribution, possibles=e.actions_possibles,
                observation_contexte=ctx, cout_requetes=e.cout_requetes, cout_ms=e.cout_ms, motif=e.motif,
            )
        )  # fmt: skip
    return sortie


@dataclass(frozen=True)
class EchantillonDecision:
    point: str
    action: str
    contexte: list[float]
    recompense: float
    hote: str
    jour: int


def echantillons_decisions(
    decisions: Sequence[LigneDecision], contexte: ContexteV1, point: str
) -> list[EchantillonDecision]:
    """Les décisions `rythme` ou `retrait` dont le résultat est observé (les trajectoires censurées sont exclues)."""
    return [
        EchantillonDecision(d.point, d.action, contexte.vectoriser(d.contexte), float(d.resultat), d.hote, jour_de(d))
        for d in decisions
        if d.point == point and d.resultat is not None
    ]


# ── La séparation entraînement / évaluation ──────────────────────────────────────────────────────────────────
class SeparationRefusee(ValueError):
    """Les jeux d'entraînement et d'évaluation partagent un hôte ou une période."""


@dataclass(frozen=True)
class JeuSepare:
    entrainement: list[Episode]
    evaluation: list[Episode]
    hotes_entrainement: frozenset[str]
    hotes_evaluation: frozenset[str]
    coupure_jour: int


def verifier_separation(entrainement: Sequence[Episode], evaluation: Sequence[Episode], coupure_jour: int) -> None:
    communs = {e.hote for e in entrainement} & {e.hote for e in evaluation}
    if communs:
        raise SeparationRefusee(f"hôte(s) commun(s) à l'entraînement et à l'évaluation : {sorted(communs)[:5]}")
    if any(jour_de(e) >= coupure_jour for e in entrainement) or any(jour_de(e) < coupure_jour for e in evaluation):
        raise SeparationRefusee(f"les périodes se chevauchent autour du jour {coupure_jour}")


def separer(
    episodes: Sequence[Episode],
    *,
    hotes_evaluation: Sequence[str],
    jour_de_coupure: int,
    hotes_entrainement: Sequence[str] | None = None,
) -> JeuSepare:
    """L'entraînement = épisodes des **autres** hôtes **avant** `jour_de_coupure` ; l'évaluation = épisodes des hôtes
    d'évaluation **à partir de** ce jour. Hôtes disjoints **et** périodes disjointes, vérifié ; sinon
    `SeparationRefusee`. `hotes_entrainement` (facultatif) fixe la liste ; un hôte commun est alors refusé."""
    ev = frozenset(hotes_evaluation)
    if hotes_entrainement is not None and ev & set(hotes_entrainement):
        raise SeparationRefusee(f"hôte(s) commun(s) : {sorted(ev & set(hotes_entrainement))[:5]}")
    entrainement = [
        e for e in episodes if e.hote not in ev and jour_de(e) < jour_de_coupure
        and (hotes_entrainement is None or e.hote in set(hotes_entrainement))
    ]  # fmt: skip
    evaluation = [e for e in episodes if e.hote in ev and jour_de(e) >= jour_de_coupure]
    verifier_separation(entrainement, evaluation, jour_de_coupure)
    return JeuSepare(
        entrainement, evaluation, frozenset(e.hote for e in entrainement), frozenset(e.hote for e in evaluation),
        jour_de_coupure,
    )  # fmt: skip


def construire_jeu(racine_instantanes: Path, nom: str, filtres_declares: Mapping[str, object]) -> list[Episode]:
    """Lit un instantané. Refuse tout épisode d'une mission sensible, et un mélange `reel` + `banc` que
    `filtres_declares` (`melange_reel_banc: true`) ne déclare pas : tout jeu d'entraînement déclare ses filtres."""
    episodes = lire_episodes(nom, racine_instantanes)
    if any(e.mission.startswith("sensible") for e in episodes):
        raise ValueError(f"instantané « {nom} » : une mission sensible n'entre dans aucun jeu d'entraînement")
    sources = {"reel" if e.source == "reel" else "banc" for e in episodes}
    if sources == {"reel", "banc"} and not filtres_declares.get("melange_reel_banc"):
        raise ValueError(f"instantané « {nom} » : réel et banc mélangés sans filtre déclaré (melange_reel_banc)")
    return episodes
