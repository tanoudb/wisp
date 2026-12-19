"""L'auto-réparation (étape 6 de la conception, § 4) : une recette qui casse se répare seule.

Quatre gestes, dans l'ordre :
1. **Mémoriser** (`memoriser`, `actualiser`) : à chaque récolte réussie, une *signature* par champ est gardée à côté de
   la recette (`signatures.json`) : la forme de ses valeurs, sa place dans le bloc, la balise et le texte voisin, ou la
   clé JSON et sa position, quelques valeurs vues, sa complétude. Aucune valeur n'est devinée plus tard sans elle.
2. **Détecter** (`detecter`) : à partir du contrôle de qualité de la récolte, un champ dont la complétude s'effondre
   (plus de 20 points), des valeurs qui n'ont plus la forme attendue, un volume qui chute (de moitié) : la recette
   est cassée. Un défi, un refus ou une limite n'est pas une casse (la sentinelle et l'escalade répondent).
3. **Réparer** (`reparer`) : chaque champ cassé est relocalisé dans la page nouvelle par sa signature (le candidat qui
   lui ressemble le plus, noté de 0 à 1 ; accepté à 0,75 ou plus, et seulement s'il n'a pas de rival aussi probable) ;
   le bloc, le lien « page suivante », les liens des fiches et les motifs d'adresse sont revus de même. Si la page de
   départ ne se lit plus, ou si trop de champs restent introuvables, l'essai du plan est refait (`refaire`) : la méthode
   suivante peut prendre la place. La recette réparée est **relue sur l'échantillon** : un champ dont la complétude
   n'est pas revenue à 90 % de la référence est retiré, jamais deviné ; l'écran le dit.
4. **Garder la trace** (`ecrire_version`) : l'ancienne recette est gardée (`recette.vN.yaml`), la nouvelle est écrite
   avec sa raison, `reparations.json` ajoute une entrée.

Les seuils sont ceux du document de conception ; ils sont écrits ici avant toute mesure et ne se règlent pas après.
Ce module ne fait aucune requête de lui-même : les lectures sont celles que l'appelant donne (`lire`, `rendu`).
"""

from __future__ import annotations

import difflib
import json
import re
from collections import Counter, defaultdict
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import urldefrag, urljoin

import yaml
from parsel import Selector

from .entetes import relever, source_de
from .fabrique import (
    Fabrication,
    Infabricable,
    _blocs_du_selecteur,
    _chemins_de_listes,
    _lignes_deux_niveaux,
    _regle_page_suivante,
    _selecteur_du_bloc,
    motif_d_adresses,
)
from .json_embarque import evaluer, lire_bloc, sous_elements
from .liste_fiches import adresses_de_fiches, blocs_et_lien, motif_de_fiches
from .parcours import Reponse
from .plan import _json_de, _meme_hote, _racine
from .qualite import SpecChamp
from .recettes import RecetteInvalide, ReleveEntete, extraire, lire_texte
from .reperage import (
    _DATE,
    _budget_de,
    _classes,
    _lire_source,
    _selecteur_unique,
    _sources_utiles,
    _texte,
    _valeur,
    blocs_repetes,
    corps_de,
)
from .sans_recette import EXCLUS, _masque, lien_page_suivante
from .sitemap import Lecture, lire_sitemap

SEUIL_ACCEPTE = 0.75  # relocalisation acceptée sans demander (conception § 4)
SEUIL_A_VERIFIER = 0.50  # entre les deux : valeurs mises de côté et alerte ; dessous : champ non retrouvé
CHUTE_COMPLETUDE = 0.20  # un champ qui perd plus de 20 points de complétude est cassé
CHUTE_VOLUME = 0.50  # moins de la moitié des lignes de la référence : le volume a chuté
RETOUR_MINIMAL = 0.90  # après réparation, la complétude doit être revenue à 90 % de la référence
CONFORMITE_MINIMALE = 0.70  # part des valeurs qui gardent la forme de la référence
ECART_AMBIGU = 0.05  # deux candidats aux valeurs différentes à moins de cet écart : ambigu, champ non lu
PAGES_ECHANTILLON = 3
VALEURS_GARDEES = 60
EXEMPLES_GARDES = 12
FICHIER_SIGNATURES = "signatures.json"
FICHIER_JOURNAL = "reparations.json"

# Le poids de chaque indice dans le score d'un candidat. Un indice absent (pas de libellé, classes toutes changées) ne
# compte ni pour ni contre : le score est la moyenne pondérée des indices disponibles.
POIDS = {
    "forme": 0.50,
    "place": 0.12,
    "balise": 0.06,
    "parent": 0.03,
    "source": 0.05,
    "libelle": 0.10,
    "classes": 0.10,
    "valeurs": 0.15,
}


class Irreparable(Exception):
    """La recette n'a pas pu être réparée : la raison est dite, l'ancienne recette reste telle quelle."""


class SansCasse(Exception):
    """La recette relit l'échantillon comme avant : la chute vient du site (moins d'annonces), pas de la recette."""


class _Illisible(Exception):
    """La page de départ ne se lit plus comme avant : c'est la méthode qu'il faut refaire, pas un champ."""


# ── La forme d'une valeur ───────────────────────────────────────────────────────────────────────────


def forme(valeur: Any) -> str:
    """Le moule d'une valeur : chiffres `9`, majuscules `A`, minuscules `a`, les répétitions réduites
    (« 125 000 € » → « 9 9 € », « Maison 3 » → « Aa 9 »). Une adresse et un long texte ont chacun leur moule."""
    texte = " ".join(str(valeur).split())
    if not texte:
        return "vide"
    if re.fullmatch(r"(?:https?://|/)\S+", texte):
        return "adresse"
    if len(texte) > 60:
        return "texte-long"
    moule = re.sub(r"[A-ZÀ-ÖØ-Þ]", "A", texte)
    moule = re.sub(r"[a-zà-öø-ÿ]", "a", moule)
    moule = re.sub(r"\d", "9", moule)
    return re.sub(r"(.)\1+", r"\1", moule)


def genre(valeur: Any) -> str:
    """La famille d'une valeur : adresse, montant, nombre, date, mot, mixte (lettres et chiffres), phrase, long."""
    if isinstance(valeur, bool):
        return "booleen"
    if isinstance(valeur, (int, float)):
        return "nombre"
    texte = " ".join(str(valeur).split())
    if not texte:
        return "vide"
    if re.fullmatch(r"(?:https?://|/)\S+", texte):
        return "adresse"
    if len(texte) > 60:
        return "texte-long"
    if re.search(r"\d", texte) and re.search(r"[€$£¥]", texte):
        return "montant"
    if re.fullmatch(r"[\d\s.,  ]+", texte):
        return "nombre"
    if _DATE.match(texte):
        return "date"
    if re.search(r"\d", texte):
        return "mixte"
    return "mot" if len(texte.split()) == 1 else "phrase"


def _profil(valeurs: list[Any], fonction: Callable[[Any], str]) -> dict[str, float]:
    pleines = [v for v in valeurs if v not in (None, "", [])]
    if not pleines:
        return {}
    compte = Counter(fonction(v) for v in pleines)
    return {k: round(n / len(pleines), 3) for k, n in compte.most_common()}


def _chevauchement(a: Mapping[str, float], b: Mapping[str, float]) -> float:
    return sum(min(p, b.get(k, 0.0)) for k, p in a.items())


def _ressemblance_des_valeurs(
    sig_formes: Mapping[str, float], sig_genres: Mapping[str, float], valeurs: list[Any]
) -> float:
    return 0.5 * _chevauchement(sig_formes, _profil(valeurs, forme)) + 0.5 * _chevauchement(
        sig_genres, _profil(valeurs, genre)
    )


# ── La signature ────────────────────────────────────────────────────────────────────────────────────


