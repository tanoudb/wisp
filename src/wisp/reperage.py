"""Le repérage déterministe des champs d'une page de liste (ou de fiches), sans que la page porte le nom du champ.

Un vrai site écrit `price_color`, `h3 > a[title]`, `country-capital`, jamais `prix`. Ce module :
1. trouve les **blocs répétés** de la page (`blocs_repetes` : frères de même forme, ou éléments de même balise et
   de même classe, partout dans la page ; le plus fin quand un bloc en contient d'autres) ;
2. pour chaque champ demandé, énumère les **candidats** dans un bloc (un élément et sa source : le texte, `href`,
   `title`, `src`, `content`, `datetime`…), les relit dans tous les blocs de l'échantillon, et note chacun d'après
   trois choses : le **type** de la valeur (motif monétaire, unité de surface, date, lien propre à chaque bloc…),
   les **indices** que la page donne (mots de classe, `itemprop`, `data-*` : le lexique en plusieurs langues de
   `lexique`), et la **place** (un titre est un h1 à h4, un lien enveloppe le titre) ;
3. garde le meilleur candidat avec son **score de confiance** et sa **raison**. Sous `SEUIL_CONFIANCE`, ou quand
   deux candidats aussi probables donnent des valeurs différentes pour un champ typé (deux prix), le champ reste
   **vide** (`Vide`) et la raison est dite : aucune valeur n'est devinée en silence.

Le résultat est une liste de sélecteurs relisibles (`Repere.detail()` est un champ de recette, `docs/recettes.md`) :
`fabrique` les écrit dans la recette, `plan` les utilise pour l'essai, et `lire_bloc` lit un bloc avec eux.
"""

from __future__ import annotations

import re
import threading
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field
from functools import lru_cache
from statistics import fmean, median
from typing import Any
from urllib.parse import urldefrag, urljoin, urlsplit

from parsel import Selector
from parsel.csstranslator import HTMLTranslator

from . import recettes
from .fiches_structurees import CHAMPS_SANS_CONSTANTE, FICHES_MIN
from .lexique import CONCEPTS, Concept, jeton, jetons
from .qualite import SpecChamp
from .sans_recette import EXCLUS, _groupes, _masque, _texte_direct, typer

SEUIL_CONFIANCE = 0.6  # sous ce score, le champ reste vide (écrit ici, jamais ajusté après une mesure)
ECART_AMBIGU = 0.08  # deux candidats typés à moins de cet écart, aux valeurs différentes : ambigu, champ vide
ECHANTILLON = 40  # blocs relus pour juger un candidat
BLOCS_MIN = 3
_RE_CLASSE = re.compile(r"-?[A-Za-z_][\w-]*")
# Un jeton de classe qui ressemble à un hachage CSS (critère écrit le 18/12/2026, carte t_8696534d) : le préfixe
# d'un générateur CSS-in-JS (`bway-` de Viagogo, `sc-` de styled-components), ou un préfixe court et un suffixe
# court à majuscules mêlées (`bway-epUWUS`, `bway-bedJrB`, `sc-hKFxyK`). Jamais la partie parlante
# (`performerEventGridListItem__listItem`, `ensemble_eventGridListItemContent__contentPart`, `group`) ni une classe
# à tirets en minuscules (`responsive-carousel-next`).
_RE_JETON_HACHE = re.compile(
    r"^(?:(?:bway|sc)-[A-Za-z0-9]{1,8}(?:-\d+)?"
    r"|[a-z][a-z0-9]{0,7}-(?=[A-Za-z0-9]*[A-Z])(?=[A-Za-z0-9]*[a-z])[A-Za-z0-9]{4,10})$"
)


def est_un_jeton_hache(jeton: str) -> bool:
    """Le jeton de classe ressemble-t-il à un hachage CSS (`bway-epUWUS`, `bway-bedJrB`) ?"""
    return bool(_RE_JETON_HACHE.fullmatch(jeton))


def classes_parlantes(classes: Iterable[str]) -> list[str]:
    """Les classes sans les jetons hachés. Toutes restent quand aucune n'est parlante (des classes toutes hachées :
    un sélecteur sans classe prendrait n'importe quoi dans la page)."""
    liste = list(classes)
    parlantes = [c for c in liste if not est_un_jeton_hache(c)]
    return parlantes or liste


_BALISES_TITRE = {"h1": 1.0, "h2": 1.0, "h3": 1.0, "h4": 0.85}
_ATTRIBUTS_UTILES = (
    "href",
    "title",
    "src",
    "data-src",
    "data-original",
    "data-lazy-src",
    "alt",
    "content",
    "datetime",
    "aria-label",
    "value",
)
_MONNAIE = re.compile(r"[€$£¥]|\b(?:eur|euros?|usd|gbp|chf|dollars?)\b", re.IGNORECASE)
_RE_RESTE_MONTANT = re.compile(r"[\d\s.,  €$£¥]|\b(?:eur|euros?|usd|gbp|chf|ttc|ht|hc|cc)\b", re.IGNORECASE)
_UNITE_SURFACE = re.compile(r"\d\s*(?:m²|m2|m²|sqm|sq\.?\s?ft|km²|km2|ha)\b", re.IGNORECASE)
# Un mois écrit en toutes lettres (français ou anglais, abrégé ou non) : « 05 May 2027 », « 18 déc. ». Une date de
# billetterie s'écrit souvent sans l'année (« 18 Dec - 28 Dec ») : le mois est alors nommé, pas un mot quelconque
# (« 3 chambres » n'est pas une date).
_MOIS_DATE = (
    r"(?:janv|janvier|january|jan|f[ée]vr|f[ée]vrier|fevrier|february|f[ée]v|fev|feb|mars|march|mar|avril|april|avr|apr"
    r"|mai|may|juin|june|jun|juillet|july|juil|jul|ao[uû]t|august|aug|septembre|september|sept|sep|octobre|october|oct"
    r"|novembre|november|nov|d[ée]cembre|decembre|december|d[ée]c|dec)\.?"
)
_JOUR_DE_SEMAINE = r"(?:[A-Za-z]{3,9}\.?,?\s+)?"  # « Tue, » (viagogo), « mar. »
_DATE_SIMPLE = (
    r"(?:\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}(?::\d{2})?)?(?:Z|[+-]\d{2}:?\d{2})?|\d{1,2}[/.-]\d{1,2}[/.-]\d{2,4}"
    r"|\d{1,2}\s+" + _MOIS_DATE + r"(?:\s+\d{4})?|" + _MOIS_DATE + r"\s+\d{1,2},?\s+\d{4})"
)
# Une date, une plage de dates (« 05 May 2027 - 09 May 2027 », « 18 Dec - 28 Dec ») ou une séance (« Fri, 02 Apr •
# 18:00 » : le jour de la semaine devant, l'heure après le point médian) : les formes d'une carte de billetterie.
_DATE = re.compile(
    r"^\s*" + _JOUR_DE_SEMAINE + _DATE_SIMPLE + r"(?:\s*[-–—]\s*" + _JOUR_DE_SEMAINE + _DATE_SIMPLE + r")?"
    r"(?:\s*[•·]\s*\d{1,2}[:h]\d{2})?\s*$",
    re.IGNORECASE,
)
_CODE_POSTAL = re.compile(r"\b\d{5}\b|\(\d{2,3}\)\s*$")
_UNITES_DE_COMPTE = {
    "pieces": re.compile(r"\d+\s*(?:pi[eè]ces?|pcs?|p\b|rooms?)", re.IGNORECASE),
    "chambres": re.compile(r"\d+\s*(?:chambres?|ch\b|bedrooms?|beds?)", re.IGNORECASE),
}
_MOTS_NOMBRES = {
    **{m: i for i, m in enumerate(("zero", "one", "two", "three", "four", "five"))},
    **{m: i for i, m in enumerate(("zero", "un", "deux", "trois", "quatre", "cinq"))},
}
_TYPES_NUMERIQUES = ("prix", "loyer", "surface")
_ATTRIBUTS_D_IMAGE = ("src", "data-src", "data-original", "data-lazy-src")
# Les attributs que les scripts d'analyse et de suivi lisent (`data-gtm-…`, `data-ga-…`, `data-dd-…`) : jamais un texte
# que la page montre.
_ATTRIBUT_DE_SUIVI = re.compile(
    r"^data-(?:gtm|ga\d?|track|tracking|analytics|tag|tagmanager|layer|datalayer|event|pixel|segment|dd|amp-analytics)\b",
    re.IGNORECASE,
)


def _de_suivi(attribut: str | None) -> bool:
    return bool(attribut and _ATTRIBUT_DE_SUIVI.match(attribut))


_SANS_AMBIGUITE_DE_TITRE = ("titre", "nom")


