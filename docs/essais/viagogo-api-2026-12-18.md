# Viagogo — l'API `POST ?method=GetPerformerSeoTableRows` : réponse gardée, essais du POST sans corps et de GET — leçon d'un changement annulé (18/12/2026, core, cycle `t_7577166e`)

Suite de `docs/essais/viagogo-pagination-2026-12-18.md` (cycle `t_b80d4b92`) : la page d'événements
`https://www.viagogo.fr/Billets-de-concert/Pop-Rock/U2-Billets` appelle en POST
`…/U2-Billets?method=GetPerformerSeoTableRows` (20 lignes à `performerEventTableRows[*]`, 14 021 o, en-tête
`x-csrf-token`). La carte `t_6047113a` demandait : garder la réponse JSON, essayer le POST **sans corps** avec et
sans jeton, vérifier si GET répond, compter les lignes et la suite, puis écrire une recette M3 pour un POST à corps
vide.

**Collision** : la carte `t_6047113a` (la même étape) a été prise par un autre cycle à 16:13 pendant cette mesure
(son protocole, sa sonde et son rapport `docs/essais/viagogo-api-post-2026-12-18.md` sont dans le même dossier de
cache), et c'est **son changement** qui est le bon : `post` **sans corps** (`post: {}`, pas de `corps` dans la recette).
Ce cycle-ci a fait la mesure ci-dessous, puis **annulé** son changement (`3bcaa37`, annulé par `cf7039e`) : il écrivait
`post: {corps: {}}`, or un corps `{}` envoyé en `Content-Type: application/json` rend la **page HTML**, pas le JSON
(mesuré, `essais-corps-json.json`). Aucun code ni test ne change ici.

## 1. La réponse gardée (18/12 16:20, lecture publique, une page, Chrome, autorisation, `--robots`, proxy local)

