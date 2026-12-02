# Essai réel : robots.txt lu à part, jamais par Chrome (2026-12-02)

But : vérifier sur un vrai site que `robots.txt` n'est plus ouvert par le navigateur (ni par le client HTTP du moteur
`auto`), qu'un lecteur à part le lit une seule fois, et que la lecture suivante vient du cache.

Site : `https://books.toscrape.com/` (bac à sable publié pour s'entraîner au scraping). Seuls accès réseau : cet hôte
(pages et `robots.txt`). Recette : `exemples/books-toscrape.yaml` avec `bornes: {par_type: {liste: 1, fiche: 3}}`
(1 page de liste, 3 fiches), rythme courtois de la recette (0,5 à 3 s). Script : `docs/essais/robots_discret_reel.py`
(il lance `wisp recolte lancer` et relève les trois journaux ci-dessous). Le dossier de cache était vide au début.

Ce que le script relève :
- **journal réseau de Chrome** : chaque requête vue par le filtre réseau du moteur, qui est branché sur tout le contexte
  du navigateur (navigations et sous-ressources) ;
- **adresses demandées au client HTTP du moteur** (cran `rapide` du moteur `auto`) ;
- **lectures de robots.txt du lecteur à part** (`LecteurRobots`), avec leur statut.

## Résultats

| Essai | Pages lues | Requêtes de Chrome | `/robots.txt` vu par Chrome | Adresses du client HTTP | `/robots.txt` demandé au client HTTP | Lectures du lecteur à part | Durée |
|---|---|---|---|---|---|---|---|
| 1. `--moteur navigateur`, cache vide | 4 (1 liste, 3 fiches), 3 livres | 66 | **0** | (sans objet) | (sans objet) | **1** (`https://books.toscrape.com/robots.txt` → 404) | 34,0 s |
| 2. même commande relancée (`--tout-refaire`) | 4, 3 livres | 66 | **0** | (sans objet) | (sans objet) | **0** (cache, 1 min) | 27,7 s |
| 3. `--moteur auto --sans-cache` | 4, 3 livres | 0 (Chrome jamais lancé) | **0** | 4 | **0** | **1** (404) | 3,7 s |
| 4. `--moteur auto` relancé (`--tout-refaire`) | 4, 3 livres | 0 | **0** | 4 | **0** | **0** (cache, 0 min) | 5,3 s |

`wisp recolte etat` dit : `robots.txt https://books.toscrape.com : absent (tout est permis), cache de 1 min · sortie :
direct`. Le premier lancement écrit à l'écran `robots.txt lu par le lecteur à part, sortie directe : même adresse IP que
la récolte.` et une fois dans le journal de la passe (événement `robots_sortie`). `books.toscrape.com` n'a pas de
`robots.txt` (404 : tout est permis) : aucune règle n'a été appliquée dans cet essai.

## Ce que cet essai ne montre pas

- Avec `--moteur auto`, les pages passent sans que la montée au cran navigateur soit nécessaire : Chrome n'a pas été
  lancé (0 requête). Le cas « Chrome du cran `auto` ne demande pas robots.txt » est couvert par des tests avec de faux
  crans, pas par cet essai réel.
- Le journal de Chrome est celui du filtre réseau du moteur (toutes les requêtes du contexte), pas une capture
  indépendante (tcpdump, journal réseau de Chrome `--log-net-log`) : elle n'a pas été faite.
- Le proxy « robots » n'a pas été essayé sur un vrai site (aucun proxy disponible) : tests avec un proxy HTTP local.
- Une seule origine, un `robots.txt` absent : pas de `robots.txt` à règles, pas de redirection, pas de `Sitemap:`.
- Ni `--identites` ni `--identite` n'ont été essayés en réel (aucun proxy d'identité) : tests avec le faux site local.
