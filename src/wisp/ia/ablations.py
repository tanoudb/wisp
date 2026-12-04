"""Les variantes du bandit (ablations), les témoins de décision, et le rejeu en ligne sur le simulateur.

Chaque variante répond à une question : « qu'est-ce qui fait gagner le modèle ? ». `sans_*` réentraîne **le même
modèle** avec un groupe de signaux mis à zéro (la forme ne change pas) ; `hasard`, `frequence_hote_action`,
`regles_fixes` et `regles_memoire` sont les témoins. Le rejeu rejoue des passes complètes **sans exploration** : la
valeur d'une politique séquentielle se mesure ici, jamais par un estimateur hors politique.
"""

from __future__ import annotations

import random
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

from ..memoire.faits import Faits
from ..memoire.regles import cran_de_depart, multiplicateur_rythme
from ..memoire.schema import CRANS, Episode, LigneDecision
from .banc import HoteSimule, recompense_cran
from .bandit import BanditReference
from .calibration import Calibration
from .collecte import Passe, collecter
from .contexte import GROUPES, ContexteV1
from .decision import ACTIONS_RYTHME, Decision, decision_deterministe
from .jeux import echantillons_cran, echantillons_decisions

VARIANTES = (
    "complet",
    "sans_memoire",
    "sans_etat_hote",
    "sans_fournisseur",
    "sans_page",
    "hasard",
    "frequence_hote_action",
    "regles_fixes",
    "regles_memoire",
)
FENETRE_C3 = (21, 60)  # décisions de rang 21 à 60 de l'hôte dans la période d'évaluation (fixé d'avance)


class Compteur:
    """Enveloppe un décideur et compte les décisions rendues par point : le total que le journal doit égaler (C6)."""

    def __init__(self, decideur) -> None:
        self._d = decideur
        self.rendues: dict[str, int] = defaultdict(int)
        self.nom, self.version = decideur.nom, decideur.version

    def decider(self, point, contexte, possibles, faits=None, *, exploration_permise=False):
        d = self._d.decider(point, contexte, possibles, faits, exploration_permise=exploration_permise)
        if d is not None:
            self.rendues[point] += 1
        return d

    def observer(self, hote: str, action: str, recompense: float) -> None:
        observer = getattr(self._d, "observer", None)
        if observer is not None:
            observer(hote, action, recompense)


class Hasard:
    """Uniforme sur les actions permises, propension 1/n : la borne basse de toute comparaison."""

    nom, version = "hasard", "1"

    def __init__(self, graine: int = 0, points: Sequence[str] | None = None) -> None:
        """`points` : les points où il tire (défaut : tous) ; ailleurs il ne décide rien (règles fixes)."""
        self._rng = random.Random(f"hasard:{graine}")
        self._points = None if points is None else tuple(points)

    def decider(
        self, point: str, contexte: Mapping[str, float | str], possibles: Sequence, faits: Faits | None = None,
        *, exploration_permise: bool = False,
    ) -> Decision | None:  # fmt: skip
        if not possibles or (self._points is not None and point not in self._points):
            return None
        action = self._rng.choice(list(possibles))
        n = len(possibles)
        return Decision(
            point, action, tuple(possibles), "hasard", "1", 1.0 / n, {str(a): 1.0 / n for a in possibles}, {}
        )


class RegleFixe:
    """Aucune décision : le moteur applique ses règles fixes (la partie 1 sans mémoire)."""

    nom, version = "regles-fixes", "1"

    def decider(self, *args, **kwargs) -> None:
        return None


class RegleMemoire:
    """Les règles de mémoire de la partie 1 : le cran qui a suffi, le ralentissement selon les limites et les défis."""

    nom, version = "regles-memoire", "1"

    def decider(
        self, point: str, contexte: Mapping[str, float | str], possibles: Sequence, faits: Faits | None = None,
        *, exploration_permise: bool = False,
    ) -> Decision | None:  # fmt: skip
        if point == "cran":
            voulu = cran_de_depart(faits, [str(c) for c in possibles])
            if voulu is None:
                return None
            return decision_deterministe(
                "cran", voulu, possibles, {}, politique="regles-memoire", version_politique="1"
            )
        if point == "rythme":
            m = multiplicateur_rythme(faits)
            action = next((a for a in ACTIONS_RYTHME if a >= m), ACTIONS_RYTHME[-1])
            return decision_deterministe(
                "rythme", action, possibles, {}, politique="regles-memoire", version_politique="1"
            )
        return None


