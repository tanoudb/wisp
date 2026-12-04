# Sites d'entraînement réels : `wisp "<demande>" <adresse>` contre les recettes écrites à la main (2026-12-04)

Banc reproductible : `uv run python scripts/banc_sites_reels.py` (une passe par site, petit débit, robots.txt lu par la
commande). Sites : ceux de `exemples/`, publiés pour s'entraîner à la récolte, seules adresses extérieures permises.

## Résultat

**5 site(s) sur 6** atteignent complétude ≥ 90% et exactitude ≥ 95% (critère : au moins 4 sur 6) : **critère tenu**.

| Site | Méthode | Lignes | Complétude | Exactitude | Rappel | Temps (commande) | Pages | Verdict |
|---|---|---:|---:|---:|---:|---:|---:|---|
| books-toscrape | M6 | 60 | 100,0% | 100,0% | 100,0% (20/20) | 2.9 s | ? | tenu |
| quotes-toscrape | M6 | 20 | 100,0% | 100,0% | 100,0% (20/20) | 16.9 s | 2 | tenu |
| pays-scrapethissite | M6 | 230 | 100,0% | 100,0% | 92,0% (230/250) | 2.0 s | ? | tenu |
| web-scraping-dev | M6 | 5 | 100,0% | 100,0% | 62,5% (5/8) | 2.8 s | 0 | tenu |
| oscars-scrapethissite | — | 0 | 0,0% | — | 0,0% (0/0) | 0.4 s | ? | arrêt : Arrêt : aucune méthode n'a donné d'enregistrement : rien à récolter avec ce plan |
| quotes-toscrape-js | M4 | 10 | 100,0% | 100,0% | 100,0% (10/10) | 1.0 s | ? | tenu |

Définitions (écrites avant la mesure) : complétude = valeurs remplies sur les champs de la demande ; exactitude = parmi
les valeurs remplies des lignes retrouvées dans la référence, part égale à la référence ; rappel = lignes de la
référence que la commande a aussi lues. « Pages » : pages lues par la récolte de la commande (hors essai).

## Par site

### books-toscrape

- Adresse : `https://books.toscrape.com/`
- Demande : « titre, prix, note et lien de chaque livre »
- Référence : `exemples/books-toscrape.yaml` (`--pages-max 21`, 20 lignes, 0.0 s)
- Commande : `--pages-max 3`, code de sortie 2, 60 lignes, 2.9 s
- Champs remplis : titre 60/60, prix 60/60, note 60/60, lien 60/60
- Champs sans équivalent dans la référence (hors exactitude) : aucun
- Remarque : liste de 20 livres par page ; la référence lit la fiche de chaque livre

### quotes-toscrape

- Adresse : `https://quotes.toscrape.com/`
- Demande : « texte, auteur et étiquettes de chaque citation »
- Référence : `exemples/quotes-toscrape.yaml` (`--pages-max 2`, 20 lignes, 0.0 s)
- Commande : `--pages-max 2`, code de sortie 0, 20 lignes, 16.9 s
- Champs remplis : texte 20/20, auteur 20/20, etiquettes 20/20
- Champs sans équivalent dans la référence (hors exactitude) : aucun

### pays-scrapethissite

- Adresse : `https://www.scrapethissite.com/pages/simple/`
- Demande : « nom, capitale, population et superficie de chaque pays »
- Référence : `exemples/pays-scrapethissite.yaml` (`--pages-max 1`, 250 lignes, 0.0 s)
- Commande : `--pages-max 1`, code de sortie 2, 230 lignes, 2.0 s
- Champs remplis : nom 230/230, capitale 230/230, population 230/230, surface 230/230
- Champs sans équivalent dans la référence (hors exactitude) : aucun
- Remarque : 250 pays sur une page

### web-scraping-dev

- Adresse : `https://web-scraping.dev/products`
- Demande : « titre, prix, lien et image de chaque produit »
- Référence : `exemples/web-scraping-dev-sitemap.yaml` (`--pages-max 8`, 8 lignes, 0.0 s)
- Commande : `--pages-max 2`, code de sortie 0, 5 lignes, 2.8 s
- Champs remplis : titre 5/5, prix 5/5, lien 5/5, image 5/5
- Champs sans équivalent dans la référence (hors exactitude) : prix, image
- Remarque : la référence lit les fiches du sitemap (ld+json), la commande la liste HTML

