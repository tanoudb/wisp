"""Brique multi-sources : choix de la source, budget de volume, recoupement.

Aucun réseau, aucune lecture de page : on ne manipule ici que des descriptions de sources, des compteurs et des
valeurs déjà lues. Conception : `docs/conception-multi-source-2026-12-08.md`. Pas encore branché dans la récolte.
"""

from __future__ import annotations

import time
from collections import deque
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from enum import IntEnum
from typing import Any, Literal

# ═══ Source candidate et sélecteur ═════════════════════════════════════════════════════════════


class Protection(IntEnum):
    """Niveau de protection déclaré d'une source (jamais deviné ici)."""

    OUVERTE = 0  # API ouverte, open-data, sitemap
    LEGERE = 1
    MODEREE = 2
    FORTERESSE = 3


@dataclass(frozen=True)
class SourceCandidate:
    """Une source possible pour une donnée : son hôte, sa protection, son coût relatif, les champs qu'elle couvre."""

    nom: str
    hote: str
    protection: Protection
    cout: float = 1.0
    champs: frozenset[str] = frozenset()  # vide = couvre tout

    def __post_init__(self) -> None:
        if not self.nom.strip():
            raise ValueError("le nom d'une source ne peut pas être vide")
        if not self.hote.strip():
            raise ValueError("l'hôte d'une source ne peut pas être vide")
        if self.cout < 0:
            raise ValueError(f"coût négatif pour la source {self.nom!r}")

    def couvre(self, champs: Iterable[str]) -> bool:
        return not self.champs or set(champs) <= self.champs


def selectionner(
    sources: Iterable[SourceCandidate],
    champs: Iterable[str] | None = None,
    exclues: Iterable[str] = (),
) -> list[SourceCandidate]:
    """Les sources utilisables, de la moins protégée et la moins chère à la plus risquée (ordre stable)."""
    demandes = set(champs or ())
    ecartees = set(exclues)
    gardees = [s for s in sources if s.nom not in ecartees and s.couvre(demandes)]
    return sorted(gardees, key=lambda s: (s.protection, s.cout, s.nom))


# ═══ Budget de volume ══════════════════════════════════════════════════════════════════════════

Decision = Literal["continuer", "basculer"]


class BudgetVolume:
    """Compte les requêtes par hôte (et par couple hôte + adresse) dans une fenêtre glissante.

    `decision` rend « basculer » dès que le volume de la fenêtre, plus la demande, dépasse `plafond × marge`. Les
    plafonds sont des réglages de l'opérateur, pas des valeurs mesurées. En mémoire seulement.
    """

    def __init__(
        self,
        plafonds: Mapping[str, int],
        fenetre_s: float,
        marge: float = 0.8,
        plafond_par_ip: int | None = None,
        horloge: Callable[[], float] = time.monotonic,
    ) -> None:
        if fenetre_s <= 0:
            raise ValueError("la fenêtre doit durer plus de 0 s")
        if not 0 < marge <= 1:
            raise ValueError("la marge doit être dans ]0 ; 1]")
        if any(p <= 0 for p in plafonds.values()) or (plafond_par_ip is not None and plafond_par_ip <= 0):
            raise ValueError("un plafond doit être un entier positif")
        self._plafonds = dict(plafonds)
        self._fenetre = fenetre_s
        self._marge = marge
        self._plafond_ip = plafond_par_ip
        self._horloge = horloge
        self._par_hote: dict[str, deque[tuple[float, int]]] = {}
        self._par_ip: dict[tuple[str, str], deque[tuple[float, int]]] = {}

    def _volume(self, file: deque[tuple[float, int]]) -> int:
        limite = self._horloge() - self._fenetre
        while file and file[0][0] <= limite:
            file.popleft()
        return sum(n for _, n in file)

    def enregistrer(self, hote: str, n: int = 1, ip: str | None = None) -> None:
        if n <= 0:
            raise ValueError("n doit être positif")
        instant = self._horloge()
        self._par_hote.setdefault(hote, deque()).append((instant, n))
        if ip is not None:
            self._par_ip.setdefault((hote, ip), deque()).append((instant, n))

    def _niveaux(self, hote: str, ip: str | None) -> list[tuple[int, int]]:
        """(volume, plafond) de chaque niveau qui a un plafond."""
        niveaux: list[tuple[int, int]] = []
        if hote in self._plafonds:
            niveaux.append((self._volume(self._par_hote.setdefault(hote, deque())), self._plafonds[hote]))
        if ip is not None and self._plafond_ip is not None:
            niveaux.append((self._volume(self._par_ip.setdefault((hote, ip), deque())), self._plafond_ip))
        return niveaux

    def restant(self, hote: str, ip: str | None = None) -> int | None:
        """Requêtes encore permises avant le plafond (le plus serré des niveaux) ; `None` si aucun plafond."""
        niveaux = self._niveaux(hote, ip)
        return min((max(p - v, 0) for v, p in niveaux), default=None)

    def decision(self, hote: str, ip: str | None = None, demande: int = 1) -> Decision:
        for volume, plafond in self._niveaux(hote, ip):
            if volume + demande > plafond * self._marge:
                return "basculer"
        return "continuer"