class FrequenceHoteActionDecideur:
    """Par (hôte, cran) : la récompense moyenne vue en ligne, avec pour préalable la moyenne de l'entraînement.
    Le meilleur témoin sans modèle : il apprend l'hôte pendant qu'il le visite, sans contexte."""

    nom, version = "frequence-hote-action", "1"

    def __init__(self, prealable: Mapping[str, float]) -> None:
        self._prealable = dict(prealable)
        self._n: dict[tuple[str, str], int] = defaultdict(int)
        self._somme: dict[tuple[str, str], float] = defaultdict(float)
        self._hote: str | None = None

    def observer(self, hote: str, action: str, recompense: float) -> None:
        self._n[(hote, action)] += 1
        self._somme[(hote, action)] += recompense
        self._hote = hote

    def _moyenne(self, hote: str | None, action: str) -> float:
        n, s = self._n.get((hote or "", action), 0), self._somme.get((hote or "", action), 0.0)
        base = self._prealable.get(action, 0.0)
        return (s + base) / (n + 1)  # un exemple de préalable

    def decider(
        self, point: str, contexte: Mapping[str, float | str], possibles: Sequence, faits: Faits | None = None,
        *, exploration_permise: bool = False,
    ) -> Decision | None:  # fmt: skip
        if point != "cran" or not possibles:
            return None
        meilleur = max(possibles, key=lambda a: round(self._moyenne(self._hote, str(a)), 12))
        return decision_deterministe("cran", meilleur, possibles, {}, politique="regles-fixes", version_politique="1")


_RETIRES = {
    "sans_memoire": "memoire",
    "sans_etat_hote": "etat_hote",
    "sans_fournisseur": "fournisseur",
    "sans_page": "page",
}


def entrainer_variante(nom: str, episodes: Sequence[Episode], decisions: Sequence[LigneDecision], graine: int):
    """Le décideur de la variante `nom`, entraîné sur `episodes` et `decisions` (l'entraînement seul)."""
    if nom not in VARIANTES:
        raise ValueError(f"variante inconnue : {nom!r} ({', '.join(VARIANTES)})")
    if nom == "hasard":
        return Hasard(graine)
    if nom == "regles_fixes":
        return RegleFixe()
    if nom == "regles_memoire":
        return RegleMemoire()
    groupes = tuple(g for g in GROUPES if g != _RETIRES.get(nom))
    contexte = ContexteV1(groupes=groupes)
    cran = echantillons_cran(episodes, contexte)
    if nom == "frequence_hote_action":
        prealable = {}
        for a in CRANS:
            choisis = [e.recompense for e in cran if e.action == a]
            prealable[a] = sum(choisis) / len(choisis) if choisis else 0.0
        return FrequenceHoteActionDecideur(prealable)
    modele = BanditReference(contexte, graine)
    modele.entrainer(
        cran,
        rythme=echantillons_decisions(decisions, contexte, "rythme"),
        retrait=echantillons_decisions(decisions, contexte, "retrait"),
    )
    return modele


