"""Recettes de récolte : un fichier YAML décrit un site (pages, champs à lire, liens à suivre).

Deux parties, sans réseau ni parcours de site :

- `lire` / `lire_texte` lisent une recette et la contrôlent. Une recette fautive est refusée avec un message
  qui nomme la clé fautive, son chemin (`pages.fiche.enregistrements[0].champs.prix.format`) et sa ligne.
- `extraire` lit UNE page (HTML, adresse, type de page) : ses enregistrements et les liens à suivre.

Format : `docs/recherche/recolte-generale-2026-11-12.md` § 4. Rappels qui comptent à la lecture du code :
- le texte d'un champ est celui de l'élément entier, espaces réduites à une (règle d'`Element.texte`) ;
- un texte vide est une valeur absente (`None`) ;
- l'extraction adaptative n'a lieu que pour un champ qui porte `adaptatif: true`, et chaque relocalisation
  est signalée dans l'enregistrement (`relocalises`).
"""

from __future__ import annotations

import copy
import json
import math
import re
import unicodedata
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Any, Literal
from urllib.parse import parse_qsl, urldefrag, urlencode, urljoin, urlsplit, urlunsplit

import yaml
from parsel import Selector
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from .analyseur import Analyseur, Element
from .extraction import SEUIL_RELOCALISATION, Signatures
from .hotes import controler_motif, correspond
from .json_embarque import (
    BLOC_REPONSE,
    analyser_chemin,
    evaluer,
    lire_bloc,
    sous_elements,
    valider_bloc,
    vide_dans_la_source,
)
from .lien_fiche import rendre, texte_de
from .reglage_defis import ATTENTE_HUMAIN_DEFAUT_S, controler_attente_humain
from .robots_lecteur import CACHE_H_DEFAUT, controler_cache_h, controler_proxy, controler_user_agent
from .sitemap import FICHIERS_MAX

# ═══ Lecture et contrôle d'une recette ═════════════════════════════════════════════════════════

_RE_IDENTIFIANT = re.compile(r"^[a-z][a-z0-9_]*$")
_RE_VARIABLE = re.compile(r"\{(\w+)\}")
_RE_ACCOLADES = re.compile(r"\{([^{}]+)\}")  # un `{chemin}` d'un gabarit de champ
_HOTES_LOCAUX = {"127.0.0.1", "localhost", "::1", "[::1]"}

# Les motifs s'appliquent à du texte venu du site (hostile par hypothèse). Deux garde-fous, qui ne rendent pas
# impossible un motif catastrophique : le texte est coupé à BORNE_TEXTE avant la recherche (alerte), et la lecture
# de la recette refuse les quantificateurs imbriqués évidents (`(a+)+`, `(a*)*`, `(a+)*`, `(a+){2,}`), cause usuelle
# d'un temps de calcul qui double à chaque caractère. Un autre motif mal écrit (alternatives qui se recouvrent,
# `(a|a)*`…) peut encore être lent, même sur 10 000 caractères : c'est à l'auteur de la recette de l'éviter.
BORNE_TEXTE = 10_000
LIENS_JSON_MAX = 10_000  # liens retenus par page dans une réponse JSON (les suivants sont ignorés, avec une alerte)
LOTS_MAX, SECONDES_MIN, SECONDES_MAX = 1000, 5, 900  # bornes permises d'un `chargement`
PAGES_SUITE_MAX = 1000  # pages qu'une `suite` (pagination d'une API) suit au plus : le plafond de sûreté
_RE_PARAMETRE = re.compile(r"^[A-Za-z_][A-Za-z0-9_.\-\[\]]*$")
_RE_IMBRIQUE = re.compile(r"[+*]\??\)\s*(?:[+*]|\{)")


CONCURRENCE_MAX = 8  # pages lues en parallèle au plus (`concurrence`)
NOMS_DE_RYTHME = ("libre", "prudent", "normal", "rapide")  # les rythmes nommés (`rythme.RYTHMES_NOMMES` + libre)
CLES_RYTHME = frozenset({"delai_s", "pages_par_heure_max", "pause_longue"})  # le détail d'un `rythme` (rythme.py)


class RecetteInvalide(ValueError):
    """La recette est illisible ou fautive ; le message dit quoi, où (chemin et ligne)."""


def _css_valide(selecteur: str) -> str:
    if not selecteur.strip():
        raise ValueError("sélecteur CSS vide")
    try:
        Selector(text="<html></html>").css(selecteur)
    except Exception as erreur:
        raise ValueError(f"sélecteur CSS invalide « {selecteur} » ({erreur})") from erreur
    return selecteur


def _motif_valide(motif: str, nature: str) -> str:
    """Contrôle une expression régulière ; `nature` dit à quoi elle sert (message d'erreur)."""
    try:
        compile_ = re.compile(motif)
    except re.error as erreur:
        raise ValueError(f"motif {nature} invalide « {motif} » ({erreur})") from erreur
    if _RE_IMBRIQUE.search(motif):
        raise ValueError(f"motif {nature} à quantificateurs imbriqués « {motif} » (risque de blocage) : à réécrire")
    if nature not in ("d'adresse de page", "de filtre d'adresses") and compile_.groups < 1:
        raise ValueError(f"motif {nature} sans groupe « {motif} » : le groupe 1 donne la valeur gardée")
    return motif


def _est_local(hote: str) -> bool:
    return hote in _HOTES_LOCAUX or hote.endswith((".localhost", ".test"))


