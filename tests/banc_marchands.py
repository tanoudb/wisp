"""Banc des plateformes marchandes : quatre faux sites locaux fidèles aux formats que les plateformes publient
(Shopify `/products.json`, WooCommerce Store API, JSON-LD schema.org seul, microdonnées seules), chacun avec sa vérité
écrite ici et jamais montrée à Wisp. Aucun vrai site marchand n'est visité.

Les formats viennent de la documentation publique de chaque plateforme :
- Shopify : `{"products": [{id, title, handle, vendor, variants: [{id, title, sku, price: "19.99", available,
  barcode}], images: [{src}]}]}`, `?limit=` et `?page=`, une page hors limites rend `{"products": []}` ; la devise
  n'est pas dans le JSON mais dans la page (`Shopify.currency`) ;
- WooCommerce Store API : un tableau `[{id, name, slug, permalink, sku, prices: {price: "1999", currency_code,
  currency_minor_unit: 2}, images: [{src}], brands: [{name}], is_in_stock}]`, `?per_page=` et `?page=`, en-têtes
  `X-WP-Total` et `X-WP-TotalPages` ; une page hors limites rend `[]` ;
- JSON-LD : un `ItemList` de `ListItem` portant un `Product` (`offers.price`, `priceCurrency`, `availability`),
  `gtin13`, `brand.name`, `image` ;
- microdonnées : `itemscope itemtype=…/Product` avec `itemprop`, le prix lu dans `content` (le texte affiche «
49,90 € »).

Les serveurs plafonnent la page à `TAILLE_PAGE` : la récolte doit suivre la pagination jusqu'au bout.
"""

from __future__ import annotations

import json
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlsplit

TAILLE_PAGE = 5
DEMANDE = "titre, prix, devise, marque, ean, disponibilité, image et lien de chaque produit"
DEMANDE_SANS_EAN = "titre, prix, devise, marque, disponibilité, image et lien de chaque produit"
MARQUES = ("Aurore", "Brise", "Cèdre", "Dune")
NOMS = (
    "Chemise lin",
    "Sac cabas",
    "Casque audio",
    "Lampe bureau",
    "Montre sport",
    "Veste pluie",
    "Chargeur rapide",
    "Tapis yoga",
    "Théière fonte",
    "Sac à dos",
    "Écharpe laine",
    "Enceinte nomade",
    "Carnet cuir",
)
DISPONIBILITE = {True: "https://schema.org/InStock", False: "https://schema.org/OutOfStock"}

Reponse = tuple[int, str, str, dict[str, str]]  # statut, type de contenu, corps, en-têtes


@dataclass(frozen=True)
class Variante:
    id: int
    titre: str
    prix: float
    sku: str
    ean: str
    stock: bool


@dataclass(frozen=True)
class Produit:
    id: int
    titre: str
    handle: str
    marque: str
    variantes: tuple[Variante, ...]


def _ean(n: int) -> str:
    base = f"376{n:09d}"
    somme = sum(int(c) * (3 if i % 2 else 1) for i, c in enumerate(base))
    return base + str((10 - somme % 10) % 10)


def produits(avec_variantes: bool) -> list[Produit]:
    """13 produits. Avec `avec_variantes`, certains en ont deux ou trois, chacune avec son prix, son code-barres et son
    stock."""
    sortie = []
    for i, nom in enumerate(NOMS, start=1):
        handle = nom.lower().replace("à", "a").replace("é", "e").replace("è", "e").replace(" ", "-")
        nombre = (1 if i % 3 else 3 if i % 2 else 2) if avec_variantes else 1
        variantes = tuple(
            Variante(
                id=1000 * i + k,
                titre="Default Title" if nombre == 1 else ("S", "M", "L")[k],
                prix=round(9.9 + 7.3 * i + 2.5 * k, 2),
                sku=f"SKU-{i:03d}-{k}",
                ean=_ean(10 * i + k),
                stock=(i + k) % 4 != 0,
            )
            for k in range(nombre)
        )
        sortie.append(Produit(i, nom, handle, MARQUES[i % len(MARQUES)], variantes))
    return sortie


def _en_stock(stock: bool) -> str:
    return "en_stock" if stock else "rupture"


def _numero_et_taille(chemin: str) -> tuple[int, int]:
    requete = parse_qsl_dict(chemin)
    numero = max(1, int(requete.get("page", "1")))
    limite = int(requete.get("limit") or requete.get("per_page") or TAILLE_PAGE)
    return numero, min(limite, TAILLE_PAGE)