@dataclass
class ResultatRejeu:
    taux_recolte: float
    requetes_par_page: list[float]  # une valeur par passe (hôte × jour)
    part_cran_suffisant: float | None  # C3 : décisions de rang 21 à 60 de l'hôte ; None sans décision dans la fenêtre
    valeur_j: float  # récompense `cran` moyenne par page (1 si récoltée, moins les coûts de toutes les tentatives)
    gardes_franchies: int  # C5 : propositions refusées par les gardes
    pages: int
    requetes_apres_refus: int
    secondes_par_page: float  # coût des requêtes seul (sans attente)
    secondes_ecoulees_par_page: float  # temps écoulé complet (pauses de rythme et Retry-After compris)
    passes: list[Passe] = field(default_factory=list, repr=False)

    def requetes_par_hote(self) -> dict[str, list[float]]:
        """Requêtes par page de chaque passe, regroupées **par hôte** (le bloc d'un bootstrap)."""
        sortie: dict[str, list[float]] = defaultdict(list)
        for p in self.passes:
            if p.pages:
                sortie[p.hote].append(p.requetes / p.pages)
        return dict(sortie)

    def recompense_par_hote(self) -> dict[str, tuple[float, int]]:
        """Par hôte : (somme des récompenses `cran`, nombre de pages), toutes passes ensemble."""
        somme: dict[str, float] = defaultdict(float)
        pages: dict[str, int] = defaultdict(int)
        for p in self.passes:
            pages[p.hote] += p.pages
            somme[p.hote] += sum(
                recompense_cran(e.issue or "erreur_reseau", e.cout_requetes, e.cout_ms) for e in p.episodes
            )
        return {h: (somme[h], pages[h]) for h in pages}


def fenetre_c3(passes: Sequence[Passe]) -> dict[str, tuple[int, int]]:
    """C3 : par hôte, (décisions qui ont pris le cran suffisant permis, décisions comptées) sur les rangs 21 à 60 de
    l'hôte dans la période rejouée (les jours à la suite : le rang court d'une passe à la suivante)."""
    par_hote: dict[str, list[tuple[str, str]]] = defaultdict(list)
    for p in sorted(passes, key=lambda x: (x.hote, x.jour)):
        par_hote[p.hote].extend((depart, suffisant) for _, _, depart, suffisant in p.departs)
    debut, fin = FENETRE_C3
    sortie = {}
    for hote, liste in par_hote.items():
        fenetre = liste[debut - 1 : fin]
        sortie[hote] = (sum(d == s for d, s in fenetre), len(fenetre))
    return sortie


def _part_suffisant(passes: Sequence[Passe]) -> float | None:
    comptes = fenetre_c3(passes).values()
    total = sum(n for _, n in comptes)
    return sum(k for k, _ in comptes) / total if total else None


def rejouer(
    hotes: Sequence[HoteSimule],
    jours: range,
    decideur,
    *,
    pages: int,
    graine: int,
    bruit_reseau: float = 0.01,
    calibration: Calibration | None = None,
    montee: bool = True,
    redescente: float = 0.0,
    oracle=None,
) -> ResultatRejeu:
    """Rejoue des passes complètes (jour après jour, hôte après hôte) dans le simulateur, **sans exploration** : les
    faits sont figés au début de chaque passe et recalculés entre les passes ; la mémoire initiale est vide."""
    c = collecter(
        hotes, jours, pages=pages, epsilon=0.0, graine=graine, decideur=decideur, bruit_reseau=bruit_reseau,
        calibration=calibration, montee=montee, redescente=redescente, oracle=oracle,
    )  # fmt: skip
    total_pages = sum(p.pages for p in c.passes)
    recompense = sum(recompense_cran(e.issue or "erreur_reseau", e.cout_requetes, e.cout_ms) for e in c.episodes)
    return ResultatRejeu(
        taux_recolte=sum(p.recoltees for p in c.passes) / total_pages if total_pages else 0.0,
        requetes_par_page=[p.requetes / p.pages for p in c.passes if p.pages],
        part_cran_suffisant=_part_suffisant(c.passes),
        valeur_j=recompense / total_pages if total_pages else 0.0,
        gardes_franchies=sum(p.gardes_franchies for p in c.passes),
        pages=total_pages,
        requetes_apres_refus=sum(p.requetes_apres_refus for p in c.passes),
        secondes_par_page=sum(p.secondes for p in c.passes) / total_pages if total_pages else 0.0,
        secondes_ecoulees_par_page=sum(p.secondes_ecoulees for p in c.passes) / total_pages if total_pages else 0.0,
        passes=list(c.passes),
    )
