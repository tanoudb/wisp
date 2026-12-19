# Le budget de volume se garde entre deux commandes pour la recette (`wisp recolte lancer <recette> --budget`) (19/12/2026, core, carte `t_fb679fb4`)

Suite du reste écrit de `docs/conception-multi-source-2026-12-08.md` (§ 5 et § 7), de
`docs/architecture-souveraine-2026-12-09.md` (E3), de `docs/objectif-wisp-2026-12-09.md` (J3) et de
`docs/architecture-wisp-ultimate-2026-12-10.md` (P5), après le budget persistant des sources
(`t_137ccfab`, `scripts/recolter_sources.py --budget`) et la recette qui déclare `sources:`
(`t_a677a29d`, `docs/essais/sources-recette-2026-12-19.md`).

Avant : `wisp recolte lancer <recette>` sur une recette qui déclare `sources:` gardait le budget de volume en
mémoire pour la commande seulement (`--budget` n'existait que sur `scripts/recolter_sources.py`) : une source
arrivée à son seuil était réessayée à la commande suivante. Aucun seuil, aucune valeur, aucun réseau changé.

## Ce qui change (une chose)

`src/wisp/cli/recolte/lancer.py` :

- `--budget FICHIER.json` sur `recolte lancer` (`_ajouter_lancer`) : « garder le budget de volume par hôte d'une
  commande à l'autre dans ce fichier JSON (relu au début, écrit à la fin ; la recette doit déclarer `sources:` ».
- `_lancer_les_sources` : le budget du plan (`boucle.budget_des_sources(plan)`, plafonds, fenêtre et marge de la
  recette d'aujourd'hui, horloge murale `time.time`) est **relu** avant la première source par
  `sources.charger_budget` (les mesures encore dans la fenêtre, les plus vieilles écartées ; fichier absent = un
  budget neuf) et **écrit** à la fin par `sources.sauver_budget` (fichier temporaire à côté puis remplacement,
  dossier créé au besoin), dans un `finally` : même si aucune source ne rend de données, sur un code 1, ou sur un
  échec de lecture. Un `OSError` d'écriture est dit (`Budget non écrit : …`) et rend le code non nul s'il était 0.
  Un fichier illisible (`sources.BudgetIllisible`) est refusé avant toute page : `RefusParcours`, code 2, fichier
  jamais remplacé. Les mesures reprises sont dites : `Budget relu : N événement(s) encore dans la fenêtre.`
- `_lancer` : `--budget` sans `sources:` est refusé avant toute page « Refus : --budget : la recette doit déclarer `sources:` (plusieurs sources) », code 2 ; `--budget` avec `--identites` aussi « Refus : --budget ne va pas avec `--identites` (récolte partagée entre identités) », code 2. Sans `--budget`, rien ne change : le budget reste en
  mémoire pour la commande.

## Mesure avant / après

Sonde `ecosysteme-hermes/cache/budget-recette-2026-12-19/sonde.py` (hors dépôt, SSD ; aucun réseau : deux faux sites
locaux `a.localhost` et `b.localhost` de `tests/site_factice.py`, la boucle locale), sorties `avant.json` et
`apres.json` dans le même dossier : `a` plafond 3 (marge 0,8 : 2 pages permises, puis son seuil), `b` plafond 50
(ouvert), 4 annonces par page de 2 (2 listes et 4 fiches par source).

| Mesure | avant (HEAD, `17c3922`) | après |
|---|---|---|
| `recolte lancer multi.yaml --budget budget.json`, 1re commande | code **2**, `unrecognized arguments: --budget …`, 0 page, aucun fichier | code **0**, `a : code 1 (à son seuil, laissée (2 pages))`, `b : code 0 (réussi)`, `source(s) retenue(s) : b`, `Une seule source retenue (b) : rien à recouper.` ; pages `a` 2, `b` 6 ; fichier : version 1, `plafonds` `{a.localhost: 3, b.localhost: 50}`, fenêtre 3600, marge 0,8, 8 événements (`a` 2, `b` 6) |
| 2e commande, même fichier | code **2** (`--budget` inconnu) | code **0**, `Budget relu : 8 événement(s) encore dans la fenêtre.`, `a : code 0 (à son seuil, laissée)`, `b : code 0 (réussi)`, `source(s) retenue(s) : b` ; pages `a` 2 → **2** (aucune page), `b` 6 → **12** ; fichier 14 événements (`a` 2, `b` 12) |
| deux commandes sans `--budget` | pass 1 : `a` 2 pages ; pass 2 : `a` **2 pages de plus** (2 → 4), `b` 6 → 12, aucun fichier | idem (inchangé : budget en mémoire seulement) |
| recette sans `sources:` + `--budget` | code **2**, `unrecognized arguments: --budget …`, 0 page, aucun fichier | code **2**, « Refus : --budget : la recette doit déclarer `sources:` (plusieurs sources) », 0 page, aucun fichier |
| budget illisible (`{pas du json`) | code **2**, `unrecognized arguments: --budget …`, 0 page, fichier intact | code **2**, `Refus : budget illisible : … JSON invalide (…)`, 0 page, fichier intact (`{pas du json`) |
| aucune source ne rend de données (défi sur les fiches) | code **2**, `unrecognized arguments: --budget …`, 0 page | code **1**, `a : code 1 (page de défi (cloudflare))`, `b : code 1 (page de défi (cloudflare))`, 2 pages chacune, fichier écrit (4 événements, plafonds 50 / 50) |
| `--identites a,b --budget` (recette sans `sources:`) | code **2**, `unrecognized arguments: --budget …`, 0 page | code **2**, « Refus : --budget ne va pas avec `--identites` (récolte partagée entre identités) », 0 page, aucun fichier |

## Tests et vérification

- `tests/test_budget_recette.py` (neuf, **8 tests**) : deux commandes avec `--budget` (pages `a` 2 puis 2, `b` 6 puis
  12, fichier lu : version, plafonds, fenêtre, marge, événements `a`×2 + `b`×6 puis `a`×2 + `b`×12, `Budget relu :
  8 …`, `a : code 0 (à son seuil, laissée)` sans page à la 2e) ; sans `--budget` la 2e commande réessaie `a` (2 pages
  à chaque fois, aucun fichier) ; budget illisible → code 2 avant toute page, fichier jamais remplacé, aucun dossier
  de sortie ; mesures hors fenêtre (`time.time()` − 7200 s) écartées à la relecture (aucune page `a` ne se perd, fichier
  réécrit avec les seules mesures neuves) ; budget écrit même si aucune source ne rend de données (code 1, 4
  événements) ; fichier de budget créé avec son dossier (aucun `.tmp` laissé) ; `--budget` refusé pour une recette
  sans `sources:` ; `--budget` refusé avec `--identites`.
- Tests touchés : `test_budget_recette.py`, `test_multisource_recolte.py`, `test_recettes_sources.py`,
  `test_budget_parcours.py`, `test_budget_persistant.py`, `test_recolter_sources.py`, `test_cli.py`,
  `test_cli_demande.py`, `test_godmode.py`, `test_boucle.py`, `test_multisource.py`, `test_cli_exploration.py`,
  `test_generations.py` : **197 verts** (18,1 s, `-n 6`).
- **Six mutations** rétablies une à une (`ecosysteme-hermes/cache/budget-recette-2026-12-19/mutations.py`, SHA-256 du
  fichier identique avant / après) : refus sans `sources:` retiré (1 échec), refus avec `--identites` retiré (1), budget
  jamais relu (1), budget illisible ignoré (1), ligne `Budget relu` plus dite (1), budget écrit seulement si code 0 (1) :
  **6 / 6 tuées**, 0 survivante.
- `ruff check`, `ruff format --check` (514 fichiers), `pyright` : 0 erreur.
- Suite complète `-n 12` (temporaires sur le SSD, 15 min 41) : **4 160 passés, 0 échec**.

## Limites

- Une source à son seuil dès le début d'une commande n'est pas essayée (`multisource.executer` la laisse) : le bilan
  l'écrit `a : code 0 (à son seuil, laissée)` (code 0, sans page), sans toaster son dossier de passe.
- Les événements du fichier sont ceux de l'hôte seulement (`evenements` et `evenements_par_ip` tels que
  `BudgetVolume.etat` les écrit, `plafond_par_ip` conservé tel quel) ; les plafonds, la fenêtre et la marge relus
  restent ceux de la recette d'aujourd'hui (un plafond changé dans la recette s'applique tout de suite).
- Avec une recette à `concurrence` > 1, le seuil peut être dépassé de moins de `concurrence` pages (limite déjà
  écrite dans `docs/essais/sources-recette-2026-12-19.md`) ; la sonde et les tests sont en série.
- Aucun essai réel sur un site : la sonde et les tests utilisent deux faux sites locaux (`tests/site_factice.py`),
  aucun réseau.
