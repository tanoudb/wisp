"""Qualité du jeu de données : effectifs, défauts, doublons, trajectoires incomplètes, dérive.

Une **trajectoire** = les tentatives d'une identité sur un hôte pendant une passe de la mémoire (un lancement). Elle est
**incomplète** si sa passe n'a pas de fin (récolte tuée net : Ctrl-C non rattrapé, panne de courant, `SIGKILL`), si sa
suite de numéros de séquence a un trou, ou si une de ses tentatives n'a pas d'issue (requête coupée) ; une page dont
la dernière tentative n'a pas d'issue est une « chaîne sans issue finale ». Une trajectoire incomplète n'est jamais
comptée comme réussie : elle est exclue des instantanés par défaut (`instantanes.geler`).

Dérive : entre la première et la seconde moitié de la période (au milieu du temps), PSI de chaque signal numérique et
taux de chaque issue par hôte hors de l'intervalle de Wilson de la première moitié (seuils :
`docs/ia/objectifs-et-metriques.md`).
"""

from __future__ import annotations

import sqlite3
from collections import Counter, defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import asdict, dataclass, field
from typing import Any

from ..ia.metriques import niveau_psi, psi, wilson
from . import base
from .schema import ISSUES, Episode, defauts_observation, valider

EFFECTIF_DERIVE_MIN = 20  # sous ce nombre d'épisodes par moitié, aucune dérive n'est calculée (trop peu pour juger)


@dataclass(frozen=True)
class Filtres:
    """Le choix des épisodes : chaque filtre vide laisse tout passer. `depuis` et `jusqu_a` : horodatages (secondes)."""

    sources: tuple[str, ...] = ()
    hotes: tuple[str, ...] = ()
    depuis: float | None = None
    jusqu_a: float | None = None
    missions: tuple[str, ...] = ()

    def sql(self) -> tuple[str, list[Any]]:
        clauses: list[str] = []
        parametres: list[Any] = []
        for colonne, valeurs in (("source", self.sources), ("hote", self.hotes), ("mission", self.missions)):
            if valeurs:
                clauses.append(f"{colonne} IN ({', '.join('?' * len(valeurs))})")
                parametres.extend(valeurs)
        if self.depuis is not None:
            clauses.append("horodatage >= ?")
            parametres.append(self.depuis)
        if self.jusqu_a is not None:
            clauses.append("horodatage <= ?")
            parametres.append(self.jusqu_a)
        return " AND ".join(clauses), parametres

    def en_dict(self) -> dict[str, Any]:
        return {k: (list(v) if isinstance(v, tuple) else v) for k, v in asdict(self).items()}


def episodes(con: sqlite3.Connection, filtres: Filtres) -> list[Episode]:
    """Les épisodes choisis, triés par horodatage puis id."""
    clause, parametres = filtres.sql()
    return sorted(base.lire_episodes(con, clause, parametres), key=lambda e: (e.horodatage, e.id))


@dataclass
class RapportQualite:
    effectifs: dict[str, dict[str, int]]
    defauts_schema: int
    doublons: int
    valeurs_hors_bornes: int
    trajectoires_incompletes: list[dict[str, Any]]
    taux_incompletes: float
    derive: dict[str, Any]
    total: int = 0
    exemples_defauts: dict[str, int] = field(default_factory=dict)
    # Couverture des actions (aucune estimation) : voir `_couverture`.
    couverture: dict[str, Any] = field(default_factory=dict)

    def en_dict(self) -> dict[str, Any]:
        return asdict(self)


def _passes_sans_fin(con: sqlite3.Connection, passes: Iterable[str]) -> set[str]:
    connues = {p: fin for p, fin in con.execute("SELECT passe, fin FROM passes")}
    # Une passe dont aucun début n'a été écrit (base perdue en route) compte aussi comme sans fin.
    return {p for p in passes if connues.get(p) is None}


def _trajectoires(liste: Sequence[Episode]) -> dict[tuple[str, str, str], list[Episode]]:
    groupes: dict[tuple[str, str, str], list[Episode]] = defaultdict(list)
    for e in liste:
        groupes[(e.passe, e.identite, e.hote)].append(e)
    return groupes