def parse_qsl_dict(chemin: str) -> dict[str, str]:
    return {k: v[0] for k, v in parse_qs(urlsplit(chemin).query).items()}


def _tranche(elements: list[Any], chemin: str) -> tuple[list[Any], int]:
    """La page demandée, et le nombre total de pages."""
    numero, taille = _numero_et_taille(chemin)
    return elements[(numero - 1) * taille : numero * taille], (len(elements) + taille - 1) // taille


# ── Le serveur ──────────────────────────────────────────────────────────────────────────────────────


@dataclass
class Site:
    nom: str
    depart: str
    routes: dict[str, Callable[[str], Reponse]]  # chemin sans requête → (chemin complet) → réponse
    verite: Callable[[], list[dict[str, Any]]]
    demande: str = DEMANDE
    champs: tuple[str, ...] = ("titre", "prix", "devise", "marque", "ean", "stock", "image", "lien")
    requetes: list[str] = field(default_factory=list)
    robots: str = "User-agent: *\nAllow: /\n"


class ServeurMarchand:
    def __init__(self, fabrique: Callable[[str], Site]) -> None:
        serveur = self

        class Gestionnaire(BaseHTTPRequestHandler):
            def do_GET(self) -> None:  # noqa: N802
                serveur.site.requetes.append(self.path)
                chemin = self.path.split("?")[0]
                if chemin == "/robots.txt":
                    reponse: Reponse = 200, "text/plain", serveur.site.robots, {}
                elif chemin in serveur.site.routes:
                    reponse = serveur.site.routes[chemin](self.path)
                else:
                    reponse = 404, "text/html", "<html><body>introuvable</body></html>", {}
                statut, genre, corps, entetes = reponse
                octets = corps.encode()
                self.send_response(statut)
                self.send_header("Content-Type", f"{genre}; charset=utf-8")
                self.send_header("Content-Length", str(len(octets)))
                for nom, valeur in entetes.items():
                    self.send_header(nom, valeur)
                self.end_headers()
                self.wfile.write(octets)

            def log_message(self, *_: Any) -> None:
                pass

        self._http = ThreadingHTTPServer(("127.0.0.1", 0), Gestionnaire)
        self.racine = f"http://127.0.0.1:{self._http.server_address[1]}"
        self.site = fabrique(self.racine)
        self._fil = threading.Thread(target=self._http.serve_forever, daemon=True)

    def __enter__(self) -> ServeurMarchand:
        self._fil.start()
        return self

    def __exit__(self, *_: Any) -> None:
        self._http.shutdown()
        self._http.server_close()


# ── Shopify ─────────────────────────────────────────────────────────────────────────────────────────


def shopify(racine: str) -> Site:
    liste = produits(avec_variantes=True)

    def image(p: Produit) -> str:
        return f"https://cdn.shopify.com/s/files/1/0001/0001/products/{p.handle}.jpg"

    def fiche(p: Produit) -> dict[str, Any]:
        return {
            "id": p.id,
            "title": p.titre,
            "handle": p.handle,
            "body_html": f"<p>{p.titre}</p>",
            "published_at": "2026-11-01T09:00:00+01:00",
            "created_at": "2026-10-01T09:00:00+01:00",
            "updated_at": "2026-11-20T09:00:00+01:00",
            "vendor": p.marque,
            "product_type": "Divers",
            "tags": ["nouveau", "soldes"],
            "variants": [
                {
                    "id": v.id,
                    "product_id": p.id,
                    "title": v.titre,
                    "sku": v.sku,
                    "position": k + 1,
                    "price": f"{v.prix:.2f}",
                    "compare_at_price": None,
                    "available": v.stock,
                    "barcode": v.ean,
                    "grams": 250,
                }
                for k, v in enumerate(p.variantes)
            ],
            "images": [{"id": p.id, "position": 1, "src": image(p), "width": 800, "height": 800}],
            "image": {"id": p.id, "src": image(p)},
        }

    elements = [fiche(p) for p in liste]

    def produits_json(chemin: str) -> Reponse:
        tranche, _ = _tranche(elements, chemin)
        return 200, "application/json", json.dumps({"products": tranche}), {}

    cartes = "".join(
        f'<li class="grid__item"><a href="/products/{p.handle}"><span class="title">{p.titre}</span></a></li>'
        for p in liste[:6]
    )
    accueil = (
        "<html><head><title>Boutique</title>"
        '<script src="https://cdn.shopify.com/s/files/1/0001/0001/t/1/assets/theme.js"></script>'
        '<script>var Shopify = Shopify || {}; Shopify.shop = "boutique-test.myshopify.com"; '
        'Shopify.currency = {"active":"EUR","rate":"1.0"}; Shopify.theme = {"name":"Dawn"};</script>'
        "</head><body><h1>Boutique</h1><p>" + "Bienvenue dans notre boutique en ligne. " * 8 + f"</p><ul>{cartes}</ul>"
        "</body></html>"
    )
    return Site(
        "shopify",
        "/",
        {"/": lambda _: (200, "text/html", accueil, {}), "/products.json": produits_json},
        lambda: [
            {
                "titre": p.titre,
                "prix": v.prix,
                "devise": "EUR",
                "marque": p.marque,
                "ean": v.ean,
                "stock": _en_stock(v.stock),
                "image": image(p),
                "lien": f"{racine}/products/{p.handle}?variant={v.id}",
            }
            for p in liste
            for v in p.variantes
        ],
    )


