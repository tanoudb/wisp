"""Les plateformes marchandes connues : Shopify, WooCommerce, et les données structurées schema.org.

Les sites marchands tournent souvent sur une plateforme qui publie ses produits sous une forme documentée. Plutôt que de
lire les pages, le profil la reconnaît et la voie la plus directe est choisie :

- **Shopify** : `/products.json` (`limit`, `page`) ; chaque produit porte ses variantes (`variants[*]`), chacune
avec son
  prix (une chaîne « 19.99 »), son code-barres, sa disponibilité. La devise n'est pas dans le JSON : elle est lue
  dans la
  page (`Shopify.currency`). Une ligne par variante, avec son propre prix.
- **WooCommerce** : la Store API, `/wp-json/wc/store/v1/products` (`page`, `per_page`) ; le prix est en plus petite
unité
  (`prices.price` = « 1999 » avec `currency_minor_unit` = 2) et la devise est dans chaque produit.
- **JSON-LD** (`ld+json`) : `Product` (aussi dans un `ItemList` ou un `@graph`), son `Offer` ou `AggregateOffer`.
- **Microdonnées** : `itemscope itemtype=…/Product` et leurs `itemprop` (`content` avant le texte affiché).

Rien ici ne touche au réseau, sauf `reconnaitre` qui fait UNE requête de preuve quand la page porte la signature d'une
plateforme : une page sans signature ne coûte aucune requête de plus. Les formats viennent de la documentation
publique ;
aucun site marchand réel n'est visité. Un champ que la plateforme ne publie pas n'est pas écrit : la fabrique le dit
(avertissement), il n'est jamais deviné. Le prix est toujours un nombre, la devise un champ à part.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

from .json_embarque import evaluer
from .qualite import SpecChamp

SHOPIFY = "shopify"
WOOCOMMERCE = "woocommerce"
SCHEMA_ORG = "schema.org"
BLOCS_SCHEMA_ORG = ("ld+json", "microdata")  # les deux blocs où schema.org s'écrit : mêmes objets, mêmes chemins
PRODUITS_PAR_PAGE = 250  # le plafond documenté de Shopify ; la Store API plafonne à 100
PRODUITS_PAR_PAGE_WOO = 100

_SIGNE_SHOPIFY = re.compile(r"cdn\.shopify\.com|\bShopify\.(?:shop|theme|currency)\b|\.myshopify\.com", re.IGNORECASE)
_SIGNE_WOO = re.compile(r"wp-content/plugins/woocommerce|wp-json/wc/|content=[\"']WooCommerce\b|\bwoocommerce-", re.I)
_DEVISE_SHOPIFY = re.compile(r"Shopify\.currency\s*=\s*\{[^}]*?[\"']active[\"']\s*:\s*[\"']([A-Za-z]{3})[\"']")
_DEVISE_OG = re.compile(
    r"<meta[^>]+(?:property|name)\s*=\s*[\"'](?:og:price:currency|product:price:currency)[\"'][^>]+content\s*=\s*"
    r"[\"']([A-Za-z]{3})[\"']",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Plateforme:
    """Une plateforme reconnue : où lire ses produits, et ce qu'il faut savoir pour les écrire en recette."""

    nom: str  # SHOPIFY ou WOOCOMMERCE
    adresse: str  # la première page de l'API des produits (taille de page au plafond)
    liste: str  # chemin des produits dans la réponse (`products[*]`, `[*]`)
    dans: str | None  # chemin des sous-éléments, un enregistrement chacun (`variants[*]`) ; None : un par produit
    preuve: str  # ce qui a fait reconnaître la plateforme, dit dans le rapport
    devise: str | None = None  # Shopify : la devise lue dans la page
    diviseur: int | None = None  # WooCommerce : 10 ** `currency_minor_unit` (None : le prix est déjà en unités)

    def titre(self) -> str:
        return {SHOPIFY: "Shopify", WOOCOMMERCE: "WooCommerce"}.get(self.nom, self.nom)


# ═══ Reconnaître ══════════════════════════════════════════════════════════════════════════════════


def _origine(adresse: str) -> str:
    morceaux = urlsplit(adresse)
    return f"{morceaux.scheme}://{morceaux.netloc}"


def _json(reponse: Any) -> Any:
    if getattr(reponse, "statut", None) is None or not 200 <= reponse.statut < 300:
        return None
    try:
        return json.loads(reponse.html)
    except ValueError:
        return None