@dataclass(frozen=True)
class Repere:
    """Un champ trouvé : comment le lire, avec la confiance qu'on lui accorde et pourquoi."""

    champ: str
    css: str
    score: float
    raison: str
    attribut: str | None = None
    format: str = "texte"
    decimale: str = "virgule"
    motif: str | None = None
    correspondance: dict[str, Any] | None = None
    tous: bool = False
    lien: bool = False
    adresse_page: bool = False
    exemples: tuple[str, ...] = ()
    ou: str = ""  # liste puis fiches : l'endroit où le champ est lu (« liste » ou « fiche »)

    def detail(self) -> str | dict[str, Any]:
        """Le champ de recette (`docs/recettes.md`, « Désigner un champ »)."""
        if self.adresse_page:
            return {"adresse_page": True}
        brut: dict[str, Any] = {"css": self.css}
        if self.attribut:
            brut["attribut"] = self.attribut
        if self.motif:
            brut["motif"] = self.motif
        if self.correspondance is not None:
            brut["correspondance"] = self.correspondance
        if self.format != "texte":
            brut["format"] = self.format
            if self.decimale == "point":
                brut["decimale"] = "point"
        if self.tous:
            brut["tous"] = True
        if self.lien:
            brut["lien"] = True
        return self.css if list(brut) == ["css"] else brut

    def decrire(self) -> str:
        cible = (
            self.css + (f" @{self.attribut}" if self.attribut else "")
            if not self.adresse_page
            else "adresse de la page"
        )
        endroit = f" [lu dans la {self.ou}]" if self.ou else ""
        return f"« {self.champ} » lu par {cible} (confiance {self.score:.2f} : {self.raison}){endroit}"


@dataclass(frozen=True)
class Vide:
    """Un champ qu'on ne lit pas : la raison est dite, le meilleur score aussi s'il y en a un."""

    champ: str
    raison: str
    score: float = 0.0

    def decrire(self) -> str:
        return f"« {self.champ} » non lu : {self.raison}"


# ── Les blocs répétés ───────────────────────────────────────────────────────────────────────────────


def _classes(el: Any) -> list[str]:
    """Les classes de l'élément, dans l'ordre et sans doublon : un jeton écrit deux fois (`class="a b a"`) est
    une seule classe (`class` est un ensemble de jetons). Un doublon comptait le bloc deux fois dans le groupe des
    blocs de même classe et dans leurs sélecteurs (page de billets de Viagogo, 18/12/2026 : `bway-jQrWBx` en
    double sur chaque carte → 20 blocs pour 10 cartes, 20 lignes pour 10, 10 doublons sur 20)."""
    return list(dict.fromkeys(c for c in (el.get("class") or "").split() if _RE_CLASSE.fullmatch(c)))


def _compter_cellules(racine: Any) -> tuple[dict[int, int], list[Any]]:
    """(comptes, éléments) : pour chaque élément de l'arbre, le nombre de ses cellules : le compte de
    `len(cellules(el))`, sans construire une cellule ni revisiter un sous-arbre (un parcours de bas en haut). Sur une
    page de 1 Mo aux blocs profonds, relire le sous-arbre de chaque candidat coûtait des millions de visites. Les
    comptes sont rangés par `id` : les éléments sont rendus aussi, à garder vivants (lxml recrée l'objet d'un élément
    que plus rien ne retient, et son `id` change)."""
    compte: dict[int, int] = {}
    elements = list(racine.iter())
    for el in reversed(elements):
        if not isinstance(el.tag, str):
            continue
        if _masque(el):
            compte[id(el)] = 0
            continue
        n = 1 if _texte_direct(el) else 0
        for nom, valeur in el.attrib.items():
            if nom == "href" or nom.startswith("data-"):
                brut = urlsplit(valeur).path.rstrip("/").rsplit("/", 1)[-1] if nom == "href" else valeur
                n += bool(typer(brut))
        compte[id(el)] = n + sum(compte.get(id(c), 0) for c in el if isinstance(c.tag, str))
    return compte, elements


# id de la racine → (racine, ses comptes, ses éléments : tous gardés vivants, les `id` des comptes en dépendent)
_MEMOIRE_COMPTES: dict[int, tuple[Any, dict[int, int], list[Any]]] = {}


def _comptes_de(racine: Any) -> dict[int, int]:
    """Les comptes de cellules de la page (la même racine : calculés une fois, le repérage relit la page plusieurs
    fois)."""
    with _VERROU_BLOCS:
        gardee = _MEMOIRE_COMPTES.get(id(racine))
    if gardee is not None and gardee[0] is racine:
        return gardee[1]
    compte, elements = _compter_cellules(racine)
    with _VERROU_BLOCS:
        while len(_MEMOIRE_COMPTES) >= _MEMOIRE_BLOCS_MAX:
            _MEMOIRE_COMPTES.pop(next(iter(_MEMOIRE_COMPTES)), None)
        _MEMOIRE_COMPTES[id(racine)] = (racine, compte, elements)
    return compte


def _candidats_de_blocs(racine: Any) -> list[list[Any]]:
    """Tous les groupes plausibles : frères de même forme, et éléments de même balise et de même classe n'importe où."""
    groupes: list[list[Any]] = []
    for parent in racine.iter():
        if not isinstance(parent.tag, str) or parent.tag in EXCLUS:
            continue
        enfants = [e for e in parent if isinstance(e.tag, str) and not _masque(e)]
        if len(enfants) >= BLOCS_MIN:
            groupes += [g for g in _groupes(enfants) if len(g) >= BLOCS_MIN]
    par_classe: dict[tuple[str, str], list[Any]] = {}
    for el in racine.iter():
        if not isinstance(el.tag, str) or el.tag in EXCLUS or _masque(el):
            continue
        for classe in _classes(el):
            par_classe.setdefault((el.tag, classe), []).append(el)
    for membres in par_classe.values():
        ensemble = set(map(id, membres))
        propres = [m for m in membres if not any(id(a) in ensemble for a in m.iterancestors())]
        if len(propres) >= BLOCS_MIN:
            groupes.append(propres)
    return groupes


CONTENU_MIN = (
    2  # champs de texte qu'un bloc répété porte au moins (1 : un témoignage n'est qu'un texte, `blocs_pour_champs`)
)
GROUPES_ESSAYES = 12  # groupes candidats essayés après les blocs ordinaires, par score décroissant (6 groupes ne
# suffisaient pas : viagogo 17/12, le groupe des 9 cartes d'événement était rang 9 derrière six conteneurs de mise en
# page qui ne lisaient qu'un champ, et la date de billetterie restait vide)


def _note_de_groupe(groupe: list[Any], comptes: dict[int, int], contenu_min: int = CONTENU_MIN) -> tuple[float, float]:
    """(score, contenu total) : le nombre de blocs fois leur contenu moyen, pondéré par l'homogénéité."""
    contenus = [comptes[id(g)] for g in groupe[:8]]
    moyenne = fmean(contenus)
    if moyenne < contenu_min:
        return 0.0, 0.0
    mediane = median(contenus)
    homogene = sum(0.5 * mediane <= c <= 1.5 * mediane for c in contenus) / len(contenus)
    return len(groupe) * moyenne * homogene, len(groupe) * moyenne


def _groupes_notes(racine: Any, contenu_min: int) -> list[tuple[float, float, list[Any]]]:
    """Les groupes de blocs candidats avec leur (score, contenu total), du meilleur au moins bon ; ceux sans score sont
    écartés. Un bloc sans contenu (aucune cellule : un squelette de chargement, des `div` vides, viagogo 17/12) n'est
    pas un élément de la liste : il ne compte ni dans le nombre, ni comme ligne vide du repérage."""
    notes: list[tuple[float, float, list[Any]]] = []
    vus: set[tuple[int, ...]] = set()
    comptes = _comptes_de(racine)
    for groupe in _candidats_de_blocs(racine):
        groupe = [g for g in groupe if comptes.get(id(g), 0) > 0]
        if len(groupe) < BLOCS_MIN:
            continue
        cle = tuple(map(id, groupe))
        if cle in vus:
            continue
        vus.add(cle)
        score, total = _note_de_groupe(groupe, comptes, contenu_min)
        if score > 0:
            notes.append((score, total, groupe))
    notes.sort(key=lambda n: -n[0])
    return notes


_MEMOIRE_BLOCS: dict[int, tuple[Any, list[Any]]] = {}  # id de la racine → (racine gardée vivante, ses blocs)
_MEMOIRE_BLOCS_MAX = 8  # quelques pages : le repérage, l'essai et la fabrique relisent la même
_VERROU_BLOCS = threading.Lock()


def blocs_repetes(racine: Any) -> list[Any]:
    """Les blocs répétés de la page, dans l'ordre du document : le groupe qui porte le plus de contenu ; quand ses
    blocs en contiennent d'autres, aussi nombreux et qui gardent l'essentiel du contenu, le plus fin (la ligne de
    trois pays n'est pas le pays). Une même page (la même racine) n'est cherchée qu'une fois : la recherche note des
    milliers de groupes candidats."""
    with _VERROU_BLOCS:
        gardee = _MEMOIRE_BLOCS.get(id(racine))
    if gardee is not None and gardee[0] is racine:
        return list(gardee[1])
    blocs = _chercher_les_blocs_repetes(racine)
    with _VERROU_BLOCS:  # la récolte en parallèle lit plusieurs pages à la fois
        while len(_MEMOIRE_BLOCS) >= _MEMOIRE_BLOCS_MAX:
            _MEMOIRE_BLOCS.pop(next(iter(_MEMOIRE_BLOCS)), None)
        _MEMOIRE_BLOCS[id(racine)] = (racine, blocs)
    return list(blocs)


def _chercher_les_blocs_repetes(racine: Any) -> list[Any]:
    notes = _groupes_notes(racine, CONTENU_MIN)
    return _affiner(notes, 0, racine) if notes else []