class _Modele(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Champ(_Modele):
    """Comment lire une valeur : `'sélecteur'` seul, ou le détail (§ 4, « Désigner un champ »).

    `lien: true` rend l'adresse lue absolue et en retire le `#fragment`, comme pour un lien à suivre (une même
    page n'a qu'une adresse). `motif` sans correspondance donne une valeur vide ET une alerte de lecture, sauf
    si la valeur lue était déjà vide ou couverte par `vide_si`.
    """

    css: str | None = None
    attribut: str | None = None
    adresse: str | None = None
    colonne: str | int | None = None
    motif: str | None = None
    format: Literal["texte", "entier", "nombre", "duree_ms"] = "texte"
    decimale: Literal["virgule", "point"] = "virgule"
    montant: Literal["seul", "premier"] = "seul"
    # Un prix en plus petite unité (centimes) : la valeur lue est divisée (`diviseur: 100`). Nombre seulement.
    diviseur: int | None = Field(default=None, ge=2)
    # Un texte construit avec des valeurs du bloc JSON : `/products/{parent.handle}?variant={id}` (chaque `{chemin}` est
    # la valeur du chemin ; l'une manque ou n'est pas unique, le champ est vide). Sans accolade : une constante (la
    # devise d'une boutique à une seule devise).
    gabarit: str | None = None
    # Avec un gabarit : `{chemin|adresse}` (la valeur mise en forme d'adresse) et `{chemin|table:nom}` (la table
    # `nom` de `tables`, {valeur lue: morceau}) ; `surveille` : {chemin: valeur}, le champ reste vide (avec une
    # alerte) quand l'annonce porte une autre valeur que celle sur laquelle le gabarit a été écrit. Une valeur
    # absente de sa table : champ vide et alerte, jamais une valeur devinée.
    tables: dict[str, dict[str, str]] | None = None
    surveille: dict[str, str] | None = None
    correspondance: dict[str, Any] | None = None
    adresse_page: bool = False
    # `json` : chemin dans l'élément du bloc JSON de l'enregistrement (json_embarque.py) ; `json` est pris par pydantic
    chemin_json: str | None = Field(default=None, alias="json")
    vide_si: list[str] = []
    tous: bool = False
    lien: bool = False
    present: bool = False
    adaptatif: bool = False

    @model_validator(mode="before")
    @classmethod
    def depuis_un_selecteur(cls, donnees: Any) -> Any:
        return {"css": donnees} if isinstance(donnees, str) else donnees

    @field_validator("css")
    @classmethod
    def css_lisible(cls, valeur: str | None) -> str | None:
        return None if valeur is None else _css_valide(valeur)

    @field_validator("chemin_json")
    @classmethod
    def chemin_json_lisible(cls, valeur: str | None) -> str | None:
        if valeur is not None:
            analyser_chemin(valeur)  # ErreurChemin est une ValueError : le message nomme le chemin fautif
        return valeur

    @field_validator("attribut")
    @classmethod
    def attribut_non_vide(cls, valeur: str | None) -> str | None:
        if valeur is not None and not valeur.strip():
            raise ValueError("nom d'attribut vide")
        return valeur

    @field_validator("adresse")
    @classmethod
    def adresse_lisible(cls, valeur: str | None) -> str | None:
        return None if valeur is None else _motif_valide(valeur, "d'adresse de champ")

    @field_validator("motif")
    @classmethod
    def motif_lisible(cls, valeur: str | None) -> str | None:
        return None if valeur is None else _motif_valide(valeur, "de valeur")

    @field_validator("correspondance", mode="before")
    @classmethod
    def correspondance_lisible(cls, valeur: Any) -> Any:
        if valeur is None:
            return None
        if not isinstance(valeur, dict):
            raise ValueError("correspondance : une table {texte lu: valeur}")
        if not valeur:
            raise ValueError("correspondance vide : au moins un texte")
        table = {}
        for cle, rendue in valeur.items():
            if isinstance(rendue, bool) or not isinstance(rendue, str | int | float):
                raise ValueError(f"correspondance : la valeur de « {cle} » doit être un texte ou un nombre")
            table[str(cle)] = rendue
        return table

    @field_validator("colonne")
    @classmethod
    def colonne_lisible(cls, valeur: str | int | None) -> str | int | None:
        if isinstance(valeur, bool) or (isinstance(valeur, int) and valeur < 1):
            raise ValueError("colonne : un nom d'en-tête, ou un rang entier à partir de 1")
        if isinstance(valeur, str) and not valeur.strip():
            raise ValueError("nom de colonne vide")
        return valeur

    @field_validator("gabarit")
    @classmethod
    def gabarit_lisible(cls, valeur: str | None) -> str | None:
        if valeur is not None:
            for accolade in _RE_ACCOLADES.findall(valeur):
                chemin, _, filtre = accolade.partition("|")
                analyser_chemin(chemin)  # ErreurChemin est une ValueError : le message nomme le chemin fautif
                if filtre and filtre != "adresse" and not (filtre.startswith("table:") and filtre[6:].strip()):
                    raise ValueError(f"gabarit : filtre « {filtre} » inconnu (adresse, ou table:<nom>)")
        return valeur

    @field_validator("tables", mode="before")
    @classmethod
    def tables_lisibles(cls, valeur: Any) -> Any:
        if valeur is None:
            return None
        if not isinstance(valeur, dict) or not valeur:
            raise ValueError("tables : {nom: {valeur lue: morceau}}")
        tables = {}
        for nom, table in valeur.items():
            if not isinstance(table, dict) or not table:
                raise ValueError(f"tables : « {nom} » doit être une table {{valeur lue: morceau}} non vide")
            tables[str(nom)] = {
                texte_de(cle): texte_de(rendue) for cle, rendue in table.items() if not isinstance(rendue, dict | list)
            }
        return tables

    @field_validator("surveille", mode="before")
    @classmethod
    def surveille_lisible(cls, valeur: Any) -> Any:
        if valeur is None:
            return None
        if not isinstance(valeur, dict) or not valeur:
            raise ValueError("surveille : {chemin: valeur attendue}")
        for chemin in valeur:
            analyser_chemin(str(chemin))
        return {str(chemin): texte_de(attendue) for chemin, attendue in valeur.items()}

    @model_validator(mode="after")
    def coherent(self) -> Champ:
        if self.gabarit is None and (self.tables is not None or self.surveille is not None):
            raise ValueError("tables et surveille n'ont de sens qu'avec un gabarit")
        if self.gabarit is not None:
            for accolade in _RE_ACCOLADES.findall(self.gabarit):
                filtre = accolade.partition("|")[2]
                if filtre.startswith("table:") and filtre[6:] not in (self.tables or {}):
                    raise ValueError(f"gabarit : la table « {filtre[6:]} » n'est pas écrite dans tables")
            autres = [
                n for n in ("css", "colonne", "attribut", "adresse", "chemin_json") if getattr(self, n) is not None
            ]
            autres += [n for n in ("adaptatif", "adresse_page", "tous", "present") if getattr(self, n)]
            if autres:
                raise ValueError(f"gabarit ne se combine pas avec {', '.join(autres)}")
            if "decimale" in self.model_fields_set and self.format not in ("entier", "nombre"):
                raise ValueError("decimale demande un format numérique (entier ou nombre)")
            if self.diviseur is not None and self.format != "nombre":
                raise ValueError("diviseur demande le format nombre (un prix en centimes devient un nombre à virgule)")
            return self
        if self.chemin_json is not None:
            autres = [n for n in ("css", "colonne", "attribut", "adresse") if getattr(self, n) is not None]
            autres += [n for n in ("adaptatif", "adresse_page") if getattr(self, n)]
            if autres:
                raise ValueError(f"json ne se combine pas avec {', '.join(autres)}")
        if self.adresse_page:
            autres = sorted(self.model_fields_set - {"adresse_page"})
            if autres:
                raise ValueError(f"adresse_page ne se combine pas avec {', '.join(autres)}")
            return self
        if self.chemin_json is None and self.css is None and self.adresse is None and self.colonne is None:
            raise ValueError("champ sans moyen de le lire : donner css, json, adresse, adresse_page ou colonne")
        if self.adresse is not None:
            autres = [n for n in ("css", "colonne", "attribut") if getattr(self, n) is not None]
            autres += [n for n in ("tous", "present", "adaptatif", "lien") if getattr(self, n)]
            if autres:
                raise ValueError(f"adresse ne se combine pas avec {', '.join(autres)}")
        if self.present:
            autres = [n for n in ("attribut", "motif") if getattr(self, n) is not None]
            autres += [n for n in ("tous", "adaptatif", "lien", "vide_si") if getattr(self, n)]
            autres += ["format"] if self.format != "texte" else []
            if autres:
                raise ValueError(f"present ne se combine pas avec {', '.join(autres)}")
        if self.adaptatif:
            if self.css is None:
                raise ValueError("adaptatif demande un css (relocalisation d'un élément)")
            autres = [n for n in ("colonne", "attribut") if getattr(self, n) is not None]
            autres += ["tous"] if self.tous else []
            if autres:
                raise ValueError(f"adaptatif ne lit que le texte d'un élément : pas {', '.join(autres)}")
        if self.correspondance is not None:
            autres = [n for n in ("tous", "present") if getattr(self, n)]
            autres += ["adresse"] if self.adresse is not None else []
            if autres:
                raise ValueError(f"correspondance ne se combine pas avec {', '.join(autres)}")
        if "decimale" in self.model_fields_set and self.format not in ("entier", "nombre"):
            raise ValueError("decimale demande un format numérique (entier ou nombre)")
        if "montant" in self.model_fields_set and self.format not in ("entier", "nombre"):
            raise ValueError("montant demande un format numérique (entier ou nombre)")
        if self.diviseur is not None and self.format != "nombre":
            raise ValueError("diviseur demande le format nombre (un prix en centimes devient un nombre à virgule)")
        if self.lien and self.attribut is None and self.chemin_json is None:
            raise ValueError("lien demande un attribut (href, src…) : c'est son adresse qu'on rend absolue")
        return self


class SourceJson(_Modele):
    """Le bloc JSON de la page où se lit un enregistrement, et le chemin de ses éléments (json_embarque.py).

    Sans `elements`, le bloc entier est l'enregistrement (un par page) ; avec, chaque valeur que le chemin désigne
    en est un (`[*]` : chaque élément d'un tableau).
    """

    bloc: str
    elements: str | None = None
    # Chemin, dans chaque élément, de ses sous-éléments (`variants[*]`) : un enregistrement par sous-élément, qui garde
    # son parent sous la clé `parent` (`parent.title`). Un élément sans sous-élément ne donne aucune ligne.
    dans: str | None = None

    @field_validator("bloc")
    @classmethod
    def bloc_lisible(cls, valeur: str) -> str:
        return valider_bloc(valeur)

    @field_validator("elements", "dans")
    @classmethod
    def elements_lisibles(cls, valeur: str | None) -> str | None:
        if valeur is not None:
            analyser_chemin(valeur)
        return valeur


class RegleEnregistrement(_Modele):
    """Un enregistrement par page, ou un par ligne de tableau (`lignes`), ou un par bloc (`similaires`), ou un par
    élément d'un bloc JSON de la page (`json`)."""

    collection: str
    cle: list[str]
    champs: dict[str, Champ]
    lignes: str | None = None
    similaires: str | None = None
    source_json: SourceJson | None = Field(default=None, alias="json")
    # Lu à deux niveaux (la liste puis la fiche, même clé) : cette lecture complète l'enregistrement déjà connu au lieu
    # de le remplacer ; une valeur vide n'efface jamais une valeur lue.
    fusion: bool = False

    @field_validator("collection")
    @classmethod
    def collection_lisible(cls, valeur: str) -> str:
        if not _RE_IDENTIFIANT.match(valeur):
            raise ValueError("nom de collection : minuscules, chiffres et _, commençant par une lettre")
        return valeur

    @field_validator("cle", mode="before")
    @classmethod
    def cle_en_liste(cls, valeur: Any) -> Any:
        return [valeur] if isinstance(valeur, str) else valeur

    @field_validator("cle")
    @classmethod
    def cle_non_vide(cls, valeur: list[str]) -> list[str]:
        if not valeur or len(set(valeur)) != len(valeur):
            raise ValueError("cle : un champ ou une liste de champs, sans doublon")
        return valeur

    @field_validator("champs")
    @classmethod
    def champs_nommes(cls, valeur: dict[str, Champ]) -> dict[str, Champ]:
        if not valeur:
            raise ValueError("champs : au moins un champ")
        for nom in valeur:
            if not _RE_IDENTIFIANT.match(str(nom)):
                raise ValueError(f"nom de champ « {nom} » : minuscules, chiffres et _ (« _ » initial réservé)")
        return valeur

    @field_validator("lignes", "similaires")
    @classmethod
    def selecteur_lisible(cls, valeur: str | None) -> str | None:
        return None if valeur is None else _css_valide(valeur)

    @model_validator(mode="after")
    def coherent(self) -> RegleEnregistrement:
        if self.lignes and self.similaires:
            raise ValueError("lignes et similaires s'excluent : un seul des deux")
        if self.source_json is not None and (self.lignes or self.similaires):
            raise ValueError("json ne se combine pas avec lignes ni similaires : un seul moyen de découper la page")
        for nom, champ in self.champs.items():
            if self.source_json is None and champ.chemin_json is not None:
                raise ValueError(f"champ « {nom} » : json n'a de sens que dans un enregistrement qui a une clé json")
            if self.source_json is None and champ.gabarit is not None:
                raise ValueError(f"champ « {nom} » : gabarit n'a de sens que dans un enregistrement qui a une clé json")
            if (
                self.source_json is not None
                and champ.chemin_json is None
                and champ.gabarit is None
                and not (champ.adresse or champ.adresse_page)
            ):
                raise ValueError(
                    f"champ « {nom} » : un enregistrement lu en JSON ne lit que des champs json, gabarit, adresse ou "
                    "adresse_page (pas css ni colonne)"
                )
        for nom in self.cle:
            if nom not in self.champs:
                raise ValueError(f"cle : le champ « {nom} » n'existe pas dans champs")
            if self.champs[nom].tous:
                raise ValueError(f"cle : le champ « {nom} » est une liste (tous), il ne peut pas servir de clé")
        for nom, champ in self.champs.items():
            if champ.colonne is not None and not self.lignes:
                raise ValueError(f"champ « {nom} » : colonne n'a de sens que dans un enregistrement à lignes")
            if champ.adaptatif and (self.lignes or self.similaires):
                raise ValueError(f"champ « {nom} » : adaptatif ne marche pas dans lignes ni dans similaires")
        return self


class GarderSi(_Modele):
    contient: str
    contexte: str | None = None

    @field_validator("contexte")
    @classmethod
    def contexte_lisible(cls, valeur: str | None) -> str | None:
        return None if valeur is None else _css_valide(valeur)


class Suite(_Modele):
    """Comment une API paginée donne sa suite (type `reponse: json`) : la page suivante est l'adresse de la page lue
    dont le paramètre `parametre` change. Deux formes :
    - un nombre : `premier` (valeur quand l'adresse n'a pas le paramètre) avance de `pas` (1 pour un numéro de page, la
      taille du lot pour un décalage) ; la fin est dite par `tant_que` (chemin d'un drapeau vrai tant qu'il y a une
      suite), `dernier` (chemin du numéro de la dernière page) ou `total` (chemin du nombre total d'éléments), un seul
      des trois ; sans eux, la suite s'arrête au premier lot vide ;
    - un curseur : `jeton` (chemin de la valeur que le corps donne) devient la valeur du paramètre ; absent, nul ou
      vide, c'est la fin.
    Sur une page HTML, `bloc` (`next_data`, `etat:NOM`…) désigne le JSON embarqué où `tant_que`, `dernier` et `total`
    se lisent (une page de recherche dont `props.pageProps.searchData.max_pages` dit où finit la liste). `lot` : le
    nombre d'éléments par page, pour un `total` d'éléments avec un numéro de page (`pas` 1) : la dernière page est
    `total / lot` arrondi à l'entier du dessus.
    Dans tous les cas, une page sans enregistrement n'ouvre pas de suite, et `PAGES_SUITE_MAX` pages au plus."""

    parametre: str
    premier: int = 1
    pas: int = 1
    tant_que: str | None = None
    dernier: str | None = None
    total: str | None = None
    jeton: str | None = None
    bloc: str | None = None
    lot: int | None = None
    dans: str | None = None

    @field_validator("dans")
    @classmethod
    def dans_lisible(cls, valeur: str | None) -> str | None:
        if valeur is not None and not _RE_PARAMETRE.match(valeur):
            raise ValueError("dans : un nom de clé simple (lettres, chiffres, _ - .)")
        return valeur

    @field_validator("bloc")
    @classmethod
    def bloc_lisible(cls, valeur: str | None) -> str | None:
        if valeur is not None:
            valider_bloc(valeur)
            if valeur == BLOC_REPONSE:
                raise ValueError(f"bloc : « {BLOC_REPONSE} » est le type de page reponse: json, pas un bloc embarqué")
        return valeur

    @field_validator("lot")
    @classmethod
    def lot_positif(cls, valeur: int | None) -> int | None:
        if valeur is not None and valeur < 1:
            raise ValueError("lot : au moins 1")
        return valeur

    @field_validator("parametre")
    @classmethod
    def parametre_lisible(cls, valeur: str) -> str:
        if not _RE_PARAMETRE.match(valeur):
            raise ValueError("parametre : un nom de paramètre d'adresse (lettres, chiffres, _ - . [ ])")
        return valeur

    @field_validator("pas")
    @classmethod
    def pas_positif(cls, valeur: int) -> int:
        if valeur < 1:
            raise ValueError("pas : au moins 1")
        return valeur

    @field_validator("tant_que", "dernier", "total", "jeton")
    @classmethod
    def chemins_lisibles(cls, valeur: str | None, info: Any) -> str | None:
        if valeur is not None:
            try:
                analyser_chemin(valeur)
            except ValueError as erreur:
                raise ValueError(f"{info.field_name} : {erreur}") from erreur
        return valeur

    @model_validator(mode="after")
    def coherente(self) -> Suite:
        fins = [n for n in ("tant_que", "dernier", "total") if getattr(self, n) is not None]
        if len(fins) > 1:
            raise ValueError(f"{' et '.join(fins)} : un seul signe de fin (tant_que, dernier ou total)")
        if self.jeton is not None and ((fins and fins != ["tant_que"]) or "pas" in self.model_fields_set):
            raise ValueError("jeton : un curseur ne se combine pas avec pas, dernier ni total")
        if self.dans is not None and self.jeton is not None:
            raise ValueError("dans : la valeur est un nombre dans un paramètre JSON, pas un jeton")
        if self.bloc is not None and not fins:
            raise ValueError("bloc : le JSON embarqué ne sert qu'à lire tant_que, dernier ou total (aucun n'est écrit)")
        if self.lot is not None and self.total is None:
            raise ValueError("lot : n'a de sens qu'avec total (les éléments par page)")
        return self


class RegleSuivre(_Modele):
    """Un lien à suivre : `liens` (sélecteur CSS, page HTML), `json` (chemin de l'adresse dans la réponse JSON d'un
    type `reponse: json` ; `json` est pris par pydantic, d'où `chemin_json`) ou `suite` (la pagination d'une API : voir
    `Suite`). Un seul des trois.

    Sur une page HTML, `json` lit l'adresse dans le JSON embarqué que `bloc` désigne (`next_data`, `etat:NOM`…) : les
    fiches d'une liste écrite par JavaScript (`props.pageProps.searchData.ads[*].url`).

    `hors_motif` : ces adresses sont celles que la liste donne elle-même pour ses fiches (le champ de lien de chaque
    élément). Elles sont lues même si elles n'entrent pas dans le motif `url` de leur type (une rubrique ou des
    paramètres que l'échantillon n'a pas montrés), à condition d'être du site : l'écart n'arrête pas la passe, il est
    dit et compté dans les alertes de lecture. Le motif reste le garde-fou de tout autre lien."""

    liens: str | None = None
    chemin_json: str | None = Field(default=None, alias="json")
    suite: Suite | None = None
    vers: str
    garder_si: GarderSi | None = None
    bloc: str | None = None
    hors_motif: bool = False

    @field_validator("bloc")
    @classmethod
    def bloc_lisible(cls, valeur: str | None) -> str | None:
        if valeur is not None:
            valider_bloc(valeur)
            if valeur == BLOC_REPONSE:
                raise ValueError(f"bloc : « {BLOC_REPONSE} » est le type de page reponse: json, pas un bloc embarqué")
        return valeur

    @model_validator(mode="before")
    @classmethod
    def garder_tout(cls, donnees: Any) -> Any:
        """`garder_si: '*'` veut dire « tout garder » : comme ne rien écrire."""
        if isinstance(donnees, dict) and donnees.get("garder_si") == "*":
            return {k: v for k, v in donnees.items() if k != "garder_si"}
        return donnees

    @field_validator("liens")
    @classmethod
    def liens_lisibles(cls, valeur: str | None) -> str | None:
        return None if valeur is None else _css_valide(valeur)

    @field_validator("chemin_json")
    @classmethod
    def chemin_json_lisible(cls, valeur: str | None) -> str | None:
        if valeur is not None:
            analyser_chemin(valeur)
        return valeur

    @model_validator(mode="after")
    def liens_ou_json(self) -> RegleSuivre:
        donnes = [n for n, v in (("liens", self.liens), ("json", self.chemin_json), ("suite", self.suite)) if v]
        if len(donnes) > 1:
            raise ValueError(f"{' et '.join(donnes)} : un seul des trois (liens, json ou suite), pas les deux")
        if not donnes:
            raise ValueError("liens (sélecteur CSS), json (chemin dans la réponse JSON) ou suite (pagination) attendu")
        if self.liens is None and self.garder_si is not None:
            raise ValueError("garder_si ne se combine pas avec json ni suite : il lit le texte d'un lien HTML")
        if self.bloc is not None and self.chemin_json is None:
            raise ValueError("bloc ne sert qu'à json : il désigne le JSON embarqué où se lit l'adresse à suivre")
        if self.hors_motif and self.suite is not None:
            raise ValueError("hors_motif ne se combine pas avec suite : la page suivante reste dans le motif")
        return self


CORPS_POST_MAX = 20_000  # caractères du corps d'un POST JSON écrit dans une recette


class VariablePost(_Modele):
    """Où la page suivante d'une API en POST met sa valeur : `chemin` (clés séparées par des points) désigne, dans le
    corps, la variable de page (`variables.after`), `parametre` le paramètre d'adresse virtuel que la `suite` de la
    recette fait avancer (`_suite`). La valeur lue y est écrite avant l'envoi ; le paramètre ne part jamais au site."""

    chemin: str
    parametre: str

    @field_validator("chemin")
    @classmethod
    def chemin_de_cles(cls, valeur: str) -> str:
        if not valeur or any(not cle for cle in valeur.split(".")):
            raise ValueError("variable.chemin : des clés séparées par des points (variables.after)")
        return valeur

    @field_validator("parametre")
    @classmethod
    def parametre_lisible(cls, valeur: str) -> str:
        if not _RE_PARAMETRE.match(valeur):
            raise ValueError("variable.parametre : un nom de paramètre d'adresse (lettres, chiffres, _ - . [ ])")
        return valeur


def _pere_de(corps: Any, chemin: str) -> tuple[dict[str, Any], str] | None:
    """Le dictionnaire qui porte la dernière clé de `chemin` dans `corps`, avec cette clé ; None si absente."""
    *debut, derniere = chemin.split(".")
    courant = corps
    for cle in debut:
        if not isinstance(courant, dict) or cle not in courant:
            return None
        courant = courant[cle]
    if not isinstance(courant, dict) or derniere not in courant:
        return None
    return courant, derniere


def corps_avec_valeur(corps: Any, variable: VariablePost, valeur: str) -> Any:
    """Une copie du corps où la variable de page vaut `valeur` (un nombre reste un nombre) ; le corps de la recette
    n'est jamais modifié."""
    copie = copy.deepcopy(corps)
    trouve = _pere_de(copie, variable.chemin)
    if trouve is None:
        return copie
    pere, cle = trouve
    if isinstance(pere[cle], int) and not isinstance(pere[cle], bool):
        try:
            valeur = int(valeur)  # type: ignore[assignment]
        except ValueError:
            pass
    pere[cle] = valeur
    return copie


class PostJson(_Modele):
    """L'API de ce type de page se lit en POST : `corps` est le corps de la requête, écrit dans la recette (jamais
    deviné), envoyé tel quel avec `Content-Type: application/json`. **Sans `corps`** (`post: {}`) : le POST part
    **sans corps** (aucun corps envoyé ; mesuré sur Viagogo le 18/12 : un POST sans corps rend le JSON, l'objet
    vide `{}` envoyé en JSON rend la page HTML). Une seule requête par adresse de départ, sauf si `variable` dit
    où la page suivante met sa valeur (pagination par le corps : curseur GraphQL, numéro de page) et si une règle
    `suivre: suite` de même `parametre` la fournit (ce qui demande un corps, un objet JSON)."""

    corps: dict[str, Any] | list[Any] | None = None
    variable: VariablePost | None = None

    @field_validator("corps")
    @classmethod
    def corps_borne(cls, valeur: dict[str, Any] | list[Any] | None) -> dict[str, Any] | list[Any] | None:
        if valeur is not None and len(json.dumps(valeur, ensure_ascii=False)) > CORPS_POST_MAX:
            raise ValueError(f"post.corps : {CORPS_POST_MAX} caractères au plus")
        return valeur

    @model_validator(mode="after")
    def variable_dans_le_corps(self) -> PostJson:
        if self.variable is not None and (
            not isinstance(self.corps, dict) or _pere_de(self.corps, self.variable.chemin) is None
        ):
            raise ValueError(f"post.variable : « {self.variable.chemin} » est absent du corps (un objet JSON)")
        return self


class Chargement(_Modele):
    """Une page rendue qui charge sa liste par lots : le navigateur défile (`defiler: true`) ou clique un bouton
    (`cliquer: "sélecteur"`) jusqu'à ce qu'aucun élément nouveau n'arrive (`chargement.py`), avant que la page soit lue.
    `element` : le sélecteur des éléments comptés (par défaut `requis` du type de page) ; `lots_max` et `secondes_max` :
    les bornes (au-delà, la lecture se fait avec ce qui est chargé, et le compte rendu le dit)."""

    defiler: Literal[True] | None = None
    cliquer: str | None = None
    element: str | None = None
    lots_max: int = 100
    secondes_max: int = 120

    @field_validator("cliquer", "element")
    @classmethod
    def selecteur_lisible(cls, valeur: str | None) -> str | None:
        return None if valeur is None else _css_valide(valeur)

    @field_validator("lots_max")
    @classmethod
    def lots_dans_la_plage(cls, valeur: int) -> int:
        if not 1 <= valeur <= LOTS_MAX:
            raise ValueError(f"lots_max : entre 1 et {LOTS_MAX}")
        return valeur

    @field_validator("secondes_max")
    @classmethod
    def secondes_dans_la_plage(cls, valeur: int) -> int:
        if not SECONDES_MIN <= valeur <= SECONDES_MAX:
            raise ValueError(f"secondes_max : entre {SECONDES_MIN} et {SECONDES_MAX}")
        return valeur

    @model_validator(mode="after")
    def un_geste(self) -> Chargement:
        if (self.defiler is None) == (self.cliquer is None):
            raise ValueError("defiler: true ou cliquer: « sélecteur du bouton » : un seul des deux")
        return self


_RE_NOM_ENTETE = re.compile(r"^[A-Za-z0-9!#$%&'*+.^_`|~-]+$")
_RE_NOM_IDENTIFIANT = re.compile(r"^(authorization|proxy-authorization|cookie|set-cookie)$")
_RE_NOM_SECRET = re.compile(r"auth|api-?key|token|session|secret|password|passwd|credential|jwt", re.IGNORECASE)
_RE_COOKIE_SESSION = re.compile(r"sess|(^|[_-])sid($|[_-])|auth|login|jwt|access|refresh|remember|passw", re.IGNORECASE)
ENTETE_VALEUR_MAX = 2000
STATUTS_DE_FIN_PERMIS = (403, 404, 410)  # un site qui refuse ou ignore la page qui n'existe pas


class ReleveEntete(_Modele):
    """Un en-tête dont la valeur est relevée sur la page de départ à chaque passe (un jeton change d'une visite à
    l'autre : il n'est jamais écrit dans la recette). Une seule source : `script` + `cle` (valeur d'une clé du JSON d'un
    script de la page), `selecteur` + `attribut` (attribut d'un élément), `cookie` (cookie posé par la page, jamais un
    cookie de session) ou `motif` (groupe 1 d'une expression régulière sur le HTML). `page` : le type de page qui
    sert de départ (sinon le premier départ de la recette). `adresse` : l'adresse de la page où le relever, quand elle
    n'est pas un départ (une API appelée par le script d'une page : la page est lue pour son jeton, pas récoltée)."""

    page: str | None = None
    adresse: str | None = None
    script: str | None = None
    cle: str | None = None
    selecteur: str | None = None
    attribut: str | None = None
    cookie: str | None = None
    motif: str | None = None

    @field_validator("selecteur")
    @classmethod
    def selecteur_lisible(cls, valeur: str | None) -> str | None:
        return None if valeur is None else _css_valide(valeur)

    @field_validator("cle")
    @classmethod
    def cle_lisible(cls, valeur: str | None) -> str | None:
        if valeur is not None:
            analyser_chemin(valeur)
        return valeur

    @field_validator("motif")
    @classmethod
    def motif_lisible(cls, valeur: str | None) -> str | None:
        return None if valeur is None else _motif_valide(valeur, "d'en-tête")

    @field_validator("adresse")
    @classmethod
    def adresse_http(cls, valeur: str | None) -> str | None:
        if valeur is not None and urlsplit(valeur).scheme not in ("http", "https"):
            raise ValueError("adresse : une adresse http ou https")
        return valeur

    @model_validator(mode="after")
    def une_source(self) -> ReleveEntete:
        sources = [
            nom
            for nom, presente in (
                ("script", self.script is not None or self.cle is not None),
                ("selecteur", self.selecteur is not None or self.attribut is not None),
                ("cookie", self.cookie is not None),
                ("motif", self.motif is not None),
            )
            if presente
        ]
        if len(sources) != 1:
            raise ValueError("source : une seule parmi script+cle, selecteur+attribut, cookie ou motif")
        if (self.script is None) != (self.cle is None) and sources == ["script"]:
            raise ValueError("source : script et cle vont ensemble")
        if (self.selecteur is None) != (self.attribut is None) and sources == ["selecteur"]:
            raise ValueError("source : selecteur et attribut vont ensemble")
        if self.cookie is not None and _RE_COOKIE_SESSION.search(self.cookie):
            raise ValueError(f"cookie « {self.cookie} » : un cookie de session ou de compte ne sert pas de source")
        return self


class TypePage(_Modele):
    url: str
    reponse: Literal["html", "json"] = "html"  # `json` : le corps de la réponse est du JSON (une API), pas une page
    post: PostJson | None = None  # une API en POST JSON : le corps de la requête, écrit ici
    requis: str | None = None
    attendre: str | None = None
    chargement: Chargement | None = None  # défilement infini ou bouton « voir plus » (page rendue)
    revisiter: str | None = None
    # En-têtes envoyés avec chaque lecture de ce type (moteur http) : une valeur fixe (`referer`) ou un relevé sur la
    # page de départ à chaque passe (`ReleveEntete`). Jamais d'en-tête d'identification d'un compte.
    entetes: dict[str, str | ReleveEntete] = {}
    # Statuts qui disent « plus de page » (le site refuse la page qui n'existe pas) : la suite s'arrête, sans alerte.
    statuts_de_fin: list[int] = []
    enregistrements: list[RegleEnregistrement] = []
    suivre: list[RegleSuivre] = []

    @field_validator("url")
    @classmethod
    def url_lisible(cls, valeur: str) -> str:
        return _motif_valide(valeur, "d'adresse de page")

    @field_validator("entetes")
    @classmethod
    def entetes_permis(cls, valeur: dict[str, str | ReleveEntete]) -> dict[str, str | ReleveEntete]:
        for nom, contenu in valeur.items():
            if not _RE_NOM_ENTETE.match(nom):
                raise ValueError(f"nom d'en-tête « {nom} » invalide (lettres, chiffres et - _ seulement)")
            if _RE_NOM_IDENTIFIANT.match(nom.lower()):
                raise ValueError(f"en-tête « {nom} » : un en-tête d'identification d'un compte n'est jamais écrit ici")
            if isinstance(contenu, str):
                if _RE_NOM_SECRET.search(nom):
                    raise ValueError(
                        f"en-tête « {nom} » : jeton, clé ou session : pas en clair (identification) ; "
                        "le relever sur la page de départ ({script, cle}, {cookie}, …)"
                    )
                if not contenu.strip() or len(contenu) > ENTETE_VALEUR_MAX or re.search(r"[\r\n\x00]", contenu):
                    raise ValueError(f"en-tête « {nom} » : valeur vide, trop longue ou sur plusieurs lignes")
        return valeur

    @field_validator("statuts_de_fin")
    @classmethod
    def statuts_de_fin_permis(cls, valeur: list[int]) -> list[int]:
        mauvais = [s for s in valeur if s not in STATUTS_DE_FIN_PERMIS]
        if mauvais:
            raise ValueError(
                f"statuts_de_fin : seulement {', '.join(map(str, STATUTS_DE_FIN_PERMIS))} (reçu {mauvais})"
            )
        return valeur

    @field_validator("requis", "attendre")
    @classmethod
    def selecteur_lisible(cls, valeur: str | None) -> str | None:
        return None if valeur is None else _css_valide(valeur)

    @field_validator("revisiter")
    @classmethod
    def revisiter_lisible(cls, valeur: str | None) -> str | None:
        if valeur is not None and not re.fullmatch(r"toujours|jamais|\d+j", valeur):
            raise ValueError("revisiter : toujours, jamais ou un nombre de jours (7j)")
        return valeur

    @model_validator(mode="after")
    def revisiter_par_defaut(self) -> TypePage:
        if self.revisiter is None:
            self.revisiter = "toujours" if self.suivre else "jamais"
        return self


SITEMAP_ROBOTS = "robots"  # `sitemap: robots` : les lignes `Sitemap:` du robots.txt du site


class Depart(_Modele):
    """Un départ : une adresse (`url`) ou un sitemap (`sitemap`). Un sitemap donne d'un coup les adresses d'un site avec
    leur date de modification (`sitemap.py`) : chacune garde le `type` du départ, si son chemin et ses paramètres
    correspondent à `filtre`. `sitemap: robots` : les lignes `Sitemap:` du robots.txt de `site` (l'origine du site,
    obligatoire alors). `depuis_lastmod` : à une passe suivante, une adresse dont le `lastmod` n'a pas changé n'est pas
    relue. `fichiers_max` : le plafond de fichiers de sitemap lus pour ce départ."""

    url: str | None = None
    sitemap: str | None = None
    type: str
    filtre: str | None = None
    depuis_lastmod: bool = False
    site: str | None = None
    fichiers_max: int = FICHIERS_MAX

    @field_validator("filtre")
    @classmethod
    def filtre_lisible(cls, valeur: str | None) -> str | None:
        return None if valeur is None else _motif_valide(valeur, "de filtre d'adresses")

    @field_validator("fichiers_max")
    @classmethod
    def fichiers_positifs(cls, valeur: int) -> int:
        if not 1 <= valeur <= 1000:
            raise ValueError("fichiers_max : entre 1 et 1000")
        return valeur

    @model_validator(mode="after")
    def une_adresse_ou_un_sitemap(self) -> Depart:
        if (self.url is None) == (self.sitemap is None):
            raise ValueError("un départ a url (une adresse) OU sitemap (un sitemap, ou « robots »), pas les deux")
        if self.sitemap is None:
            for cle in ("filtre", "depuis_lastmod", "site"):
                if getattr(self, cle) not in (None, False):
                    raise ValueError(f"{cle} n'a de sens qu'avec sitemap")
            if self.fichiers_max != FICHIERS_MAX:
                raise ValueError("fichiers_max n'a de sens qu'avec sitemap")
        elif (self.sitemap == SITEMAP_ROBOTS) != (self.site is not None):
            raise ValueError("site (l'origine du site) va avec sitemap: robots, et seulement avec lui")
        return self


class Robots(_Modele):
    """`agent` : le nom sous lequel les règles de robots.txt sont lues (jamais envoyé au site). `user_agent` : l'en-tête
    `User-Agent` de la lecture ; sans lui, celui de Chrome (le client HTTP de Wisp), sans rien de propre à Wisp.
    `cache_h` : combien d'heures un robots.txt lu
    est gardé sur disque (de 1 à 168). `proxy` : la sortie réseau de la lecture de robots.txt (`http://hote:port`,
    jamais un proxy d'identité) ; sans lui, la lecture sort directement (même adresse IP que la récolte)."""

    agent: str = "wisp"
    respecter: bool = (
        False  # vrai : pages interdites et `Crawl-delay` strict, comme `--robots` (sinon robots.txt ignoré)
    )
    user_agent: str | None = None
    cache_h: int = CACHE_H_DEFAUT
    proxy: str | None = None

    @field_validator("user_agent")
    @classmethod
    def user_agent_non_vide(cls, valeur: str | None) -> str | None:
        return controler_user_agent(valeur)

    @field_validator("cache_h")
    @classmethod
    def cache_borne(cls, valeur: int) -> int:
        return controler_cache_h(valeur)

    @field_validator("proxy")
    @classmethod
    def proxy_http(cls, valeur: str | None) -> str | None:
        return controler_proxy(valeur)


class PorteEntree(_Modele):
    """Un défi qui se valide seul est attendu SANS AUCUNE action, `attendre_s` secondes au plus : à la première page
    de la passe ; en cours de passe (un laissez-passer qui expire) seulement si `repassages_max` > 0, au plus
    `repassages_max` fois et jamais moins de `ecart_min_s` secondes après le passage précédent (entrée comprise).
    `duree_s` (facultative, I6) : combien de temps le site laisse passer un visiteur connu sans redemander le défi ;
    avec une identité persistante, le même défi revenu avant cette durée est une alerte (le site ne la reconnaît
    plus)."""

    attendre_s: float
    repassages_max: int = 0  # 0 : un défi en cours de passe arrête toujours
    ecart_min_s: float = 300.0
    duree_s: float | None = None  # durée pendant laquelle le site ne redemande pas le défi à un visiteur connu

    @field_validator("attendre_s")
    @classmethod
    def positif(cls, valeur: float) -> float:
        if valeur <= 0:
            raise ValueError("attendre_s : un nombre de secondes positif")
        return valeur

    @field_validator("repassages_max")
    @classmethod
    def repassages_positifs(cls, valeur: int) -> int:
        if valeur < 0:
            raise ValueError("repassages_max : un entier, au moins 0 (0 = jamais)")
        return valeur

    @field_validator("duree_s")
    @classmethod
    def duree_positive(cls, valeur: float | None) -> float | None:
        if valeur is not None and valeur <= 0:
            raise ValueError("duree_s : un nombre de secondes positif")
        return valeur

    @field_validator("ecart_min_s")
    @classmethod
    def ecart_positif(cls, valeur: float) -> float:
        if valeur < 0:
            raise ValueError("ecart_min_s : un nombre de secondes, au moins 0")
        return valeur


class Bornes(_Modele):
    pages_max: int | None = None
    par_type: dict[str, int] = {}
    # Sauts maximum depuis une page de `depart` (0) : une page de cette profondeur est lue, ses liens ne sont pas mis en
    # file. `None` : aucune borne.
    profondeur: int | None = None

    @field_validator("profondeur")
    @classmethod
    def profondeur_positive(cls, valeur: int | None) -> int | None:
        if valeur is not None and valeur < 0:
            raise ValueError("profondeur : au moins 0")
        return valeur

    @field_validator("pages_max")
    @classmethod
    def pages_max_positif(cls, valeur: int | None) -> int | None:
        if valeur is not None and valeur < 1:
            raise ValueError("pages_max : au moins 1")
        return valeur


class Renouvellement(_Modele):
    """Récolte partagée entre identités (`--identites`) : remplacer une identité bannie ou retirée (usée) par une
    identité neuve, au plus `max` fois par récolte (`--renouveler N` fixe `max` en ligne de commande).

    `prefixe` : le début du nom des identités neuves (`<prefixe>-1`, `<prefixe>-2`…) ; sans lui, le nom de la recette.
    `proxys` : des noms de fichiers `proxy.json` (dans `<identités>/proxys/`), donnés dans l'ordre, un par identité
    neuve et jamais deux fois le même serveur et utilisateur ; sans liste, une identité neuve n'a pas de proxy.
    `seuil_usure` : le score d'usure (`usure.py`) à partir duquel une identité est retirée avant d'être bannie ; sans
    lui, celui par défaut."""

    max: int = Field(ge=0)
    prefixe: str | None = None
    proxys: list[str] = []
    seuil_usure: float | None = None

    @field_validator("prefixe")
    @classmethod
    def prefixe_valide(cls, valeur: str | None) -> str | None:
        if valeur is not None and not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,35}", valeur):
            raise ValueError(
                "prefixe : minuscules, chiffres et tirets, 36 caractères au plus, commence par une lettre ou un chiffre"
            )
        return valeur

    @field_validator("proxys")
    @classmethod
    def proxys_nommes(cls, valeur: list[str]) -> list[str]:
        for nom in valeur:
            if not isinstance(nom, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}", nom):
                raise ValueError(f"proxys : « {nom} » n'est pas un nom de fichier simple (lettres, chiffres, . _ -)")
        if len(set(valeur)) != len(valeur):
            raise ValueError("proxys : un fichier nommé deux fois")
        return valeur

    @field_validator("seuil_usure")
    @classmethod
    def seuil_positif(cls, valeur: float | None) -> float | None:
        if valeur is not None and valeur <= 0:
            raise ValueError("seuil_usure : un nombre positif")
        return valeur


