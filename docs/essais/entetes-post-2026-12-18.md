# Wisp — les en-têtes de recette (`entetes`) partent aussi avec un POST (M3) — 18/12/2026, core, cycle `t_a5aa27bb`

Suite de la mesure de `t_604c43fe` (`docs/essais/viagogo-m3-cookies-2026-12-18.md` § 1.5) : sur l'API Viagogo
`POST ?method=GetPerformerSeoTableRows`, la réponse change de langue selon `accept-language` (`23/02/2027` et
« Méxique » avec `fr-FR`, `02/23/2027` et « Mexico » avec le défaut de `curl_cffi`), et la mesure disait :
« `lire(..., entetes=...)` n'envoie pas d'en-tête pour un POST ». La recette écrite à la main
`exemples/viagogo-api-post.yaml` porte `post: {}` ; un type de page qui lui ajouterait `entetes:` (la langue, un jeton
relevé) ne les envoyait pas : le POST partait sans eux.

## 0. Protocole écrit avant la mesure

Critère : une recette à `post` (avec ou sans corps) et `entetes` (fixe `x-langue: fr-FR` et relevé `x-jeton:
{script: appData, cle: jeton, page: liste}`) fait arriver **les deux en-têtes** au faux site local, sur les trois
chemins qui rappellent le POST : `http`/`empreinte`, `http`/`nu` et `auto` (cran `rapide`). Le faux site ne rend le
JSON (`hits`) qu'avec ces deux en-têtes ; sans eux, `hits` vide et aucune ligne. Le POST sans corps (`post: {}`) garde
son corps vide (aucun octet) ; un corps écrit reste le JSON écrit. Un POST n'envoie jamais d'en-tête que la recette
n'écrit pas : sans `entetes`, aucun `x-langue` ni `x-jeton`.

Faux site local (127.0.0.1, aucun réseau, aucun Chrome) : `ecosysteme-hermes/cache/entetes-post-2026-12-18/mesure.py`,
`/robots.txt` permis, `/liste` porte `<script id="appData">` avec le jeton, `/api/recherche` répond au POST.

## 1. Mesuré avant (`HEAD` `88ae0e5`)

| moteur / transport | code | POST | `x-langue` | `x-jeton` | lignes lues |
|---|---|---|---|---|---|
| `http` / `empreinte` | 0 | 1 | **absent** | **absent** | **0** |
| `http` / `nu` | 0 | 1 | **absent** | **absent** | **0** |
| `auto` / `empreinte` | 0 | 1 | **absent** | **absent** | **0** |

