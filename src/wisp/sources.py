"""Brique multi-sources : choix de la source, budget de volume, recoupement.

Aucun réseau, aucune lecture de page : on ne manipule ici que des descriptions de sources, des compteurs et des
valeurs déjà lues. Conception : `docs/conception-multi-source-2026-12-08.md`. Pas encore branché dans la récolte.

Le budget de volume se garde d'une passe à l'autre (`sauver_budget`, `charger_budget`, un fichier JSON dit par
l'appelant : `scripts/recolter_sources.py --budget`) : les événements encore dans la fenêtre sont repris à
l'horloge d'aujourd'hui, les plus vieux sont écartés ; les plafonds restent ceux du plan ou de la recette.
"""

from __future__ import annotations

import json
import math
import time
from collections import deque
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from enum import IntEnum
from pathlib import Path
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

    `decision` rend « basculer » dès que le volume de la fenêtre, plus la demande, dépasse `plafond × marge` ;
    `attente_pour` donne alors les secondes à attendre avant que la fenêtre laisse une page de plus. Les
    plafonds sont des réglages de l'opérateur, pas des valeurs mesurées. En mémoire ; `etat`, `sauver_budget` et
    `charger_budget` le gardent d'une passe à l'autre (les instants sont alors ceux de l'horloge de l'appelant,
    `time.time` par exemple pour des passes séparées : jamais `time.monotonic`, qui repart à chaque démarrage).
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

    def _ajouter(self, instant: float, hote: str, n: int, ip: str | None) -> None:
        """Range une mesure datée : par hôte, et par couple hôte + adresse si l'adresse est donnée."""
        self._par_hote.setdefault(hote, deque()).append((instant, n))
        if ip is not None:
            self._par_ip.setdefault((hote, ip), deque()).append((instant, n))

    def enregistrer(self, hote: str, n: int = 1, ip: str | None = None) -> None:
        if n <= 0:
            raise ValueError("n doit être positif")
        self._ajouter(self._horloge(), hote, n, ip)

    def _niveaux(self, hote: str, ip: str | None) -> list[tuple[int, int]]:
        """(volume, plafond) de chaque niveau qui a un plafond."""
        niveaux: list[tuple[int, int]] = []
        if hote in self._plafonds:
            niveaux.append((self._volume(self._par_hote.setdefault(hote, deque())), self._plafonds[hote]))
        if ip is not None and self._plafond_ip is not None:
            niveaux.append((self._volume(self._par_ip.setdefault((hote, ip), deque())), self._plafond_ip))
        return niveaux

    @property
    def plafonds(self) -> dict[str, int]:
        """Les plafonds par hôte (réglages de l'opérateur), en copie : le budget ne se change pas par eux."""
        return dict(self._plafonds)

    def restant(self, hote: str, ip: str | None = None) -> int | None:
        """Requêtes encore permises avant le plafond (le plus serré des niveaux) ; `None` si aucun plafond."""
        niveaux = self._niveaux(hote, ip)
        return min((max(p - v, 0) for v, p in niveaux), default=None)

    def decision(self, hote: str, ip: str | None = None, demande: int = 1) -> Decision:
        for volume, plafond in self._niveaux(hote, ip):
            if volume + demande > plafond * self._marge:
                return "basculer"
        return "continuer"

    def _attente(self, file: deque[tuple[float, int]], plafond: int, demande: int) -> float:
        """Secondes avant que ce niveau laisse `demande` de plus : 0 s'il les laisse maintenant, sinon le temps
        jusqu'à ce que les plus vieilles mesures de la fenêtre expirent assez (même comparaison que `decision`).
        Lève `ValueError` si attendre n'y suffit pas (`plafond × marge < demande`)."""
        maintenant = self._horloge()
        limite = maintenant - self._fenetre
        while file and file[0][0] <= limite:  # sorties de la fenêtre : elles ne comptent plus
            file.popleft()
        volume = sum(n for _, n in file)
        if demande > plafond * self._marge:
            raise ValueError(
                f"plafond {plafond} × marge {self._marge:g} = {plafond * self._marge:g} < demande {demande} : "
                "attendre n'y suffit pas (aucune page ne serait jamais permise)"
            )
        if volume + demande <= plafond * self._marge:
            return 0.0
        for instant, n in file:
            volume -= n
            if volume + demande <= plafond * self._marge:
                # la mesure expire quand l'horloge atteint `instant + fenetre` (même borne que `_volume`)
                return max(0.0, instant + self._fenetre - maintenant)
        return 0.0  # ne reste rien dans la fenêtre : les prochaines mesures n'attendent plus personne

    def attente_pour(self, hote: str, ip: str | None = None, demande: int = 1) -> float:
        """Combien de secondes attendre pour que le budget laisse `demande` page(s) de plus à cet hôte (et à
        cette adresse) : 0 s'il les laisse maintenant ; sinon le temps jusqu'à ce que les plus vieilles mesures
        de la fenêtre expirent assez pour que `volume + demande <= plafond × marge` (l'horloge du budget, la même
        comparaison que `decision`). Le plus long des niveaux qui refusent (le plus serré). Lève `ValueError` si
        attendre n'y suffit pas (plafond × marge < demande : un plafond trop bas n'a jamais de place)."""
        if demande <= 0:
            raise ValueError("demande doit être positive")
        attentes: list[float] = []
        if hote in self._plafonds:
            attentes.append(self._attente(self._par_hote.setdefault(hote, deque()), self._plafonds[hote], demande))
        if ip is not None and self._plafond_ip is not None:
            attentes.append(self._attente(self._par_ip.setdefault((hote, ip), deque()), self._plafond_ip, demande))
        return max(attentes, default=0.0)

    def etat(self) -> dict[str, Any]:
        """L'état du budget, pour être gardé entre deux passes (JSON) : la fenêtre, la marge, les plafonds et
        les événements encore dans la fenêtre seulement (les plus vieux sont écartés à l'horloge du budget)."""
        limite = self._horloge() - self._fenetre
        evenements: list[list[Any]] = []
        for hote, file in self._par_hote.items():
            while file and file[0][0] <= limite:
                file.popleft()
            evenements.extend([instant, hote, n] for instant, n in file)
        evenements_ip: list[list[Any]] = []
        for (hote, adresse), file in self._par_ip.items():
            while file and file[0][0] <= limite:
                file.popleft()
            evenements_ip.extend([instant, hote, adresse, n] for instant, n in file)
        return {
            "version": BUDGET_VERSION,
            "fenetre_s": self._fenetre,
            "marge": self._marge,
            "plafonds": dict(self._plafonds),
            "plafond_par_ip": self._plafond_ip,
            "evenements": evenements,
            "evenements_par_ip": evenements_ip,
        }


