"""Le banc synthétique : règles cachées par hôte et par période, et un simulateur sans réseau ni navigateur.

Une règle cachée dit, pour un type de page, le cran le moins coûteux qui suffit. Les mêmes règles servent le faux site
HTTP des tests (`tests/site_factice.py` les importe d'ici) et le simulateur : un test de parité les garde d'accord.

Le temps est **simulé** : `tenter(..., t)` reçoit l'heure en secondes ; une limite de débit compte les tentatives
dans une fenêtre de `FENETRE_S` secondes, donc ralentir (allonger le délai entre deux pages) change vraiment le risque.
Le fournisseur d'un hôte n'est observable qu'après une première tentative sur lui (comme dans le moteur, où il vient
d'un verdict). Aucun aléa global : chaque simulateur tient son propre `random.Random`.
"""

from __future__ import annotations

import random
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

from ..memoire.schema import CRANS, FOURNISSEURS, ISSUES
from .calibration import Calibration, charger

TYPES_PAGE = ("liste", "categorie", "fiche", "zone")
FAMILLES = ("legere", "standard", "lourde")
VERITE_CRANS = {"liste": "rapide", "fiche": "navigateur", "zone": "navigateur-identite"}
REGLES_FAMILLE: dict[str, dict[str, str]] = {
    "standard": {**VERITE_CRANS, "categorie": "rapide"},
    "legere": {"liste": "rapide", "categorie": "rapide", "fiche": "rapide", "zone": "navigateur"},
    "lourde": {"liste": "navigateur", "categorie": "navigateur", "fiche": "navigateur-identite", "zone": "rapide"},
}
FOURNISSEUR_DE_FAMILLE = {"legere": "aucun", "standard": "cloudflare", "lourde": "datadome"}

JOUR_DU_CHANGEMENT = 3
FENETRE_S = 10.0
DELAI_DE_BASE_S = 1.0
# Les coûts d'une tentative (secondes, octets, requêtes par cran) ne sont plus ici : ils viennent de la table de
# calibration versionnée (`calibration.py`, `docs/essais/calibration-simulateur-*.md`), tirée de mesures réelles.
PAR_REQUETE = 0.01
PAR_SECONDE = 0.001
REPRISES_APRES_ECHEC = 2
# Récompenses des points `rythme` et `retrait` (objectifs v2) et leurs horizons, en pages suivantes.
PAR_SECONDE_DE_DELAI = 0.001
PENALITE_LIMITE = 0.5
PENALITE_BANNISSEMENT = 1.0
COUT_RETRAIT = 0.2
PAGES_RYTHME = 3
PAGES_RETRAIT = 10


@dataclass(frozen=True)
class Periode:
    a_partir_du_jour: int
    regles: Mapping[str, str]  # type de page → cran qui suffit
    limite_par_fenetre: int | None = None  # tentatives tolérées par fenêtre de FENETRE_S, au-delà : `limite`
    bannir_apres: int | None = None  # pages lues par une même identité avant bannissement
    refus_apres: int | None = None  # pages lues sur l'hôte avant un refus explicite (401), pour tout le monde


@dataclass(frozen=True)
class HoteSimule:
    nom: str
    famille: str
    fournisseur: str
    periodes: tuple[Periode, ...]

    def regles_au_jour(self, jour: int) -> Periode:
        courante = self.periodes[0]
        for p in self.periodes:
            if p.a_partir_du_jour <= jour:
                courante = p
        return courante


def _tirer_hote(i: int, rng: random.Random, avec_changement: bool, fournisseur_de) -> HoteSimule:
    """Un hôte tiré dans `rng` : famille, règles (un hôte atypique sur sept environ), fournisseur, limite, bannissement
    et changement de règle au jour 3. `fournisseur_de(famille, rng)` rend le fournisseur, au même point du flux."""
    famille = rng.choice(FAMILLES)
    regles = dict(REGLES_FAMILLE[famille])
    if rng.random() < 0.15:  # un hôte atypique : un type de page tire un cran au hasard
        regles[rng.choice(TYPES_PAGE)] = rng.choice(CRANS)
    fournisseur = fournisseur_de(famille, rng)
    limite = rng.choice((None, 4, 6))
    bannir = rng.choice((None, None, 30))
    periodes = [Periode(0, regles, limite, bannir)]
    if avec_changement:
        regles2 = dict(regles)
        type_change = rng.choice(TYPES_PAGE)
        regles2[type_change] = rng.choice([c for c in CRANS if c != regles[type_change]])
        periodes.append(Periode(JOUR_DU_CHANGEMENT, regles2, limite, bannir))
    return HoteSimule(f"hote-{i:03d}.localhost", famille, fournisseur, tuple(periodes))