# ── WooCommerce ─────────────────────────────────────────────────────────────────────────────────────


def woocommerce(racine: str) -> Site:
    liste = produits(avec_variantes=False)

    def image(p: Produit) -> str:
        return f"{racine}/wp-content/uploads/2026/11/{p.handle}.jpg"

    def element(p: Produit) -> dict[str, Any]:
        v = p.variantes[0]
        centimes = str(round(v.prix * 100))
        return {
            "id": p.id,
            "name": p.titre,
            "slug": p.handle,
            "parent": 0,
            "type": "simple",
            "permalink": f"{racine}/produit/{p.handle}/",
            "sku": v.sku,
            "short_description": f"<p>{p.titre}</p>",
            "on_sale": False,
            "prices": {
                "price": centimes,
                "regular_price": centimes,
                "sale_price": centimes,
                "price_range": None,
                "currency_code": "EUR",
                "currency_symbol": "€",
                "currency_minor_unit": 2,
                "currency_decimal_separator": ",",
                "currency_thousand_separator": " ",
            },
            "images": [{"id": p.id, "src": image(p), "thumbnail": image(p), "alt": p.titre}],
            "categories": [{"id": 7, "name": "Divers", "slug": "divers"}],
            "brands": [{"id": 3, "name": p.marque, "slug": p.marque.lower()}],
            "is_purchasable": True,
            "is_in_stock": v.stock,
        }

    elements = [element(p) for p in liste]

    def produits_store(chemin: str) -> Reponse:
        tranche, pages = _tranche(elements, chemin)
        entetes = {"X-WP-Total": str(len(elements)), "X-WP-TotalPages": str(pages)}
        return 200, "application/json", json.dumps(tranche), entetes

    cartes = "".join(
        f'<li class="product type-product"><a class="woocommerce-LoopProduct-link" href="{racine}/produit/{p.handle}/">'
        f'<h2 class="woocommerce-loop-product__title">{p.titre}</h2></a></li>'
        for p in liste[:6]
    )
    accueil = (
        "<html><head><title>Boutique</title>"
        '<meta name="generator" content="WooCommerce 9.5.1" />'
        f"<link rel='https://api.w.org/' href='{racine}/wp-json/' />"
        f'<link rel="stylesheet" href="{racine}/wp-content/plugins/woocommerce/assets/css/woocommerce.css" />'
        '</head><body class="home woocommerce woocommerce-page"><h1>Boutique</h1><p>'
        + "Bienvenue dans notre boutique en ligne. " * 8
        + f'</p><ul class="products">{cartes}</ul></body></html>'
    )
    return Site(
        "woocommerce",
        "/",
        {"/": lambda _: (200, "text/html", accueil, {}), "/wp-json/wc/store/v1/products": produits_store},
        lambda: [
            {
                "titre": p.titre,
                "prix": p.variantes[0].prix,
                "devise": "EUR",
                "marque": p.marque,
                "stock": _en_stock(p.variantes[0].stock),
                "image": image(p),
                "lien": f"{racine}/produit/{p.handle}/",
            }
            for p in liste
        ],
        DEMANDE_SANS_EAN,
        ("titre", "prix", "devise", "marque", "stock", "image", "lien"),
    )


# ── Données structurées ─────────────────────────────────────────────────────────────────────────────


