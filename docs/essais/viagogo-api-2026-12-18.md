# Viagogo — l'API `POST ?method=GetPerformerSeoTableRows` : réponse gardée, POST sans corps, recette M3 à corps vide (18/12/2026, core, carte `t_7577166e`)

Suite de `docs/essais/viagogo-pagination-2026-12-18.md` (cycle `t_b80d4b92`) : la page d'événements
`https://www.viagogo.fr/Billets-de-concert/Pop-Rock/U2-Billets` appelle en POST
`…/U2-Billets?method=GetPerformerSeoTableRows` (20 lignes à `performerEventTableRows[*]`, 14 021 o, en-tête
`x-csrf-token`). La carte `t_6047113a` demandait : garder la réponse JSON, essayer le POST **sans corps** avec et
sans jeton, vérifier si un GET répond, compter les lignes et la suite, puis écrire une recette M3 pour un POST à
corps vide.

**Collision de deux cartes** : la carte `t_6047113a` (la même étape) a été prise par un autre cycle à 16:13 pendant
cette mesure (son protocole et sa sonde sont dans le même dossier de cache : `sonde_api_post.py`, `sonde.json`,
`page.html`, `chrome.json`, `docs/essais/viagogo-api-post-2026-12-18.md`). Ce cycle-ci (`t_7577166e`) a fait la mesure
et le changement isolé décrits ici, commit indiqué dans `notes/ia/journal.md`.

## 1. Ce qui est mesuré (lecture publique, une page, Chrome, 18/12 16:18–16:47)

