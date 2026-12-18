"""Les données structurées d'une fiche (schema.org : `ld+json`, microdonnées) comme source de champs.

Une fiche d'annonce porte souvent, dans un script `ld+json`, ce que sa page montre : `name`, `floorSize.value`,
`address.addressLocality`, `offers.price`. C'est une source plus sûre que le repérage dans le HTML (qui peut prendre une
carte « annonces similaires » pour la fiche). Ce module la cherche sur **plusieurs fiches de même forme** et la décrit
comme une règle de recette (`json: {bloc, elements: "[@type=Nom]"}`), lue de la même façon à l'essai et à la récolte.

Deux garde-fous, écrits ici et jamais ajustés après une mesure :
- **une valeur identique dans toutes les fiches de l'échantillon n'est pas un champ de l'élément** (un intertitre, un
  libellé, le nom du site : `Product.name = « Foncia »` sur chaque fiche) : candidat rejeté, le motif est dit
  (`CHAMPS_SANS_CONSTANTE`) ;
- **le nom du site n'est la valeur d'aucun champ**, quelle que soit la source (`noms_du_site`) : le schema.org
  `Product.brand` de web-scraping.dev vaut « web-scraping.dev » sur chaque fiche, la marque est dans le tableau ;
- **une constante structurée ne l'emporte pas sur un HTML qui varie** : la même valeur sur toutes les fiches (au moins
  `FICHES_MIN`) alors que le repérage HTML en lit des différentes d'une fiche à l'autre : le HTML lit ce champ ;
- **champ par champ** : un champ que la source structurée donne sur la plupart des fiches est lu par elle, jamais par le
  repérage HTML (qui peut prendre pour la ville un bloc « Villes à proximité ») ; le HTML ne lit que les champs qu'elle
  ne donne pas. Un texte qui n'est qu'une adresse (`/facets/brands/Sidi%20Ali` : un microdonnée `itemprop="brand"` sur
  un lien vaut l'adresse du lien) n'est pas la valeur d'un champ texte : il reste vide, rien n'est deviné.

- **la famille du bien, pas le seul type vu à l'essai** : trois fiches d'un même programme d'appartements ne disent pas
  que la fiche suivante, une maison, n'est pas un `SingleFamilyResidence`. La règle vise la famille schema.org du bien
  (`FAMILLES` : `Accommodation` et ses sous-types, `Product` et les siens), écrite en clair dans la recette. Jamais
  l'agence, l'organisation, la personne, le site, la page (`WebPage`, `ProfilePage`) ou le fil d'Ariane (`NON_BIENS`) :
  l'adresse de l'agence n'est pas celle du bien.

Rien n'est deviné : un champ qu'aucun chemin schema.org ne donne sur la plupart des fiches reste vide.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit

from parsel import Selector

from .json_embarque import evaluer, lire_bloc
from .marchands import BLOCS_SCHEMA_ORG, CHEMINS_PRODUIT
from .qualite import SpecChamp

# Les champs d'identité d'un élément : un même texte sur toutes les fiches est un intertitre ou le nom du site, jamais
# le titre de chaque annonce. (Une ville, une catégorie, une marque peuvent, elles, être communes à un échantillon.)
CHAMPS_SANS_CONSTANTE = ("titre", "nom", "description")
# Les familles schema.org d'un bien : le type vu à l'essai n'est qu'un membre de sa famille. Les noms sont ceux de
# schema.org (le chemin `[@type=…]` les compare sans casse).
FAMILLES: dict[str, tuple[str, ...]] = {
    "Logement": (
        "Accommodation",
        "Apartment",
        "House",
        "SingleFamilyResidence",
        "Room",
        "HotelRoom",
        "MeetingRoom",
        "Suite",
        "CampingPitch",
    ),
    "Produit": (
        "Product",
        "ProductGroup",
        "ProductModel",
        "IndividualProduct",
        "SomeProducts",
        "Vehicle",
        "Car",
        "Motorcycle",
        "MotorizedBicycle",
        "BusOrCoach",
    ),
}
# Les objets qui accompagnent une fiche sans en être le bien : jamais la source d'un champ (leur adresse, leur nom
# sont ceux de l'agence, du réseau, du site ou de la page).
NON_BIENS = frozenset(
    t.casefold()
    for t in (
        "RealEstateAgent",
        "Organization",
        "Corporation",
        "LocalBusiness",
        "NGO",
        "Person",
        "WebSite",
        "WebPage",
        "ProfilePage",
        "BreadcrumbList",
        "ListItem",
        "ItemList",
        "ImageObject",
        "PostalAddress",
        "ReadAction",
        "SearchAction",
    )
)
FICHES_MIN = 3  # en dessous, « identique partout » ne prouve rien : la règle ne s'applique pas
PART_MIN = 0.8  # part des fiches où un chemin doit donner une valeur


@dataclass(frozen=True)
class Structure:
    """Où lire les champs : le bloc (`ld+json` ou `microdata`), le type d'objet, et le chemin de chaque champ."""

    bloc: str
    type: str
    chemins: dict[str, str]
    rejets: tuple[str, ...] = field(default=(), compare=False)
    noms: frozenset[str] = field(default=frozenset(), compare=False)  # les noms du site : jamais la valeur d'un champ
    famille: str = field(
        default="", compare=False
    )  # le nom de la famille schema.org (`FAMILLES`), vide si un type seul

    def elements(self) -> str:
        return f"[@type={self.type}]"

    def decrire(self) -> str:
        lus = ", ".join(f"{n} ← {c}" for n, c in self.chemins.items())
        objet = f"famille {self.famille} : {self.type.replace('|', ', ')}" if self.famille else f"objet {self.type}"
        return f"données structurées {self.bloc} ({objet}) : {lus}"


