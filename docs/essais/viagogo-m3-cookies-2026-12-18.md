# Viagogo — l'API POST `?method=GetPerformerSeoTableRows` par le client HTTP : 403 DataDome sans le cookie `datadome` du Chrome, 200 JSON 20 lignes avec (18/12/2026, core, carte `t_604c43fe`)

Suite de `docs/essais/viagogo-api-post-2026-12-18.md` (cycle `t_7577166e`, commit `3bcaa37`) et de
`docs/essais/viagogo-api-2026-12-18.md` : la page `https://www.viagogo.fr/Billets-de-concert/Pop-Rock/U2-Billets`
appelle en POST sans corps `…/U2-Billets?method=GetPerformerSeoTableRows` (20 lignes à `performerEventTableRows[*]`,
en-tête `x-csrf-token` dans `input#x-csrf-token`). Le 18/12 à 17:08–17:12, `wisp profiler … --navigateur --plan
--essayer --champs "date,lieu,lien" --robots` (Chrome M7) a montré le plan **1. M3**, 2. M7, 3. M8 et l'essai M3
**rejeté** : « l'appel a répondu statut 403, text/html, 781 o : aucune donnée » — le client HTTP n'a pas les cookies
du Chrome, DataDome rend son défi (`geo.captcha-delivery.com`).

La carte demandait : mesurer d'abord, **sans changer le code** (sondes hors dépôt sur le SSD, aucune valeur de
cookie ni de jeton écrite) : (1) le POST par `curl_cffi` (`MoteurRapide`) avec un cookie de DataDome obtenu par un
Chrome neuf de la commande — 200 JSON ? (2) pourquoi l'essai M3 ne passe pas là où le POST depuis la page passe
(mêmes en-têtes `x-csrf-token`/`referer`/`content-type`, `ReleveEntete` lit le jeton dans `input#x-csrf-token`) ?
(3) vérifier que le défi n'est pas contourné : rien ne résout le défi, on mesure seulement si les cookies du Chrome
suffisent. Puis un changement isolé à la fois, mesuré avant/après — **sauf si partager les cookies du Chrome ou
changer la voie M3 touche une décision (identité, contournement)** : dans ce cas, une carte « Décision humaine »
pour Ethan, et on s'arrête.

## 0. Protocole écrit avant la mesure (18/12 19:45)

- Gardes comme la commande : `boucle.verifier_cible` avec l'autorisation écrite (« Essai de lecture publique
  demandé par l'équipe (échantillon de 5 lignes, robots.txt respecté) »), `robots.txt` lu par
  `lecteur_de_recette` (`MoteurRapide`, cache disque, sortie proxy : 200, 13 594 o, `www.viagogo.fr` permis, aucun
  `Crawl-delay`), proxy `WISP_PROXY` (`http://192.168.1.201:8888`), Chrome M7 par `MoteurNavigateur.depuis`
  (Google Chrome 159.0.8154.112, `channel: chrome`), aucun clic, aucun solveur, aucun cookie forcé.
- **Aucune valeur de cookie ni de jeton écrite** (ni dans la sonde, ni dans le rapport) : noms, domaines, chemins,
  longueurs, booléens « égale au cookie du Chrome » seulement. Les cookies et le jeton restent en mémoire ; les
  réponses JSON publiques sont gardées dans le dossier de la sonde (SSD, non versionné).
- Mesures prévues : (1) POST sans corps `API` par une session `curl_cffi` neuve (`impersonate="chrome"`,
  `chrome152` de curl_cffi 0.17.0) avec les cookies `viagogo.fr` du Chrome, avec et sans les en-têtes du POST de la
  page ; le cookie `datadome` seul ; les autres cookies seuls ; sans cookie ; (2) le chemin réel
  `MoteurRapide.lire(API, corps_post="")` avant et après avoir posé les cookies du Chrome dans la session du
  moteur ; les en-têtes de la page et le jeton sans cookie ; (3) aucun solveur, aucun clic : le cookie vient d'une
  page lue par le Chrome de la commande.
- Règle de décision fixée d'avance : si le POST ne passe qu'avec le cookie `datadome` du Chrome, ou seulement par
  Chrome, le changement touchant l'identité (cookie de clearance d'un autre crank) ou le contournement d'un défi, une
  carte « Décision humaine » est créée pour Ethan et **aucun code n'est changé**. Sinon, un changement isolé, mesuré
  avant/après (taux de 403/JSON du POST, lignes lues), tests réels, aucun seuil changé.

