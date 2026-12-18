# Viagogo — l'API `POST ?method=GetPerformerSeoTableRows` : POST sans corps, jeton `x-csrf-token` et recette (18/12/2026, core, carte `t_6047113a`)

Suite de `docs/essais/viagogo-pagination-2026-12-18.md` (cycle `t_b80d4b92`) et de
`docs/essais/viagogo-clic-2026-12-18.md` (carte `t_a51047b6`). La page d'événements
`https://www.viagogo.fr/Billets-de-concert/Pop-Rock/U2-Billets` lit ses données par un
POST JSON `…?method=GetPerformerSeoTableRows` (20 lignes à `performerEventTableRows[*]`,
14 021 o, en-tête `x-csrf-token`).

## 0. Protocole écrit avant la mesure (18/12 16:25)

Écrit avant la sonde publique, aucun changement de code fait avant. La sonde est
hors dépôt, sur le SSD (`ecosysteme-hermes/cache/viagogo-api-2026-12-18/`) ; aucune
valeur d'en-tête n'est écrite dans un rapport (présence et longueur seules).

Mesures prévues (une seule page publique avec Chrome, gardes de la commande :
`boucle.verifier_cible` avec l'autorisation, `robots.txt` avant toute requête,
proxy `WISP_PROXY`, aucun clic, aucune valeur devinée) :

1. **POST sans corps + `x-csrf-token`** : le jeton est relevé sur la page par
   `ReleveEntete` (`selecteur: "input#x-csrf-token"`, `attribut: "value"`) ; en-têtes
   `x-csrf-token`, `content-type` du POST de la page, `referer` de la page. Relevé :
   statut, `content-type`, JSON (clés, lignes à `performerEventTableRows[*]`).
2. **POST sans corps sans `x-csrf-token`** : mêmes en-têtes sans le jeton. Relevé :
   statut, type, JSON.
3. **GET de la même adresse** : avec le jeton et le `referer`, puis sans jeton.
   Relevé : statut, type, JSON.
4. **La suite et le compte** : chaque réponse JSON est lue (page, total, curseur
   éventuels dans ses clés, nombre de lignes et identifiants distincts). Le nombre de
   lignes par réponse est compté (`performerEventTableRows`), et les identifiants des
   réponses du chargement sont comparés (3 POST = 60 lignes distinctes ou répétées ?).
   Si la réponse ne dit pas la page, un paramètre d'adresse `page=2` est essayé sur le
   POST sans corps avec jeton : la page 2 est reconnue si les identifiants diffèrent.
   Un paramètre dans le corps n'est essayé qu'après (mesuré à part, dit).
5. **La réponse du POST est gardée** hors dépôt (SSD, JSON public d'événements,
   aucun jeton ni cookie).

Règle de décision fixée d'avance :

- **POST sans corps + jeton → 200 JSON** avec `performerEventTableRows[*]` non vide
  et les champs demandés : la recette M3 à **corps vide** est écrite (`post` sans
  `corps`) ; `entetes: {x-csrf-token: {selecteur: "input#x-csrf-token", attribut:
  "value"}}` est écrit si le POST sans jeton échoue, sinon aucun en-tête. La suite
  n'est écrite que si un paramètre d'adresse ou un signe de la réponse la prouve.
- **POST sans corps refusé, un GET de la même adresse répond le même JSON** :
  M1 (avec le jeton relevé si le GET sans jeton échoue) est écrit à la place de M3.
- **Ni POST sans corps ni GET ne répond** : carte « Décision humaine : … » pour
  Ethan (comment vouloir lire les 60 événements : API POST à corps vide, clic de page
  suivante, ou laisser 9 cartes), aucune recette inventée.
- **Le POST sans corps ne lit qu'une page (les mêmes 20 lignes à chaque appel) et
  aucun paramètre lisible ne donne la suite** : la recette M3 à corps vide lit cette
  page (20 événements) si elle est prouvée sur la réponse gardée ; une carte
  « Décision humaine » dit comment lire les 60 événements (clic de page suivante ou
  autre).
- Aucun seuil changé ; aucun seuil après mesure. Un changement isolé à la fois,
  mesuré avant/après hors ligne sur la réponse gardée (aucun réseau).

## 1. Ce que la mesure a trouvé (18/12 16:31 et 17:15, une page chaque fois)

Gardes comme la commande : `boucle.verifier_cible` avec l'autorisation, `robots.txt` lu par `LecteurRobots`
(200, 13 594 o, `www.viagogo.fr` permis, aucun `Crawl-delay`), proxy `WISP_PROXY` local, Chrome M7
(`MoteurNavigateur.depuis`), aucun clic. Deux sondes, une page chacune : `sonde_http_direct.py` (16:31,
variante « Afficher plus » : 195 679 o, 9 cartes, `restGrid-see-more` 1) et `sonde_fetch_page.py` (17:15,
variante numérotée : 188 793 o, 9 cartes, `restGrid-N` 5, « Page suivante » 1 active, « Page précédente » 1
désactivée, « 60 événements dans tous les lieux » présent). Les deux variantes servent le même appel.

