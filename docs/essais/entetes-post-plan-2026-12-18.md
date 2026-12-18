# Wisp — le plan M3 (API en POST) écrit et rejoue les en-têtes du script (`entetes`) — 18/12/2026, core, carte `t_606d6a39`

Suite de `t_d070567f` (rapport `docs/essais/entetes-post-2026-12-18.md`, § « Reste ») : sur Viagogo, l'API
`POST ?method=GetPerformerSeoTableRows` rend `23/02/2027` avec `accept-language: fr-FR` et `02/23/2027` sans lui ; la
récolte envoyait les en-têtes de recette d'un POST (M3), mais **la commande n'en écrivait pas pour un POST** : le
plan M3 ne portait pas les en-têtes que le script de la page ajoute à son appel (`entetes_requete` du profil), l'essai
et la fabrique ne les essayaient pas, et la recette écrite n'avait jamais `entetes` à côté de `post`.

## 0. Protocole écrit avant la mesure

Critère : un faux site local (127.0.0.1, aucun réseau) dont la page `/` porte un jeton dans
`<script id="appData">` et dont l'API `/api/recherche` en POST ne rend le JSON (`hits`, 12 avis) **que** si
`accept-language: fr-FR` et `x-jeton` (le jeton relevé) arrivent ; sans eux, elle rend une page HTML (pas de JSON).
La commande doit : (1) porter `entetes` sur `Etape` M3 du plan (`dresser_plan`), (2) l'essai le rejoue
(`post_entetes`) quand le POST seul ne rend pas le JSON — le POST d'abord sans en-tête, puis avec, jamais d'en-tête
inventé, (3) la fabrique prouve les en-têtes (avec tous et le `referer`, retrait de ceux dont l'API se passe, origine de
chaque valeur dans la page de départ), écrit `entetes` dans la recette (fixe telle quelle, jeton par sa source et son
`adresse`, jamais sa valeur), (4) la récolte de la recette écrite relève le jeton sur la page de départ et l'envoie avec
le POST (lignes lues). Une valeur nécessaire introuvable dans la page : refus (`Infabricable`), la raison est dite. Un
accès sans `post_entetes` : le POST seul, sans en-tête.

## 1. Mesuré avant (`HEAD` `7f9e617`, même test, aucun code changé)

