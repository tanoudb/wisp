"""Appariement des entités sans clé commune (19/12/2026).

`wisp.sources.recouper_entites` suppose que les sources désignent la même entité par la même clé (`lien`). Quand elles
n'en partagent aucune (deux sites qui publient le même logement sans identifiant commun), on ne peut apparier que par ce
que chaque ligne dit d'elle-même : adresse, surface, nombre de pièces…

Règles :

- l'opérateur déclare les champs comparés (`Regle` : champ, genre, poids, tolérance, obligatoire), le seuil et
  l'avance ; aucun poids ni seuil n'est donné ici comme « sûr » ;
- le score d'une paire est la moyenne pondérée des similitudes des champs comparés (présents des deux côtés) :
  - `texte` : 1 si les deux textes sont les mêmes (casse, accents et espaces ignorés), sinon 0 ;
  - `adresse` : jetons de l'adresse (casse, accents, ponctuation ignorés), Jaccard |A∩B| / |A∪B| ;
  - `nombre` : 1 si |a − b| ≤ `tolerance`, sinon 0 ; un texte numérique (`45`, `45,5`) se lit comme un nombre ;
- un champ vide (absent, `None`, texte vide) n'est **jamais** une concordance : il n'entre ni au numérateur ni au
  poids ; un champ obligatoire vide d'un côté écarte la paire ; sans aucun champ comparable, la paire est écartée ;
- une paire n'est retenue que si son score atteint le seuil, qu'elle est le meilleur choix des **deux** côtés à la fois,
  et qu'aucun rival (des entités encore libres, de l'un ou l'autre côté) n'a un score à moins de `avance` du sien ;
  à égalité de score, rien n'est choisi au hasard : c'est un `Doute` dit avec sa raison ;
- un candidat au-dessus du seuil mais non retenu est un `Doute` ; ses deux entités et ses rivaux restent alors sans
  paire (jamais appariés plus bas par défaut) ;
- une entité n'est appariée qu'une fois ; l'ordre est déterministe (score décroissant, puis identifiants) ;
- `blocage` : un champ pour borner les comparaisons (seules les lignes de même forme du champ sont comparées) ;
  une ligne dont le champ de blocage est vide n'est jamais appariée ; `Appariement.compares` dit le coût (nombre de
  paires évaluées), pour mesurer ce que le blocage épargne ;
- aucun réseau : le module reçoit des lignes déjà lues (`Mapping[identifiant, ligne]`).

Outils de lecture : `scripts/apparier_sources.py` et `scripts/fusionner_sources.py --apparier` (le YAML de
l'opérateur se lit par `lire_config`, partagé, jamais recopié). Guide : `docs/appariement-entites.md`.
"""

from __future__ import annotations

import math
import re
import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

import yaml

Genre = Literal["texte", "adresse", "nombre"]
GENRES = ("texte", "adresse", "nombre")
CLES_REGLES = {"champ", "genre", "poids", "tolerance", "obligatoire"}
CLES_CONFIG = {"seuil", "avance", "blocage", "regles"}


class AppariementInvalide(ValueError):
    """Règle, seuil ou valeur mal écrite : le message dit où."""


@dataclass(frozen=True)
class Regle:
    champ: str
    genre: Genre = "texte"
    poids: float = 1.0
    tolerance: float = 0.0
    obligatoire: bool = False

    def __post_init__(self) -> None:
        if not isinstance(self.champ, str) or not self.champ.strip():
            raise AppariementInvalide("une règle doit nommer son champ")
        if self.genre not in GENRES:
            raise AppariementInvalide(f"{self.champ} : genre {self.genre!r} (texte, adresse ou nombre)")
        if isinstance(self.poids, bool) or not isinstance(self.poids, (int, float)):
            raise AppariementInvalide(f"{self.champ} : poids numérique attendu")
        if not math.isfinite(self.poids) or self.poids <= 0:
            raise AppariementInvalide(f"{self.champ} : poids strictement positif attendu ({self.poids!r})")
        if isinstance(self.tolerance, bool) or not isinstance(self.tolerance, (int, float)):
            raise AppariementInvalide(f"{self.champ} : tolérance numérique attendue")
        if not math.isfinite(self.tolerance) or self.tolerance < 0:
            raise AppariementInvalide(f"{self.champ} : tolérance positive ou nulle attendue ({self.tolerance!r})")