## 1. Ce que la mesure a trouvé (18/12 19:47–20:15, six passes)

Hors dépôt (SSD) : `ecosysteme-hermes/cache/viagogo-m3-cookies-2026-12-18/` — `sonde_cookies.py` (19:47),
`grille_entetes.py` (19:54), `grille_jeton.py` (19:58), `passe4.py` (20:04), `passe5.py` (20:11),
`passe6.py` (20:15), leurs JSON (`sonde.json`, `grille.json`, `grille-jeton.json`, `passe4.json`, `passe5.json`,
`passe6.json`) et les réponses JSON gardées (`essai-*.json`, `grille-*.json`, `passe4-*.json`, `passe5-*.json`,
`passe6-*.json`). Aucun fichier du dépôt touché par les sondes.

### 1.1 Le Chrome de la commande (M7)

| | mesure |
|---|---|
| page | **200**, 174 891 / 190 548 / 192 120 o (19:47, 20:04, 20:11), aucun défi sur la page rendue |
| user-agent | `Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/159.0.0.0 Safari/537.36` |
| cookies `viagogo.fr` | **14** (16 cookies en tout, un `.spotify.com` écarté) : `_fbp`, `_rvt`, `auths`, `ctattr`, `d`, `datadome`, `g_state`, `ph_phc_…_posthog`, `ph_phc_…_posthog_cpm`, `s`, `uis`, `ulv`, `wsso`, `wsso-session` |
| `datadome` | **1 cookie**, 128 caractères, `.viagogo.fr`, `/`, `Secure`, `SameSite=Lax`, avec expiration |
| POST de la page | `POST …/U2-Billets?method=GetPerformerSeoTableRows`, sans corps ; en-têtes : `accept: */*`, `content-type: application/json`, `origin: https://www.viagogo.fr`, `referer: <la page>`, `x-csrf-token`, `user-agent` Chrome 159, `sec-ch-ua` (`"Google Chrome";v="159"`, `"Not/A)Brand";v="8"`, `"Chromium";v="159"`), `sec-ch-ua-mobile: ?0`, `sec-ch-ua-platform: "macOS"`, `cookie` |
| jeton | `input#x-csrf-token[value]`, **107 caractères**, le même que `x-csrf-token` du POST de la page ; la valeur n'est jamais écrite |

Le POST de la page a rendu 200 JSON après deux 403 DataDome (781 o) au chargement (comme mesuré le 16:20 et
17:15) : le Chrome exécute le défi, puis le POST passe.

### 1.2 Sans aucun cookie : le défi DataDome, toujours (403, 781 o)

Tous les essais : session `curl_cffi` neuve (`impersonate="chrome"` → `chrome152`), POST sans corps sur `API`,
réponse `text/html;charset=utf-8`, **781 o**, `geo.captcha-delivery.com`, 0 ligne ; `Set-Cookie: datadome` (cookie
de défi, jamais repris ensuite).

| essai (sans cookie) | fois | réponse |
|---|---|---|
| sans en-tête | 4 | 403 781 o |
| en-têtes complets de la page + `x-csrf-token` | 4 | 3 × 403, **1 × 200** (19:47:31) |
| `content-type` + `origin` + `referer` + jeton | 1 | 403 781 o |
| en-têtes de la page sans jeton | 1 | 403 781 o |
| grille de 13 combinaisons d'en-têtes (sans jeton) : `accept`, `content-type`, `user-agent` Chrome 159, `sec-ch-ua*` 159, `origin`, `referer`, et leurs combinaisons | 13 | 403 781 o |
| grille de 14 combinaisons **avec** jeton (le jeton seul, jeton + `accept`/`content-type`/`user-agent`/`sec-ch-ua*`, … jusqu'aux en-têtes complets de la page) | 14 | 403 781 o |

**37 POST sans cookie : 36 × 403 781 o, 1 × 200** (19:47:31, essai « en-têtes de la page sans cookie ») — ce 200
n'a pas été reproduit : la même requête, rejouée 4 fois (19:58 ×1, 20:04 ×3), rend 403 à chaque fois, et les en-têtes
de la page **sans** jeton (19:54, 20:04 : 2 essais) rendent 403 aussi. Un deuxième 200 isolé (19:47:51, 13 cookies
**sans `datadome`** + en-têtes de la page) n'a pas été reproduit non plus : rejoué 3 fois à 20:15 (sans `datadome`,
sans en-tête et avec en-têtes de la page) → 403.
Ce sont deux événements isolés de DataDome (même proxy), pas un effet d'en-tête : **les en-têtes de la page et le
jeton ne remplacent pas le cookie**.