`tests/test_entetes_post_plan.py` (11 tests, neufs) : **10 échecs, 1 vert** (le seul vert :
`test_sans_entetes_releves_le_plan_m3_n_en_porte_aucun`, où le plan n'a rien à porter) — `Acces(... post_entetes=…)` est
refusé (`TypeError: unexpected keyword argument 'post_entetes'`), `Etape` M3 ne porte pas `entetes`, la recette M3
écrite part sans aucun en-tête.

## 2. Changement isolé (un seul ensemble, fichiers touchés)

- `src/wisp/plan.py` :
  - `Acces.post_entetes` (`(adresse, corps, en-têtes) → réponse`) ; `sous_garde` le garde aussi par robots.txt
    (les `Acces(...)` de `sous_garde` passent en arguments nommés).
  - `_Mesure.post_avec_entetes(adresse, corps, entetes)` (mémo permuté par les **noms** des en-têtes :
    `"post-entetes"`, `corps + noms`, une seule requête par couple) et `peut_envoyer_des_entetes_en_post`.
  - `_api` (essai) : `if valeur is None and etape.entetes:` → pour M3, `mesure.post_avec_entetes(...)` si
    `peut_envoyer_des_entetes_en_post()` ; pour M1/M2, `mesure.avec_entetes(...)` comme avant (inchangé).
  - `dresser_plan` : l'étape M3 porte `entetes=r.entetes_requete` (le `EntetesVus` du profil, valeurs masquées).
- `src/wisp/fabrique.py` :
  - `_entetes_de_l_api_post` : page de départ lue (2xx sinon la raison est dite), puis `prouver_les_entetes` avec
    `lire_avec(adresse, entetes) = post_entetes(adresse, corps, entetes)` et `bon = le JSON lisible` — le même
    prouveur que htmx et M1/M2 (avec tous + `referer`, retrait un à un, `origine_de`).
  - `_api_post(..., post_entetes=, lire=, page_depart=)` : si le POST seul ne rend pas le JSON et que `etape.entetes`
    existe, prouve les en-têtes ; rebranche le `post` local sur les valeurs prouvées (la vérification de la suite
    paginée envoie alors les mêmes en-têtes) ; retente le POST ; écrit `entetes` dans la recette (valeur fixe telle
    quelle, `ReleveEntete` avec `adresse: page_depart`). L'échec dit ses raisons dans le message (`Infabricable`).
  - `fabriquer(..., post_entetes=)` et l'appel `_api_post`.
- `src/wisp/lots_htmx.py` : `prouver_les_entetes(..., dit=)` — la liste reçoit ce qui a été essayé même quand la
  preuve rend `None` (la raison d'un jeton introuvable n'est plus perdue ; `_entetes_de_l_api` en profite aussi).
- `src/wisp/boucle.py` : `fabriquer(..., post_entetes=acces.post_entetes)` (`_produire`).
- `src/wisp/cli/demande.py` et `src/wisp/cli/profiler.py` : `Acces(post_entetes=lambda url, corps, entetes:
  http.lire(url, corps_post=…, entetes=entetes))`.

Aucun seuil changé (`docs/essais/seuils-plan-2026-12-04.json`, `seuils-qualite-2026-12-04.json`), aucune valeur
devinée, aucun ordre de méthodes changé (M4 → M1/M2 → M3 → …), aucun nouvel appel hors de l'essai d'une méthode.

## 3. Mesuré après (même test, faux site local, aucun réseau)

`tests/test_entetes_post_plan.py` : **11 verts** (5,60 s). Ce qu'ils gardent :
1. `dresser_plan` porte `EntetesVus` sur l'étape M3 (`en_dict()` = `accept-language`, `x-jeton`), masqué en `repr` ;
   sans `entetes_requete` au profil, `etape.entetes is None` (inchangé).
2. Essai M3 sans en-têtes : aucun POST avec en-tête, méthode non retenue (1 POST, sans en-tête).
3. Essai M3 avec `entetes` (`accept-language: fr-FR`, `x-jeton`) : **1er POST sans en-tête (HTML)**, **2e POST avec
   les deux en-têtes** → M3 retenue, 12 enregistrements, complétude 100 %.
4. Essai M3 avec `entetes` mais `Acces` sans `post_entetes` : **1 seul POST**, sans en-tête, aucun en-tête inventé.
5. Fabrique M3 : la recette porte `accept-language: fr-FR` (fixe) et `x-jeton: ReleveEntete(script=appData,
   cle=jeton, adresse=<page de départ>)` ; **la valeur du jeton n'est pas dans la recette écrite** ; l'avertissement
   nomme `x-jeton`.
6. Fabrique M3 avec un en-tête inutile (`x-inutile`) : retiré (le site s'en passe) → `entetes` = les deux seuls
   nécessaires, `x-inutile` absent de la recette.
7. Fabrique M3 quand le site accepte le jeton mais que la page ne le porte plus : `Infabricable` « l'API … ne répond
   plus en JSON (en-tête « x-jeton » nécessaire, mais sa valeur ne se retrouve pas dans la page de départ) ».
8. Fabrique M3 sans `post_entetes` dans l'accès : `Infabricable` « ne répond plus en JSON », 1 POST sans en-tête.
9. **Récolte de la recette écrite** (`recolte lancer`, `--sans-memoire`) : code 0 ; la récolte lit la page de départ
   pour le jeton, envoie `accept-language: fr-FR` **et** `x-jeton` (le jeton relevé) avec le POST, corps identique ;
   12 lignes lues (`titre`, `prix` justes).
10. `sous_garde(acces, permis)` garde `post_entetes` : robots.txt interdit → `PermissionError` avant toute requête ;
    permis → un appel gardé (pas la même fonction, mais aucun appel sans la garde).

## 4. Tests, lint, types

- `tests/test_entetes_post_plan.py` (neuf, 11 tests) : 11 verts ; sur `HEAD` (avant) : 10 échecs, 1 vert.
- Sélection (en-têtes POST, recette, fetch, plan, plan banc, causes, motifs, fabrique banc, boucle banc, récolte
  POST JSON, lots htmx, documents de décision) : **137 verts** (52,6 s, `-n 4`).
- `uv run ruff check src tests` : 0 erreur ; `uv run ruff format --check src tests` : 502 fichiers déjà formatés ;
  `uv run pyright` : 0 erreur, 0 avertissement.
- Suite complète `uv run python -m pytest -q -n 12` (temporaires sur le SSD, 11 min 13) : **4 018 passés, 1 échec
  de budget de temps sous charge** (`test_renouvellement_navigateur.py::test_quinze_pages_avec_trois_chrome_ne_dorment_pas_30_secondes`,
  chrono de fermeture d'un contexte Chrome au-delà de 3 s sous 12 fils ; vert seul en **11,65 s**).

## 5. Mutations (une à la fois, SHA-256 identiques après rétablissement)

7 mutations, chacune fait échouer le test neuf qui la garde :
| mutation | échecs |
|---|---|
| `dresser_plan` : ne porte plus `entetes=r.entetes_requete` sur M3 | 1 |
| `peut_envoyer_des_entetes_en_post` rend `False` (essai M3 sans en-tête) | 1 (3 passés) |
| `post_avec_entetes` envoie `{}` au lieu des en-têtes | 1 (3 passés) |
| `_api_post` : n'écrit plus `page_ecrite["entetes"]` | 1 (5 passés) |
| `_api_post` : `ReleveEntete` sans `adresse: page_depart` | 1 (5 passés) |
| `sous_garde` : `post_entetes` non gardé par robots.txt | 1 (10 passés) |
| `_entetes_de_l_api_post` : `sans_deja_refuse=False` (un POST nu de plus) | 1 (5 passés) |

## 6. Docs

- `docs/recettes.md` (§ « En-têtes de recette » : le POST M3 et ses en-têtes) ; `notes/ia/journal.md` ;
  `PROGRESSION.md` de l'écosystème.
- Aucun `git push`.

## Fichiers

- `src/wisp/plan.py`, `src/wisp/fabrique.py`, `src/wisp/lots_htmx.py`, `src/wisp/boucle.py`,
  `src/wisp/cli/demande.py`, `src/wisp/cli/profiler.py` ; `tests/test_entetes_post_plan.py`.
- `docs/recettes.md`, `docs/essais/entetes-post-plan-2026-12-18.md`, `notes/ia/journal.md`.
