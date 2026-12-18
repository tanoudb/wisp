"""Extraction « sans recette » : une page (ou un site) en entrée, des enregistrements structurés en sortie.

Aucune recette écrite à la main : le module découvre les blocs répétés d'une page, repère les champs de chaque
bloc, les nomme, puis les retrouve quand la page change (auto-réparation). Pas de LLM génératif : une FUSION de
signaux, chacun faillible, dont aucun ne décide seul.

Signaux (constat de départ : les embeddings de bge-m3 étiquettent bien les champs TYPÉS et les LIBELLÉS, mal les
VALEURS de texte court ; on ne les laisse donc jamais décider seuls) :
1. **Type** : regex (prix, surface, pièces, DPE, date, téléphone, référence, ville + code postal). Un type n'est
   retenu que s'il couvre l'essentiel de la cellule : « Studio de 30 m² à Nantes » n'est pas une surface.
2. **Constance de position** : un champ est une cellule présente au même chemin structurel dans la plupart des
   blocs ; les classes CSS ne sont jamais lues (elles mutent). Une cellule identique partout et qui ressemble à
   un libellé n'est pas une donnée.
3. **Libellé voisin** (`dt` précédent, préfixe « Réf. », titre de section) : lexique d'abord, embeddings pour les
   libellés que le lexique ne connaît pas (avec une marge minimale entre les deux meilleurs champs).
4. **Prior de balise et de forme** (titre = balise de titre ou lien, description = texte long) et centroïde
   d'embedding des valeurs, en appoint.

Règle du projet : confiance combinée trop faible, ou deux champs trop proches → champ VIDE et alerte, jamais une
valeur fausse en silence.

Réparation : le schéma induit garde, par champ, type, chemin, rang, balise, centroïde. Si l'application directe
échoue, la page est ré-induite et chaque champ est rapparié à une colonne nouvelle par ressemblance de signature.

Ce module est isolé : il ne touche ni moteur, ni Arena, ni détecteur.
"""

from __future__ import annotations

import math
import re
import unicodedata
from collections import Counter
from dataclasses import asdict, dataclass, field
from datetime import date
from difflib import SequenceMatcher
from statistics import fmean
from typing import Any, Protocol
from urllib.parse import urljoin, urlsplit

import httpx
from parsel import Selector

from . import perimetre
from .hotes import hotes_du_site
from .proxy_environnement import Proxys, montages_httpx
from .proxy_environnement import reglages as reglages_proxy
from .reglages import charger
from .robots import Robots
from .robots_lecteur import LecteurRobots

OLLAMA_URL = "http://localhost:11434/api/embed"
MODELE_EMBEDDING = "bge-m3"
AGENT = "wisp-sans-recette"

# ── Seuils (choisis, pas appris : le rapport donne ce qu'ils valent) ───────────────────────────────────────────
SUPPORT_MIN = 0.6  # un champ doit être présent à la même position dans 60 % des blocs au moins
COUVERTURE_TYPE_MIN = 0.6  # part des caractères alphanumériques qu'un type doit couvrir
N_MIN_CONSTANTE = (
    8  # une cellule constante n'est écartée qu'à partir de 8 enregistrements, ou si elle ressemble à un libellé
)
CONFIANCE_MIN = 0.55  # sous ce seuil : champ vide et alerte
MARGE_MIN = 0.12  # écart minimal entre les deux meilleurs champs candidats d'une colonne
COS_LIBELLE_MIN = 0.55  # embeddings : cosinus minimal d'un libellé avec son champ
MARGE_LIBELLE_MIN = 0.08  # embeddings : marge minimale entre les deux meilleurs champs
SEUIL_REPARATION = 0.55  # similarité minimale pour rapparier une colonne à un champ
MARGE_CENTROIDE_MIN = 0.04  # embeddings : marge minimale entre centroïdes pour séparer deux champs de même forme
SANTE_MIN = 0.9  # part des enregistrements où un champ doit se lire pour être jugé sain

EXCLUS = frozenset(
    {"script", "style", "noscript", "template", "nav", "header", "footer", "svg", "head", "iframe", "select", "option"}
)
TAGS_TITRE = frozenset({"h1", "h2", "h3", "h4", "h5", "h6"})
TAGS_LIBELLE = frozenset({"dt", "th", "label", "strong", "b", "h1", "h2", "h3", "h4", "h5", "h6", "legend"})


# ═══════════════════════════════════════════════════════════════════════════════════════════════════
# Ontologie du domaine (immobilier) : ce qu'on cherche, pas où c'est.
# ═══════════════════════════════════════════════════════════════════════════════════════════════════
@dataclass(frozen=True)
class ChampDomaine:
    libelles: tuple[str, ...]  # libellés connus (lexique)
    description: str  # phrase d'ancrage pour les embeddings
    exemples: tuple[str, ...] = ()  # valeurs typiques (centroïde de valeurs, appoint)


ONTOLOGIE: dict[str, ChampDomaine] = {
    "reference": ChampDomaine(("référence", "réf", "ref", "identifiant", "numéro d'annonce"), "référence de l'annonce"),
    "titre": ChampDomaine(("titre", "intitulé"), "titre de l'annonce"),
    "type_bien": ChampDomaine(
        ("type de bien", "type", "nature du bien"), "type de bien immobilier", ("Appartement", "Maison", "Studio")
    ),
    "ville": ChampDomaine(("ville", "commune", "localité"), "ville, commune", ("Paris", "Lyon", "Nantes")),
    "code_postal": ChampDomaine(("code postal", "cp"), "code postal"),
    "surface": ChampDomaine(("surface", "superficie", "surface habitable"), "surface en mètres carrés"),
    "pieces": ChampDomaine(("pièces", "nombre de pièces", "nb de pièces"), "nombre de pièces"),
    "prix": ChampDomaine(("prix", "tarif", "montant"), "prix en euros"),
    "dpe": ChampDomaine(("dpe", "classe dpe", "classe énergie", "étiquette énergie"), "classe énergie DPE"),
    "description": ChampDomaine(("description", "descriptif", "présentation"), "description du bien"),
    "date_publication": ChampDomaine(
        ("date de publication", "publiée le", "publié le", "mise en ligne", "date"), "date de publication de l'annonce"
    ),
    "nb_photos": ChampDomaine(("photos", "nombre de photos", "nb de photos"), "nombre de photos"),
    "agence": ChampDomaine(("agence", "vendeur", "annonceur"), "agence immobilière", ("Agence Dupont Immobilier",)),
    "telephone": ChampDomaine(("téléphone", "tél", "tel", "contact"), "numéro de téléphone"),
}
CHAMPS_TYPES = frozenset(
    {"prix", "surface", "pieces", "dpe", "date_publication", "telephone", "reference", "ville", "code_postal"}
)
ORDRE_CHAMPS = tuple(ONTOLOGIE)


# ═══════════════════════════════════════════════════════════════════════════════════════════════════
# Embeddings locaux (bge-m3 via Ollama). Absents : le module marche sans, avec moins de signaux.
# ═══════════════════════════════════════════════════════════════════════════════════════════════════
class Embeddeur(Protocol):
    def vecteurs(self, textes: list[str]) -> list[list[float]]: ...


def _normaliser_vecteur(v: list[float]) -> list[float]:
    n = math.sqrt(sum(x * x for x in v)) or 1.0
    return [x / n for x in v]


class EmbeddeurOllama:
    """bge-m3 par `http://localhost:11434/api/embed`, avec cache mémoire. Lève `OSError` si le serveur manque."""

    def __init__(self, url: str = OLLAMA_URL, modele: str = MODELE_EMBEDDING, delai_s: float = 60.0) -> None:
        self.url, self.modele, self.delai_s = url, modele, delai_s
        self._cache: dict[str, list[float]] = {}
        self.appels = 0

    def vecteurs(self, textes: list[str]) -> list[list[float]]:
        manquants = [t for t in dict.fromkeys(textes) if t not in self._cache]
        if manquants:
            try:
                r = httpx.post(
                    self.url, json={"model": self.modele, "input": [t[:300] for t in manquants]}, timeout=self.delai_s
                )
                r.raise_for_status()
                bruts = r.json()["embeddings"]
            except (httpx.HTTPError, KeyError, ValueError) as erreur:
                raise OSError(f"embeddings indisponibles : {erreur}") from erreur
            self.appels += 1
            for t, v in zip(manquants, bruts, strict=True):
                self._cache[t] = _normaliser_vecteur(v)
        return [self._cache[t] for t in textes]

    @classmethod
    def disponible(cls) -> bool:
        try:
            cls().vecteurs(["test"])
        except OSError:
            return False
        return True


