# Un site local lit sans geste de visiteur : la borne du test des 15 pages / 3 Chrome

Décision du 2026-12-16 (Mac mini, Chrome 158, Patchright), par l'agent `core`, carte `t_ce2651ab`, suite de
`t_876a0710` (`docs/essais/fermeture-moteur-2026-12-14.md`). Le test des 15 pages / 3 Chrome prenait **68,2 s**,
**68,6 s** et **101,8 s** (14/12) puis **75,4 s** (16/12) pour une borne de **60 s**, sans aucune fermeture de 30 s :
tout le temps était l'**interaction du moteur** sur un faux site local (`_interaction_post_chargement` 7,2 s,
`_interaction_post_clic_navigation` 2,8 s, jusqu'à 15,6 s sous 3 Chrome). Trois questions restaient posées : l'interaction
sur un site local, le nombre de lectures du plan, et la borne du test.

## La décision

1. **Un site local n'a personne pour le défendre : le moteur n'y joue aucun geste de visiteur.** `Parcours._preparer`
   règle le moteur sans geste (`regler_sans_geste(True)` → `DriverWisp.lecture_sans_geste`) quand tous les hôtes de la
   recette sont locaux (`_est_local` : `127.0.0.1`, `localhost`, `::1`, `*.localhost`, `*.test`), comme `verifier_tls`
   est déjà faux et le rythme `libre` par défaut pour un hôte local. Le moteur garde son attente du **calme du réseau**
   (`_attendre_le_calme` : 600 ms de silence, appels de la page arrivés) mais ne bouge plus la souris, ne défile pas, ne
   fait plus de pauses humaines. Le **vrai Chrome reste** : il lit les pages, garde ses cookies, renouvelle une identité
   bannie, et l'essai fonctionne comme avant. Sur un hôte qui n'est pas local, l'interaction reste **entière** (aucun
   réglage). `MoteurAuto.regler_sans_geste` transmet le réglage à ses crans (le cran `navigateur` d'un moteur `auto`
   local le reçoit aussi). Les bancs qui retiraient déjà les gestes d'un faux site local par
   `options_navigateur → interaction_post_page: False` (`scripts/mesure_memoire.py`, `scripts/mesure_decision.py`,
   `scripts/mesure_memoire_defaillante.py`, `tests/test_memoire_couverture_banc.py`) ne changent pas : ils gardent
   leur propre réglage.
