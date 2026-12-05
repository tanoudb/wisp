"""En-têtes de recette : relever la valeur d'un en-tête sur la page de départ (un jeton posé par le site pour son propre
code : un script JSON, un attribut, un cookie, un motif). Pur : aucune requête. Le jeton n'est jamais écrit dans la
recette ni dans le rapport : seule sa source l'est."""

from __future__ import annotations

import re
from collections.abc import ItemsView, Iterable, Iterator, Mapping
from typing import Any

from parsel import Selector

from .json_embarque import evaluer, lire_script
from .recettes import _RE_NOM_IDENTIFIANT, ENTETE_VALEUR_MAX, ReleveEntete

_RE_INTERDIT = re.compile(r"[\r\n\x00]")
# Ce que le navigateur ajoute lui-même à tout appel (identité, négociation, contexte) : jamais un jeton de la page.
_RE_ORDINAIRE = re.compile(
    r"^(user-agent|accept(-.*)?|referer|origin|host|connection|content-(type|length|encoding)|cache-control|pragma|"
    r"dnt|upgrade-insecure-requests|priority|te|if-.*|range|sec-.*|purpose|x-client-data)$"
)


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


class EntetesVus:
    """Les valeurs d'en-têtes qu'une page a envoyées avec un appel (des jetons). Elles servent à essayer l'appel, jamais
    à être écrites : l'affichage et la sérialisation (`repr`, `str`) n'en montrent que le nombre."""

    def __init__(self, valeurs: Mapping[str, str]) -> None:
        self._valeurs = dict(valeurs)

    def __getitem__(self, nom: str) -> str:
        return self._valeurs[nom]

    def __bool__(self) -> bool:
        return bool(self._valeurs)

    def __len__(self) -> int:
        return len(self._valeurs)

    def __iter__(self) -> Iterator[str]:
        return iter(self._valeurs)

    def items(self) -> ItemsView[str, str]:
        return self._valeurs.items()

    def en_dict(self) -> dict[str, str]:
        return dict(self._valeurs)

    def __repr__(self) -> str:
        return f"<{len(self._valeurs)} en-tête(s) relevé(s), valeurs masquées>"

    __str__ = __repr__


def entetes_de_page(brut: Mapping[str, str]) -> dict[str, str]:
    """Les en-têtes de requête qu'une page a ajoutés à un appel `fetch` ou XHR : ce que le navigateur pose seul est
    écarté, comme tout en-tête d'identification d'un compte (`authorization`, `cookie`) et toute valeur inutilisable."""
    gardes: dict[str, str] = {}
    for nom, valeur in brut.items():
        minuscule = str(nom).lower()
        if _RE_ORDINAIRE.match(minuscule) or _RE_NOM_IDENTIFIANT.match(minuscule):
            continue
        propre = valeur_valide(valeur)
        if propre is not None:
            gardes[minuscule] = propre
    return gardes
