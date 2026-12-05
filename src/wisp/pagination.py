"""Reconnaître comment une API paginée donne sa suite (logique pure, aucune requête).

`reconnaitre(adresse, valeur)` lit l'adresse d'une page d'API et son JSON, et rend la règle `suivre` de recette qui la
suit (`Suivi`) : une adresse suivante dans le corps (`next`, `links.next.href`), un curseur (`nextPageToken`,
`endCursor`), un décalage (`offset`/`limit`, `skip`, `start`/`rows`) ou un numéro de page (`page`, `p`, `pg`) avec son
signe de fin (`has_next`, total de pages, total d'éléments). Rien n'est deviné au-delà de ces noms : sans eux, `None`.
La fabrique vérifie ensuite la règle en lisant la page suivante (`fabrique._api`) avant de l'écrire.

Le texte venu du site (clés, valeurs) n'est jamais écrit tel quel dans une règle : seules les clés que
`json_embarque.analyser_chemin` sait écrire sont retenues.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any
from urllib.parse import parse_qsl, urlsplit

from .json_embarque import analyser_chemin

PROFONDEUR_MAX = 4  # niveaux d'objets lus pour chercher les signes de suite (`data.reviews.pageInfo.hasNextPage`)
_RE_CLE = re.compile(r"[^.\[\]\s]+")

PARAMETRES_PAGE = frozenset(
    {"page", "p", "pg", "pagenumber", "pageno", "pagenum", "pageindex", "paged", "pagina", "currentpage"}
)
PARAMETRES_DECALAGE = frozenset({"offset", "skip", "start", "from"})
PARAMETRES_TAILLE = frozenset(
    {"limit", "rows", "take", "size", "pagesize", "perpage", "count", "max", "numberofresults", "pagelength"}
)
CLES_SUITE_ADRESSE = frozenset({"next", "nexturl", "nextlink", "nextpageurl", "href"})
CLES_SUITE_DRAPEAU = frozenset({"hasnext", "hasmore", "hasnextpage", "more", "morepages", "hasmoreresults", "nextpage"})
CLES_DERNIERE_PAGE = frozenset(
    {"totalpages", "pages", "lastpage", "pagecount", "numpages", "nbpages", "numberofpages", "totalpagecount"}
)
CLES_TOTAL = frozenset(
    {
        "total",
        "totalcount",
        "totalresults",
        "totalitems",
        "totalelements",
        "numfound",
        "nbresults",
        "totalrecords",
        "count",
    }
)
# clé du corps qui porte le curseur → paramètre d'adresse qui le renvoie, quand l'adresse n'en a pas déjà un
CLES_CURSEUR = {
    "nextpagetoken": "pageToken",
    "nextcursor": "cursor",
    "endcursor": "after",
    "nexttoken": "token",
    "nextpagecursor": "cursor",
    "continuation": "continuation",
    "continuationtoken": "continuation",
}
PARAMETRES_CURSEUR = frozenset({"cursor", "pagetoken", "page_token", "after", "token", "continuation", "next_token"})


@dataclass(frozen=True)
class Suivi:
    """Une règle `suivre` de recette (sans `vers`) et la raison, dite à l'écran."""

    regle: dict[str, Any]
    raison: str


def _norme(cle: str) -> str:
    return cle.lower().replace("_", "").replace("-", "")


def _scalaires(valeur: Any, chemin: str = "", profondeur: int = 0) -> list[tuple[str, str, Any]]:
    """(chemin, clé normalisée, valeur) des valeurs simples des objets du JSON, jusqu'à PROFONDEUR_MAX niveaux ; les
    listes ne sont pas lues (leurs éléments sont les données, pas la pagination)."""
    if not isinstance(valeur, dict) or profondeur >= PROFONDEUR_MAX:
        return []
    trouves: list[tuple[str, str, Any]] = []
    for cle, v in valeur.items():
        if not isinstance(cle, str) or not _RE_CLE.fullmatch(cle):
            continue
        ici = f"{chemin}.{cle}" if chemin else cle
        if isinstance(v, dict):
            trouves += _scalaires(v, ici, profondeur + 1)
        elif not isinstance(v, list):
            trouves.append((ici, _norme(cle), v))
    return trouves


def _ecrivable(chemin: str) -> bool:
    try:
        analyser_chemin(chemin)
    except ValueError:
        return False
    return True


def _entier(valeur: Any) -> int | None:
    if isinstance(valeur, bool):
        return None
    if isinstance(valeur, int):
        return valeur
    if isinstance(valeur, str) and valeur.strip().isdigit():
        return int(valeur)
    return None


