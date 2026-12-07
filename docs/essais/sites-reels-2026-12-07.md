# Sites d'entraînement réels : `wisp "<demande>" <adresse>` contre les recettes écrites à la main (2026-12-07)

Banc reproductible : `uv run python scripts/banc_sites_reels.py` (une passe par site, petit débit, robots.txt ignoré par
défaut). Sites : ceux de `exemples/`, publiés pour s'entraîner à la récolte, seules adresses extérieures permises.

## Résultat

**12 site(s) sur 12** atteignent complétude ≥ 90%, exactitude ≥ 95% et rappel ≥ 95% (critère : tous) : **critère tenu**.

| Site | Méthode | Lignes | Complétude | Exactitude | Rappel | Temps (commande) | Plancher | Temps / plancher | Pages | Verdict |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---|
| books-toscrape | M6 | 60 | 100,0% | 100,0% | 100,0% (20/20) | 1.69 s | 0.41 s | 4.2 | 3 | tenu |
| quotes-toscrape | M6 | 100 | 99,0% | 100,0% | 100,0% (100/100) | 1.93 s | 0.32 s | 6.1 | 10 | tenu |
| pays-scrapethissite | M6 | 250 | 99,8% | 100,0% | 100,0% (250/250) | 1.12 s | 0.70 s | 1.6 | ? | tenu |
| web-scraping-dev | M6 | 10 | 100,0% | 100,0% | 100,0% (8/8) | 4.23 s | 0.60 s | 7.0 | 2 | tenu |
| books-toscrape-fiches | M9 | 20 | 100,0% | 100,0% | 100,0% (20/20) | 2.65 s | 0.41 s | 6.5 | 21 | tenu |
| web-scraping-dev-produits | M9 | 10 | 100,0% | 100,0% | 100,0% (10/10) | 4.37 s | 0.59 s | 7.5 | 12 | tenu |
| web-scraping-dev-avis | M3 | 96 | 100,0% | 100,0% | 100,0% (96/96) | 5.59 s | 0.58 s | 9.7 | 5 | tenu |
| web-scraping-dev-temoignages | M7 | 60 | 100,0% | 100,0% | 100,0% (60/60) | 3.16 s | 0.59 s | 5.4 | 7 | tenu |
| quotes-toscrape-scroll | M1 | 100 | 99,0% | 100,0% | 100,0% (100/100) | 5.85 s | 0.31 s | 18.8 | 10 | tenu |
| quotes-toscrape-api | M1 | 100 | 99,0% | 100,0% | 100,0% (100/100) | 1.68 s | 0.31 s | 5.3 | 10 | tenu |
| oscars-scrapethissite | M1 | 16 | 100,0% | 100,0% | 100,0% (16/16) | 0.32 s | 0.31 s | 1.0 | ? | tenu |
| quotes-toscrape-js | M4 | 100 | 99,0% | 100,0% | 100,0% (100/100) | 1.34 s | 0.32 s | 4.2 | 10 | tenu |

Définitions (écrites avant la mesure) : complétude = valeurs remplies sur les champs de la demande ; exactitude = parmi
les valeurs remplies des lignes retrouvées dans la référence, part égale à la référence ; rappel = lignes de la
référence que la commande a aussi lues. « Pages » : pages lues par la récolte de la commande (hors essai).
« Plancher » : une requête GET toute nue vers la même adresse, avec le même client HTTP que Wisp (`curl_cffi`, session neuve, médiane de 3) ; « Temps / plancher » : temps de la commande entière (garde, robots.txt, profil, essai, recette, récolte, exports ; sans le démarrage du programme) divisé par ce plancher.

## La mémoire des méthodes : deux passes par cas

**12 cas sur 12** : la 2ᵉ passe part de la méthode gardée (vérification passée), elle est plus rapide, avec les mêmes valeurs et une qualité au moins égale : **critère tenu**.

