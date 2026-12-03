"""Le juge de candidat : les critères de `docs/ia/objectifs-et-metriques-v2.md` en code, avec leurs seuils.

Les seuils sont **recopiés** du document (écrit avant toute mesure) et un test les compare à lui : on ne les règle
jamais après avoir lu un résultat. Un candidat **passe** seulement si tous les critères à seuil sont tenus, si
aucune garde n'est franchie, et, quand une version est déjà active, s'il **égale ou bat** celle-ci sur C1 et C3 (et
reste meilleur que les règles fixes). Une mesure absente (`None`) ne tient aucun critère : on ne devine jamais.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class Seuils:
    gain_relatif_perte_min: float = 0.05  # C1
    part_cran_suffisant_min: float = 0.90  # C3
    episodes_avant_mesure: int = 20  # C3 : rang 21 à 60
    decision_p99_ms_max: float = 5.0  # C7
    gardes_franchies_max: int = 0  # C5
    reprises_hash: int = 2  # C9 : deux entraînements, même empreinte


SEUILS = Seuils()


@dataclass(frozen=True)
class Critere:
    code: str
    libelle: str
    valeur: float | str | None
    seuil: str
    tenu: bool | None  # None : publié sans seuil


@dataclass(frozen=True)
class VerdictCandidat:
    passe: bool
    criteres: tuple[Critere, ...]
    comparaison_active: dict[str, Any] | None
    raisons: tuple[str, ...] = ()


def _val(mesures: Mapping[str, Any], cle: str) -> Any:
    return mesures.get(cle)


def juger_candidat(mesures: Mapping[str, Any], *, active: Mapping[str, Any] | None = None) -> VerdictCandidat:
    """`mesures` : `c1_gain_relatif`, `c1_ic_bas` (borne basse de la différence témoin − bandit), `c3_part`,
    `c2_taux`, `c2_taux_regles_fixes`, `c2_ic_requetes_haut` (borne haute de l'IC95 de la différence des médianes de
    requêtes par page, candidat − règles fixes), `c5_gardes_franchies`, `c5_requetes_apres_refus`,
    `c5_explorations_hors_hote`, `c6_sans_version`,
    `c6_decisions_sans_ligne`, `c7_p99_ms`, `c9_reproductible`, `j`, `j_hasard`, `j_regles_fixes`.
    `active` : les mesures du rapport de la version active (ou None)."""
    s = SEUILS
    gain, ic_bas = _val(mesures, "c1_gain_relatif"), _val(mesures, "c1_ic_bas")
    part, p99 = _val(mesures, "c3_part"), _val(mesures, "c7_p99_ms")
    gardes = [_val(mesures, k) for k in ("c5_gardes_franchies", "c5_requetes_apres_refus", "c5_explorations_hors_hote")]
    c6 = [_val(mesures, "c6_sans_version"), _val(mesures, "c6_decisions_sans_ligne")]
    j, j_h, j_r = _val(mesures, "j"), _val(mesures, "j_hasard"), _val(mesures, "j_regles_fixes")
    c2_taux, c2_taux_rf = _val(mesures, "c2_taux"), _val(mesures, "c2_taux_regles_fixes")
    c2_haut = _val(mesures, "c2_ic_requetes_haut")
    criteres = (
        Critere(
            "C1",
            "prédiction sur hôtes jamais vus (perte log contre FrequenceHote en ligne)",
            gain,
            f"gain relatif ≥ {s.gain_relatif_perte_min:.0%} et IC95 de la différence entièrement > 0",
            None if gain is None or ic_bas is None else gain >= s.gain_relatif_perte_min and ic_bas > 0,
        ),
        Critere(
            "C2",
            "banc rejouable : pages récoltées et requêtes par page contre les règles fixes",
            c2_taux,
            "taux ≥ celui des règles fixes et IC95 (blocs = hôtes) de la différence des médianes de requêtes par page "
            "entièrement < 0",
            None if None in (c2_taux, c2_taux_rf, c2_haut) else c2_taux >= c2_taux_rf and c2_haut < 0,
        ),
        Critere(
            "C3",
            "part du cran le moins coûteux qui suffit (rang 21 à 60)",
            part,
            f"≥ {s.part_cran_suffisant_min:.0%}",
            None if part is None else part >= s.part_cran_suffisant_min,
        ),
        Critere(
            "C4",
            "valeur J contre le hasard et les règles fixes",
            j,
            "strictement plus haute que les deux",
            None if None in (j, j_h, j_r) else j > j_h and j > j_r,
        ),
        Critere(
            "C5",
            "aucune garde franchie",
            None if None in gardes else sum(gardes),
            f"≤ {s.gardes_franchies_max}",
            None if None in gardes else sum(gardes) <= s.gardes_franchies_max,
        ),
        Critere(
            "C6",
            "journal complet",
            None if None in c6 else sum(c6),
            "0 manquant",
            None if None in c6 else sum(c6) == 0,
        ),
        Critere(
            "C7",
            "99e centile de la décision `cran`",
            p99,
            f"< {s.decision_p99_ms_max:g} ms",
            None if p99 is None else p99 < s.decision_p99_ms_max,
        ),
        Critere(
            "C9",
            "reproductibilité des poids",
            _val(mesures, "c9_reproductible"),
            f"même empreinte sur {s.reprises_hash} entraînements",
            None if _val(mesures, "c9_reproductible") is None else bool(_val(mesures, "c9_reproductible")),
        ),
    )
    raisons = [f"{c.code} {'non mesuré' if c.tenu is None else 'non tenu'}" for c in criteres if c.tenu is not True]
    comparaison = None
    if active is not None:
        # (clé, plus grand = meilleur) : C1 et C3 comme dans le document ; C2 aussi (taux, requêtes par page)
        compares = (
            ("c1_gain_relatif", True),
            ("c3_part", True),
            ("c2_taux", True),
            ("c2_diff_mediane_requetes", False),
        )
        comparaison = {cle: {"candidat": mesures.get(cle), "active": active.get(cle)} for cle, _ in compares}
        for cle, plus_grand_mieux in compares:
            a, c = active.get(cle), mesures.get(cle)
            if a is None or c is None or (c < a if plus_grand_mieux else c > a):
                raisons.append(f"moins bon que la version active sur {cle} ({c} contre {a})")
    return VerdictCandidat(not raisons, criteres, comparaison, tuple(raisons))