def reconnaitre(adresse: str, valeur: Any, elements: int = 0) -> Suivi | None:
    """La suite de l'API qui a répondu `valeur` à `adresse` (`elements` : la taille du lot lu), ou `None`."""
    if not isinstance(valeur, dict):
        return None  # un tableau à la racine ne porte aucun signe de suite : l'adresse seule ne suffit pas
    champs = [c for c in _scalaires(valeur) if _ecrivable(c[0])]
    parametres = parse_qsl(urlsplit(adresse).query, keep_blank_values=True)
    noms = {_norme(k): k for k, _ in parametres}
    valeurs = {_norme(k): v for k, v in parametres}

    # 1. une adresse suivante dans le corps : la plus sûre, le site dit lui-même où aller
    for chemin, cle, v in champs:
        if cle in CLES_SUITE_ADRESSE and isinstance(v, str) and re.match(r"(https?://|/|\?)", v.strip()):
            return Suivi({"json": chemin}, f"le corps donne l'adresse suivante (« {chemin} »)")

    # 2. un curseur dans le corps, renvoyé dans un paramètre
    for chemin, cle, v in champs:
        if cle in CLES_CURSEUR and isinstance(v, str | int) and not isinstance(v, bool) and str(v).strip():
            existant = next((noms[n] for n in noms if n in PARAMETRES_CURSEUR), None)
            parametre = existant or CLES_CURSEUR[cle]
            return Suivi(
                {"suite": {"parametre": parametre, "jeton": chemin}},
                f"le corps donne un curseur (« {chemin} »), renvoyé dans « {parametre} »",
            )

    drapeau = next(
        (c for c, k, v in champs if k in CLES_SUITE_DRAPEAU and (isinstance(v, bool) or _entier(v) is not None)), None
    )
    derniere = next((c for c, k, v in champs if k in CLES_DERNIERE_PAGE and _entier(v) is not None), None)
    total = next(
        (c for c, k, v in champs if k in CLES_TOTAL and (n := _entier(v)) is not None and n >= max(elements, 1)), None
    )

    # 3. un décalage : `offset` avec sa taille de lot
    decalage = next((noms[n] for n in noms if n in PARAMETRES_DECALAGE), None)
    if decalage is not None:
        taille = next((_entier(valeurs[n]) for n in noms if n in PARAMETRES_TAILLE), None) or elements
        lu = _entier(valeurs[_norme(decalage)])
        if taille and lu is not None:
            suite: dict[str, Any] = {"parametre": decalage, "premier": lu if lu in (0, 1) else 0, "pas": taille}
            if total is not None:
                suite["total"] = total
                fin = f"jusqu'au total (« {total} »)"
            elif drapeau is not None:
                suite["tant_que"] = drapeau
                fin = f"tant que « {drapeau} »"
            else:
                fin = "jusqu'au premier lot vide"
            return Suivi({"suite": suite}, f"décalage « {decalage} » de {taille} en {taille}, {fin}")

    # 4. un numéro de page
    page = next((noms[n] for n in noms if n in PARAMETRES_PAGE), None)
    if page is None and any(k in ("page", "currentpage") and _entier(v) is not None for _, k, v in champs):
        page = "page"  # l'adresse ne dit pas la page, le corps la dit : le paramètre usuel (vérifié par la fabrique)
    if page is not None:
        suite = {"parametre": page}
        lu = _entier(valeurs.get(_norme(page)))
        if lu == 0:
            suite["premier"] = 0
        if drapeau is not None:
            suite["tant_que"] = drapeau
            fin = f"tant que « {drapeau} »"
        elif derniere is not None:
            suite["dernier"] = derniere
            fin = f"jusqu'à la page « {derniere} »"
        else:
            fin = "jusqu'au premier lot vide"
        return Suivi({"suite": suite}, f"numéro de page « {page} » de 1 en 1, {fin}")
    return None


def drapeau_de_suite(valeur: Any) -> str | None:
    """Le chemin du drapeau « il y a une suite » (`pageInfo.hasNextPage`) que porte la réponse, ou None."""
    if not isinstance(valeur, dict):
        return None
    return next(
        (c for c, k, v in _scalaires(valeur) if k in CLES_SUITE_DRAPEAU and isinstance(v, bool) and _ecrivable(c)),
        None,
    )


def variables_de_page(corps: Any) -> list[tuple[str, str, Any]]:
    """Les valeurs du corps d'un POST qui peuvent porter la page : (chemin, genre, valeur), genre `curseur`, `page` ou
    `decalage`. Les listes ne sont pas lues."""
    genres = (
        ("curseur", PARAMETRES_CURSEUR | frozenset(CLES_CURSEUR)),
        ("page", PARAMETRES_PAGE),
        ("decalage", PARAMETRES_DECALAGE),
    )
    trouves = []
    for chemin, cle, valeur in _scalaires(corps):
        for genre, noms in genres:
            if cle in noms:
                trouves.append((chemin, genre, valeur))
                break
    return trouves