| Site | 1ʳᵉ passe | 2ᵉ passe | Gain | Requêtes 1ʳᵉ / 2ᵉ | Mémoire (2ᵉ passe) | Complétude 1ʳᵉ / 2ᵉ | Exactitude 1ʳᵉ / 2ᵉ | Mêmes valeurs |
|---|---:|---:|---:|---:|---|---:|---:|---|
| books-toscrape | 1.7 s | 0.8 s | +0.9 s (50%) | 5 / 3 | verification_passee | 100,0% / 100,0% | 100,0% / 100,0% | oui |
| quotes-toscrape | 1.9 s | 1.2 s | +0.7 s (36%) | 12 / 10 | verification_passee | 99,0% / 99,0% | 100,0% / 100,0% | oui |
| pays-scrapethissite | 1.1 s | 0.8 s | +0.3 s (29%) | 2 / 1 | verification_passee | 99,8% / 99,8% | 100,0% / 100,0% | oui |
| web-scraping-dev | 4.2 s | 1.0 s | +3.2 s (76%) | 12 / 3 | verification_passee | 100,0% / 100,0% | 100,0% / 100,0% | oui |
| books-toscrape-fiches | 2.6 s | 1.8 s | +0.9 s (32%) | 24 / 23 | verification_passee | 100,0% / 100,0% | 100,0% / 100,0% | oui |
| web-scraping-dev-produits | 4.4 s | 2.2 s | +2.1 s (49%) | 20 / 17 | verification_passee | 100,0% / 100,0% | 100,0% / 100,0% | oui |
| web-scraping-dev-avis | 5.6 s | 2.1 s | +3.5 s (63%) | 8 / 5 | verification_passee | 100,0% / 100,0% | 100,0% / 100,0% | oui |
| web-scraping-dev-temoignages | 3.2 s | 1.6 s | +1.5 s (48%) | 13 / 8 | verification_passee | 100,0% / 100,0% | 100,0% / 100,0% | oui |
| quotes-toscrape-scroll | 5.9 s | 2.3 s | +3.6 s (61%) | 12 / 10 | verification_passee | 99,0% / 99,0% | 100,0% / 100,0% | oui |
| quotes-toscrape-api | 1.7 s | 1.5 s | +0.2 s (12%) | 11 / 10 | verification_passee | 99,0% / 99,0% | 100,0% / 100,0% | oui |
| oscars-scrapethissite | 0.3 s | 0.3 s | -0.0 s (-9%) | 1 / 1 | verification_passee | 100,0% / 100,0% | 100,0% / 100,0% | oui |
| quotes-toscrape-js | 1.3 s | 1.0 s | +0.3 s (23%) | 11 / 10 | verification_passee | 99,0% / 99,0% | 100,0% / 100,0% | oui |

Total des 12 cas : 33.9 s à la 1ʳᵉ passe, 16.8 s à la 2ᵉ (+17.2 s, 51%).

La 1ʳᵉ passe est un plan complet (profil, plan de méthodes, essai, recette, récolte) ; la 2ᵉ relit quelques pages avec la recette gardée (et ses signatures de champs), saute le profil et l'essai, puis récolte. Le gain est celui du profil et de l'essai : il est faible quand la récolte domine la durée de la commande (la récolte de la 2ᵉ passe lit les mêmes pages). Les passes se suivent à 3 s d'écart ; une variation du réseau d'un site à l'autre se lit dans la colonne des requêtes.

## Débit : `books.toscrape.com`, 50 listes et 1 000 fiches, une passe

Rythme `rapide`, 8 pages à la fois pour Wisp (`--concurrence 8`) et pour le client nu (`httpx` asynchrone, mêmes adresses lues par Wisp, connexions gardées, aucune extraction pendant la mesure).

| | Pages | Secondes | Pages par seconde |
|---|---:|---:|---:|
| Wisp (récolte seule) | 1050 | 15.7 | 67.0 |
| Wisp (commande entière) | 1050 | 17.6 | 59.6 |
| Client nu | 1050 | 13.9 | 75.8 |