def generer_hotes(
    graine: int,
    nombre: int,
    *,
    avec_changement: bool = True,
    fournisseur_decorrele: bool = False,
    premier: int = 0,
) -> list[HoteSimule]:
    """Les hôtes `premier` à `premier + nombre − 1` de la graine (même numéro, même hôte, quel que soit `nombre`).
    Le fournisseur est **fonction de la famille** (c'est le monde de l'entraînement et des anciens jeux). Avec
    `fournisseur_decorrele`, il est tiré sans lien avec la famille (banc de généralisation)."""

    def fournisseur_de(famille: str, rng: random.Random) -> str:
        if fournisseur_decorrele:
            return rng.choice(("aucun", "cloudflare", "datadome", "akamai"))
        return FOURNISSEUR_DE_FAMILLE[famille]

    return [
        _tirer_hote(i, random.Random(f"banc:{graine}:{i}"), avec_changement, fournisseur_de)
        for i in range(premier, premier + nombre)
    ]


FOURNISSEURS_DES_JEUX_NEUFS = tuple(FOURNISSEUR_DE_FAMILLE.values())  # même loi marginale qu'avant : un tiers chacun


def generer_hotes_apres_gel(
    empreinte_gel: str,
    nombre: int,
    *,
    premier: int = 0,
    fournisseur: str = "independant",
    avec_changement: bool = True,
) -> list[HoteSimule]:
    """Les hôtes d'un jeu de test **neuf** : familles et règles tirées **après** le gel du modèle évalué.

    Le tirage est une fonction de `empreinte_gel` (l'empreinte des poids gelés) : il est impossible de le faire avant le
    gel, ni de le refaire pour un autre modèle. Le fournisseur est tiré **indépendamment de la famille**, dans un flux
    à part (`fournisseur="independant"`) ; `"lie"` rend les mêmes hôtes avec le fournisseur d'avant (fonction de la
    famille), pour mesurer l'effet du lien seul."""
    if not empreinte_gel:
        raise ValueError("une empreinte de gel est exigée : les hôtes de test se tirent après le gel du modèle")
    if fournisseur not in ("independant", "lie"):
        raise ValueError(f"fournisseur « {fournisseur} » inconnu : « independant » ou « lie »")
    hotes = []
    for i in range(premier, premier + nombre):
        flux_fournisseur = random.Random(f"banc-gel-fournisseur:{empreinte_gel}:{i}")

        def fournisseur_de(famille: str, _rng: random.Random, flux=flux_fournisseur) -> str:
            if fournisseur == "lie":
                return FOURNISSEUR_DE_FAMILLE[famille]
            return flux.choice(FOURNISSEURS_DES_JEUX_NEUFS)

        hotes.append(_tirer_hote(i, random.Random(f"banc-gel:{empreinte_gel}:{i}"), avec_changement, fournisseur_de))
    return hotes


@dataclass(frozen=True)
class Tentative:
    issue: str
    motif: str
    cout_requetes: int
    cout_ms: int
    cout_octets: int


def recompense_cran(issue: str, cout_requetes: int, cout_ms: int) -> float:
    """La récompense du point `cran` (objectifs v2) : 1[issue ∈ {ok, 304}] − 0,01 × requêtes − 0,001 × secondes."""
    return (1.0 if issue in ("ok", "304") else 0.0) - PAR_REQUETE * cout_requetes - PAR_SECONDE * cout_ms / 1000


def issue_des_regles(regle: str, cran: str) -> tuple[str, str]:
    """Ce qu'un cran obtient face à un type de page dont le cran qui suffit est `regle` (sans état ni bruit)."""
    suffit = CRANS.index(regle)
    obtenu = CRANS.index(cran)
    if obtenu >= suffit:
        return "ok", "aucun"
    if regle == "navigateur":
        return "vide", "vide"
    return "bloque", "statut_4xx"