Gardes de la commande : `boucle.verifier_cible` avec l'autorisation `Essai de lecture publique demandé par l'équipe
(échantillon de 5 lignes, robots.txt respecté)`, `robots.txt` 200 permis, proxy local `WISP_PROXY`, Chrome M7, aucun
clic, aucun jeton écrit.

| | mesure |
|---|---|
| page (Chrome) | **200** ; deux variantes revues : **numérotée** (`restGrid-1`…`restGrid-9` puis page 10, « Page suivante » 1 active, 9 cartes, 175 184 o) à 16:18, **« Afficher plus »** (`restGrid-see-more` 1, 0 numéro, 9 cartes, 242 105 o après JS) à 16:22 |
| POST de la page | `POST …/U2-Billets?method=GetPerformerSeoTableRows`, `post_data` **`None`** et `post_data_buffer` **`None`** : **aucun corps envoyé** ; en-tête `x-csrf-token` (107 car.) |
| jeton | le même dans le HTML : `input#x-csrf-token[value]` (107 car.) — la seule valeur relevée, jamais écrite |
| réponse | **200**, `application/json`, **14 021 o** : clés `performerEventTableRows` (**20 lignes**), `showCmsBottomContent`, `showGenericFaq`, `showTourFaq`, `isTourFaqEligible` |
| clés d'une ligne | `aggregateFavorites`, `allowPublicPurchase`, `cityUrl`, `eventId`, `eventState`, `formattedDate`, `formattedVenueLocation`, `hasActiveListings`, `isDateConfirmed`, `isFavorite`, `isParkingEvent`, `isRefetchedGlobalEvent`, `isTbd`, `isTimeConfirmed`, `isUnderHundred`, `name`, `url`, `venueId`, `venueName`, `venueUrl` |
| les 20 dates (`formattedDate`) | 23/02, 26/02, 28/02, 02/03 (Mexico City, 4) ; 10/03, 12/03, 14/03, 16/03 (São Paulo, 4) ; 23/03, 25/03, 27/03, 29/03 (Buenos Aires, 4) ; 26/04, 28/04, 30/04 (Stockholm, 3) ; 05/05, 08/05, 09/05 (Saint-Denis, 3) ; 13/05, 15/05 (Barcelona, 2) — **toutes en 2027** |
| `name` | « U2 » sur les 20 lignes (le nom de l'artiste, un indice faible du concept `titre`) |
| 403 au chargement | les premiers POST ont répondu **403** `text/html` 781 o (corps DataDome « Please enable JS… », `geo.captcha-delivery.com`) ; un POST suivant répond 200 JSON (sonde de 16:47 : 403, 403, 200 ; 16:22 : 403 puis 200) |
| autres appels | `POST GetCarouselItems…` 200 `application/json` 15 695 o (10 ids d'événements, carrousels), `POST /jsa/v1/events` 43 o, `POST crowdcontrol.viagogo.fr` 231 o (sous-domaine), `POST /tg/gs/ccm/collect` 0 o (mesure) ; **aucune autre liste d'événements** |

### Essais depuis la page (Chrome, même page, mêmes cookies ; `fetch`, 2,5 s entre deux ; table de `essais-api.json`)

| essai | statut | type | octets | lignes | ids communs avec le POST |
|---|---|---|---|---|---|
| POST sans corps + jeton | 200 | `application/json` | 14 021 | 20 | — |
| POST sans corps **sans jeton** | 200 | `application/json` | 14 021 | 20 | 20/20 |
| POST sans corps + jeton + `content-type: application/json` | 200 | `application/json` | 14 021 | 20 | 20/20 |
| **GET** sans jeton | 200 | `text/html` | 183 821 | 0 | — (la page HTML, pas du JSON) |
| GET avec jeton | 200 | `text/html` | 183 821 | 0 | — |
| POST corps `{}` | 200 | `application/json` | 14 021 | 20 | 20/20 |
| POST `…&page=2` | 200 | `application/json` | 14 021 | 20 | 20/20 (paramètre d'adresse **ignoré**) |

- **Le jeton n'est pas exigé par cet appel** : sans `x-csrf-token`, le POST sans corps répond le même JSON (20/20).
- **GET ne lit pas l'API** : la même adresse en GET rend la page HTML (200, 183 821 o) — aucun M1/M2.
- **La suite n'existe pas dans cet appel** : le `page=2` de l'adresse est ignoré, le corps `{}` répond la même page ;
  le fichier `stubhub-performer.BxBnuh6M.chunk.js` (CDN public, 460 104 o) appelle
  `i({method: "GetPerformerSeoTableRows", params: []})` — **aucun paramètre**, `staleTime: Infinity`.
- **La page d'événements** : « 60 événements dans tous les lieux » est le compte de la grille (pagination numérotée
  `restGrid-1`…`restGrid-4`, puis page 10 = 10 pages de 6 cartes) ; **l'API ne donne que 20 lignes** (les 9 cartes
  rendues sont dans ces 20 lignes : `162469233`, `162469225`, `162520236` « près de chez vous » et les 6 premières
  « tous les lieux »). Les 3 POST du chargement ne sont donc **pas** 60 événements distincts : des tentatives après un
  403 de défi DataDome, la même réponse de 20 lignes.

## 2. Le changement isolé : un POST sans corps entre dans le plan (M3), l'objet vide `{}` écrit

Mesuré sur le site : un POST sans corps et le corps `{}` rendent **le même JSON** (14 021 o, 20 lignes). Le format de
recette ne change pas : `post: {corps: {}}` (l'objet vide, écrit dans la recette) est déjà valide.

- `src/wisp/moteur.py` : `_corps_binaire(requete)` (le tampon `post_data_buffer`) ; dans `releve_json`, un POST dont
  `post_data` et `post_data_buffer` sont vides est relevé avec `corps_requete = ""` (« aucun corps envoyé ») ; un corps
  binaire ou de plus de 20 000 caractères garde `corps_requete = None` (jamais rejoué).
- `src/wisp/plan.py` : M3 est proposée quand `corps_requete is not None` (avant : seulement s'il était vrai) ; avec
  `corps_requete` vide, `Etape.corps = "{}"` et la raison dit « la page appelle une API en POST sans corps : … ;
  l'objet vide « {} » est écrit (mesuré : un POST sans corps rend le même JSON), jamais un corps inventé ».
- `docs/recettes.md` (§ API en POST JSON), `docs/plan.md` (M3, limites), docstring de `src/wisp/plan.py`.

**Avant / après hors ligne** sur la réponse gardée (`reponses/reponse-post-2.json`, 14 021 o, 20 lignes ; `mesure.py`,
aucune requête) :

| | avant (`corps_requete = None`) | après (`corps_requete = ""`) |
|---|---|---|
| plan (`titre,date,lieu,prix` ou `date,lien`) | `M7, M8` — **aucun M3** | **`M3` (corps `{}`), `M7`, `M8`** |
| essai M3, demande `date,lien` | aucune méthode M3 | **20 lignes, complétude 100 %** (`date` 100 %, `lien` 100 %), corps envoyé `{}` |
| essai M3, demande `titre,date,lieu,prix` | aucune méthode M3 | 20 lignes, **25 %** (`date` 100 %, `titre`/`lieu`/`prix` 0 %), motif « lieu 0% : champ trop vide » |
| fabrique M3, `date,lien` | — | recette 851 o : `post: {corps: {}}`, `champs: date: formattedDate, lien: url`, avertissement « une seule page » |
| par champ sur les 20 lignes | — | `date` 100 % (`formattedDate`), `lien` 100 % (`url`), `ville` 100 % (**`cityUrl`**, une adresse), `lieu` 0 %, `titre` 0 %, `prix` 0 % |

**Sur le site, les 18/12 17:08–17:12** (`wisp profiler … --navigateur --plan --essayer --champs "date,lieu,lien" --robots`) :

- profil : page HTTP 403 ; 5 appels JSON relevés (`crowdcontrol` 231 o, `GetPerformerSeoTableRows` **20 éléments**,
  `GetCarouselItems` 6 éléments `altPerformersCarousel[*]`, `jsa/v1/events` 43 o) — `GetPerformerSeoTableRows` et
  `GetCarouselItems` ont `corps_requete` vide (POST sans corps) ; les deux autres gardent leur corps (jamais écrit ici).
- **plan : 1. M3 (corps `{}`), 2. M7, 3. M8** ; l'essai : **M3 rejetée** — « l'appel a répondu statut 403,
  text/html, 781 o : aucune donnée » (le client HTTP `curl_cffi` n'a pas les cookies du Chrome : DataDome) ; **M7
  retenue à 67 %** (`date` 100 %, `lien` 100 %, `lieu` 0 %), 9 enregistrements, 1 page ; M8 impossible.

## 3. Ce qui reste (non corrigé ici)

- **`ville` lue comme une adresse** (`cityUrl`) et **`lieu` à trois clés à égalité** (`venueName`, `venueUrl`,
  `formattedVenueLocation`, toutes un jeton `venue`) : `formattedVenueLocation` porte « Mexico City, Ciudad de México,
  Méxique » ; `ville` à 100 % est donc un faux plein. Carte de suite créée.
- **M3 par le client HTTP refusé par le défi DataDome (403, 781 o)** : l'essai M3 ne passe pas sur le site sans les
  cookies du Chrome (le POST depuis la page, eux, passe à 200). Carte de suite créée.
- Les 60 événements de la grille (« 60 événements dans tous les lieux ») ne viennent pas de cette API (20 lignes,
  `params: []`) : le clic « Afficher plus » ou « Page suivante » reste la mesure de la carte `t_4d51fcfb`.
- Aucun seuil changé ; `tests/test_documents_decision.py` non touché.

## 4. Fichiers et vérification

- `src/wisp/moteur.py`, `src/wisp/plan.py`, `docs/recettes.md`, `docs/plan.md`, `docs/essais/viagogo-api-2026-12-18.md`.
- Tests : `tests/test_plan.py` (+1 : un POST sans corps envoyé entre dans le plan avec l'objet vide), `tests/test_appels_observes.py`
  (+2 : POST sans corps relevé `""` ; corps binaire ou trop long reste `None`), `tests/test_fabrique_post.py`
  (+2 : `post: {corps: {}}` écrit, le faux site refuse tout autre corps ; la recette relit les 20 lignes) — **48 verts**
  (`test_plan.py`, `test_appels_observes.py`, `test_fabrique_post.py`, 4,0 s) ; sélection 15 fichiers (plan, api, post,
  entêtes, profil) **181 verts** (132,8 s) ; `ruff check`, `ruff format --check` (496 fichiers), `pyright` 0 erreur.
- Hors dépôt (SSD, non versionné) : `ecosysteme-hermes/cache/viagogo-api-2026-12-18/` — `sonde_reponse_api.py`,
  `sonde_api_essais.py`, `sonde_requetes.py`, `mesure.py`, `reponses/reponse-post-{1,2}.json`, `essais-api.json`,
  `sonde-requetes.json`, `profil-plan.json`, `profil-essai.json`, `essai-reel.json`, `js/` (fichiers du CDN public).
- Le dossier de cache porte aussi les fichiers de l'autre cycle (`sonde_api_post.py`, `sonde.json`, `page.html`,
  `chrome.json`, `cache-robots`) : non touchés.