def blocs_candidats(racine: Any, maximum: int = 4) -> list[list[Any]]:
    """Les `maximum` meilleurs groupes de blocs répétés de la page, du meilleur au moins bon (le premier est
    `blocs_repetes`). Le groupe qui porte le plus de contenu n'est pas toujours la liste : 138 infobulles cachées d'une
    page de 40 cartes en portent plus (`liste_fiches.blocs_et_lien` cherche le groupe où chaque bloc a son lien)."""
    notes = _groupes_notes(racine, CONTENU_MIN)
    groupes: list[list[Any]] = []
    vus: set[tuple[int, ...]] = set()
    for rang in range(min(maximum, len(notes))):
        groupe = _affiner(notes, rang, racine)
        cle = tuple(map(id, groupe))
        if cle not in vus:
            vus.add(cle)
            groupes.append(groupe)
    return groupes


def _affiner(notes: list[tuple[float, float, list[Any]]], rang: int, racine: Any) -> list[Any]:
    """Le groupe de rang `rang`, ou, quand ses blocs en contiennent d'autres aussi nombreux qui gardent l'essentiel du
    contenu, le plus fin ; dans l'ordre du document."""
    score, total, meilleur = notes[rang]
    changement = True
    while changement:
        changement = False
        ids = set(map(id, meilleur))
        for _, total_b, autre in notes:
            if autre is meilleur or len(autre) < len(meilleur) or total_b < 0.95 * total:
                continue
            dedans = sum(any(id(a) in ids for a in e.iterancestors()) for e in autre)
            if dedans == len(autre):
                meilleur, total, changement = autre, total_b, True
                break
    voulus = set(map(id, meilleur))  # le rang dans le document est relevé en un seul parcours, pas bloc par bloc
    positions = {id(x): i for i, x in enumerate(racine.iter()) if id(x) in voulus}
    return sorted(meilleur, key=lambda e: positions[id(e)])


Signature = tuple[str, str]  # (balise, attribut class) du premier bloc d'un groupe


def _signature(bloc: Any) -> Signature:
    return bloc.tag, bloc.get("class") or ""


def _signature_parlante(bloc: Any) -> Signature:
    """La signature sans les jetons de classe hachés (`bway-epUWUS` de Viagogo, 18/12/2026) : la partie parlante
    (`performerEventGridListItem__listItem`) ; la signature entière quand aucun jeton parlant ne reste."""
    classes = (bloc.get("class") or "").split()
    parlantes = classes_parlantes(classes)
    if len(parlantes) == len(classes):
        return _signature(bloc)
    return bloc.tag, " ".join(parlantes)


def _signature_du_groupe(groupe: list[Any], notes: list[tuple[float, float, list[Any]]]) -> Signature:
    """La signature qui retrouve `groupe` dans les pages suivantes : sa partie parlante seulement quand elle désigne
    ce groupe-ci dans la page (`notes` : les groupes candidats de la page) ; sinon la signature entière, jetons
    hachés compris. Mesuré le 18/12/2026 : sur la page d'événements de Viagogo,
    `li.performerEventGridListItem__listItem` désigne le groupe de 9 cartes (les groupes de 6 et de 3 sont
    dedans) ; sur la page d'accueil, `div.group` désignerait 50 blocs (40 cartes + 10 cartes « Suivi ») au lieu
    de 40 — la signature garde alors ses jetons hachés."""
    brute = _signature(groupe[0])
    parlante = _signature_parlante(groupe[0])
    if parlante == brute:
        return brute
    memes = [g for _score, _total, g in notes if _signature_parlante(g[0]) == parlante]
    if not memes:
        return brute
    plus_grand = max(memes, key=len)
    if len(plus_grand) == len(groupe) and set(map(id, plus_grand)) == set(map(id, groupe)):
        return parlante
    return brute


def blocs_pour_champs(racine: Any, champs: list[SpecChamp]) -> tuple[list[Any], Signature | None]:
    """(blocs, signature) : les blocs répétés de la page. Un bloc à un seul texte (un témoignage, un titre) est écarté
    par le plancher de contenu ordinaire (2) quand un autre groupe de la page porte plus de contenu : si les champs
    demandés ne se lisent pas dans les blocs ordinaires, les groupes à un seul texte sont essayés par score
    décroissant, et le premier qui donne davantage de champs est gardé. Sa `signature` sert à retrouver le même groupe
    dans les pages suivantes (`blocs_comme`) ; `None` : les blocs ordinaires, relus par `blocs_repetes` partout.
    La signature laisse tomber les jetons de classe hachés quand la partie parlante désigne ce groupe-ci dans la
    page (`_signature_du_groupe`), sinon elle les garde : `blocs_comme` retrouve alors le groupe même après un
    déploiement qui change les hachages."""
    blocs = blocs_repetes(racine)

    def lus(groupe: list[Any]) -> int:
        return sum(isinstance(r, Repere) for r in reperer(groupe, champs).values()) if groupe else 0

    avant = lus(blocs)
    if not champs or avant >= len(champs):
        return blocs, None
    notes = _groupes_notes(racine, 1)
    meilleur, signature, a_battre = blocs, None, avant
    for score, _total, groupe in notes[:GROUPES_ESSAYES]:
        if score <= 0 or list(map(id, groupe)) == list(map(id, blocs)):
            continue
        nb = lus(groupe)
        if nb > a_battre:
            meilleur, signature, a_battre = groupe, _signature(groupe[0]), nb
        if a_battre >= len(champs):
            break
    if signature is not None:
        signature = _signature_du_groupe(meilleur, notes)
    return meilleur, signature


def blocs_comme(racine: Any, signature: Signature | None) -> list[Any]:
    """Les blocs de `racine` qui ont la forme de `signature` (le plus nombreux), ou `blocs_repetes` sans signature.
    `signature` est celle de `blocs_pour_champs` : entière, ou sa partie parlante (`_signature_parlante` la
    retrouve)."""
    if signature is None:
        return blocs_repetes(racine)
    memes = [
        g
        for _s, _t, g in _groupes_notes(racine, 1)
        if _signature(g[0]) == signature or _signature_parlante(g[0]) == signature
    ]
    return max(memes, key=len) if memes else []


# ── Les sélecteurs ──────────────────────────────────────────────────────────────────────────────────


_MISE_EN_PAGE = re.compile(
    r"^(?:col|row|container|wrapper|wrap|clearfix|mb|mt|mx|my|ms|me|px|py|pt|pb|ps|pe|d|w|h|g|gx|gy|order|offset|flex|"
    r"align|justify|float|text|bg|border|rounded|shadow)(?:-[\w-]+)?$"
)


def _etape(el: Any, classes: list[str], rang: bool) -> str:
    parent = el.getparent()
    pareils = [s for s in parent if isinstance(s.tag, str) and s.tag == el.tag] if parent is not None else []
    nth = f":nth-of-type({pareils.index(el) + 1})" if rang and len(pareils) > 1 else ""
    return f"{el.tag}{''.join('.' + c for c in classes)}{nth}"


_TRADUCTEUR = HTMLTranslator()
# Recherches de sélecteurs (XPath) par appel de `reperer`, au plus ; au-delà, les éléments restants sont laissés.
REQUETES_MAX = 5000
REQUETES_MIN = 300  # même pour un bloc très lourd : de quoi lire les champs qui portent un indice
TRAVAIL_MAX = 3_000_000  # éléments × profondeur d'un bloc, par recherche : le coût d'une recherche XPath dans le bloc
SANS_INDICE_MAX = 150  # candidats sans indice lus par champ (les candidats qui ont un indice sont tous lus)