| | mesure |
|---|---|
| page (Chrome) | **200** ; deux variantes : **numérotée** (`restGrid-1`…`restGrid-9` puis page 10, « Page suivante » 1 active, 9 cartes, 175 184 o) à 16:18 ; **« Afficher plus »** (`restGrid-see-more` 1, 9 cartes, 242 105 o après JS) à 16:22 |
| POST de la page | `POST …/U2-Billets?method=GetPerformerSeoTableRows`, `post_data` **`None`** et `post_data_buffer` **`None`** : **aucun corps envoyé** ; en-tête `x-csrf-token` (107 car.) |
| jeton | le même dans le HTML : `input#x-csrf-token[value]` (107 car.) — la seule valeur relevée, jamais écrite |
| réponse | **200**, `application/json`, **14 021 o** : `performerEventTableRows` (**20 lignes**), `showCmsBottomContent`, `showGenericFaq`, `showTourFaq`, `isTourFaqEligible` |
| clés d'une ligne | `aggregateFavorites`, `allowPublicPurchase`, `cityUrl`, `eventId`, `eventState`, `formattedDate`, `formattedVenueLocation`, `hasActiveListings`, `isDateConfirmed`, `isFavorite`, `isParkingEvent`, `isRefetchedGlobalEvent`, `isTbd`, `isTimeConfirmed`, `isUnderHundred`, `name`, `url`, `venueId`, `venueName`, `venueUrl` |
| les 20 dates (`formattedDate`) | 23/02, 26/02, 28/02, 02/03 (Mexico City, 4) ; 10/03, 12/03, 14/03, 16/03 (São Paulo, 4) ; 23/03, 25/03, 27/03, 29/03 (Buenos Aires, 4) ; 26/04, 28/04, 30/04 (Stockholm, 3) ; 05/05, 08/05, 09/05 (Saint-Denis, 3) ; 13/05, 15/05 (Barcelona, 2) — **toutes en 2027** |
| `name` | « U2 » sur les 20 lignes (l'artiste, indice faible du concept `titre`) |
| 403 au chargement | les premiers POST répondent **403** `text/html` 781 o (DataDome « Please enable JS… », `geo.captcha-delivery.com`) ; un POST suivant 200 JSON (16:47 : 403, 403, 200 ; 16:22 : 403 puis 200) |
| autres appels | `POST GetCarouselItems…` 200 `application/json` 15 695 o (10 ids, carrousels), `POST /jsa/v1/events` 43 o, `POST crowdcontrol.viagogo.fr` 231 o, `POST /tg/gs/ccm/collect` 0 o — **aucune autre liste d'événements** |

## 2. Essais depuis la page (Chrome, même page, mêmes cookies ; `fetch`, 2,5 s entre deux)

Table de `essais-api.json` (16:22) et `essais-corps-json.json` (17:44) :

| essai | statut | type | octets | lignes | ids communs |
|---|---|---|---|---|---|
| POST sans corps + jeton | 200 | `application/json` | 14 021 | 20 | — |
| POST sans corps **sans jeton** | 200 | `application/json` | 14 021 | 20 | 20/20 |
| POST sans corps + jeton + `content-type: application/json` | 200 | `application/json` | 14 021 | 20 | 20/20 |
| **GET** sans jeton | 200 | `text/html` | 183 821 | 0 | la page HTML, pas du JSON |
| GET avec jeton | 200 | `text/html` | 183 821 | 0 | la page HTML |
| POST corps `{}` sans type (fetch, `text/plain`) | 200 | `application/json` | 14 021 | 20 | 20/20 |
| **POST corps `{}` + `content-type: application/json`** | 200 | **`text/html`** | **182 226** | 0 | **la page HTML** |
| POST corps `[]` + `content-type: application/json` | 200 | `application/json` | 14 021 | 20 | 20/20 |
| POST `…&page=2` | 200 | `application/json` | 14 021 | 20 | 20/20 (paramètre d'adresse **ignoré**) |

- **Le jeton n'est pas exigé par cet appel** : POST sans corps sans `x-csrf-token` → même JSON (20/20).
- **GET ne lit pas l'API** : la même adresse en GET rend la page HTML (aucun M1/M2).
- **La suite n'existe pas dans cet appel** : `page=2` ignoré ; le fichier CDN public
  `stubhub-performer.BxBnuh6M.chunk.js` (460 104 o) appelle `i({method: "GetPerformerSeoTableRows", params: []})`,
  `staleTime: Infinity` — aucun paramètre.
- **« 60 événements dans tous les lieux »** est le compte de la grille (pagination numérotée `restGrid-1`…`4` puis
  page 10 = 10 pages de 6 cartes) ; **l'API ne donne que 20 lignes** (les 9 cartes rendues y sont). Les 3 POST du
  chargement ne sont donc pas 60 événements distincts : des tentatives après un 403 DataDome, la même réponse de 20
  lignes.

## 3. La leçon : l'objet vide `{}` n'est pas le POST sans corps

**Hypothèse annulée** (mesurée après coup) : « un POST avec `{}` rend le même JSON que le POST sans corps ». Vrai
seulement sans `Content-Type: application/json` (`text/plain` du `fetch` : 200 JSON) ; avec
`content-type: application/json` — ce que `MoteurRapide.post(…, json={})` envoie pour `post: {corps: {}}` — le site
rend **la page HTML** (200, 182 226 o), donc jamais le JSON. Le corps `[]` en `application/json` rend, lui, le JSON
(20/20) — mais ce n'est pas ce que la page envoie.

**Changement annulé** : `3bcaa37` (moteur : POST sans corps relevé `corps_requete = ""` ; plan : M3 avec
`Etape.corps = "{}"` ; tests) a été annulé par `cf7039e`. Le bon changement est celui de la carte `t_6047113a` :
`post` saisi **sans corps** (le POST part sans corps, comme la page), jamais l'objet vide.

**Reste (cartes de suite créées, core, `worktree:wisp`)** :
- `t_61b566a1` — sur les 20 lignes : `ville` 100 % mais la valeur est `cityUrl` (une adresse), `lieu` 0 % (trois clés
  à égalité `venueName`, `venueUrl`, `formattedVenueLocation`) ; `date` 100 % (`formattedDate`) et `lien` 100 %
  (`url`) sont bons ; `titre` 0 %, `prix` 0 %.
- `t_604c43fe` — le POST par le client HTTP (`curl_cffi`) répond 403 DataDome 781 o (sans les cookies du Chrome) :
  l'essai M3 ne passe pas sur le site (relevé le 18/12 17:1x : `MoteurRapide.lire(API, corps_post={})` → 403).

## 4. Fichiers et vérification

- Documentation seulement : `docs/essais/viagogo-api-2026-12-18.md`, `notes/ia/journal.md`, `PROGRESSION.md`.
  Aucun code ni test changé (l'arbre de la copie est celui de `hermes-dev`, `9817914`).
- Hors dépôt (SSD, non versionné) : `ecosysteme-hermes/cache/viagogo-api-2026-12-18/` — `sonde_reponse_api.py`,
  `sonde_api_essais.py`, `sonde_requetes.py`, `sonde_corps_json.py`, `reponses/reponse-post-{1,2}.json`,
  `essais-api.json`, `sonde-requetes.json`, `essais-corps-json.json`, `js/` (CDN public). Les fichiers de l'autre
  cycle (`sonde_api_post.py`, `sonde.json`, `page.html`, `chrome.json`, `cache-robots`) n'ont pas été touchés.
- Suite complète lancée avant l'annulation (`-n 12`, 17 min 05) : 3 971 passés, 5 échecs de budget de temps sous
  charge — les 5 repassés seuls verts (`test_api_etapes.py` ×2, `test_api_lot_reel.py`, `test_reperage_lourd.py`,
  `test_renouvellement_navigateur.py`, 4 verts en 70,8 s et le dernier seul en 0,22 s).