def _plats() -> list[tuple[Produit, Variante]]:
    """Dans les données structurées, une variante est un `Product` à part, avec son offre et son prix."""
    return [(p, v) for p in produits(avec_variantes=True) for v in p.variantes]


def _nom(p: Produit, v: Variante) -> str:
    return p.titre if v.titre == "Default Title" else f"{p.titre} {v.titre}"


def _verite_structure(racine: str) -> list[dict[str, Any]]:
    return [
        {
            "titre": _nom(p, v),
            "prix": v.prix,
            "devise": "EUR",
            "marque": p.marque,
            "ean": v.ean,
            "stock": _en_stock(v.stock),
            "image": f"{racine}/media/{p.handle}-{v.id}.jpg",
            "lien": f"{racine}/p/{p.handle}-{v.id}",
        }
        for p, v in _plats()
    ]


def _page_structuree(
    racine: str, rendre: Callable[[list[tuple[Produit, Variante]]], tuple[str, str]]
) -> Callable[..., Reponse]:
    """Une page de liste : `rendre(tranche)` rend (en-tête, corps) ; le lien `rel=next` mène à la suivante."""
    plats = _plats()

    def page(chemin: str) -> Reponse:
        tranche, pages = _tranche(plats, chemin)
        numero, _ = _numero_et_taille(chemin)
        tete, corps = rendre(tranche)
        suite = f'<a rel="next" href="/catalogue?page={numero + 1}">Page suivante</a>' if numero < pages else ""
        html = f"<html><head><title>Catalogue</title>{tete}</head><body><h1>Catalogue</h1>{corps}{suite}</body></html>"
        return 200, "text/html", html, {}

    return page


def json_ld(racine: str) -> Site:
    def produit_ld(p: Produit, v: Variante) -> dict[str, Any]:
        lien = f"{racine}/p/{p.handle}-{v.id}"
        return {
            "@type": "Product",
            "name": _nom(p, v),
            "sku": v.sku,
            "gtin13": v.ean,
            "image": [f"{racine}/media/{p.handle}-{v.id}.jpg"],
            "brand": {"@type": "Brand", "name": p.marque},
            "url": lien,
            "offers": {
                "@type": "Offer",
                "price": f"{v.prix:.2f}",
                "priceCurrency": "EUR",
                "availability": DISPONIBILITE[v.stock],
                "url": lien,
            },
        }

    def rendre(tranche: list[tuple[Produit, Variante]]) -> tuple[str, str]:
        liste = {
            "@context": "https://schema.org",
            "@type": "ItemList",
            "itemListElement": [
                {"@type": "ListItem", "position": k + 1, "item": produit_ld(p, v)} for k, (p, v) in enumerate(tranche)
            ],
        }
        fil = {"@context": "https://schema.org", "@type": "BreadcrumbList", "itemListElement": []}
        tete = (
            f'<script type="application/ld+json">{json.dumps(fil)}</script>'
            f'<script type="application/ld+json">{json.dumps(liste)}</script>'
        )
        return tete, "<ul>" + "".join(f"<li>{_nom(p, v)}</li>" for p, v in tranche) + "</ul>"

    return Site(
        "json_ld_seul",
        "/catalogue",
        {"/catalogue": _page_structuree(racine, rendre)},
        lambda: _verite_structure(racine),
    )


def microdonnees(racine: str) -> Site:
    def carte(p: Produit, v: Variante) -> str:
        euros = f"{v.prix:.2f}".replace(".", ",")
        return (
            '<article class="produit" itemscope itemtype="https://schema.org/Product">'
            f'<a itemprop="url" href="/p/{p.handle}-{v.id}"><h2 itemprop="name">{_nom(p, v)}</h2></a>'
            f'<img itemprop="image" src="{racine}/media/{p.handle}-{v.id}.jpg" alt="">'
            '<span itemprop="brand" itemscope itemtype="https://schema.org/Brand">'
            f'<span itemprop="name">{p.marque}</span></span>'
            f'<meta itemprop="gtin13" content="{v.ean}">'
            '<div itemprop="offers" itemscope itemtype="https://schema.org/Offer">'
            '<meta itemprop="priceCurrency" content="EUR">'
            f'<span class="montant"><span itemprop="price" content="{v.prix:.2f}">{euros} €</span></span>'
            f'<link itemprop="availability" href="{DISPONIBILITE[v.stock]}">'
            "</div></article>"
        )

    def rendre(tranche: list[tuple[Produit, Variante]]) -> tuple[str, str]:
        return "", "<main>" + "".join(carte(p, v) for p, v in tranche) + "</main>"

    return Site(
        "microdonnees_seules",
        "/catalogue",
        {"/catalogue": _page_structuree(racine, rendre)},
        lambda: _verite_structure(racine),
    )