**3 essais sur 3 sans aucun en-tête de recette** (`avant.json`) ; le POST 200 du faux site a `hits` vide : aucune
citation lue (`1 échec de lecture : statut 200, décision anormale`, `echecs.jsonl`). Le corps du POST est vide (deux
octets d'en-tête `content-type`/`content-length` de libcurl seulement).

## 2. Changement isolé

- `src/wisp/parcours/bilan.py` (`_Bilan._lire_une`) : sur la branche `corps_post is not None`, les en-têtes de recette
  (`entetes`) sont passés au moteur s'ils existent et que le moteur les sait (`accepte_entetes`) :
  `moteur.lire(adresse, corps_post=corps_post, entetes=entetes)`. Le conditionnel (`If-None-Match`) n'est pas envoyé
  avec un POST.
- `src/wisp/rapide.py` : `_lire_nu` (client `httpx`) et `_lire_empreinte` (session `curl_cffi`) envoient
  `headers=dict(conditionnel)` (les en-têtes reçus de `lire`, `entetes` et conditionnel mêlés) sur les branches POST
  aussi — POST sans corps (`corps_post == ""`), POST JSON et GET. `_lire_empreinte` a un `plus` commun (proxy +
  en-têtes) pour les trois branches.
- `src/wisp/escalade.py` : `lire(..., corps_post=…)` transmet `entetes` à `_lire_post(adresse, corps_post, entetes)`,
  qui les donne au cran `rapide` s'il a `accepte_entetes`. Le cran navigateur n'est pas concerné (un POST ne monte
  jamais à un navigateur).
- Un moteur qui ne porte pas `accepte_entetes` (les faux moteurs des tests) garde l'appel d'avant, sans `entetes`.
- **La commande ne change pas** : le plan M3 (`plan.py`) n'écrit toujours pas d'en-tête relevé pour un appel POST (son
  corps relevé suffit), et les recettes écrites par la commande ne portent donc pas plus d'`entetes` sur un POST
  qu'avant (`docs/recettes.md`, « Appels fetch et XHR »). Seul un type écrit **à la main** avec `post` et `entetes`
  envoie ses en-têtes.

## 3. Mesuré après

| moteur / transport | code | POST | `x-langue` | `x-jeton` | lignes lues |
|---|---|---|---|---|---|
| `http` / `empreinte` | 0 | 1 | **fr-FR** | **présent** | **1** |
| `http` / `nu` | 0 | 1 | **fr-FR** | **présent** | **1** |
| `auto` / `empreinte` | 0 | 1 | **fr-FR** | **présent** | **1** |

**0 essai sans les en-têtes sur 3** (`apres.json`) : la citation `titre 1` est lue (1 enregistrement), le POST reste
sans corps. Rien n'est deviné : le jeton relevé vient de la page de départ `/liste`, relu à chaque passe.

## 4. Tests

- `tests/test_entetes_post.py` (neuf, 5 tests : `http`/`empreinte`, `http`/`nu`, `auto`/`empreinte` pour le POST sans
  corps ; un POST à corps JSON avec les en-têtes et le corps tels quels ; une recette sans `entetes` n'envoie aucun
  en-tête) **5 verts** (6,4 s) ; sur `HEAD` (les trois fichiers de `src/` remis à `git show HEAD:…`, puis rétablis) :
  **4 échouent, 1 passe** (le test sans `entetes`, qui vérifie l'absence d'en-tête).
- Sélection (en-têtes, POST JSON, fabrique POST, pages gardées, cache, transport nu, options de connexion, Crawl-delay,
  escalade, cookies auto, profil API, pages lues, lecture en avance) : **158 verts** (30,8 s, `-n 4`).
- **Cinq mutations**, une à la fois, fichier rétabli et SHA-256 identique après chacune : `bilan` sans `entetes` au
  POST → 4 échecs ; `rapide` nu sans en-tête → 1 ; `rapide` empreinte sans en-tête → 3 ; `escalade._lire_post` sans
  `entetes` → 1 ; `escalade.lire` sans transmission → 1.
- `uv run ruff check src tests`, `ruff format --check src tests` (498 fichiers), `uv run pyright` : 0 erreur.
- Suite complète `-n 12` (temporaires sur le SSD) : **3 992 passés, 0 échec** (14 min 46, code 0).

## 5. Limites

- Un moteur qui ne porte pas `accepte_entetes` ne reçoit pas les en-têtes : c'est voulu (aucun moteur tiers n'est
  changé).
- `pages_gardees.Rejeu.trouver` retrouve un POST par son adresse et l'empreinte de son corps : deux lectures d'un
  même POST avec des `entetes` différents ne se distinguent pas au rejeu (la mémoire des pages, elle, les distingue :
  `CachePages.cle(..., en_tetes=)`).
- La recette `exemples/viagogo-api-post.yaml` n'ajoute pas d'`entetes` : la langue de la réponse (française ou
  américaine) est dans la décision humaine `t_ff0c05fa`, pas tranchée ici.

## 6. Fichiers

- `src/wisp/parcours/bilan.py`, `src/wisp/rapide.py`, `src/wisp/escalade.py`, `tests/test_entetes_post.py` (neuf),
  `docs/recettes.md`, `docs/essais/entetes-post-2026-12-18.md`, `notes/ia/journal.md`.
- Hors dépôt (SSD, non versionné) : `ecosysteme-hermes/cache/entetes-post-2026-12-18/` — `mesure.py`, `avant.json`,
  `apres.json`, `mutations.py`, `debug-avant/`.