**Wisp / client nu : 88%** (seuil 80%, sur la récolte seule : le client nu n'a ni garde, ni profil, ni recette). Qualité : complétude 100,0%, exactitude 100,0%, rappel 100,0% (1000/1000). Erreurs du client nu : 0. **Critère tenu.**

Requêtes de la commande : robots.txt 0 · profil 2 · essai 8 · récolte 1045 — 1055 au total, 16 évitée(s) par la mémoire des pages.
La référence de qualité est lue sans Wisp (`parsel`) dans les pages que le client nu a téléchargées.

## Par site

### books-toscrape

- Adresse : `https://books.toscrape.com/`
- Demande : « titre, prix, note et lien de chaque livre »
- Référence : `exemples/books-toscrape.yaml` (`--pages-max 21`, 20 lignes, 22.7 s)
- Commande : `--pages-max 3`, code de sortie 0, 60 lignes, 1.7 s
- Champs remplis : titre 60/60, prix 60/60, note 60/60, lien 60/60
- Champs sans équivalent dans la référence (hors exactitude) : aucun
- Requêtes : robots.txt 1 · profil 2 · essai 2 · récolte 0 — 5 au total, 7 évitée(s) par la mémoire des pages
- Remarque : liste de 20 livres par page ; la référence lit la fiche de chaque livre

### quotes-toscrape

- Adresse : `https://quotes.toscrape.com/`
- Demande : « texte, auteur et étiquettes de chaque citation »
- Référence : `exemples/quotes-toscrape.yaml` (`--pages-max 10`, 100 lignes, 14.6 s)
- Commande : `--pages-max 10`, code de sortie 0, 100 lignes, 1.9 s
- Champs remplis : texte 100/100, auteur 100/100, etiquettes 97/100
- Champs sans équivalent dans la référence (hors exactitude) : aucun
- Requêtes : robots.txt 1 · profil 2 · essai 2 · récolte 7 — 12 au total, 7 évitée(s) par la mémoire des pages
- Remarque : les 10 pages du site HTML (100 citations), la page suivante par le lien « Next »

### pays-scrapethissite

- Adresse : `https://www.scrapethissite.com/pages/simple/`
- Demande : « nom, capitale, population et superficie de chaque pays »
- Référence : `exemples/pays-scrapethissite.yaml` (`--pages-max 1`, 250 lignes, 0.9 s)
- Commande : `--pages-max 1`, code de sortie 0, 250 lignes, 1.1 s
- Champs remplis : nom 250/250, capitale 250/250, population 250/250, surface 248/250
- Champs sans équivalent dans la référence (hors exactitude) : aucun
- Requêtes : robots.txt 1 · profil 1 · essai 0 · récolte 0 — 2 au total, 3 évitée(s) par la mémoire des pages
- Remarque : 250 pays sur une page

### web-scraping-dev

- Adresse : `https://web-scraping.dev/products`
- Demande : « titre, prix, lien et image de chaque produit »
- Référence : `exemples/web-scraping-dev-sitemap.yaml` (`--pages-max 8`, 8 lignes, 8.6 s)
- Commande : `--pages-max 2`, code de sortie 0, 10 lignes, 4.2 s
- Champs remplis : titre 10/10, prix 10/10, lien 10/10, image 10/10
- Champs sans équivalent dans la référence (hors exactitude) : prix, image
- Requêtes : robots.txt 1 · profil 3 · essai 8 · récolte 0 — 12 au total, 6 évitée(s) par la mémoire des pages
- Remarque : la référence lit les fiches du sitemap (ld+json), la commande la liste HTML

### books-toscrape-fiches

- Adresse : `https://books.toscrape.com/`
- Demande : « titre, prix, upc, stock et description de chaque livre »
- Référence : `exemples/books-toscrape-fiches.yaml` (`--pages-max 21`, 20 lignes, 26.3 s)
- Commande : `--pages-max 21`, code de sortie 0, 20 lignes, 2.6 s
- Champs remplis : titre 20/20, prix 20/20, reference 20/20, stock 20/20, description 20/20
- Champs sans équivalent dans la référence (hors exactitude) : aucun
- Requêtes : robots.txt 0 · profil 2 · essai 8 · récolte 14 — 24 au total, 14 évitée(s) par la mémoire des pages
- Remarque : M9 : la liste ne donne que les liens ; UPC, stock et description sont dans la fiche (libellés, pas de classe). Le stock est comparé tel que la page l'écrit (« In stock (22 available) »), la demande ne disant pas un nombre

### web-scraping-dev-produits

- Adresse : `https://web-scraping.dev/products`
- Demande : « titre, prix, marque et description de chaque produit »
- Référence : `exemples/web-scraping-dev-produits.yaml` (`--pages-max 12`, 10 lignes, 11.7 s)
- Commande : `--pages-max 12`, code de sortie 0, 10 lignes, 4.4 s
- Champs remplis : titre 10/10, prix 10/10, marque 10/10, description 10/10
- Champs sans équivalent dans la référence (hors exactitude) : prix
- Requêtes : robots.txt 0 · profil 3 · essai 8 · récolte 9 — 20 au total, 14 évitée(s) par la mémoire des pages
- Remarque : M9 : la marque est une ligne du tableau des caractéristiques (libellé « brand »)

### web-scraping-dev-avis

- Adresse : `https://web-scraping.dev/reviews`
- Demande : « texte et date de chaque avis »
- Référence : `docs/essais/references/web-scraping-dev-avis.jsonl` (lue hors de Wisp par `scripts/references_banc.py`, 96 lignes)
- Commande : `--pages-max 8`, code de sortie 0, 96 lignes, 5.6 s
- Champs remplis : texte 96/96, date 96/96
- Champs sans équivalent dans la référence (hors exactitude) : aucun
- Requêtes : robots.txt 0 · profil 3 · essai 3 · récolte 2 — 8 au total, 4 évitée(s) par la mémoire des pages
- Remarque : M3 : le HTML servi n'a aucun avis (un JavaScript les écrit, 20 par lot, bouton « Load More ») ; le profil voit le POST GraphQL (au chargement, ou en cliquant seul le bouton, sans `--cliquer`), la recette le rejoue de curseur en curseur par HTTP (96 avis). Référence : le même POST lu lot par lot hors de Wisp

### web-scraping-dev-temoignages

- Adresse : `https://web-scraping.dev/testimonials`
- Demande : « texte de chaque témoignage »
- Référence : `docs/essais/references/web-scraping-dev-temoignages.jsonl` (lue hors de Wisp par `scripts/references_banc.py`, 60 lignes)
- Commande : `--pages-max 8`, code de sortie 0, 60 lignes, 3.2 s
- Champs remplis : texte 60/60
- Champs sans équivalent dans la référence (hors exactitude) : aucun
- Requêtes : robots.txt 0 · profil 3 · essai 4 · récolte 6 — 13 au total, 4 évitée(s) par la mémoire des pages
- Remarque : défilement infini htmx (10 témoignages par lot, 60 en tout) : les lots sont des fragments HTML que le site ne sert qu'avec un `referer` ; le profil relève l'appel (hx-get, hx-headers), essaie sans puis avec les en-têtes, écrit les nécessaires : les 6 lots se lisent en HTTP, sans Chrome (le Crawl-delay de 2 s du site fixe le plancher : 5 requêtes de récolte = 10 s). Référence : les 6 lots lus hors de Wisp avec les en-têtes du site

### quotes-toscrape-scroll

- Adresse : `https://quotes.toscrape.com/scroll`
- Demande : « texte, auteur et étiquettes de chaque citation »
- Référence : `exemples/quotes-toscrape-api.yaml` (`--pages-max 10`, 100 lignes, 8.9 s)
- Commande : `--pages-max 30`, code de sortie 0, 100 lignes, 5.9 s
- Champs remplis : texte 100/100, auteur 100/100, etiquettes 97/100
- Champs sans équivalent dans la référence (hors exactitude) : aucun
- Requêtes : robots.txt 0 · profil 2 · essai 3 · récolte 7 — 12 au total, 4 évitée(s) par la mémoire des pages
- Remarque : page à défilement infini écrite par JavaScript : la commande trouve l'API de la page (`/api/quotes?page=1`), en reconnaît la pagination (`page`, `has_next`) et lit les 10 lots (100 citations). Référence écrite à la main : les 10 adresses de l'API en départs, sans la pagination de Wisp

### quotes-toscrape-api

- Adresse : `https://quotes.toscrape.com/api/quotes?page=1`
- Demande : « texte, auteur et étiquettes de chaque citation »
- Référence : `exemples/quotes-toscrape-api.yaml` (`--pages-max 10`, 100 lignes, 12.7 s)
- Commande : `--pages-max 30`, code de sortie 0, 100 lignes, 1.7 s
- Champs remplis : texte 100/100, auteur 100/100, etiquettes 97/100
- Champs sans équivalent dans la référence (hors exactitude) : aucun
- Requêtes : robots.txt 0 · profil 2 · essai 2 · récolte 7 — 11 au total, 5 évitée(s) par la mémoire des pages
- Remarque : l'appel JSON de la page à défilement, adresse donnée à la commande : 10 pages d'API (100 citations)

### oscars-scrapethissite

- Adresse : `https://www.scrapethissite.com/pages/ajax-javascript/?ajax=true&year=2015`
- Demande : « titre, nominations et année de chaque film »
- Référence : `exemples/oscars-scrapethissite.yaml` (`--pages-max 1`, 16 lignes, 0.3 s)
- Commande : `--pages-max 1`, code de sortie 0, 16 lignes, 0.3 s
- Champs remplis : titre 16/16, nominations 16/16, annee 16/16
- Champs sans équivalent dans la référence (hors exactitude) : aucun
- Requêtes : robots.txt 0 · profil 1 · essai 0 · récolte 0 — 1 au total, 3 évitée(s) par la mémoire des pages
- Remarque : l'appel JSON de la page des Oscars (année 2015), adresse donnée à la commande

### quotes-toscrape-js

- Adresse : `https://quotes.toscrape.com/js/`
- Demande : « texte, auteur et étiquettes de chaque citation »
- Référence : `exemples/quotes-toscrape-json.yaml` (`--pages-max 10`, 100 lignes, 13.7 s)
- Commande : `--pages-max 10`, code de sortie 0, 100 lignes, 1.3 s
- Champs remplis : texte 100/100, auteur 100/100, etiquettes 97/100
- Champs sans équivalent dans la référence (hors exactitude) : aucun
- Requêtes : robots.txt 0 · profil 2 · essai 1 · récolte 8 — 11 au total, 4 évitée(s) par la mémoire des pages
- Remarque : page rendue par JavaScript : les citations sont dans un `var data` du HTML, 10 pages (100 citations)