_PROTECTIONS_DECLAREES = ("ouverte", "legere", "moderee", "forteresse")


class SourceDeclaree(_Modele):
    """Une source déclarée dans la recette (`sources:`) : plusieurs sources pour les mêmes données.

    `nom` (unique dans la recette), `recette` (le fichier YAML de cette source, relatif à cette recette ou absolu),
    `hote` (son hôte exact, celui que le budget de volume compte), `protection` **déclarée** (jamais devinée :
    `ouverte`, `legere`, `moderee`, `forteresse`, ou 0 à 3), `cout` (relatif, ≥ 0 ; 1 par défaut), `champs`
    (ceux qu'elle couvre ; vide = tous) et `plafond` (le volume de pages par hôte dans la fenêtre ; absent =
    aucun plafond). Aucune valeur n'est déduite d'un site : la recette dit ce que l'opérateur déclare
    (`docs/conception-multi-source-2026-12-08.md` § 5 et § 7, `wisp.multisource.SourceDecl`)."""

    nom: str
    recette: str
    hote: str
    protection: str  # validée ci-dessous : ouverte, legere, moderee ou forteresse (ou 0 à 3)
    cout: float = 1.0
    champs: list[str] = []
    plafond: int | None = None

    @field_validator("nom")
    @classmethod
    def nom_non_vide(cls, valeur: str) -> str:
        if not valeur.strip():
            raise ValueError("nom : un texte non vide attendu")
        return valeur.strip()

    @field_validator("recette")
    @classmethod
    def recette_non_vide(cls, valeur: str) -> str:
        if not valeur.strip():
            raise ValueError("recette : le fichier YAML d'une recette attendu")
        return valeur.strip()

    @field_validator("hote")
    @classmethod
    def hote_exact(cls, valeur: str) -> str:
        hote = valeur.strip().lower()
        if not hote:
            raise ValueError("hote : un nom d'hôte attendu")
        if "*" in hote:
            raise ValueError("hote : un hôte exact attendu (sans joker : le budget compte un hôte)")
        defaut = controler_motif(hote)
        if defaut:
            raise ValueError(f"hote : {defaut}")
        return hote

    @field_validator("protection", mode="before")
    @classmethod
    def protection_declaree(cls, valeur: Any) -> str:
        """La protection est **déclarée** (ouverte, legere, moderee ou forteresse, ou 0 à 3), jamais devinée."""
        if isinstance(valeur, bool):
            raise ValueError("protection : ouverte, legere, moderee ou forteresse (ou 0 à 3)")
        if isinstance(valeur, int):
            if 0 <= valeur <= 3:
                return _PROTECTIONS_DECLAREES[valeur]
            raise ValueError(f"protection {valeur} : un entier de 0 à 3")
        if isinstance(valeur, str):
            nom = "".join(
                c for c in unicodedata.normalize("NFD", valeur.strip().lower()) if unicodedata.category(c) != "Mn"
            )
            if nom in _PROTECTIONS_DECLAREES:
                return nom
        raise ValueError("protection : ouverte, legere, moderee ou forteresse (ou 0 à 3)")

    @field_validator("cout", mode="before")
    @classmethod
    def cout_relatif(cls, valeur: Any) -> float:
        if isinstance(valeur, bool):
            raise ValueError("cout : un nombre positif ou nul attendu")
        try:
            cout = float(valeur)
        except (TypeError, ValueError) as erreur:
            raise ValueError("cout : un nombre positif ou nul attendu") from erreur
        if not math.isfinite(cout) or cout < 0:
            raise ValueError("cout : un nombre positif ou nul attendu")
        return cout

    @field_validator("champs", mode="before")
    @classmethod
    def champs_nommes(cls, valeur: Any) -> list[str]:
        if valeur is None:
            return []
        if not isinstance(valeur, list) or not all(isinstance(c, str) and c.strip() for c in valeur):
            raise ValueError("champs : une liste de noms de champ (texte non vide)")
        return [c.strip() for c in valeur]

    @field_validator("plafond", mode="before")
    @classmethod
    def plafond_positif(cls, valeur: Any) -> int | None:
        if valeur is None:
            return None
        if isinstance(valeur, bool) or not isinstance(valeur, int) or valeur <= 0:
            raise ValueError("plafond : un entier positif")
        return valeur