@dataclass
class Simulateur:
    hotes: Sequence[HoteSimule]
    graine: int
    bruit_reseau: float = 0.01
    calibration: Calibration | None = None  # défaut : la table versionnée ; `ANCIENNE` pour l'ancien simulateur
    _rng: random.Random = field(init=False, repr=False)
    _par_nom: dict[str, HoteSimule] = field(init=False, repr=False)
    _tentatives: dict[str, list[float]] = field(init=False, repr=False, default_factory=dict)
    _vus: set[str] = field(init=False, repr=False, default_factory=set)
    _pages: dict[tuple[str, str], int] = field(init=False, repr=False, default_factory=dict)
    _pages_hote: dict[str, int] = field(init=False, repr=False, default_factory=dict)

    def __post_init__(self) -> None:
        self._rng = random.Random(f"simulateur:{self.graine}")
        self._par_nom = {h.nom: h for h in self.hotes}
        if self.calibration is None:
            self.calibration = charger()

    def hote(self, nom: str) -> HoteSimule:
        return self._par_nom[nom]

    def cran_suffisant(self, hote: str, type_page: str, jour: int) -> str:
        return self._par_nom[hote].regles_au_jour(jour).regles[type_page]

    def fournisseur_observe(self, hote: str) -> str:
        """Le fournisseur connu de Wisp : `aucun` tant qu'aucune tentative n'a eu lieu sur l'hôte."""
        if hote not in self._vus:
            return "aucun"
        f = self._par_nom[hote].fournisseur
        return f if f in FOURNISSEURS else "autre"

    def tenter(
        self, hote: str, type_page: str, cran: str, jour: int, identite: str = "id-0", t: float = 0.0
    ) -> Tentative:
        periode = self._par_nom[hote].regles_au_jour(jour)
        passees = self._tentatives.setdefault(hote, [])
        self._vus.add(hote)
        dans_la_fenetre = sum(1 for x in passees if t - FENETRE_S < x <= t)
        limitee = periode.limite_par_fenetre is not None and dans_la_fenetre >= periode.limite_par_fenetre
        if not limitee:
            passees.append(t)  # une requête refusée pour débit ne compte pas dans la fenêtre : le client peut revenir
        pages_hote = self._pages_hote.get(hote, 0)
        self._pages_hote[hote] = pages_hote + 1
        pages_identite = self._pages.get((hote, identite), 0)
        self._pages[(hote, identite)] = pages_identite + 1
        cal = self.calibration
        assert cal is not None
        cout = (cal.requetes[cran], int(cal.secondes[cran] * 1000), cal.octets[cran])
        tirage = self._rng.random()  # un tirage par tentative : le flux ne dépend pas de la branche prise
        if periode.refus_apres is not None and pages_hote >= periode.refus_apres:
            return Tentative("bloque", "refus_explicite", *cout)
        if limitee:
            return Tentative("limite", "retry_after", *cout)
        if periode.bannir_apres is not None and pages_identite >= periode.bannir_apres:
            return Tentative("bloque", "bannissement", *cout)
        if tirage < self.bruit_reseau:
            return Tentative("erreur_reseau", "reseau", *cout)
        issue, motif = issue_des_regles(periode.regles[type_page], cran)
        if issue != "ok" and cran == "rapide" and cal.defi_si_rapide_insuffisant > 0.0:
            # Mesuré : le cran rapide, sur une page protégée, obtient un défi (jamais la page). Le tirage n'est fait
            # que pour une part strictement entre 0 et 1, de sorte que le flux de l'ancien simulateur ne change pas.
            if cal.defi_si_rapide_insuffisant >= 1.0 or self._rng.random() < cal.defi_si_rapide_insuffisant:
                issue, motif = "defi", "defi_js"
        assert issue in ISSUES
        return Tentative(issue, motif, *cout)

    def valeur(self, t: Tentative) -> float:
        return recompense_cran(t.issue, t.cout_requetes, t.cout_ms)

    def recompense_attendue(self, hote: str, type_page: str, cran: str, jour: int) -> float:
        """La récompense `cran` d'une première tentative sans limite ni bruit : la vérité de contrôle du simulateur."""
        regle = self._par_nom[hote].regles_au_jour(jour).regles[type_page]
        issue, _ = issue_des_regles(regle, cran)
        assert self.calibration is not None
        return recompense_cran(issue, self.calibration.requetes[cran], int(self.calibration.secondes[cran] * 1000))