def _reconnaitre_shopify(
    adresse: str, html: str, lire: Callable[[str], Any], permis: Callable[[str], bool]
) -> Plateforme | None:
    signe = _SIGNE_SHOPIFY.search(html)
    if signe is None:
        return None
    api = f"{_origine(adresse)}/products.json?limit={PRODUITS_PAR_PAGE}&page=1"
    if not permis(api):
        return None
    valeur = _json(lire(api))
    produits = valeur.get("products") if isinstance(valeur, dict) else None
    if not isinstance(produits, list) or not produits:
        return None
    premier = produits[0]
    if not (isinstance(premier, dict) and "title" in premier and isinstance(premier.get("variants"), list)):
        return None
    trouvee = _DEVISE_SHOPIFY.search(html) or _DEVISE_OG.search(html)
    return Plateforme(
        SHOPIFY,
        api,
        "products[*]",
        "variants[*]",
        f"Shopify reconnue (« {signe.group(0)} » dans la page) ; /products.json répond {len(produits)} produit(s)",
        devise=trouvee.group(1).upper() if trouvee else None,
    )


def _reconnaitre_woocommerce(
    adresse: str, html: str, lire: Callable[[str], Any], permis: Callable[[str], bool]
) -> Plateforme | None:
    signe = _SIGNE_WOO.search(html)
    if signe is None:
        return None
    api = f"{_origine(adresse)}/wp-json/wc/store/v1/products?per_page={PRODUITS_PAR_PAGE_WOO}&page=1"
    if not permis(api):
        return None
    valeur = _json(lire(api))
    if not isinstance(valeur, list) or not valeur:
        return None
    premier = valeur[0]
    prix = premier.get("prices") if isinstance(premier, dict) else None
    if not (isinstance(prix, dict) and "price" in prix):
        return None
    unite = prix.get("currency_minor_unit")
    diviseur = 10**unite if isinstance(unite, int) and not isinstance(unite, bool) and 0 < unite <= 4 else None
    return Plateforme(
        WOOCOMMERCE,
        api,
        "[*]",
        None,
        f"WooCommerce reconnue (« {signe.group(0)} » dans la page) ; la Store API répond {len(valeur)} produit(s)",
        diviseur=diviseur,
    )


def reconnaitre(
    adresse: str, html: str, lire: Callable[[str], Any], permis: Callable[[str], bool] = lambda _: True
) -> Plateforme | None:
    """La plateforme marchande de la page, prouvée par sa propre API, ou None. Une requête de preuve seulement quand la
    page porte la signature d'une plateforme ; `lire(url)` rend une `Reponse` (le même accès que le profil) ;
    `permis(url)` dit si robots.txt permet l'adresse de preuve (sinon aucune requête)."""
    for essai in (_reconnaitre_shopify, _reconnaitre_woocommerce):
        try:
            trouvee = essai(adresse, html, lire, permis)
        except Exception:  # noqa: BLE001 — une preuve qui échoue (réseau, périmètre, robots) : pas de plateforme
            trouvee = None
        if trouvee is not None:
            return trouvee
    return None


# ═══ Les éléments et les champs d'une plateforme ══════════════════════════════════════════════════

_STOCK = {"true": "en_stock", "false": "rupture"}


def elements_de(valeur: Any, plateforme: Plateforme) -> list[dict[str, Any]]:
    """Les enregistrements que la recette lira : un par produit, ou un par variante (qui garde son produit sous
    `parent`)."""
    produits = [p for p in evaluer(valeur, plateforme.liste) if isinstance(p, dict)]
    if plateforme.dans is None:
        return produits
    return [{**v, "parent": p} for p in produits for v in evaluer(p, plateforme.dans) if isinstance(v, dict)]


def _champs_shopify(p: Plateforme) -> dict[str, dict[str, Any]]:
    champs: dict[str, dict[str, Any]] = {
        "titre": {"json": "parent.title"},
        "nom": {"json": "parent.title"},
        "prix": {"json": "price", "format": "nombre", "decimale": "point"},
        "marque": {"json": "parent.vendor"},
        "ean": {"json": "barcode"},
        "reference": {"json": "sku"},
        "stock": {"json": "available", "correspondance": dict(_STOCK)},
        "image": {"json": "parent.images[0].src", "lien": True},
        "lien": {"gabarit": "/products/{parent.handle}?variant={id}", "lien": True},
        "categorie": {"json": "parent.product_type"},
        "etiquettes": {"json": "parent.tags[*]", "tous": True},
        "date": {"json": "parent.published_at"},
    }
    if p.devise:
        champs["devise"] = {"gabarit": p.devise}
    return champs