class Recette(_Modele):
    recette: Literal[1]
    nom: str
    autorisation: str | None = None
    moteur: Literal["http", "navigateur", "auto"] = "http"  # `auto` : escalade (escalade.py)
    hotes: list[str]
    depart: list[Depart]
    variables: dict[str, str] = {}
    parametres_ignores: list[str] = []
    rythme: str | dict[str, Any] | None = None  # `libre`, `prudent`, `normal`, `rapide` ou le détail (rythme.py)
    # `humaine` (défaut) : pages lues à la façon d'un visiteur (`lecture.py`). `reduite` : durées de page courtes, à
    # choisir quand le profil du site ne montre aucune protection ; jamais décidé par Wisp.
    flanerie: Literal["humaine", "reduite"] = "humaine"
    # Pages lues en parallèle (moteur `http` seulement) : 1 = une par une, comme toujours. Le `rythme` règle toujours le
    # départ de chaque requête ; un 429 ou 503 ramène à 1 pour le reste de la passe.
    concurrence: int = 1
    # Transport du cran HTTP (moteurs `http` et `auto`) : `empreinte` (défaut, comme toujours) rejoue la poignée de
    # Chrome ; `nu` lit par un client HTTP simple, plus rapide, écrit par la commande seulement quand le profil n'a vu
    # aucune protection. Au premier refus le moteur monte à l'empreinte pour toute la passe (`transport.py`).
    transport: Literal["nu", "empreinte"] = "empreinte"
    # Le magasin de CA de la vérification TLS du cran HTTP (`magasins.py`) : un fichier PEM nommé, sinon
    # `WISP_CAFILE`, sinon celui du venv (`certifi`). Jamais un moyen de couper la vérification : un site correct
    # dont la racine manque au magasin de `curl_cffi` se lit quand ce magasin le nomme.
    cafile: str | None = None
    # Moteur `auto` : une montée due à un contenu vide, sans protection vue, ne vaut que pour le type de page concerné
    # (`escalade.py`). `false` : le cran atteint vaut pour toute la passe, comme avant.
    niveau_par_type: bool = True
    robots: Robots = Robots()
    porte_entree: PorteEntree | None = None
    bornes: Bornes = Bornes()
    renouvellement: Renouvellement | None = None  # récolte partagée : remplacer les identités tombées (voir la classe)
    # À une passe suivante, une page relue est demandée avec `If-None-Match` / `If-Modified-Since` (moteurs `http` et
    # `auto`, cran rapide) : le serveur répond 304 sans corps si elle n'a pas changé. `false` coupe le mécanisme.
    conditionnel: bool = True
    # Défis (reglage_defis.py) : cliquer la case d'un défi (vrai par défaut, sur toute cible) ; sinon, laisser une
    # personne le résoudre dans la fenêtre visible (`intervention_humaine`, `attente_humain_s` au plus).
    resoudre_defis: bool = True
    intervention_humaine: bool = False
    attente_humain_s: float = ATTENTE_HUMAIN_DEFAUT_S
    # Règles de mémoire (`memoire.regles` : cran de départ, ralentissement), éteintes par défaut. `--cerveau` et
    # `--sans-cerveau` l'emportent sur cette clé (ligne de commande > recette > défaut).
    cerveau: bool = False
    # Plusieurs sources pour les mêmes données : `sources:` déclare au moins deux sources (nom, recette, hôte,
    # protection déclarée, coût, champs, plafond). Vide (défaut) : la recette ne change pas. `wisp recolte lancer`
    # joue une recette seule comme avant ; quand elle déclare `sources:`, la même commande joue toutes ses sources
    # en une seule fois (`boucle.lancer_sources`, budget par hôte partagé) —
    # `docs/conception-multi-source-2026-12-08.md` § 5 et § 7.
    sources: list[SourceDeclaree] = []
    pages: dict[str, TypePage]

    @field_validator("attente_humain_s")
    @classmethod
    def attente_positive(cls, valeur: float) -> float:
        return controler_attente_humain(valeur)

    @field_validator("nom")
    @classmethod
    def nom_de_dossier(cls, valeur: str) -> str:
        if not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", valeur):
            raise ValueError("nom court en minuscules, chiffres, - et _ (il sert de dossier de sortie)")
        return valeur

    @field_validator("hotes")
    @classmethod
    def hotes_non_vides(cls, valeur: list[str]) -> list[str]:
        if not valeur or any(not h.strip() for h in valeur):
            raise ValueError("hotes : au moins un hôte, sans élément vide")
        for hote in valeur:
            defaut = controler_motif(hote)
            if defaut:
                raise ValueError(f"hotes : {defaut}")
        return [h.strip().lower() for h in valeur]

    @field_validator("depart")
    @classmethod
    def depart_non_vide(cls, valeur: list[Depart]) -> list[Depart]:
        if not valeur:
            raise ValueError("depart : au moins une adresse de départ")
        return valeur

    @field_validator("variables")
    @classmethod
    def variables_nommees(cls, valeur: dict[str, str]) -> dict[str, str]:
        for nom in valeur:
            if not re.fullmatch(r"\w+", str(nom)):
                raise ValueError(f"nom de variable « {nom} » : lettres, chiffres et _")
        return valeur

    @field_validator("concurrence")
    @classmethod
    def concurrence_bornee(cls, valeur: int) -> int:
        if not 1 <= valeur <= CONCURRENCE_MAX:
            raise ValueError(f"concurrence : de 1 à {CONCURRENCE_MAX} pages à la fois")
        return valeur

    @field_validator("rythme")
    @classmethod
    def rythme_lisible(cls, valeur: Any) -> Any:
        if isinstance(valeur, str) and valeur not in NOMS_DE_RYTHME:
            raise ValueError(f"rythme : {', '.join(NOMS_DE_RYTHME)}, ou le détail sous forme de tableau")
        if isinstance(valeur, dict):
            if "comportement" in valeur:  # acceptée puis ignorée jusqu'ici : le moteur navigateur n'a pas ce réglage
                raise ValueError(
                    "rythme : la clé « comportement » ne règle rien (le moteur navigateur garde toujours les "
                    "gestes humains) : à retirer"
                )
            inconnues = sorted(set(valeur) - CLES_RYTHME)
            if inconnues:
                raise ValueError(
                    f"rythme : clé inconnue « {inconnues[0]} » (admises : {', '.join(sorted(CLES_RYTHME))})"
                )
        return valeur

    @field_validator("sources")
    @classmethod
    def sources_declarees(cls, valeur: list[SourceDeclaree]) -> list[SourceDeclaree]:
        if not valeur:
            return valeur
        if len(valeur) < 2:
            raise ValueError("sources : au moins deux sources sont nécessaires")
        noms = [source.nom for source in valeur]
        if len(set(noms)) != len(noms):
            double = next(nom for nom in noms if noms.count(nom) > 1)
            raise ValueError(f"sources : nom « {double} » donné deux fois")
        return valeur

    @field_validator("pages")
    @classmethod
    def pages_nommees(cls, valeur: dict[str, TypePage]) -> dict[str, TypePage]:
        if not valeur:
            raise ValueError("pages : au moins un type de page")
        for nom in valeur:
            if not _RE_IDENTIFIANT.match(str(nom)):
                raise ValueError(f"nom de type de page « {nom} » : minuscules, chiffres et _")
        return valeur


