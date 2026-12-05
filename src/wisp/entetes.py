"""En-têtes de recette : relever la valeur d'un en-tête sur la page de départ (un jeton posé par le site pour son propre
code : un script JSON, un attribut, un cookie, un motif). Pur : aucune requête. Le jeton n'est jamais écrit dans la
recette ni dans le rapport : seule sa source l'est."""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from typing import Any

from parsel import Selector

from .json_embarque import evaluer, lire_script
from .recettes import ENTETE_VALEUR_MAX, ReleveEntete

_RE_INTERDIT = re.compile(r"[\r\n\x00]")


def valeur_valide(valeur: Any) -> str | None:
    """La valeur relevée si elle peut partir dans un en-tête (texte ou nombre, une ligne, longueur bornée)."""
    if isinstance(valeur, bool) or not isinstance(valeur, str | int | float):
        return None
    texte = str(valeur).strip()
    if not texte or len(texte) > ENTETE_VALEUR_MAX or _RE_INTERDIT.search(texte):
        return None
    return texte


def source_de(releve: ReleveEntete) -> str:
    """La source en mots, pour le rapport (jamais la valeur)."""
    if releve.script is not None:
        return f"clé « {releve.cle} » du script « {releve.script} »"
    if releve.selecteur is not None:
        return f"attribut « {releve.attribut} » de « {releve.selecteur} »"
    if releve.cookie is not None:
        return f"cookie « {releve.cookie} »"
    return f"motif « {releve.motif} »"


def relever(releve: ReleveEntete, html: str, cookies: Iterable[Mapping[str, Any]]) -> str | None:
    """La valeur de l'en-tête sur cette page, ou None quand la source n'y est pas (ou n'est pas utilisable)."""
    if releve.script is not None and releve.cle is not None:
        lu = lire_script(html, releve.script)
        trouvees = evaluer(lu.valeur, releve.cle) if lu.trouve else []
        return valeur_valide(trouvees[0]) if trouvees else None
    if releve.selecteur is not None and releve.attribut is not None:
        elements = Selector(text=html).css(releve.selecteur)
        return valeur_valide(elements[0].attrib.get(releve.attribut)) if elements else None
    if releve.cookie is not None:
        return next((valeur_valide(c.get("value")) for c in cookies if c.get("name") == releve.cookie), None)
    if releve.motif is not None:
        trouve = re.search(releve.motif, html)
        return valeur_valide(trouve.group(1)) if trouve else None
    return None