# ═══ Budget gardé entre deux passes ═════════════════════════════════════════════════════════════

BUDGET_VERSION = 1


class BudgetIllisible(ValueError):
    """Un budget gardé qui ne se relit pas (JSON invalide, forme ou valeurs mauvaises) : la raison est dite."""


def sauver_budget(chemin: Path, budget: BudgetVolume) -> None:
    """Écrit l'état du budget dans `chemin` (JSON) : fichier temporaire à côté puis remplacement, donc aucun
    fichier à moitié écrit ; le dossier est créé au besoin."""
    chemin = Path(chemin)
    chemin.parent.mkdir(parents=True, exist_ok=True)
    temporaire = chemin.with_name(chemin.name + ".tmp")
    temporaire.write_text(json.dumps(budget.etat(), ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    temporaire.replace(chemin)


def _instant_du_budget(valeur: Any, ou: str) -> float:
    if isinstance(valeur, bool) or not isinstance(valeur, (int, float)) or not math.isfinite(valeur):
        raise BudgetIllisible(f"{ou} : un instant numérique attendu")
    return float(valeur)


def _texte_du_budget(valeur: Any, ou: str) -> str:
    if not isinstance(valeur, str) or not valeur.strip():
        raise BudgetIllisible(f"{ou} : un texte non vide attendu")
    return valeur


def _n_du_budget(valeur: Any, ou: str) -> int:
    if isinstance(valeur, bool) or not isinstance(valeur, int) or valeur <= 0:
        raise BudgetIllisible(f"{ou} : n un entier positif attendu")
    return valeur


def _evenements_du_budget(
    donnees: Mapping[str, Any], chemin: Path
) -> tuple[list[tuple[float, str, int]], list[tuple[float, str, str, int]]]:
    """(mesures par hôte, mesures par adresse) d'un état gardé, validées une à une ; `BudgetIllisible` dit la
    première qui ne va pas."""
    brut = donnees.get("evenements")
    if not isinstance(brut, list):
        raise BudgetIllisible(f"{chemin} : `evenements` une liste attendue")
    evenements: list[tuple[float, str, int]] = []
    for i, e in enumerate(brut, start=1):
        if not isinstance(e, list) or len(e) != 3:
            raise BudgetIllisible(f"{chemin} : événement {i} : [instant, hôte, n] attendu")
        evenements.append(
            (
                _instant_du_budget(e[0], f"{chemin} : événement {i} : instant"),
                _texte_du_budget(e[1], f"{chemin} : événement {i} : hôte"),
                _n_du_budget(e[2], f"{chemin} : événement {i}"),
            )
        )
    brut_ip = donnees.get("evenements_par_ip", [])
    if not isinstance(brut_ip, list):
        raise BudgetIllisible(f"{chemin} : `evenements_par_ip` une liste attendue")
    par_adresse: list[tuple[float, str, str, int]] = []
    for i, e in enumerate(brut_ip, start=1):
        if not isinstance(e, list) or len(e) != 4:
            raise BudgetIllisible(f"{chemin} : événement par adresse {i} : [instant, hôte, adresse, n] attendu")
        par_adresse.append(
            (
                _instant_du_budget(e[0], f"{chemin} : événement par adresse {i} : instant"),
                _texte_du_budget(e[1], f"{chemin} : événement par adresse {i} : hôte"),
                _texte_du_budget(e[2], f"{chemin} : événement par adresse {i} : adresse"),
                _n_du_budget(e[3], f"{chemin} : événement par adresse {i}"),
            )
        )
    return evenements, par_adresse


def charger_budget(chemin: Path, budget: BudgetVolume) -> int:
    """Relit un budget gardé dans `budget`, qui garde ses plafonds, sa fenêtre et sa marge d'aujourd'hui (le
    plan ou la recette) : les mesures encore dans la fenêtre, à l'horloge du budget, y sont remises ; les plus
    vieilles sont écartées. Rend le nombre de mesures reprises (les événements d'hôte ; ceux du niveau adresse
    suivent, à part), 0 si le fichier n'existe pas (premier passage). Lève `BudgetIllisible` si le fichier n'est
    pas un budget lisible : jamais ignoré en silence."""
    chemin = Path(chemin)
    if not chemin.is_file():
        return 0
    try:
        donnees = json.loads(chemin.read_text(encoding="utf-8"))
    except OSError as erreur:
        raise BudgetIllisible(f"{chemin} : illisible ({erreur})") from erreur
    except json.JSONDecodeError as erreur:
        raise BudgetIllisible(f"{chemin} : JSON invalide ({erreur})") from erreur
    if not isinstance(donnees, dict):
        raise BudgetIllisible(f"{chemin} : un objet JSON attendu")
    version = donnees.get("version")
    if isinstance(version, bool) or version != BUDGET_VERSION:
        raise BudgetIllisible(f"{chemin} : version du budget {version!r} inconnue (attendu : {BUDGET_VERSION})")
    evenements, par_adresse = _evenements_du_budget(donnees, chemin)
    limite = budget._horloge() - budget._fenetre
    repris = 0
    for instant, hote, n in evenements:
        if instant <= limite:  # sorti de la fenêtre d'aujourd'hui : il ne compte plus
            continue
        budget._par_hote.setdefault(hote, deque()).append((instant, n))
        repris += 1
    for instant, hote, adresse, n in par_adresse:
        if instant <= limite:
            continue
        # `_par_hote` porte déjà la mesure (ci-dessus) : ici seulement le niveau de l'adresse, jamais deux fois
        budget._par_ip.setdefault((hote, adresse), deque()).append((instant, n))
    return repris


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