def _champs_woocommerce(p: Plateforme) -> dict[str, dict[str, Any]]:
    prix: dict[str, Any] = {"json": "prices.price", "format": "nombre", "decimale": "point"}
    if p.diviseur:
        prix["diviseur"] = p.diviseur
    return {
        "titre": {"json": "name"},
        "nom": {"json": "name"},
        "prix": prix,
        "devise": {"json": "prices.currency_code"},
        "marque": {"json": "brands[0].name"},
        "reference": {"json": "sku"},
        "stock": {"json": "is_in_stock", "correspondance": dict(_STOCK)},
        "image": {"json": "images[0].src", "lien": True},
        "lien": {"json": "permalink", "lien": True},
        "categorie": {"json": "categories[0].name"},
        "description": {"json": "short_description"},
    }


def champs_de(plateforme: Plateforme, demandes: list[SpecChamp], avertissements: list[str]) -> dict[str, Any]:
    """Les champs de la recette pour les champs demandés, ceux que la plateforme documente. Un champ qu'elle ne publie
    pas n'est pas écrit : l'avertissement le dit, rien n'est deviné. `etiquettes` et `reference` ne sont lus que
    sur demande."""
    table = _champs_shopify(plateforme) if plateforme.nom == SHOPIFY else _champs_woocommerce(plateforme)
    ecrits: dict[str, Any] = {}
    for champ in demandes:
        detail = table.get(champ.nom)
        if detail is None:
            motif = (
                "la devise n'est pas dans la page"
                if champ.nom == "devise"
                else f"{plateforme.titre()} ne publie pas ce champ"
            )
            avertissements.append(f"champ « {champ.nom} » : non lu, {motif}")
        else:
            ecrits[champ.nom] = dict(detail)
    return ecrits


# ═══ Données structurées schema.org (JSON-LD) ═════════════════════════════════════════════════════

DISPONIBLE = ("InStock", "InStoreOnly", "OnlineOnly", "LimitedAvailability")
INDISPONIBLE = ("OutOfStock", "SoldOut", "Discontinued")
_RACINES_SCHEMA = ("https://schema.org/", "http://schema.org/", "")


def correspondance_stock() -> dict[str, str]:
    """La disponibilité schema.org (adresse complète en https ou http, ou nom seul) vers `en_stock` ou `rupture`."""
    table: dict[str, str] = {}
    for noms, valeur in ((DISPONIBLE, "en_stock"), (INDISPONIBLE, "rupture")):
        for nom in noms:
            for racine in _RACINES_SCHEMA:
                table[f"{racine}{nom}"] = valeur
    return table


# Les chemins où se lit chaque champ d'un `Product`, du plus courant au plus rare ; le premier qui donne une valeur
# sur la
# plupart des produits d'un échantillon est écrit (`champs_schema`).
CHEMINS_PRODUIT: dict[str, tuple[str, ...]] = {
    "titre": ("name",),
    "nom": ("name",),
    "prix": (
        "offers.price",
        "offers.lowPrice",
        "offers[0].price",
        "offers.offers[0].price",
        "offers.priceSpecification.price",
    ),
    "devise": ("offers.priceCurrency", "offers[0].priceCurrency", "offers.offers[0].priceCurrency"),
    "marque": ("brand.name", "brand"),
    "ean": ("gtin13", "gtin", "gtin12", "gtin8", "offers.gtin13", "offers[0].gtin13"),
    "reference": ("sku", "mpn", "productID"),
    "stock": ("offers.availability", "offers[0].availability", "offers.offers[0].availability"),
    "image": ("image", "image[0]", "image.url", "image[0].url"),
    "lien": ("url", "offers.url", "offers[0].url"),
    "description": ("description",),
    "categorie": ("category",),
    # Un bien immobilier décrit en schema.org (annonce) : surface, adresse, pièces.
    "surface": ("floorSize.value", "floorSize", "itemOffered.floorSize.value", "offers.itemOffered.floorSize.value"),
    "ville": (
        "address.addressLocality",
        "itemOffered.address.addressLocality",
        "offers.availableAtOrFrom.address.addressLocality",
        "location.address.addressLocality",
    ),
    "code_postal": ("address.postalCode", "itemOffered.address.postalCode", "location.address.postalCode"),
    "pieces": ("numberOfRooms", "numberOfBedrooms", "itemOffered.numberOfRooms"),
}