@dataclass(frozen=True)
class _Faute:
    chemin: tuple[str | int, ...]
    message: str
    plein: bool = False  # vrai : afficher le chemin en entier, même si la clé n'existe pas dans le fichier


def _controles_reponse(nom: str, page: TypePage) -> list[_Faute]:
    """Un type `reponse: json` ne lit que du JSON, un type HTML que du HTML : chaque combinaison fautive est refusée à
    la clé qui la porte."""
    fautes: list[_Faute] = []
    json_ = page.reponse == "json"
    if page.post is not None and not json_:
        fautes.append(_Faute(("pages", nom, "post"), "post n'a de sens qu'avec reponse: json (une API)"))
    if json_:
        for cle in ("requis", "attendre"):
            if getattr(page, cle) is not None:
                fautes.append(
                    _Faute(
                        ("pages", nom, cle),
                        f"{cle} n'a pas de sens avec reponse: json : le contenu attendu est un JSON valide qui "
                        "donne au moins un élément",
                    )
                )
    for i, regle in enumerate(page.enregistrements):
        if regle.source_json is None:
            if json_:
                fautes.append(
                    _Faute(
                        ("pages", nom, "enregistrements", i),
                        "un type reponse: json ne lit que du JSON : ajouter json: {bloc: reponse, elements: …}",
                        plein=True,
                    )
                )
            continue
        if json_ and regle.source_json.bloc != BLOC_REPONSE:
            fautes.append(
                _Faute(
                    ("pages", nom, "enregistrements", i, "json", "bloc"),
                    f"un type reponse: json lit le bloc « {BLOC_REPONSE} » (le corps de la réponse), pas "
                    f"« {regle.source_json.bloc} »",
                    plein=True,
                )
            )
        if not json_ and regle.source_json.bloc == BLOC_REPONSE:
            fautes.append(
                _Faute(
                    ("pages", nom, "enregistrements", i, "json", "bloc"),
                    f"le bloc « {BLOC_REPONSE} » (le corps de la réponse) demande reponse: json sur ce type de page",
                    plein=True,
                )
            )
    for i, regle in enumerate(page.suivre):
        if json_ and regle.liens is not None:
            fautes.append(
                _Faute(
                    ("pages", nom, "suivre", i, "liens"),
                    "des liens CSS ne se lisent pas dans une réponse JSON : utiliser json: « chemin » "
                    "(le type est reponse: json)",
                    plein=True,
                )
            )
        if not json_ and regle.chemin_json is not None and regle.bloc is None:
            fautes.append(
                _Faute(
                    ("pages", nom, "suivre", i, "json"),
                    "json lit l'adresse suivante dans une réponse JSON (reponse: json) ou, sur une page HTML, dans le "
                    "JSON embarqué que bloc désigne (next_data…) : ajouter bloc",
                    plein=True,
                )
            )
        if json_ and regle.bloc is not None:
            fautes.append(
                _Faute(
                    ("pages", nom, "suivre", i, "bloc"),
                    "bloc désigne le JSON embarqué d'une page HTML : une réponse JSON se lit sans bloc",
                    plein=True,
                )
            )
        if json_ and regle.suite is not None and regle.suite.bloc is not None:
            fautes.append(
                _Faute(
                    ("pages", nom, "suivre", i, "suite", "bloc"),
                    "bloc désigne le JSON embarqué d'une page HTML : une réponse JSON se lit sans bloc",
                    plein=True,
                )
            )
        if not json_ and regle.suite is not None:
            s = regle.suite
            lit_un_json = s.jeton or s.tant_que or s.dernier or s.total
            if s.jeton or (lit_un_json and s.bloc is None):
                fautes.append(
                    _Faute(
                        ("pages", nom, "suivre", i, "suite"),
                        "sur une page HTML, suite avance un numéro (premier, pas) et s'arrête au premier lot sans "
                        "enregistrement ; tant_que, dernier et total lisent le JSON embarqué de la page quand bloc le "
                        "désigne (next_data…), sinon une réponse JSON (reponse: json) ; jeton demande reponse: json",
                        plein=True,
                    )
                )
    return fautes


def _controles_croises(recette: Recette, *, sans_autorisation: bool = False) -> list[_Faute]:
    """Ce que la validation clé par clé ne voit pas : renvois d'un type à l'autre, hôtes, variables.
    `sans_autorisation` : godmode n'exige pas la ligne `autorisation` ; tout le reste est contrôlé."""
    fautes: list[_Faute] = []
    if not recette.autorisation and not sans_autorisation:
        for i, hote in enumerate(recette.hotes):
            if not _est_local(hote):
                fautes.append(_Faute(("hotes", i), f"autorisation obligatoire : l'hôte « {hote} » n'est pas local"))
    for i, depart in enumerate(recette.depart):
        cle, adresse = ("url", depart.url) if depart.url is not None else ("sitemap", depart.sitemap)
        if cle == "sitemap" and adresse == SITEMAP_ROBOTS:
            cle, adresse = "site", depart.site
        morceaux = urlsplit(adresse or "")
        if morceaux.scheme not in ("http", "https") or not morceaux.hostname:
            fautes.append(_Faute(("depart", i, cle), f"adresse http(s) complète attendue, reçu « {adresse} »"))
        elif not correspond(morceaux.hostname, recette.hotes):
            fautes.append(
                _Faute(("depart", i, cle), f"l'hôte « {morceaux.hostname} » n'est pas dans hotes ({recette.hotes})")
            )
        if depart.type not in recette.pages:
            fautes.append(_Faute(("depart", i, "type"), f"type de page « {depart.type} » absent de pages"))
    if recette.concurrence > 1 and recette.moteur != "http":
        fautes.append(
            _Faute(
                ("concurrence",),
                "concurrence : plusieurs pages à la fois demande le moteur http (un navigateur ou l'escalade `auto` "
                "garde un état d'une page à l'autre)",
            )
        )
    for type_page in recette.bornes.par_type:
        if type_page not in recette.pages:
            fautes.append(_Faute(("bornes", "par_type", type_page), "type de page absent de pages"))
    for nom, page in recette.pages.items():
        fautes += _controles_reponse(nom, page)
        if page.chargement is not None:
            if page.reponse == "json":
                fautes.append(
                    _Faute(("pages", nom, "chargement"), "chargement n'a pas de sens avec reponse: json (pas de page)")
                )
            elif recette.moteur != "navigateur":
                fautes.append(
                    _Faute(
                        ("pages", nom, "chargement"),
                        "chargement demande le moteur navigateur (il défile ou clique dans une vraie page)",
                    )
                )
            if page.chargement.element is None and page.requis is None:
                fautes.append(
                    _Faute(
                        ("pages", nom, "chargement", "element"),
                        "chargement a besoin de element (le sélecteur des éléments à compter) ou de requis sur le type",
                    )
                )
        if page.post is not None and recette.moteur == "navigateur":
            fautes.append(
                _Faute(
                    ("pages", nom, "post"),
                    "post demande le moteur http ou auto : un navigateur ne rappelle pas une API",
                )
            )
        for i, regle in enumerate(page.suivre):
            if regle.vers not in recette.pages:
                fautes.append(
                    _Faute(
                        ("pages", nom, "suivre", i, "vers"),
                        f"type de page « {regle.vers} » absent de pages (connus : {', '.join(recette.pages)})",
                    )
                )
            if regle.garder_si is not None:
                for variable in _RE_VARIABLE.findall(regle.garder_si.contient):
                    if variable not in recette.variables:
                        fautes.append(
                            _Faute(
                                ("pages", nom, "suivre", i, "garder_si", "contient"),
                                f"variable « {variable} » non déclarée dans variables",
                            )
                        )
    return fautes


_TYPES_PYDANTIC = {
    "string_type": "un texte est attendu",
    "int_type": "un entier est attendu",
    "float_type": "un nombre est attendu",
    "bool_type": "vrai ou faux est attendu",
    "list_type": "une liste est attendue",
    "dict_type": "un tableau (clé: valeur) est attendu",
    "model_type": "un tableau (clé: valeur) est attendu",
    "too_short": "ne peut pas être vide",
}


def _faute_pydantic(erreur: Mapping[str, Any]) -> _Faute:
    chemin = tuple(erreur["loc"])
    genre = erreur["type"]
    if genre == "extra_forbidden":
        return _Faute(chemin, "clé inconnue", plein=True)
    if genre == "missing":
        return _Faute(chemin, "clé obligatoire absente", plein=True)
    if genre == "literal_error":
        return _Faute(chemin, f"valeur admise : {erreur['ctx']['expected']}")
    if genre == "value_error":
        return _Faute(chemin, str(erreur["msg"]).removeprefix("Value error, "))
    return _Faute(chemin, _TYPES_PYDANTIC.get(genre, str(erreur["msg"])))


