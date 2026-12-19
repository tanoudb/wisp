"""Orchestration multi-source : ordre des sources, budget et repli quand l'une bloque ou sature.

Ce module ne lit aucune page : `executer` reçoit un `lancer(source)` (le vrai lanceur de récolte, ou un faux dans les
tests) et se contente de décider **quelle source essayer, dans quel ordre, et quand basculer**. Le recoupement des
valeurs est dans `wisp.sources` (`recouper_entites`) et `scripts/fusionner_sources.py`.

Règles :

- une source déclarée dit sa protection (jamais devinée), son coût, les champs qu'elle couvre et son plafond ;
- l'ordre est celui de `sources.selectionner` : la moins protégée, puis la moins chère, puis le nom ;
- un essai qui rend un code non nul, ou aucune donnée, fait passer à la source suivante ;
- chaque essai est compté dans `BudgetVolume` ; une source à son seuil est laissée (« attendre », jamais forcée) ;
- `toutes=True` essaie toutes les sources utilisables (pour recouper) ; `toutes=False` s'arrête à la première réussie.

Aucun solveur, aucun contournement : un blocage est un échec de la source, pas une raison d'insister.
"""

from __future__ import annotations

import unicodedata
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from .sources import BudgetVolume, Protection, SourceCandidate, selectionner


class PlanInvalide(ValueError):
    """Un plan de sources mal écrit : le message dit où."""


@dataclass(frozen=True)
class SourceDecl:
    nom: str
    recette: Path
    hote: str
    protection: Protection
    cout: float = 1.0
    champs: frozenset[str] = frozenset()
    plafond: int | None = None

    def candidate(self) -> SourceCandidate:
        return SourceCandidate(
            nom=self.nom, hote=self.hote, protection=self.protection, cout=self.cout, champs=self.champs
        )


@dataclass(frozen=True)
class PlanSources:
    sources: tuple[SourceDecl, ...]
    cle: str = "lien"
    champs: frozenset[str] = frozenset()
    fenetre_s: float = 3600.0
    marge: float = 0.8


@dataclass(frozen=True)
class ResultatSource:
    """Ce qu'un essai de source a donné : le code de la récolte, les requêtes envoyées, les données écrites."""

    nom: str
    code: int
    requetes: int = 0
    donnees: Any | None = None
    message: str = ""


@dataclass(frozen=True)
class EssaiSource:
    nom: str
    code: int
    raison: str


@dataclass(frozen=True)
class BilanSources:
    essais: tuple[EssaiSource, ...] = ()
    retenues: tuple[str, ...] = ()
    arret: str = "aucune"  # terminee | budget | echec | aucune
    restant: dict[str, int] = field(default_factory=dict)

    @property
    def reussi(self) -> bool:
        return bool(self.retenues)


_NIVEAUX = {
    "ouverte": Protection.OUVERTE,
    "legere": Protection.LEGERE,
    "moderee": Protection.MODEREE,
    "forteresse": Protection.FORTERESSE,
}


