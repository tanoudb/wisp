"""Les microdonnées HTML (`itemscope`, `itemtype`, `itemprop`) lues comme des objets, sans exécuter rien.

Chaque `itemscope` sans `itemprop` est un objet de premier niveau : `{"@type": "https://schema.org/Product", "name": …,
"offers": {…}}`. Une propriété appartient à l'`itemscope` le plus proche (le nom de la marque n'est pas celui du
produit). La valeur suit la balise, comme la spécification : `meta` → `content`, `a`, `area`, `link` → `href`, `img`,
`audio`, `video`, `source`, `embed`, `iframe`, `track` → `src`, `object` → `data`, `data`, `meter` → `value`, `time` →
`datetime` ; sinon l'attribut `content` quand il existe (un prix « 49.90 » derrière le texte « 49,90 € »), sinon le
texte. Une propriété répétée donne une liste. Mêmes objets que le JSON-LD : les mêmes chemins les lisent
(`offers.price`).
Le HTML est hostile par hypothèse : page lue sur `TAILLE_MAX` caractères, imbrication plafonnée.
"""

from __future__ import annotations

from typing import Any

from parsel import Selector

TAILLE_MAX = 5_000_000
PROFONDEUR_MAX = 30  # objets imbriqués lus (un objet plus profond est ignoré)
OBJETS_MAX = 5_000  # objets de premier niveau lus dans une page

_ATTRIBUT_PAR_BALISE = {
    "meta": "content",
    "a": "href",
    "area": "href",
    "link": "href",
    "img": "src",
    "audio": "src",
    "video": "src",
    "source": "src",
    "embed": "src",
    "iframe": "src",
    "track": "src",
    "object": "data",
    "data": "value",
    "meter": "value",
    "time": "datetime",
}


def _balise(element: Any) -> str:
    etiquette = element.tag
    return etiquette.lower() if isinstance(etiquette, str) else ""


def _valeur(element: Any) -> str:
    attribut = _ATTRIBUT_PAR_BALISE.get(_balise(element))
    if attribut is not None and element.get(attribut) is not None:
        return str(element.get(attribut)).strip()
    if element.get("content") is not None:
        return str(element.get("content")).strip()
    return " ".join("".join(element.itertext()).split())


def _ajouter(proprietes: dict[str, Any], nom: str, valeur: Any) -> None:
    if nom not in proprietes:
        proprietes[nom] = valeur
    elif isinstance(proprietes[nom], list):
        proprietes[nom].append(valeur)
    else:
        proprietes[nom] = [proprietes[nom], valeur]


def _objet(element: Any, profondeur: int) -> dict[str, Any]:
    objet: dict[str, Any] = {}
    genre = (element.get("itemtype") or "").split()
    if genre:
        objet["@type"] = genre[0]

    def parcourir(parent: Any) -> None:
        for enfant in parent:
            if not isinstance(enfant.tag, str):
                continue  # un commentaire ou une instruction
            noms = (enfant.get("itemprop") or "").split()
            portee = enfant.get("itemscope") is not None
            if noms:
                if portee:
                    if profondeur >= PROFONDEUR_MAX:
                        continue
                    valeur: Any = _objet(enfant, profondeur + 1)
                else:
                    valeur = _valeur(enfant)
                for nom in noms:
                    _ajouter(objet, nom, valeur)
            if not portee:
                parcourir(enfant)

    parcourir(element)
    return objet


def lire_microdonnees(html: str) -> list[dict[str, Any]]:
    """Les objets de premier niveau de la page (liste vide sans microdonnées : aucun travail de plus que la recherche
    du mot `itemscope`)."""
    texte = html[:TAILLE_MAX]
    if "itemscope" not in texte:
        return []
    racine = Selector(text=texte).root
    if not hasattr(racine, "iter"):
        return []
    objets: list[dict[str, Any]] = []
    for element in racine.iter():
        if not isinstance(element.tag, str) or element.get("itemscope") is None or element.get("itemprop"):
            continue
        objets.append(_objet(element, 0))
        if len(objets) >= OBJETS_MAX:
            break
    return objets