def _objets(html: str, bloc: str) -> list[dict[str, Any]]:
    """Les objets de premier niveau d'un bloc (un script `ld+json` peut être un tableau ou porter un `@graph`)."""
    lecture = lire_bloc(html, bloc)
    if not lecture.trouve:
        return []
    objets: list[dict[str, Any]] = []

    def parcourir(valeur: Any, profondeur: int) -> None:
        if isinstance(valeur, list) and profondeur < 3:
            for e in valeur:
                parcourir(e, profondeur + 1)
        elif isinstance(valeur, dict):
            graphe = valeur.get("@graph")
            if isinstance(graphe, list):
                parcourir(graphe, profondeur + 1)
            else:
                objets.append(valeur)

    parcourir(lecture.valeur, 0)
    return objets


def _type_de(objet: dict[str, Any]) -> str | None:
    genre = objet.get("@type")
    genre = genre[0] if isinstance(genre, list) and genre else genre
    return genre.rsplit("/", 1)[-1] if isinstance(genre, str) and genre else None


_ADRESSE = re.compile(r"(?:https?://|/)\S*")
CHAMPS_TEXTE = ("titre", "nom", "description", "marque", "ville", "categorie")


def _scalaire(objet: dict[str, Any], chemin: str, nom: str = "") -> Any:
    for valeur in evaluer(objet, chemin):
        if isinstance(valeur, dict | list) or valeur == "":
            continue
        if nom in CHAMPS_TEXTE and isinstance(valeur, str) and _ADRESSE.fullmatch(valeur.strip()):
            continue  # une adresse n'est pas la valeur d'un champ texte
        return valeur
    return None


_SUFFIXES_COMPOSES = {"co", "com", "org", "net", "gov", "gouv", "ac", "asso"}


def _normaliser(texte: str) -> str:
    return " ".join(texte.split()).casefold()


def noms_du_site(adresses: list[str] | None, htmls: list[str] | None = None) -> frozenset[str]:
    """Les noms du site, comparés sans casse : le nom d'hôte sans `www.` (`web-scraping.dev`), le domaine sans son
    suffixe (`foncia` pour `fr.foncia.com`) et le `og:site_name` des pages."""
    noms: set[str] = set()
    for adresse in adresses or []:
        hote = (urlsplit(adresse).hostname or "").casefold().removeprefix("www.")
        if not hote:
            continue
        noms.add(hote)
        etiquettes = hote.split(".")
        if len(etiquettes) >= 2:
            domaine = etiquettes[-2]
            if domaine in _SUFFIXES_COMPOSES and len(etiquettes) >= 3:
                domaine = etiquettes[-3]
            noms.add(domaine)
    for html in htmls or []:
        for contenu in Selector(text=html).xpath('//meta[@property="og:site_name"]/@content').getall():
            if _normaliser(contenu):
                noms.add(_normaliser(contenu))
    return frozenset(noms)


