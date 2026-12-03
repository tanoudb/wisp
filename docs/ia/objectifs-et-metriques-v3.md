# Objectifs et protocole de la consolidation C2 (version 3, écrite avant la mesure, 03/12/2026)

Cette version **complète** la version 2 (`objectifs-et-metriques-v2.md`, intacte) : elle ne change **aucun critère C1 à C9 ni aucun
seuil**. Elle dit ce qui change dans le *banc* (le simulateur et les jeux de test) et comment la mesure de contrôle se fait.
Comme les versions précédentes, elle est écrite et validée **avant** de regarder un résultat ; elle ne se retouche pas après.

## 1. Ce qui change

1. **Coûts du simulateur mesurés.** Les constantes de coût de la section 3 de la version 2 (posées au jugé) sont remplacées par la
   table `src/wisp/ia/calibration_simulateur.json`, tirée de mesures réelles (banc du labo, essai réel du client du 02/12), avec la
   source et l'intervalle de chaque chiffre (`docs/essais/calibration-simulateur-2026-12-03.md`, le « tableau daté » que la version 2 annonçait).
   L'ancien simulateur reste disponible (`ANCIENNE`) et reproductible à l'identique, pour comparer.
2. **Jeux de test sans corrélation artificielle.** Dans les jeux de test **neufs**, le fournisseur d'un hôte est tiré dans un flux à
   part, **indépendamment de sa famille de règles** (`generer_hotes_apres_gel`). Les anciens jeux (hôtes 0 à 194) restent tels quels.
3. **Tirage après le gel.** Les familles et règles des hôtes de test sont une fonction de l'empreinte des poids du modèle évalué : on
   ne peut pas les tirer avant que le modèle soit gelé, ni les retirer. Le gel (les empreintes) est écrit dans un fichier **commité
   avant** la mesure (`docs/essais/gel-calibre-2026-12-03.json`).

## 2. Test d'indépendance (seuil fixé maintenant)

Test du χ² d'indépendance entre la famille (3 valeurs) et le fournisseur (3 valeurs), 4 degrés de liberté. **Seuil : 13,277**
(risque α = 0,01) : une statistique au-dessus rejette l'indépendance. Le V de Cramér et l'information mutuelle (nats) sont publiés
sans seuil. Le test s'applique (a) au générateur sur 3 000 hôtes (test automatique) et (b) aux 30 hôtes d'évaluation de la mesure
(effectifs attendus sous 5 : test peu puissant, dit comme tel ; si le seuil est dépassé, c'est écrit tel quel et le lot n'est pas retiré).

## 3. Protocole de la mesure de contrôle

- **Entraînement** : comme avant : hôtes 0 à 59 (monde d'avant, fournisseur lié à la famille), jours 0 à 2, ε = 0,15, 40 pages par passe.
  Graines **501 à 505** (jamais lues : ni 1-5, 75-104, 105-194, 101-105, 201-205, 301-305, 401-405).
- **Gel** : les empreintes SHA-256 des poids de chaque variante entraînée, pour chacun des deux simulateurs (ancien, calibré), plus
  leur empreinte commune, sont écrites et commitées avant la mesure. La mesure réentraîne et **refuse** de continuer si une empreinte diffère.
- **Évaluation** : hôtes **235 à 264** (30 hôtes ; jamais lus : ni 75-194, ni les hôtes Chrome 210-234), jours 3 à 5, les mêmes graines.
- **Quatre cellules**, mêmes hôtes (mêmes familles, règles, limites), mêmes graines :

  | | fournisseur lié à la famille (comme avant) | fournisseur indépendant |
  |---|---|---|
  | ancien simulateur | A | B |
  | simulateur calibré | C | **D** |

  **La mesure de contrôle demandée est D** (simulateur calibré, jeu décorrélé) ; A est l'ancien banc remesuré sur les mêmes hôtes ;
  B et C isolent l'effet de chaque changement. Le modèle est entraîné avec le simulateur de sa colonne (ancien ou calibré).
- **Rejeu de C1 à C9** avec `scripts/mesure_decision_calibre.py`, mêmes calculs et mêmes seuils que `scripts/mesure_decision_rapport.py`
  (bootstrap par hôtes, 2 000 tirages, graine 20261203). L'écart de `J` au hasard est publié avec son intervalle à 95 % : il est
  **établi** si l'intervalle est entièrement au-dessus de 0. Un critère non tenu s'écrit tel quel.
- **Hors de cette mesure** : la partie Chrome de C2 ne lit ni les coûts du simulateur ni le fournisseur (faux site et vrai navigateur) ;
  C8 est la suite de tests. Ce qui n'est pas rejoué est dit dans le rapport.

## 4. Ce qui reste hors de la calibration (dit d'avance)

Le coût du cran `navigateur-identite` n'est pas séparé de celui du navigateur dans les mesures : il est extrapolé et le dit. Les rythmes,
limites de débit et bannissements du simulateur ne sont pas calibrés (aucun blocage dans l'essai réel). Le navigateur n'a aucune mesure
réelle (le banc est local). Le nombre de requêtes d'une page de navigateur côté serveur (15,5 contre 1 journalisée) n'est pas appliqué.
