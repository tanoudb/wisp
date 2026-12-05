"""Les réponses JSON qu'une page reçoit pendant son rendu : décrites pour le profil (`wisp profiler --navigateur`).

Logique pure : le navigateur relève (adresse, méthode, statut, `Content-Type`, corps) ; ce module en tire la forme du
JSON, ses premières clés, le nombre d'éléments de sa liste principale et son chemin (`results[*]`, celui d'une recette
`reponse: json`). Une réponse « porte des données » quand elle réussit, pèse au moins `TAILLE_DONNEES` octets et
contient une liste non vide : c'est ce qui fait recommander `api`. Le texte venu du site (clés, adresses) n'est pas
nettoyé ici : l'écriture du profil le fait.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from .entetes import EntetesVus
from .json_embarque import CLES_MAX, REPONSE_MAX, lire_reponse

TAILLE_DONNEES = 100  # octets : en dessous, un drapeau ou une version, pas un jeu de données
_RE_CLE_SIMPLE = re.compile(r"[^.\[\]\s]+")  # une clé que `json_embarque.evaluer` sait écrire dans un chemin


@dataclass(frozen=True)
class ReponseJson:
    adresse: str
    methode: str
    statut: int | None
    type_contenu: str
    octets: int
    forme: str  # « objet », « tableau de N éléments », « JSON illisible », « trop gros pour être lu »
    lisible: bool
    cles: tuple[str, ...] = ()  # premières clés (de l'objet, ou du premier élément d'un tableau)
    elements: int | None = None  # éléments de la liste principale (la plus longue)
    liste: str | None = None  # son chemin dans une recette : `[*]`, `results[*]` ; None si la clé n'est pas écrivable
    donnees: bool = False
    sous_domaine: bool = False  # l'appel part vers un sous-domaine du site (`api.<hôte>`), pas vers l'hôte de la page
    champs: tuple[str, ...] = ()  # toutes les clés (200 au plus) de l'objet ou du premier élément : la pertinence
    corps_requete: str | None = None  # POST : le corps envoyé, tel que relevé (le plan le rejoue, jamais inventé)
    # Les en-têtes que le script de la page a ajoutés à l'appel (jetons) : essayés par le plan, jamais écrits (masqués)
    entetes_requete: Any = field(default=None, repr=False, compare=False)


@dataclass(frozen=True)
class Releve:
    """Ce que le navigateur a reçu depuis le dernier relevé : les réponses JSON du même hôte que la page (décrites),
    et le nombre de celles d'un autre hôte (comptées, jamais listées ni lues)."""

    reponses: tuple[ReponseJson, ...] = ()
    autres_hotes: int = 0


CHAMPS_MAX = 200


def meme_site(hote_page: str, hote: str) -> bool:
    """`hote` est-il un sous-domaine du site de la page (`api.openalex.org` pour `openalex.org`, `efts.sec.gov` pour
    `www.sec.gov`) ? Le site est l'hôte de la page sans un `www.` de tête ; jamais un nom qui ne fait que finir pareil
    (`malsite.fr`), jamais une adresse IP, jamais le site lui-même (c'est le même hôte, pas un sous-domaine)."""
    page = hote_page.strip().lower().rstrip(".")
    autre = hote.strip().lower().rstrip(".")
    base = page.removeprefix("www.") if page.count(".") >= 2 else page
    if not base or base.count(".") < 1 or all(c.isdigit() or c in ".:" for c in base):
        return False  # un nom d'un seul label (`localhost`) ou une adresse IP n'a pas de sous-domaines
    return autre.endswith("." + base) and autre != base


PROFONDEUR_LISTE = 3  # niveaux d'objets descendus pour trouver la liste d'une réponse sans liste à la racine


def _liste_imbriquee(valeur: Any, chemin: str = "", profondeur: int = 0) -> tuple[str, list[Any]] | None:
    """La plus longue liste d'objets qu'on atteint en descendant par des clés simples (`data.reviews.edges[*].node` :
    une connexion GraphQL se lit par ses nœuds), avec son chemin de recette ; None s'il n'y en a pas."""
    if not isinstance(valeur, dict) or profondeur >= PROFONDEUR_LISTE:
        return None
    meilleure: tuple[str, list[Any]] | None = None
    for cle, v in valeur.items():
        if not isinstance(cle, str) or not _RE_CLE_SIMPLE.fullmatch(cle):
            continue
        ici = f"{chemin}.{cle}" if chemin else cle
        if isinstance(v, list):
            if not v or not all(isinstance(e, dict) for e in v):
                continue
            if all(isinstance(e.get("node"), dict) for e in v):
                trouve = (f"{ici}[*].node", [e["node"] for e in v])
            else:
                trouve = (f"{ici}[*]", v)
        else:
            trouve = _liste_imbriquee(v, ici, profondeur + 1)
        if trouve is not None and (meilleure is None or len(trouve[1]) > len(meilleure[1])):
            meilleure = trouve
    return meilleure


