# `sources:` dans la recette et le budget de volume par hôte dans `parcours` (19/12/2026, core, carte `t_a677a29d`)

Suite du reste écrit de `docs/conception-multi-source-2026-12-08.md` (§ 5 et § 7), de
`docs/architecture-souveraine-2026-12-09.md` (E3) et de `docs/objectif-wisp-2026-12-09.md` (J3), après le budget
persistant des sources fait le 19/12 par `t_137ccfab` (`scripts/recolter_sources.py --budget`,
`docs/essais/budget-persistant-2026-12-19.md`).

Avant : une recette qui déclare `sources:` était refusée (« clé inconnue ») ; `parcours.Options` n'avait aucun budget
par hôte ; la seule orchestration multi-source était `scripts/recolter_sources.py` (un sous-processus
`wisp recolte lancer` par source).

## Ce qui change

1. **La recette déclare ses sources** (`src/wisp/recettes.py` : `SourceDeclaree`, `Recette.sources`) : au moins deux
   sources, noms uniques ; chaque source porte `nom`, `recette` (son fichier YAML, relatif à la recette ou absolu),
   `hote` (exact, sans joker, en minuscules), `protection` **déclarée** (`ouverte`, `legere`, `moderee`,
   `forteresse`, ou 0 à 3 — jamais devinée ; absente : refusée), `cout` (≥ 0, 1 par défaut), `champs` (liste de noms,
   vide = tout) et `plafond` (entier positif, absent = aucun plafond). La recette reste une recette : relue
   (`lire_texte`), prouvée sur l'échantillon (`extraire`), et sans `sources:` elle ne change pas (`sources == []`).
   Le même fichier se lit aussi comme un plan de sources par `multisource.charger` (l'hôte y est normalisé en
   minuscules).
2. **Le budget de volume par hôte dans `parcours`** (`parcours/options.py`, `parcours/pages.py`,
   `parcours/boucle.py`, `parcours/traitement.py`, `parcours/bilan.py`, `parcours/gardes.py`, `parcours/socle.py`,
   `parcours/demarrage.py`) : `Options.budget` (un `sources.BudgetVolume`), `Options.sources_ordre` (les sources
   depuis celle de la passe, dans l'ordre de `sources.selectionner`) et `Options.source_courante`. Chaque page
   demandée est comptée (`_compter_la_page` → `BudgetVolume.enregistrer`, dans `_traiter` et `_relire`), et avant la
   page suivante `sources.choisir_source` décide (`_budget_permis` dans `_boucle_pages` et `_relire`) : la source à
   son seuil arrête sa passe (`statut` « budget », `arret` `signe: budget`, la bascule et la source suivante dites)
   au lieu d'insister ; la page prise revient en file (`etat.rendre`). Un budget sans ordre des sources est refusé
   avant toute page ; sans budget, rien ne change.
3. **Une seule commande multi-source** (`src/wisp/boucle.py` : `plan_des_sources`, `budget_des_sources`,
   `ordre_des_sources`, `lancer_sources` ; `cli/recolte/lancer.py` : `_lancer_les_sources`, `_construire_parcours`) :
   `wisp recolte lancer <recette>` sur une recette qui déclare `sources:` joue toutes les sources en une seule fois,
   dans l'ordre de `selectionner`, avec un seul budget par hôte (`horloge=time.time`, murale ;
   `multisource.executer(..., compter=False)` : le budget n'est compté qu'une fois, par le parcours), bascule sur la
   suivante à l'échec ou au seuil, puis recoupe les sources retenues (`fusion/fusion.jsonl` et
   `fusion/divergences.md` dans `--sortie` : une divergence laisse `None`, jamais une valeur inventée). Une ligne par
   source (`multisource.decrire`). Chaque source garde les gardes de sa recette (hôte déclaré hors des hôtes de sa
   recette refusé sans aucune page ; autorisation et `robots.txt` de sa recette) ; une recette de source qui déclare
   elle-même `sources:` est refusée ; une recette de source introuvable arrête la commande avant toute page.
- Aucun seuil changé, aucune valeur devinée, aucun réseau dans les tests ; `multisource.executer` gagne `compter`
  (vrai par défaut : rien ne change pour les appelants existants).

## Mesure avant / après

Sonde `ecosysteme-hermes/cache/sources-recette-2026-12-19/sonde.py` (hors dépôt, SSD ; aucun réseau : deux faux sites
locaux `a.localhost` et `b.localhost` de `tests/site_factice.py`, la boucle locale), sorties `avant.json` et
`apres.json` dans le même dossier :

| Mesure | avant (HEAD, `wt/t_a677a29d`) | après |
|---|---|---|
| `lire_texte` sur une recette avec `sources:` | **refusée** : `sources (ligne 6) : clé inconnue` | relue : 2 sources (`a` légère, coût 1, plafond 3 ; `b` modérée, coût 2, plafond 50) |
| `lire_texte` sur une recette sans `sources:` | relue, pas d'attribut `sources` | relue, `sources == []` (rien ne change) |
| `Options(budget=…)` | `TypeError` : argument inattendu `budget` | accepté |
| parcours sans budget (8 annonces, 5/4 par page) | `terminee`, 10 pages demandées, 8 enregistrements | **idem** (`terminee`, 10 pages, 8 enregistrements) |
| parcours avec budget (plafond 3, marge 0,8 : 2 pages) | `Options` : `TypeError` | **`budget`**, 2 pages demandées, 1 enregistrement, la 3e page jamais demandée |
| `wisp recolte lancer` multi-source (`a` : défi sur les fiches, `b` : ouvert) | code **2**, 0 page, `sources (ligne 6) : clé inconnue` | code **0**, `a : code 1 (page de défi (cloudflare))`, `b : code 0 (réussi)`, `source(s) retenue(s) : b` ; `a` 2 pages, `b` 6 pages |

