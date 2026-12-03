# Protocole de la consolidation C3 : l'intelligence de décision, mesurée (version 4, écrite avant la mesure, 03/12/2026)

Cette version **complète** les versions 2 et 3 (intactes). Elle ne change **aucun critère C1 à C9, aucun seuil, aucun modèle** : c'est
une **mesure**, pas une optimisation. Elle fixe, avant de regarder un résultat, ce qui se mesure, avec quelles graines et quels hôtes,
et comment un verdict se rend. Elle ne se retouche pas après.

## 1. Banc et données

- Simulateur **calibré** (`calibration_simulateur.json`), jeux **décorrélés** (`generer_hotes_apres_gel` : fournisseur tiré sans lien
  avec la famille). Ancien monde d'entraînement : `generer_hotes(1, …)` (fournisseur lié à la famille), comme en C2.
- **Graines** : 601 à 608 (huit ; jamais lues : au-delà de 600). **Hôtes de test** : tous au-delà de 300, tirés depuis l'empreinte
  du gel (section 2) : 305 à 364 (questions 1, 2, 3, 4, 6 et contrôles de la 7), 400 à 459 (question 5), 500 à 649 (famille absente,
  question 7). Évaluation : jours 3 à 5, 40 pages par passe, mémoire initiale vide.
- **Entraînement principal** : hôtes 0 à 59, jours 0 à 2, ε = 0,15 (comme C2). **Courbes et familles absentes** : hôtes 0 à 149,
  jours 0 à 2, ε = 0,15 (18 000 expériences au plus, pour atteindre 10 000).
- Une **expérience** = une décision de départ du point `cran` (première tentative d'une page) ; pour `rythme` et `retrait`, les
  décisions sont sous-échantillonnées dans la même proportion.

## 2. Gel

Tous les modèles de la consolidation (principal, ablations, courbes, familles absentes, monde indépendant, étiquettes permutées) sont
entraînés par une fonction déterministe des graines. Leurs empreintes (SHA-256 des poids) sont écrites dans `docs/essais/gel-c3-<date>.json`,
**commité avant** toute mesure ; les hôtes de test en sont tirés. Chaque mesure réentraîne et **refuse** de continuer si une empreinte diffère.

## 3. Définitions

- **Page** : une page du site simulé, de la première tentative à la récolte ou l'abandon. **Départ** : le cran de la première tentative.
- **Valeur d'un départ** `V(c)` (sans bruit ni limite, estimée par le simulateur) : si `c` suffit, `1 − coût(c)` ; sinon les montées par
  règles fixes ajoutent un cran à la fois jusqu'au cran suffisant, `V(c) = 1 − Σ coût(k)` pour `k` de `c` au cran suffisant. `coût(k) = wr·requêtes + ws·secondes`.
- **Oracle** : le départ qui maximise `V` parmi les crans permis. **Regret** d'un départ : `V* − V(départ)`. **Enjeu** d'une page : `V* − min V` sur les départs permis.
- **Définitions de la récompense** (colonnes ajoutées, la récompense de C4 ne change pas) :
  `complete` (wr = 0,01, ws = 0,001 : celle de C4) ; `succes` (wr = ws = 0) ; `requetes` (wr = 0,01, ws = 0) ; `temps` (wr = 0, ws = 0,001) ;
  `premiere` (1 si la première tentative réussit, sans coût : ce que la tête de cran prédit).
- **Classes d'enjeu** (seuils fixés ici, sur la récompense complète) : `unique` (un seul départ permis) ; `se_valent` (au moins deux départs, enjeu < 0,001) ;
  `compte_peu` (0,001 ≤ enjeu < 0,005) ; `compte` (enjeu ≥ 0,005).
- **Coûts d'une page** décomposés : départ ; montée (tentative après un échec `vide`, `bloque` ou `defi`) ; reprise (tentative après `limite`, `erreur_reseau` ou bannissement) ; perte (page non récoltée).

## 4. Statistique

Écarts **appariés** (même hôte, même graine), intervalle à 95 % par bootstrap **par hôtes** (toutes graines d'un hôte dans un bloc),
2 000 tirages, graine 20261203. Pour les courbes : moyenne sur les huit graines et intervalle de Student (7 degrés de liberté).

## 5. Verdict d'un composant

Rendu par le script, pas à la main :
- **gain mesurable sur J** : l'IC95 de l'écart de `J` (composant moins sa référence) est entièrement du bon côté de 0 ;
- **gain mesurable en coût seulement** : pas sur `J`, mais l'IC95 de l'écart en requêtes par page ou en secondes par page est entièrement du bon côté de 0 (deux métriques, sans correction : dit tel quel) ;
- **pas de gain mesurable** : sinon. La taille de l'effet est toujours publiée à côté, avec son IC95 ; un gain établi mais inférieur à 5 % relatif sur chaque coût est dit « établi, minuscule ».

Références : bandit complet contre `hasard`, contre `regles_fixes` et contre `regles_memoire` (question 2). Chaque groupe, bloc de paramètres : composant retiré contre complet (un gain du composant = un retrait qui dégrade).

## 6. Questions et ce qui se mesure

1. Décomposition de la récompense et regret (section 3) ; hybrides par point de décision (le décideur d'un point remplacé par le hasard ou les règles fixes).
2. Mémoire seule (`regles_memoire`) contre bandit, même hôtes, même jours, même pages : `J`, taux de récolte, requêtes, secondes ; récoltes par 100 requêtes.
3. Ablations par groupe (`memoire`, `etat_hote`, `fournisseur`, `page`, et tous retirés) ; par bloc (tête de cran, têtes `rythme`, têtes `retrait`, chaque tête de cran) ; importance des poids ; importance par permutation (variation de la perte logarithmique).
4. Courbes à 0, 10, 50, 100, 500, 1 000, 5 000, 10 000 expériences : perte logarithmique (hôtes jamais vus, en flux), `J`, regret, coût.
5. Changement de règles en cours de route (jours 4 puis retour au jour 8 ; hôtes isolés de toute limite) ; temps de récupération = nombre de jours, à partir du jour du changement (0 = ce jour-là), jusqu'à une part de départs suffisants égale à 90 % de sa valeur moyenne des jours 2 et 3 (le plateau d'avant ; avec exploration la part ne peut pas dépasser environ 90 %, d'où une référence relative) ; avec et sans exploration ; effet de `memoire oublier` (les faits de l'hôte effacés au jour du changement + 1).
6. Calibration de la probabilité de réussite (`ok` ou `304`) par cran sur hôtes jamais vus : diagramme de fiabilité (10 tranches), ECE, IC95 par hôtes.
7. Fuites (séparation des hôtes, des périodes, des graines ; modèle entraîné sur étiquettes permutées ; écart entraînement contre test) ; famille de règles absente de l'entraînement.

## 7. Hors de cette mesure (dit d'avance)

Aucun site réel ni vrai navigateur : tout est dans le simulateur calibré, dont les limites sont celles de `calibration-simulateur-2026-12-03.md`
(navigateur sans mesure réelle, rythmes et bannissements non calibrés). Une conclusion « le bandit gagne X » vaut pour ce simulateur, pas pour le web.