def _champs(valeur: Any) -> tuple[str, ...]:
    """Toutes les clés de l'objet, ou du premier objet d'un tableau, ou de la liste principale d'un objet."""
    if isinstance(valeur, dict):
        listes = [v for v in valeur.values() if isinstance(v, list) and v]
        premier = next((v for v in max(listes, key=len) if isinstance(v, dict)), None) if listes else None
        if premier is None and not listes:
            imbriquee = _liste_imbriquee(valeur)
            premier = imbriquee[1][0] if imbriquee else None
        valeur = premier if premier is not None else valeur
    elif isinstance(valeur, list):
        valeur = next((v for v in valeur if isinstance(v, dict)), None)
    return tuple(list(valeur)[:CHAMPS_MAX]) if isinstance(valeur, dict) else ()


def _liste_principale(valeur: Any) -> tuple[int | None, str | None, tuple[str, ...]]:
    """(éléments, chemin, premières clés) de la liste principale d'un JSON : lui-même si c'est un tableau, sinon la
    plus longue des listes de ses clés."""
    if isinstance(valeur, list):
        premier = next((v for v in valeur if isinstance(v, dict)), None)
        return len(valeur), "[*]", tuple(list(premier)[:CLES_MAX]) if premier else ()
    if isinstance(valeur, dict):
        listes = [(cle, v) for cle, v in valeur.items() if isinstance(v, list)]
        if not listes:
            imbriquee = _liste_imbriquee(valeur)
            if imbriquee is not None:
                return len(imbriquee[1]), imbriquee[0], tuple(list(imbriquee[1][0])[:CLES_MAX])
            return None, None, tuple(list(valeur)[:CLES_MAX])
        cle, liste = max(listes, key=lambda paire: len(paire[1]))
        return len(liste), (f"{cle}[*]" if _RE_CLE_SIMPLE.fullmatch(cle) else None), tuple(list(valeur)[:CLES_MAX])
    return None, None, ()


def decrire(
    adresse: str,
    methode: str,
    statut: int | None,
    type_contenu: str,
    corps: str | bytes | None,
    *,
    octets: int | None = None,
    corps_requete: str | None = None,
    entetes_requete: Mapping[str, str] | None = None,
) -> ReponseJson:
    """Décrit une réponse. `corps` None (trop gros pour être demandé au navigateur) : `octets` dit sa taille. Ne
    lève jamais : un JSON illisible est une réponse décrite comme telle."""
    brut = corps.encode("utf-8") if isinstance(corps, str) else corps
    taille = octets if octets is not None else len(brut or b"")
    base: dict[str, Any] = {
        "adresse": adresse,
        "methode": methode,
        "statut": statut,
        "type_contenu": type_contenu,
        "corps_requete": corps_requete,
        "entetes_requete": EntetesVus(entetes_requete) if entetes_requete else None,
    }
    if brut is None or taille > REPONSE_MAX:
        return ReponseJson(**base, octets=taille, forme="trop gros pour être lu", lisible=False)
    lecture = lire_reponse(brut.decode("utf-8", errors="replace"))
    if not lecture.trouve:
        return ReponseJson(**base, octets=taille, forme="JSON illisible", lisible=False)
    elements, liste, cles = _liste_principale(lecture.valeur)
    if isinstance(lecture.valeur, list):
        forme = f"tableau de {len(lecture.valeur)} élément{'s' if len(lecture.valeur) > 1 else ''}"
    elif isinstance(lecture.valeur, dict):
        forme = "objet"
    else:
        forme = type(lecture.valeur).__name__
    succes = statut is not None and 200 <= statut < 300
    donnees = succes and taille >= TAILLE_DONNEES and bool(elements)
    return ReponseJson(
        **base,
        octets=taille,
        forme=forme,
        lisible=True,
        cles=cles,
        elements=elements,
        liste=liste,
        donnees=donnees,
        champs=tuple(str(c) for c in _champs(lecture.valeur)),
    )