def _sans_accent(texte: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", texte) if unicodedata.category(c) != "Mn")


def _protection(valeur: Any) -> Protection:
    if isinstance(valeur, Protection):
        return valeur
    if isinstance(valeur, bool):
        raise PlanInvalide("protection : un entier de 0 à 3 ou ouverte/legere/moderee/forteresse")
    if isinstance(valeur, int):
        if 0 <= valeur <= 3:
            return Protection(valeur)
        raise PlanInvalide(f"protection {valeur} : un entier de 0 à 3")
    if isinstance(valeur, str):
        nom = _sans_accent(valeur.strip().lower())
        if nom in _NIVEAUX:
            return _NIVEAUX[nom]
    raise PlanInvalide(f"protection {valeur!r} : ouverte, legere, moderee ou forteresse (ou 0 à 3)")


def _texte(fiche: Mapping[str, Any], cle: str, ou: str) -> str:
    valeur = fiche.get(cle)
    if not isinstance(valeur, str) or not valeur.strip():
        raise PlanInvalide(f"{ou} : {cle!r} est obligatoire")
    return valeur.strip()


def _positif(valeur: Any, nom: str) -> int | None:
    if valeur is None:
        return None
    if isinstance(valeur, bool) or not isinstance(valeur, int) or valeur <= 0:
        raise PlanInvalide(f"{nom} : un entier positif")
    return valeur


def charger(chemin: Path) -> PlanSources:
    """Lit un YAML `sources:` (au moins deux sources, noms uniques, recettes relatives au fichier)."""
    try:
        donnees = yaml.safe_load(chemin.read_text(encoding="utf-8"))
    except OSError as erreur:
        raise PlanInvalide(f"{chemin} : illisible ({erreur})") from erreur
    except yaml.YAMLError as erreur:
        raise PlanInvalide(f"{chemin} : YAML invalide ({erreur})") from erreur
    if not isinstance(donnees, dict):
        raise PlanInvalide(f"{chemin} : un dictionnaire avec `sources:` attendu")
    brut = donnees.get("sources")
    if not isinstance(brut, list) or len(brut) < 2:
        raise PlanInvalide("au moins deux sources sont nécessaires")
    base = chemin.parent
    sources: list[SourceDecl] = []
    noms: set[str] = set()
    for i, fiche in enumerate(brut, start=1):
        if not isinstance(fiche, dict):
            raise PlanInvalide(f"source {i} : un dictionnaire attendu")
        nom = _texte(fiche, "nom", f"source {i}")
        if nom in noms:
            raise PlanInvalide(f"source {nom!r} donnée deux fois")
        noms.add(nom)
        recette = Path(_texte(fiche, "recette", f"source {nom}"))
        if not recette.is_absolute():
            recette = (base / recette).resolve()
        if not recette.is_file():
            raise PlanInvalide(f"source {nom} : recette introuvable ({recette})")
        hote = _texte(fiche, "hote", f"source {nom}").lower()  # comme `hotes` d'une recette : en minuscules
        try:
            cout = float(fiche.get("cout", 1.0))
        except (TypeError, ValueError) as erreur:
            raise PlanInvalide(f"source {nom} : coût non numérique") from erreur
        if cout < 0:
            raise PlanInvalide(f"source {nom} : coût négatif")
        champs = fiche.get("champs") or []
        if not isinstance(champs, list) or not all(isinstance(c, str) and c for c in champs):
            raise PlanInvalide(f"source {nom} : `champs` doit être une liste de noms")
        sources.append(
            SourceDecl(
                nom=nom,
                recette=recette,
                hote=hote,
                protection=_protection(fiche.get("protection", "legere")),
                cout=cout,
                champs=frozenset(champs),
                plafond=_positif(fiche.get("plafond"), f"source {nom} : plafond"),
            )
        )
    champs_plan = donnees.get("champs") or []
    if not isinstance(champs_plan, list) or not all(isinstance(c, str) and c for c in champs_plan):
        raise PlanInvalide("`champs` doit être une liste de noms")
    try:
        fenetre = float(donnees.get("fenetre_s", 3600.0))
        marge = float(donnees.get("marge", 0.8))
    except (TypeError, ValueError) as erreur:
        raise PlanInvalide("fenetre_s/marge : nombres attendus") from erreur
    cle = donnees.get("cle", "lien")
    if not isinstance(cle, str) or not cle.strip():
        raise PlanInvalide("`cle` doit être un nom de champ")
    return PlanSources(
        sources=tuple(sources),
        cle=cle,
        champs=frozenset(champs_plan),
        fenetre_s=fenetre,
        marge=marge,
    )


def _budget_de(plan: PlanSources, budget: BudgetVolume | None) -> BudgetVolume:
    if budget is not None:
        return budget
    plafonds = {s.hote: s.plafond for s in plan.sources if s.plafond is not None}
    return BudgetVolume(plafonds, plan.fenetre_s, plan.marge)


def executer(
    plan: PlanSources,
    lancer: Callable[[SourceDecl], ResultatSource],
    *,
    budget: BudgetVolume | None = None,
    toutes: bool = True,
    compter: bool = True,
) -> BilanSources:
    """Essaie les sources dans l'ordre de `selectionner`, bascule sur échec, compte les requêtes, rend le bilan.

    `toutes=False` s'arrête à la première source réussie ; `toutes=True` les essaie toutes (pour recouper).
    `compter=False` : le lanceur a déjà compté ses pages dans le budget (le parcours les compte une à une,
    `Options.budget`) — rien n'est ajouté ici après l'essai."""
    candidats = selectionner((s.candidate() for s in plan.sources), plan.champs)
    if not candidats:
        return BilanSources(arret="aucune")
    par_nom = {s.nom: s for s in plan.sources}
    budget = _budget_de(plan, budget)
    essais: list[EssaiSource] = []
    retenues: list[str] = []
    laissees = False
    for candidat in candidats:
        if budget.decision(candidat.hote) == "basculer":
            laissees = True  # à son seuil : laissée, jamais forcée ; la suivante est essayée
            essais.append(EssaiSource(candidat.nom, 0, "à son seuil, laissée"))
            continue
        source = par_nom[candidat.nom]
        resultat = lancer(source)
        if compter:
            budget.enregistrer(candidat.hote, max(1, resultat.requetes))
        if resultat.code == 0 and resultat.donnees is not None:
            retenues.append(candidat.nom)
            essais.append(EssaiSource(candidat.nom, resultat.code, "réussi"))
            if not toutes:
                break
        else:
            essais.append(EssaiSource(candidat.nom, resultat.code, resultat.message or "aucune donnée"))
    if retenues:
        arret = "termine"
    elif laissees:
        arret = "budget"
    else:
        arret = "echec"
    restant: dict[str, int] = {}
    for source in plan.sources:
        n = budget.restant(source.hote)
        if n is not None:
            restant[source.hote] = n
    return BilanSources(essais=tuple(essais), retenues=tuple(retenues), arret=arret, restant=restant)


def sources_retenues(plan: PlanSources, bilan: BilanSources) -> list[SourceDecl]:
    """Les déclarations des sources retenues, dans l'ordre du bilan (pour la fusion)."""
    par_nom = {s.nom: s for s in plan.sources}
    return [par_nom[nom] for nom in bilan.retenues if nom in par_nom]


def decrire(bilan: BilanSources) -> Iterable[str]:
    """Le bilan en lignes lisibles (écran, journal)."""
    for essai in bilan.essais:
        yield f"{essai.nom} : code {essai.code} ({essai.raison})"
    if bilan.arret == "budget":
        yield "toutes les sources utilisables sont à leur seuil : attendre"
    elif bilan.arret == "aucune":
        yield "aucune source ne couvre les champs demandés"
    elif bilan.arret == "echec":
        yield "aucune source n'a rendu de données"
    else:
        yield f"source(s) retenue(s) : {', '.join(bilan.retenues)}"
