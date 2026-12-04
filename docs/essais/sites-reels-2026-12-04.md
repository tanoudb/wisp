# Sites d'entraînement réels : `wisp "<demande>" <adresse>` contre les recettes écrites à la main (2026-12-04)

Banc reproductible : `uv run python scripts/banc_sites_reels.py` (une passe par site, petit débit, robots.txt lu par la
commande). Sites : ceux de `exemples/`, publiés pour s'entraîner à la récolte, seules adresses extérieures permises.

## Résultat

**3 site(s) sur 6** atteignent complétude ≥ 90% et exactitude ≥ 95% (critère : au moins 4 sur 6) : **critère non tenu**.

| Site | Méthode | Lignes | Complétude | Exactitude | Rappel | Temps (commande) | Pages | Verdict |
|---|---|---:|---:|---:|---:|---:|---:|---|
| books-toscrape | M6 | 60 | 100,0% | 100,0% | 100,0% (20/20) | 22.4 s | 3 | tenu |
| quotes-toscrape | — | 0 | 0,0% | — | 0,0% (0/20) | 1.1 s | ? | arrêt : Arrêt : la recette écrite est refusée par le contrôle de format : recette fautive (recette fabriquée (quotes-toscrape-com)) :?  - pages.liste.enregistrements[0] (ligne 21) : cle : le champ « etiquettes » est une liste (tous), il ne peut pas servir de clé |
| pays-scrapethissite | M6 | 230 | 100,0% | 100,0% | 92,0% (230/250) | 2.7 s | ? | tenu |
| web-scraping-dev | M6 | 5 | 100,0% | 100,0% | 62,5% (5/8) | 3.4 s | 1 | tenu |
| oscars-scrapethissite | — | 0 | 0,0% | — | 0,0% (0/0) | 0.6 s | ? | arrêt : Arrêt : aucune méthode n'a donné d'enregistrement : rien à récolter avec ce plan |
| quotes-toscrape-js | — | 0 | 0,0% | — | 0,0% (0/10) | 0.6 s | ? | arrêt : Arrêt : la recette écrite est refusée par le contrôle de format : recette fautive (recette fabriquée (quotes-toscrape-com)) :?  - pages.liste.enregistrements[0] (ligne 18) : cle : le champ « etiquettes » est une liste (tous), il ne peut pas servir de clé |

Définitions (écrites avant la mesure) : complétude = valeurs remplies sur les champs de la demande ; exactitude = parmi
les valeurs remplies des lignes retrouvées dans la référence, part égale à la référence ; rappel = lignes de la
référence que la commande a aussi lues. « Pages » : pages lues par la récolte de la commande (hors essai).

## Par site

### books-toscrape

- Adresse : `https://books.toscrape.com/`
- Demande : « titre, prix, note et lien de chaque livre »
- Référence : `exemples/books-toscrape.yaml` (`--pages-max 21`, 20 lignes, 21.9 s)
- Commande : `--pages-max 3`, code de sortie 0, 60 lignes, 22.4 s
- Champs remplis : titre 60/60, prix 60/60, note 60/60, lien 60/60
- Champs sans équivalent dans la référence (hors exactitude) : aucun
- Remarque : liste de 20 livres par page ; la référence lit la fiche de chaque livre

### quotes-toscrape

- Adresse : `https://quotes.toscrape.com/`
- Demande : « texte, auteur et étiquettes de chaque citation »
- Référence : `exemples/quotes-toscrape.yaml` (`--pages-max 2`, 20 lignes, 1.1 s)
- Commande : `--pages-max 2`, code de sortie 1, 0 lignes, 1.1 s
- Champs remplis : —
- Champs sans équivalent dans la référence (hors exactitude) : aucun
- Arrêt de la commande : Arrêt : la recette écrite est refusée par le contrôle de format : recette fautive (recette fabriquée (quotes-toscrape-com)) :?  - pages.liste.enregistrements[0] (ligne 21) : cle : le champ « etiquettes » est une liste (tous), il ne peut pas servir de clé

### pays-scrapethissite

- Adresse : `https://www.scrapethissite.com/pages/simple/`
- Demande : « nom, capitale, population et superficie de chaque pays »
- Référence : `exemples/pays-scrapethissite.yaml` (`--pages-max 1`, 250 lignes, 1.0 s)
- Commande : `--pages-max 1`, code de sortie 0, 230 lignes, 2.7 s
- Champs remplis : nom 230/230, capitale 230/230, population 230/230, surface 230/230
- Champs sans équivalent dans la référence (hors exactitude) : aucun
- Remarque : 250 pays sur une page

### web-scraping-dev

- Adresse : `https://web-scraping.dev/products`
- Demande : « titre, prix, lien et image de chaque produit »
- Référence : `exemples/web-scraping-dev-sitemap.yaml` (`--pages-max 8`, 8 lignes, 16.9 s)
- Commande : `--pages-max 2`, code de sortie 0, 5 lignes, 3.4 s
- Champs remplis : titre 5/5, prix 5/5, lien 5/5, image 5/5
- Champs sans équivalent dans la référence (hors exactitude) : prix, image
- Remarque : la référence lit les fiches du sitemap (ld+json), la commande la liste HTML

### oscars-scrapethissite

- Adresse : `https://www.scrapethissite.com/pages/ajax-javascript/?ajax=true&year=2015`
- Demande : « titre, nominations et année de chaque film »
- Référence : `exemples/oscars-scrapethissite.yaml` (`--pages-max 1`, 0 lignes, 0.3 s)
- Commande : `--pages-max 1`, code de sortie 1, 0 lignes, 0.6 s
- Champs remplis : —
- Champs sans équivalent dans la référence (hors exactitude) : aucun
- Remarque : l'appel JSON de la page des Oscars (année 2015), adresse donnée à la commande
- Arrêt de la commande : Arrêt : aucune méthode n'a donné d'enregistrement : rien à récolter avec ce plan

### quotes-toscrape-js

- Adresse : `https://quotes.toscrape.com/js/`
- Demande : « texte, auteur et étiquettes de chaque citation »
- Référence : `exemples/quotes-toscrape-json.yaml` (`--pages-max 1`, 10 lignes, 0.5 s)
- Commande : `--pages-max 1`, code de sortie 1, 0 lignes, 0.6 s
- Champs remplis : —
- Champs sans équivalent dans la référence (hors exactitude) : aucun
- Remarque : page rendue par JavaScript : les citations sont dans un `var data` du HTML
- Arrêt de la commande : Arrêt : la recette écrite est refusée par le contrôle de format : recette fautive (recette fabriquée (quotes-toscrape-com)) :?  - pages.liste.enregistrements[0] (ligne 18) : cle : le champ « etiquettes » est une liste (tous), il ne peut pas servir de clé
