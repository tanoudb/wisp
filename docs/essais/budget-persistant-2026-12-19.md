# Le budget de volume des sources se garde entre deux passes — `--budget` (19/12/2026, core, carte `t_137ccfab`)

Reste écrit de `docs/conception-multi-source-2026-12-08.md` (§ 5 et § 7 : « le budget persistant dans `parcours` »,
même commande multi-source) et de `docs/objectif-wisp-2026-12-09.md` (J3 : « le budget persistant entre deux passes »).
Avant : le budget de volume (`wisp.sources.BudgetVolume`, requêtes par hôte dans une fenêtre glissante) vivait en
mémoire seulement ; `scripts/recolter_sources.py` en créait un neuf à chaque passe. Une source au seuil pendant une
passe était donc réessayée à la passe suivante (mesuré : `a.test`, plafond 2, marge 0,8 : une requête permise par
passe, jamais retenue).

## Ce qui change (une chose)

- `src/wisp/sources.py` : `BudgetVolume.etat()` (fenêtre, marge, plafonds et les mesures encore dans la fenêtre à
  l'horloge du budget), `BudgetVolume._ajouter(instant, hôte, n, ip)` (une mesure datée, aussi pour une relecture),
  `sauver_budget(chemin, budget)` (JSON ; fichier temporaire à côté puis remplacement, dossier créé ; `BUDGET_VERSION`
  = 1), `charger_budget(chemin, budget) -> int` (les mesures encore dans la fenêtre à l'horloge du budget y sont
  remises ; les plus vieilles écartées ; 0 si le fichier n'existe pas ; `BudgetIllisible`, avec la raison, si JSON
  invalide, mauvaise version ou mauvaise forme — jamais ignoré en silence ; les plafonds, la fenêtre et la marge
  restent ceux du plan ou de la recette d'aujourd'hui ; `_par_hote` et `_par_ip` sont restaurés à part, les mesures
  par adresse ne comptent jamais deux fois).
- `scripts/recolter_sources.py` : `--budget FICHIER.json` (relu au début de la passe, écrit à la fin dans un `finally` ;
  `budget_du_plan(plan)` le construit à l'horloge murale `time.time`, jamais `time.monotonic` qui repart à chaque
  démarrage ; `executer_plan(..., budget=…)` ; un fichier illisible → message sur `stderr` et code 1, aucune source
  essayée ; `--a-blanc` ni ne lit ni n'écrit le budget ; sans l'option, rien ne change).
- Aucun seuil changé, aucune valeur devinée, aucun réseau dans les tests ni dans la sonde.

## Mesure avant / après

Sonde `ecosysteme-hermes/cache/budget-persistant-2026-12-19/sonde.py` (hors dépôt, SSD, non gardée ; aucun réseau : la commande
wisp est un faux fichier Python qui écrit `items.jsonl` et `resume.json` `faites: 1`), sortie
`ecosysteme-hermes/cache/budget-persistant-2026-12-19/resultat.json` :

| Mesure | avant (HEAD) | après |
|---|---|---|
| `recolter_sources.py … --budget f.json` | code **2**, `unrecognized arguments: --budget` | code 0, fichier écrit |
| 1re passe (sans fichier relu) | `a : réussi`, `b : réussi`, retenues `a, b` | idem |
| 2e passe, sans `--budget` | `a : réussi` encore (budget neuf) | — (option seule) |
| 2e passe, avec `--budget` | — | `Budget relu : 2 événement(s) encore dans la fenêtre.` ; `a : code 0 (à son seuil, laissée)` ; `b : réussi` ; retenue `b` |
| contenu du fichier après la 1re passe | — | 2 mesures : `a.test` 1, `b.test` 1 |
| contenu du fichier après la 2e passe | — | 3 mesures : `a.test` 1, `b.test` 2 |
| fichier illisible | — | code **1**, `Budget illisible : … JSON invalide (…)` |

## Tests et vérification

- `tests/test_budget_persistant.py` (neuf, **10 tests**) : reprise des compteurs, mesures hors fenêtre non reprises
  (au bord `instant <= limite`), mesure gardée d'avant la fenêtre, niveau adresse repris à part (sans compter deux
  fois), plafonds d'aujourd'hui, fichier absent, budget illisible (JSON, objet, version, formes des événements),
  sauvegarde atomique (dossier créé, aucun `.tmp` laissé), remplacement de l'état d'avant, `etat()` qui écarte le
  sorti de fenêtre.
- `tests/test_recolter_sources.py` **4 → 8** : budget gardé entre deux passes, sans l'option la 2e passe réessaie
  `a.test` (aucun fichier écrit), `--a-blanc` ne lit ni n'écrit (même illisible), budget illisible arrête avant
  toute source.
- **5 mutations rétablies** (une à la fois, SHA-256 du fichier identique) : plus de reprise des mesures → 4 `failed`,
  plus de filtre de fenêtre → 2, niveau adresse perdu → 1, script qui ignore le budget relu → 1, script qui n'écrit
  pas → 1.
- Sélection multi-source (budget persistant, recolter, sources, multisource, multisource branché, fusionner,
  divergence) : **79 verts** (1,55 s) ; `ruff check`, `ruff format --check` (508 fichiers), `pyright` : 0 erreur.
- Suite complète `-n 12` (temporaires sur le SSD, 14 min 41) : **4 062 passés, 0 échec** (sortie
  `ecosysteme-hermes/cache/budget-persistant-2026-12-19/suite-complete.txt`).

## Limites

- Le budget gardé ne vaut que pour `scripts/recolter_sources.py` (une récolte par source) : la déclaration `sources:`
  dans la recette et le budget par hôte dans `parcours` restent à faire (`docs/conception-multi-source-2026-12-08.md`
  § 7).
- Les plafonds et la fenêtre du fichier écrit ne sont pas relus comme réglages : ceux du plan d'aujourd'hui comptent ;
  une fenêtre raccourcie entre deux passes écarte les mesures plus vieilles qu'elle (mesuré par les tests).
- Le fichier garde les instants de l'horloge murale : un changement d'heure de la machine entre deux passes décale la
  fenêtre comme toute fenêtre glissante (non mesuré, aucun essai réel).
- Aucun essai réel sur un site : la sonde et les tests utilisent un faux lanceur, aucun réseau.
