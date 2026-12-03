"""Le contexte du bandit : un vecteur à partir de l'observation d'avant l'action et des faits, versionné.

Quatre groupes de signaux (ablations : `ContexteV1(groupes=...)` met à zéro les groupes retirés, la forme du modèle ne
change pas), plus un biais constant :
- `etat_hote` : ce que Wisp sait de l'hôte dans la passe (tentatives, pages, défis, refus, limites, délais, débit) et de
  l'identité (pages lues) ;
- `fournisseur` : le fournisseur de protection reconnu (un parmi n) ;
- `page` : un bloc JSON embarqué ou une API vus ;
- `memoire` : les faits de (hôte, type de page) : cran qui a suffi, crans perdants, limites et défis récents, âge.

Ni le `cran` (c'est l'action) ni le `type_page` (un nom choisi par la recette, non transférable d'un hôte à l'autre)
n'y figurent. N'importe jamais le moteur.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence

from ..encodeurs.classique import EncodeurClassique
from ..memoire.faits import Faits
from ..memoire.schema import CRANS, FOURNISSEURS, Observation

VERSION_CONTEXTE = 1
INCONNU = "inconnu"
_ETAT_HOTE = (
    "numero_tentative",
    "pages_hote_passe",
    "defis_hote_passe",
    "refus_hote_passe",
    "limites_hote_passe",
    "secondes_depuis_derniere",
    "debit_recent_par_min",
    "pages_identite",
)
_PAGE = ("json_vu", "api_vue")
_FAITS_ENUM = ("aucun", *CRANS)

GROUPES: dict[str, tuple[str, ...]] = {
    "etat_hote": tuple(f"explicite.{n}" for n in _ETAT_HOTE),
    "fournisseur": tuple(f"explicite.fournisseur={v}" for v in (*FOURNISSEURS, INCONNU)),
    "page": tuple(f"explicite.{n}" for n in _PAGE),
    "memoire": (
        *(f"memoire.cran_qui_suffit={v}" for v in _FAITS_ENUM),
        *(f"memoire.perdant={c}" for c in CRANS),
        "memoire.limites_recentes",
        "memoire.defis_recents",
        "memoire.age_j",
    ),
}
BIAIS = "biais"


def champs_faits(faits: Faits | None) -> dict[str, float | str]:
    """Les faits dans le vocabulaire du contexte d'une décision (aucun fait : `cran_qui_suffit` vaut `aucun`)."""
    if faits is None:
        return {"cran_qui_suffit": "aucun"}
    return {
        "cran_qui_suffit": faits.cran_qui_suffit or "aucun",
        "crans_perdants": ",".join(sorted(faits.crans_perdants)) or "aucun",
        "limites_recentes": faits.limites_recentes,
        "defis_recents": faits.defis_recents,
        "age_j": round(faits.age_j, 3),
    }


def contexte_de(observation: Observation, faits: Faits | None, pages_identite: float = 0) -> dict[str, float | str]:
    """Le contexte d'une décision : le bloc explicite sans `cran` ni `type_page`, les faits, l'état de l'identité."""
    bloc = {k: v for k, v in observation.explicite.items() if k not in ("cran", "type_page")}
    return {**bloc, **champs_faits(faits), "pages_identite": pages_identite}


def _log(valeur: object) -> float:
    if isinstance(valeur, bool) or not isinstance(valeur, int | float) or not math.isfinite(float(valeur)):
        return 0.0
    return math.log1p(max(0.0, float(valeur)))


class ContexteV1:
    version = VERSION_CONTEXTE

    def __init__(self, groupes: Sequence[str] = tuple(GROUPES), encodeur: EncodeurClassique | None = None) -> None:
        inconnus = [g for g in groupes if g not in GROUPES]
        if inconnus:
            raise ValueError(f"groupe(s) de signaux inconnu(s) : {inconnus}")
        self.groupes = tuple(groupes)
        self.encodeur = encodeur or EncodeurClassique()
        self.noms: tuple[str, ...] = (BIAIS, *(n for g in GROUPES for n in GROUPES[g]))
        self.dimension = len(self.noms)
        self._actifs = {n for g in self.groupes for n in GROUPES[g]} | {BIAIS}

    def vectoriser(self, contexte: Mapping[str, float | str]) -> list[float]:
        """Le vecteur d'un contexte (voir `contexte_de`). Un groupe retiré vaut zéro ; une valeur absente vaut zéro."""
        valeurs: dict[str, float] = {BIAIS: 1.0}
        for n in _ETAT_HOTE:
            valeurs[f"explicite.{n}"] = _log(contexte.get(n))
        for n in _PAGE:
            valeurs[f"explicite.{n}"] = 1.0 if _log(contexte.get(n)) > 0 else 0.0
        fournisseur = contexte.get("fournisseur")
        connu = fournisseur if fournisseur in FOURNISSEURS else INCONNU
        for v in (*FOURNISSEURS, INCONNU):
            valeurs[f"explicite.fournisseur={v}"] = 1.0 if connu == v else 0.0
        suffit = contexte.get("cran_qui_suffit", "aucun")
        for v in _FAITS_ENUM:
            valeurs[f"memoire.cran_qui_suffit={v}"] = 1.0 if suffit == v else 0.0
        perdants = str(contexte.get("crans_perdants", "aucun")).split(",")
        for c in CRANS:
            valeurs[f"memoire.perdant={c}"] = 1.0 if c in perdants else 0.0
        valeurs["memoire.limites_recentes"] = _log(contexte.get("limites_recentes"))
        valeurs["memoire.defis_recents"] = _log(contexte.get("defis_recents"))
        valeurs["memoire.age_j"] = _log(contexte.get("age_j"))
        return [valeurs[n] if n in self._actifs else 0.0 for n in self.noms]