def est_le_nom_du_site(valeur: Any, noms: frozenset[str]) -> bool:
    return isinstance(valeur, str) and _normaliser(valeur) in noms


def _html_qui_varie(htmls: list[str], champ: SpecChamp) -> bool:
    """Le repérage HTML lit ce champ avec des valeurs différentes d'une fiche à l'autre."""
    from .reperage import Repere, corps_de, lire_bloc, reperer  # reperage importe ce module

    corps = [corps_de(Selector(text=h).root) for h in htmls]
    repere = reperer(corps, [champ], fiche=True).get(champ.nom)
    if not isinstance(repere, Repere):
        return False
    lues = {_normaliser(str(v)) for c in corps if (v := lire_bloc(c, repere, "")) not in (None, "")}
    return len(lues) >= 2


def _constante_contre_html(valeurs: list[Any], htmls: list[str], champ: SpecChamp) -> bool:
    """La source structurée donne la même valeur partout (`FICHES_MIN` fiches au moins), le HTML en lit qui varient."""
    if len(htmls) < FICHES_MIN or any(v is None for v in valeurs):
        return False
    if len({_normaliser(str(v)) for v in valeurs}) != 1:
        return False
    return _html_qui_varie(htmls, champ)


def _sans_constante(nom: str, valeurs: list[Any], fiches: int) -> str | None:
    """Le motif de rejet si le champ est d'identité et que toutes les fiches donnent la même valeur."""
    if nom not in CHAMPS_SANS_CONSTANTE or fiches < FICHES_MIN:
        return None
    pleines = {str(v).strip() for v in valeurs if v not in (None, "")}
    if len(pleines) == 1 and len([v for v in valeurs if v not in (None, "")]) == fiches:
        return f"« {next(iter(pleines))[:40]} » sur chacune des {fiches} fiches : un intertitre ou un nom de site"
    return None


def chercher(htmls: list[str], champs: list[SpecChamp], adresses: list[str] | None = None) -> Structure | None:
    """La source structurée qui lit le plus de champs sur ces fiches, ou None. Les champs sont ceux de la demande ; le
    lien (adresse de la page) n'en est jamais un. Un chemin doit donner une valeur sur `PART_MIN` des fiches et, pour un
    champ d'identité, des valeurs qui ne sont pas partout les mêmes (`CHAMPS_SANS_CONSTANTE`). `adresses` : celles des
    fiches (le nom du site n'est jamais la valeur d'un champ)."""
    voulus = [c for c in champs if c.nom != "lien" and c.nom in CHEMINS_PRODUIT]
    if not htmls or not voulus:
        return None
    noms = noms_du_site(adresses, htmls)
    meilleure: Structure | None = None
    rejets_vus: list[str] = []
    for bloc in BLOCS_SCHEMA_ORG:
        par_fiche = [_objets(h, bloc) for h in htmls]
        for types, famille in _groupes_de_types(par_fiche):
            minuscules = {t.casefold() for t in types}
            objets_du_type = [
                next((o for o in objets if (_type_de(o) or "").casefold() in minuscules), None) for objets in par_fiche
            ]
            if sum(o is not None for o in objets_du_type) < PART_MIN * len(htmls):
                continue
            nom_du_type = "|".join(types)
            chemins: dict[str, str] = {}
            rejets: list[str] = []
            for champ in voulus:
                for chemin in CHEMINS_PRODUIT[champ.nom]:
                    brutes = [_scalaire(o, chemin, champ.nom) if o is not None else None for o in objets_du_type]
                    valeurs = [None if est_le_nom_du_site(v, noms) else v for v in brutes]
                    if sum(v is not None for v in valeurs) < PART_MIN * len(htmls):
                        if sum(v is not None for v in brutes) >= PART_MIN * len(htmls):
                            nom = next(str(b) for b, v in zip(brutes, valeurs, strict=True) if v is None)
                            rejets.append(
                                f"{champ.nom} ← {bloc} {nom_du_type}.{chemin} rejeté : « {nom[:40]} » est le nom du "
                                "site, pas la valeur du champ"
                            )
                        continue
                    motif = _sans_constante(champ.nom, valeurs, len(htmls))
                    if motif:
                        rejets.append(f"{champ.nom} ← {bloc} {nom_du_type}.{chemin} rejeté : {motif}")
                        continue
                    if _constante_contre_html(valeurs, htmls, champ):
                        rejets.append(
                            f"{champ.nom} ← {bloc} {nom_du_type}.{chemin} rejeté : « {str(valeurs[0])[:40]} » sur "
                            f"chacune des {len(htmls)} fiches, alors que le HTML en lit des valeurs différentes d'une "
                            "fiche à l'autre"
                        )
                        continue
                    chemins[champ.nom] = chemin
                    break
            rejets_vus += rejets
            if chemins and (meilleure is None or len(chemins) > len(meilleure.chemins)):
                meilleure = Structure(bloc, nom_du_type, chemins, famille=famille)
    if meilleure is not None:
        return Structure(
            meilleure.bloc, meilleure.type, meilleure.chemins, tuple(rejets_vus), noms, famille=meilleure.famille
        )
    return None