@dataclass
class SignatureChamp:
    """Ce qu'on retient d'un champ lu avec succès : de quoi le reconnaître dans une page qui a changé."""

    champ: str
    source: str  # « html » ou « json »
    type_page: str
    regle: int  # rang de la règle d'enregistrement dans le type de page
    emplacement: str  # le sélecteur CSS ou le chemin JSON de la recette
    attribut: str | None = None
    formes: dict[str, float] = field(default_factory=dict)  # moules des valeurs brutes lues dans la source
    genres: dict[str, float] = field(default_factory=dict)
    exemples: list[str] = field(default_factory=list)
    balise: str | None = None
    parent: str | None = None
    classes: list[str] = field(default_factory=list)
    libelle: str = ""
    rang: float | None = None  # place dans le bloc (HTML), ou de la clé dans l'objet (JSON), de 0 à 1
    type_json: str | None = None
    tous: bool = False
    completude: float = 1.0  # part des lignes où le champ est rempli, à la dernière récolte réussie
    formes_sortie: dict[str, float] = field(default_factory=dict)  # moules des valeurs écrites par la récolte
    genres_sortie: dict[str, float] = field(default_factory=dict)


@dataclass
class Signatures:
    collection: str
    methode: str
    volume: int = 0  # lignes de la dernière récolte réussie
    cle: list[str] = field(default_factory=list)
    champs: dict[str, SignatureChamp] = field(default_factory=dict)
    version: int = 1

    def en_dict(self) -> dict[str, Any]:
        return {
            "version": self.version,
            "collection": self.collection,
            "methode": self.methode,
            "volume": self.volume,
            "cle": self.cle,
            "champs": {nom: vars(c) for nom, c in self.champs.items()},
        }

    @classmethod
    def depuis_dict(cls, brut: Mapping[str, Any]) -> Signatures:
        champs = {nom: SignatureChamp(**c) for nom, c in brut.get("champs", {}).items()}
        return cls(
            brut["collection"],
            brut.get("methode", ""),
            int(brut.get("volume", 0)),
            list(brut.get("cle", [])),
            champs,
            int(brut.get("version", 1)),
        )