@dataclass(frozen=True)
class Config:
    """Le YAML de l'opérateur : seuil, avance, blocage et règles (aucun chiffre donné ici comme « sûr »)."""

    regles: tuple[Regle, ...]
    seuil: float
    avance: float = 0.0
    blocage: str | None = None


def _nombre_yaml(valeur: Any, ou: str) -> float:
    if isinstance(valeur, bool) or not isinstance(valeur, (int, float)):
        raise AppariementInvalide(f"{ou} : un nombre attendu (reçu {valeur!r})")
    return float(valeur)


def lire_config(chemin: Path) -> Config:
    """Lit le YAML de l'opérateur (`seuil`, `avance`, `blocage`, `regles:`), partagé par les deux outils."""
    try:
        donnees = yaml.safe_load(chemin.read_text(encoding="utf-8"))
    except OSError as erreur:
        raise AppariementInvalide(f"{chemin} : illisible ({erreur})") from erreur
    except yaml.YAMLError as erreur:
        raise AppariementInvalide(f"{chemin} : YAML invalide ({erreur})") from erreur
    if not isinstance(donnees, dict):
        raise AppariementInvalide(f"{chemin} : un dictionnaire attendu")
    inconnues = sorted(set(donnees) - CLES_CONFIG)
    if inconnues:
        raise AppariementInvalide(f"{chemin} : clé(s) inconnue(s) : {', '.join(inconnues)}")
    if "seuil" not in donnees:
        raise AppariementInvalide(f"{chemin} : `seuil` est obligatoire")
    seuil = _nombre_yaml(donnees["seuil"], "seuil")
    avance = _nombre_yaml(donnees.get("avance", 0.0), "avance")
    blocage = donnees.get("blocage")
    blocage_propre: str | None = None
    if blocage is not None:
        if not isinstance(blocage, str) or not blocage.strip():
            raise AppariementInvalide("`blocage` doit nommer un champ")
        blocage_propre = blocage.strip()
    brut = donnees.get("regles")
    if not isinstance(brut, list) or not brut:
        raise AppariementInvalide("`regles` doit être une liste non vide")
    regles: list[Regle] = []
    for i, fiche in enumerate(brut, start=1):
        ou = f"règle {i}"
        if not isinstance(fiche, dict):
            raise AppariementInvalide(f"{ou} : un dictionnaire attendu")
        inconnues = sorted(set(fiche) - CLES_REGLES)
        if inconnues:
            raise AppariementInvalide(f"{ou} : clé(s) inconnue(s) : {', '.join(inconnues)}")
        genre = fiche.get("genre", "texte")
        if genre not in GENRES:
            raise AppariementInvalide(f"{ou} : genre {genre!r} (texte, adresse ou nombre)")
        obligatoire = fiche.get("obligatoire", False)
        if not isinstance(obligatoire, bool):
            raise AppariementInvalide(f"{ou} : `obligatoire` doit être vrai ou faux")
        try:
            regles.append(
                Regle(
                    champ=fiche.get("champ", ""),
                    genre=genre,
                    poids=_nombre_yaml(fiche.get("poids", 1.0), f"{ou} · poids"),
                    tolerance=_nombre_yaml(fiche.get("tolerance", 0.0), f"{ou} · tolerance"),
                    obligatoire=obligatoire,
                )
            )
        except AppariementInvalide as erreur:
            raise AppariementInvalide(f"{ou} : {erreur}") from erreur
    return Config(regles=tuple(regles), seuil=seuil, avance=avance, blocage=blocage_propre)


@dataclass(frozen=True)
class Paire:
    gauche: str
    droite: str
    score: float
    identiques: tuple[str, ...] = ()
    differents: tuple[str, ...] = ()


@dataclass(frozen=True)
class Doute:
    gauche: str
    droite: str
    score: float
    raison: str


@dataclass(frozen=True)
class Appariement:
    paires: tuple[Paire, ...] = ()
    doutes: tuple[Doute, ...] = ()
    gauche_sans_paire: tuple[str, ...] = ()
    droite_sans_paire: tuple[str, ...] = ()
    compares: int = 0


def _vide(valeur: Any) -> bool:
    return valeur is None or (isinstance(valeur, str) and not valeur.strip())