def _groupes_de_types(par_fiche: list[list[dict[str, Any]]]) -> list[tuple[tuple[str, ...], str]]:
    """Les sources possibles d'une fiche : `(types, famille)`.

    D'abord les **familles** de biens (`FAMILLES`) dont au moins un objet se trouve dans les fiches : la règle
    vise toute
    la famille (un `Apartment` vu à l'essai, une maison `SingleFamilyResidence` à la fiche suivante), jamais le seul
    type vu. Puis les autres types, ceux qui ne se trouvent jamais dans une même fiche étant réunis (même emplacement) ;
    un type que le chemin `[@type=Nom]` ne sait pas écrire est ignoré, et jamais l'agence, l'organisation, la personne,
    le site, la page de profil ou le fil d'Ariane (`NON_BIENS`)."""
    groupes: list[tuple[tuple[str, ...], str]] = []
    de_famille: set[str] = set()
    pages: dict[str, set[int]] = {}
    for i, objets in enumerate(par_fiche):
        for objet in objets:
            t = _type_de(objet)
            if t and re.fullmatch(r"[\w.:-]+", t):
                pages.setdefault(t, set()).add(i)
    for nom, membres in FAMILLES.items():
        minuscules = {m.casefold() for m in membres}
        if any(t.casefold() in minuscules for t in pages):
            groupes.append((membres, nom))
            de_famille |= minuscules
    restants = [t for t in pages if t.casefold() not in de_famille and t.casefold() not in NON_BIENS]
    reunis: list[tuple[list[str], set[int]]] = []
    for t in sorted(restants, key=lambda x: -len(pages[x])):
        for membres, vues in reunis:
            if not (vues & pages[t]):
                membres.append(t)
                vues |= pages[t]
                break
        else:
            reunis.append(([t], set(pages[t])))
    return groupes + [(tuple(membres), "") for membres, _ in reunis]


def lire(html: str, structure: Structure) -> dict[str, Any]:
    """Les champs de la structure lus dans une fiche (`None` : absent de celle-ci, jamais deviné)."""
    types = {t.casefold() for t in structure.type.split("|")}
    objet = next((o for o in _objets(html, structure.bloc) if (_type_de(o) or "").casefold() in types), None)
    lus = {
        nom: (_scalaire(objet, chemin, nom) if objet is not None else None) for nom, chemin in structure.chemins.items()
    }
    return {nom: (None if est_le_nom_du_site(v, structure.noms) else v) for nom, v in lus.items()}


def prefere(structure: Structure | None) -> bool:
    """Il y a une source structurée qui lit au moins un champ (`PART_MIN` des fiches) : elle lit ces champs, le repérage
    HTML ne lit que les autres. Plus de comparaison du nombre de champs : champ par champ."""
    return structure is not None and bool(structure.chemins)


def champs_de_recette(structure: Structure, champs: list[SpecChamp]) -> dict[str, Any]:
    """Les champs d'une règle `json` de recette : un chemin par champ lu ; le lien est l'adresse de la page."""
    ecrits: dict[str, Any] = {}
    for champ in champs:
        if champ.nom == "lien" and champ.type == "lien":
            ecrits["lien"] = {"adresse_page": True}
        elif champ.nom in structure.chemins:
            detail: dict[str, Any] = {"json": structure.chemins[champ.nom]}
            if champ.nom in ("prix", "loyer"):
                detail |= {"format": "nombre", "decimale": "point"}
            ecrits[champ.nom] = detail
    return ecrits
