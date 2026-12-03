# Consolidation C5 — protocole écrit d'avance (version 5)

Écrit et commité **avant** le gel des modèles et avant le tirage des hôtes de test. Aucun seuil ne se change après avoir
vu un résultat. Les protocoles précédents (v2, v3, v4) et les seuils C1 à C9 ne bougent pas.

## Question

Chaque génération de Wisp apporte-t-elle un gain mesurable sur la précédente, à budget identique ?
Générations (`docs/decision.md`, une par réglage) : Wisp HTTP, Wisp navigateur, Auto règles fixes, Auto mémoire, Auto bandit ;
références : politique aléatoire (borne basse), oracle (borne haute, il connaît la vérité du simulateur).

## Budget identique

Mêmes hôtes (60), mêmes jours (3 à 5), 40 pages par passe et par hôte, mêmes graines (701 à 708), simulateur calibré
(`ia/calibration_simulateur.json`, inchangé), fournisseur tiré indépendamment de la famille. Aucune exploration en
évaluation. Les passes d'une génération à l'autre ne jouent pas la même suite de pages (le tirage des pages partage son flux
avec les identifiants d'épisode) : l'appariement se fait **par hôte**, pas par page.

## Jeux (jamais lus)

- Graines **701 à 708** (rien de lu au-delà de 700 : C3 a lu 601 à 608).
- Hôtes de test **1000 à 1059**, tirés depuis l'empreinte du gel (`generer_hotes_apres_gel`). C3 a lu les hôtes jusqu'à 649.
- Entraînement : hôtes 0 à 149 du tirage `entrainement-c5` (fournisseur indépendant), jours 0 à 2, ε = 0,15. Le bandit est
  celui de C3 (`BanditReference`, tous les signaux). Poids empreintés dans `docs/essais/gel-c5-2026-12-03.json`, commité
  avant la mesure.
- **Généralisation aux familles** : pour chaque famille f (légère, standard, lourde), un bandit entraîné sans aucun hôte de
  la famille f (`absente_f`) est évalué sur les hôtes de test de la famille f ; témoin : un bandit entraîné sur autant
  d'exemples de toutes les familles (`controle_f`).
- **Jeu de plus, niveau qui redescend** : avant chaque page, le niveau atteint retombe au cran le plus bas avec la
  probabilité 0,2 (flux à part). Mêmes hôtes, mêmes graines, mêmes modèles ; un bandit de plus y est aussi entraîné
  (`redescente`, même entraînement dans ce monde). Les jeux de C1 à C9 ne sont pas touchés (réglage à 0 par défaut).

## Mesures

Exactitude (pages récoltées / pages), requêtes par page, temps (secondes simulées par page), récompense J (somme de
1 si récoltée, moins 0,01 par requête et 0,001 par seconde, par page), regret de départ contre l'oracle exact.
Processeur et mémoire vive : **non mesuré ici** (le simulateur ne les connaît pas ; le banc du labo le fera).
Intervalles : IC 95 % par bootstrap par hôte (2 000 tirages, graine 20261203), toutes graines regroupées par hôte.

## Règle de verdict (fixée maintenant)

- « **Gain mesurable sur la précédente** » : l'IC 95 % de l'écart apparié de J (génération − précédente) est entièrement
  au-dessus de 0. « **Perte mesurable** » : entièrement en dessous. Sinon : « **non démontré** ».
- Chaîne : HTTP → navigateur → Auto règles fixes → Auto mémoire → Auto bandit. Le hasard et l'oracle sont des repères :
  bandit contre hasard, oracle contre bandit.
- Dans le jeu de plus : « les conclusions changent » si le verdict d'au moins une étape de la chaîne change.
