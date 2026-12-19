# Wisp — la réparation (étape 6) d'une recette M3 avec `entetes` rejoue le POST avec ses en-têtes — 19/12/2026, core, carte `t_23c4e597`

Suite de `t_606d6a39` (rapport `docs/essais/entetes-post-plan-2026-12-18.md`) : la commande écrit maintenant
`entetes` à côté de `post` (M3) et la récolte les envoie (`parcours/http.py`), mais `reparation._echantillon`
rejouait le POST nu (`post(adresse, json.dumps(corps_post))` ou `post(adresse, "")`), sans les en-têtes de la
recette (`page.get("entetes")`, fixes ou `ReleveEntete`). Une recette M3 avec `entetes` dont la page change
(réparation) ne se relisait donc plus : le POST partait nu, le site rendait la page HTML, la réparation échouait.

## 0. Protocole écrit avant la mesure

Critère : un faux site local (127.0.0.1, aucun réseau), dérivé de `tests/test_entetes_post_plan.py` :
`/` porte le jeton dans `<script id="appData">` ; `/api/recherche` en POST ne rend le JSON `hits` qu'avec
`accept-language: fr-FR` ET `x-jeton` (le jeton attendu), sinon la page HTML. La recette M3 écrite a
`post: {}` (POST sans corps) et `entetes` : `accept-language: fr-FR`, `x-jeton: {adresse: <page>, script:
appData, cle: jeton}`. Deux cas de casse de la page : (a) une clé JSON changée (`titre` → `intitule`), (b) la
liste d'objets déplacée (`hits` → `resultats`). La réparation doit : rejouer le POST seul d'abord ; s'il ne rend
pas le JSON, relever chaque en-tête de recette sur sa page de départ (une lecture par page, `adresse` de la
recette sinon premier départ de son type, sinon premier départ), puis renvoyer le même corps avec eux ; un jeton
introuvable dans la page arrête la réparation et le dit (nom, source, jamais sa valeur) ; sans `post_entetes`,
aucun en-tête n'est rejoué ni inventé. La boucle (`boucle._reparer`) passe `post_entetes=acces.post_entetes`.

