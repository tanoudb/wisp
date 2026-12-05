# Les plateformes marchandes connues

Les sites marchands (mode, high-tech, petites annonces) tournent souvent sur une plateforme qui publie ses produits sous
une forme documentée. Le profil la reconnaît ; le plan met alors la voie la plus directe en tête, avant toute lecture de
page. Un faux site local fidèle à chaque format sert de banc ; **aucun vrai site marchand n'est visité** pour cela.

| Source | Reconnue par | Voie directe | Méthode du plan |
|---|---|---|---|
| Shopify | `cdn.shopify.com`, `Shopify.shop/theme/currency`, `.myshopify.com` dans la page, **puis** `/products.json` qui répond | `/products.json?limit=250&page=N` | M1 |
| WooCommerce | `wp-content/plugins/woocommerce`, `wp-json/wc/`, `content="WooCommerce …"` dans la page, **puis** la Store API qui répond | `/wp-json/wc/store/v1/products?per_page=100&page=N` | M1 |
| JSON-LD schema.org | un bloc `ld+json` qui porte des `Product` (seuls, dans un `ItemList`, ou dans un `@graph`) | la page elle-même | M4 (`ld+json`) |
| Microdonnées | des `itemscope itemtype=…/Product` dans la page | la page elle-même | M4 (`microdata`) |
| Sitemap de produits | `Sitemap:` de robots.txt | les adresses du sitemap, puis les fiches | M5 |

Une page sans signature de plateforme ne coûte **aucune requête de plus** : la preuve (une requête vers l'API) n'est
faite que sur signature, et seulement vers une adresse que robots.txt permet. L'Open Graph `product:*` n'est pas lu à ce
jour (voir « Ce qui n'est pas fait »).

## Ce que la recette lit

- **Shopify** : une ligne **par variante**, qui garde son prix propre (`price`, une chaîne « 19.99 »), son code-barres
  (`barcode`), sa référence (`sku`) et sa disponibilité (`available`). Le titre, la marque (`vendor`) et l'image sont ceux
  du produit (`parent.title`). Le lien est `/products/<handle>?variant=<id>`. La devise n'est pas dans le JSON : elle est
  lue dans la page (`Shopify.currency`, sinon `og:price:currency`) et écrite comme constante ; sans elle, `devise` n'est
  pas lue et l'avertissement le dit.
- **WooCommerce** : une ligne par produit. Le prix est en plus petite unité (`prices.price` = « 1999 » avec
  `currency_minor_unit` = 2) : la recette écrit `diviseur: 100` ; la devise est `prices.currency_code`. Le code-barres
  n'est pas publié par la Store API : `ean` n'est pas lu (avertissement), rien n'est deviné.
- **JSON-LD et microdonnées** : mêmes objets, mêmes chemins (`offers.price`, `offers.lowPrice`, `offers[0].price`,
  `brand.name`, `gtin13`…, `marchands.CHEMINS_PRODUIT`). Pour chaque champ, le premier chemin qui donne une valeur
  sur au moins la moitié de l'échantillon est écrit. La disponibilité (`InStock`, `OutOfStock`, avec ou sans
  `https://schema.org/`) devient `en_stock` ou `rupture`. Les microdonnées sont lues par `src/wisp/microdonnees.py` : chaque
  `itemprop` appartient à son `itemscope` le plus proche (le nom de la marque n'est pas celui du produit) ; `content`
  passe avant le texte affiché (« 49.90 » derrière « 49,90 € »).
- Le prix est toujours un nombre ; la devise est un champ à part (`devise`).
- Une image est une donnée : son adresse doit être absolue mais peut vivre hors du site (CDN) sans écarter la ligne
  (`qualite.CHAMPS_MEDIA`). Une devise identique partout n'est pas une alerte (`qualite.CHAMPS_CONSTANTS`).

## Les gestes de recette ajoutés

- `json: {bloc: reponse, elements: "products[*]", dans: "variants[*]"}` : un enregistrement par sous-élément, qui garde
  son parent sous la clé `parent` (`parent.title`).
- `diviseur: 100` (format `nombre`) : un prix en centimes devient un nombre.
- `gabarit: "/products/{parent.handle}?variant={id}"` : un texte construit avec des valeurs du JSON (chaque `{chemin}`
  est une valeur unique, sinon le champ est vide) ; sans accolade, une constante.
- bloc `microdata` : les `itemscope` de la page, lus comme du JSON-LD.

Mots de la demande ajoutés : `devise` (monnaie, currency) et `ean` (gtin, code-barres) ; `vendor` est un indice de `marque`.

## Mesure

`uv run python -m pytest tests/test_marchands_banc.py -q -s` affiche, pour chaque faux site, la méthode retenue, le nombre
de lignes, la complétude, l'exactitude et le rappel contre la vérité du faux site. Critère : complétude ≥ 90 %,
exactitude ≥ 95 %, rappel ≥ 95 %, par la voie directe (la méthode attendue est retenue et aucune page de fiche n'est lue).
`tests/test_marchands_sitemap.py` vérifie qu'un sitemap de produits (fichier d'adresses, ou index dont le fichier des
produits est le premier) sert de source d'adresses.

## Ce qui n'est pas fait

- Les formats viennent de la documentation publique telle qu'on la connaît, pas d'une lecture de vrais sites : un champ
  ou une version de plateforme qui s'en écarte (le champ `brands` de la Store API, le code-barres de WooCommerce) se
  verra à la première vraie récolte.
- WooCommerce : pas de variations (un produit variable est une ligne au prix minimal du produit parent) ; les entités HTML
  du nom (`&amp;`) ne sont pas décodées.
- Shopify : un site dont la devise ne s'affiche pas dans la page n'a pas de `devise`.
- Un index de sitemap dont le fichier des produits n'est pas le premier : seul le premier fichier d'adresses est lu.
- Open Graph `product:*` (prix et devise sur une fiche) n'est pas lu.
