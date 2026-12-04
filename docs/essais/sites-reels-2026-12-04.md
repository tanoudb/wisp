# Sites d'entraînement réels : `wisp "<demande>" <adresse>` contre les recettes écrites à la main (2026-12-04)

Banc reproductible : `uv run python scripts/banc_sites_reels.py` (une passe par site, petit débit, robots.txt lu par la
commande). Sites : ceux de `exemples/`, publiés pour s'entraîner à la récolte, seules adresses extérieures permises.

## Résultat

**10 site(s) sur 10** atteignent complétude ≥ 90%, exactitude ≥ 95% et rappel ≥ 95% (critère : tous) : **critère tenu**.

| Site | Méthode | Lignes | Complétude | Exactitude | Rappel | Temps (commande) | Pages | Verdict |
|---|---|---:|---:|---:|---:|---:|---:|---|
| books-toscrape | M6 | 60 | 100,0% | 100,0% | 100,0% (20/20) | 22.3 s | 3 | tenu |
| quotes-toscrape | M6 | 20 | 100,0% | 100,0% | 100,0% (20/20) | 12.3 s | 2 | tenu |
| pays-scrapethissite | M6 | 250 | 99,8% | 100,0% | 100,0% (250/250) | 2.7 s | ? | tenu |
| web-scraping-dev | M6 | 10 | 100,0% | 100,0% | 100,0% (8/8) | 19.9 s | 2 | tenu |
| books-toscrape-fiches | M9 | 20 | 100,0% | 100,0% | 100,0% (20/20) | 180.4 s | 21 | tenu |
| web-scraping-dev-produits | M9 | 10 | 100,0% | 100,0% | 100,0% (10/10) | 109.0 s | 12 | tenu |
| web-scraping-dev-avis | M7 | 20 | 100,0% | 100,0% | 100,0% (20/20) | 31.9 s | ? | tenu |
| quotes-toscrape-scroll | M1 | 10 | 100,0% | 100,0% | 100,0% (10/10) | 8.2 s | ? | tenu |
| oscars-scrapethissite | M1 | 16 | 100,0% | 100,0% | 100,0% (16/16) | 0.9 s | ? | tenu |
| quotes-toscrape-js | M4 | 10 | 100,0% | 100,0% | 100,0% (10/10) | 1.0 s | ? | tenu |

Définitions (écrites avant la mesure) : complétude = valeurs remplies sur les champs de la demande ; exactitude = parmi
les valeurs remplies des lignes retrouvées dans la référence, part égale à la référence ; rappel = lignes de la
référence que la commande a aussi lues. « Pages » : pages lues par la récolte de la commande (hors essai).

## Par site

### books-toscrape

- Adresse : `https://books.toscrape.com/`
- Demande : « titre, prix, note et lien de chaque livre »
- Référence : `exemples/books-toscrape.yaml` (`--pages-max 21`, 20 lignes, 24.7 s)
- Commande : `--pages-max 3`, code de sortie 0, 60 lignes, 22.3 s
- Champs remplis : titre 60/60, prix 60/60, note 60/60, lien 60/60
- Champs sans équivalent dans la référence (hors exactitude) : aucun
- Remarque : liste de 20 livres par page ; la référence lit la fiche de chaque livre

### quotes-toscrape

- Adresse : `https://quotes.toscrape.com/`
- Demande : « texte, auteur et étiquettes de chaque citation »
- Référence : `exemples/quotes-toscrape.yaml` (`--pages-max 2`, 20 lignes, 0.8 s)
- Commande : `--pages-max 2`, code de sortie 0, 20 lignes, 12.3 s
- Champs remplis : texte 20/20, auteur 20/20, etiquettes 20/20
- Champs sans équivalent dans la référence (hors exactitude) : aucun

### pays-scrapethissite

- Adresse : `https://www.scrapethissite.com/pages/simple/`
- Demande : « nom, capitale, population et superficie de chaque pays »
- Référence : `exemples/pays-scrapethissite.yaml` (`--pages-max 1`, 250 lignes, 0.7 s)
- Commande : `--pages-max 1`, code de sortie 0, 250 lignes, 2.7 s
- Champs remplis : nom 250/250, capitale 250/250, population 250/250, surface 248/250
- Champs sans équivalent dans la référence (hors exactitude) : aucun
- Remarque : 250 pays sur une page

### web-scraping-dev