Aucun seuil changé, aucune valeur devinée (le jeton n'est jamais écrit dans la recette ni dans un message),
aucun ordre de méthodes changé.

## 1. Mesuré avant (`HEAD` `5fae993`, même test, aucun code changé)

`tests/test_reparation_entetes.py` (7 tests neufs) : **7 échecs** (`TypeError: reparer() got an unexpected
keyword argument 'post_entetes'` pour les réparations directes et la boucle ; le POST nu ne rend pas le JSON).

## 2. Changement isolé (un seul ensemble, fichiers touchés)

- `src/wisp/reparation.py` :
  - `_depart_d_un_entete(releve, brute)` : l'adresse de la page où relever un en-tête — `releve.adresse`,
    sinon le premier départ du type `releve.page`, sinon le premier départ ; `_Illisible` si aucun départ ne
    correspond (la raison est dite).
  - `_entetes_du_post(page, brute, lire, compte)` : les en-têtes de recette prêts à partir — une valeur fixe
    telle quelle, un `ReleveEntete` relu par `entetes.relever` sur sa page de départ (lue une fois par adresse,
    `_lire_ou_dire` : `compte[0] += 1`, statut 2xx sinon `_Illisible`) ; valeur introuvable ou invalide →
    `_Illisible` avec le nom de l'en-tête, la page, `source_de(releve)` et « la page a changé, ou la source est
    à refaire » — jamais la valeur.
  - `_echantillon(..., post_entetes=)` : un départ en POST joue `post(adresse, corps)` d'abord ; si la réponse
    n'a pas de JSON (`_json_de(reponse) is None`) et que `page.get("reponse") == "json"` et que la recette porte
    `entetes`, `post_entetes` est exigé (sinon `_Illisible` « … ne répond plus en JSON, et les en-têtes de la
    recette ne peuvent pas être rejoués avec le POST (accès sans post_entetes) »), les en-têtes sont relevés
    (`_entetes_du_post`) et le même corps est renvoyé par `post_entetes(adresse, corps_texte, entetes)`.
    `post: {}` reste le POST sans corps (`""`) ; sans `entetes`, le POST seul part, aucune page de départ lue.
  - `reparer(..., post_entetes=)` : transmis à `_echantillon`.
- `src/wisp/boucle.py` : `reparation.reparer(..., post_entetes=acces.post_entetes)` (`_reprendre`).

Aucune valeur de jeton dans la recette réparée ni dans les messages ; aucune valeur devinée ; aucun seuil
changé.

## 3. Mesuré après (même test, faux site local, aucun réseau)

`tests/test_reparation_entetes.py` : **7 verts** (3,93 s). Ce qu'ils gardent :
1. `titre` → `intitule` : la réparation relève les en-têtes et rejoue le POST avec eux — POSTs reçus :
   `x-jeton` `[None, JETON]`, `accept-language` `fr-FR` sur le second, corps `b""` (`post: {}`) aux deux ; une
   seule lecture de `/` pour le jeton ; `titre` relocalisé en `intitule` ; le jeton n'est pas dans `r.texte` ni
   dans `r.lignes()` ; les 8 lignes relues portent les titres et prix justes.
2. `hits` → `resultats` : la liste JSON est retrouvée par la forme (`autres` : « liste JSON … →
   `resultats[*]` »), le POST est rejoué avec les en-têtes, 8 lignes justes.
3. Jeton absent de la page (`PAGE_SANS_JETON`) : `Irreparable` dit « en-tête « x-jeton » : introuvable sur la
   page de départ … (clé « jeton » du script « appData ») ; la page a changé, ou la source est à refaire », sans
   la valeur du jeton ; un seul POST (sans en-tête).
4. Jeton encore dans la page mais sous un autre script (`id="donnees"`) : même refus, la source `appData` est
   dite, **jamais la valeur du jeton** (le message ne recopie pas le HTML).
5. `post_entetes` absent de l'accès : `Irreparable` « … ne répond plus en JSON, et les en-têtes de la recette ne
   peuvent pas être rejoués avec le POST (accès sans post_entetes) », 1 seul POST, aucun en-tête inventé.
6. Recette M3 sans `entetes` : le POST seul part, aucune page de départ lue, `Irreparable` « ne répond plus en
   JSON ».
7. Boucle (`boucle._reprendre`) : `post_entetes` passe à la réparation, la recette est réparée et écrite
   (`recette.v1.yaml`, `recette.yaml` avec `intitule`, `reparations.json` version 2, changement `titre`), la
   récolte factice relit 8 lignes ; POSTs `x-jeton` `[None, JETON]`.

## 4. Tests, lint, types

- `tests/test_reparation_entetes.py` (neuf, 7 tests) : 7 verts ; sur `HEAD` (avant) : 7 échecs.
- Sélection (réparation avec en-têtes, en-têtes POST, recette, fetch, réparation, réparation banc, réparation
  fiches JSON, réparation CLI, fabrique POST, boucle banc, sélecteur haché) : **103 verts** (46,27 s, `-n 4`).
- `uv run ruff check src tests` : 0 erreur ; `uv run ruff format --check src tests` : 504 fichiers déjà
  formatés ; `uv run pyright` : 0 erreur, 0 avertissement.
- Suite complète `uv run python -m pytest -q -n 12` (temporaires sur le SSD, 17 min 13) : **4 034 passés,
  0 échec**.

## 5. Mutations (une à la fois, SHA-256 identiques après rétablissement)

7 mutations, chacune fait échouer le test neuf qui la garde :

| mutation | échecs |
|---|---|
| `_echantillon` : ne rejoue plus le POST avec les en-têtes (`if False`) | 6 |
| `_echantillon` : `post_entetes(adresse, corps, {})` (en-têtes vides) | 3 |
| `boucle._reprendre` : ne passe plus `post_entetes=acces.post_entetes` | 1 (la boucle) |
| `_entetes_du_post` : relevé introuvable → valeur vide au lieu d'arrêter | 2 |
| `reparer` : ne transmet plus `post_entetes` à `_echantillon` | 5 |
| `_entetes_du_post` : message d'erreur recopie la page (le jeton y est) | 1 |
| `_depart_d_un_entete` : `releve.adresse` ignorée (repli sur le départ) | 5 |

SHA-256 de `src/wisp/reparation.py` (`ef26bb80049f9c2b…`) et `src/wisp/boucle.py`
(`30284653557ad4d1…`) identiques après rétablissement.

## 6. Docs

- `docs/reparation.md` (§ « Le déroulé de `--reparer` » : le POST M3 et ses en-têtes) ; `docs/recettes.md`
  (§ « En-têtes de recette » : la réparation) ; `notes/ia/journal.md` ; `PROGRESSION.md` de l'écosystème.
- Aucun `git push`.

## Fichiers

- `src/wisp/reparation.py`, `src/wisp/boucle.py` ; `tests/test_reparation_entetes.py`.
- `docs/reparation.md`, `docs/recettes.md`, `docs/essais/reparation-entetes-2026-12-19.md`,
  `notes/ia/journal.md`.
