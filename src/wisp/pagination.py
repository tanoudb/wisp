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

import json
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
    {
        "totalpages",
        "pages",
        "lastpage",
        "pagecount",
        "numpages",
        "nbpages",
        "numberofpages",
        "totalpagecount",
        "maxpages",
        "maxpage",
    }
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


def _parametres_json(parametres: list[tuple[str, str]]) -> list[tuple[str, dict[str, Any]]]:
    """Les paramètres d'adresse dont la valeur est un objet JSON (`filters={"from":0,"size":24}`), avec cet objet."""
    trouves = []
    for nom, valeur in parametres:
        if valeur.lstrip().startswith("{") and _RE_CLE.fullmatch(nom):
            try:
                interne = json.loads(valeur)
            except ValueError:
                continue
            if isinstance(interne, dict):
                trouves.append((nom, interne))
    return trouves


def reconnaitre(adresse: str, valeur: Any, elements: int = 0, *, bloc: str | None = None) -> Suivi | None:
    """La suite de l'API qui a répondu `valeur` à `adresse` (`elements` : la taille du lot lu), ou `None`.

    `bloc` : `valeur` est le JSON embarqué d'une page HTML (`next_data`…) et non une réponse d'API. La règle écrite le
    désigne (`suite.bloc`) et ne suit que des numéros ou des décalages, jamais une adresse ni un curseur du corps (une
    page ne les fait pas lire). Le paramètre `page` n'est alors posé que si le bloc dit où finit la liste
    (`max_pages`, `total`, un drapeau) : la fabrique lit la page suivante pour le prouver avant d'écrire la règle."""
    if not isinstance(valeur, dict):
        return None  # un tableau à la racine ne porte aucun signe de suite : l'adresse seule ne suffit pas
    champs = [c for c in _scalaires(valeur) if _ecrivable(c[0])]
    parametres = parse_qsl(urlsplit(adresse).query, keep_blank_values=True)
    noms = {_norme(k): k for k, _ in parametres}
    valeurs = {_norme(k): v for k, v in parametres}

    # 1. une adresse suivante dans le corps : la plus sûre, le site dit lui-même où aller
    for chemin, cle, v in [] if bloc else champs:
        if cle in CLES_SUITE_ADRESSE and isinstance(v, str) and re.match(r"(https?://|/|\?)", v.strip()):
            return Suivi({"json": chemin}, f"le corps donne l'adresse suivante (« {chemin} »)")

    # 2. un curseur dans le corps, renvoyé dans un paramètre
    for chemin, cle, v in [] if bloc else champs:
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

    # un total d'éléments qui dépasse le lot lu : il y a d'autres pages (un total égal au lot n'en annonce aucune)
    total_en_pages = (
        elements > 0
        and total is not None
        and (next((_entier(v) for c, _, v in champs if c == total), 0) or 0) > elements
    )

    # 3. un décalage : `offset` avec sa taille de lot, dans l'adresse ou dans un paramètre JSON (`filters={"from":0}`)
    internes = _parametres_json(parametres)
    decalage = next((noms[n] for n in noms if n in PARAMETRES_DECALAGE), None)
    dans: str | None = None
    lu: int | None = None
    taille: int | None = None
    if decalage is not None:
        taille = next((_entier(valeurs[n]) for n in noms if n in PARAMETRES_TAILLE), None) or elements
        lu = _entier(valeurs[_norme(decalage)])
    else:
        for parametre, interne in internes:
            cle = next(
                (k for k in interne if _norme(k) in PARAMETRES_DECALAGE and _entier(interne[k]) is not None), None
            )
            if cle is not None:
                decalage, dans, lu = parametre, cle, _entier(interne[cle])
                taille = (
                    next((_entier(v) for k, v in interne.items() if _norme(k) in PARAMETRES_TAILLE), None) or elements
                )
                break
    if decalage is not None:
        if taille and lu is not None:
            suite: dict[str, Any] = {"parametre": decalage, "premier": lu if lu in (0, 1) else 0, "pas": taille}
            if dans is not None:
                suite = {"parametre": decalage, "dans": dans, **{k: v for k, v in suite.items() if k != "parametre"}}
            if total is not None:
                suite["total"] = total
                fin = f"jusqu'au total (« {total} »)"
            elif drapeau is not None:
                suite["tant_que"] = drapeau
                fin = f"tant que « {drapeau} »"
            else:
                fin = "jusqu'au premier lot vide"
            if bloc and ("total" in suite or "tant_que" in suite):
                suite["bloc"] = bloc
            nom = decalage if dans is None else f"{decalage}.{dans}"
            return Suivi({"suite": suite}, f"décalage « {nom} » de {taille} en {taille}, {fin}")

    # 4. un numéro de page
    page = next((noms[n] for n in noms if n in PARAMETRES_PAGE), None)
    page_dans: str | None = None
    if page is None:
        for parametre, interne in internes:
            cle = next((k for k in interne if _norme(k) in PARAMETRES_PAGE and _entier(interne[k]) is not None), None)
            if cle is not None:
                page, page_dans = parametre, cle
                break
    if page is None and any(k in ("page", "currentpage") and _entier(v) is not None for _, k, v in champs):
        page = "page"  # l'adresse ne dit pas la page, le corps la dit : le paramètre usuel (vérifié par la fabrique)
    if page is None and bloc and (drapeau or derniere or (total and total_en_pages)):
        page = "page"  # le bloc dit où finit la liste : le paramètre usuel, que la fabrique prouve sur la page suivante
    if page is not None:
        suite = {"parametre": page}
        lu = _entier(valeurs.get(_norme(page)))
        if page_dans is not None:
            suite["dans"] = page_dans
            lu = _entier(dict(internes)[page][page_dans])
        if lu == 0:
            suite["premier"] = 0
        if drapeau is not None:
            suite["tant_que"] = drapeau
            fin = f"tant que « {drapeau} »"
        elif derniere is not None:
            suite["dernier"] = derniere
            fin = f"jusqu'à la page « {derniere} »"
        elif bloc and total is not None and total_en_pages:
            suite["total"] = total
            suite["lot"] = elements
            fin = f"jusqu'au total d'éléments (« {total} », {elements} par page)"
        else:
            if bloc:
                return None  # la page de la liste ne dit pas où elle finit : le numéro de page seul ne se prouve pas
            fin = "jusqu'au premier lot vide"
        if bloc:
            suite["bloc"] = bloc
        nom = page if page_dans is None else f"{page}.{page_dans}"
        return Suivi({"suite": suite}, f"numéro de page « {nom} » de 1 en 1, {fin}")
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