### 1.3 Avec les cookies du Chrome : 200 JSON, 20 lignes

Tous les essais avec le cookie `datadome` du Chrome : **200 `application/json`**, **14 093 o** (14 021 o avec
`accept-language: fr-FR`), **20 lignes** `performerEventTableRows[*]`, **20 identifiants distincts** (`eventId`),
mêmes clés qu'au 16:20.

| essai par une session `curl_cffi` neuve (cookie du Chrome) | fois | réponse |
|---|---|---|
| les 14 cookies, sans aucun en-tête | 4 | 200 JSON 14 093 o, 20 lignes |
| les 14 cookies + en-têtes de la page | 3 | 200 JSON 14 093 o, 20 lignes |
| les 14 cookies + en-têtes de la page sans `user-agent` | 1 | 200 JSON 14 093 o, 20 lignes |
| les 14 cookies + `accept-language` (`fr-FR` ou `en-US`) | 2 | 200 JSON (14 021 o en français, 14 093 o en anglais) |
| le cookie `datadome` **seul**, sans aucun en-tête | 4 | 200 JSON 14 093 o, 20 lignes |
| le cookie `datadome` **seul** + en-têtes de la page | 2 | 200 JSON 14 093 o, 20 lignes |
| le cookie `datadome` **seul** + `accept-language: fr-FR` | 1 | 200 JSON 14 021 o, 20 lignes |
| les 13 autres cookies (sans `datadome`), sans en-tête | 1 | 403 781 o |
| les 13 autres cookies (sans `datadome`) + en-têtes de la page | 3 | 403 781 o |
| `wsso` seul, `wsso-session` seul, `uis` seul, `wsso` + `uis` + `wsso-session`, avec ou sans en-têtes de la page | 7 | 403 781 o |
| GET de la page avec les 14 cookies | 1 | 200 `text/html`, 172 983 o (la page) |
| GET de l'API avec les 14 cookies | 1 | 200 `text/html`, 175 291 o (la page, pas le JSON) |

(Les essais par le moteur `MoteurRapide` lui-même sont au 1.4.)

- **Le cookie `datadome` seul suffit** : c'est lui, et lui seul, qui fait passer le POST à 200 JSON (20 lignes, 20
  identifiants) par `curl_cffi` (`impersonate="chrome"` → `chrome152` : TLS et `user-agent` Chrome 152 Windows,
  `sec-ch-ua` Chrome 152 Windows, `accept: text/html,…`), sans aucun en-tête du POST de la page.
- **Le cookie n'est pas lié au `user-agent`/TLS du Chrome qui l'a obtenu** : obtenu par Chrome 159 macOS, il passe
  avec l'empreinte de `curl_cffi` `chrome152` (Windows), avec ou sans les en-têtes de Chrome 159. Même proxy
  (`http://192.168.1.201:8888`).
- **Ni le jeton ni un en-tête n'est exigé** quand le cookie est là : les 14 cookies sans aucun en-tête → 200
  (répété 3 fois), le cookie `datadome` seul sans en-tête → 200 (répété 4 fois). Le jeton est inutile avec cookie.
- **Un GET de l'API ne rend jamais le JSON** (même avec les cookies) : la page HTML. M1/M2 ne lisent pas cette API.
- **Le 200 sans cookie (19:47:31) reste isolé** : aucune condition d'en-tête trouvée (37 essais sans cookie → 36
  403) ; il n'est pas retenu comme preuve qu'un en-tête suffit.

### 1.4 Le chemin réel de la commande : `MoteurRapide.lire(API, corps_post="")`

