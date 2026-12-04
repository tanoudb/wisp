# Sites d'entraînement réels : `wisp "<demande>" <adresse>` contre les recettes écrites à la main (2026-12-04)

Banc reproductible : `uv run python scripts/banc_sites_reels.py` (une passe par site, petit débit, robots.txt lu par la
commande). Sites : ceux de `exemples/`, publiés pour s'entraîner à la récolte, seules adresses extérieures permises.

## Résultat

**6 site(s) sur 6** atteignent complétude ≥ 90% et exactitude ≥ 95% (critère : au moins 4 sur 6) : **critère tenu**.

| Site | Méthode | Lignes | Complétude | Exactitude | Rappel | Temps (commande) | Pages | Verdict |
|---|---|---:|---:|---:|---:|---:|---:|---|
| books-toscrape | M6 | 60 | 100,0% | 100,0% | 100,0% (20/20) | 14.5 s | 3 | tenu |
| quotes-toscrape | M6 | 20 | 100,0% | 100,0% | 100,0% (20/20) | 17.9 s | 2 | tenu |
| pays-scrapethissite | M6 | 250 | 99,8% | 100,0% | 100,0% (250/250) | 2.8 s | ? | tenu |
| web-scraping-dev | M6 | 10 | 100,0% | 100,0% | 100,0% (8/8) | 11.3 s | 2 | tenu |
| oscars-scrapethissite | M1 | 16 | 100,0% | 100,0% | 100,0% (16/16) | 0.8 s | ? | tenu |
| quotes-toscrape-js | M4 | 10 | 100,0% | 100,0% | 100,0% (10/10) | 1.0 s | ? | tenu |

Définitions (écrites avant la mesure) : complétude = valeurs remplies sur les champs de la demande ; exactitude = parmi
les valeurs remplies des lignes retrouvées dans la référence, part égale à la référence ; rappel = lignes de la
référence que la commande a aussi lues. « Pages » : pages lues par la récolte de la commande (hors essai).

## Par site

### books-toscrape

- Adresse : `https://books.toscrape.com/`
- Demande : « titre, prix, note et lien de chaque livre »
- Référence : `exemples/books-toscrape.yaml` (`--pages-max 21`, 20 lignes, 24.2 s)
- Commande : `--pages-max 3`, code de sortie 0, 60 lignes, 14.5 s
- Champs remplis : titre 60/60, prix 60/60, note 60/60, lien 60/60
- Champs sans équivalent dans la référence (hors exactitude) : aucun
- Remarque : liste de 20 livres par page ; la référence lit la fiche de chaque livre

### quotes-toscrape

- Adresse : `https://quotes.toscrape.com/`
- Demande : « texte, auteur et étiquettes de chaque citation »
- Référence : `exemples/quotes-toscrape.yaml` (`--pages-max 2`, 20 lignes, 1.0 s)
- Commande : `--pages-max 2`, code de sortie 0, 20 lignes, 17.9 s
- Champs remplis : texte 20/20, auteur 20/20, etiquettes 20/20
- Champs sans équivalent dans la référence (hors exactitude) : aucun

### pays-scrapethissite

- Adresse : `https://www.scrapethissite.com/pages/simple/`
- Demande : « nom, capitale, population et superficie de chaque pays »
- Référence : `exemples/pays-scrapethissite.yaml` (`--pages-max 1`, 250 lignes, 0.8 s)
- Commande : `--pages-max 1`, code de sortie 0, 250 lignes, 2.8 s
- Champs remplis : nom 250/250, capitale 250/250, population 250/250, surface 248/250
- Champs sans équivalent dans la référence (hors exactitude) : aucun
- Remarque : 250 pays sur une page

### web-scraping-dev

- Adresse : `https://web-scraping.dev/products`
- Demande : « titre, prix, lien et image de chaque produit »
- Référence : `exemples/web-scraping-dev-sitemap.yaml` (`--pages-max 8`, 8 lignes, 17.2 s)
- Commande : `--pages-max 2`, code de sortie 0, 10 lignes, 11.3 s
- Champs remplis : titre 10/10, prix 10/10, lien 10/10, image 10/10
- Champs sans équivalent dans la référence (hors exactitude) : prix, image
- Remarque : la référence lit les fiches du sitemap (ld+json), la commande la liste HTML

### oscars-scrapethissite

- Adresse : `https://www.scrapethissite.com/pages/ajax-javascript/?ajax=true&year=2015`
- Demande : « titre, nominations et année de chaque film »
- Référence : `exemples/oscars-scrapethissite.yaml` (`--pages-max 1`, 16 lignes, 0.3 s)
- Commande : `--pages-max 1`, code de sortie 0, 16 lignes, 0.8 s
- Champs remplis : titre 16/16, nominations 16/16, annee 16/16
- Champs sans équivalent dans la référence (hors exactitude) : aucun
- Remarque : l'appel JSON de la page des Oscars (année 2015), adresse donnée à la commande

### quotes-toscrape-js

- Adresse : `https://quotes.toscrape.com/js/`
- Demande : « texte, auteur et étiquettes de chaque citation »
- Référence : `exemples/quotes-toscrape-json.yaml` (`--pages-max 1`, 10 lignes, 0.4 s)
- Commande : `--pages-max 1`, code de sortie 0, 10 lignes, 1.0 s
- Champs remplis : texte 10/10, auteur 10/10, etiquettes 10/10
- Champs sans équivalent dans la référence (hors exactitude) : aucun
- Remarque : page rendue par JavaScript : les citations sont dans un `var data` du HTML
