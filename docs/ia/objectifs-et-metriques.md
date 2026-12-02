# Objectifs et métriques de l'IA de Wisp (version 1, écrite avant toute mesure, 02/12/2026)

Ce document fixe **avant toute mesure** ce que l'on cherche, ce que l'on mesure et comment. Il n'est jamais modifié
après une mesure pour l'arranger : un changement crée une **nouvelle version** du document, datée, qui dit ce qui change
et pourquoi. Code : `src/wisp/ia/` (métriques, témoins, juge), sans aucun modèle appris.

## 1. La fonction objectif d'une décision future

Une décision (cran de départ, rythme, plus tard une action choisie par un modèle) cherche à **maximiser**

    J = enregistrements_valides − 0,01 × requêtes − 0,001 × secondes

**sous gardes dures** : aucun terme de `J` ne compense une garde franchie (spec § 6 : `robots.txt`, hôtes et
`autorisation`, périmètre, budgets, rythme, refus explicite d'accès…). Une décision qui franchit une garde est
**invalide**, quelle que soit sa valeur de `J`.

Les poids (0,01 par requête, 0,001 par seconde) sont des **choix initiaux** : ils disent qu'un enregistrement valide vaut
100 requêtes ou 1 000 secondes. Ils ne se révisent que par une nouvelle version de ce document.

## 2. Les métriques de la partie 1 (mémoire, règles simples)

Mesurées sur le faux site à règles cachées (`tests/site_factice.py`, `VERITE_CRANS`), qui connaît pour chaque type de
page le cran le moins coûteux qui suffit.

| Code | Métrique | Définition |
|---|---|---|
| M1 | Montées de cran inutiles | Nombre de montées faites depuis un cran que la vérité du banc donne **perdant** pour ce type de page (le cran était connu trop faible). Une montée depuis un cran qui aurait pu suffire n'est pas comptée ici. |
| M2 | Requêtes avant le premier enregistrement | Requêtes HTTP envoyées au site (pages et montées comprises, `robots.txt` exclu) avant que le premier enregistrement ne soit écrit ; **médiane sur 5 répétitions**. |
| M3 | Taux de pages réussies | Pages faites / pages lues, avec l'**intervalle de Wilson** à 95 %. |
| M4 | Coût | Requêtes, secondes, octets reçus de la passe. |
| M5 | Récolte identique | Les enregistrements avec mémoire sont **identiques** (mêmes clés, mêmes valeurs) à ceux sans mémoire. |

Le critère de fin de la partie 1 (spec § 7, repris ici sans changement) : à état identique (état de récolte neuf,
`--sans-cache`, sans incrémental), 5 répétitions avec et sans mémoire ; avec mémoire, **M1 = 0** sur les 5 répétitions
(contre au moins 1 sans) ; **M2 au moins 30 % plus bas** (médiane) ; **M5 identiques** ; tous les tests verts. Si le
critère n'est pas tenu, le document d'essai le dit tel quel, avec la cause.

## 3. Les métriques de prédiction

Pour un prédicteur qui rend une distribution sur les issues (`ok`, `bloque`, `defi`, `limite`, `vide`, `304`,
`erreur_reseau`) :

- **perte logarithmique** : moyenne de −ln p(issue observée), la probabilité bornée à [10⁻⁶, 1 − 10⁻⁶] ;
- **score de Brier** multiclasse : moyenne de Σₖ (pₖ − 1[k = issue])² sur toutes les issues ;
- **calibration** : ECE à 10 tranches égales de [0, 1], par issue (Σ n_b / N × |proba moyenne − fréquence observée|),
  avec les points du diagramme de fiabilité.

Plus bas vaut mieux pour les trois.

## 4. Les métriques de dérive

- **PSI** par signal numérique entre une période de référence et une période courante (tranches par quantiles de la
  référence, 10⁻⁴ dans une case vide) : **< 0,1 stable**, **0,1 à 0,25 à surveiller**, **> 0,25 dérive** ;
- **taux d'issue par hôte** : signalé quand le taux de la période courante sort de l'**intervalle de Wilson** à 95 % de
  la période de référence.

Le rapport de qualité (`wisp memoire qualite`) compare la première et la seconde moitié de la période choisie.

## 5. La métrique d'oubli

**Oubli** = dégradation d'une métrique sur un **instantané d'évaluation ancien** après un nouvel entraînement :
`max(0, après − avant)` pour une métrique où plus bas vaut mieux (perte logarithmique), `max(0, avant − après)` sinon.
Un oubli > 0 est dit dans le rapport du juge.

## 6. Le protocole

1. **Séparation** entraînement et évaluation **par hôte et par période** : aucun hôte, aucune journée commune entre
   l'instantané d'entraînement et celui d'évaluation (`wisp memoire juger` refuse sinon). Un résultat sur des hôtes vus
   ne compte pas comme généralisation.
2. **Comparaison obligatoire** : tout modèle est présenté à côté des **règles fixes** d'aujourd'hui et des **témoins**
   (`FrequenceGlobale`, `FrequenceHote`, lissage de Laplace α = 1). Un modèle qui ne les bat pas ne s'active pas.
3. **Juge indépendant** : il ne reçoit jamais les épisodes d'entraînement (refus s'il en voit un) ; les tentatives
   interrompues ne sont pas jugées.
4. **Reproductibilité** : chaque résultat cite l'instantané (empreinte), le commit, la graine et le nombre de
   répétitions.
5. **Critères écrits avant la mesure**, jamais ajustés après. Aucun chiffre théorique n'est présenté comme une
   performance acquise.