def cosinus(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b, strict=True))


def centroide(vecteurs: list[list[float]]) -> list[float]:
    return _normaliser_vecteur([fmean(c) for c in zip(*vecteurs, strict=True)])


# ═══════════════════════════════════════════════════════════════════════════════════════════════════
# Signal 1 : le type d'une cellule.
# ═══════════════════════════════════════════════════════════════════════════════════════════════════
MOIS = [
    "janvier",
    "février",
    "mars",
    "avril",
    "mai",
    "juin",
    "juillet",
    "août",
    "septembre",
    "octobre",
    "novembre",
    "décembre",
]


def _ws(texte: str) -> str:
    return " ".join(texte.replace(" ", " ").replace(" ", " ").split())


def _sans_accents(texte: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", texte.lower()) if not unicodedata.combining(c))


def _norm(texte: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9]+", " ", _sans_accents(texte)).split())


@dataclass(frozen=True)
class Typage:
    kind: str
    valeur: Any


_RE_PRIX = re.compile(r"(?<![\d.,])(\d{1,3}(?:[ .]\d{3})+|\d+)(?:,\d{1,2})?\s*(?:€|eur(?:os?)?\b)", re.I)
_RE_SURFACE = re.compile(r"(?<![\d.,])(\d+(?:[.,]\d+)?)\s*m\s?(?:²|2)(?!\d)", re.I)
_RE_PIECES = re.compile(r"(?<![\d.,])(\d+)\s*pi[èe]ces?\b|\b[TF](\d)\b", re.I)
_RE_DPE = re.compile(r"\bDPE\s*:?\s*([A-G])\b")
_RE_TEL = re.compile(r"(?<!\d)(?:\+33\s?|0)[1-9](?:[\s.\-]?\d{2}){4}(?!\d)")
# Un mois nommé, français ou anglais, abrégé ou non (« mai », « May », « déc. », « December ») : une date de
# billetterie s'écrit aussi en anglais, avec le jour de semaine devant (« Sat, 12 Jun 2027 »), une heure après le
# point médian (« • 19:00 ») et une plage de deux dates (« 05 May 2027 - 09 May 2027 », « 18 Dec - 28 Dec »).
# Un mois nommé seul (« 3 chambres », « mai 2027 ») n'est pas une date : le jour est toujours demandé.
_MOIS_ANGLAIS = [
    "january",
    "february",
    "march",
    "april",
    "may",
    "june",
    "july",
    "august",
    "september",
    "october",
    "november",
    "december",
]
_ABREGES_DES_MOIS = (
    ("janv", "jan"),
    ("févr", "fev", "feb"),
    ("mars", "mar"),
    ("avr", "apr"),
    ("mai", "may"),
    ("juin", "jun"),
    ("juil", "jul"),
    ("août", "aug"),
    ("sept", "sep"),
    ("oct",),
    ("nov",),
    ("déc", "dec"),
)
_MOIS_NOMS: dict[str, int] = {}
for _numero, _mois in enumerate(MOIS, 1):
    _MOIS_NOMS[_sans_accents(_mois)] = _numero
    _MOIS_NOMS[_sans_accents(_MOIS_ANGLAIS[_numero - 1])] = _numero
    for _abrege in _ABREGES_DES_MOIS[_numero - 1]:
        _MOIS_NOMS[_sans_accents(_abrege)] = _numero
_MOIS_MOT = (
    r"(?:janvier|january|janv|jan"
    r"|f[ée]vrier|f[ée]vr|f[ée]v|february|feb"
    r"|mars|march|mar|avril|avr|april|apr|mai|may"
    r"|juin|june|jun|juillet|juil|july|jul"
    r"|ao[uû]t|august|aug|septembre|sept|sep|september"
    r"|octobre|oct|october|novembre|nov|november|d[ée]cembre|december|d[ée]c|dec)\.?"
)
_JOURS_DE_SEMAINE = (
    "lundi",
    "mardi",
    "mercredi",
    "jeudi",
    "vendredi",
    "samedi",
    "dimanche",
    "monday",
    "tuesday",
    "wednesday",
    "thursday",
    "friday",
    "saturday",
    "sunday",
    "lun",
    "mar",
    "mer",
    "jeu",
    "ven",
    "sam",
    "dim",
    "mon",
    "tue",
    "tues",
    "wed",
    "thu",
    "thur",
    "thurs",
    "fri",
    "sat",
    "sun",
)
_JOUR_DE_SEMAINE_MOT = r"(?:(?:" + "|".join(sorted(_JOURS_DE_SEMAINE, key=len, reverse=True)) + r")\.?,?\s+)?"
_DATE_NOMMEE = (
    r"(?:(?<!\d)\d{1,2}(?:er|st|nd|rd|th)?\s+" + _MOIS_MOT + r"(?:\s+\d{4}(?!\d))?"
    r"|" + _MOIS_MOT + r"\s+\d{1,2}(?!\d)(?:st|nd|rd|th)?,?(?:\s+\d{4}(?!\d))?)"
)
# Une date nommée, seule ou en plage (le début est gardé), jour de semaine devant et heure après `•`/`·` en plus.
_RE_DATE_NOMMEE = re.compile(
    r"(?P<debut>" + _JOUR_DE_SEMAINE_MOT + _DATE_NOMMEE + r")"
    r"(?:\s*[-–—]\s*" + _JOUR_DE_SEMAINE_MOT + _DATE_NOMMEE + r")?"
    r"(?:\s*[•·]\s*\d{1,2}\s*[:h]\s*\d{2})?",
    re.I,
)
# Une date nommée éventuellement précédée de son jour de semaine, sans plage ni heure : la lecture du début.
_RE_DATE_NOMMEE_SEULE = re.compile(
    r"^\s*" + _JOUR_DE_SEMAINE_MOT + r"(?:"
    r"(?P<jour>\d{1,2})(?:er|st|nd|rd|th)?\s+(?P<mois>" + _MOIS_MOT + r")(?:\s+(?P<annee>\d{4}))?"
    r"|(?P<mois_avant>" + _MOIS_MOT + r")\s+(?P<jour_avant>\d{1,2})(?:st|nd|rd|th)?,?(?:\s+(?P<annee_avant>\d{4}))?"
    r")\s*$",
    re.I,
)
_RE_DATE_ISO = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
_RE_DATE_SLASH = re.compile(r"\b(\d{1,2})/(\d{1,2})/(\d{4})\b")
_RE_REF = re.compile(r"\b[A-Z]{1,6}[-_]\d{3,}\b")
_RE_VILLE_CP = re.compile(r"^(?P<ville>[^\d()]{2,}?)\s*\((?P<cp>\d{5})\)$")
_RE_PREFIXE = re.compile(r"^\s*[^\W\d_][\w .'’/]{0,24}?\s*:\s*(?=\S)")


def _entier_ou_flottant(s: str) -> int | float:
    f = float(s.replace(",", "."))
    return int(f) if f == int(f) else f


def _date_iso(jour: int, mois: int, annee: int) -> str | None:
    try:
        return date(annee, mois, jour).isoformat()
    except ValueError:
        return None


def typer(texte: str) -> list[Typage]:
    """Types portés par une cellule ; vide si aucun type ne couvre assez de la cellule."""
    t = _ws(texte)
    if not t:
        return []
    t = _RE_PREFIXE.sub("", t, count=1)
    m = _RE_VILLE_CP.match(t)
    if m:
        return [Typage("ville", m["ville"].strip()), Typage("code_postal", m["cp"])]
    trouves: list[tuple[int, int, Typage]] = []

    def ajouter(motif: re.Pattern[str], fabrique: Any) -> None:
        for m in motif.finditer(t):
            valeur = fabrique(m)
            if valeur is not None:
                trouves.append((m.start(), m.end(), valeur))

    ajouter(_RE_TEL, lambda m: Typage("telephone", _ws(m[0])))
    for m in _RE_DATE_NOMMEE.finditer(t):
        typage = _typage_date_nommee(m["debut"])
        if typage is not None:
            trouves.append((m.start(), m.end(), typage))
    ajouter(_RE_DATE_ISO, lambda m: _typage_date(int(m[3]), int(m[2]), int(m[1])))
    ajouter(_RE_DATE_SLASH, lambda m: _typage_date(int(m[1]), int(m[2]), int(m[3])))
    ajouter(_RE_PRIX, lambda m: Typage("prix", int(re.sub(r"\D", "", m[1]))))
    ajouter(_RE_SURFACE, lambda m: Typage("surface", _entier_ou_flottant(m[1])))
    ajouter(_RE_PIECES, lambda m: Typage("pieces", int(m[1] or m[2])))
    ajouter(_RE_DPE, lambda m: Typage("dpe", m[1]))
    ajouter(_RE_REF, lambda m: Typage("reference", m[0]))
    # Chevauchements : la première trouvée (priorité ci-dessus) garde sa place.
    retenus: list[tuple[int, int, Typage]] = []
    for debut, fin, typage in trouves:
        if all(fin <= d or debut >= f for d, f, _ in retenus):
            retenus.append((debut, fin, typage))
    alnum_total = sum(c.isalnum() for c in t)
    alnum_couvert = sum(c.isalnum() for d, f, _ in retenus for c in t[d:f])
    if not retenus or not alnum_total or alnum_couvert / alnum_total < COUVERTURE_TYPE_MIN:
        return []
    retenus.sort(key=lambda r: r[0])
    return [typage for _, _, typage in retenus]


def _typage_date(jour: int, mois: int, annee: int) -> Typage | None:
    iso = _date_iso(jour, mois, annee)
    return Typage("date_publication", iso) if iso else None


def _mois_nomme(brut: str) -> int:
    """Numéro du mois (1 à 12) d'un mois nommé en français ou en anglais, abrégé ou non."""
    return _MOIS_NOMS[_sans_accents(brut).strip(". ")]


def _typage_date_nommee(debut: str) -> Typage | None:
    """Typage d'une date nommée (début d'une plage, sans son heure), ou None si elle n'est pas une date.

    Décision sur la plage (`05 May 2027 - 09 May 2027`, `18 Dec - 28 Dec`) : la date gardée est **le début**,
    la première date écrite dans la cellule (la fin n'est pas gardée). Décision sur l'année absente (`18 Dec`) :
    aucune année n'est devinée ; la valeur est `--MM-JJ`, date ISO 8601 sans année (« --12-18 »), dont le jour et le
    mois sont vérifiés (le 29 février reste permis, le 31 avril est refusé). L'heure après `•` n'entre pas dans la
    date. Une année donnée à la fin de la plage ne remplit jamais le début (`19 Dec - 16 Mar 2027` : `--12-19`).
    """
    m = _RE_DATE_NOMMEE_SEULE.match(debut)
    if not m:
        return None
    if m["jour"] is not None:
        jour, mois, annee = int(m["jour"]), _mois_nomme(m["mois"]), m["annee"]
    else:
        jour, mois, annee = int(m["jour_avant"]), _mois_nomme(m["mois_avant"]), m["annee_avant"]
    if annee is not None:
        return _typage_date(jour, mois, int(annee))
    try:
        date(2000, mois, jour)  # 2000 est bissextile : le 29 février sans année reste possible
    except ValueError:
        return None
    return Typage("date_publication", f"--{mois:02d}-{jour:02d}")


def valeur_pour_champ(champ: str, texte: str) -> Any:
    """Valeur normalisée d'un texte donné pour un champ connu (route « libellé » : « 3 » sous « Pièces »)."""
    t = _ws(texte)
    if not t:
        return None
    for typage in typer(t):
        if typage.kind == champ:
            return typage.valeur
    if champ in {"pieces", "nb_photos"}:
        return int(t) if re.fullmatch(r"\d{1,3}", t) else None
    if champ == "prix":
        return int(re.sub(r"\D", "", t)) if re.fullmatch(r"\d[\d .]*", t) else None
    if champ == "surface":
        return _entier_ou_flottant(t) if re.fullmatch(r"\d+(?:[.,]\d+)?", t) else None
    if champ == "dpe":
        return t.upper() if re.fullmatch(r"[A-Ga-g]", t) else None
    if champ == "code_postal":
        return t if re.fullmatch(r"\d{5}", t) else None
    if champ == "telephone" or champ == "date_publication":
        return None
    return t


# ═══════════════════════════════════════════════════════════════════════════════════════════════════
# Cellules : texte direct et attributs utiles d'un bloc, avec chemin structurel (jamais de classe).
# ═══════════════════════════════════════════════════════════════════════════════════════════════════
@dataclass
class Cellule:
    chemin: str  # « div[2]/h2[1]/a[1] » relatif au bloc ; « …@href » pour un attribut
    tag: str
    texte: str
    titre: bool  # l'élément ou un ancêtre (dans le bloc) est une balise de titre
    lien: bool  # dans un `a[href]`
    href: str | None
    contexte: list[tuple[str, float]] = field(default_factory=list)  # (libellé voisin, poids)


def _elements(el: Any) -> list[Any]:
    return [c for c in el if isinstance(c.tag, str)]


def _masque(el: Any) -> bool:
    style = (el.get("style") or "").replace(" ", "").lower()
    return (
        el.tag in EXCLUS
        or el.get("aria-hidden") == "true"
        or el.get("hidden") is not None
        or "display:none" in style
        or "visibility:hidden" in style
    )


def _texte_direct(el: Any) -> str:
    morceaux = [el.text or ""] + [c.tail or "" for c in el if isinstance(c.tag, str) or c.tag is None]
    return _ws(" ".join(morceaux))


def _libelle_court(texte: str, poids: float) -> tuple[str, float] | None:
    t = _ws(texte).strip(" :.-–—")
    return (t, poids) if t and len(t.split()) <= 5 and len(t) <= 40 and any(c.isalpha() for c in t) else None


def _contexte(el: Any, titre_courant: str) -> list[tuple[str, float]]:
    """Libellés voisins d'un élément, du plus proche au plus lointain."""
    sortie: list[tuple[str, float]] = []
    courant = el
    for _ in range(3):
        parent = courant.getparent()
        precedent = courant.getprevious()
        while precedent is not None and not isinstance(precedent.tag, str):
            precedent = precedent.getprevious()
        if precedent is not None and precedent.tag in TAGS_LIBELLE:
            lib = _libelle_court(" ".join(precedent.itertext()), 1.0)
            if lib:
                sortie.append(lib)
                break
        entre = (
            parent.text if precedent is None and parent is not None else precedent.tail if precedent is not None else ""
        ) or ""
        lib = _libelle_court(entre, 1.0)
        if lib and len(lib[0]) >= 2:
            sortie.append(lib)
            break
        if parent is None or len(_elements(parent)) > 1:
            break
        courant = parent
    if titre_courant:
        lib = _libelle_court(titre_courant, 0.7)
        if lib:
            sortie.append(lib)
    return sortie


def cellules(racine: Any) -> list[Cellule]:
    """Cellules d'un bloc (ou d'une page) dans l'ordre du document."""
    sortie: list[Cellule] = []
    etat = {"titre": ""}

    def visiter(el: Any, chemin: str, titre: bool, lien: bool, href: str | None) -> None:
        if _masque(el):
            return
        titre = titre or el.tag in TAGS_TITRE
        if el.tag == "a" and el.get("href"):
            lien, href = True, el.get("href")
        texte = _texte_direct(el)
        if texte:
            ctx = [] if el.tag in TAGS_TITRE else _contexte(el, etat["titre"])
            sortie.append(Cellule(chemin, el.tag, texte, titre, lien, href, ctx))
        if el.tag in TAGS_TITRE:
            etat["titre"] = _ws(" ".join(el.itertext()))
        for nom, valeur in el.attrib.items():
            if nom == "href" or nom.startswith("data-"):
                brut = urlsplit(valeur).path.rstrip("/").rsplit("/", 1)[-1] if nom == "href" else valeur
                if typer(brut) and not any(c.chemin == f"{chemin}@{nom}" for c in sortie):
                    sortie.append(Cellule(f"{chemin}@{nom}", el.tag, _ws(brut), titre, lien, href, []))
        compteurs: Counter[str] = Counter()
        for enfant in _elements(el):
            compteurs[enfant.tag] += 1
            visiter(enfant, f"{chemin}/{enfant.tag}[{compteurs[enfant.tag]}]".lstrip("/"), titre, lien, href)

    visiter(racine, "", False, False, None)
    return sortie


# ═══════════════════════════════════════════════════════════════════════════════════════════════════
# Découverte des blocs répétés.
# ═══════════════════════════════════════════════════════════════════════════════════════════════════
def _signature(el: Any, profondeur: int = 2) -> Any:
    if profondeur == 0:
        return el.tag
    return (el.tag, tuple(_signature(c, profondeur - 1) for c in _elements(el) if c.tag not in EXCLUS))


def _groupes(enfants: list[Any]) -> list[list[Any]]:
    par_signature: dict[Any, list[Any]] = {}
    for e in enfants:
        par_signature.setdefault(_signature(e), []).append(e)
    par_tag: dict[str, list[Any]] = {}
    for e in enfants:
        par_tag.setdefault(e.tag, []).append(e)
    groupes = list(par_signature.values())
    # Signatures fragmentées (champ optionnel présent dans une partie des blocs) : on regroupe par balise.
    for g in par_tag.values():
        if max((len(s) for s in par_signature.values() if s[0].tag == g[0].tag), default=0) < 0.6 * len(g):
            groupes.append(g)
    return groupes


def trouver_blocs(racine: Any, minimum: int = 3) -> list[Any]:
    """Le groupe de frères de même forme qui porte le plus de contenu (nombre × cellules moyennes)."""
    meilleur: list[Any] = []
    meilleur_score = 0.0
    for parent in racine.iter():
        if not isinstance(parent.tag, str) or any(a.tag in EXCLUS for a in [parent, *parent.iterancestors()]):
            continue
        enfants = [e for e in _elements(parent) if not _masque(e)]
        if len(enfants) < minimum:
            continue
        for groupe in _groupes(enfants):
            if len(groupe) < minimum:
                continue
            moyenne = fmean(len(cellules(g)) for g in groupe[:5])
            score = len(groupe) * moyenne
            if moyenne >= 2 and score > meilleur_score:
                meilleur, meilleur_score = groupe, score
    return meilleur


def _liens_du_bloc(el: Any, chemin: str = "", vus: dict[str, str] | None = None) -> dict[str, str]:
    vus = {} if vus is None else vus
    if el.tag == "a" and el.get("href"):
        vus[chemin] = el.get("href")
    compteurs: Counter[str] = Counter()
    for enfant in _elements(el):
        compteurs[enfant.tag] += 1
        _liens_du_bloc(enfant, f"{chemin}/{enfant.tag}[{compteurs[enfant.tag]}]", vus)
    return vus


def liens_des_blocs(blocs: list[Any], base: str) -> list[str]:
    """Lien propre à chaque bloc (adresse unique par bloc, même chemin relatif) : la fiche de l'enregistrement."""
    vus = [_liens_du_bloc(b) for b in blocs]
    for chemin in dict.fromkeys(c for v in vus for c in v):
        hrefs = [v.get(chemin) for v in vus]
        if all(hrefs) and len(set(hrefs)) == len(hrefs):
            return [urljoin(base, h) for h in hrefs if h]
    return []


def lien_page_suivante(racine: Any, base: str) -> str | None:
    for a in racine.iter("a"):
        href = a.get("href")
        if not href:
            continue
        texte = _norm(" ".join(a.itertext()))
        if "next" in (a.get("rel") or "").split() or texte in {"suivant", "suivante", "next", "page suivante"}:
            return urljoin(base, href)
        if _FLECHE_SUIVANTE.fullmatch("".join(a.itertext()).strip()):
            return urljoin(base, href)
    return None


# Une flèche seule vers l'avant (« > », « › », « » », « → ») : le lien « page suivante » de nombreux sites. Une flèche
# vers l'arrière (« < ») n'en est jamais un.
_FLECHE_SUIVANTE = re.compile(r"[>›»→⟩]{1,2}")


# ═══════════════════════════════════════════════════════════════════════════════════════════════════
# Colonnes et schéma.
# ═══════════════════════════════════════════════════════════════════════════════════════════════════
@dataclass
class Colonne:
    """Une colonne candidate : une cellule typée ou de texte, à la même position dans les blocs."""

    chemin: str
    kind: str  # type reconnu, ou « texte »
    tag: str
    titre: bool
    lien: bool
    valeurs: list[Any]  # par enregistrement (None si absente)
    support: float
    part_type: float  # parmi les cellules de ce chemin, part qui porte ce type
    libelle: tuple[str, float] | None
    ordre: float  # rang moyen dans l'enregistrement, normalisé [0,1] parmi les colonnes gardées
    longueur: float
    cardinalite: float
    centroide: list[float] | None = None


@dataclass
class ChampSchema:
    champ: str
    chemin: str
    kind: str
    tag: str
    titre: bool
    lien: bool
    ordre: float
    longueur: float
    confiance: float
    support: float
    libelle: str | None
    centroide: list[float] | None
    signaux: dict[str, float]
    classe: str = ""  # forme des valeurs : entier, lettre, cp, texte_court, texte_long, type


@dataclass
class Schema:
    champs: dict[str, ChampSchema] = field(default_factory=dict)
    alertes: list[str] = field(default_factory=list)
    statiques: list[str] = field(default_factory=list)  # textes constants appris (libellés, titres de section)

    def vers_dict(self) -> dict[str, Any]:
        d = asdict(self)
        for c in d["champs"].values():
            c.pop("centroide", None)
        return d


@dataclass
class Resultat:
    enregistrements: list[dict[str, Any]]
    schema: Schema
    alertes: list[str]
    statuts: dict[str, str] = field(default_factory=dict)  # champ → direct | relocalise | vide


def _similitude_chemin(a: str, b: str) -> float:
    return SequenceMatcher(None, a, b).ratio()


def _classe_texte(t: str) -> str:
    t = t.strip()
    if re.fullmatch(r"\d{1,3}", t):
        return "entier"
    if re.fullmatch(r"[A-Ga-g]", t):
        return "lettre"
    if re.fullmatch(r"\d{5}", t):
        return "cp"
    return "texte_court" if len(t) <= 40 else "texte_long"


def _classe_colonne(col: Colonne) -> str:
    if col.kind != "texte":
        return "type"
    classes = Counter(_classe_texte(str(v)) for v in col.valeurs if v is not None)
    return classes.most_common(1)[0][0] if classes else "texte_court"


def _meme_forme(attendue: str, observee: str) -> bool:
    if attendue in {"entier", "lettre", "cp"} or observee in {"entier", "lettre", "cp"}:
        return attendue == observee
    return True


def groupes_ambigus(schema: Schema) -> set[str]:
    """Champs de texte brut qui partagent leur forme de valeur avec un autre champ : seule l'étiquette les sépare."""
    par_classe: dict[str, list[str]] = {}
    for champ, cs in schema.champs.items():
        if cs.kind == "texte" and "libelle" in cs.signaux and cs.classe in {"entier", "texte_court"}:
            par_classe.setdefault(cs.classe, []).append(champ)
    return {c for champs in par_classe.values() if len(champs) >= 2 for c in champs}


class Extracteur:
    """Induit un schéma, l'applique, le répare. Les drapeaux servent aux ablations de la mesure."""

    def __init__(
        self,
        embeddeur: Embeddeur | None = None,
        *,
        lexique: bool = True,
        embeddings_libelles: bool = True,
        embeddings_valeurs: bool = True,
        position: bool = True,
        protos_libelles: bool = True,
    ) -> None:
        self.emb = embeddeur
        self.lexique = lexique
        self.embeddings_libelles = embeddings_libelles and embeddeur is not None
        self.embeddings_valeurs = embeddings_valeurs and embeddeur is not None
        self.position = position
        self.protos_libelles = protos_libelles  # False : prototypes bâtis sur la seule description du champ
        self._protos: dict[str, list[float]] | None = None
        self._protos_valeurs: dict[str, list[float]] = {}
        self._cache_libelles: dict[str, tuple[str | None, float]] = {}
        self.derniers_statiques: list[str] = []

    # ── Libellé → champ ──────────────────────────────────────────────────────────────────────────
    def _prototypes(self) -> dict[str, list[float]]:
        if self._protos is None:
            assert self.emb is not None
            self._protos = {}
            for champ, d in ONTOLOGIE.items():
                phrases = [d.description, *(d.libelles if self.protos_libelles else ())]
                self._protos[champ] = centroide(self.emb.vecteurs(phrases))
            for champ, d in ONTOLOGIE.items():
                if d.exemples:
                    self._protos_valeurs[champ] = centroide(self.emb.vecteurs([", ".join(d.exemples), *d.exemples]))
        return self._protos

    def libelle_vers_champ(self, libelle: str) -> tuple[str | None, float, str]:
        """(champ, score [0,1], source). Lexique d'abord ; embeddings si le lexique ne connaît pas le libellé."""
        ln = _norm(libelle)
        if not ln:
            return None, 0.0, "aucune"
        if self.lexique:
            meilleurs: dict[str, float] = {}
            jetons = set(ln.split())
            for champ, d in ONTOLOGIE.items():
                for lib in d.libelles:
                    nl = _norm(lib)
                    if nl == ln:
                        meilleurs[champ] = max(meilleurs.get(champ, 0), 1.0)
                    elif set(nl.split()) <= jetons and len(nl) >= 3:
                        meilleurs[champ] = max(meilleurs.get(champ, 0), 0.9)
            if meilleurs:
                classes = sorted(meilleurs.items(), key=lambda kv: -kv[1])
                if len(classes) == 1 or classes[0][1] > classes[1][1]:
                    return classes[0][0], classes[0][1], "lexique"
                return None, 0.0, "ambigu"
        if self.embeddings_libelles:
            if ln not in self._cache_libelles:
                protos = self._prototypes()
                v = self.emb.vecteurs([libelle])[0]  # type: ignore[union-attr]
                cos = sorted(((cosinus(v, p), c) for c, p in protos.items()), reverse=True)
                (c1, n1), (c2, _) = cos[0], cos[1]
                if c1 >= COS_LIBELLE_MIN and c1 - c2 >= MARGE_LIBELLE_MIN:
                    self._cache_libelles[ln] = (n1, min(1.0, 0.6 + (c1 - COS_LIBELLE_MIN) * 2 + (c1 - c2)))
                else:
                    self._cache_libelles[ln] = (None, 0.0)
            champ, score = self._cache_libelles[ln]
            if champ:
                return champ, min(score, 0.85), "embedding"
        return None, 0.0, "aucune"

    # ── Colonnes brutes ──────────────────────────────────────────────────────────────────────────
    def colonnes(self, enregistrements: list[list[Cellule]], statiques: frozenset[str] = frozenset()) -> list[Colonne]:
        n = len(enregistrements)
        self.derniers_statiques = []
        total_chemin: Counter[str] = Counter()
        entrees: dict[tuple[str, str], dict[str, Any]] = {}
        for r, cells in enumerate(enregistrements):
            for rang, c in enumerate(cells):
                typages = typer(c.texte)
                if not c.chemin.count("@"):
                    total_chemin[c.chemin] += 1
                for kind, valeur in [(t.kind, t.valeur) for t in typages] or [("texte", c.texte)]:
                    if "@" in c.chemin and kind == "texte":
                        continue
                    e = entrees.setdefault(
                        (c.chemin, kind),
                        {"cellule": c, "valeurs": [None] * n, "textes": [None] * n, "rangs": [], "contextes": []},
                    )
                    if e["valeurs"][r] is None:
                        e["valeurs"][r] = valeur
                        e["textes"][r] = c.texte
                        e["rangs"].append(rang)
                        e["contextes"].extend(c.contexte)
        brutes: list[Colonne] = []
        for (chemin, kind), e in entrees.items():
            presents = [v for v in e["valeurs"] if v is not None]
            support = len(presents) / n
            tot = total_chemin[chemin] if "@" not in chemin else len(presents)
            part_type = len(presents) / tot if tot else 0.0
            if support < SUPPORT_MIN or (kind != "texte" and part_type < SUPPORT_MIN):
                continue
            textes = [t for t in e["textes"] if t]
            libelles = Counter(e["contextes"])
            libelle = (
                libelles.most_common(1)[0][0]
                if libelles and libelles.most_common(1)[0][1] >= 0.6 * len(presents)
                else None
            )
            cell: Cellule = e["cellule"]
            constante = kind == "texte" and len(set(textes)) == 1 and len(textes) >= 2
            if kind == "texte" and textes and all(t in statiques for t in textes):
                continue  # texte déjà connu comme constant (libellé, titre de section) : pas une donnée
            if constante and (
                n >= N_MIN_CONSTANTE or cell.tag in TAGS_LIBELLE or textes[0].rstrip().endswith((":", "."))
            ):
                self.derniers_statiques.append(textes[0])
                continue
            brutes.append(
                Colonne(
                    chemin,
                    kind,
                    cell.tag,
                    cell.titre,
                    cell.lien,
                    e["valeurs"],
                    support,
                    part_type,
                    libelle,
                    fmean(e["rangs"]),
                    fmean(len(t) for t in textes) if textes else 0.0,
                    len(set(textes)) / len(textes) if textes else 0.0,
                )
            )
        brutes.sort(key=lambda c: c.ordre)
        for i, c in enumerate(brutes):
            c.ordre = i / max(1, len(brutes) - 1)
        if self.embeddings_valeurs or self.embeddings_libelles:
            for c in brutes:
                if c.kind == "texte" and self.emb is not None:
                    exemples = list(dict.fromkeys(str(v) for v in c.valeurs if v is not None))[:8]
                    c.centroide = centroide(self.emb.vecteurs(exemples)) if exemples else None
        return brutes

    # ── Nommage ──────────────────────────────────────────────────────────────────────────────────
    def _proposer(self, col: Colonne) -> dict[str, tuple[float, dict[str, float]]]:
        """Champs candidats d'une colonne avec score fusionné et détail des signaux."""
        propositions: dict[str, tuple[float, dict[str, float]]] = {}
        lib_champ, lib_score, lib_source = (None, 0.0, "aucune")
        if col.libelle:
            lib_champ, lib_score, lib_source = self.libelle_vers_champ(col.libelle[0])
            lib_score *= col.libelle[1]
        if col.kind != "texte":
            champ = col.kind
            sig = {"type": col.part_type, "position": col.support if self.position else 1.0}
            score = col.part_type * (min(1.0, col.support / 0.9) if self.position else 1.0)
            if lib_champ is not None:
                if lib_champ == champ:
                    sig["libelle"] = lib_score
                    score = min(1.0, score + 0.05)
                else:
                    sig["conflit_libelle"] = lib_score
                    score *= 0.5
            propositions[champ] = (min(1.0, score), sig)
            return propositions
        if lib_champ is not None and lib_score >= 0.6:
            sig = {"libelle": lib_score, "position": col.support if self.position else 1.0}
            propositions[lib_champ] = (lib_score * (min(1.0, col.support / 0.9) if self.position else 1.0), sig)
        # Prior de forme (aucun libellé exploitable) : titre et description seulement ; le reste exige un libellé.
        titre = (
            0.45 * col.titre
            + 0.2 * col.lien
            + 0.1 * (col.cardinalite > 0.8)
            + 0.1 * (8 <= col.longueur <= 90)
            + 0.1 * (col.ordre <= 0.15 if self.position else 0)
        )
        description = (
            0.6 * (col.longueur >= 80) + 0.2 * (col.cardinalite > 0.8) + 0.2 * (col.tag in {"p", "div", "span"})
        )
        for champ, s in (("titre", titre), ("description", description)):
            if s > 0 and champ not in propositions:
                propositions[champ] = (s, {"forme": s})
        # Appoint : centroïde de valeurs contre les valeurs types (jamais décisif seul : plafonné à 0,4).
        if self.embeddings_valeurs and col.centroide is not None:
            self._prototypes()
            for champ, proto in self._protos_valeurs.items():
                cos = cosinus(col.centroide, proto)
                bonus = 0.4 * max(0.0, min(1.0, (cos - 0.45) / 0.25))
                if bonus > 0:
                    base, sig = propositions.get(champ, (0.0, {}))
                    propositions[champ] = (min(1.0, base + bonus), {**sig, "embedding_valeurs": bonus})
        return propositions

    def nommer(self, colonnes: list[Colonne]) -> Schema:
        schema = Schema()
        candidates: dict[str, list[tuple[float, Colonne, dict[str, float]]]] = {}
        for col in colonnes:
            propositions = self._proposer(col)
            if not propositions:
                schema.alertes.append(f"colonne {col.chemin} ({col.kind}) sans champ candidat")
                continue
            classes = sorted(propositions.items(), key=lambda kv: -kv[1][0])
            (champ, (score, sig)) = classes[0]
            marge = score - classes[1][1][0] if len(classes) > 1 else 1.0
            if score < CONFIANCE_MIN:
                schema.alertes.append(
                    f"colonne {col.chemin} : confiance {score:.2f} < {CONFIANCE_MIN} ({champ}), champ laissé vide"
                )
                continue
            if marge < MARGE_MIN:
                schema.alertes.append(
                    f"colonne {col.chemin} : {champ} contre {classes[1][0]} trop proches ({marge:.2f}), vide"
                )
                continue
            candidates.setdefault(champ, []).append((score, col, sig))
        for champ, liste in candidates.items():
            liste.sort(key=lambda t: -t[0])
            score, col, sig = liste[0]
            for autre_score, autre, _ in liste[1:]:
                accord = _accord(col, autre)
                if accord is not None and accord < 0.95:
                    schema.alertes.append(
                        f"{champ} : {col.chemin} et {autre.chemin} se contredisent (accord {accord:.2f})"
                    )
                    score *= 0.6
                elif abs(autre_score - score) < 1e-9 and accord is None:
                    schema.alertes.append(f"{champ} : {col.chemin} et {autre.chemin} à égalité, premier retenu")
            if score < CONFIANCE_MIN:
                schema.alertes.append(f"{champ} : confiance {score:.2f} après contradiction, champ laissé vide")
                continue
            schema.champs[champ] = ChampSchema(
                champ,
                col.chemin,
                col.kind,
                col.tag,
                col.titre,
                col.lien,
                col.ordre,
                col.longueur,
                round(score, 3),
                col.support,
                col.libelle[0] if col.libelle else None,
                col.centroide,
                sig,
                _classe_colonne(col),
            )
        return schema

    def induire(self, enregistrements: list[list[Cellule]]) -> Schema:
        colonnes = self.colonnes(enregistrements)
        schema = self.nommer(colonnes)
        schema.statiques = sorted(set(self.derniers_statiques))
        return schema

    # ── Application ──────────────────────────────────────────────────────────────────────────────
    @staticmethod
    def _index(cells: list[Cellule]) -> dict[tuple[str, str], tuple[Any, Cellule]]:
        index: dict[tuple[str, str], tuple[Any, Cellule]] = {}
        for c in cells:
            typages = typer(c.texte)
            for t in typages:
                index.setdefault((c.chemin, t.kind), (t.valeur, c))
            if not typages:
                index.setdefault((c.chemin, "texte"), (c.texte, c))
        return index

    def _lire(self, schema: Schema, cells: list[Cellule]) -> dict[str, tuple[Any, Cellule | None]]:
        index = self._index(cells)
        lu: dict[str, tuple[Any, Cellule | None]] = {}
        for champ in ORDRE_CHAMPS:
            cs = schema.champs.get(champ)
            if cs is None:
                continue
            brut, cellule = index.get((cs.chemin, cs.kind), (None, None))
            lu[champ] = (valeur_pour_champ(champ, brut) if cs.kind == "texte" and brut is not None else brut, cellule)
        return lu

    def appliquer(self, schema: Schema, enregistrements: list[list[Cellule]]) -> list[dict[str, Any]]:
        return [{c: v for c, (v, _) in self._lire(schema, cells).items()} for cells in enregistrements]

    # ── Vérification d'identité : un champ lu au bon endroit est-il encore le bon champ ? ──────────
    def _libelle_verifie(self, cs: ChampSchema, cellule: Cellule | None) -> bool | None:
        """Vrai : le libellé voisin confirme le champ. Faux : il le contredit. None : plus de libellé, rien à dire."""
        if cellule is None or cs.libelle is None:
            return None
        proches = [lib for lib, poids in cellule.contexte if poids >= 1.0]
        if proches:
            champ, _, _ = self.libelle_vers_champ(proches[0])
            return _norm(proches[0]) == _norm(cs.libelle) or champ == cs.champ
        titres = [lib for lib, poids in cellule.contexte if poids < 1.0]
        return True if titres and _norm(titres[0]) == _norm(cs.libelle) else None

    def _plus_proche(self, schema: Schema, groupe: set[str], vecteur: list[float], champ: str) -> bool:
        """Embeddings : la valeur est-elle plus proche du centroïde de `champ` que de celui des autres du groupe ?"""
        autres = [
            cosinus(vecteur, c.centroide)
            for n, c in schema.champs.items()
            if n in groupe and n != champ and c.centroide is not None and c.classe == schema.champs[champ].classe
        ]
        propre = schema.champs[champ].centroide
        if propre is None or not autres:
            return False
        return cosinus(vecteur, propre) - max(autres) >= MARGE_CENTROIDE_MIN

    def sante(self, schema: Schema, enregistrements: list[list[Cellule]]) -> dict[str, float]:
        """Part des enregistrements où chaque champ se lit ET reste vérifié (type, longueur, libellé, centroïde).

        Un champ de texte brut dont la forme est partagée avec un autre champ (pièces / photos, type / ville /
        agence) ne passe que si son libellé le confirme ou si son centroïde d'embedding le sépare nettement.
        """
        ambigus = groupes_ambigus(schema)
        lectures = [self._lire(schema, cells) for cells in enregistrements]
        sante: dict[str, float] = {}
        for champ, cs in schema.champs.items():
            sains = 0
            for lecture in lectures:
                v, cellule = lecture[champ]
                if v is None:
                    continue
                if cs.kind == "texte":
                    if not _meme_forme(cs.classe, _classe_texte(str(v))):
                        continue
                    if cs.longueur and not (0.3 * cs.longueur <= len(str(v)) <= 3.0 * max(cs.longueur, 10)):
                        continue
                    verifie = self._libelle_verifie(cs, cellule)
                    if verifie is False:
                        continue
                    if verifie is None and champ in ambigus:
                        if cs.classe != "texte_court" or self.emb is None:
                            continue
                        if not self._plus_proche(schema, ambigus, self.emb.vecteurs([str(v)])[0], champ):
                            continue
                    elif cs.centroide is not None and self.emb is not None and champ not in ambigus:
                        if cosinus(self.emb.vecteurs([str(v)])[0], cs.centroide) < 0.4:
                            continue
                sains += 1
            sante[champ] = sains / len(lectures) if lectures else 0.0
        return sante

    # ── Réparation ───────────────────────────────────────────────────────────────────────────────
    def _similarite(self, ancien: ChampSchema, nouveau: Colonne) -> float:
        if ancien.kind != nouveau.kind:
            return 0.0
        chemin = _similitude_chemin(ancien.chemin, nouveau.chemin) if self.position else 0.5
        rang = 1.0 - abs(ancien.ordre - nouveau.ordre) if self.position else 0.5
        titre = 1.0 if ancien.titre == nouveau.titre else 0.0
        lien = 1.0 if ancien.lien == nouveau.lien else 0.0
        if ancien.kind != "texte":
            return 0.45 + 0.2 * chemin + 0.15 * rang + 0.1 * titre + 0.1 * lien
        lib = 0.0
        if nouveau.libelle:
            champ, score, _ = self.libelle_vers_champ(nouveau.libelle[0])
            lib = score if champ == ancien.champ else 0.0
        emb = 0.0
        if ancien.centroide is not None and nouveau.centroide is not None:
            emb = max(0.0, min(1.0, (cosinus(ancien.centroide, nouveau.centroide) - 0.4) / 0.4))
        lg = 1.0 - min(1.0, abs(ancien.longueur - nouveau.longueur) / max(ancien.longueur, nouveau.longueur, 1.0))
        return 0.10 + 0.25 * lib + 0.15 * chemin + 0.15 * rang + 0.15 * titre + 0.10 * lien + 0.15 * emb + 0.05 * lg

    def _relocalisation_verifiee(self, schema: Schema, ambigus: set[str], champ: str, col: Colonne) -> bool:
        """Une colonne candidate pour un champ de forme partagée : libellé confirmé, ou centroïde qui la sépare."""
        if col.libelle:
            lib, _, _ = self.libelle_vers_champ(col.libelle[0])
            if lib == champ or _norm(col.libelle[0]) == _norm(schema.champs[champ].libelle or "\0"):
                return True
            if lib is not None:
                return False
        if col.centroide is None or schema.champs[champ].classe != "texte_court":
            return False
        return self._plus_proche(schema, ambigus, col.centroide, champ)

    def reparer(self, schema: Schema, html: str) -> Resultat:
        """Applique le schéma à une page qui a pu changer ; relocalise les champs devenus illisibles."""
        racine = Selector(text=html).root
        blocs = trouver_blocs(racine)
        enregistrements = [cellules(b) for b in blocs]
        if not enregistrements:
            return Resultat([], schema, ["aucun bloc répété trouvé"], {c: "vide" for c in schema.champs})
        return self.reparer_enregistrements(schema, enregistrements)

    def reparer_enregistrements(self, schema: Schema, enregistrements: list[list[Cellule]]) -> Resultat:
        sante = self.sante(schema, enregistrements)
        statuts = {champ: "direct" if s >= SANTE_MIN else "a_reparer" for champ, s in sante.items()}
        alertes: list[str] = []
        ambigus = groupes_ambigus(schema)
        nouveau = Schema(dict(schema.champs), list(schema.alertes), list(schema.statiques))
        if any(v == "a_reparer" for v in statuts.values()):
            colonnes = self.colonnes(enregistrements, frozenset(schema.statiques))
            utilisees = {schema.champs[c].chemin for c, v in statuts.items() if v == "direct"}
            paires = sorted(
                (
                    (self._similarite(schema.champs[champ], col), champ, i)
                    for champ, v in statuts.items()
                    if v == "a_reparer"
                    for i, col in enumerate(colonnes)
                    if col.chemin not in utilisees
                ),
                reverse=True,
            )
            pris_champs: set[str] = set()
            pris_cols: set[int] = set()
            for score, champ, i in paires:
                if champ in pris_champs or i in pris_cols or score < SEUIL_REPARATION:
                    continue
                rivaux = [s for s, c, j in paires if c == champ and j != i and j not in pris_cols]
                if rivaux and score - max(rivaux) < 0.04 and colonnes[i].kind == "texte":
                    alertes.append(
                        f"{champ} : relocalisation ambiguë ({score:.2f} contre {max(rivaux):.2f}), champ laissé vide"
                    )
                    pris_champs.add(champ)
                    continue
                col, ancien = colonnes[i], schema.champs[champ]
                if champ in ambigus and not self._relocalisation_verifiee(schema, ambigus, champ, col):
                    alertes.append(
                        f"{champ} : identité non vérifiable (même forme qu'un autre champ), champ laissé vide"
                    )
                    pris_champs.add(champ)
                    continue
                nouveau.champs[champ] = ChampSchema(
                    champ,
                    col.chemin,
                    col.kind,
                    col.tag,
                    col.titre,
                    col.lien,
                    col.ordre,
                    col.longueur,
                    round(score, 3),
                    col.support,
                    col.libelle[0] if col.libelle else ancien.libelle,
                    col.centroide or ancien.centroide,
                    {"reparation": score},
                    ancien.classe,
                )
                statuts[champ] = "relocalise"
                pris_champs.add(champ)
                pris_cols.add(i)
            for champ, v in list(statuts.items()):
                if v == "a_reparer":
                    statuts[champ] = "vide"
                    nouveau.champs.pop(champ, None)
                    alertes.append(f"{champ} : introuvable après réparation, champ laissé vide")
        lignes = self.appliquer(nouveau, enregistrements)
        return Resultat(lignes, nouveau, alertes, statuts)

    # ── Chaînes complètes ────────────────────────────────────────────────────────────────────────
    def extraire_liste(self, html: str) -> Resultat:
        """Une page de liste : blocs répétés → champs → enregistrements."""
        racine = Selector(text=html).root
        blocs = trouver_blocs(racine)
        if not blocs:
            return Resultat([], Schema(), ["aucun bloc répété trouvé"])
        records = [cellules(b) for b in blocs]
        schema = self.induire(records)
        return Resultat(
            self.appliquer(schema, records), schema, list(schema.alertes), {c: "direct" for c in schema.champs}
        )

    def induire_pages(self, pages: list[str]) -> Schema:
        """Schéma d'une page de détail, appris sur plusieurs pages du même gabarit (constance de position)."""
        return self.induire([cellules(_corps(h)) for h in pages])

    def appliquer_pages(self, schema: Schema, pages: list[str]) -> list[dict[str, Any]]:
        return self.appliquer(schema, [cellules(_corps(h)) for h in pages])


def _corps(html: str) -> Any:
    sel = Selector(text=html)
    corps = sel.xpath("//body")
    return corps[0].root if corps else sel.root


def _accord(a: Colonne, b: Colonne) -> float | None:
    paires = [(x, y) for x, y in zip(a.valeurs, b.valeurs, strict=True) if x is not None and y is not None]
    return sum(x == y for x, y in paires) / len(paires) if len(paires) >= 2 else None


# ═══════════════════════════════════════════════════════════════════════════════════════════════════
# Récupération : périmètre et robots.txt respectés, jamais de site tiers sans autorisation explicite.
# ═══════════════════════════════════════════════════════════════════════════════════════════════════
class Recuperateur:
    """Le client HTTP de la voie sans recette : périmètre et robots.txt vérifiés avant chaque page.

    Sa sortie passe par le proxy de l'environnement (`proxy_environnement` : `WISP_PROXY`, `HTTP(S)_PROXY` dans les
    deux casses, `NO_PROXY` pour ce qui reste direct), et le client ne lit **jamais** l'environnement pour son
    compte (`trust_env=False`) : la même règle que le transport rapide du cran `http`.
    """

    def __init__(
        self,
        hotes: tuple[str, ...] = ("127.0.0.1", "localhost"),
        agent: str = AGENT,
        lecteur_robots: LecteurRobots | None = None,
        proxys: Proxys | None = None,
    ) -> None:
        self.hotes, self.agent = hotes, agent
        self._proxys = reglages_proxy() if proxys is None else proxys
        self._http = httpx.Client(
            timeout=30.0,
            follow_redirects=False,
            headers={"User-Agent": agent},
            trust_env=False,  # seule `proxy_environnement` décide de la sortie
            mounts=montages_httpx(self._proxys, verify=True, limits=httpx.Limits()),
        )
        self._robots: dict[str, Robots] = {}
        self._lecteur = lecteur_robots or LecteurRobots(
            hotes,
            charger().hotes_autorises,
            agent=agent,
        )
        self.pages_lues = 0

    def fermer(self) -> None:
        self._http.close()

    def _robots_de(self, url: str) -> Robots:
        """robots.txt de l'origine : lu par le lecteur à part (le seul chemin), cache disque compris."""
        p = urlsplit(url)
        origine = f"{p.scheme}://{p.netloc}"
        if origine not in self._robots:
            self._robots[origine] = self._lecteur.lire(origine).robots(self.agent)
        return self._robots[origine]

    def lire(self, url: str) -> str:
        perimetre.verifier_url(url, self.hotes)
        p = urlsplit(url)
        if not self._robots_de(url).permis(p.path + (f"?{p.query}" if p.query else "")):
            raise PermissionError(f"robots.txt interdit {url}")
        r = self._http.get(url)
        self.pages_lues += 1
        if r.is_redirect:
            raise PermissionError(f"redirection non suivie : {r.headers.get('location')}")
        r.raise_for_status()
        return r.text


def extraire_site(
    url: str,
    extracteur: Extracteur,
    recuperateur: Recuperateur,
    *,
    pages_liste_max: int = 3,
    apprentissage: int = 6,
    suivre_fiches: bool = True,
) -> dict[str, Any]:
    """URL de liste → enregistrements de cartes, puis (option) fiches lues avec un schéma appris sur quelques-unes."""
    cartes: list[dict[str, Any]] = []
    liens: list[str] = []
    schema_liste: Schema | None = None
    html_liste: str | None = None  # la première page de liste, gardée pour la voie LLM (aucune requête de plus)
    adresse: str | None = url
    for _ in range(pages_liste_max):
        if not adresse:
            break
        html = recuperateur.lire(adresse)
        html_liste = html if html_liste is None else html_liste
        racine = Selector(text=html).root
        blocs = trouver_blocs(racine)
        if not blocs:
            break
        records = [cellules(b) for b in blocs]
        if schema_liste is None:
            schema_liste = extracteur.induire(records)
        cartes += extracteur.appliquer(schema_liste, records)
        liens += liens_des_blocs(blocs, adresse)
        adresse = lien_page_suivante(racine, adresse)
    resultat: dict[str, Any] = {
        "cartes": cartes,
        "liens": liens,
        "schema_liste": schema_liste,
        "html_liste": html_liste,
    }
    if suivre_fiches and liens:
        pages = [recuperateur.lire(lien) for lien in liens]
        pas = max(1, len(pages) // apprentissage)
        echantillon = pages[::pas][:apprentissage]
        schema_fiche = extracteur.induire_pages(echantillon)
        resultat["schema_fiche"] = schema_fiche
        resultat["fiches"] = extracteur.appliquer_pages(schema_fiche, pages)
        resultat["pages_fiches"] = pages
    return resultat


CONFIANCE_LISTE_MIN = 0.7  # confiance moyenne des champs gardés, sous laquelle on propose la voie LLM
CHAMPS_LISTE_MIN = 2  # moins de champs reconnus : l'extraction n'a presque rien compris


def confiance_faible(schema: Schema | None, enregistrements: int) -> str | None:
    """Pourquoi l'induction d'une liste n'est pas assez sûre (voie LLM à proposer), ou `None` si elle l'est."""
    if schema is None or not enregistrements:
        return "aucun bloc répété trouvé"
    if len(schema.champs) < CHAMPS_LISTE_MIN:
        return f"{len(schema.champs)} champ reconnu (il en faut au moins {CHAMPS_LISTE_MIN})"
    # Sans prix ni lien vers la fiche, une liste d'annonces n'est pas exploitable : deux champs de détail (surface,
    # pièces) ne suffisent pas.
    if "prix" not in schema.champs:
        return "aucun prix reconnu : une annonce sans prix n'est pas exploitable"
    if not any(c.lien for c in schema.champs.values()):
        return "aucun lien vers la fiche reconnu : l'annonce ne peut pas être suivie"
    moyenne = fmean(c.confiance for c in schema.champs.values())
    if moyenne < CONFIANCE_LISTE_MIN:
        return f"confiance moyenne des champs {moyenne:.2f} < {CONFIANCE_LISTE_MIN}"
    return None


AIDE = (
    "usage : python -m wisp.sans_recette <url de liste> [--liste-seule] [--hote HÔTE]... "
    "[--llm [--point URL] [--modele NOM]]\n"
    "  Les hôtes autorisés sont ceux de l'adresse (son hôte sans www. et ses sous-domaines) ;\n"
    "  --hote en ajoute un autre (un CDN de fiches, par exemple). robots.txt\n"
    "  et le périmètre WISP_HOTES_AUTORISES s'appliquent toujours."
)


def hotes_de_la_ligne(args: list[str]) -> tuple[str, ...]:
    """Les hôtes que la ligne de commande autorise : ceux du site de l'adresse (`hotes_du_site`), plus chaque `--hote`.
    Rien d'autre : jamais un site tiers sans qu'il soit écrit."""
    hotes = list(hotes_du_site(args[0]))
    for i, a in enumerate(args):
        if a == "--hote" and i + 1 < len(args):
            hotes.append(args[i + 1])
    return tuple(dict.fromkeys(hotes))


def _valeur_option(args: list[str], nom: str, defaut: str) -> str:
    return args[args.index(nom) + 1] if nom in args and args.index(nom) + 1 < len(args) else defaut


def principal(argv: list[str] | None = None) -> int:
    """`python -m wisp.sans_recette <url> [--liste-seule] [--llm [--point URL] [--modele NOM]]`.

    Liste + fiches d'un site local, en JSON. Quand la confiance est faible (`confiance_faible`), le message dit de
    relancer avec `--llm` : un modèle local écrit alors un brouillon de recette (un appel, `recette_llm.py`) qui
    prend la place de la sortie JSON. Jamais de modèle sans `--llm`.
    """
    import json
    import sys

    args = sys.argv[1:] if argv is None else argv
    if args and args[0] in ("--help", "-h"):
        print(AIDE)
        return 0
    if not args or args[0].startswith("-") or ("--hote" in args and args[-1] == "--hote"):
        print(AIDE, file=sys.stderr)
        return 2
    client = None
    if "--llm" in args:
        from .recette_llm import MODELE_DEFAUT, POINT_DEFAUT, ClientOpenAI, PointRefuse

        try:  # refuse tout autre serveur que la machine, avant la moindre requête
            client = ClientOpenAI(
                _valeur_option(args, "--point", POINT_DEFAUT), _valeur_option(args, "--modele", MODELE_DEFAUT)
            )
        except PointRefuse as erreur:
            print(f"Refus : {erreur}", file=sys.stderr)
            return 2
    try:
        emb: Embeddeur | None = EmbeddeurOllama()
        emb.vecteurs(["test"])
    except OSError:
        emb = None
    recup = Recuperateur(hotes_de_la_ligne(args))
    try:
        r = extraire_site(args[0], Extracteur(emb), recup, suivre_fiches="--liste-seule" not in args)
    finally:
        recup.fermer()
    motif = confiance_faible(r["schema_liste"], len(r["cartes"]))
    if motif and client is None:
        print(
            f"Confiance faible ({motif}). La voie LLM peut écrire une recette : relancer avec --llm (modèle local, "
            "un appel) ou `wisp recette proposer <url>`.",
            file=sys.stderr,
        )
    elif motif and client is not None:
        from .recette_llm import ErreurLLM, RecetteLLMEchec, proposer

        print(f"Confiance faible ({motif}) : voie LLM (modèle local, un appel).", file=sys.stderr)
        fiche = r.get("pages_fiches")  # déjà lues : aucune requête de plus
        try:
            brouillon = proposer(
                args[0],
                r["html_liste"] or "",
                fiche[0] if fiche else None,
                client=client,
                url_fiche=r["liens"][0] if fiche else None,
            )
        except (RecetteLLMEchec, ErreurLLM) as erreur:
            print(f"Aucun brouillon : {erreur}", file=sys.stderr)
            return 1
        print(brouillon.texte, end="")
        return 0
    sortie = {
        "cartes": r["cartes"],
        "fiches": r.get("fiches", []),
        "alertes_liste": r["schema_liste"].alertes if r["schema_liste"] else [],
    }
    print(json.dumps(sortie, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(principal())