def _incompletes(con: sqlite3.Connection, liste: Sequence[Episode]) -> tuple[list[dict[str, Any]], set[str]]:
    """Les trajectoires incomplètes (avec leurs raisons) et les ids de leurs épisodes."""
    sans_fin = _passes_sans_fin(con, {e.passe for e in liste})
    rapport: list[dict[str, Any]] = []
    ids: set[str] = set()
    for (passe, identite, hote), groupe in sorted(_trajectoires(liste).items()):
        raisons: list[str] = []
        if passe in sans_fin:
            raisons.append("passe_sans_fin")
        sequences = sorted(e.sequence for e in groupe)
        if sequences != list(range(1, len(sequences) + 1)):
            raisons.append("trou_de_sequence")
        if any(e.issue is None for e in groupe):
            raisons.append("issue_nulle")
        dernieres: dict[str, Episode] = {}
        for e in groupe:
            if e.adresse_hachee not in dernieres or e.tentative > dernieres[e.adresse_hachee].tentative:
                dernieres[e.adresse_hachee] = e
        if any(e.issue is None for e in dernieres.values()):
            raisons.append("page_sans_issue_finale")
        if raisons:
            rapport.append(
                {"passe": passe, "identite": identite, "hote": hote, "episodes": len(groupe), "raisons": raisons}
            )
            ids.update(e.id for e in groupe)
    return rapport, ids


def ids_incomplets(con: sqlite3.Connection, filtres: Filtres) -> set[str]:
    """Les ids des épisodes qui appartiennent à une trajectoire incomplète."""
    return _incompletes(con, episodes(con, filtres))[1]


def _signaux_numeriques(e: Episode) -> dict[str, float]:
    signaux: dict[str, float] = {}
    for prefixe, bloc in (("avant", e.observation_avant.explicite), ("apres", (e.observation_apres and
                          e.observation_apres.structurel) or {})):  # fmt: skip
        for cle, valeur in bloc.items():
            if isinstance(valeur, int | float) and not isinstance(valeur, bool):
                signaux[f"{prefixe}.{cle}"] = float(valeur)
    return signaux


def _derive(liste: Sequence[Episode]) -> dict[str, Any]:
    if len(liste) < 2 * EFFECTIF_DERIVE_MIN:
        return {"calculee": False, "raison": f"moins de {2 * EFFECTIF_DERIVE_MIN} épisodes", "psi": {}, "issues": []}
    debut, fin = liste[0].horodatage, liste[-1].horodatage
    milieu = (debut + fin) / 2
    premiere = [e for e in liste if e.horodatage <= milieu]
    seconde = [e for e in liste if e.horodatage > milieu]
    if len(premiere) < EFFECTIF_DERIVE_MIN or len(seconde) < EFFECTIF_DERIVE_MIN:
        return {"calculee": False, "raison": "une moitié de la période a trop peu d'épisodes", "psi": {}, "issues": []}
    valeurs_ref: dict[str, list[float]] = defaultdict(list)
    valeurs_cour: dict[str, list[float]] = defaultdict(list)
    for groupe, cible in ((premiere, valeurs_ref), (seconde, valeurs_cour)):
        for e in groupe:
            for cle, valeur in _signaux_numeriques(e).items():
                cible[cle].append(valeur)
    signaux: dict[str, Any] = {}
    for cle in sorted(set(valeurs_ref) & set(valeurs_cour)):
        valeur = psi(valeurs_ref[cle], valeurs_cour[cle])
        signaux[cle] = {"psi": round(valeur, 4), "niveau": niveau_psi(valeur)}
    issues: list[dict[str, Any]] = []
    for hote in sorted({e.hote for e in liste}):
        ref = [e.issue for e in premiere if e.hote == hote and e.issue is not None]
        cour = [e.issue for e in seconde if e.hote == hote and e.issue is not None]
        if len(ref) < EFFECTIF_DERIVE_MIN or len(cour) < EFFECTIF_DERIVE_MIN:
            continue
        comptes_ref, comptes_cour = Counter(ref), Counter(cour)
        for issue in ISSUES:
            if not comptes_ref[issue] and not comptes_cour[issue]:
                continue
            basse, haute = wilson(comptes_ref[issue], len(ref))
            taux = comptes_cour[issue] / len(cour)
            issues.append(
                {
                    "hote": hote,
                    "issue": issue,
                    "taux_reference": round(comptes_ref[issue] / len(ref), 4),
                    "taux_courant": round(taux, 4),
                    "intervalle_reference": [round(basse, 4), round(haute, 4)],
                    "signale": not basse <= taux <= haute,
                }
            )
    return {
        "calculee": True,
        "milieu": milieu,
        "effectifs": [len(premiere), len(seconde)],
        "psi": signaux,
        "issues": issues,
        "signales": sorted(
            [f"psi:{k}" for k, v in signaux.items() if v["niveau"] != "stable"]
            + [f"issue:{i['hote']}:{i['issue']}" for i in issues if i["signale"]]
        ),
    }