def _sans_accent(texte: str) -> str:
    decompose = unicodedata.normalize("NFKD", texte)
    return "".join(c for c in decompose if not unicodedata.combining(c))


def _forme_texte(texte: str) -> str:
    """Casse, accents et espaces ignorés."""
    return " ".join(_sans_accent(texte).split()).casefold()


def _mots_adresse(texte: str) -> frozenset[str]:
    """Jetons de l'adresse : casse, accents et ponctuation ignorés."""
    return frozenset(re.findall(r"[^\W_]+", _sans_accent(texte).casefold()))


def _nombre(valeur: Any, ou: str) -> float:
    if isinstance(valeur, bool):
        raise AppariementInvalide(f"{ou} : nombre attendu, reçu un booléen")
    if isinstance(valeur, (int, float)):
        nombre = float(valeur)
    elif isinstance(valeur, str):
        try:
            nombre = float(valeur.strip().replace(",", "."))
        except ValueError as erreur:
            raise AppariementInvalide(f"{ou} : nombre attendu, reçu {valeur!r}") from erreur
    else:
        raise AppariementInvalide(f"{ou} : nombre attendu, reçu {type(valeur).__name__}")
    if not math.isfinite(nombre):
        raise AppariementInvalide(f"{ou} : nombre fini attendu, reçu {valeur!r}")
    return nombre


def _similitude(regle: Regle, gauche: Any, droite: Any, ou: str) -> float:
    if regle.genre == "texte":
        return 1.0 if _forme_texte(str(gauche)) == _forme_texte(str(droite)) else 0.0
    if regle.genre == "adresse":
        a = _mots_adresse(str(gauche))
        b = _mots_adresse(str(droite))
        if not a or not b:
            return 0.0
        return len(a & b) / len(a | b)
    a_nombre = _nombre(gauche, f"{ou} · {regle.champ}")
    b_nombre = _nombre(droite, f"{ou} · {regle.champ}")
    return 1.0 if abs(a_nombre - b_nombre) <= regle.tolerance + 1e-12 else 0.0


def _bloc(valeur: Any) -> str | None:
    """Forme du champ de blocage : un entier (même en texte) reste le même bloc ; vide → None."""
    if _vide(valeur):
        return None
    if isinstance(valeur, bool):
        return str(valeur)
    if isinstance(valeur, int):
        return str(valeur)
    if isinstance(valeur, float) and valeur.is_integer():
        return str(int(valeur))
    return _forme_texte(str(valeur))


def _score(
    gauche: Mapping[str, Any], droite: Mapping[str, Any], regles: Sequence[Regle], ou: str
) -> tuple[float, tuple[str, ...], tuple[str, ...]] | None:
    """Score pondéré des champs comparables (présents des deux côtés) ; None = paire écartée."""
    total = 0.0
    poids = 0.0
    identiques: list[str] = []
    differents: list[str] = []
    for regle in regles:
        vg = gauche.get(regle.champ)
        vd = droite.get(regle.champ)
        if _vide(vg) or _vide(vd):
            if regle.obligatoire:
                return None  # champ obligatoire vide : jamais une concordance devinée
            continue
        similitude = _similitude(regle, vg, vd, ou)
        total += similitude * regle.poids
        poids += regle.poids
        (identiques if similitude == 1.0 else differents).append(regle.champ)
    if poids == 0:
        return None  # aucun champ comparable : rien à comparer
    return total / poids, tuple(identiques), tuple(differents)


def _valider(regles: Sequence[Regle], seuil: float, avance: float, blocage: str | None) -> None:
    if not regles:
        raise AppariementInvalide("au moins une règle est nécessaire")
    champs = [r.champ for r in regles]
    doubles = sorted({c for c in champs if champs.count(c) > 1})
    if doubles:
        raise AppariementInvalide(f"champ comparé deux fois : {', '.join(doubles)}")
    if isinstance(seuil, bool) or not isinstance(seuil, (int, float)) or not (0 < seuil <= 1):
        raise AppariementInvalide(f"seuil {seuil!r} : un nombre dans ]0 ; 1] attendu")
    if isinstance(avance, bool) or not isinstance(avance, (int, float)) or avance < 0 or not math.isfinite(avance):
        raise AppariementInvalide(f"avance {avance!r} : un nombre positif ou nul attendu")
    if blocage is not None and (not isinstance(blocage, str) or not blocage.strip()):
        raise AppariementInvalide("`blocage` doit nommer un champ")