**Le POST de la page n'a aucun corps.** CDP (`Network.requestWillBeSent`) : `postData` absent et
`postDataEntries` 0 pour les 3 POST relevés à 17:15 et les 2 POST de 16:31 ; Playwright :
`post_data` et `post_data_buffer` `None` ; aucun `content-length`, aucun `transfer-encoding`. L'appel de la
page : `POST https://www.viagogo.fr/Billets-de-concert/Pop-Rock/U2-Billets?method=GetPerformerSeoTableRows`,
`content-type: application/json`, en-têtes `accept`, `content-type`, `cookie`, `origin`, `referer`,
`sec-ch-ua*`, `user-agent`, `x-csrf-token`. Le jeton : `x-csrf-token`, **107 caractères**, égal à
`input#x-csrf-token[value]` du HTML (relevé par `ReleveEntete(selecteur="input#x-csrf-token", attribut="value")`,
`source_de` : attribut `value` de `input#x-csrf-token`) ; aucune valeur n'est écrite ici.

Réponses du chargement :

| instant | POST | réponses | ce qui est |
|---|---|---|---|
| 16:31 (« Afficher plus ») | 2 | 403 HTML 781 o, puis 200 JSON 14 021 o | 1er POST : DataDome (page `Please enable JS…`, `geo.captcha-delivery.com`) ; 2e : JSON |
| 17:15 (numérotée) | 3 | 403 HTML 781 o, 403 HTML 781 o, puis 200 JSON 14 021 o | deux refus DataDome puis le JSON de 20 lignes |

- Le JSON : **14 021 o**, `application/json`, **20 éléments** à `performerEventTableRows[*]`, **20 identifiants
  distincts** (`eventId`), mêmes clés qu'avant : `performerEventTableRows`, `showCmsBottomContent`,
  `showGenericFaq`, `showTourFaq`, `isTourFaqEligible`. Clés d'une ligne : `aggregateFavorites`,
  `allowPublicPurchase`, `cityUrl`, `eventId`, `eventState`, `formattedDate`, `formattedVenueLocation`,
  `hasActiveListings`, `isDateConfirmed`, `isFavorite`, `isParkingEvent`, `isRefetchedGlobalEvent`, `isTbd`,
  `isTimeConfirmed`, `isUnderHundred`, `name`, `url`, `venueId`, `venueName`, `venueUrl`. Exemple :
  `eventId` 162353257, `name` « U2 », `formattedDate` « 23/02/2027 », `venueName` « Estadio GNP Seguros
  Mexico City (formerly Foro Sol) », `formattedVenueLocation` « Mexico City, Ciudad de México, Méxique »,
  `url` `…/U2-Billets/E-162353257`. La réponse ne porte **aucune clé de page, de total, de curseur ou de
  suite**, et **aucun prix**.
- Le JSON est le même (sha256 `9a3d5b47ad88c2a8`) pour la variante « Afficher plus » et la variante
  numérotée, et pour le POST de la page comme pour les essais ci-dessous.

Essais depuis la page (Chrome, mêmes cookies, `fetch`, 2,5 s entre deux ; 17:15) :

| essai | méthode | en-têtes | statut | type | octets | lignes | sha256 |
|---|---|---|---|---|---|---|---|
| POST **sans corps** + jeton | POST | `content-type: application/json`, `x-csrf-token` | 200 | `application/json` | 14 021 | 20 | `9a3d5b47ad88c2a8` |
| POST **sans corps sans jeton** | POST | `content-type: application/json` | 200 | `application/json` | 14 021 | 20 | `9a3d5b47ad88c2a8` |
| **POST corps `{}` en JSON** | POST | `content-type: application/json`, `x-csrf-token`, corps `{}` | 200 | **`text/html`** | **181 224** | **0** | `90b00473a8997efa` |
| GET avec jeton | GET | `x-csrf-token` | 200 | `text/html` | 181 903 | 0 | `169023f976c1ac81` |
| GET sans jeton | GET | aucun | 200 | `text/html` | 181 925 | 0 | `f575dd9e2419d912` |
| POST sans corps `&page=2` | POST | `content-type: application/json`, `x-csrf-token` | 200 | `application/json` | 14 021 | 20 | `9a3d5b47ad88c2a8` |
| POST corps `{"page": 2}` en JSON | POST | `content-type: application/json`, `x-csrf-token`, corps `{"page": 2}` | 200 | `text/html` | 181 246 | 0 | `b8ad07721a9fbe29` |
| POST sans corps, en-tête `x-page: 2` | POST | `content-type: application/json`, `x-csrf-token`, `x-page: 2` | 200 | `application/json` | 14 021 | 20 | `9a3d5b47ad88c2a8` |