def _ligne(racine: yaml.Node | None, chemin: Iterable[str | int]) -> tuple[int | None, int]:
    """Ligne (à partir de 1) du dernier élément du chemin présent dans le fichier, et combien d'éléments existent."""
    noeud = racine
    ligne = None if racine is None else racine.start_mark.line + 1
    trouves = 0
    for etape in chemin:
        if isinstance(noeud, yaml.MappingNode) and isinstance(etape, str):
            suivant = next(((k, v) for k, v in noeud.value if getattr(k, "value", None) == etape), None)
            if suivant is None:
                break
            ligne, noeud = suivant[0].start_mark.line + 1, suivant[1]
        elif isinstance(noeud, yaml.SequenceNode) and isinstance(etape, int) and etape < len(noeud.value):
            noeud = noeud.value[etape]
            ligne = noeud.start_mark.line + 1
        else:
            break
        trouves += 1
    return ligne, trouves


def _chemin_texte(chemin: Iterable[str | int]) -> str:
    texte = ""
    for etape in chemin:
        texte += f"[{etape}]" if isinstance(etape, int) else (f".{etape}" if texte else str(etape))
    return texte


def _refus(source: str, fautes: list[_Faute], racine: yaml.Node | None) -> RecetteInvalide:
    lignes = [f"recette fautive ({source}) :"]
    for faute in fautes:
        ligne, trouves = _ligne(racine, faute.chemin)
        chemin = faute.chemin if faute.plein else faute.chemin[:trouves]
        lieu = f" (ligne {ligne})" if ligne else ""
        lignes.append(f"  - {_chemin_texte(chemin) or '(racine)'}{lieu} : {faute.message}")
    return RecetteInvalide("\n".join(lignes))


class _ChargeurSansAlias(yaml.SafeLoader):
    """Chargeur sûr qui refuse les alias (`*nom`) : un petit fichier ne peut pas s'étendre en un objet énorme."""

    def compose_node(self, parent, index):
        if self.check_event(yaml.AliasEvent):
            raise yaml.YAMLError("alias YAML (*nom) refusés dans une recette")
        return super().compose_node(parent, index)


def niveaux_par_collection(recette: Recette) -> dict[str, tuple[str, ...]]:
    """Les collections lues à deux niveaux (la liste puis la fiche, `fusion`) : les types de page qui y écrivent. Une
    ligne n'est complète que lue par chacun d'eux. Une collection d'un seul type n'y figure pas."""
    types: dict[str, list[str]] = {}
    for nom, page in recette.pages.items():
        for regle in page.enregistrements:
            if regle.fusion and nom not in types.setdefault(regle.collection, []):
                types[regle.collection].append(nom)
    return {collection: tuple(noms) for collection, noms in types.items() if len(noms) > 1}


def charger_yaml(source):
    return yaml.load(source, Loader=_ChargeurSansAlias)


def lire_texte(texte: str, source: str = "recette", *, sans_autorisation: bool = False) -> Recette:
    """Lit et contrôle le texte d'une recette. `RecetteInvalide` dit la clé, le chemin et la ligne fautifs.
    `sans_autorisation` : seul godmode le passe ; il ne crée aucune autorisation, il n'en exige pas."""
    try:
        brut = charger_yaml(texte)
        racine = yaml.compose(texte, Loader=yaml.SafeLoader)
    except yaml.YAMLError as erreur:
        marque = getattr(erreur, "problem_mark", None)
        lieu = f" (ligne {marque.line + 1})" if marque is not None else ""
        raise RecetteInvalide(
            f"recette illisible ({source}) : YAML invalide{lieu} : {getattr(erreur, 'problem', None) or erreur}"
        ) from erreur
    try:
        recette = Recette.model_validate(brut)
    except ValidationError as erreur:
        raise _refus(source, [_faute_pydantic(e) for e in erreur.errors()], racine) from erreur
    fautes = _controles_croises(recette, sans_autorisation=sans_autorisation)
    if fautes:
        raise _refus(source, fautes, racine)
    return recette


def lire(chemin: Path | str) -> Recette:
    """Lit et contrôle le fichier d'une recette."""
    chemin = Path(chemin)
    try:
        texte = chemin.read_text(encoding="utf-8")
    except OSError as erreur:
        raise RecetteInvalide(f"recette introuvable ou illisible : {chemin} ({erreur})") from erreur
    return lire_texte(texte, source=str(chemin))


# ═══ Extraction d'une page ═════════════════════════════════════════════════════════════════════


@dataclass(frozen=True)
class Lien:
    adresse: str  # absolue, sans fragment
    type: str  # type de page de la cible (`vers`)
    texte: str
    hors_motif: bool = (
        False  # donnée par le lien propre de l'élément (`RegleSuivre.hors_motif`) : lue même hors du motif
    )


@dataclass
class Enregistrement:
    collection: str
    cle: tuple[Any, ...]
    donnees: dict[str, Any]
    relocalises: tuple[str, ...] = ()  # champs `adaptatif` retrouvés par ressemblance : à signaler
    source: Literal["dom", "json"] = "dom"  # où la page a été lue : le DOM, ou un bloc JSON qu'elle embarque
    fusion: bool = False  # complète l'enregistrement de même clé au lieu de le remplacer (`RegleEnregistrement.fusion`)
    # Les champs lus par un chemin JSON dont la clé existe avec une valeur vide : la source ne les donne pas (jamais
    # une clé absente : le chemin peut être faux). Rien ne se remplit ; la ligne porte `_vide_dans_la_source`.
    vides_source: tuple[str, ...] = ()


@dataclass
class Resultat:
    """Ce que dit une page. `conforme` faux : l'adresse ou la page n'est pas celle du type attendu (rien n'est lu)."""

    enregistrements: list[Enregistrement] = field(default_factory=list)
    liens: list[Lien] = field(default_factory=list)
    alertes: list[str] = field(default_factory=list)
    conforme: bool = True
    hors_site: int = 0  # liens vers un hôte absent de `hotes` : écartés, comptés
    hors_site_hotes: dict[str, int] = field(default_factory=dict)  # les mêmes, par hôte
    # `suite` : la plus haute valeur que le paramètre peut prendre quand la réponse dit où finit la liste (`dernier`,
    # `total`) ; la lecture d'avance ne devine jamais au-delà.
    suites_max: dict[str, int] = field(default_factory=dict)

    @property
    def relocalisations(self) -> int:
        return sum(len(e.relocalises) for e in self.enregistrements)


def _nombre_hors_limites(brut: Any) -> bool:
    """Un nombre d'un bloc JSON que la page peut rendre hostile : `1e400` (lu comme `inf`), `NaN`, ou un entier qu'un
    `float` ne peut pas porter (`float()` lève alors `OverflowError`). Il n'est jamais lu ni exporté."""
    if isinstance(brut, bool) or not isinstance(brut, (int, float)):
        return False
    try:
        return not math.isfinite(float(brut))
    except OverflowError:
        return True


def _nettoyer(texte: str) -> str:
    return " ".join(texte.split()).replace(" ,", ",")  # comme `reperage._texte` : « A , B » est « A, B »


def chemin_et_parametres(adresse: str, ignores: Iterable[str] = ()) -> str:
    """Chemin et paramètres d'une adresse, sans les `ignores` : ce que le motif `url` d'un type de page compare."""
    morceaux = urlsplit(adresse)
    ignores = set(ignores)
    gardes = [p for p in morceaux.query.split("&") if p and p.split("=", 1)[0] not in ignores]
    return (morceaux.path or "/") + (f"?{'&'.join(gardes)}" if gardes else "")


_MILLIERS = " \u00a0\u202f"  # espace, espace insécable, espace fine insécable
_AVANT = r"(?:(?P<avant>[^\d\s,.+\-]+)\s*)?"  # ce qui précède le nombre ; seuls un symbole monétaire et un code passent
CHIFFRES_MAX = (
    30  # au-delà, un nombre écrit en texte est hostile (« 999…9 » vaut `inf`, 4 300 chiffres font lever `int`)
)
_RE_CODE_MONNAIE = re.compile(r"[A-Z]{3}")
_MOINS = str.maketrans({"−": "-", "–": "-", "‒": "-"})  # signe moins, demi-cadratin, tiret numérique
_APRES = r"(?:\s*[^\d\s,.+\-][^\d]*)?"  # une unité ou un symbole après le nombre (« km », « € »), sans chiffre
_RE_ENTIER = {
    "virgule": re.compile(rf"{_AVANT}([+-]?)(\d+(?:[{_MILLIERS}]\d{{3}})*){_APRES}"),
    "point": re.compile(rf"{_AVANT}([+-]?)(\d+(?:[{_MILLIERS},]\d{{3}})*){_APRES}"),
}
_RE_NOMBRE = {
    "virgule": re.compile(rf"{_AVANT}([+-]?)(\d{{1,3}}(?:[{_MILLIERS}.]\d{{3}})+|\d+)(?:,(\d+))?{_APRES}"),
    "point": re.compile(rf"{_AVANT}([+-]?)(\d{{1,3}}(?:[{_MILLIERS},]\d{{3}})+|\d+)(?:\.(\d+))?{_APRES}"),
}
_SEPARATEURS = {"virgule": f"[{_MILLIERS}.]", "point": f"[{_MILLIERS},]"}


def _avant_permis(avant: str | None) -> bool:
    """Ce qui précède le nombre : rien, des symboles monétaires (catégorie Unicode `Sc` : « £ », « € »), ou un code
    de 3 lettres majuscules (« EUR »). Tout autre texte (« Page 3 », « x12 ») n'est pas un montant."""
    if not avant:
        return True
    return _RE_CODE_MONNAIE.fullmatch(avant) is not None or all(unicodedata.category(c) == "Sc" for c in avant)


def _entier(valeur: str, decimale: str = "virgule") -> int | None:
    """« 401 500 € » → 401500. Un entier seulement : signe facultatif, chiffres, milliers par espace, unité après.

    Un symbole monétaire ou un code de 3 majuscules avant (« £12 », « EUR 12 ») et une unité après sont ignorés ;
    « − » et « – » valent « - ». Avec `decimale="point"`,
    la virgule sépare aussi les milliers (« 1,200 » → 1200). « 12,5 km », « 3-4 », « 1e3 », « 4 500,00 » ne sont
    pas des entiers : `None` (et une alerte de l'appelant).
    """
    trouve = _RE_ENTIER[decimale].fullmatch(valeur.translate(_MOINS))
    if trouve is None or not _avant_permis(trouve.group("avant")):
        return None
    signe, chiffres = trouve.group(2, 3)
    if sum(c.isdigit() for c in chiffres) > CHIFFRES_MAX:
        return None
    return int(signe + re.sub(f"[{_MILLIERS},]", "", chiffres))


def _nombre(valeur: str, decimale: str = "virgule") -> float | None:
    """« 142,6 km » → 142.6 ; « 1 234,5 » et « 1.234,5 » → 1234.5 ; avec `point` : « £1,234.56 » → 1234.56.

    Par défaut (`virgule`, convention française) la virgule est le séparateur décimal ; espace ou point séparent
    des milliers (groupes de 3 chiffres). Avec `point`, c'est l'inverse : le point est la virgule décimale, espace
    ou virgule séparent des milliers. Un symbole monétaire ou un code de 3 majuscules
    avant, une unité après, sont ignorés. Le mélange des
    deux conventions, un groupe de milliers mal formé (« 1,23 » en `point`) et la notation « 1e3 » sont ambigus ou
    contradictoires : `None` (et une alerte de l'appelant), jamais une valeur devinée.
    """
    trouve = _RE_NOMBRE[decimale].fullmatch(valeur.translate(_MOINS))
    if trouve is None or not _avant_permis(trouve.group("avant")):
        return None
    signe, entiere, fraction = trouve.group(2, 3, 4)
    if sum(c.isdigit() for c in entiere + (fraction or "")) > CHIFFRES_MAX:
        return None
    return float(signe + re.sub(_SEPARATEURS[decimale], "", entiere) + (f".{fraction}" if fraction else ""))


# `montant: premier` : le premier montant d'un texte qui en colle plusieurs (« 259,00 € 309,00 € -16% »). Il faut une
# unité ou un symbole (jamais « % ») collé ou séparé d'une espace après lui : sans cela, « 259 309 » serait lu comme un
# seul nombre à milliers, et « -16% » comme un montant.
_UNITE_PREMIER = r"\s*(?!%)[^\d\s,.+\-][^\d\s]*"
_RE_PREMIER = {
    (format, decimale): re.compile(f"(?P<tete>{motif.pattern.removesuffix(_APRES)}{_UNITE_PREMIER})")
    for format, motifs in (("entier", _RE_ENTIER), ("nombre", _RE_NOMBRE))
    for decimale, motif in motifs.items()
}


def _premier_montant(valeur: str, format: str, decimale: str) -> str | None:
    """Le texte du premier montant de `valeur` (nombre et son unité), ou None s'il n'y en a pas de sûr."""
    trouve = _RE_PREMIER[format, decimale].match(valeur.translate(_MOINS).strip())
    return trouve.group("tete") if trouve else None


_RE_DUREE = re.compile(r"(?:(\d+):)?(\d{1,2}):(\d{1,2}(?:[.,]\d+)?)")


def _duree_ms(valeur: str) -> int | None:
    """`9:58.7` → 598700 ; `1:02:03.4` → 3723400. Secondes < 60 ; minutes < 60 si des heures sont présentes."""
    trouve = _RE_DUREE.fullmatch(valeur)
    if trouve is None:
        return None
    heures, minutes, secondes = trouve.groups()
    secondes_dec = Decimal(secondes.replace(",", "."))
    if secondes_dec >= 60 or (heures is not None and int(minutes) >= 60):
        return None
    total = Decimal(heures or 0) * 3600 + Decimal(minutes) * 60 + secondes_dec
    return int((total * 1000).to_integral_value())