def _paires_a_essayer(
    gauche: Mapping[str, Mapping[str, Any]],
    droite: Mapping[str, Mapping[str, Any]],
    blocage: str | None,
) -> list[tuple[str, str]]:
    if blocage is None:
        return [(g, d) for g in gauche for d in droite]
    par_gauche: dict[str, list[str]] = {}
    for identifiant, ligne in gauche.items():
        bloc = _bloc(ligne.get(blocage))
        if bloc is not None:
            par_gauche.setdefault(bloc, []).append(identifiant)
    par_droite: dict[str, list[str]] = {}
    for identifiant, ligne in droite.items():
        bloc = _bloc(ligne.get(blocage))
        if bloc is not None:
            par_droite.setdefault(bloc, []).append(identifiant)
    essais: list[tuple[str, str]] = []
    for bloc in sorted(par_gauche.keys() & par_droite.keys()):
        essais.extend((g, d) for g in par_gauche[bloc] for d in par_droite[bloc])
    return essais


def apparier(
    gauche: Mapping[str, Mapping[str, Any]],
    droite: Mapping[str, Mapping[str, Any]],
    regles: Sequence[Regle],
    *,
    seuil: float,
    avance: float = 0.0,
    blocage: str | None = None,
) -> Appariement:
    """Apparie une à une les entités de `gauche` et de `droite` par leurs champs déclarés (règles ci-dessus)."""
    _valider(regles, seuil, avance, blocage)
    essais = _paires_a_essayer(gauche, droite, blocage)
    # (score, gauche, droite, identiques, differents) au-dessus du seuil
    candidats: list[tuple[float, str, str, tuple[str, ...], tuple[str, ...]]] = []
    for g, d in essais:
        resultat = _score(gauche[g], droite[d], regles, f"{g} ↔ {d}")
        if resultat is None:
            continue
        score, identiques, differents = resultat
        if score >= seuil:
            candidats.append((score, g, d, identiques, differents))
    candidats.sort(key=lambda c: (-c[0], c[1], c[2]))
    pris_g: set[str] = set()
    pris_d: set[str] = set()
    paires: list[Paire] = []
    doutes: list[Doute] = []
    for score, g, d, identiques, differents in candidats:
        if g in pris_g or d in pris_d:
            continue
        # rivaux encore libres : même entité de l'un des deux côtés, à moins de `avance` du score
        rivaux: list[tuple[str, str, float]] = []  # (côté, identifiant, score)
        for s2, g2, d2, _, _ in candidats:
            if s2 < score - avance - 1e-9:
                break  # liste triée par score décroissant : les suivants sont plus bas
            trop_proche = (score - s2) < avance - 1e-9  # une avance juste égale à `avance` suffit
            if not (abs(s2 - score) <= 1e-9 or trop_proche):
                continue
            if g2 == g and d2 != d and d2 not in pris_d:
                rivaux.append(("d", d2, s2))
            elif d2 == d and g2 != g and g2 not in pris_g:
                rivaux.append(("g", g2, s2))
        if rivaux:
            _, rival_id, rival_score = max(rivaux, key=lambda r: (r[2], r[1]))
            if abs(rival_score - score) <= 1e-9:
                raison = f"à égalité avec {rival_id} (score {score:.3f}) : jamais choisi au hasard"
            else:
                raison = (
                    f"avance insuffisante sur {rival_id} "
                    f"({rival_score:.3f} contre {score:.3f}, avance {avance:.3f} attendue)"
                )
            doutes.append(Doute(g, d, score, raison))
            pris_g.add(g)
            pris_d.add(d)
            for cote_rival, autre, _ in rivaux:
                (pris_g if cote_rival == "g" else pris_d).add(autre)
            continue
        pris_g.add(g)
        pris_d.add(d)
        paires.append(Paire(g, d, score, identiques, differents))
    apparies_g = {p.gauche for p in paires}
    apparies_d = {p.droite for p in paires}
    return Appariement(
        paires=tuple(paires),
        doutes=tuple(doutes),
        gauche_sans_paire=tuple(ident for ident in gauche if ident not in apparies_g),
        droite_sans_paire=tuple(ident for ident in droite if ident not in apparies_d),
        compares=len(essais),
    )