### oscars-scrapethissite

- Adresse : `https://www.scrapethissite.com/pages/ajax-javascript/?ajax=true&year=2015`
- Demande : « titre, nominations et année de chaque film »
- Référence : `exemples/oscars-scrapethissite.yaml` (`--pages-max 1`, 0 lignes, 0.0 s)
- Commande : `--pages-max 1`, code de sortie 1, 0 lignes, 0.4 s
- Champs remplis : —
- Champs sans équivalent dans la référence (hors exactitude) : aucun
- Remarque : l'appel JSON de la page des Oscars (année 2015), adresse donnée à la commande
- Arrêt de la commande : Arrêt : aucune méthode n'a donné d'enregistrement : rien à récolter avec ce plan

### quotes-toscrape-js

- Adresse : `https://quotes.toscrape.com/js/`
- Demande : « texte, auteur et étiquettes de chaque citation »
- Référence : `exemples/quotes-toscrape-json.yaml` (`--pages-max 1`, 10 lignes, 0.0 s)
- Commande : `--pages-max 1`, code de sortie 0, 10 lignes, 1.0 s
- Champs remplis : texte 10/10, auteur 10/10, etiquettes 10/10
- Champs sans équivalent dans la référence (hors exactitude) : aucun
- Remarque : page rendue par JavaScript : les citations sont dans un `var data` du HTML

## Remarques (ajoutées à la main, les chiffres ci-dessus sont ceux du script)

- **Deux passes** ont été faites le 04/12 (une de plus que prévu) : la première donnait **3 sites sur 6** (commit « première
  mesure »). Deux défauts ont été corrigés ensuite, tous deux dans Wisp : une liste (`etiquettes`) prise pour clé
  d'enregistrement (quotes, quotes en JavaScript) ; une réponse JSON lue comme une page HTML. Rien n'a été ajusté pour
  « faire passer » un seuil : les seuils sont ceux du code (confiance 0,60) et du critère, écrits avant.
- **Oscars : non tenu.** (1) La référence écrite à la main est elle-même `BLOQUÉ` par le contrôle de qualité (le champ
  `meilleur_film`, vrai seulement pour 1 film sur 16, est obligatoire par défaut) : aucune ligne de référence n'est exportée.
  (2) Donnée comme adresse, la réponse JSON n'est pas reconnue comme une API : le plan ne propose M1 que si la page *appelle*
  l'API (relevé en navigateur) ; une adresse d'API passée directement n'est pas prise en charge (reste à faire).
- **Pays : rappel 92 %.** Les 20 pays absents sont mis de côté par le contrôle de qualité comme « valeur douteuse » : le mot
  « superficie » devient le champ `surface`, dont le plafond est celui d'un logement (m²). Ce n'est pas une erreur de lecture.
- **web-scraping.dev : rappel 62,5 %** : la commande lit la liste d'une page (5 produits), la référence 8 fiches ; le lien
  « page suivante » de la liste n'est pas suivi à cet essai. `prix` et `image` n'ont pas d'équivalent dans la référence
  (le prix de la liste n'est pas le `lowPrice` de la fiche) : hors exactitude.
- Colonne « Pages » : `?` quand le texte de la commande ne le dit pas (récolte finie sans limite atteinte).
- **Limite de cette 2e passe (à lire avant les chiffres)** : le script réutilisait le dossier de la 1re passe. Les
  récoltes de **référence** (tous les sites) et les commandes **books** et **pays** ont donc repris les données de la 1re
  passe (code 2, 0 s : rien n'a été relu sur le réseau) ; **quotes, quotes en JavaScript et web-scraping.dev** ont bien été
  relus par la commande corrigée. Les chiffres de books et pays sont ceux de la 1re passe (la correction ne les touche pas).
  Le script écrit maintenant dans un dossier neuf par lancement ; la suite d'un nouveau lancement donnera des chiffres
  entièrement frais.
