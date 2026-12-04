# Cibles réelles de la boucle produit (04/12/2026)

Suite de `boucle-produit-2026-12-04.md` (§ 6 et § 8, question 1). **Liste provisoire** : les colonnes « base de
l'autorisation » viennent de ce que l'on sait de ces sites et **doivent être vérifiées sur leurs pages officielles** (conditions,
licence, `robots.txt`, limite de débit) avant d'entrer au registre des cibles. Aucune requête n'est faite à ces sites avant la fin
de la consolidation.

Règles communes : rythme prudent, concurrence 1, 200 pages au plus par cible pour la mesure ; aucune donnée personnelle
demandée ; aucune exploration au hasard (ces hôtes **n'entrent pas** dans `experiences/sites-autorises.yaml`, qui est le registre
de l'exploration) ; `robots.txt` respecté même quand il ferme une page utile.

## Liste A : six sites de données ouvertes (choisis par le client)

| # | Hôte visé | Méthode attendue | Champs demandés | Base de l'autorisation (à vérifier) |
|---|---|---|---|---|
| A1 | `www.data.gouv.fr` | API GET `/api/1/datasets/`, pages servies | titre, organisation, mise à jour, licence | Licence Ouverte 2.0, API publique sans clé |
| A2 | `api.openalex.org` | API sur sous-domaine (`/works`) | titre, année, citations, revue | données sous CC0, API gratuite sans clé |
| A3 | `ted.europa.eu`, `api.ted.europa.eu` | API POST (recherche) | titre, acheteur, pays, date, montant | données ouvertes de l'Union européenne, recherche anonyme |
| A4 | `world.openfoodfacts.org` | JSON (API v2) et fiches | nom, marque, nutri-score, quantité | base sous ODbL, API publique |
| A5 | `www.europeana.eu` | sitemap puis fiches (l'API demande une clé) | titre, institution, pays, date | métadonnées sous CC0 ; `/search` fermé par `robots.txt` (vu par l'étude réelle) |
| A6 | `pubmed.ncbi.nlm.nih.gov`, `eutils.ncbi.nlm.nih.gov` | pages, ou API E-utilities | titre, revue, année, identifiant | conditions de la NLM ; E-utilities : 3 requêtes par seconde sans clé |

## Liste B : seconde liste (proposée par la coordination)

Deux familles. Les **sites d'entraînement** sont faits pour être récoltés : l'autorisation y est sans ambiguïté, le contenu
est stable, et ils couvrent les cas durs (JavaScript, défilement infini, formulaire POST) sans charger un vrai service. Les
**données publiques françaises** servent le métier du client (immobilier, entreprises, risques).

| # | Hôte visé | Méthode attendue | Champs demandés | Base de l'autorisation (à vérifier) |
|---|---|---|---|---|
| B1 | `books.toscrape.com` | liste puis fiches, pagination | titre, prix, disponibilité, note | site d'entraînement fictif, fait pour être récolté |
| B2 | `quotes.toscrape.com` | `/js/` (rendu JavaScript), `/api/quotes` (API GET du défilement infini), `/search.aspx` (formulaire POST) | citation, auteur, étiquettes | idem |
| B3 | `www.scrapethissite.com` | pages servies, appels AJAX en JSON, formulaires | pays, capitale, population, superficie | bac à sable public d'apprentissage |
| B4 | `webscraper.io` (`/test-sites/`) | pagination, AJAX, « charger plus », défilement | produit, prix, description, avis | sites de test publics |
| B5 | `app.dvf.etalab.gouv.fr`, fichiers DVF de `data.gouv.fr` | API et fichiers | date, prix, surface, commune, type de bien | Licence Ouverte **avec conditions propres à DVF** (pas de réidentification, pas d'indexation par les moteurs de recherche) |
| B6 | `www.georisques.gouv.fr` | API GET `/api/v1/` | commune, risques, arrêtés | Licence Ouverte |
| B7 | `recherche-entreprises.api.gouv.fr` | API GET `/search` | dénomination, SIREN, activité, commune (**pas** les dirigeants) | Licence Ouverte, limite annoncée par l'API |
| B8 | `export.arxiv.org`, `arxiv.org` (`/list/`) | API (Atom XML) et listes servies | titre, catégorie, date | conditions de l'API : une requête toutes les 3 secondes |
| B9 | `fr.wikipedia.org` | API MediaWiki et pages servies | titre, résumé, catégories | textes sous CC BY-SA, règles de l'API |

Total : 15 cibles. Chaque méthode du § 3 de la conception est couverte au moins deux fois (API GET : A1, B2, B6, B7 ; sous-domaine :
A2, A6 ; POST : A3, B2 ; JSON embarqué ou JSON servi : A4, B3 ; sitemap : A5, A1 ; HTML servi : B1, B9, B8 ; rendu JavaScript :
B2, B4, A6 selon l'étude ; liste puis fiches : B1, B4).

## Écartés, et pourquoi

- **Sites commerciaux de l'étude réelle** (annonces immobilières, agences) : il faut une autorisation écrite de chaque site ; ils
  entrent seulement si le client l'obtient.
- **Un site de rallye de l'étude** : son `robots.txt` refuse nommément les agents d'IA.
- **Bibliothèques numériques à réutilisation commerciale payante** et **archives aux conditions mêlées** : à revoir cas par cas.

## Points à trancher au gel (pas avant)

1. **Contact dans l'en-tête `User-Agent`** : Wikipédia, OpenAlex et Open Food Facts demandent un moyen de contact. La règle du
   client est de ne publier aucune adresse e-mail : proposition, un nom de client à pseudonyme sans adresse, en acceptant le débit
   plus faible des accès anonymes.
2. **Formats nouveaux pour Wisp** : Atom XML (B8) et formulaire POST à champ d'état caché (B2 `/search.aspx`) ne sont pas
   pris en charge aujourd'hui (le POST de Wisp est en JSON) ; ces cas mesurent la boucle, ils ne doivent pas être retirés pour
   flatter le résultat.
3. **Clé gratuite d'Europeana** : sa création est un compte, donc une action du client ; sans elle, A5 passe par le sitemap et
   les fiches.