- **Le POST sans corps rend le JSON**, avec ou sans `x-csrf-token` : le jeton n'est pas exigé par cet appel
  (le HTML le porte, mais il ne sert pas de condition). Aucun en-tête n'est donc écrit dans la recette.
- **Un GET de la même adresse ne rend pas l'API** : il rend la page HTML (200, 181 903/181 925 o,
  `text/html`) : ni M1 ni M2.
- **L'objet vide `{}` en JSON n'est pas le POST sans corps** : avec `content-type: application/json` (ce que
  Wisp envoie pour `post: {corps: {}}`), il rend la page HTML (181 224 o, pas du JSON) ; le cycle `t_7577166e`
  a mesuré qu'un `{}` en `text/plain` (fetch sans type) rend le JSON : ce n'est pas l'appel de Wisp.
- **Aucune suite dans cet appel** : `&page=2` dans l'adresse et `x-page: 2` dans un en-tête rendent le même
  JSON (même sha256, mêmes 20 identifiants) ; `{"page": 2}` dans le corps rend la page HTML ; le corps de la
  page est vide (CDP). La réponse ne porte aucune clé de page, de total ou de curseur. **Les 3 POST du
  chargement ne sont pas 60 événements** : ce sont deux 403 DataDome (781 o) puis un 200 JSON de 20 lignes
  (à 16:31 : un 403 puis un 200) — des tentatives après le défi, la même réponse de 20 lignes. L'API donne
  **20 événements**, pas 60.
- **Le POST direct par le moteur HTTP** (16:31, `MoteurRapide`, sans les cookies de Chrome) : les quatre
  essais (POST sans corps avec jeton, POST sans corps sans jeton, GET avec jeton, GET sans jeton) rendent
  **403 HTML 781/773 o** (DataDome `geo.captcha-delivery.com`) : la recette M3 ne se lit pas en HTTP direct
  sur ce site, seulement hors ligne sur la réponse gardée (suite : carte `t_604c43fe`).

## 2. Le changement : `post: {}` (POST sans corps), jamais `{}` en JSON

Un changement isolé : `post` sans `corps` est un **POST sans corps** (aucun `json=`, aucun corps envoyé) ;
`post: {corps: {...}}` reste un POST JSON (inchangé).