DEMANDE_SITEMAP = "titre, prix et lien de chaque produit"


def sitemap_produits(racine: str, avec_index: bool) -> Site:
    """Une boutique sans liste ni API : un sitemap de produits (ou un index dont le fichier des produits vient en
    premier,
    suivi d'un fichier de pages) annonce les fiches. L'accueil ne dit rien des produits."""
    liste = produits(avec_variantes=False)

    def fiche(p: Produit) -> str:
        v = p.variantes[0]
        euros = f"{v.prix:.2f}".replace(".", ",")
        return (
            f"<html><head><title>{p.titre} | Boutique</title></head><body><header>Boutique en ligne</header>"
            f'<main><h1 class="product-title">{p.titre}</h1><div class="product-price">'
            f'<span class="price">{euros} €</span></div></main></body></html>'
        )

    urlset = "".join(f"<url><loc>{racine}/produit/{p.handle}</loc><lastmod>2026-11-20</lastmod></url>" for p in liste)
    produits_xml = f'<?xml version="1.0"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{urlset}</urlset>'
    pages_xml = (
        '<?xml version="1.0"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
        f"<url><loc>{racine}/a-propos</loc></url><url><loc>{racine}/contact</loc></url></urlset>"
    )
    index = (
        '<?xml version="1.0"?><sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
        f"<sitemap><loc>{racine}/sitemap_products_1.xml</loc></sitemap>"
        f"<sitemap><loc>{racine}/sitemap_pages_1.xml</loc></sitemap></sitemapindex>"
    )
    accueil = (
        "<html><head><title>Boutique</title></head><body><h1>Boutique</h1><p>"
        + "Bienvenue dans notre boutique en ligne, retrouvez nos produits. " * 8
        + "</p></body></html>"
    )
    routes: dict[str, Callable[[str], Reponse]] = {
        "/": lambda _: (200, "text/html", accueil, {}),
        "/sitemap.xml": lambda _: (200, "application/xml", index if avec_index else produits_xml, {}),
        "/sitemap_products_1.xml": lambda _: (200, "application/xml", produits_xml, {}),
        "/sitemap_pages_1.xml": lambda _: (200, "application/xml", pages_xml, {}),
    }
    for p in liste:
        routes[f"/produit/{p.handle}"] = lambda _, p=p: (200, "text/html", fiche(p), {})
    return Site(
        "sitemap_index" if avec_index else "sitemap_produits",
        "/",
        routes,
        lambda: [
            {"titre": p.titre, "prix": p.variantes[0].prix, "lien": f"{racine}/produit/{p.handle}"} for p in liste
        ],
        DEMANDE_SITEMAP,
        ("titre", "prix", "lien"),
        robots=f"User-agent: *\nAllow: /\nSitemap: {racine}/sitemap.xml\n",
    )


SITES: dict[str, Callable[[str], Site]] = {
    "shopify": shopify,
    "woocommerce": woocommerce,
    "json_ld": json_ld,
    "microdonnees": microdonnees,
}


# ── La mesure ───────────────────────────────────────────────────────────────────────────────────────


def mesurer(lignes: list[dict[str, Any]], verite: list[dict[str, Any]], champs: tuple[str, ...]) -> dict[str, float]:
    """Contre la vérité, par clé `lien` : complétude (cases remplies sur les cases attendues), exactitude (cases égales
    sur les cases remplies des lignes retrouvées) et rappel (lignes de la vérité retrouvées)."""
    par_lien = {ligne.get("lien"): ligne for ligne in lignes}
    remplies = justes = cases = trouvees = 0
    for attendu in verite:
        ligne = par_lien.get(attendu["lien"])
        voulu = {c: attendu[c] for c in champs if c in attendu}
        cases += len(voulu)
        if ligne is None:
            continue
        trouvees += 1
        for champ, valeur in voulu.items():
            lue = ligne.get(champ)
            if lue not in (None, ""):
                remplies += 1
                justes += lue == valeur
    return {
        "completude": remplies / cases if cases else 0.0,
        "exactitude": justes / remplies if remplies else 0.0,
        "rappel": trouvees / len(verite) if verite else 0.0,
    }