_CONVERSIONS = {"entier": _entier, "nombre": _nombre, "duree_ms": _duree_ms}


def _noeud(element: Element) -> Any:
    """Nœud lxml d'un `Element` (pour remonter les ancêtres et lire les cellules d'un tableau)."""
    return element._sel.root


def _cellules(ligne: Any) -> list[Any]:
    return [c for c in ligne if isinstance(c.tag, str) and c.tag in ("td", "th")]


def _element(noeud: Any) -> Element:
    return Element(Selector(root=noeud))


@dataclass
class _Portee:
    """Où se lisent les champs d'un enregistrement : la page, un bloc, ou une ligne de tableau."""

    contexte: Any  # Analyseur ou Element : tous deux ont `.elements(css)` ; None pour un élément de bloc JSON
    cellules: list[Element] | None = None
    entetes: list[str] | None = None
    element_json: Any = None  # la valeur du bloc JSON où les chemins `json` des champs se lisent


def _elements_json(valeur: Any, source: SourceJson) -> list[Any]:
    elements = [valeur] if source.elements is None else evaluer(valeur, source.elements)
    if source.dans is None:
        return elements
    return sous_elements(elements, source.dans)


class ContenuJson:
    """Le contenu attendu d'un type de page lu en JSON : `self(corps)` dit si le corps porte le bloc JSON attendu, avec
    au moins un élément. `reponse` : le type est `reponse: json`, le corps est du JSON et non une page (`blocage.juger`
    en tire un verdict `vide` qui n'escalade pas : un navigateur ne rend pas plus de JSON)."""

    def __init__(self, sources: list[SourceJson], reponse: bool) -> None:
        self.sources = sources
        self.reponse = reponse

    def __call__(self, html: str) -> bool:
        if not self.sources:  # un type `reponse: json` qui ne fait que suivre des liens : un JSON lisible suffit
            return lire_bloc(html, BLOC_REPONSE).trouve
        for source in self.sources:
            lecture = lire_bloc(html, source.bloc)
            if lecture.trouve and _elements_json(lecture.valeur, source):
                return True
        return False


def contenu_json(page: TypePage) -> ContenuJson | None:
    """Pour un type de page dont des enregistrements se lisent en JSON (ou dont la réponse est du JSON) : le contenu
    attendu (`ContenuJson`), un bloc JSON avec au moins un élément (`blocage.juger`). `None` sinon."""
    sources = [r.source_json for r in page.enregistrements if r.source_json is not None]
    if not sources and page.reponse != "json":
        return None
    return ContenuJson(sources, page.reponse == "json")