## Tests et vérification

- `tests/test_recettes_sources.py` (neuf, **33 tests** ; 29 paramétrés) : recette sans `sources:` inchangée ; sources
  relues champ par champ ; protection nommée ou numérotée (accents et casse) ; recette avec `sources:` toujours
  relue et prouvée sur l'échantillon (« liste » et « fiche ») ; refus avec la clé, le chemin et la ligne (une seule
  source, nom en double, nom/recette/hôte vide, hôte à joker ou avec chemin, protection inconnue, coût négatif ou non
  numérique, champs mauvais, plafond nul, booléen ou texte, clé inconnue, protection absente) ; le fichier se lit comme
  un plan (`multisource.charger`, ordre `api` puis `html`), recette de source introuvable → `PlanInvalide`.
- `tests/test_budget_parcours.py` (neuf, **7 tests**) : sans budget, la passe lit tout (10 pages, 8
  enregistrements) ; budget sans ordre des sources refusé avant toute page ; chaque page demandée comptée (10 pages,
  `restant == 40`) ; plafond 3 (marge 0,8) : 2 pages demandées, `statut == "budget"`, `arret` `signe == "budget"`,
  bascule vers la source suivante (`c`), `restant == 1` ; la source courante continue même si une source d'avant a du
  budget ; un hôte sans plafond n'est jamais limité.
- `tests/test_multisource_recolte.py` (neuf, **12 tests**) : une seule commande, deux faux sites (`a` bloqué par un
  défi sur les fiches, `b` ouvert) → code 0, lignes `a : code 1 (…)`, `b : code 0 (réussi)`,
  `source(s) retenue(s) : b`, 2 pages sur `a`, 6 sur `b`, aucun dossier `fusion` ; deux sources ouvertes → recoupées
  (4 entités, `REF-001` `prix` en divergence : `null`, jamais une valeur inventée ; `divergences.md` nomme la source
  et les valeurs des deux ; l'écart d'heure de lecture `_vu_le` est dit aussi) ; plafond 3 sur `a` → `a : code 1
  (à son seuil, laissée (2 pages))`, `b` va au bout, retenue `b` ; toutes bloquées → code 1, « aucune source n'a
  rendu de données » ; hôte déclaré hors de sa recette → refusé sans aucune page ; source qui déclare elle-même
  `sources:` → refusée ; `plan_des_sources` (chemins résolus, hôte en minuscules, protection déclarée, défauts du
  plan) ; recette de source introuvable → `PlanInvalide` ; `budget_des_sources` / `ordre_des_sources` (ordre
  protection, coût, nom) ; `lancer_sources` avec un faux lanceur : 3 pages comptées par source, jamais 3 + 1
  (`compter=False`), divergence `None`, « Une seule source retenue (b) : rien à recouper », aucune retenue → code 1 ;
  `--identites` avec une recette qui déclare `sources:` → refusé (code 2) avant toute page.
- `tests/test_multisource_recolte.py` et les tests existants touchés : `test_recettes_*`, `test_multisource*`,
  `test_sources.py`, `test_budget_persistant.py`, `test_recolter_sources.py`, `test_boucle.py`, `test_cli.py`,
  `test_cli_demande.py`, `test_godmode.py` : **290 verts** (12,8 s, `-n 6`) ; parcours (état, redirections, règles,
  gardes, godmode, hôtes, robots, concurrence, plafond de l'hôte, usure, lecture avancée, partage, qualité, essai) :
  **208 verts** (36,6 s, `-n 8`).
- `ruff check`, `ruff format --check`, `pyright` : 0 erreur.
- Suite complète `-n 12` (temporaires sur le SSD, 15 min 02) : **4 114 passés, 0 échec**.

## Limites

- Le budget de `wisp recolte lancer <recette>` reste en mémoire pour la commande : il ne se garde pas d'une commande
  à l'autre (`scripts/recolter_sources.py --budget` garde le sien dans un fichier JSON, par source).
- Une source dont la passe s'arrête sur son seuil n'est pas retenue (ses données partielles restent dans son dossier
  de passe, `code 1`) : la suivante est essayée ; ses entités manquantes ne sont pas « absentes » au recoupement.
- Le recoupement de la commande utilise la clé `lien` (`PlanSources.cle` par défaut) : deux sources sans entité
  appariée par ce champ ne se recoupent pas (l'appariement des entités sans clé commune reste hors périmètre, § 4).
- Le recoupement compare tous les champs exportés, `_vu_le` (l'heure de lecture) comprise : deux sources lues à
  quelques secondes d'intervalle montrent cette divergence, dite dans `divergences.md`, sans effet sur les valeurs.
- `sources:` n'est pas écrit par `plan.essayer(multi_source=True)` : la déclaration est celle de l'opérateur
  (`docs/recettes.md`, « Plusieurs sources »).
- Avec une recette à `concurrence` > 1, `_remplir_lot` lance des lectures d'avance : chaque page est comptée quand
  la boucle la traite (`_traiter`), donc le seuil peut être dépassé de moins de `concurrence` pages (jamais mesuré :
  les passes multi-source des tests sont en série).
- Aucun essai réel sur un site : la sonde et les tests utilisent deux faux sites locaux (`tests/site_factice.py`),
  aucun réseau.