def ecrire(dossier: Path, signatures: Signatures) -> Path:
    chemin = Path(dossier) / FICHIER_SIGNATURES
    chemin.write_text(json.dumps(signatures.en_dict(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return chemin


def lire(dossier: Path) -> Signatures | None:
    """Les signatures gardées à côté de la recette, ou None (absentes, ou illisibles : jamais une exception)."""
    chemin = Path(dossier) / FICHIER_SIGNATURES
    try:
        return Signatures.depuis_dict(json.loads(chemin.read_text(encoding="utf-8")))
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _detail(brut: Any) -> dict[str, Any]:
    return dict(brut) if isinstance(brut, dict) else {"css": brut}


def _elements_du_bloc(bloc: Any, fiche: bool) -> list[Any]:
    return [
        e
        for e in bloc.iter()
        if isinstance(e.tag, str)
        and e is not bloc
        and e.tag not in EXCLUS
        and not _masque(e)
        and not (fiche and any(a.tag in ("nav", "footer") for a in e.iterancestors()))
    ]


def _libelle(el: Any) -> str:
    """Le texte qui précède l'élément (« Ville : » avant un `<span>`, ou le `<th>` d'à côté), en minuscules."""
    precedent = el.getprevious()
    parent = el.getparent()
    avant = (precedent.tail if precedent is not None else (parent.text if parent is not None else "")) or ""
    texte = " ".join(avant.split()).strip(" :").lower()
    if not texte and precedent is not None and precedent.tag in ("th", "dt", "label", "strong", "b", "dd"):
        texte = _texte(precedent).strip(" :").lower()
    return texte[:30]


def _structure(el: Any, bloc: Any, elements: list[Any]) -> dict[str, Any]:
    parent = el.getparent()
    return {
        "balise": el.tag,
        "parent": parent.tag if parent is not None and parent is not bloc else "(bloc)",
        "classes": _classes(el)[:6],
        "libelle": _libelle(el),
        "rang": round(elements.index(el) / max(1, len(elements) - 1), 3) if el in elements else None,
    }


def _blocs_de_page(corps: str, regle: Mapping[str, Any]) -> tuple[list[Any], bool]:
    """Les blocs d'une page HTML pour une règle : ceux que son sélecteur `similaires` désigne (sinon les blocs répétés
    de la page), ou la page seule (une fiche)."""
    page = Selector(text=corps)
    racine = page.root
    if not hasattr(racine, "iter"):
        return [], False
    if regle.get("similaires"):
        try:
            propres = [t.root for t in page.css(regle["similaires"])]
        except Exception:  # noqa: BLE001 — un sélecteur que cssselect refuse
            propres = []
        return propres or blocs_repetes(racine), False
    return [corps_de(racine)], True


def _elements_json(page: Mapping[str, Any], regle: Mapping[str, Any], corps: str) -> list[dict[str, Any]] | None:
    """Les objets d'un bloc JSON de la page (API ou JSON embarqué), ou None si le bloc n'y est plus."""
    if page.get("reponse") == "json":
        try:
            valeur = json.loads(corps)
        except ValueError:
            return None
    else:
        lecture = lire_bloc(corps, regle["json"]["bloc"])
        if not lecture.trouve:
            return None
        valeur = lecture.valeur
    chemin = regle["json"].get("elements")
    trouves = evaluer(valeur, chemin) if chemin else [valeur]
    if regle["json"].get("dans"):  # un enregistrement par sous-élément (variante), son parent sous `parent`
        return sous_elements(trouves, regle["json"]["dans"])
    return [e for e in trouves if isinstance(e, dict)]


def _valeur_json(element: Mapping[str, Any], chemin: str, tous: bool = False) -> Any:
    try:
        trouves = evaluer(element, chemin)
    except ValueError:
        return None
    if tous:
        return [v for v in trouves if v not in (None, "")] or None
    return trouves[0] if trouves else None


def _structure_json(element: Mapping[str, Any], chemin: str) -> dict[str, Any]:
    cles = list(element)
    premiere = chemin.split(".")[0]
    valeur = _valeur_json(element, chemin)
    return {
        "balise": None,
        "parent": None,
        "classes": [],
        "libelle": "",
        "rang": round(cles.index(premiere) / max(1, len(cles) - 1), 3) if premiere in cles else None,
        "type_json": type(valeur).__name__,
    }


def memoriser(
    texte: str, modeles: list[tuple[str, str, str]], lignes: list[dict[str, Any]], *, methode: str, collection: str = ""
) -> Signatures:
    """Les signatures d'une recette, lues dans ses pages modèles `(type de page, adresse, corps)` (celles qui ont servi
    à l'écrire), puis complétées par les lignes de la récolte (`actualiser`). Un champ que les pages ne montrent pas
    n'a pas de signature : il ne sera pas relocalisé."""
    brute = yaml.safe_load(texte)
    par_type: dict[str, list[str]] = defaultdict(list)
    for type_page, _adresse, corps in modeles:
        par_type[type_page].append(corps)
    signatures = Signatures("", methode)
    for type_page, page in brute["pages"].items():
        for rang, regle in enumerate(page.get("enregistrements") or []):
            signatures.collection = signatures.collection or regle["collection"]
            signatures.cle = signatures.cle or list(regle["cle"])
            for nom, brut in regle["champs"].items():
                detail = _detail(brut)
                # `adresse_page` et `gabarit` (texte construit ou constante) n'ont rien à relocaliser
                if detail.get("adresse_page") or "gabarit" in detail or nom in signatures.champs:
                    continue
                signature = (
                    _signature_json(nom, detail, type_page, rang, page, regle, par_type[type_page])
                    if "json" in detail
                    else _signature_html(nom, detail, type_page, rang, regle, par_type[type_page])
                )
                if signature is not None:
                    signatures.champs[nom] = signature
    signatures.collection = signatures.collection or collection or "enregistrements"
    return actualiser(signatures, lignes)


def _signature_html(
    nom: str, detail: Mapping[str, Any], type_page: str, rang: int, regle: Mapping[str, Any], pages: list[str]
) -> SignatureChamp | None:
    css, attribut, tous = detail["css"], detail.get("attribut"), bool(detail.get("tous"))
    valeurs: list[str] = []
    structure: dict[str, Any] | None = None
    for corps in pages:
        blocs, fiche = _blocs_de_page(corps, regle)
        for bloc in blocs:
            try:
                trouves = Selector(root=bloc).css(css)
            except Exception:  # noqa: BLE001 — un sélecteur que cssselect refuse : pas de signature
                return None
            if not trouves:
                continue
            valeur = _valeur(trouves[0].root, attribut)
            if tous:
                valeur = "\n".join(v for t in trouves if (v := _valeur(t.root, attribut)))
            if valeur:
                valeurs.append(valeur)
                if structure is None:
                    structure = _structure(trouves[0].root, bloc, _elements_du_bloc(bloc, fiche))
    if structure is None:
        return None
    return SignatureChamp(
        nom,
        "html",
        type_page,
        rang,
        css,
        attribut,
        _profil(valeurs, forme),
        _profil(valeurs, genre),
        list(dict.fromkeys(v[:60] for v in valeurs))[:EXEMPLES_GARDES],
        structure["balise"],
        structure["parent"],
        structure["classes"],
        structure["libelle"],
        structure["rang"],
        tous=tous,
    )


def _signature_json(
    nom: str,
    detail: Mapping[str, Any],
    type_page: str,
    rang: int,
    page: Mapping[str, Any],
    regle: Mapping[str, Any],
    pages: list[str],
) -> SignatureChamp | None:
    chemin, tous = detail["json"], bool(detail.get("tous"))
    valeurs: list[Any] = []
    structure: dict[str, Any] | None = None
    for corps in pages:
        elements = _elements_json(page, regle, corps) or []
        for element in elements:
            valeur = _valeur_json(element, chemin, tous)
            if valeur is not None:
                valeurs.append(valeur if not tous else ", ".join(map(str, valeur)))
                if structure is None:
                    structure = _structure_json(element, chemin)
    if structure is None:
        return None
    return SignatureChamp(
        nom,
        "json",
        type_page,
        rang,
        chemin,
        None,
        _profil(valeurs, forme),
        _profil(valeurs, genre),
        list(dict.fromkeys(str(v)[:60] for v in valeurs))[:EXEMPLES_GARDES],
        None,
        None,
        [],
        "",
        structure["rang"],
        structure["type_json"],
        tous,
    )


def actualiser(signatures: Signatures, lignes: list[dict[str, Any]]) -> Signatures:
    """Complète les signatures avec une récolte réussie : volume, complétude et moules des valeurs écrites. La
    structure (place, balise, voisinage) n'est pas touchée."""
    signatures.volume = len(lignes)
    for nom, champ in signatures.champs.items():
        valeurs = [ligne.get(nom) for ligne in lignes]
        champ.completude = round(sum(v not in (None, "", []) for v in valeurs) / len(lignes), 3) if lignes else 0.0
        champ.formes_sortie = _profil(valeurs, forme)
        champ.genres_sortie = _profil(valeurs, genre)
    return signatures


# ── Détecter ────────────────────────────────────────────────────────────────────────────────────────


@dataclass
class Casse:
    """Ce que la récolte dit de la recette : les champs cassés (avec la raison), le volume, le blocage de la qualité."""

    champs: dict[str, str] = field(default_factory=dict)
    volume: str | None = None
    bloque: bool = False

    @property
    def vide(self) -> bool:
        return not self.champs and self.volume is None

    def raison(self) -> str:
        morceaux = [f"{nom} : {raison}" for nom, raison in self.champs.items()]
        if self.volume:
            morceaux.append(self.volume)
        return " ; ".join(morceaux) or "aucune casse"


def detecter(signatures: Signatures, qualite: Mapping[str, Any] | None, lignes: list[dict[str, Any]] | None) -> Casse:
    """Compare la récolte (`qualite` : le résumé du contrôle de qualité ; `lignes` : les lignes écrites, absentes quand
    la qualité a bloqué la sortie) aux signatures de la dernière récolte réussie."""
    casse = Casse()
    collection = ((qualite or {}).get("collections") or {}).get(signatures.collection) or {}
    casse.bloque = (qualite or {}).get("verdict") == "BLOQUÉ"
    vues = int(collection.get("lignes", len(lignes or [])) or 0)
    if signatures.volume and vues <= signatures.volume * (1 - CHUTE_VOLUME):  # la moitié ou moins : il a chuté
        casse.volume = f"volume chuté de {signatures.volume} à {vues} lignes"
    completude = collection.get("completude") or {}
    for nom, champ in signatures.champs.items():
        if lignes:
            valeurs = [ligne.get(nom) for ligne in lignes]
            maintenant = sum(v not in (None, "", []) for v in valeurs) / len(lignes)
        elif nom in completude:
            maintenant = float(completude[nom])
            valeurs = []
        else:
            maintenant, valeurs = 0.0, []
        if maintenant < champ.completude - CHUTE_COMPLETUDE:
            casse.champs[nom] = f"complétude effondrée ({champ.completude:.0%} → {maintenant:.0%})"
        elif valeurs and champ.genres_sortie:
            conformes = _chevauchement(champ.genres_sortie, _profil(valeurs, genre))
            if conformes < CONFORMITE_MINIMALE:
                casse.champs[nom] = f"valeurs d'une autre forme ({conformes:.0%} de ressemblance)"
    if casse.vide and casse.bloque:  # la qualité a bloqué sans que rien de précis ne se voie : tout est à revoir
        casse.volume = "sortie bloquée par le contrôle de qualité"
    return casse


# ── Relocaliser ─────────────────────────────────────────────────────────────────────────────────────


@dataclass
class _Candidat:
    emplacement: str
    attribut: str | None
    valeurs: list[Any]
    structure: dict[str, Any]
    profondeur: int = 0

    def cle(self) -> tuple[str, str | None]:
        return self.emplacement, self.attribut

    def decrire(self) -> str:
        return self.emplacement + (f" @{self.attribut}" if self.attribut else "")


def _note(signature: SignatureChamp, candidat: _Candidat) -> tuple[float, str]:
    """Le score d'un candidat (0 à 1) et ce qui le fonde : la moyenne pondérée des indices disponibles."""
    indices: dict[str, float] = {}
    indices["forme"] = _ressemblance_des_valeurs(signature.formes, signature.genres, candidat.valeurs)
    structure = candidat.structure
    if signature.rang is not None and structure.get("rang") is not None:
        indices["place"] = max(0.0, 1.0 - abs(signature.rang - structure["rang"]))
    if signature.source == "html":
        indices["balise"] = float(signature.balise == structure.get("balise"))
        indices["parent"] = float(signature.parent == structure.get("parent"))
        indices["source"] = float(signature.attribut == candidat.attribut)
        if signature.libelle and structure.get("libelle"):
            indices["libelle"] = difflib.SequenceMatcher(None, signature.libelle, structure["libelle"]).ratio()
        proches = [
            difflib.SequenceMatcher(None, a, b).ratio() for a in signature.classes for b in structure.get("classes", [])
        ]
        if proches and max(proches) >= 0.6:
            indices["classes"] = max(proches)
    else:
        indices["balise"] = float(signature.type_json == structure.get("type_json"))
        derniere = signature.emplacement.split(".")[-1]
        proche = difflib.SequenceMatcher(None, derniere, candidat.emplacement.split(".")[-1]).ratio()
        if proche >= 0.6:
            indices["classes"] = proche
    vus = {str(v)[:60] for v in candidat.valeurs if v not in (None, "")}
    commun = len(vus & set(signature.exemples)) / len(vus) if vus else 0.0
    if commun > 0:
        indices["valeurs"] = commun
    total = sum(POIDS[k] for k in indices)
    score = sum(POIDS[k] * v for k, v in indices.items()) / total if total else 0.0
    raison = " · ".join(f"{k} {v:.2f}" for k, v in sorted(indices.items(), key=lambda kv: -POIDS[kv[0]])[:4])
    return round(score, 2), raison


@dataclass
class _Choix:
    candidat: _Candidat | None
    score: float
    raison: str
    ambigu: bool = False


def _choisir(signature: SignatureChamp, candidats: list[_Candidat], pris: set[tuple[str, str | None]]) -> _Choix:
    """Le meilleur candidat, ou rien : un second aussi probable aux valeurs différentes rend le champ ambigu."""
    notes = []
    for c in candidats:
        if c.cle() in pris:
            continue
        pleines = [v for v in c.valeurs if v not in (None, "", [])]
        if not c.valeurs or len(pleines) / len(c.valeurs) < max(0.5, signature.completude - CHUTE_COMPLETUDE):
            continue
        score, raison = _note(signature, c)
        notes.append((score, c, raison))
    if not notes:
        return _Choix(None, 0.0, "aucun élément de la page n'est assez souvent rempli")
    # Un conteneur qui donne les mêmes valeurs que son contenu n'est pas un second candidat : le plus profond reste.
    notes.sort(key=lambda n: (-n[0], -n[1].profondeur))
    score, meilleur, raison = notes[0]
    for autre_score, autre, _ in notes[1:]:
        if autre_score < score - ECART_AMBIGU:
            break
        if autre.valeurs != meilleur.valeurs:
            return _Choix(
                None,
                score,
                f"ambigu : {meilleur.decrire()} et {autre.decrire()} sont aussi probables l'un que l'autre "
                f"({score:.2f} et {autre_score:.2f})",
                ambigu=True,
            )
    return _Choix(meilleur, score, raison)


def _candidats_html(blocs: list[Any], fiche: bool) -> list[_Candidat]:
    echantillon = blocs[:40]
    css_blocs = [Selector(root=b) for b in echantillon]
    premier = echantillon[0]
    classes_par_bloc = Counter(
        c for b in echantillon for c in {x for e in b.iter() if isinstance(e.tag, str) for x in _classes(e)}
    )
    retenues = {c for c, k in classes_par_bloc.items() if k >= 0.8 * len(echantillon)}
    elements = _elements_du_bloc(premier, fiche)
    budget = [_budget_de(premier, elements)]  # les recherches XPath permises (un bloc profond en demande des milliers)
    candidats: list[_Candidat] = []
    for el in elements:
        selecteur = _selecteur_unique(el, premier, retenues, budget)
        if selecteur is None:
            continue
        structure = _structure(el, premier, elements)
        profondeur = len(list(el.iterancestors()))
        for attribut in _sources_utiles(el):
            if budget[0] < len(css_blocs):
                break
            budget[0] -= len(css_blocs)
            valeurs, _ = _lire_source(css_blocs, selecteur, attribut, False)
            if any(valeurs):
                candidats.append(_Candidat(selecteur, attribut, valeurs, structure, profondeur))
    return candidats


def _feuilles(element: Mapping[str, Any], prefixe: str = "", profondeur: int = 0) -> dict[str, Any]:
    feuilles: dict[str, Any] = {}
    for cle, valeur in element.items():
        if not isinstance(cle, str) or not re.fullmatch(r"[^.\[\]\s]+", cle):
            continue
        chemin = f"{prefixe}.{cle}" if prefixe else cle
        if isinstance(valeur, dict) and profondeur < 3:
            feuilles.update(_feuilles(valeur, chemin, profondeur + 1))
        elif isinstance(valeur, (str, int, float)) and not isinstance(valeur, bool):
            feuilles[chemin] = valeur
    return feuilles


def _candidats_json(elements: list[dict[str, Any]]) -> list[_Candidat]:
    echantillon = elements[:40]
    par_chemin: dict[str, list[Any]] = defaultdict(list)
    for element in echantillon:
        feuilles = _feuilles(element)
        for chemin in feuilles:
            par_chemin[chemin].append(feuilles[chemin])
    candidats = []
    for chemin, valeurs in par_chemin.items():
        if len(valeurs) < 0.6 * len(echantillon):
            continue
        premier = next(e for e in echantillon if _valeur_json(e, chemin) is not None)
        candidats.append(_Candidat(chemin, None, valeurs, _structure_json(premier, chemin)))
    return candidats


# ── Le déroulé de la réparation ─────────────────────────────────────────────────────────────────────


@dataclass
class Changement:
    champ: str
    avant: str
    apres: str
    score: float
    raison: str

    def decrire(self) -> str:
        return f"« {self.champ} » : `{self.avant}` → `{self.apres}` (confiance {self.score:.2f} : {self.raison})"


@dataclass
class Reparation:
    texte: str  # la recette réparée
    raison: str
    changements: list[Changement] = field(default_factory=list)
    autres: list[str] = field(default_factory=list)  # bloc, page suivante, adresses revus
    non_retrouves: list[str] = field(default_factory=list)
    a_verifier: list[str] = field(default_factory=list)
    methode_refaite: str | None = None
    signatures: Signatures | None = None
    modeles: list[tuple[str, str, str]] = field(default_factory=list)
    pages_lues: int = 0

    def lignes(self) -> list[str]:
        sortie = [c.decrire() for c in self.changements] + self.autres
        sortie += [f"« {nom} » à vérifier, non écrit : {raison}" for nom, raison in map(_coupe, self.a_verifier)]
        sortie += [
            f"« {nom} » non retrouvé, retiré de la recette (jamais deviné) : {r}"
            for nom, r in map(_coupe, self.non_retrouves)
        ]
        if self.methode_refaite:
            sortie.insert(0, f"l'essai du plan est refait : méthode retenue {self.methode_refaite}")
        return sortie

    def en_dict(self, version: int, date: str) -> dict[str, Any]:
        return {
            "version": version,
            "date": date,
            "raison": self.raison,
            "methode_refaite": self.methode_refaite,
            "changements": [vars(c) for c in self.changements],
            "autres": self.autres,
            "a_verifier": self.a_verifier,
            "non_retrouves": self.non_retrouves,
        }


def _coupe(ligne: str) -> tuple[str, str]:
    nom, _, raison = ligne.partition(" : ")
    return nom, raison


Lecteur = Callable[[str], Reponse]


def _lire_ou_dire(lire: Lecteur, adresse: str, compte: list[int]) -> Reponse:
    compte[0] += 1
    return lire(adresse)


def _depart_d_un_entete(releve: ReleveEntete, brute: Mapping[str, Any]) -> str:
    """L'adresse de la page où relever un en-tête : celle que la recette donne (`adresse`), sinon le premier départ
    du type `page`, sinon le premier départ. Lève `_Illisible` si aucun départ ne correspond."""
    if releve.adresse is not None:
        return releve.adresse
    departs = [d for d in brute.get("depart") or [] if isinstance(d, Mapping) and d.get("url")]
    voulus = [d for d in departs if releve.page is None or d.get("type") == releve.page]
    if not voulus:
        if releve.page is None:
            raise _Illisible("en-tête à relever : aucun départ dans la recette")
        raise _Illisible(f"en-tête à relever : aucun départ de type « {releve.page} » dans la recette")
    return str(voulus[0]["url"])


def _entetes_du_post(
    page: Mapping[str, Any],
    brute: Mapping[str, Any],
    lire: Lecteur,
    compte: list[int],
) -> dict[str, str]:
    """Les en-têtes de recette du POST, prêts à partir : une valeur fixe telle qu'écrite, un relevé relu sur sa page de
    départ (`ReleveEntete.adresse`, sinon le premier départ de son type), une lecture par page de départ. Un relevé
    introuvable dans la page lève `_Illisible` avec la raison (jamais une valeur dans le message)."""
    entetes: dict[str, str] = {}
    pages: dict[str, str] = {}
    for nom, contenu in (page.get("entetes") or {}).items():
        if isinstance(contenu, str):
            entetes[nom] = contenu
            continue
        try:
            releve = ReleveEntete.model_validate(contenu)
        except ValueError as erreur:  # la recette a été contrôlée à la fabrique : source illisible
            raise _Illisible(f"en-tête « {nom} » : sa source dans la recette n'est pas lisible") from erreur
        depart = _depart_d_un_entete(releve, brute)
        if depart not in pages:
            reponse = _lire_ou_dire(lire, depart, compte)
            if reponse.statut is None or not 200 <= reponse.statut < 300:
                raise _Illisible(f"en-tête « {nom} » : la page de départ {depart} répond « {reponse.statut} »")
            pages[depart] = reponse.html
        valeur = relever(releve, pages[depart], ())
        if valeur is None:
            raise _Illisible(
                f"en-tête « {nom} » : introuvable sur la page de départ {depart} ({source_de(releve)}) ; "
                "la page a changé, ou la source est à refaire"
            )
        entetes[nom] = valeur
    return entetes


def _echantillon(
    brute: Mapping[str, Any],
    lire: Lecteur,
    compte: list[int],
    post: Callable[[str, str], Reponse] | None = None,
    post_entetes: Callable[[str, str, dict[str, str]], Reponse] | None = None,
) -> dict[str, list[tuple[str, str]]]:
    """Les pages d'aujourd'hui, par type : le départ, ses pages suivantes (lien trouvé sans la recette), les fiches.
    Un départ en POST (`post: {corps: …}` ou `post: {}`) : le corps est rejoué ; si le POST seul ne rend pas le JSON
    attendu et que la recette porte `entetes`, ils sont relevés sur leur page de départ et le POST est rejoué avec
    eux."""
    depart = brute["depart"][0]
    type_depart = depart["type"]
    page = brute["pages"][type_depart]
    pages: dict[str, list[tuple[str, str]]] = {}
    if "sitemap" in depart:
        hote = depart["sitemap"]

        def lecteur(adresse: str) -> Lecture:
            r = _lire_ou_dire(lire, adresse, compte)
            return Lecture(r.statut, r.html.encode("utf-8"))

        from urllib.parse import urlsplit

        lu = lire_sitemap(
            hote, lecteur, {urlsplit(hote).hostname or ""}, fichiers_max=2, adresses_max=200, adresses_total_max=200
        )
        adresses = [e.adresse for e in lu.entrees if _meme_hote(e.adresse, hote)][:PAGES_ECHANTILLON]
        for adresse in adresses:
            reponse = _lire_ou_dire(lire, adresse, compte)
            if _racine(reponse) is not None:
                pages.setdefault(type_depart, []).append((reponse.adresse_finale or adresse, reponse.html))
        if not pages:
            raise _Illisible("aucune fiche du sitemap ne se lit plus")
        return pages
    adresse = depart["url"]
    post_ecrit = page.get("post")
    if post_ecrit is not None and post is not None:
        # une API en POST (M3) : le corps relevé est rejoué tel quel ; `post: {}` (sans corps) : POST sans corps
        corps_post = post_ecrit.get("corps")
        corps_texte = json.dumps(corps_post) if corps_post is not None else ""
        compte[0] += 1
        reponse = post(adresse, corps_texte)
        if _json_de(reponse) is None and page.get("reponse") == "json" and page.get("entetes"):
            # le POST seul ne rend pas le JSON : les en-têtes de la recette sont relevés sur leur page de départ
            # et rejoués avec le même corps (jamais un en-tête inventé, jamais une valeur écrite)
            if post_entetes is None:
                raise _Illisible(
                    f"{adresse} ne répond plus en JSON, et les en-têtes de la recette ne peuvent pas être "
                    "rejoués avec le POST (accès sans post_entetes)"
                )
            entetes = _entetes_du_post(page, brute, lire, compte)
            compte[0] += 1
            reponse = post_entetes(adresse, corps_texte, entetes)
    else:
        reponse = _lire_ou_dire(lire, adresse, compte)
    if reponse.statut is None or not 200 <= reponse.statut < 300:
        raise _Illisible(f"la page de départ {adresse} répond « {reponse.statut} »")
    if page.get("reponse") == "json":
        if _json_de(reponse) is None:
            raise _Illisible(f"{adresse} ne répond plus en JSON")
        return {type_depart: [(adresse, reponse.html)]}
    courante: str | None = adresse
    vues: list[str] = []
    racines = []
    while courante and courante not in vues and len(vues) < PAGES_ECHANTILLON:
        vues.append(courante)
        reponse = reponse if courante == adresse else _lire_ou_dire(lire, courante, compte)
        racine = _racine(reponse)
        if racine is None:
            break
        base = reponse.adresse_finale or courante
        pages.setdefault(type_depart, []).append((base, reponse.html))
        racines.append(racine)
        suivante = lien_page_suivante(racine, base)
        courante = suivante if suivante and _meme_hote(suivante, adresse) else None
    if not racines:
        raise _Illisible(f"la page de départ {adresse} ne se lit plus")
    # Les fiches : les liens des blocs répétés de la liste (comme la fabrique les trouve), jamais la recette cassée.
    cibles = {s["vers"] for s in page.get("suivre") or [] if s.get("liens") and s["vers"] != type_depart}
    for vers in cibles:
        blocs, lien = blocs_et_lien(racines[0])
        if lien is None:
            raise _Illisible("la liste ne porte plus de lien propre à chaque bloc : les fiches ne se suivent plus")
        base = pages[type_depart][0][0]
        for cible in [a for a in adresses_de_fiches(blocs, lien, base) if _meme_hote(a, adresse)][:PAGES_ECHANTILLON]:
            r = _lire_ou_dire(lire, cible, compte)
            if _racine(r) is not None:
                pages.setdefault(vers, []).append((r.adresse_finale or cible, r.html))
    # Les fiches d'une règle `suivre: json` (adresse lue dans le JSON de la liste) : celles de la page de départ.
    for regle in page.get("suivre") or []:
        if not regle.get("json") or regle["vers"] == type_depart:
            continue
        cibles_json = _adresses_json(regle, pages[type_depart])
        if not cibles_json:
            raise _Illisible(
                f"la liste ne donne plus d'adresse de fiche à « {regle['json']} » : les fiches ne se suivent plus"
            )
        for cible in [a for a in cibles_json if _meme_hote(a, adresse)][:PAGES_ECHANTILLON]:
            r = _lire_ou_dire(lire, cible, compte)
            if _racine(r) is not None:
                pages.setdefault(regle["vers"], []).append((r.adresse_finale or cible, r.html))
    return pages


def _adresses_json(regle: Mapping[str, Any], pages: list[tuple[str, str]]) -> list[str]:
    """Les adresses que le chemin `json` d'une règle `suivre` désigne dans la page de départ (réponse ou bloc embarqué),
    absolues, sans doublon."""
    trouvees: list[str] = []
    for base, corps in pages[:1]:
        lecture = lire_bloc(corps, regle.get("bloc") or "reponse")
        for valeur in evaluer(lecture.valeur, regle["json"]) if lecture.trouve else []:
            if isinstance(valeur, str) and valeur.strip():
                absolue = urldefrag(urljoin(base, valeur.strip()))[0]
                if absolue not in trouvees:
                    trouvees.append(absolue)
    return trouvees


def _champs_de_la_regle(regle: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    return {nom: _detail(brut) for nom, brut in regle["champs"].items()}


@dataclass
class _Bilan:
    changements: list[Changement] = field(default_factory=list)
    autres: list[str] = field(default_factory=list)
    non_retrouves: list[str] = field(default_factory=list)
    a_verifier: list[str] = field(default_factory=list)


def _lecture_actuelle(detail: Mapping[str, Any], css_blocs: list[Selector]) -> list[str]:
    valeurs, _ = _lire_source(css_blocs, detail["css"], detail.get("attribut"), bool(detail.get("tous")))
    return valeurs


def _est_casse(signature: SignatureChamp, valeurs: list[Any], *, en_liste: bool = False) -> bool:
    pleines = [v for v in valeurs if v not in (None, "", [])]
    part = len(pleines) / len(valeurs) if valeurs else 0.0
    if part < signature.completude - CHUTE_COMPLETUDE:
        return True
    if en_liste:  # un champ en liste (`tous`) : la forme de ses valeurs n'est pas celle d'une valeur seule
        return False
    return _ressemblance_des_valeurs(signature.formes, signature.genres, valeurs) < CONFORMITE_MINIMALE


def _reparer_regle_html(
    nom_page: str,
    regle: dict[str, Any],
    signatures: Signatures,
    pages: list[tuple[str, str]],
    bilan: _Bilan,
) -> None:
    fiche = not regle.get("similaires")
    if not fiche:
        # Le sélecteur des blocs est cassé quand il ne trouve plus rien, ou moins de la moitié de ce que le repérage
        # des blocs répétés voit dans la page ; sinon il reste (le repérage peut choisir un autre niveau de blocs).
        courant = regle["similaires"]
        pages_blocs = [blocs_repetes(Selector(text=corps).root) for _a, corps in pages]
        nombres = []
        for _a, corps in pages:
            try:
                nombres.append(len(Selector(text=corps).css(courant)))
            except Exception:  # noqa: BLE001
                nombres.append(0)
        if any(n == 0 or n < 0.5 * len(vus) for n, vus in zip(nombres, pages_blocs, strict=True)):
            if not all(pages_blocs):
                raise _Illisible(
                    f"aucun bloc répété dans la page « {nom_page} » : la mise en page a changé en profondeur"
                )
            nouveau = _selecteur_du_bloc(pages_blocs[0])
            retrouves = [len(Selector(text=corps).css(nouveau)) for _a, corps in pages]
            if retrouves != [len(_blocs_du_selecteur(vus, nouveau)) for vus in pages_blocs]:
                raise _Illisible(f"le sélecteur des blocs « {courant} » ne retrouve plus les blocs de « {nom_page} »")
            bilan.autres.append(f"blocs de « {nom_page} » : `{courant}` → `{nouveau}`")
            regle["similaires"] = nouveau
    blocs: list[Any] = []
    for _adresse, corps in pages:
        trouves, _ = _blocs_de_page(corps, regle)
        blocs += trouves
    if not blocs:
        raise _Illisible(f"aucun bloc répété dans la page « {nom_page} » : la mise en page a changé en profondeur")
    css_blocs = [Selector(root=b) for b in blocs[:40]]
    champs = _champs_de_la_regle(regle)
    casses: dict[str, SignatureChamp] = {}
    intacts: set[tuple[str, str | None]] = set()
    for nom, detail in champs.items():
        signature = signatures.champs.get(nom)
        if signature is None or signature.source != "html" or "css" not in detail:
            continue
        if _est_casse(signature, _lecture_actuelle(detail, css_blocs), en_liste=bool(detail.get("tous"))):
            if detail.get("tous"):
                bilan.non_retrouves.append(f"{nom} : champ en liste (`tous`), non relocalisable : jamais deviné")
                regle["champs"].pop(nom, None)
            else:
                casses[nom] = signature
        else:
            intacts.add((detail["css"], detail.get("attribut")))
    if not casses:
        return
    candidats = _candidats_html(blocs, fiche)
    _attribuer(casses, candidats, intacts, champs, regle["champs"], bilan)


def _reparer_regle_json(
    nom_page: str,
    page: Mapping[str, Any],
    regle: dict[str, Any],
    signatures: Signatures,
    pages: list[tuple[str, str]],
    bilan: _Bilan,
) -> None:
    listes = [_elements_json(page, regle, corps) for _a, corps in pages]
    if any(liste is None for liste in listes):
        raise _Illisible(f"le bloc JSON « {regle['json']['bloc']} » n'est plus dans la page « {nom_page} »")
    champs = _champs_de_la_regle(regle)
    suivis = {n: s for n, s in signatures.champs.items() if s.source == "json" and n in champs}

    def part_lue(elements: list[dict[str, Any]], nom: str) -> list[Any]:
        return [_valeur_json(e, champs[nom]["json"], bool(champs[nom].get("tous"))) for e in elements]

    elements = [e for liste in listes for e in (liste or [])]
    manquent = not elements or all(
        _est_casse(suivis[n], part_lue(elements, n), en_liste=bool(champs[n].get("tous"))) for n in suivis
    )  # tous les champs perdus : la liste est ailleurs
    if manquent:
        meilleure = _chercher_la_liste(page, regle, signatures, pages)
        if meilleure is None:
            raise _Illisible(f"aucune liste d'objets de la réponse JSON de « {nom_page} » ne ressemble à l'ancienne")
        chemin, elements = meilleure
        bilan.autres.append(f"liste JSON de « {nom_page} » : `{regle['json'].get('elements')}` → `{chemin}`")
        regle["json"] = {**regle["json"], "elements": chemin}
    casses: dict[str, SignatureChamp] = {}
    intacts: set[tuple[str, str | None]] = set()
    for nom, signature in suivis.items():
        if _est_casse(signature, part_lue(elements, nom), en_liste=bool(champs[nom].get("tous"))):
            if champs[nom].get("tous"):
                bilan.non_retrouves.append(f"{nom} : champ en liste (`tous`), non relocalisable : jamais deviné")
                regle["champs"].pop(nom, None)
            else:
                casses[nom] = signature
        else:
            intacts.add((champs[nom]["json"], None))
    if casses:
        _attribuer(casses, _candidats_json(elements), intacts, champs, regle["champs"], bilan, json_=True)


def _chercher_la_liste(
    page: Mapping[str, Any], regle: Mapping[str, Any], signatures: Signatures, pages: list[tuple[str, str]]
) -> tuple[str, list[dict[str, Any]]] | None:
    """La liste d'objets de la réponse JSON dont les clés ressemblent le plus aux champs connus (somme des meilleurs
    scores). Sous le seuil de « à vérifier », il n'y en a pas."""
    corps = pages[0][1]
    if page.get("reponse") == "json":
        valeur = json.loads(corps)
    else:
        valeur = lire_bloc(corps, regle["json"]["bloc"]).valeur
    suivis = [s for s in signatures.champs.values() if s.source == "json"]
    if not suivis:
        return None
    meilleur: tuple[float, str, list[dict[str, Any]]] | None = None
    for chemin, liste in _chemins_de_listes(valeur):
        candidats = _candidats_json(liste)
        if not candidats:
            continue
        total = sum(max((_note(s, c)[0] for c in candidats), default=0.0) for s in suivis) / len(suivis)
        if meilleur is None or total > meilleur[0]:
            meilleur = (total, chemin, liste)
    if meilleur is None or meilleur[0] < SEUIL_A_VERIFIER:
        return None
    return meilleur[1], meilleur[2]


def _attribuer(
    casses: dict[str, SignatureChamp],
    candidats: list[_Candidat],
    intacts: set[tuple[str, str | None]],
    champs: Mapping[str, dict[str, Any]],
    brut: dict[str, Any],
    bilan: _Bilan,
    *,
    json_: bool = False,
) -> None:
    """Un candidat par champ cassé, chaque candidat pour un seul champ : les plus sûrs d'abord. Le détail de la recette
    garde ses réglages (format, décimale, lien) ; seul l'endroit change."""
    pris = set(intacts)
    en_attente = dict(casses)
    while en_attente:
        choix = {nom: _choisir(sig, candidats, pris) for nom, sig in en_attente.items()}
        nom = max(choix, key=lambda n: (choix[n].candidat is not None, choix[n].score))
        c = choix[nom]
        en_attente.pop(nom)
        ancien = champs[nom]["json" if json_ else "css"]
        if c.candidat is None:
            bilan.non_retrouves.append(f"{nom} : {c.raison}")
            brut.pop(nom, None)
        elif c.score >= SEUIL_ACCEPTE:
            pris.add(c.candidat.cle())
            nouveau = dict(champs[nom])
            if json_:
                nouveau["json"] = c.candidat.emplacement
            else:
                nouveau["css"] = c.candidat.emplacement
                if c.candidat.attribut:
                    nouveau["attribut"] = c.candidat.attribut
                else:
                    nouveau.pop("attribut", None)
            brut[nom] = nouveau if list(nouveau) != ["css"] else nouveau["css"]
            bilan.changements.append(Changement(nom, ancien, c.candidat.decrire(), c.score, c.raison))
        else:
            cible = c.candidat.decrire()
            nature = "à vérifier" if c.score >= SEUIL_A_VERIFIER else "non retrouvé"
            (bilan.a_verifier if c.score >= SEUIL_A_VERIFIER else bilan.non_retrouves).append(
                f"{nom} : meilleur candidat {cible} à {c.score:.2f} ({nature}, sous le seuil {SEUIL_ACCEPTE:.2f})"
            )
            brut.pop(nom, None)


def _reparer_suivre(brute: dict[str, Any], pages: Mapping[str, list[tuple[str, str]]], bilan: _Bilan) -> None:
    """Le lien « page suivante » et les liens des fiches : relus sur la liste d'aujourd'hui, réécrits s'ils ne trouvent
    plus ce qu'ils trouvaient."""
    for nom_page, page in brute["pages"].items():
        for regle in page.get("suivre") or []:
            if not regle.get("liens") or nom_page not in pages:
                continue
            adresse, corps = pages[nom_page][0]
            racine = Selector(text=corps).root
            if not hasattr(racine, "iter"):
                continue
            css = Selector(text=corps)
            if regle["vers"] == nom_page:
                suivante = lien_page_suivante(racine, adresse)
                trouves = {urldefrag(urljoin(adresse, a.attrib.get("href", "")))[0] for a in css.css(regle["liens"])}
                if suivante and urldefrag(suivante)[0] not in trouves:
                    avertissements: list[str] = []
                    nouveau = _regle_page_suivante(racine, adresse, avertissements)
                    if nouveau:
                        bilan.autres.append(f"page suivante de « {nom_page} » : `{regle['liens']}` → `{nouveau}`")
                        regle["liens"] = nouveau
                    else:
                        raison = avertissements[0] if avertissements else "aucun sélecteur sûr"
                        bilan.non_retrouves.append(f"page suivante de {nom_page} : {raison}")
            else:
                blocs, lien = blocs_et_lien(racine)
                if lien is None:
                    continue
                selecteur = _selecteur_du_bloc(blocs)
                blocs = _blocs_du_selecteur(blocs, selecteur)
                voulues = adresses_de_fiches(blocs, lien, adresse)
                trouvees = list(
                    dict.fromkeys(
                        urldefrag(urljoin(adresse, a.attrib.get("href", "")))[0] for a in css.css(regle["liens"])
                    )
                )
                if trouvees != voulues:
                    nouveau = f"{selecteur} {lien.css}"
                    revus = list(
                        dict.fromkeys(
                            urldefrag(urljoin(adresse, a.attrib.get("href", "")))[0] for a in css.css(nouveau)
                        )
                    )
                    if revus == voulues:
                        bilan.autres.append(f"liens des fiches de « {nom_page} » : `{regle['liens']}` → `{nouveau}`")
                        regle["liens"] = nouveau
                    else:
                        bilan.non_retrouves.append(
                            f"liens des fiches de {nom_page} : le sélecteur trouvé ne retrouve pas les liens"
                        )


def _reparer_motifs(brute: dict[str, Any], pages: Mapping[str, list[tuple[str, str]]], bilan: _Bilan) -> None:
    """Le motif d'adresses d'un type de page qui ne reconnaît plus ses pages (la pagination a changé de forme)."""
    for nom_page, page in brute["pages"].items():
        adresses = [a for a, _ in pages.get(nom_page, [])]
        if not adresses:
            continue
        try:
            motif = re.compile(page["url"])
        except re.error:
            continue
        from .recettes import chemin_et_parametres

        if all(motif.search(chemin_et_parametres(a)) for a in adresses):
            continue
        nouveau = (
            motif_de_fiches(adresses)
            if page.get("enregistrements") and not page.get("suivre") and len(adresses) > 1
            else motif_d_adresses(adresses)
        )
        bilan.autres.append(f"adresses de « {nom_page} » : `{page['url']}` → `{nouveau}`")
        page["url"] = nouveau


def _entete(texte: str) -> list[str]:
    haut = []
    for ligne in texte.splitlines():
        if not ligne.startswith("#"):
            break
        haut.append(ligne)
    return haut


def _ecrire_recette(ancien: str, brute: Mapping[str, Any], version: int, raison: str, lignes: list[str]) -> str:
    entete = [f"# Recette réparée par Wisp (version {version}) le {datetime.now().strftime('%Y-%m-%d')} : {raison}"]
    entete += [f"# Réparation : {ligne}" for ligne in lignes]
    entete += [
        ligne for ligne in _entete(ancien) if not ligne.startswith("# Réparation") and "réparée par Wisp" not in ligne
    ]
    return "\n".join(entete) + "\n" + yaml.safe_dump(brute, allow_unicode=True, sort_keys=False, width=110)


def _lignes_de_l_echantillon(recette: Any, pages: Mapping[str, list[tuple[str, str]]]) -> list[dict[str, Any]]:
    if any(r.fusion for p in recette.pages.values() for r in p.enregistrements):
        return _lignes_deux_niveaux(recette, {t: p for t, p in pages.items()})
    lignes: list[dict[str, Any]] = []
    for type_page, liste in pages.items():
        for adresse, corps in liste:
            lignes += [e.donnees for e in extraire(recette, corps, adresse, type_page).enregistrements]
    return lignes


def _verifier(
    texte: str, signatures: Signatures, pages: Mapping[str, list[tuple[str, str]]], bilan: _Bilan
) -> tuple[str, list[dict[str, Any]]]:
    """Relit l'échantillon avec la recette réparée. Un champ dont la complétude n'est pas revenue à 90 % de la
    référence, ou dont les valeurs n'ont plus la forme attendue, est retiré (jamais deviné), puis on relit."""
    for _ in range(2):
        try:
            recette = lire_texte(texte, "recette réparée")
        except RecetteInvalide as erreur:
            raise Irreparable(f"la recette réparée est refusée par le contrôle de format : {erreur}") from erreur
        lignes = _lignes_de_l_echantillon(recette, pages)
        if not lignes:
            raise Irreparable("la recette réparée ne lit aucune ligne de l'échantillon")
        retires = []
        for nom, signature in signatures.champs.items():
            present = any(nom in r.champs for p in recette.pages.values() for r in p.enregistrements)
            if not present:
                continue
            valeurs = [ligne.get(nom) for ligne in lignes]
            part = sum(v not in (None, "", []) for v in valeurs) / len(lignes)
            conforme = (
                _chevauchement(signature.genres_sortie, _profil(valeurs, genre)) if signature.genres_sortie else 1.0
            )
            if part < RETOUR_MINIMAL * signature.completude or conforme < CONFORMITE_MINIMALE:
                retires.append((nom, part, conforme))
        if not retires:
            return texte, lignes
        brute = yaml.safe_load(texte)
        for nom, part, conforme in retires:
            for page in brute["pages"].values():
                for regle in page.get("enregistrements") or []:
                    regle["champs"].pop(nom, None)
            bilan.changements = [c for c in bilan.changements if c.champ != nom]
            bilan.non_retrouves.append(
                f"{nom} : relu sur l'échantillon, complétude {part:.0%} "
                f"(référence {signatures.champs[nom].completude:.0%}), ressemblance des valeurs {conforme:.0%} : "
                "la réparation de ce champ est annulée"
            )
        texte = _ecrire_recette(texte, brute, signatures.version + 1, "champs retirés après relecture", [])
    raise Irreparable("la recette réparée ne tient pas à la relecture de l'échantillon")


def _cles_perdues(texte: str, signatures: Signatures) -> list[str]:
    brute = yaml.safe_load(texte)
    cles: list[str] = []
    for page in brute["pages"].values():
        for regle in page.get("enregistrements") or []:
            cles += [c for c in regle["cle"] if c not in regle["champs"]]
    return cles


def reparer(
    texte: str,
    signatures: Signatures,
    champs: list[SpecChamp],
    *,
    lire: Lecteur,
    rendu: Lecteur | None = None,
    refaire: Callable[[], Fabrication] | None = None,
    raison: str | None = None,
    post: Callable[[str, str], Reponse] | None = None,
    post_entetes: Callable[[str, str, dict[str, str]], Reponse] | None = None,
) -> Reparation:
    """La recette réparée, relue sur l'échantillon. Lève `Irreparable` (avec la raison) si rien de sûr ne se fait ;
    l'ancienne recette n'est alors pas touchée.

    `lire` : lecture HTTP d'une adresse ; `rendu` : lecture par Chrome (recette de moteur `navigateur`) ;
    `post` : lecture d'une API en POST (corps seul) ; `post_entetes` : le même POST avec les en-têtes de recette
    (relevés sur leur page de départ quand le POST seul ne rend pas le JSON) ;
    `refaire` : l'essai du plan refait de zéro (profil, méthodes, fabrique) pour la méthode suivante."""
    brute = yaml.safe_load(texte)
    lecteur = rendu if brute.get("moteur") == "navigateur" and rendu is not None else lire
    compte = [0]
    bilan = _Bilan()
    pages: dict[str, list[tuple[str, str]]] = {}
    illisible: str | None = None
    try:
        pages = _echantillon(brute, lecteur, compte, post, post_entetes)
        for nom_page, page in brute["pages"].items():
            for regle in page.get("enregistrements") or []:
                if nom_page not in pages:
                    continue
                if regle.get("json"):
                    _reparer_regle_json(nom_page, page, regle, signatures, pages[nom_page], bilan)
                else:
                    _reparer_regle_html(nom_page, regle, signatures, pages[nom_page], bilan)
        _reparer_suivre(brute, pages, bilan)
        _reparer_motifs(brute, pages, bilan)
        if not (bilan.changements or bilan.autres or bilan.non_retrouves or bilan.a_verifier):
            raise SansCasse("la recette relit l'échantillon d'aujourd'hui comme celui d'avant : rien à réparer")
        for cle in _cles_perdues(yaml.safe_dump(brute, allow_unicode=True), signatures):
            raise Irreparable(f"le champ « {cle} », clé de la recette, n'est pas retrouvé : rien ne l'identifierait")
    except _Illisible as erreur:
        illisible = str(erreur)
    except Irreparable as erreur:
        illisible = str(erreur)
    resultat: Reparation | None = None
    version = signatures.version + 1
    if not raison:
        touches = [c.champ for c in bilan.changements] + [
            m.partition(" : ")[0] for m in bilan.non_retrouves + bilan.a_verifier
        ]
        raison = "relecture de l'échantillon avant la récolte : " + (
            f"champs cassés ({', '.join(touches)})" if touches else illisible or "structure de la page changée"
        )
    if illisible is None:
        nouveau = _ecrire_recette(
            texte, brute, version, raison, [c.decrire() for c in bilan.changements] + bilan.autres
        )
        try:
            nouveau, _lignes = _verifier(nouveau, signatures, pages, bilan)
            resultat = Reparation(
                nouveau,
                raison,
                bilan.changements,
                bilan.autres,
                bilan.non_retrouves,
                bilan.a_verifier,
                None,
                None,
                [(t, a, c) for t, liste in pages.items() for a, c in liste],
                compte[0],
            )
        except Irreparable as erreur:
            illisible = str(erreur)
    perdus = len(bilan.non_retrouves) + len(bilan.a_verifier)
    trop_perdu = perdus > len(signatures.champs) // 2  # plus de la moitié des champs connus ne sont pas retrouvés
    if refaire is None or (resultat is not None and not trop_perdu):
        if resultat is None:
            raise Irreparable(illisible or "la recette n'a pas pu être réparée")
        return _finir(resultat, signatures, version)
    # La méthode entière : l'essai du plan est refait (page de départ illisible, ou trop de champs perdus).
    try:
        fabrication = refaire()
    except Infabricable as erreur:
        if resultat is not None:
            return _finir(resultat, signatures, version)
        raise Irreparable(f"{illisible} ; l'essai du plan refait n'aboutit pas : {erreur}") from erreur
    refaite = _depuis_fabrication(fabrication, signatures, raison, version)
    if refaite is None:
        if resultat is not None:
            return _finir(resultat, signatures, version)
        raise Irreparable(f"{illisible} ; la méthode {fabrication.methode} ne relit pas les champs connus")
    if resultat is not None and len(refaite.non_retrouves) + len(refaite.a_verifier) >= perdus:
        return _finir(resultat, signatures, version)
    refaite.pages_lues += compte[0]
    return _finir(refaite, signatures, version)


def _depuis_fabrication(
    fabrication: Fabrication, signatures: Signatures, raison: str, version: int
) -> Reparation | None:
    """La recette de la méthode suivante, jugée comme une réparation : chaque champ connu doit y être, à 90 % de sa
    complétude de référence ; les autres sont retirés et dits."""
    brute = yaml.safe_load(fabrication.texte)
    bilan = _Bilan()
    ecrits = {
        nom
        for page in brute["pages"].values()
        for regle in page.get("enregistrements") or []
        for nom in regle["champs"]
    }
    for nom, signature in signatures.champs.items():
        part = fabrication.par_champ.get(nom, 0.0)
        if nom not in ecrits:
            bilan.non_retrouves.append(f"{nom} : la méthode {fabrication.methode} ne le lit pas")
        elif part < RETOUR_MINIMAL * signature.completude:
            bilan.non_retrouves.append(f"{nom} : complétude {part:.0%} avec la méthode {fabrication.methode}")
            for page in brute["pages"].values():
                for regle in page.get("enregistrements") or []:
                    regle["champs"].pop(nom, None)
    cles = [c for page in brute["pages"].values() for r in page.get("enregistrements") or [] for c in r["cle"]]
    if not ecrits or any(c not in ecrits - {n.split(" : ")[0] for n in bilan.non_retrouves} for c in cles):
        return None
    texte = _ecrire_recette(
        fabrication.texte, brute, version, raison, [f"méthode {fabrication.methode}"] + [n for n in bilan.non_retrouves]
    )
    reparation = Reparation(
        texte,
        raison,
        [],
        [f"méthode : {signatures.methode} → {fabrication.methode}"],
        bilan.non_retrouves,
        [],
        str(fabrication.methode.value),
        None,
        list(fabrication.modeles),
        fabrication.pages_lues,
    )
    return reparation


def _finir(reparation: Reparation, ancien: Signatures, version: int) -> Reparation:
    """Les signatures de la recette réparée : la structure relue dans les pages modèles, la référence gardée (la
    récolte qui suit la remet à jour)."""
    nouvelle = memoriser(
        reparation.texte,
        reparation.modeles,
        [],
        methode=reparation.methode_refaite or ancien.methode,
        collection=ancien.collection,
    )
    nouvelle.version = version
    nouvelle.volume = ancien.volume
    for nom, champ in nouvelle.champs.items():
        if nom in ancien.champs:
            champ.completude = ancien.champs[nom].completude
            champ.formes_sortie = ancien.champs[nom].formes_sortie
            champ.genres_sortie = ancien.champs[nom].genres_sortie
    for nom, champ in ancien.champs.items():  # un champ non relu cette fois garde sa signature (structure d'avant)
        if nom not in nouvelle.champs and not any(
            nom == m.partition(" : ")[0] for m in reparation.non_retrouves + reparation.a_verifier
        ):
            nouvelle.champs[nom] = champ
    reparation.signatures = nouvelle
    return reparation


# ── Garder la trace ─────────────────────────────────────────────────────────────────────────────────


def ecrire_version(dossier: Path, ancien: str, reparation: Reparation, signatures: Signatures) -> int:
    """L'ancienne recette est gardée (`recette.vN.yaml`), la nouvelle prend sa place (`recette.yaml`), les signatures
    sont celles de la nouvelle recette, `reparations.json` ajoute une entrée. Rend le numéro de la nouvelle version."""
    dossier = Path(dossier)
    journal = dossier / FICHIER_JOURNAL
    try:
        entrees = json.loads(journal.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        entrees = []
    version = len(entrees) + 2
    (dossier / f"recette.v{version - 1}.yaml").write_text(ancien, encoding="utf-8")
    (dossier / "recette.yaml").write_text(reparation.texte, encoding="utf-8")
    entrees.append(reparation.en_dict(version, datetime.now().isoformat(timespec="seconds")))
    journal.write_text(json.dumps(entrees, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if reparation.signatures is not None:
        reparation.signatures.version = version
        ecrire(dossier, reparation.signatures)
    return version


__all__ = [
    "Casse",
    "Changement",
    "Irreparable",
    "Reparation",
    "SansCasse",
    "SignatureChamp",
    "Signatures",
    "actualiser",
    "detecter",
    "ecrire",
    "ecrire_version",
    "forme",
    "genre",
    "lire",
    "memoriser",
    "reparer",
]