2. **Le nombre de lectures : le plan de lecture ne change pas.** `lecture.PlanDeLecture` (`p_retour` 0,2, `p_revoir`
   0,08) fait relire les listes : c'est voulu en production (un visiteur revient à la liste, revoit une fiche), et
   c'est ce qui coûte le plus sur un vrai site (2,8 à 15,6 s par lecture). Sur un site local, ces relectures ne coûtent
   plus que 0,74 à 0,89 s chacune (l'attente du calme du réseau). Mesuré : **28 lectures pour 15 adresses distinctes
   (13 relues)** — le test règle pourtant `p_retour=0` et `p_revoir=0` : les 13 relues sont les entrées par la liste
   de chaque visite qui reprend la passe et le retour obligatoire après la première fiche (`PlanDeLecture.action`,
   `_entree_par_la_liste`) — et **15,6 s / 27 lectures (12 relues)** sur l'autre passe de la sonde.
3. **La borne du test passe de 60 s à 30 s, expliquée par la mesure.** Après le changement, le test prend
   **11,7 à 18,8 s** (6 passes, médiane 15,0 s). Gardée à 60 s, la borne ne dirait plus une attente ou une fermeture
   de 30 s (11,7 + 30 = 41,7 s < 60) : c'est le sens même du test (« ne dorment pas 30 secondes »). À 30 s, elle
   laisse **1,6 fois** la passe la plus lente et une seule attente de 30 s la dépasse (42 à 49 s). Aucune autre
   assertion n'est changée (`code == 0`, `pages.faites == 15`, `enregistrements == {"annonces": 12}`), et le test
   garde son réglage : `LECTURE_PARTAGEE` à durées nulles, sans retour ni relecture aléatoires.

## Ce qui a été mesuré, avant et après

Le même poste, la même copie (worktree `t_ce2651ab`), le même jour. **Avant** : le code sans le changement ; **après** :
`regler_sans_geste(True)` sur un hôte local, rien d'autre.

### Le test (pytest, processus, vrai Chrome)

| Passe | Durée | Borne | Ce que le journal du moteur dit |
| --- | --- | --- | --- |
| 14/12 (carte `t_876a0710`, 3 passes) | 68,2 s / 68,6 s / 101,8 s | 60 s | 20 à 27 lectures à 3,5–14,3 s, tout en interaction |
| 16/12 **avant** (1 passe) | **75,4 s** | 60 s | non relu ce jour-là (sonde ci-dessous) |
| 16/12 **après** (6 passes) | **11,7 / 14,9 / 17,7 / 15,0 / 14,3 / 18,8 s** | 30 s | 26 à 28 lectures à 0,74–0,89 s (calme du réseau) |

### La sonde (`scripts/sonde_renouvellement.py`, identités en fils, journal `wisp.moteur` en `debug`)

| Mesure (une passe) | Avant | Après |
| --- | --- | --- |
| durée de la passe | **88,1 s** | **15,6 s** (autre passe : 18,4 s) |
| lectures (adresses distinctes) | 26 (15) → 11 relues | 27 (15) → 12 relues ; 28 (15) → 13 relues |
| total des lectures | 199,0 s | 20,5 s (21,8 s sur l'autre passe) |
| dont `interaction` | **197,8 s** | **19,4 s** (20,3 s) |
| dont `goto`, `defis`, `statut` | 0,64 s, 0,52 s, 0 s | 0,49 s, 0,56 s, 0 s |
| par lecture (min / médiane / max) | 2,9 s / 7,6 s / 15,6 s | 0,74 s / 0,77 s / 0,89 s |
| sessions (`contexte`, `lancement`, `simulateurs`) | 6 : 6,8 s (5,1 / 1,07 / 0,67 s) | 8 : 12,8 s (9,6 / 2,07 / 1,14 s) |
| fermetures (`fermeture_contexte`, `fermeture_pilote`) | 12 : 2,9 s (2,85 s / 49 ms) | 16 : 1,6 s (1,51 s / 50 ms) |

Ce que la mesure dit :

- l'étape `interaction` passe de **197,8 s** (26 lectures, 3,5 à 15,6 s chacune, `_interaction_post_chargement` ou
  `_interaction_post_clic_navigation` — la durée du plan est nulle dans ce test) à **0,74–0,89 s** : le seul reste est
  l'attente du calme du réseau (`CALME_RESEAU_MS` 600 ms, `_attendre_le_calme`), aucun geste ;
- les lectures restent **26 à 28 pour 15 pages** (le plan n'a pas changé) : elles ne pèsent plus que 3 à 7 s par
  identité, contre 65 s avant ; la passe entière tient dans 12 à 19 s ;
- les fermetures ne sont pas la cause (1,6 à 2,9 s, `fermeture_contexte` 1,5–2,9 s, `fermeture_pilote` 50 ms) ;
- les visites à vide de la file (`attente`, 0 page) se comptent : 27 visites pour 15 pages dans la sonde après, la
  file de la passe partagée n'ayant qu'une page de départ au début ; l'attente progressive (0,5 s à 5 s) les fait
  tenir en quelques secondes, et reste ce que le test garde sous sa borne (une attente de 30 s le dépasserait).

## Fichiers

- `src/wisp/parcours/boucle.py` : `Parcours._preparer` règle le moteur sans geste sur un hôte local
  (`regler_sans_geste(True)` quand `all(_est_local(h) for h in recette.hotes)`).
- `src/wisp/escalade.py` : `MoteurAuto.regler_sans_geste`, transmis aux crans ouverts et à ceux ouverts après.
- `src/wisp/parcours/_base.py` : `regler_sans_geste` dit dans le contrat `Moteur` (facultatif).
- `tests/test_renouvellement_navigateur.py` : borne 60 s → 30 s, docstring avec la mesure (le reste du test inchangé).
- `tests/test_interaction_locale.py` (neuf, 7 tests) : hôte local (`exemple.test`, `localhost`, `x.localhost`,
  `127.0.0.1`) → moteur réglé sans geste ; hôte qui n'est pas local (`exemple.org`) → aucun réglage ; moteur sans
  `regler_sans_geste` (client HTTP) → rien ne change ; `MoteurAuto` transmet au cran déjà ouvert et au cran monté.
- `scripts/sonde_renouvellement.py` (neuf) : rejoue le test en fils avec le journal `wisp.moteur` en `debug`, imprime
  la durée, les adresses lues et relues, et les étapes (lectures, sessions, ouvertures, fermetures).

## Tests

- `tests/test_interaction_locale.py`, `tests/test_flanerie_reduite.py`, `tests/test_escalade.py`,
  `tests/test_renouvellement.py`, `tests/test_course_file_partagee.py`, `tests/test_profil_sans_geste.py` : **94 passés**.
- `tests/test_entetes_fetch.py`, `tests/test_lots_htmx.py`, `tests/test_chargement_chrome.py`,
  `tests/test_renouvellement_navigateur.py` (vrai Chrome, faux site local) : **17 passés**.
- `uv run ruff check src tests scripts/sonde_renouvellement.py`, `uv run ruff format --check src tests
  scripts/sonde_renouvellement.py` et `uv run pyright` : propres.
- Suite complète `-n 12` : **3 822 passés, 5 échoués** — `test_memoire_couverture_banc` échoue aussi sans le
  changement (préexistant sur `HEAD`, même 403 sur `/rc/zone/1` en `auto`) ; `test_furtivite_injection_locale`
  (flaky connu, profil en-US) ; `test_api_etapes`, `test_blocage` (1,30 s pour 1 s) et `test_fiches_par_chrome_cli` :
  budgets de temps sous la charge, **tous les trois verts seuls**.

## Rejouer

```
.venv/bin/python scripts/sonde_renouvellement.py            # une passe (identités en fils, journal lu)
.venv/bin/python scripts/sonde_renouvellement.py --passes 3
PYTEST_DEBUG_TEMPROOT="/Volumes/ssd 1 to /caches/tmp-tests" uv run python -m pytest \
    tests/test_renouvellement_navigateur.py::test_quinze_pages_avec_trois_chrome_ne_dorment_pas_30_secondes -q -s
```

## Ce qui n'est pas fait

- Aucun geste n'est retiré sur un hôte qui n'est pas local : la production garde son interaction entière.
- Le plan de lecture n'est pas changé (relectures de listes et de fiches) : il reste ce que la production veut.
- Aucun autre test de temps n'est retouché ; la suite complète reste à lancer par la coordination.
- `AGENTS.md` n'a pas pu être mis à jour (fichier protégé : l'écriture a été refusée) : la ligne de cette décision
  y manque.
- `test_memoire_couverture_banc.py::test_les_episodes_reels_du_banc_sont_deterministes_et_laissent_des_actions_non_estimables`
  échoue sur `HEAD` sans ce changement (même 403 sur `/rc/zone/1` avec le moteur `auto`) : préexistant, hors de
  cette carte.