# ═══ Choix : sélecteur + budget ════════════════════════════════════════════════════════════════


@dataclass(frozen=True)
class Choix:
    source: SourceCandidate | None
    bascule: bool
    raison: str


def choisir_source(ordre: Sequence[SourceCandidate], budget: BudgetVolume, ip: str | None = None) -> Choix:
    """La première source de `ordre` dont le budget le permet ; jamais de volume poussé sur une source à son seuil."""
    if not ordre:
        return Choix(None, False, "aucune source candidate")
    laissees: list[str] = []
    for source in ordre:
        if budget.decision(source.hote, ip=ip) == "continuer":
            if not laissees:
                return Choix(source, False, f"{source.nom} : la moins protégée, budget libre")
            return Choix(source, True, f"{source.nom} : bascule, {', '.join(laissees)} à leur seuil")
        laissees.append(source.nom)
    return Choix(None, True, f"toutes les sources sont à leur seuil ({', '.join(laissees)}) : attendre")


# ═══ Recoupement ═══════════════════════════════════════════════════════════════════════════════

Statut = Literal["accord", "majorite", "unique", "divergence", "absent"]


@dataclass(frozen=True)
class Observation:
    source: str
    valeur: Any


@dataclass(frozen=True)
class ChampFusionne:
    valeur: Any
    statut: Statut
    origines: tuple[Observation, ...] = ()
    dissidents: tuple[Observation, ...] = ()


@dataclass(frozen=True)
class Fusion:
    cle: str
    champs: dict[str, ChampFusionne] = field(default_factory=dict)

    @property
    def divergences(self) -> tuple[str, ...]:
        return tuple(nom for nom, c in self.champs.items() if c.statut == "divergence")


def _vide(valeur: Any) -> bool:
    return valeur is None or (isinstance(valeur, str) and not valeur.strip())


def _forme(valeur: Any) -> Any:
    """Forme de comparaison : casse et espaces ignorés pour un texte, les nombres comme des nombres."""
    if isinstance(valeur, bool):
        return ("bool", valeur)
    if isinstance(valeur, (int, float)):
        return ("nombre", float(valeur))
    if isinstance(valeur, str):
        return ("texte", " ".join(valeur.split()).casefold())
    return ("autre", repr(valeur))


def _fusionner_champ(observations: Iterable[Observation]) -> ChampFusionne:
    pleines = tuple(o for o in observations if not _vide(o.valeur))
    if not pleines:
        return ChampFusionne(None, "absent")
    groupes: dict[Any, list[Observation]] = {}
    for o in pleines:
        groupes.setdefault(_forme(o.valeur), []).append(o)
    sources = {o.source for o in pleines}
    # une source qui se contredit elle-même ne tranche rien : divergence franche
    contradictoire = any(len({_forme(o.valeur) for o in pleines if o.source == s}) > 1 for s in sources)
    if contradictoire:
        return ChampFusionne(None, "divergence", pleines)
    if len(groupes) == 1:
        statut: Statut = "accord" if len(sources) > 1 else "unique"
        return ChampFusionne(pleines[0].valeur, statut, pleines)
    gagnant = max(groupes.values(), key=len)
    if len(gagnant) * 2 > len(sources) and sum(1 for g in groupes.values() if len(g) == len(gagnant)) == 1:
        dissidents = tuple(o for o in pleines if o not in gagnant)
        return ChampFusionne(gagnant[0].valeur, "majorite", pleines, dissidents)
    return ChampFusionne(None, "divergence", pleines)


def recouper(cle: str, observations_par_champ: Mapping[str, Iterable[Observation]]) -> Fusion:
    """Fusionne, champ par champ, ce que plusieurs sources disent d'une même entité (règle : voir la conception)."""
    return Fusion(cle, {nom: _fusionner_champ(obs) for nom, obs in observations_par_champ.items()})


def recouper_entites(par_source: Mapping[str, Iterable[Mapping[str, Any]]], cle: str) -> list[Fusion]:
    """Regroupe les lignes de chaque source par `cle` (ordre de première apparition) puis recoupe chaque entité."""
    entites: dict[str, dict[str, list[Observation]]] = {}
    for source, lignes in par_source.items():
        for ligne in lignes:
            if cle not in ligne or _vide(ligne[cle]):
                continue  # une ligne sans clé ne peut pas être appariée : jamais devinée
            champs = entites.setdefault(str(ligne[cle]), {})
            for nom, valeur in ligne.items():
                if nom != cle:
                    champs.setdefault(nom, []).append(Observation(source, valeur))
    return [recouper(k, champs) for k, champs in entites.items()]