def _budget_de(premier: Any, elements: list[Any]) -> int:
    """Le nombre de recherches XPath permises pour un repérage : une recherche coûte (éléments du bloc × profondeur) ;
    un bloc de 1 400 éléments sur 60 niveaux en coûte cent mille, un bloc ordinaire quelques centaines."""
    base = sum(1 for _ in premier.iterancestors())
    profondeur = max((sum(1 for _ in e.iterancestors()) - base for e in elements), default=1)
    return max(REQUETES_MIN, min(REQUETES_MAX, TRAVAIL_MAX // max(1, len(elements) * max(1, profondeur))))


@lru_cache(maxsize=8192)
def _xpath_de(selecteur: str) -> str:
    """Le sélecteur CSS traduit une fois en XPath (le même texte revient à chaque bloc de l'échantillon)."""
    return _TRADUCTEUR.css_to_xpath(selecteur)


def _trouver(racine: Any, selecteur: str) -> list[Any]:
    """Les éléments du sous-arbre de `racine` (lui compris) que désigne `selecteur` : le même résultat que
    `Selector(root=racine).css(...)`, sans envelopper chaque élément trouvé dans un `Selector` ; la recherche reste
    dans le sous-arbre de `racine`, jamais dans la page entière. Lève ce que cssselect lève sur un sélecteur refusé."""
    return racine.xpath(_xpath_de(selecteur))


def _selecteur_unique(el: Any, bloc: Any, retenues: set[str], budget: list[int] | None = None) -> str | None:
    """Le plus court sélecteur relatif au bloc qui ne désigne que `el` dans le premier bloc : d'abord la balise
    seule, puis une classe, puis toutes ; les classes de mise en page (`col-2`, `mb-0`) en dernier recours. `budget` :
    le nombre de recherches encore permises (un seul élément d'un bloc profond en demande des centaines) ; épuisé,
    l'élément n'a pas de sélecteur."""
    chemin = []
    courant = el
    while courant is not None and courant is not bloc:
        chemin.append(courant)
        courant = courant.getparent()
    chemin.reverse()

    def classes_de(e: Any, mise_en_page: bool) -> list[str]:
        return [c for c in _classes(e) if c in retenues and bool(_MISE_EN_PAGE.match(c)) is mise_en_page]

    # D'abord la descendance (`div a`), puis, en dernier recours, l'enfant direct (`div > a`) : un lien enfant de la
    # carte et des liens plus bas dans les mêmes balises ne se distinguent que par cela.
    for enfant in (False, True):
        for rang in (False, True):
            for longueur in range(2 if enfant else 1, len(chemin) + 1):
                suite = chemin[-longueur:]
                dernier = suite[-1]
                propres, mise = classes_de(dernier, False), classes_de(dernier, True)
                variantes = [[], *[[c] for c in propres], propres, [*propres, *mise]]
                for prefixe_avec_classes in (False, True):
                    debut = [_etape(e, classes_de(e, False) if prefixe_avec_classes else [], rang) for e in suite[:-1]]
                    for classes in variantes:
                        morceaux = [*debut, _etape(dernier, classes, rang)]
                        sel = _avec_l_enfant(morceaux) if enfant else " ".join(morceaux)
                        if budget is not None:
                            if budget[0] <= 0:
                                return None
                            budget[0] -= 1
                        try:
                            trouves = _trouver(bloc, sel)
                        except Exception:  # noqa: BLE001 — un sélecteur que cssselect refuse : candidat écarté
                            return None
                        if len(trouves) == 1 and trouves[0] is el:
                            return sel
    return None


def _avec_l_enfant(morceaux: list[str]) -> str:
    """Les deux derniers morceaux liés par `>` (le parent direct), les autres par la descendance."""
    return " ".join(morceaux[:-2] + [f"{morceaux[-2]} > {morceaux[-1]}"])


def _enveloppe(el: Any) -> bool:
    """Un élément qui n'enveloppe qu'un seul élément et ne porte aucun texte à lui : l'enfant a le même texte."""
    enfants = [c for c in el if isinstance(c.tag, str) and not _masque(c)]
    return len(enfants) == 1 and not _texte_direct(el)


def _selecteur_multiple(el: Any, bloc: Any) -> str | None:
    for classe in _classes(el):
        sel = f"{el.tag}.{classe}"
        trouves = _trouver(bloc, sel)
        if len(trouves) >= 2 and any(t is el for t in trouves):
            return sel
    return None


# ── Les valeurs et les indices ──────────────────────────────────────────────────────────────────────


def _texte(el: Any) -> str:
    """Le texte de l'élément, espaces réduites ; une espace avant une virgule (`<a>A</a> , <a>B</a>`) n'est que de la
    mise en page : « A, B »."""
    return " ".join("".join(el.itertext()).split()).replace(" ,", ",")


def _valeur(el: Any, attribut: str | None) -> str:
    if attribut is None:
        return _texte(el)
    return " ".join((el.get(attribut) or "").split())


@dataclass
class _Indices:
    forts: frozenset[str]
    proches: frozenset[str]
    contre: frozenset[str]


def _indices_du_champ(champ: SpecChamp, concept: Concept | None) -> _Indices:
    propres = frozenset(jetons(champ.nom))
    if concept is None:
        return _Indices(propres, frozenset(), frozenset())
    return _Indices(
        propres | {jeton(i) for i in concept.indices},
        frozenset(jeton(p) for p in concept.proches),
        frozenset(jeton(c) for c in concept.contre),
    )


def _indice(el: Any, bloc: Any, attribut: str | None, ind: _Indices) -> tuple[float, str, bool]:
    """(force de l'indice, d'où il vient, un jeton « contre » est présent). `itemprop` 1,0 ; classe 0,85 ;
    id et `data-*` 0,7 ; un indice faible la moitié ; l'élément englobant (dans le bloc) 0,4 de la valeur du sien."""
    meilleur, origine, contre = 0.0, "", False
    englobants = []
    for a in el.iterancestors():
        if a is bloc:
            break
        englobants.append(a)
    chaine = [el, *englobants[:2]]
    for rang, e in enumerate(chaine):
        facteur = 1.0 if rang == 0 else 0.4
        sources = [("itemprop", e.get("itemprop"), 1.0), ("classe", e.get("class"), 0.85), ("id", e.get("id"), 0.7)]
        # Quand c'est la valeur d'un attribut `data-*` qui est lue, les autres `data-*` du même élément disent autre
        # chose (`data-…-city-param` ne nomme pas `data-…-zipcode-param`) : aucun indice, aucun « contre ».
        if not (rang == 0 and attribut and attribut.startswith("data-")):
            sources += [
                (f"{n}", f"{n} {v}", 0.7)
                for n, v in e.attrib.items()
                if n.startswith("data-")
                and len(v) < 40
                and not _de_suivi(n)  # le suivi nomme ses étiquettes, pas l'élément
            ]
        if rang == 0 and attribut and attribut.startswith("data-"):
            sources.append((attribut, attribut, 0.85))
        for nom, valeur, poids in sources:
            if not valeur:
                continue
            tous = [j for v in valeur.split() for j in jetons(v)] if nom == "classe" else jetons(valeur)
            if rang <= 1 and any(j in ind.contre for j in tous):
                contre = True
            force = (
                poids
                if any(j in ind.forts for j in tous)
                else 0.5 * poids
                if any(j in ind.proches for j in tous)
                else 0
            )
            if force * facteur > meilleur:
                meilleur = force * facteur
                origine = f"{nom} « {valeur.strip()[:40]} »"
    return meilleur, origine, contre


# ── Les conversions (les mêmes que la recette, pour que l'essai et la recette lisent pareil) ─────────


def _nombre_lu(valeur: str, format_: str, decimale: str) -> int | float | None:
    return recettes._entier(valeur, decimale) if format_ == "entier" else recettes._nombre(valeur, decimale)


def _decimale_commune(valeurs: list[str], format_: str) -> str | None:
    """La convention décimale sous laquelle 90 % au moins des valeurs se lisent (la française à égalité), sinon None.
    Une valeur illisible (« 1.4E7 ») reste vide à la lecture : la recette ne la devine pas."""
    meilleure, part = None, 0.0
    for decimale in ("virgule", "point"):
        lues = sum(_nombre_lu(v, format_, decimale) is not None for v in valeurs) / max(1, len(valeurs))
        if lues > part:
            meilleure, part = decimale, lues
    return meilleure if part >= 0.9 else None


# ── Les candidats ───────────────────────────────────────────────────────────────────────────────────


@dataclass
class _Source:
    el: Any
    attribut: str | None
    css: str
    valeurs: list[str]  # une par bloc de l'échantillon, « » si rien
    ordre: int
    multiple: bool = False
    listes: list[list[str]] = field(default_factory=list)  # pour `tous` : les valeurs de chaque bloc

    @property
    def remplies(self) -> list[str]:
        return [v for v in self.valeurs if v]

    @property
    def support(self) -> float:
        return len(self.remplies) / max(1, len(self.valeurs))


@dataclass
class _Note:
    score: float
    raison: str
    source: _Source
    repere: dict[str, Any]
    accord: float = 0.0  # fiche : part des pages dont le `<title>` reprend la valeur (départage deux titres aussi sûrs)


def _sources_utiles(el: Any) -> list[str | None]:
    sources: list[str | None] = [None]
    sources += [a for a in _ATTRIBUTS_UTILES if el.get(a)]
    sources += [
        n for n, v in el.attrib.items() if n.startswith("data-") and n not in _ATTRIBUTS_UTILES and v and len(v) < 120
    ]
    return sources


def _lire_source(
    css_blocs: list[Selector], sel: str, attribut: str | None, multiple: bool
) -> tuple[list[str], list[list[str]]]:
    valeurs, listes = [], []
    for s in css_blocs:
        try:
            trouves = _trouver(s.root, sel)
        except Exception:  # noqa: BLE001
            trouves = []
        if multiple:
            liste = [v for t in trouves if (v := _valeur(t, attribut))]
            listes.append(liste)
            valeurs.append("\n".join(liste))
        else:
            valeurs.append(_valeur(trouves[0], attribut) if trouves else "")
    return valeurs, listes


def _poids_distinct(valeurs: list[str]) -> float:
    pleines = [v for v in valeurs if v]
    if len(pleines) < 4:
        return 1.0
    return 1.0 if len(set(pleines)) / len(pleines) >= 0.5 else 0.4


# ── La note d'un candidat, par sorte de champ ───────────────────────────────────────────────────────


def _noter_prix(champ: SpecChamp, src: _Source, hint: float, contre: bool, origine: str) -> _Note | None:
    pleines = src.remplies
    if not pleines or src.attribut in ("href", "src", "alt", "title"):
        return None
    if any("%" in v or re.search(r"/\s*(?:m|mois|an|nuit)\b", v, re.IGNORECASE) for v in pleines):
        return None
    if any(len(_RE_RESTE_MONTANT.sub("", v)) > 2 for v in pleines):
        return None  # un texte qui contient un prix parmi d'autres mots (un conteneur), pas le prix lui-même
    decimale = _decimale_commune(pleines, "nombre")
    if decimale is None:
        return None
    monnaie = sum(bool(_MONNAIE.search(v)) for v in pleines) / len(pleines) >= 0.8
    if not monnaie and hint < 0.45:
        return None
    score = src.support * (0.35 + 0.4 * monnaie + 0.5 * hint)
    if contre:
        score -= 0.5
    raison = ", ".join(r for r in ("motif monétaire" if monnaie else "", origine) if r)
    return _Note(min(1.0, score), raison, src, {"format": "nombre", "decimale": decimale})


def _noter_surface(champ: SpecChamp, src: _Source, hint: float, contre: bool, origine: str) -> _Note | None:
    pleines = src.remplies
    if not pleines or src.attribut in ("href", "src", "alt", "title"):
        return None
    unite = sum(bool(_UNITE_SURFACE.search(v)) for v in pleines) / len(pleines) >= 0.8
    if not unite and hint < 0.45:
        return None
    motif = None
    valeurs = pleines
    if unite and not all(re.fullmatch(r"[\d\s., ]+\s*\S*", v) for v in pleines):
        motif = r"(\d[\d\s.,]*)\s*(?:m²|m2|m²|sqm|km²|km2|ha)"
        valeurs = [m.group(1) for v in pleines if (m := re.search(motif, v, re.IGNORECASE))]
        if len(valeurs) < len(pleines):
            return None
    decimale = _decimale_commune([re.sub(r"\s*(?:m²|m2|m²|sqm|km²|km2|ha)$", "", v) for v in valeurs], "nombre")
    if decimale is None:
        return None
    score = src.support * (0.35 + 0.4 * unite + 0.5 * hint)
    raison = ", ".join(r for r in ("unité de surface" if unite else "", origine) if r)
    brut = {"format": "nombre", "decimale": decimale}
    if motif:
        brut["motif"] = motif
    return _Note(min(1.0, score), raison, src, brut)


def _noter_nombre(champ: SpecChamp, src: _Source, hint: float, contre: bool, origine: str) -> _Note | None:
    """Un entier ou un nombre sans motif propre (population, pièces, note) : un indice, ou une unité de compte."""
    pleines = src.remplies
    if not pleines or src.attribut in ("href", "src", "alt"):
        return None
    format_ = "entier" if champ.type == "entier" else "nombre"
    unite_re = _UNITE_DE_COMPTE_POUR.get(champ.nom)
    unite = bool(unite_re) and sum(bool(unite_re.search(v)) for v in pleines) / len(pleines) >= 0.8
    motif = None
    valeurs = pleines
    if unite:
        motif = r"(\d+)"
        valeurs = [m.group(1) for v in pleines if (m := re.search(motif, v))]
    elif champ.nom == "note":
        autres = [
            v for v in pleines if _nombre_lu(v, format_, "virgule") is None and _nombre_lu(v, format_, "point") is None
        ]
        if autres and all(re.search(r"\d+(?:[.,]\d+)?\s*(?:/|sur|out of)\s*\d+", v) for v in autres):
            motif = r"(\d+(?:[.,]\d+)?)\s*(?:/|sur|out of)\s*\d+"
            valeurs = [m.group(1) for v in pleines if (m := re.search(motif, v))]
    if len(valeurs) < len(pleines):
        return None
    if not unite and hint < 0.45:
        return None
    decimale = _decimale_commune(valeurs, format_)
    if decimale is None:
        return None
    score = src.support * (0.2 + 0.8 * hint + 0.4 * unite)
    raison = ", ".join(r for r in ("unité de compte" if unite else "", origine) if r)
    brut: dict[str, Any] = {"format": format_, "decimale": decimale}
    if motif:
        brut["motif"] = motif
    return _Note(min(1.0, score), raison, src, brut)


_UNITE_DE_COMPTE_POUR = _UNITES_DE_COMPTE


def _noter_lien(
    champ: SpecChamp, src: _Source, hint: float, contre: bool, origine: str, titre_proche: float
) -> _Note | None:
    if src.attribut != "href" or src.el.tag != "a":
        return None
    pleines = [v for v in src.remplies if not v.startswith(("#", "javascript:", "mailto:", "tel:"))]
    if len(pleines) < max(1, int(0.9 * len(src.valeurs))):
        return None
    if len(src.valeurs) >= BLOCS_MIN and len(set(pleines)) / len(pleines) < 0.9:
        return None  # pas propre à chaque bloc : un lien de menu, d'auteur, d'étiquette
    score = src.support * (0.55 + 0.25 * titre_proche + 0.2 * hint)
    raison = (
        "adresse propre à chaque bloc"
        + (", lien du titre ou lien du bloc" if titre_proche else "")
        + (f", {origine}" if origine else "")
    )
    return _Note(min(1.0, score), raison, src, {"lien": True})


def _noter_image(champ: SpecChamp, src: _Source, hint: float, contre: bool, origine: str) -> _Note | None:
    if src.el.tag != "img" or src.attribut not in _ATTRIBUTS_D_IMAGE:
        return None
    pleines = src.remplies
    if not pleines or any(v.startswith("data:") for v in pleines):
        return None
    if len(pleines) < 0.9 * len(src.valeurs):
        return None
    score = src.support * (0.6 + 0.3 * hint + 0.1 * (src.ordre == 0))
    return _Note(min(1.0, score), "image du bloc" + (f", {origine}" if origine else ""), src, {"lien": True})


def _noter_date(champ: SpecChamp, src: _Source, hint: float, contre: bool, origine: str) -> _Note | None:
    pleines = src.remplies
    if not pleines or src.attribut in ("href", "src", "alt"):
        return None
    if sum(bool(_DATE.match(v)) for v in pleines) / len(pleines) < 0.9:
        return None
    balise = src.el.tag == "time"
    score = src.support * (0.35 + 0.4 + 0.3 * max(hint, 0.5 if balise else 0))
    return _Note(
        min(1.0, score), "motif de date" + (", balise time" if balise else f", {origine}" if origine else ""), src, {}
    )


def _noter_titre(champ: SpecChamp, src: _Source, hint: float, contre: bool, origine: str, bloc: Any) -> _Note | None:
    pleines = src.remplies
    if (
        not pleines
        or src.attribut in ("href", "src", "datetime", "value")
        or src.attribut
        and src.attribut.startswith("data-")
    ):
        return None
    if any(_MONNAIE.search(v) and len(v) < 20 for v in pleines) or any(re.fullmatch(r"[\d\s.,]+", v) for v in pleines):
        return None
    titre = 0.0
    el = src.el
    for e in [el, *el.iterancestors()]:
        if e is bloc:
            break
        if e.tag in _BALISES_TITRE:
            titre = max(titre, _BALISES_TITRE[e.tag])
    raison = []
    if titre:
        raison.append("titre de niveau " + next(e.tag for e in [el, *el.iterancestors()] if e.tag in _BALISES_TITRE))
    if src.attribut == "title":
        titre = max(titre, 0.45)
        raison.append("attribut title")
        if len(pleines) >= 1 and titre >= 0.9:
            titre = 1.0
    elif src.attribut == "alt":
        titre = max(titre, 0.25)
        raison.append("texte alternatif de l'image")
    elif src.attribut not in (None, "content"):
        return None
    elif titre == 0 and el.tag in ("a", "strong", "b"):
        titre = 0.35
        raison.append("texte de lien" if el.tag == "a" else "texte en gras")
    if sum(v.endswith(("...", "…")) for v in pleines) / len(pleines) >= 0.5:
        titre *= 0.5
        raison.append("texte coupé")
    if origine:
        raison.append(origine)
    if titre == 0 and hint < 0.45:
        return None
    longueur = fmean(len(v) for v in pleines)
    if longueur > 200:
        return None
    score = src.support * min(1.0, 0.7 * titre + 0.6 * hint + 0.1) * _poids_distinct(src.valeurs)
    return _Note(score, ", ".join(raison), src, {})


def _noter_texte(
    champ: SpecChamp, src: _Source, hint: float, contre: bool, origine: str, concept: Concept | None
) -> _Note | None:
    pleines = src.remplies
    if not pleines or hint < 0.45 or src.attribut in ("href", "src"):
        return None
    if src.attribut not in (None, "content", "title", "alt", "aria-label", "value") and not src.attribut.startswith(
        "data-"
    ):
        return None
    bonus = 0.0
    if concept and concept.nom == "ville" and sum(bool(_CODE_POSTAL.search(v)) for v in pleines) / len(pleines) >= 0.8:
        bonus = 0.4
        origine = f"{origine}, code postal"
    if concept and concept.nom in ("titre", "nom", "reference"):
        pass
    score = (
        src.support
        * min(1.0, 0.25 + 0.65 * hint + bonus)
        * (_poids_distinct(src.valeurs) if champ.nom == "reference" else 1)
    )
    if contre:
        score -= 0.3
    return _Note(score, origine or "indice du champ", src, {})


# ── L'énumération et le choix ───────────────────────────────────────────────────────────────────────


def _en_ordre(blocs: list[Any]) -> dict[int, int]:
    return {}


def _mot_de_classe(note: _Note) -> bool:
    return False


def _note_en_mots(
    champ: SpecChamp, blocs: list[Any], css_blocs: list[Selector], retenues: set[str], ind: _Indices
) -> list[_Note]:
    """Une note écrite en mots dans la classe (`star-rating Three`) : lue avec un motif et une table."""
    notes: list[_Note] = []
    premier = blocs[0]
    for el in premier.iter():
        if not isinstance(el.tag, str) or el is premier:
            continue
        for base in _classes(el):
            if not any(j in ind.forts for j in jetons(base)):
                continue
            sel = f"{el.tag}.{base}"
            valeurs = []
            for s in css_blocs:
                trouves = _trouver(s.root, sel)
                classes = (trouves[0].get("class") or "").split() if trouves else []
                valeurs.append(next((c for c in classes if c != base and c.lower() in _MOTS_NOMBRES), ""))
            if sum(bool(v) for v in valeurs) < 0.9 * len(valeurs):
                continue
            table = {v: _MOTS_NOMBRES[v.lower()] for v in sorted(set(valeurs)) if v}
            src = _Source(el, "class", sel, valeurs, 0)
            notes.append(
                _Note(
                    min(1.0, src.support * (0.4 + 0.5)),
                    f"mot de classe « {base} » suivi d'un nombre en lettres",
                    src,
                    {
                        "format": "entier",
                        "motif": rf"{re.escape(base)} (\w+)",
                        "correspondance": {k: v for k, v in sorted(table.items())},
                    },
                )
            )
    return notes


# ── Le libellé : « UPC » dans une cellule, la valeur dans la cellule d'à côté ───────────────────────────

LIBELLE_MAX = 40  # un libellé est court : un paragraphe qui contient le mot n'en est pas un
FORCE_LIBELLE = 0.8  # un libellé vaut un peu moins qu'une classe (0,85) et qu'un `itemprop` (1,0)


def _libelle_de(el: Any, ind: _Indices) -> str | None:
    """Le texte de `el` s'il est le libellé du champ (court, un mot du champ dedans, aucun mot « contre »)."""
    texte = _texte(el).strip(" :")
    if not texte or len(texte) > LIBELLE_MAX or '"' in texte or "\\" in texte:
        return None
    mots = jetons(texte)
    if not mots or len(mots) > 3 or any(j in ind.contre for j in mots):
        return None
    return texte if any(j in ind.forts for j in mots) else None


def _valeur_du_libelle(el: Any) -> tuple[Any, Any] | None:
    """(l'ancre du sélecteur, l'élément valeur) : le frère suivant du libellé (`<th>UPC</th><td>…</td>`), sinon le frère
    suivant de son parent quand il l'enveloppe seul (`<div><h2>Description</h2></div><p>…</p>`)."""
    suivant = el.getnext()
    if suivant is not None and isinstance(suivant.tag, str):
        return el, suivant
    parent = el.getparent()
    if parent is not None and len([c for c in parent if isinstance(c.tag, str)]) == 1:
        suivant = parent.getnext()
        if suivant is not None and isinstance(suivant.tag, str):
            return parent, suivant
    return None


def _selecteur_de_libelle(ancre: Any, valeur: Any, texte: str) -> str:
    if ancre.get("id") and re.fullmatch(r"-?[A-Za-z_][\w-]*", ancre.get("id")):
        debut = f"#{ancre.get('id')}"
    else:
        debut = ancre.tag + "".join(f".{c}" for c in _classes(ancre)[:2]) + f':contains("{texte}")'
    return f"{debut} + {valeur.tag}"


def _sources_par_libelle(ind: _Indices, css_blocs: list[Selector], elements: list[Any]) -> list[tuple[str, _Source]]:
    """Les valeurs désignées par un libellé du champ : le sélecteur (libellé puis valeur voisine) est relu dans chaque
    bloc de l'échantillon ; une source qui ne lit rien nulle part est écartée."""
    sources: list[tuple[str, _Source]] = []
    vus: set[str] = set()
    for el in elements:
        texte = _libelle_de(el, ind)
        place = _valeur_du_libelle(el) if texte else None
        if texte is None or place is None:
            continue
        ancre, valeur = place
        sel = _selecteur_de_libelle(ancre, valeur, texte)
        if sel in vus:
            continue
        vus.add(sel)
        valeurs, _ = _lire_source(css_blocs, sel, None, False)
        if any(valeurs):
            ordre = elements.index(valeur) if valeur in elements else 0
            sources.append((f"libellé « {texte} »", _Source(valeur, None, sel, valeurs, ordre, False, [])))
    return sources


_VALEUR_ET_UNITE = re.compile(r"^\s*\d[\d\s.,  ]*\s*(m²|m2|sqm)\b(.*)$", re.IGNORECASE)
_MOTS_EXCLUS = re.compile(r"[^\W\d_]{4,}")


def _sources_par_unite(css_blocs: list[Selector], premier: Any) -> list[tuple[str, _Source]]:
    """La surface d'une carte dont les éléments n'ont ni classe ni place fixe (des `li` sans classe, « 2 chambres »,
    « 58 m² », « 2 700 m² de terrain » dans un ordre qui change) : on la désigne par son **contenu**, l'élément qui
    commence par un nombre suivi de l'unité. Les éléments qui disent autre chose après l'unité (« de terrain ») sont
    écartés par leurs mots (`:not(:contains("terrain"))`). Source écartée si elle ne lit pas une valeur seule."""
    balises: Counter[str] = Counter()
    unites: Counter[str] = Counter()
    exclus: set[str] = set()
    for e in (x for s in css_blocs for x in s.root.iter()):
        if not isinstance(e.tag, str) or e.tag in EXCLUS or _masque(e) or len(e) and not _texte_direct(e):
            continue
        trouve = _VALEUR_ET_UNITE.match(_texte(e))
        if not trouve:
            continue
        reste = trouve.group(2).strip()
        if reste:
            exclus.update(m.lower() for m in _MOTS_EXCLUS.findall(reste))
        else:
            balises[e.tag] += 1
            unites[trouve.group(1)] += 1
    if not balises:
        return []
    balise, unite = balises.most_common(1)[0][0], unites.most_common(1)[0][0]
    sel = f'{balise}:contains("{unite}")' + "".join(f':not(:contains("{mot}"))' for mot in sorted(exclus))
    valeurs, _ = _lire_source(css_blocs, sel, None, False)
    if not any(valeurs):
        return []
    return [("contenu : un nombre suivi de l'unité", _Source(premier, None, sel, valeurs, 0, False, []))]


def reperer(
    blocs: list[Any], champs: list[SpecChamp], *, fiche: bool = False, noms_du_site: frozenset[str] = frozenset()
) -> dict[str, Repere | Vide]:
    """Pour chaque champ demandé, le repère trouvé ou `Vide` avec la raison. `blocs` : les blocs répétés d'une page
    (`blocs_repetes`), ou, avec `fiche=True`, la racine de quelques fiches de même forme (un « bloc » par fiche).
    `noms_du_site` : un élément qui ne lit que le nom du site n'est la valeur d'aucun champ."""
    resultat: dict[str, Repere | Vide] = {}
    if not blocs:
        return {c.nom: Vide(c.nom, "aucun bloc répété dans la page") for c in champs}
    echantillon = blocs[:ECHANTILLON]
    css_blocs = [Selector(root=b) for b in echantillon]
    premier = echantillon[0]
    classes_par_bloc = Counter(
        c for b in echantillon for c in {x for e in b.iter() if isinstance(e.tag, str) for x in _classes(e)}
    )
    retenues = {c for c, k in classes_par_bloc.items() if k >= 0.8 * len(echantillon)}
    elements = [
        e
        for e in premier.iter()
        if isinstance(e.tag, str)
        and e is not premier
        and e.tag not in EXCLUS
        and not _masque(e)
        and not (fiche and any(a.tag in ("nav", "footer") for a in e.iterancestors()))  # le menu n'est pas la fiche
    ]
    selecteurs: dict[int, str | None] = {}
    sources_par_cle: dict[tuple[int, str | None, bool], _Source] = {}
    budget = [_budget_de(premier, elements)]  # les recherches XPath qui restent pour tout ce repérage (tous champs)
    enveloppes = {id(e) for e in elements if _enveloppe(e)}
    rang_des_elements = {id(e): i for i, e in enumerate(elements)}

    def source(el: Any, attribut: str | None, multiple: bool) -> _Source | None:
        cle = (id(el), attribut, multiple)
        if cle in sources_par_cle:
            return sources_par_cle[cle]
        if multiple:
            sel = _selecteur_multiple(el, premier)
        else:
            if selecteurs.get(id(el)) is None:  # un échec n'est pas gardé : le champ suivant a peut-être du budget
                selecteurs[id(el)] = _selecteur_unique(el, premier, retenues, budget)
            sel = selecteurs[id(el)]
        if sel is None:
            return None
        if budget[0] < len(css_blocs):  # lire la source demande une recherche par bloc de l'échantillon
            return None
        budget[0] -= len(css_blocs)
        valeurs, listes = _lire_source(css_blocs, sel, attribut, multiple)
        src = _Source(el, attribut, sel, valeurs, rang_des_elements[id(el)], multiple, listes)
        sources_par_cle[cle] = src
        return src

    for rang_du_champ, champ in enumerate(champs):
        # Le budget se partage : un champ n'use pas ce qui reste aux suivants (le titre d'une carte, premier, lisait ses
        # centaines de candidats et le lien du titre n'avait plus de recherche). Ce qu'un champ n'emploie pas est rendu.
        reserve = budget[0] - budget[0] // (len(champs) - rang_du_champ)
        budget[0] -= reserve
        concept = CONCEPTS.get(champ.nom)
        ind = _indices_du_champ(champ, concept)
        if champ.type == "lien" and champ.nom == "lien" and fiche:
            resultat[champ.nom] = Repere(champ.nom, "", 1.0, "adresse de la page", adresse_page=True)
            budget[0] += reserve
            continue
        notes: list[_Note] = []
        plusieurs = bool(concept and concept.plusieurs)
        candidats: list[tuple[Any, str | None, float, str, bool]] = []
        for el in elements:
            for attribut in _sources_utiles(el):
                if plusieurs and attribut is not None:
                    continue
                hint, origine, contre = _indice(el, premier, attribut, ind)
                if attribut is None and id(el) in enveloppes and hint < 0.45:
                    continue  # une enveloppe sans indice : son seul enfant porte le même texte
                if champ.nom == "lien" or champ.nom == "image":
                    if (champ.nom == "lien") != (el.tag == "a") and champ.nom != "image":
                        continue
                    if champ.nom == "image" and el.tag != "img":
                        continue
                    # Seul l'attribut d'une adresse est un lien ou une image (`_noter_lien`, `_noter_image`) : lire
                    # les autres attributs d'un lien (`data-*`, `aria-label`) user le budget de lecture des sources
                    # avant le lien du titre d'une carte (les dix liens des photos passent d'abord).
                    if attribut not in (("href",) if champ.nom == "lien" else _ATTRIBUTS_D_IMAGE):
                        continue
                if (
                    champ.nom not in ("lien", "image", "titre", "nom")
                    and not (
                        champ.nom in _TYPES_NUMERIQUES or champ.type in ("entier", "nombre") or champ.nom == "date"
                    )
                    and hint < 0.45
                ):
                    continue
                candidats.append((el, attribut, hint, origine, contre))
        # Un bloc profond porte des milliers de candidats sans le moindre indice (des `div` sans classe parlante) : on
        # lit d'abord ceux qui ont un indice, puis les SANS_INDICE_MAX premiers des autres (ordre du document). Les
        # notes sont ensuite remises dans l'ordre du document : la même liste qu'en lisant tout, si rien n'est écarté.
        a_lire = [c for c in candidats if c[2] >= 0.45] + [c for c in candidats if c[2] < 0.45][:SANS_INDICE_MAX]
        if champ.nom == "lien":  # le lien du titre d'abord : les dix liens des photos d'une carte ne l'affament pas
            a_lire.sort(key=lambda c: not _autour_d_un_titre(c[0], premier))
        notes_rangees: list[tuple[int, _Note]] = []
        refus_liens: list[tuple[_Source, str]] = []
        for el, attribut, hint, origine, contre in a_lire:
            src = source(el, attribut, plusieurs)
            if src is None or not src.remplies:
                continue
            ordre = rang_des_elements[id(el)]
            if plusieurs:
                if sum(len(x) >= 2 for x in src.listes) < 0.6 * len(src.listes):
                    continue
                note_tous = _Note(min(1.0, src.support * (0.25 + 0.65 * hint)), origine, src, {"tous": True})
                notes_rangees.append((ordre, note_tous))
                continue
            if attribut is None and _texte_a_lire(champ) and (motif := _liste_de_liens(el, premier, ind)):
                refus_liens.append((src, motif))
                continue
            note = _noter(champ, concept, src, hint, contre, origine, premier)
            if note is not None:
                notes_rangees.append((ordre, note))
        notes = [n for _, n in sorted(notes_rangees, key=lambda x: x[0])]
        if not plusieurs:
            for origine, src in _sources_par_libelle(ind, css_blocs, elements):
                # Un libellé « Villes à proximité » suivi d'une liste de liens : la valeur voisine n'est pas la ville
                # (même garde-fou que pour une source trouvée par sa classe).
                if _texte_a_lire(champ) and (motif := _liste_de_liens(src.el, premier, ind)):
                    refus_liens.append((src, motif))
                    continue
                note = _noter(champ, concept, src, FORCE_LIBELLE, False, origine, premier)
                if note is not None:
                    notes.append(note)
        if champ.nom == "surface" and not plusieurs:
            for origine, src in _sources_par_unite(css_blocs, premier):
                note = _noter(champ, concept, src, 0.2, False, origine, premier)
                if note is not None:
                    notes.append(note)
        if champ.nom == "note" or (concept and concept.nom == "note"):
            notes += _note_en_mots(champ, echantillon, css_blocs, retenues, ind)
        if fiche and champ.nom in _SANS_AMBIGUITE_DE_TITRE:
            titres = [_titre_de_page(b) for b in echantillon]
            for n in notes:
                n.accord = _accord_avec_le_titre(n.source.valeurs, titres)
        rejetees = (
            [n for n in notes if _identique_partout(n.source.valeurs)]
            if _regle_des_constantes(champ, fiche, echantillon)
            else []
        )
        du_site = [n for n in notes if noms_du_site and _nom_du_site_partout(n.source.valeurs, noms_du_site)]
        if du_site:
            notes = [n for n in notes if n not in du_site]
        if rejetees:
            ids = {id(n) for n in rejetees}
            notes = [n for n in notes if id(n) not in ids]
        choix = _choisir(champ, notes, fiche)
        if isinstance(choix, Vide) and not notes and champ.nom in ("prix", "loyer") and _sans_monnaie(premier):
            # Le prix n'est pas dans le HTML : aucun symbole monétaire ni devise dans le texte visible (relevé sur une
            # fiche de billetweb, 17/12 : aucun `€`, aucun `price`, aucun `offers` — la billetterie se charge par
            # script). Le dire, ne jamais l'inventer.
            choix = Vide(
                champ.nom,
                "aucun symbole monétaire (€, $, £…) ni devise dans le texte de la page : le prix n'est pas dans le "
                "HTML",
                choix.score,
            )
        if du_site and isinstance(choix, Vide):
            pire_du_site = max(du_site, key=lambda n: n.score)
            choix = Vide(
                champ.nom,
                f"{pire_du_site.source.css} lit « {pire_du_site.source.valeurs[0][:40]} », le nom du site, pas la "
                "valeur du champ",
                pire_du_site.score,
            )
        if rejetees and isinstance(choix, Vide):
            pire = max(rejetees, key=lambda n: n.score)
            choix = Vide(
                champ.nom,
                f"{pire.source.css} lit « {pire.source.valeurs[0][:40]} » sur chacune des {len(echantillon)} fiches : "
                "un intertitre ou un libellé, pas un champ de la fiche",
                pire.score,
            )
        if isinstance(choix, Vide) and refus_liens:
            source_refusee, motif = max(refus_liens, key=lambda r: len(r[0].remplies))
            choix = Vide(champ.nom, f"{source_refusee.css} {motif}", choix.score)
        resultat[champ.nom] = choix
        budget[0] += reserve
    return resultat


def _sans_monnaie(premier: Any) -> bool:
    """Vrai si le texte visible de la page ne porte aucun symbole monétaire ni devise (aucun €, $, £, EUR, USD…) : le
    prix n'est pas dans le HTML. Un script ou une feuille de style (jQuery, `Europe/Paris`) ne compte pas : le texte
    visible se lit comme `blocage._texte_visible` (ses balises `script` et `style` retirées)."""
    from .blocage import _texte_visible  # `blocage` importe `sentinelle`, qui n'importe pas ce module

    racine = premier.getroottree().getroot()
    return _MONNAIE.search(_texte_visible(Selector(root=racine).get() or "")) is None


def _texte_a_lire(champ: SpecChamp) -> bool:
    """Le champ est un texte (une ville, un titre, une marque…), pas un nombre, une date, une adresse ou une image."""
    return not (
        champ.nom in ("lien", "image", "prix", "loyer", "surface", "date")
        or champ.nom in _TYPES_NUMERIQUES
        or champ.type in ("entier", "nombre", "lien", "date", "image")
    )


def _liens_differents(el: Any) -> list[Any]:
    """Les liens de l'élément qui vont à des adresses différentes (un lien par adresse, fragment ignoré)."""
    vus: dict[str, Any] = {}
    for a in el.iter("a"):
        adresse = urldefrag((a.get("href") or "").strip())[0]
        if adresse and not adresse.lower().startswith(("javascript:", "mailto:", "tel:")):
            vus.setdefault(adresse, a)
    return list(vus.values())


def _liste_de_liens(el: Any, bloc: Any, ind: _Indices) -> str | None:
    """Le motif de rejet d'un élément dont le texte réunit **plusieurs liens vers des adresses différentes** (un menu,
    une liste de « villes à proximité », des rubriques) : ce n'est pas la valeur de l'élément mais une liste de liens.
    Sauf si chaque lien porte lui-même l'indice du champ (`itemprop="brand"` sur chacun : la page dit que c'est la
    valeur, et plusieurs marques en sont plusieurs). Rend None quand l'élément n'a pas plusieurs liens différents."""
    liens = _liens_differents(el)
    if len(liens) < 2:
        return None
    if all(any(j in ind.forts for v in (a.get("itemprop") or "").split() for j in jetons(v)) for a in liens):
        return None
    return f"contient {len(liens)} liens vers des adresses différentes : une liste de liens, pas la valeur du champ"


def _regle_des_constantes(champ: SpecChamp, fiche: bool, echantillon: list[Any]) -> bool:
    """Une valeur identique dans toutes les fiches de l'échantillon n'est pas un champ de l'élément (intertitre,
    libellé, nom du site) : vrai pour les champs d'identité d'une fiche lus sur `FICHES_MIN` fiches **différentes**
    au moins (la même page donnée trois fois ne prouve rien)."""
    if not (fiche and champ.nom in CHAMPS_SANS_CONSTANTE) or len(echantillon) < FICHES_MIN:
        return False
    return len({" ".join(" ".join(b.itertext()).split()) for b in echantillon}) >= FICHES_MIN


def _nom_du_site_partout(valeurs: list[str], noms: frozenset[str]) -> bool:
    """Toutes les valeurs lues (au moins une) sont le nom du site (comparé sans casse)."""
    pleines = [" ".join(v.split()).casefold() for v in valeurs if v and v.strip()]
    return bool(pleines) and all(v in noms for v in pleines)


def _identique_partout(valeurs: list[str]) -> bool:
    pleines = [" ".join(v.split()) for v in valeurs if v and v.strip()]
    return len(pleines) == len(valeurs) and len(set(pleines)) == 1


def _titre_de_page(corps: Any) -> str:
    """Ce que la page annonce comme titre (`<title>`, `og:title`), en minuscules et sans espaces en trop. Seul le
    `<title>` sous `<head>` est le titre de la page : un `<title>` d'icône SVG (`<svg><title>eye open</title>`,
    Viagogo, 18/12/2026) n'en est pas le titre."""
    racine = corps.getroottree().getroot()
    morceaux = [
        " ".join(t.itertext())
        for t in racine.iter("title")
        if t.getparent() is not None and t.getparent().tag == "head"
    ]
    morceaux += [m.get("content") or "" for m in racine.iter("meta") if m.get("property") == "og:title"]
    return " ".join(" ".join(morceaux).lower().split())


def _accord_avec_le_titre(valeurs: list[str], titres: list[str]) -> float:
    if not valeurs:
        return 0.0
    return sum(len(v) >= 3 and " ".join(v.lower().split()) in t for v, t in zip(valeurs, titres, strict=True)) / len(
        valeurs
    )


def _noter(
    champ: SpecChamp, concept: Concept | None, src: _Source, hint: float, contre: bool, origine: str, bloc: Any
) -> _Note | None:
    nom = champ.nom
    if nom in ("prix", "loyer"):
        return _noter_prix(champ, src, hint, contre, origine)
    if nom == "surface":
        return _noter_surface(champ, src, hint, contre, origine)
    if nom == "lien":
        # Le lien du bloc : autour du titre, ou le seul que le bloc porte (toutes ses ancres vont à la même adresse).
        titre_proche = (
            1.0 if any(a.tag in _BALISES_TITRE for a in [src.el, *src.el.iterancestors()] if a is not bloc) else 0.0
        )
        if not titre_proche and any(h.tag in _BALISES_TITRE for h in src.el.iter()):
            titre_proche = 1.0
        adresses = {a.get("href") for a in bloc.iter("a") if (a.get("href") or "")[:1] not in ("", "#")}
        if not titre_proche and (len(adresses) == 1 or hint >= 0.45):
            titre_proche = 0.8  # un peu moins sûr que le lien du titre
        return _noter_lien(champ, src, hint, contre, origine, titre_proche)
    if nom == "image":
        return _noter_image(champ, src, hint, contre, origine)
    if nom == "date":
        return _noter_date(champ, src, hint, contre, origine)
    if nom in _SANS_AMBIGUITE_DE_TITRE:
        notes = [
            _noter_titre(champ, src, hint, contre, origine, bloc),
            # Un attribut de suivi (`data-gtm-…`) n'est jamais le titre qu'on voit : il dit ce que le script d'analyse
            # note (`ClickPhoneCall`), pas ce que la page montre.
            None if _de_suivi(src.attribut) else _noter_texte(champ, src, hint, contre, origine, concept),
        ]
        return max((n for n in notes if n is not None), key=lambda n: n.score, default=None)
    if champ.type in ("entier", "nombre"):
        return _noter_nombre(champ, src, hint, contre, origine)
    return _noter_texte(champ, src, hint, contre, origine, concept)


def _choisir(champ: SpecChamp, notes: list[_Note], fiche: bool) -> Repere | Vide:
    if not notes:
        return Vide(champ.nom, "aucun élément de la page ne ressemble à ce champ (type, nom de classe, place)")
    # À score égal (au centième) : celui que le `<title>` de la page reprend (fiche), puis le plus profond (la valeur,
    # pas son conteneur), puis le premier du document.
    notes.sort(key=lambda n: (-round(n.score, 2), -n.accord, -len(list(n.source.el.iterancestors())), n.source.ordre))
    meilleure = notes[0]
    sel = meilleure.source
    if meilleure.score < SEUIL_CONFIANCE:
        cible = sel.css + (f" @{sel.attribut}" if sel.attribut else "")
        return Vide(
            champ.nom,
            f"meilleur candidat {cible} à {meilleure.score:.2f}, sous le seuil "
            f"{SEUIL_CONFIANCE:.2f} ({meilleure.raison or 'indice faible'})",
            meilleure.score,
        )
    if champ.nom in _TYPES_NUMERIQUES or champ.nom == "date" or champ.type in ("entier", "nombre"):
        for autre in notes[1:]:
            if autre.score < meilleure.score - ECART_AMBIGU:
                break
            if autre.source.css != sel.css and _nombres(autre, champ) != _nombres(meilleure, champ):
                return Vide(
                    champ.nom,
                    f"ambigu : {sel.css} et {autre.source.css} sont aussi probables l'un que l'autre "
                    f"({meilleure.score:.2f} et {autre.score:.2f}) avec des valeurs différentes",
                    meilleure.score,
                )
    exemples = tuple(v[:60] for v in sel.remplies[:3])
    bruts = dict(meilleure.repere)
    return Repere(
        champ.nom,
        sel.css,
        round(meilleure.score, 2),
        meilleure.raison or "indice du champ",
        attribut=sel.attribut,
        format=bruts.get("format", "texte"),
        decimale=bruts.get("decimale", "virgule"),
        motif=bruts.get("motif"),
        correspondance=bruts.get("correspondance"),
        tous=bool(bruts.get("tous")),
        lien=bool(bruts.get("lien")),
        exemples=exemples,
    )


def _autour_d_un_titre(el: Any, bloc: Any) -> bool:
    """Le lien enveloppe un titre (h1 à h4), ou est dans un titre : c'est le lien de l'élément (`_noter`, lien)."""
    if any(h.tag in _BALISES_TITRE for h in el.iter()):
        return True
    return any(a.tag in _BALISES_TITRE for a in el.iterancestors() if a is not bloc)


def _nombres(note: _Note, champ: SpecChamp) -> list[Any]:
    """Ce que le candidat lirait dans chaque bloc, converti comme la recette le fera : « 420 000 € » (texte visible) et
    « 420000 » (attribut de suivi) sont le même prix, pas deux candidats ambigus. Non numérique : les textes."""
    if champ.nom not in _TYPES_NUMERIQUES and champ.type not in ("entier", "nombre") and champ.nom != "date":
        return list(note.source.valeurs)
    repere = Repere(
        champ.nom,
        note.source.css,
        note.score,
        note.raison,
        attribut=note.source.attribut,
        format=note.repere.get("format", "texte"),
        decimale=note.repere.get("decimale", "virgule"),
        motif=note.repere.get("motif"),
    )
    return [convertir(v, repere, "") if v else None for v in note.source.valeurs]


def corps_de(racine: Any) -> Any:
    corps = racine.find(".//body")
    return corps if corps is not None else racine


def lignes_de_pages(
    pages: list[tuple[Any, str]],
    champs: list[SpecChamp],
    *,
    fiche: bool | None = None,
    noms_du_site: frozenset[str] = frozenset(),
) -> tuple[list[dict[str, Any]], dict[str, Repere | Vide], bool]:
    """Les lignes lues dans des pages `(racine, adresse)` : les repères sont trouvés sur la première page, dans ses
    blocs répétés (une ligne par bloc) ou, sans bloc, sur les pages elles-mêmes (une fiche, une ligne par page), puis
    appliqués à toutes.
    `fiche=True` : ce sont des fiches, une ligne par page. Rend (lignes, repères, fiche)."""
    if not pages:
        return [], {c.nom: Vide(c.nom, "aucune page lue") for c in champs}, bool(fiche)
    premiers, signature = ([], None) if fiche else blocs_pour_champs(pages[0][0], champs)
    fiche = not premiers
    modeles = [corps_de(r) for r, _ in pages] if fiche else premiers
    reperes = reperer(modeles, champs, fiche=fiche, noms_du_site=noms_du_site)
    lignes: list[dict[str, Any]] = []
    for racine, base in pages:
        blocs = [corps_de(racine)] if fiche else blocs_comme(racine, signature)
        lignes += [{nom: lire_bloc(b, repere, base) for nom, repere in reperes.items()} for b in blocs]
    return lignes, reperes, fiche


# ── La lecture d'un bloc ────────────────────────────────────────────────────────────────────────────


def convertir(valeur: str, repere: Repere, base: str) -> Any:
    """La valeur lue, rendue comme la recette la rendrait (lien absolu, motif, table, nombre) ; None si illisible."""
    valeur = " ".join(valeur.split())
    if not valeur:
        return None
    if repere.lien:
        valeur = urldefrag(urljoin(base, valeur))[0]
    if repere.motif:
        trouve = re.search(repere.motif, valeur)
        valeur = (trouve.group(1) or "").strip() if trouve else ""
        if not valeur:
            return None
    if repere.correspondance is not None:
        if valeur not in repere.correspondance:
            return None
        rendue = repere.correspondance[valeur]
        return rendue if repere.format == "texte" else _nombre_lu(str(rendue), repere.format, repere.decimale)
    if repere.format in ("entier", "nombre"):
        return _nombre_lu(valeur, repere.format, repere.decimale)
    return valeur


def lire_bloc(bloc: Any, repere: Repere | Vide | None, base: str) -> Any:
    """La valeur d'un champ dans un bloc, ou None (champ vide, introuvable ou illisible : jamais une valeur devinée)."""
    if repere is None or isinstance(repere, Vide):
        return None
    if repere.adresse_page:
        return base
    trouves = _trouver(bloc, repere.css)
    if repere.tous:
        valeurs = [v for t in trouves if (v := convertir(_valeur(t, repere.attribut), repere, base)) is not None]
        return valeurs or None
    return convertir(_valeur(trouves[0], repere.attribut), repere, base) if trouves else None