| avant / après | réponse |
|---|---|
| sans cookie (`MoteurRapide.lire(API, corps_post="")`, session neuve) | **403** `text/html;charset=utf-8` 781 o, défi DataDome, 0 ligne |
| après avoir posé les 14 cookies du Chrome dans la session `curl_cffi` du moteur | **200** `application/json` 14 093 o, 20 lignes, 20 identifiants distincts (2 essais sans en-tête, 1 avec `entetes=entetes_page` : même réponse) |
| `MoteurRapide.lire(API, corps_post="")` après avoir posé le `datadome` seul | **200** `application/json` 14 093 o, 20 lignes |

**Pourquoi l'essai M3 du `profiler --essayer` échoue** (code + mesure) :
- `cli/profiler.py` (comme `cli/demande.py`) construit `acces.post` ainsi : `lambda url, corps:
  http.lire(url, corps_post="" if corps == "" else json.loads(corps))` → `MoteurRapide.lire(adresse,
  corps_post="")` → `_lire_empreinte` → `session.post(adresse, timeout=…, verify=…, allow_redirects=False,
  **proxy)` : la session `curl_cffi` ouverte par `MoteurRapide.ouvrir()` (`impersonate="chrome"`, `chrome152`) n'a
  que les cookies que ses propres réponses ont posés (`robots.txt`, page GET, sitemap). Elle n'a jamais le cookie
  `datadome` du Chrome : **403 DataDome 781 o**.
- `MoteurRapide.cookies()` lit les cookies du moteur HTTP pour les donner au Chrome de la montée (`escalade`,
  « même visiteur »), jamais l'inverse ; et `escalade` retire les cookies de clearance (`cf_clearance`, `datadome`,
  `_abck`, …) de ce passage (`_est_cookie_de_clearance`, « jamais repris par un autre crank »). Le Chrome et le
  client HTTP sont deux moteurs séparés, chacun son pot de cookies.
- `MoteurAuto._lire_post` : « une API en POST JSON : le cran `rapide` seul la rappelle (un navigateur ne rejoue pas
  un POST), donc jamais de montée » — même en `auto`, un POST refusé ne monte pas à Chrome.
- **Les en-têtes ne remplacent pas le cookie** : `lire(adresse, corps_post=…, entetes=…)` n'envoie même pas
  `entetes` pour un POST — `_lire_empreinte` (`rapide.py`) ne passe `headers=` qu'à la branche GET ; les branches
  POST (`session.post(adresse, json=corps_post, …)` et `session.post(adresse, …)` sans corps) n'ont aucun
  `headers=`. Même avec tous les en-têtes de la page et le jeton, mesuré : 403 (14 essais à 19:58 + 3 à 20:04).
- **Le jeton n'est pas la cause** : avec cookie, sans jeton → 200 (3 fois) ; depuis la page, le POST sans jeton →
  200 (16:22, déjà mesuré).

### 1.5 Ce que le cookie change dans la réponse JSON : la langue (`accept-language`)

Le client HTTP `curl_cffi` envoie par défaut `accept-language: en-US,en;q=0.9` ; la page Chrome, `fr-FR` :

| essai avec cookie `datadome` | octets | sha256 | date | lieu |
|---|---|---|---|---|
| sans en-tête (`curl_cffi` : `en-US`) | 14 093 | `39054eac0c66c57e` | `02/23/2027` | « Mexico City, Ciudad de México, **Mexico** » |
| `accept-language: en-US,en;q=0.9` | 14 093 | `39054eac0c66c57e` | `02/23/2027` | « … **Mexico** » |
| `accept-language: fr-FR,fr;q=0.9` | 14 021 | `9a3d5b47ad88c2a8` | `23/02/2027` | « … **Méxique** » |
| page (Chrome, 16:20, déjà gardée) | 14 021 | `9a3d5b47ad88c2a8` | `23/02/2027` | « … **Méxique** » |

Le JSON change de langue selon `accept-language` : 20 lignes, mêmes clés, mêmes identifiants, mais `formattedDate`
en américain (`02/23/2027`) et `formattedVenueLocation` en anglais (« Mexico ») avec le défaut de `curl_cffi`, et
la réponse française (`23/02/2027`, sha `9a3d5b47ad88c2a8`) avec `accept-language: fr-FR` — comme celle de la page.
Un futur M3 par le client HTTP devrait donc porter aussi la langue (`accept-language`), ou la recette un format de
date américain : **mesuré, pas encore changé** (`lire(..., entetes=...)` n'envoie pas d'en-tête pour un POST).