- `src/wisp/recettes.py` : `PostJson.corps` facultatif (`dict | list | None = None`), `post: {}` valide ;
  `post.corps: ""` refusé (un corps JSON n'est jamais un texte vide).
- `src/wisp/moteur.py` : un POST dont `post_data` et `post_data_buffer` sont vides (aucun octet envoyé) est
  relevé avec `corps_requete = ""` ; un corps binaire, trop long ou illisible garde `None` (pas de M3).
- `src/wisp/plan.py` : M3 est proposée quand `corps_requete is not None` ; pour un POST sans corps,
  `Etape.corps = ""` et la raison dit « POST sans corps », jamais « l'objet vide `{}` ».
- `src/wisp/fabrique.py` : `_api_post` accepte un corps vide, appelle `post(adresse, "")`, écrit
  `post: {}` dans la recette (jamais `post: {corps: {}}`) ; la règle M3, sans suite, est `post: {}`.
- `src/wisp/parcours/http.py` : `_corps_post_de` rend `""` pour `post: {}` (et `post.corps` pour un corps).
- `src/wisp/rapide.py` : `lire(corps_post="")` envoie un POST sans `json=` (ni `_lire_nu` ni
  `_lire_empreinte` ne posent de corps) ; `_rejouer` retrouve le POST sans corps par sa méthode et son
  empreinte absente.
- `src/wisp/pages_gardees.py` : `empreinte_du_corps("")` rend `None` ; un POST sans corps gardé n'a pas de
  `corps_requete` et se retrouve par `methode: POST`.
- `src/wisp/reparation.py` : `post: {}` est rejoué en POST sans corps (`post(adresse, "")`).
- `src/wisp/cli/demande.py`, `src/wisp/cli/profiler.py` : la fonction `post` du client HTTP passe
  `corps_post=""` quand le corps est vide (elle ne fait plus `json.loads("")`).
- `docs/plan.md`, `docs/recettes.md` : M3 et `post: {}` ; `exemples/viagogo-api-post.yaml` : la recette.

## 3. Mesure avant/après, hors ligne sur la réponse gardée (17:47, aucun réseau)

- **Avant** : avec `post: {corps: {}}`, Wisp envoie `{}` en `application/json` ; mesuré : 200 `text/html`
  181 224 o (la page HTML), 0 ligne JSON. Avec `post: {}`, `PostJson` exigeait `corps` : recette refusée.
- **Après** : `exemples/viagogo-api-post.yaml` (`post: {}`) lit `reponse-post-3.json` (14 021 o, 20 lignes) :
  `lire_texte` + `extraire` → **20 enregistrements**, `conforme` vrai, aucune alerte, champs `id`, `titre`,
  `date`, `lieu`, `salle`, `lien` remplis (le prix n'est pas dans la réponse : pas de champ prix).
  Exemple : `id` 162353257, `titre` « U2 », `date` « 23/02/2027 », `lieu` « Mexico City, Ciudad de México,
  Méxique », `salle` « Estadio GNP Seguros Mexico City (formerly Foro Sol) », `lien` `…/E-162353257`.
- `uv run python mesure_offline.py` (hors dépôt, `pages-rejeu/` : le POST sans corps gardé dans
  `001-profil-www.viagogo.fr.json`, robots.txt dans `002-…` ; `socket.socket.connect` lève pendant la passe) :
  `recolte lancer exemples/viagogo-api-post.yaml --robots` → **code 0**, **1 page (1 api)**, **20 billets**,
  0 échec, 0 interdite par robots.txt, durée 0,0 s, robots.txt 200 (groupe `*`, le reste permis) ; aucune
  requête réseau. Sortie : `ecosysteme-hermes/cache/viagogo-api-post-2026-12-18/mesure-offline.json`,
  `offline-apres/`.
- La réponse et la recette lisent **20 événements** : les 60 événements annoncés par la page ne sont pas dans
  cet appel (`page=2` ignoré, corps vide, aucune clé de suite, 3 POST = 2 refus + 1 réponse). Carte
  « Décision humaine » `t_5599f546` créée pour Ethan (comment vouloir lire les 60 événements : API POST à
  corps vide depuis Chrome, clic de page suivante, ou laisser 9 cartes).

## 4. Tests et fichiers

- `tests/test_fabrique_post.py` : POST sans corps → recette `post: {}`, corps envoyé `""` (le faux site répond
  le JSON seulement au POST sans corps, et la page HTML à l'objet vide `{}` en JSON) ; rejeu CLI 20 lignes ;
  `post: {}` lu, `post: {corps: ""}` refusé.
- `tests/test_plan.py` : `api("POST", "")` entre en M3 avec `corps == ""` et la raison « sans corps » ;
  `api("POST", None)` (corps illisible) reste sans M3.
- `tests/test_appels_observes.py` : POST sans corps (`post_data` et `post_data_buffer` vides) → `corps_requete
  == ""` ; corps binaire ou de plus de 20 000 caractères → `None`.
- `tests/test_pages_gardees.py` : un POST sans corps gardé n'a pas de `corps_requete` et se retrouve au rejeu
  par sa méthode seule.
- Ciblés (26 fichiers liés) : `uv run python -m pytest -q -n 12 …` → **302 passés** (34 s) ; suite complète
  `uv run python -m pytest -q -n 12` (temporaires sur le SSD) : **3 978 passés, 0 échec**, code 0 (13 min 58,
  `suite-complete.txt`). `uv run ruff check src tests`, `uv run ruff format --check src tests`, `uv run pyright` :
  verts (0 erreur).
- Fichiers : `src/wisp/recettes.py`, `moteur.py`, `plan.py`, `fabrique.py`, `rapide.py`, `pages_gardees.py`,
  `reparation.py`, `parcours/http.py`, `cli/demande.py`, `cli/profiler.py`, `docs/plan.md`,
  `docs/recettes.md`, `exemples/viagogo-api-post.yaml`, `docs/essais/viagogo-api-post-2026-12-18.md`,
  `notes/ia/journal.md`, tests `test_fabrique_post.py`, `test_plan.py`, `test_appels_observes.py`,
  `test_pages_gardees.py`.
- Hors dépôt (SSD, non gardé) : `ecosysteme-hermes/cache/viagogo-api-post-2026-12-18/` — `sonde_fetch_page.py`,
  `sonde_http_direct.py`, `sonde.json`, `mesure-http-direct.json`, `page.html`, `reponse-post-1.json`,
  `reponse-post-2.json`, `reponse-post-3.json`, `essai-*.json`, `recette-viagogo-api.yaml`,
  `mesure_offline.py`, `mesure-offline.json`, `pages-rejeu/`, `offline-apres/`, `cache-robots/`,
  `suite-complete.txt`.