- Adresse : `https://web-scraping.dev/products`
- Demande : « titre, prix, lien et image de chaque produit »
- Référence : `exemples/web-scraping-dev-sitemap.yaml` (`--pages-max 8`, 8 lignes, 16.4 s)
- Commande : `--pages-max 2`, code de sortie 0, 10 lignes, 19.9 s
- Champs remplis : titre 10/10, prix 10/10, lien 10/10, image 10/10
- Champs sans équivalent dans la référence (hors exactitude) : prix, image
- Remarque : la référence lit les fiches du sitemap (ld+json), la commande la liste HTML

### books-toscrape-fiches

- Adresse : `https://books.toscrape.com/`
- Demande : « titre, prix, upc, stock et description de chaque livre »
- Référence : `exemples/books-toscrape-fiches.yaml` (`--pages-max 21`, 20 lignes, 22.7 s)
- Commande : `--pages-max 21`, code de sortie 0, 20 lignes, 180.4 s
- Champs remplis : titre 20/20, prix 20/20, reference 20/20, stock 20/20, description 20/20
- Champs sans équivalent dans la référence (hors exactitude) : aucun
- Remarque : M9 : la liste ne donne que les liens ; UPC, stock et description sont dans la fiche (libellés, pas de classe). Le stock est comparé tel que la page l'écrit (« In stock (22 available) »), la demande ne disant pas un nombre

### web-scraping-dev-produits

- Adresse : `https://web-scraping.dev/products`
- Demande : « titre, prix, marque et description de chaque produit »
- Référence : `exemples/web-scraping-dev-produits.yaml` (`--pages-max 12`, 10 lignes, 22.5 s)
- Commande : `--pages-max 12`, code de sortie 0, 10 lignes, 109.0 s
- Champs remplis : titre 10/10, prix 10/10, marque 10/10, description 10/10
- Champs sans équivalent dans la référence (hors exactitude) : prix
- Remarque : M9 : la marque est une ligne du tableau des caractéristiques (libellé « brand »)

### web-scraping-dev-avis

- Adresse : `https://web-scraping.dev/reviews`
- Demande : « texte et date de chaque avis »
- Référence : `exemples/web-scraping-dev-avis.yaml` (`--pages-max 1`, 20 lignes, 6.1 s)
- Commande : `--pages-max 1`, code de sortie 0, 20 lignes, 31.9 s
- Champs remplis : texte 20/20, date 20/20
- Champs sans équivalent dans la référence (hors exactitude) : aucun
- Remarque : M7 : le HTML servi n'a aucun avis (un JavaScript les écrit) ; le lot de l'ouverture est lu, le bouton « Load More » n'est pas cliqué (limite dite par la commande)

### quotes-toscrape-scroll

- Adresse : `https://quotes.toscrape.com/scroll`
- Demande : « texte, auteur et étiquettes de chaque citation »
- Référence : `exemples/quotes-toscrape-scroll.yaml` (`--pages-max 1`, 10 lignes, 8.2 s)
- Commande : `--pages-max 1`, code de sortie 0, 10 lignes, 8.2 s
- Champs remplis : texte 10/10, auteur 10/10, etiquettes 10/10
- Champs sans équivalent dans la référence (hors exactitude) : aucun
- Remarque : page à défilement infini écrite par JavaScript : le lot de l'ouverture (10 citations), sans défiler

### oscars-scrapethissite

- Adresse : `https://www.scrapethissite.com/pages/ajax-javascript/?ajax=true&year=2015`
- Demande : « titre, nominations et année de chaque film »
- Référence : `exemples/oscars-scrapethissite.yaml` (`--pages-max 1`, 16 lignes, 0.3 s)
- Commande : `--pages-max 1`, code de sortie 0, 16 lignes, 0.9 s
- Champs remplis : titre 16/16, nominations 16/16, annee 16/16
- Champs sans équivalent dans la référence (hors exactitude) : aucun
- Remarque : l'appel JSON de la page des Oscars (année 2015), adresse donnée à la commande

### quotes-toscrape-js

- Adresse : `https://quotes.toscrape.com/js/`
- Demande : « texte, auteur et étiquettes de chaque citation »
- Référence : `exemples/quotes-toscrape-json.yaml` (`--pages-max 1`, 10 lignes, 0.5 s)
- Commande : `--pages-max 1`, code de sortie 0, 10 lignes, 1.0 s
- Champs remplis : texte 10/10, auteur 10/10, etiquettes 10/10
- Champs sans équivalent dans la référence (hors exactitude) : aucun
- Remarque : page rendue par JavaScript : les citations sont dans un `var data` du HTML
