# Sites d'entraînement réels : `wisp "<demande>" <adresse>` contre les recettes écrites à la main (2026-12-04)

Banc reproductible : `uv run python scripts/banc_sites_reels.py` (une passe par site, petit débit, robots.txt lu par la
commande). Sites : ceux de `exemples/`, publiés pour s'entraîner à la récolte, seules adresses extérieures permises.

## Résultat

**11 site(s) sur 12** atteignent complétude ≥ 90%, exactitude ≥ 95% et rappel ≥ 95% (critère : tous) : **critère non tenu**.

| Site | Méthode | Lignes | Complétude | Exactitude | Rappel | Temps (commande) | Pages | Verdict |
|---|---|---:|---:|---:|---:|---:|---:|---|
| books-toscrape | M6 | 60 | 100,0% | 100,0% | 100,0% (20/20) | 3.0 s | 3 | tenu |
| quotes-toscrape | M6 | 100 | 99,0% | 100,0% | 100,0% (100/100) | 4.5 s | 10 | tenu |
| pays-scrapethissite | M6 | 250 | 99,8% | 100,0% | 100,0% (250/250) | 2.4 s | ? | tenu |
| web-scraping-dev | M6 | 10 | 100,0% | 100,0% | 100,0% (8/8) | 6.9 s | 2 | tenu |
| books-toscrape-fiches | M9 | 20 | 100,0% | 100,0% | 100,0% (20/20) | 10.1 s | 21 | tenu |
| web-scraping-dev-produits | M9 | 10 | 100,0% | 100,0% | 100,0% (10/10) | 27.7 s | 12 | tenu |
| web-scraping-dev-avis | M7 | 96 | 100,0% | 100,0% | 100,0% (96/96) | 61.6 s | ? | tenu |
| web-scraping-dev-temoignages | M7 | 60 | 100,0% | 100,0% | 100,0% (60/60) | 95.4 s | ? | tenu |
| quotes-toscrape-scroll | M1 | 100 | 99,0% | 100,0% | 100,0% (100/100) | 11.9 s | 10 | tenu |
| quotes-toscrape-api | M1 | 100 | 99,0% | 100,0% | 100,0% (100/100) | 4.5 s | 10 | tenu |
| oscars-scrapethissite | M1 | 16 | 100,0% | 100,0% | 100,0% (16/16) | 0.7 s | ? | tenu |
| quotes-toscrape-js | M4 | 10 | 100,0% | 100,0% | 10,0% (10/100) | 1.3 s | 1 | sous le seuil |

Définitions (écrites avant la mesure) : complétude = valeurs remplies sur les champs de la demande ; exactitude = parmi
les valeurs remplies des lignes retrouvées dans la référence, part égale à la référence ; rappel = lignes de la
référence que la commande a aussi lues. « Pages » : pages lues par la récolte de la commande (hors essai).

## Par site

### books-toscrape

- Adresse : `https://books.toscrape.com/`
- Demande : « titre, prix, note et lien de chaque livre »
- Référence : `exemples/books-toscrape.yaml` (`--pages-max 21`, 20 lignes, 24.8 s)
- Commande : `--pages-max 3`, code de sortie 0, 60 lignes, 3.0 s
- Champs remplis : titre 60/60, prix 60/60, note 60/60, lien 60/60
- Champs sans équivalent dans la référence (hors exactitude) : aucun
- Remarque : liste de 20 livres par page ; la référence lit la fiche de chaque livre

### quotes-toscrape

- Adresse : `https://quotes.toscrape.com/`
- Demande : « texte, auteur et étiquettes de chaque citation »
- Référence : `exemples/quotes-toscrape.yaml` (`--pages-max 10`, 100 lignes, 11.4 s)
- Commande : `--pages-max 10`, code de sortie 0, 100 lignes, 4.5 s
- Champs remplis : texte 100/100, auteur 100/100, etiquettes 97/100
- Champs sans équivalent dans la référence (hors exactitude) : aucun
- Remarque : les 10 pages du site HTML (100 citations), la page suivante par le lien « Next »

### pays-scrapethissite

- Adresse : `https://www.scrapethissite.com/pages/simple/`
- Demande : « nom, capitale, population et superficie de chaque pays »
- Référence : `exemples/pays-scrapethissite.yaml` (`--pages-max 1`, 250 lignes, 1.0 s)
- Commande : `--pages-max 1`, code de sortie 0, 250 lignes, 2.4 s
- Champs remplis : nom 250/250, capitale 250/250, population 250/250, surface 248/250
- Champs sans équivalent dans la référence (hors exactitude) : aucun
- Remarque : 250 pays sur une page

### web-scraping-dev

- Adresse : `https://web-scraping.dev/products`
- Demande : « titre, prix, lien et image de chaque produit »
- Référence : `exemples/web-scraping-dev-sitemap.yaml` (`--pages-max 8`, 8 lignes, 16.5 s)
- Commande : `--pages-max 2`, code de sortie 0, 10 lignes, 6.9 s
- Champs remplis : titre 10/10, prix 10/10, lien 10/10, image 10/10
- Champs sans équivalent dans la référence (hors exactitude) : prix, image
- Remarque : la référence lit les fiches du sitemap (ld+json), la commande la liste HTML

### books-toscrape-fiches

