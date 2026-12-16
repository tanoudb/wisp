# Budgets de temps de la suite sous `-n auto` — 16/12/2026

Carte `t_f5b16c0c` (suite de `t_06f8a631`, découpage de `parcours.py` en paquet) : les budgets de temps tombent
quand la machine est chargée, avant comme après le découpage. **Aucun seuil n'est changé.**

## Avant (baseline)

Worktree `t_f5b16c0c` sur `503c239` (= `hermes-dev`), `uv run python -m pytest -q -n auto` (18 ouvriers, `uptime`
5,6 au départ) : **3 781 passés, 16 échoués** en **10 min 57**.

- 14 budgets de temps : `test_api_etapes` 1 (goto 146 ms pour un seuil de journal à 5 ms), `test_blocage` 5
  (1,24 / 1,32 / 1,55 / 1,96 / 2,86 s pour 1 s), `test_json_inventaire` 2 (0,317 et 0,414 s pour 0,2 s),
  `test_memoire_producteur` 1 (0,00236 s pour 0,002 s), `test_api_lot_reel` 1 (6,9 s pour 2,5 s),
  `test_ia_bandit` 1 (p99 5,29 ms pour 5 ms), `test_renouvellement_navigateur` 1 (96,5 s pour 60 s),
  `test_ia_criteres` 2 (C7, p99 de décision < 5 ms, mesuré dans `evaluer`).
- 2 courses sans budget : `test_memoire_ressources` (le 403 de `/rc/zone/1` arrive après la lecture des compteurs :
  `ressources_refusees` = 0 au lieu de 1) et `test_blocage_etude_reelle` (`page.content` pendant la navigation
  du défi redirigé).

Seuls les tests de temps sont verts seuls : `test_decision_sous_5_ms` p99 = 0,608 ms, `test_blocage` hostile 13/13
en 19,8 s, `test_json_inventaire` 2/2 en < 0,2 s.

## Changement : `@pytest.mark.budget` (marqueur) et le verrou exclusif

- `tests/budget_exclusif.py` : un test marqué `budget` prend le **verrou exclusif** (`flock`), un test ordinaire le
  **verrou partagé** pour toute sa durée. Sous `-n`, le test à budget attend la fin des tests en cours puis aucun autre
  test ne démarre avant lui : il passe **seul, un par un**. Sans `-n`, rien n'est pris (`PYTEST_XDIST_WORKER`).
  Le verrou est un fichier par racine (copie de travail), sur le SSD (`PYTEST_DEBUG_TEMPROOT`).
- `tests/conftest.py` : `pytest_runtest_setup` prend le verrou, `pytest_runtest_teardown` le relâche.
- `pyproject.toml` : marqueur `budget` déclaré.
- 54 tests marqués dans 25 fichiers (budgets de temps réels : 2 ms à 60 s, journal à 5 ms, C7 dans `evaluer`,
  RSS de la bombe). `tests/test_budget_exclusif.py` (4 tests) garde le verrou : deux ordinaires passent ensemble,
  un budget attend leur fin, deux budgets ne se rejoignent pas.

## Après (même poste, même commande)

`uv run python -m pytest -q -n auto` : **3 798 passés, 3 échoués** en **16 min 44**.

- `test_renouvellement_navigateur` 81,4 s pour 60 s — **seul** (le verrou a attendu la fin des autres tests) :
  95,7 s mesuré juste après sous la charge de la suite `-n 12` de `t_7469a82a`, et `sleep(20 ms)` en mesure 85 ms
  (médiane), `sleep(200 ms)` 248 ms ; la machine échange alors 7,5 Go sur 9,2. La borne de 60 s est déjà la
  décision de `t_ce2651ab` (l'interaction du moteur, 20 à 27 lectures).
- `test_api_etapes` : `goto` 87 ms (`retard` 20 ms) et `défi` 8 ms pour un seuil de journal à 5 ms ; tombé seul
  aussi au même moment, vert seul juste après (même délai de `sleep`).
- `test_furtivite_injection_locale::test_les_scripts_changent_le_monde_principal` : le profil tiré est en-US
  (`en-US,en;q=0.9` → 2 langues) — `isole["langues"]` (2) n'est plus plus long que `principal["langues"]` (2) ;
  3 entrées de `LOCALES` sur 7 sont en-US (à suivre).

Vérifié que le verrou fait ce qu'il dit (petite suite à 18 ouvriers qui brûlent 0,5 s de processeur chacune) :
`test_budget` a attendu 0,501 s la libération des autres (t = 5548,262 → 5548,763), puis a tenu le verrou seul
0,049 s. `test_memoire_ressources` et `test_blocage_etude_reelle` sont passés dans la passe avec verrou.

**Ce que ça dit** : le verrou retire la charge des autres ouvriers de la suite ; il ne retire pas la charge du poste
(autre carte, `mediaanalysisd`, échange). `-n auto` redevient vert sur un poste au repos ; sur ce poste chargé, deux
budgets très serrés (60 s de Chrome, journal à 5 ms) restent sensibles à la machine elle-même.