def _couverture(liste: Sequence[Episode]) -> dict[str, Any]:
    """Pour chaque case (hôte, type de page) : l'effectif par action choisie, les actions possibles jamais essayées
    (celles que les épisodes de la case donnaient comme possibles, sans qu'aucun ne l'ait choisie) et la propension
    minimale ; puis la propension minimale de l'ensemble. Des comptes seulement : rien n'est estimé."""
    effectifs: dict[tuple[str, str], Counter[str]] = defaultdict(Counter)
    possibles: dict[tuple[str, str], set[str]] = defaultdict(set)
    minimales: dict[tuple[str, str], float] = {}
    for e in liste:
        case = (e.hote, e.type_page)
        effectifs[case][e.action] += 1
        possibles[case].update(e.actions_possibles)
        if isinstance(e.propension, int | float) and not isinstance(
            e.propension, bool
        ):  # un défaut est compté ailleurs
            minimales[case] = min(minimales.get(case, 1.0), float(e.propension))
    cases = [
        {
            "hote": hote,
            "type_page": type_page,
            "effectifs": dict(sorted(effectifs[(hote, type_page)].items())),
            "jamais_essayees": sorted(possibles[(hote, type_page)] - set(effectifs[(hote, type_page)])),
            "propension_min": minimales.get((hote, type_page)),
        }
        for hote, type_page in sorted(effectifs)
    ]
    return {"cases": cases, "propension_min": min(minimales.values()) if minimales else None}


def rapport(con: sqlite3.Connection, filtres: Filtres) -> RapportQualite:
    """Le rapport de qualité des épisodes choisis."""
    liste = episodes(con, filtres)
    effectifs = {
        "par_source": dict(sorted(Counter(e.source for e in liste).items())),
        "par_hote": dict(sorted(Counter(e.hote for e in liste).items())),
        "par_version_schema": {str(k): v for k, v in sorted(Counter(e.version_schema for e in liste).items())},
    }
    defauts = 0
    hors_bornes = 0
    exemples: Counter[str] = Counter()
    for e in liste:
        messages = valider(e)
        if messages:
            defauts += 1
            exemples.update(m.split(" (")[0] for m in messages)
        bornes = [m for m in messages if "positif fini" in m or "≥" in m]
        bornes += [m for m in defauts_observation(e.observation_apres, "après") if "positif fini" in m]
        hors_bornes += bool(bornes)
    cles = Counter((e.passe, e.adresse_hachee, e.tentative) for e in liste)
    doublons = sum(n - 1 for n in cles.values() if n > 1) + (len(liste) - len({e.id for e in liste}))
    incompletes, ids = _incompletes(con, liste)
    return RapportQualite(
        effectifs=effectifs,
        defauts_schema=defauts,
        doublons=doublons,
        valeurs_hors_bornes=hors_bornes,
        trajectoires_incompletes=incompletes,
        taux_incompletes=round(len(ids) / len(liste), 4) if liste else 0.0,
        derive=_derive(liste),
        total=len(liste),
        exemples_defauts=dict(exemples.most_common(10)),
        couverture=_couverture(liste),
    )