- Adresse : `https://books.toscrape.com/`
- Demande : « titre, prix, upc, stock et description de chaque livre »
- Référence : `exemples/books-toscrape-fiches.yaml` (`--pages-max 21`, 20 lignes, 21.9 s)
- Commande : `--pages-max 21`, code de sortie 0, 20 lignes, 10.1 s
- Champs remplis : titre 20/20, prix 20/20, reference 20/20, stock 20/20, description 20/20
- Champs sans équivalent dans la référence (hors exactitude) : aucun
- Remarque : M9 : la liste ne donne que les liens ; UPC, stock et description sont dans la fiche (libellés, pas de classe). Le stock est comparé tel que la page l'écrit (« In stock (22 available) »), la demande ne disant pas un nombre

### web-scraping-dev-produits

- Adresse : `https://web-scraping.dev/products`
- Demande : « titre, prix, marque et description de chaque produit »
- Référence : `exemples/web-scraping-dev-produits.yaml` (`--pages-max 12`, 10 lignes, 22.5 s)
- Commande : `--pages-max 12`, code de sortie 0, 10 lignes, 27.7 s
- Champs remplis : titre 10/10, prix 10/10, marque 10/10, description 10/10
- Champs sans équivalent dans la référence (hors exactitude) : prix
- Remarque : M9 : la marque est une ligne du tableau des caractéristiques (libellé « brand »)

### web-scraping-dev-avis

- Adresse : `https://web-scraping.dev/reviews`
- Demande : « texte et date de chaque avis »
- Référence : `docs/essais/references/web-scraping-dev-avis.jsonl` (lue hors de Wisp par `scripts/references_banc.py`, 96 lignes)
- Commande : `--pages-max 1`, code de sortie 0, 96 lignes, 61.6 s
- Champs remplis : texte 96/96, date 96/96
- Champs sans équivalent dans la référence (hors exactitude) : aucun
- Remarque : M7 : le HTML servi n'a aucun avis (un JavaScript les écrit, 20 par lot, bouton « Load More ») ; la commande clique le bouton jusqu'à la fin (96 avis). Référence : le POST GraphQL du site lu lot par lot hors de Wisp

### web-scraping-dev-temoignages

- Adresse : `https://web-scraping.dev/testimonials`
- Demande : « texte de chaque témoignage »
- Référence : `docs/essais/references/web-scraping-dev-temoignages.jsonl` (lue hors de Wisp par `scripts/references_banc.py`, 60 lignes)
- Commande : `--pages-max 1`, code de sortie 0, 60 lignes, 95.4 s
- Champs remplis : texte 60/60
- Champs sans équivalent dans la référence (hors exactitude) : aucun
- Remarque : M7 : défilement infini (htmx, 10 témoignages par lot, 60 en tout) ; les lots sont des fragments HTML que le site ne sert qu'avec des en-têtes (aucune API lisible par une recette) : la commande défile. Référence : les 6 lots lus hors de Wisp avec les en-têtes du site

### quotes-toscrape-scroll

- Adresse : `https://quotes.toscrape.com/scroll`
- Demande : « texte, auteur et étiquettes de chaque citation »
- Référence : `exemples/quotes-toscrape-api.yaml` (`--pages-max 10`, 100 lignes, 11.7 s)
- Commande : `--pages-max 30`, code de sortie 0, 100 lignes, 11.9 s
- Champs remplis : texte 100/100, auteur 100/100, etiquettes 97/100
- Champs sans équivalent dans la référence (hors exactitude) : aucun
- Remarque : page à défilement infini écrite par JavaScript : la commande trouve l'API de la page (`/api/quotes?page=1`), en reconnaît la pagination (`page`, `has_next`) et lit les 10 lots (100 citations). Référence écrite à la main : les 10 adresses de l'API en départs, sans la pagination de Wisp

### quotes-toscrape-api

- Adresse : `https://quotes.toscrape.com/api/quotes?page=1`
- Demande : « texte, auteur et étiquettes de chaque citation »
- Référence : `exemples/quotes-toscrape-api.yaml` (`--pages-max 10`, 100 lignes, 12.1 s)
- Commande : `--pages-max 30`, code de sortie 0, 100 lignes, 4.5 s
- Champs remplis : texte 100/100, auteur 100/100, etiquettes 97/100
- Champs sans équivalent dans la référence (hors exactitude) : aucun
- Remarque : l'appel JSON de la page à défilement, adresse donnée à la commande : 10 pages d'API (100 citations)

### oscars-scrapethissite

- Adresse : `https://www.scrapethissite.com/pages/ajax-javascript/?ajax=true&year=2015`
- Demande : « titre, nominations et année de chaque film »
- Référence : `exemples/oscars-scrapethissite.yaml` (`--pages-max 1`, 16 lignes, 0.4 s)
- Commande : `--pages-max 1`, code de sortie 0, 16 lignes, 0.7 s
- Champs remplis : titre 16/16, nominations 16/16, annee 16/16
- Champs sans équivalent dans la référence (hors exactitude) : aucun
- Remarque : l'appel JSON de la page des Oscars (année 2015), adresse donnée à la commande

### quotes-toscrape-js

- Adresse : `https://quotes.toscrape.com/js/`
- Demande : « texte, auteur et étiquettes de chaque citation »
- Référence : `exemples/quotes-toscrape-json.yaml` (`--pages-max 10`, 100 lignes, 8.0 s)
- Commande : `--pages-max 10`, code de sortie 0, 10 lignes, 1.3 s
- Champs remplis : texte 10/10, auteur 10/10, etiquettes 10/10
- Champs sans équivalent dans la référence (hors exactitude) : aucun
- Remarque : page rendue par JavaScript : les citations sont dans un `var data` du HTML, 10 pages (100 citations)