### 1.6 Le défi n'est pas contourné

- Aucun solveur, aucun clic, aucune case, aucun cookie forcé : le seul cookie utilisé est celui que le Chrome de la
  commande a reçu en lisant la page publique (200, sans défi sur la page rendue ; ses POST au chargement ont reçu
  deux 403 de défi, que le JS de la page a passés comme en 16:20/17:15).
- Les 403 mesurés sont le défi DataDome (`geo.captcha-delivery.com`, « Please enable JS… », 781 o) : rien dans les
  sondes ne le résout ; on mesure seulement que le cookie du Chrome — et lui seul (`datadome`) — fait passer le POST
  par le client HTTP.
- **Conclusion** : `MoteurRapide` (client HTTP, `curl_cffi`) lit le POST M3 **200 JSON, 20 lignes** dès qu'il porte
  le cookie `datadome` du Chrome de la commande ; sans lui, 403 DataDome — quels que soient les en-têtes et le jeton.
  Le partager (Chrome → client HTTP) touche une décision du projet : `escalade.py` pose la ligne dure « les cookies
  de clearance d'un WAF (`cf_clearance`, `datadome`, …) ne sont jamais repris par un autre crank », et
  `MoteurAuto._lire_post` ne monte jamais à Chrome. **Aucun code changé** : carte « Décision humaine » pour Ethan.

## 2. Décision demandée à Ethan (carte `t_ff0c05fa`, « Décision humaine »)

Comment vouloir lire l'API POST `?method=GetPerformerSeoTableRows` par le client HTTP (M3 en ligne, 200 JSON,
20 lignes) :

1. **Partager le cookie du Chrome avec le client HTTP** dans la même commande (le Chrome lit la page — son défi
   DataDome est passé par la page elle-même — puis `MoteurRapide` reçoit le cookie `datadome` du Chrome) : mesuré,
   sans lui 403, avec lui 200 JSON 20 lignes ; à décider : la ligne « jamais un `datadome` repris » de `escalade.py`
   et de `docs/architecture-*` s'applique-t-elle aussi à ce sens-là (Chrome → client HTTP, même commande) ? Et la
   langue : `accept-language: fr-FR` pour la réponse française (`23/02/2027`), ou format américain pour la recette ?
2. **Lire le POST M3 par le Chrome** (`acces.rendu` / API exécutée dans la page) : changerait
   `MoteurAuto._lire_post` (« un navigateur ne rejoue pas un POST ») — coûteux (un Chrome par API) et à décider.
3. **Laisser M3 en ligne impossible sur ce site** : la recette `exemples/viagogo-api-post.yaml` reste lue hors
   ligne sur la réponse gardée (`--rejouer-pages`, 20 événements) ; `profiler --essayer` continue de rejeter M3
   (403 DataDome) et retient M7 (67 %).

Ne rien coder avant la réponse : le POST M3 par le client HTTP ne passe qu'avec le cookie `datadome` du Chrome
(ou par Chrome) — mesuré, non changé.

## 3. Fichiers et vérification

- Documentation seulement : `docs/essais/viagogo-m3-cookies-2026-12-18.md`, `notes/ia/journal.md`,
  `PROGRESSION.md` (hors dépôt). Aucun code ni test changé : aucun test à relancer (l'arbre de la copie est
  `hermes-dev`, `8893953`).
- Hors dépôt (SSD, non versionné) : `ecosysteme-hermes/cache/viagogo-m3-cookies-2026-12-18/` — `sonde_cookies.py`,
  `grille_entetes.py`, `grille_jeton.py`, `passe4.py`, `passe5.py`, `passe6.py`, `sonde.json`, `sonde.txt`,
  `grille.json`, `grille-jeton.json`, `passe4.json`, `passe5.json`, `passe6.json`, les réponses JSON gardées
  (`essai-*.json`, `grille-*.json`, `passe4-*.json`, `passe5-*.json`, `passe6-*.json`). Aucune valeur de cookie ni
  de jeton n'est écrite dans ces fichiers (noms et longueurs seulement).
- Décision humaine : carte `t_ff0c05fa` (assignée à `core`, bloquée, créée le 18/12 par ce cycle).
