"""Trouver le bouton « voir plus » d'une page : par son texte (français et anglais), son rôle (`a`, `button`, un
élément `role="button"`, un `input` de type bouton). Sert au profil (cliquer une fois, sans `--cliquer`) et à la
fabrique (prouver un chargement par lots). Le sélecteur rendu est sûr : balise et identifiant, sinon balise et
`data-testid`, sinon balise et classes ; sans l'un des trois, le bouton n'est pas rendu (jamais un sélecteur
inventé). Le `data-testid` passe avant les classes : c'est le nom que le site donne à l'élément pour ses tests,
tandis qu'une classe est souvent un jeton haché (`bway-bedJrB` du bouton « Afficher plus » de Viagogo, mesuré le
17/12/2026 : sept jetons hachés, et le bouton porte `data-testid="restGrid-see-more"`)."""

from __future__ import annotations

import re
import unicodedata
from typing import Any

_RE_CLASSE = re.compile(r"[A-Za-z_][\w-]*")
_BALISES = ("a", "button", "div", "span", "li", "input")
_TEXTES = (
    re.compile(r"^(load|show|see|view|display)\s+more\b"),
    re.compile(r"^more\s+(results|items|products|reviews|articles|posts|listings)\b"),
    re.compile(r"^(voir|afficher|charger|montrer)\s+(plus|davantage)\b"),
    re.compile(r"^plus\s+de\s+(resultats|articles|produits|avis|annonces|biens|commentaires)\b"),
)


def _normaliser(texte: str) -> str:
    sans_accents = "".join(c for c in unicodedata.normalize("NFKD", texte) if not unicodedata.combining(c))
    return " ".join(sans_accents.lower().replace("’", "'").split())


def est_un_texte_de_chargement(texte: str) -> bool:
    """Le texte d'un bouton dit-il « charger la suite » ? (« Load More », « Voir plus », « Afficher plus »)"""
    court = _normaliser(texte)
    return len(court) <= 60 and any(motif.match(court) for motif in _TEXTES)


def _est_un_bouton(element: Any) -> bool:
    balise = element.tag if isinstance(element.tag, str) else ""
    if balise in ("a", "button"):
        return True
    if balise == "input":
        return (element.get("type") or "").lower() in ("button", "submit")
    return (element.get("role") or "").lower() == "button"


def _texte_de(element: Any) -> str:
    if element.tag == "input":
        return element.get("value") or ""
    return " ".join("".join(element.itertext()).split())


def _selecteur_de(element: Any) -> str | None:
    balise = element.tag
    identifiant = (element.get("id") or "").strip()
    classes = [c for c in (element.get("class") or "").split() if _RE_CLASSE.fullmatch(c)]
    testid = (element.get("data-testid") or "").strip()
    if identifiant and _RE_CLASSE.fullmatch(identifiant):
        return f"{balise}#{identifiant}"
    if testid and re.fullmatch(r"[\w-]+", testid):
        return f'{balise}[data-testid="{testid}"]'
    if classes:
        return balise + "".join(f".{c}" for c in classes)
    return None


def bouton_de_chargement(racine: Any) -> tuple[str, str] | None:
    """(sélecteur CSS, texte) du premier bouton « voir plus » de la page (dans l'ordre du document), ou None quand aucun
    bouton n'a de sélecteur sûr."""
    for element in racine.iter(*_BALISES):
        if not _est_un_bouton(element):
            continue
        texte = _texte_de(element)
        if not est_un_texte_de_chargement(texte):
            continue
        selecteur = _selecteur_de(element)
        if selecteur is not None:
            return selecteur, texte
    return None