# Où se trouvent les `Product` dans le bloc `ld+json` (la liste des contenus des scripts) : l'un après l'autre.
LISTES_PRODUITS: tuple[str, ...] = (
    "[*].itemListElement[*].item",
    "[*].mainEntity.itemListElement[*].item",
    "[*].@graph[*].itemListElement[*].item",
    "[*].@graph[*]",
    "[*].hasPart[*]",
    "[*]",
)


def _est_produit(valeur: Any) -> bool:
    if not isinstance(valeur, dict):
        return False
    genre = valeur.get("@type")
    genres = genre if isinstance(genre, list) else [genre]
    return any(
        isinstance(g, str) and g.rsplit("/", 1)[-1] in ("Product", "ProductGroup", "IndividualProduct") for g in genres
    )


def compter_produits_microdonnees(html: str) -> int:
    """Les `Product` en microdonnées de la page (0 sans `itemscope` : aucun travail de plus que la recherche du mot)."""
    from .microdonnees import lire_microdonnees

    return sum(1 for objet in lire_microdonnees(html) if _est_produit(objet))


def liste_de_produits(valeur: Any) -> tuple[str, list[dict[str, Any]]] | None:
    """Le chemin qui désigne le plus de `Product` dans le bloc `ld+json`, et ces produits ; None s'il n'y en a aucun."""
    meilleur: tuple[str, list[dict[str, Any]]] | None = None
    for chemin in LISTES_PRODUITS:
        try:
            trouves = [e for e in evaluer(valeur, chemin) if _est_produit(e)]
        except ValueError:
            continue
        if trouves and (meilleur is None or len(trouves) > len(meilleur[1])):
            meilleur = (chemin, trouves)
    return meilleur


def champs_schema(
    produits: list[dict[str, Any]], demandes: list[SpecChamp], avertissements: list[str]
) -> dict[str, Any]:
    """Les champs de la recette (un `Product` par enregistrement) : pour chaque champ demandé, le premier chemin
    schema.org
    qui donne une valeur sur au moins la moitié des produits de l'échantillon. Un champ sans chemin n'est pas écrit."""
    echantillon = produits[:5]
    ecrits: dict[str, Any] = {}
    for champ in demandes:
        chemin = None
        for candidat in CHEMINS_PRODUIT.get(champ.nom, ()):
            lus = [v for e in echantillon for v in evaluer(e, candidat) if not isinstance(v, dict | list)]
            if lus and len(lus) * 2 >= len(echantillon):
                chemin = candidat
                break
        if chemin is None:
            avertissements.append(f"champ « {champ.nom} » : non lu, aucun chemin schema.org Product n'y mène")
            continue
        detail: dict[str, Any] = {"json": chemin}
        if champ.nom == "prix":
            detail |= {"format": "nombre", "decimale": "point"}
        elif champ.nom == "stock":
            detail["correspondance"] = correspondance_stock()
        elif champ.type == "lien":
            detail["lien"] = True
        ecrits[champ.nom] = detail
    return ecrits


# ═══ Lire un échantillon avec les champs écrits ═══════════════════════════════════════════════════


def lignes_de_recette(
    corps: str,
    adresse: str,
    *,
    bloc: str,
    liste: str | None,
    dans: str | None,
    ecrits: dict[str, Any],
) -> list[dict[str, Any]]:
    """Les lignes que les champs écrits donneraient sur cette page : une recette d'essai, jamais écrite sur disque.
    `bloc`
    est `reponse` (le corps est du JSON) ou `ld+json` (un bloc de la page). Sert à l'essai du plan, avant la
    fabrique."""
    import yaml

    from .recettes import extraire, lire_texte

    if not ecrits:
        return []
    source: dict[str, Any] = {"bloc": bloc}
    if liste:
        source["elements"] = liste
    if dans:
        source["dans"] = dans
    page: dict[str, Any] = {
        "url": "^/",
        "enregistrements": [
            {
                "collection": "essai",
                "cle": "lien" if "lien" in ecrits else next(iter(ecrits)),
                "json": source,
                "champs": ecrits,
            }
        ],
    }
    if bloc == "reponse":
        page["reponse"] = "json"
    texte = yaml.safe_dump(
        {
            "recette": 1,
            "nom": "essai",
            "autorisation": "essai sur échantillon, aucune récolte",
            "hotes": [urlsplit(adresse).hostname or "*"],
            "depart": [{"url": adresse, "type": "page"}],
            "pages": {"page": page},
        },
        allow_unicode=True,
    )
    recette = lire_texte(texte, "essai d'une plateforme marchande")
    return [e.donnees for e in extraire(recette, corps, adresse, "page").enregistrements]