class _Lecteur:
    def __init__(self, recette: Recette, type_page: str, adresse: str, analyseur: Analyseur, html: str = "") -> None:
        self.recette = recette
        self.type = type_page
        self.adresse = adresse
        self.cible = chemin_et_parametres(adresse, recette.parametres_ignores)
        self.analyseur = analyseur
        self.html = html
        self.alertes: list[str] = []
        self.hors_site = 0
        self.hors_site_hotes: Counter[str] = Counter()
        self._relocalises: list[str] = []
        self._vides_source: list[str] = []
        self.nb_enregistrements = 0  # lus sur cette page : une page vide n'ouvre pas de suite (`Suite`)
        self.suites_max: dict[str, int] = {}

    def noter_hors_site(self, adresse: str) -> None:
        """Un lien vers un hôte hors de `hotes` : écarté, compté (au total, et par hôte)."""
        self.hors_site += 1
        self.hors_site_hotes[(urlsplit(adresse).hostname or "").lower()] += 1

    def alerter(self, message: str) -> None:
        if message not in self.alertes:
            self.alertes.append(message)

    def borner(self, texte: str, quoi: str) -> str:
        """Coupe à BORNE_TEXTE avant une recherche par motif (voir plus haut), avec une alerte."""
        if len(texte) <= BORNE_TEXTE:
            return texte
        self.alerter(f"{quoi} coupé à {BORNE_TEXTE} caractères avant la recherche du motif")
        return texte[:BORNE_TEXTE]

    # ── Enregistrements ─────────────────────────────────────────────────
    def enregistrements(self, regle: RegleEnregistrement) -> list[Enregistrement]:
        lus = []
        for portee in self._portees(regle):
            self._relocalises = []
            self._vides_source = []
            donnees = {nom: self._champ(champ, nom, regle, portee) for nom, champ in regle.champs.items()}
            cle = tuple(donnees[nom] for nom in regle.cle)
            vides = [nom for nom, valeur in zip(regle.cle, cle, strict=True) if valeur is None]
            if vides:
                self.alerter(f"enregistrement « {regle.collection} » ignoré : clé « {vides[0]} » sans valeur")
                continue
            source = "dom" if regle.source_json is None else "json"
            lus.append(
                Enregistrement(
                    regle.collection, cle, donnees, tuple(self._relocalises), source, regle.fusion,
                    tuple(self._vides_source),
                )
            )  # fmt: skip
        return lus

    def _portees_json(self, source: SourceJson) -> list[_Portee]:
        lecture = lire_bloc(self.html, source.bloc)
        for motif in lecture.ecartes:
            self.alerter(f"bloc JSON écarté : {motif}")
        if not lecture.trouve:
            self.alerter(f"bloc JSON « {source.bloc} » absent de la page")
            return []
        elements = _elements_json(lecture.valeur, source)
        if not elements:
            self.alerter(f"bloc JSON « {source.bloc} » : aucun élément à « {source.elements or 'la racine'} »")
        return [_Portee(None, element_json=element) for element in elements]

    def _portees(self, regle: RegleEnregistrement) -> list[_Portee]:
        if regle.source_json is not None:
            return self._portees_json(regle.source_json)
        if regle.lignes:
            return self._lignes(regle.lignes)
        if regle.similaires:
            return [_Portee(bloc) for bloc in self.analyseur.similaires(regle.similaires)]
        return [_Portee(self.analyseur)]

    def _lignes(self, selecteur: str) -> list[_Portee]:
        """Les lignes à cellules `td` ; l'en-tête est la première ligne à cellules `th` de la même table."""
        entetes_par_table: dict[Any, list[str] | None] = {}
        portees = []
        lignes = [(ligne, _noeud(ligne)) for ligne in self.analyseur.elements(selecteur)]
        choisies = {noeud for _, noeud in lignes}
        for ligne, noeud in lignes:
            if any(a in choisies for a in noeud.iterancestors()):
                continue  # ligne d'un tableau imbriqué dans une ligne choisie : pas une ligne du tableau lu
            cellules = _cellules(noeud)
            if not any(c.tag == "td" for c in cellules):
                continue
            table = next(noeud.iterancestors("table"), None)
            if table not in entetes_par_table:
                entetes_par_table[table] = self._entetes(table)
            entetes = entetes_par_table[table]
            if entetes is not None and len(cellules) != len(entetes):
                self.alerter(
                    f"ligne ignorée : {len(cellules)} cellules pour {len(entetes)} en-têtes "
                    "(colspan, cellule th en tête de ligne ?) : les colonnes se décaleraient"
                )
                continue
            portees.append(_Portee(ligne, [_element(c) for c in cellules], entetes))
        return portees

    @staticmethod
    def _entetes(table: Any) -> list[str] | None:
        if table is None:
            return None
        for ligne in table.iter("tr"):
            if next(ligne.iterancestors("table"), None) is not table:
                continue  # ligne d'un tableau imbriqué
            cellules = _cellules(ligne)
            if any(c.tag == "th" for c in cellules):
                return [_nettoyer(_element(c).texte) for c in cellules]
        return None

    def _cellule(self, colonne: str | int, portee: _Portee) -> Element | None:
        cellules = portee.cellules or []
        if isinstance(colonne, int):
            rang = colonne - 1
        else:
            nom = _nettoyer(colonne)
            if portee.entetes is None:
                self.alerter(f"colonne « {nom} » : le tableau n'a pas de ligne d'en-tête (cellules th)")
                return None
            if nom not in portee.entetes:
                self.alerter(f"colonne « {nom} » absente de l'en-tête ({', '.join(portee.entetes)})")
                return None
            if portee.entetes.count(nom) > 1:
                self.alerter(f"colonne « {nom} » ambiguë : {portee.entetes.count(nom)} en-têtes portent ce nom")
                return None
            rang = portee.entetes.index(nom)
        return cellules[rang] if rang < len(cellules) else None

    # ── Champs ──────────────────────────────────────────────────────────
    def _champ(self, champ: Champ, nom: str, regle: RegleEnregistrement, portee: _Portee) -> Any:
        if champ.adresse_page:
            return urldefrag(self.adresse)[0]
        if champ.adresse is not None:
            trouve = re.search(champ.adresse, self.borner(self.cible, "adresse de la page"))
            return self._finir(champ, nom, [trouve.group(1)] if trouve and trouve.group(1) else [])
        if champ.gabarit is not None:
            return self._champ_gabarit(champ, nom, portee)
        if champ.chemin_json is not None:
            return self._champ_json(champ, nom, portee)
        if champ.adaptatif:
            return self._finir(champ, nom, self._adaptatif(champ, nom, regle))
        if champ.colonne is not None:
            cellule = self._cellule(champ.colonne, portee)
            if cellule is None:
                cibles: list[Element] = []
            else:
                cibles = [cellule] if champ.css is None else cellule.elements(champ.css)
        else:
            cibles = portee.contexte.elements(champ.css)
        if champ.present:
            return bool(cibles)
        if not champ.tous:
            cibles = cibles[:1]
        brutes = []
        for cible in cibles:
            valeur = cible.attribut(champ.attribut) if champ.attribut else cible.texte
            if valeur is not None:
                brutes.append(valeur)
        return self._finir(champ, nom, brutes)

    def _champ_gabarit(self, champ: Champ, nom: str, portee: _Portee) -> Any:
        """Le texte du gabarit, chaque `{chemin}` remplacé par sa valeur ; une valeur absente, multiple ou qui n'est pas
        un texte, un nombre ou un booléen laisse le champ vide (jamais un texte à trous)."""
        assert champ.gabarit is not None

        def lire(chemin: str) -> object:
            valeurs = evaluer(portee.element_json, chemin)
            return valeurs[0] if len(valeurs) == 1 else None

        texte, alertes = rendre(champ.gabarit, champ.tables or {}, champ.surveille or {}, lire)
        for alerte in alertes:
            self.alerter(f"champ « {nom} » : {alerte}")
        return self._finir(champ, nom, [] if texte is None else [texte])

    def _champ_json(self, champ: Champ, nom: str, portee: _Portee) -> Any:
        assert champ.chemin_json is not None  # un champ lu par `json` a son chemin (`Champ.chemin_json`)
        valeurs = evaluer(portee.element_json, champ.chemin_json)
        if champ.present:
            return bool(valeurs)
        if not champ.tous:
            valeurs = valeurs[:1]
        brutes = []
        for valeur in valeurs:
            if isinstance(valeur, dict | list):
                self.alerter(f"champ « {nom} » : « {champ.chemin_json} » désigne un objet ou une liste, pas une valeur")
                continue
            brutes.append(valeur)
        lu = self._finir(champ, nom, brutes)
        if lu in (None, "", []) and vide_dans_la_source(portee.element_json, champ.chemin_json):
            self._vides_source.append(nom)  # la clé existe et la source la laisse vide : dit, jamais rempli
        return lu

    def _adaptatif(self, champ: Champ, nom: str, regle: RegleEnregistrement) -> list[str]:
        assert champ.css is not None  # un champ lu par le repérage a son sélecteur (`Champ.css`)
        existe = bool(self.analyseur.elements(champ.css))
        texte = self.analyseur.extraire_adaptatif(champ.css, f"{self.type}/{regle.collection}/{nom}")
        if texte is None:
            echec = self.analyseur.score_relocalisation_rate
            if echec is not None:
                score, seuil = f"{echec:.2f}".replace(".", ","), f"{SEUIL_RELOCALISATION:.2f}".replace(".", ",")
                self.alerter(f"champ « {nom} » : relocalisation échouée (meilleur score {score}, seuil {seuil})")
            return []
        if not existe:
            self._relocalises.append(nom)
        return [texte]

    def _finir(self, champ: Champ, nom: str, brutes: list[Any]) -> Any:
        valeurs = [v for v in (self._convertir(champ, nom, b) for b in brutes) if v is not None]
        if champ.tous:
            return valeurs
        return valeurs[0] if valeurs else None

    def _convertir(self, champ: Champ, nom: str, brut: Any) -> Any:
        """Nettoyage, valeurs « vides », adresse absolue, motif, puis format.

        `brut` est un texte, ou (valeur d'un bloc JSON) un nombre ou un booléen : sans motif, correspondance ni
        lien, il est converti directement (un nombre reste un nombre) ; sinon on le lit par son texte JSON.
        """
        natif = not isinstance(brut, str)
        if natif and _nombre_hors_limites(brut):
            self.alerter(f"champ « {nom} » : nombre non fini ou trop grand, ignoré")
            return None
        valeur = _nettoyer(json.dumps(brut) if natif else brut)
        if not valeur or valeur in {_nettoyer(v) for v in champ.vide_si}:
            return None
        if natif and not (champ.motif or champ.correspondance is not None or champ.lien):
            direct = self._convertir_natif(champ, nom, brut)
            if direct is not NotImplemented:
                return direct
        if champ.lien:
            valeur = urldefrag(urljoin(self.adresse, valeur))[0]
        if champ.motif:
            trouve = re.search(champ.motif, self.borner(valeur, f"champ « {nom} »"))
            if not trouve:
                self.alerter(f"champ « {nom} » : le motif ne correspond pas à « {valeur[:60]} »")
            valeur = ((trouve.group(1) or "") if trouve else "").strip()  # le motif peut laisser une espace en bout
            if not valeur:
                return None
        rendue: Any = valeur
        if champ.correspondance is not None:
            if valeur not in champ.correspondance:
                self.alerter(f"champ « {nom} » : « {valeur[:60]} » absent de la correspondance")
                return None
            rendue = champ.correspondance[valeur]
            if champ.format == "texte":
                return rendue
            valeur = str(rendue)
        if champ.format == "texte":
            return valeur
        if champ.format in ("entier", "nombre"):
            converti = _CONVERSIONS[champ.format](valeur, champ.decimale)
            if converti is None and champ.montant == "premier":  # choix explicite de la recette
                premier = _premier_montant(valeur, champ.format, champ.decimale)
                converti = None if premier is None else _CONVERSIONS[champ.format](premier, champ.decimale)
        else:
            converti = _CONVERSIONS[champ.format](valeur)
        if _nombre_hors_limites(converti):
            self.alerter(f"champ « {nom} » : nombre non fini ou trop grand, ignoré")
            return None
        if converti is None:
            self.alerter(f"champ « {nom} » : « {valeur[:60]} » n'est pas lisible en {champ.format}")
        elif champ.format == "nombre":
            converti = self._echelle(champ, converti)
        return converti

    @staticmethod
    def _echelle(champ: Champ, nombre: float) -> float:
        """Le nombre lu, divisé par `diviseur` (centimes → unités), arrondi pour ne garder aucun reste binaire."""
        return nombre if champ.diviseur is None else round(nombre / champ.diviseur, 6)

    def _convertir_natif(self, champ: Champ, nom: str, brut: bool | int | float) -> Any:
        """Un nombre ou un booléen JSON, sans passer par du texte. `NotImplemented` : à lire par son texte."""
        if champ.format == "texte":
            return brut
        if isinstance(brut, bool) or champ.format == "duree_ms":
            return NotImplemented
        if champ.format == "nombre":
            return self._echelle(champ, float(brut))
        if isinstance(brut, int) or float(brut).is_integer():
            return int(brut)
        self.alerter(f"champ « {nom} » : « {json.dumps(brut)} » n'est pas lisible en entier")
        return None

    # ── Liens ───────────────────────────────────────────────────────────
    def liens_json(self, regle: RegleSuivre) -> list[Lien]:
        """Les adresses que le chemin `json` désigne dans la réponse, ou dans le JSON embarqué de la page que `bloc`
        désigne : relatives (à l'adresse de la page) ou absolues, sans fragment, http(s) seulement, et d'un hôte de la
        recette (les autres sont comptés, jamais suivis). Une valeur absente, nulle ou vide est la fin de la liste ; une
        valeur qui n'est pas un texte est une alerte."""
        assert regle.chemin_json is not None  # une liaison `json` a son chemin (`RegleSuivre.chemin_json`)
        lecture = lire_bloc(self.html, regle.bloc or BLOC_REPONSE)
        liens: list[Lien] = []
        vues: set[str] = set()
        for valeur in evaluer(lecture.valeur, regle.chemin_json) if lecture.trouve else []:
            if len(liens) >= LIENS_JSON_MAX:
                self.alerter(f"lien à suivre « {regle.chemin_json} » : liens au-delà de {LIENS_JSON_MAX} ignorés")
                break
            if not isinstance(valeur, str):
                self.alerter(f"lien à suivre « {regle.chemin_json} » : une valeur qui n'est pas un texte, ignorée")
                continue
            if not valeur.strip():
                continue
            adresse = urldefrag(urljoin(self.adresse, valeur.strip()))[0]
            if urlsplit(adresse).scheme not in ("http", "https"):
                continue
            if not correspond(urlsplit(adresse).hostname or "", self.recette.hotes):
                self.noter_hors_site(adresse)
                continue
            if adresse not in vues:
                vues.add(adresse)
                liens.append(Lien(adresse, regle.vers, "", regle.hors_motif))
        return liens

    def liens_suite(self, regle: RegleSuivre) -> list[Lien]:
        """La page suivante d'une API paginée : l'adresse de cette page, avec le paramètre de la `suite` avancé (un
        nombre) ou remplacé (un curseur). Aucune suite sur une page sans enregistrement, à la fin que dit la réponse,
        ni au-delà de `PAGES_SUITE_MAX` pages."""
        suite = regle.suite
        assert suite is not None
        if not self.nb_enregistrements:
            return []
        json_ = self.recette.pages[self.type].reponse == "json"
        # Une réponse JSON, ou le bloc que la règle désigne dans la page HTML ; sinon seule la progression numérique est
        # permise (`_controles_reponse`).
        bloc = BLOC_REPONSE if json_ else suite.bloc
        corps = lire_bloc(self.html, bloc) if bloc else None
        if corps is not None and not corps.trouve:
            return []

        def valeur(chemin: str) -> Any:
            if corps is None:
                return None
            trouvees = evaluer(corps.valeur, chemin)
            return trouvees[0] if trouvees else None

        morceaux = urlsplit(self.adresse)
        parametres = parse_qsl(morceaux.query, keep_blank_values=True)
        if suite.tant_que is not None and not valeur(suite.tant_que):
            return []
        if suite.jeton is not None:
            jeton = valeur(suite.jeton)
            if isinstance(jeton, bool) or not isinstance(jeton, str | int) or not str(jeton).strip():
                return []
            nouveau = str(jeton)
        else:
            lu = next((v for k, v in parametres if k == suite.parametre), None)
            interieur: dict[str, Any] | None = None
            if suite.dans is not None:
                # le nombre est une clé du JSON que porte le paramètre (`filters={"from":0,…}`)
                try:
                    interieur = json.loads(lu or "")
                    if not isinstance(interieur, dict):
                        raise ValueError
                except ValueError:
                    self.alerter(f"suite : « {suite.parametre} » n'est pas un JSON lisible : fin de la suite")
                    return []
                lu = interieur.get(suite.dans)
                if isinstance(lu, bool) or not isinstance(lu, int | None):
                    self.alerter(f"suite : « {suite.dans} » vaut « {lu} », pas un nombre : fin de la suite")
                    return []
            try:
                actuel = suite.premier if lu is None else int(lu)
            except ValueError:
                self.alerter(f"suite : « {suite.parametre} » vaut « {lu} », pas un nombre : fin de la suite")
                return []
            suivant = actuel + suite.pas
            if suivant - suite.premier >= PAGES_SUITE_MAX * suite.pas:
                self.alerter(f"suite : plafond de {PAGES_SUITE_MAX} pages atteint")
                return []
            if suite.dernier is not None:
                derniere = valeur(suite.dernier)
                if isinstance(derniere, bool) or not isinstance(derniere, int | float) or suivant > derniere:
                    return []
                self.suites_max[suite.parametre] = int(derniere)
            if suite.total is not None:
                total = valeur(suite.total)
                unite = (
                    suite.lot or 1
                )  # éléments par pas : 1 pour un décalage (le pas est le lot), `lot` pour des pages
                if (
                    isinstance(total, bool)
                    or not isinstance(total, int | float)
                    or (suivant - suite.premier) * unite >= total
                ):
                    return []
                dernier_pas = -(-int(total) // unite)  # arrondi au-dessus : 13 éléments, 5 par page → 3 pages
                self.suites_max[suite.parametre] = suite.premier + (dernier_pas if suite.lot else int(total)) - 1
            nouveau = str(suivant)
            if interieur is not None and suite.dans is not None:
                nouveau = json.dumps({**interieur, suite.dans: suivant}, separators=(",", ":"), ensure_ascii=False)
        if any(k == suite.parametre for k, _ in parametres):
            parametres = [(k, nouveau if k == suite.parametre else v) for k, v in parametres]
        else:
            parametres.append((suite.parametre, nouveau))
        adresse = urlunsplit(morceaux._replace(query=urlencode(parametres), fragment=""))
        if not correspond(urlsplit(adresse).hostname or "", self.recette.hotes):
            self.noter_hors_site(adresse)
            return []
        return [Lien(adresse, regle.vers, "")]

    def liens(self, regle: RegleSuivre, variables: Mapping[str, str]) -> list[Lien]:
        if regle.suite is not None:
            return self.liens_suite(regle)
        if regle.chemin_json is not None:
            return self.liens_json(regle)
        assert regle.liens is not None  # une règle a liens ou json (RegleSuivre.liens_ou_json)
        attendu = self._attendu(regle, variables)
        contexte = regle.garder_si.contexte if regle.garder_si else None
        contextes = {_noeud(c): c for c in self.analyseur.elements(contexte)} if contexte else {}
        liens = []
        for element in self.analyseur.elements(regle.liens):
            href = (element.attribut("href") or "").strip()
            if not href or href.startswith("#"):
                continue
            adresse = urldefrag(urljoin(self.adresse, href))[0]
            if urlsplit(adresse).scheme not in ("http", "https"):
                continue
            if attendu is not None:
                zone = element
                if contexte:
                    zone = next((contextes[a] for a in _noeud(element).iterancestors() if a in contextes), None)
                if zone is None or attendu not in _nettoyer(zone.texte):
                    continue
            if not correspond(urlsplit(adresse).hostname or "", self.recette.hotes):
                self.noter_hors_site(adresse)
                continue
            liens.append(Lien(adresse, regle.vers, _nettoyer(element.texte), regle.hors_motif))
        return liens

    @staticmethod
    def _attendu(regle: RegleSuivre, variables: Mapping[str, str]) -> str | None:
        """Texte que doit contenir le lien (ou sa ligne) ; `None` : tout garder (pas de règle, ou valeur `*`)."""
        if regle.garder_si is None:
            return None
        modele = regle.garder_si.contient
        if modele == "*" or any(variables[v] == "*" for v in _RE_VARIABLE.findall(modele)):
            return None
        return _nettoyer(_RE_VARIABLE.sub(lambda m: variables[m.group(1)], modele))


def extraire(
    recette: Recette,
    html: str,
    adresse: str,
    type_page: str,
    variables: Mapping[str, str] | None = None,
    signatures: Signatures | None = None,
    *,
    hors_motif_permis: bool = False,
) -> Resultat:
    """Lit UNE page : ses enregistrements et les liens à suivre. Ne fait aucune requête.

    `variables` remplace la valeur par défaut des variables de la recette (`*` = tout garder).
    `signatures` donne la mémoire de l'extraction adaptative (sans elle, aucun champ n'est relocalisé).
    `hors_motif_permis` : l'adresse est celle que la liste donne pour cette page (`RegleSuivre.hors_motif`) : hors du
    motif `url`, elle est lue quand même, avec un avertissement.
    Une page dont l'adresse ne correspond pas au motif `url` du type, ou sans son sélecteur `requis`, est
    `conforme=False` : rien n'est lu, l'appelant décide (page anormale, alerte).
    """
    if type_page not in recette.pages:
        raise ValueError(f"type de page inconnu : « {type_page} » (connus : {', '.join(recette.pages)})")
    valeurs = dict(recette.variables)
    for nom, valeur in (variables or {}).items():
        if nom not in recette.variables:
            raise ValueError(f"variable inconnue : « {nom} » (déclarées : {', '.join(recette.variables) or 'aucune'})")
        valeurs[nom] = valeur

    page = recette.pages[type_page]
    json_ = page.reponse == "json"
    # Une réponse JSON n'est pas du HTML : aucun DOM à construire (le corps ne sert qu'au bloc `reponse`).
    analyseur = Analyseur("<html></html>" if json_ else html, url=adresse, signatures=signatures)
    lecteur = _Lecteur(recette, type_page, adresse, analyseur, html)
    resultat = Resultat()
    if len(lecteur.cible) > BORNE_TEXTE or not re.search(page.url, lecteur.cible):
        if not hors_motif_permis or len(lecteur.cible) > BORNE_TEXTE:
            resultat.conforme = False
            resultat.alertes.append(f"adresse {lecteur.cible} hors du motif url du type « {type_page} » ({page.url})")
            return resultat
        resultat.alertes.append(
            f"adresse « {lecteur.cible} » hors du motif url du type « {type_page} » (« {page.url} ») : lue, "
            "la liste la donne"
        )
    if json_:
        attendu = contenu_json(page)
        if attendu is not None and not attendu(html):  # le contenu attendu d'une API : un JSON valide avec un élément
            resultat.conforme = False
            motifs = lire_bloc(html, BLOC_REPONSE).ecartes
            resultat.alertes.append(
                f"réponse JSON attendue absente de la page « {type_page} » : "
                + (motifs[0] if motifs else "aucun élément")
            )
            return resultat
    elif page.requis and not analyseur.elements(page.requis):
        resultat.conforme = False
        resultat.alertes.append(f"sélecteur requis absent de la page « {type_page} » : {page.requis}")
        return resultat

    for regle in page.enregistrements:
        resultat.enregistrements += lecteur.enregistrements(regle)
    lecteur.nb_enregistrements = len(resultat.enregistrements)
    for regle in page.suivre:
        resultat.liens += lecteur.liens(regle, valeurs)
    resultat.alertes += lecteur.alertes
    resultat.hors_site = lecteur.hors_site
    resultat.hors_site_hotes = dict(lecteur.hors_site_hotes)
    resultat.suites_max = dict(lecteur.suites_max)
    return resultat
