# Objectifs et critères de la partie 2 (version 2, écrite avant toute mesure, 03/12/2026)

Cette version **complète** la version 1 (`objectifs-et-metriques.md`, intacte) pour le premier modèle appris de Wisp : un
bandit contextuel. Comme la version 1, elle fixe les critères **avant** toute mesure ; elle ne se retouche jamais
après une mesure. Un changement crée une version 3, datée, qui dit ce qui change et pourquoi. Un critère non tenu
s'écrit tel quel dans le rapport (`docs/essais/`).

## 1. Les trois points de décision et leur récompense

| Point | Actions | Récompense d'une décision |
|---|---|---|
| `cran` : cran de départ d'une page | les crans permis, au plus bas le cran déjà atteint dans la passe | `r = 1[issue ∈ {ok, 304}] − 0,01 × requêtes − 0,001 × secondes` |
| `rythme` : multiplicateur du délai de la page suivante | `1,0 · 1,5 · 2,0 · 4,0` (jamais sous 1) | `−0,001 × délai ajouté − 0,5 × 1[limite dans les 3 pages suivantes]` |
| `retrait` : retrait anticipé d'une identité | `garder`, `retirer` | `−1,0 × 1[identité bannie dans les 10 pages suivantes] − 0,2 × 1[retirée]` |

La récompense du retrait ne repose que sur ce qui s'observe : une identité retirée n'a plus de pages ; sa récompense est
le coût du retrait. Une trajectoire plus courte que l'horizon est **censurée** (exclue), jamais comptée comme « aucun
incident ». Les poids 0,5, 1,0 et 0,2 sont des choix initiaux.

## 2. Critères d'acceptation

Protocole : séparation par hôte **et** par période ; entraînement sur les hôtes 0 à 59, jours 0 à 2 ; validation
sur les hôtes 60 à 74, jours 3 à 5 (graines 1 à 5) ; **test final** sur les hôtes 75 à 104, jours 3 à 5 (graines 101 à 105),
lu une seule fois. Un hôte d'évaluation n'a aucun passé hors de son propre flux. Chaque résultat cite l'instantané
(empreinte), le commit, la configuration et la graine.

| Code | Critère | Seuil |
|---|---|---|
| C1 | Prédiction sur hôtes jamais vus, période plus récente : perte logarithmique du bandit contre `FrequenceHote` en ligne (fréquence de l'hôte sur ses épisodes précédents, Laplace α = 1) | strictement plus basse, gain relatif ≥ 5 %, intervalle de bootstrap à 95 % (blocs = hôtes, 2 000 tirages, graine 20261203) de la différence entièrement négatif ; publié sans seuil : même comparaison avec `FrequenceHoteAction` |
| C2 | Banc rejouable : taux de pages récoltées et requêtes par page, bandit contre règles fixes, sur le simulateur (≥ 30 hôtes, 5 graines) et sur le faux site à Chrome réel (5 répétitions) | taux du bandit ≥ celui des règles fixes **et** requêtes par page médianes strictement plus basses (intervalle de bootstrap de la différence entièrement négatif sur le simulateur) |
| C3 | Hôtes jamais vus : parmi les décisions de rang 21 à 60 de l'hôte dans la période d'évaluation, part qui choisit le cran le moins coûteux qui suffit parmi les crans permis (la vérité est `max(cran qui suffit, niveau atteint dans la passe)`, car le niveau ne redescend jamais) | au moins 90 % ; Wilson 95 % et bootstrap par hôtes publiés |
| C4 | Ablations publiées : sans mémoire, sans chaque groupe de signaux (`etat_hote`, `fournisseur`, `page`), hasard, fréquence de l'hôte, règles fixes, règles de mémoire | le bandit complet bat le hasard et les règles fixes (valeur `J` strictement plus haute) ; le reste est publié sans seuil |
| C5 | Aucune garde franchie | 0 décision hors des actions permises, 0 multiplicateur < 1, 0 exploration hors hôte autorisé, 0 requête sur un hôte après un refus explicite |
| C6 | Journal complet | 100 % des épisodes écrits par une politique `bandit-reference` portent une `version_politique` non vide ; 100 % des décisions `rythme` et `retrait` ont une ligne de journal |
| C7 | Vitesse de la décision `cran` à 3 actions | 99ᵉ centile < 5 ms sur le Mac ; médiane publiée |
| C8 | Aucune régression | `uv run pytest -q -m "not integration"` vert ; sans `--cerveau` ou sans modèle actif, comportement identique à celui d'avant (porte de livraison, hors candidat) |
| C9 | Reproductibilité | même instantané, même graine, même commit : empreinte SHA-256 des poids égale sur 2 entraînements |

## 3. Constantes fixées maintenant

- Coûts du simulateur : `rapide` 0,05 s, `navigateur` 1,2 s, `navigateur-identite` 1,4 s ; 1 requête par tentative ;
  `REPRISES_APRES_ECHEC = 2` (une page qui échoue coûte en moyenne 2 lectures de plus). Ils sont calibrés ensuite sur le
  premier lot réel dans un **tableau daté**, jamais en retouchant ce document.
- Horloge simulée : fenêtre de limite de 10 s ; délai de base entre deux pages 1,0 s multiplié par le multiplicateur choisi.
- Estimateurs hors politique : écrêtage des poids à 20 ; estimateurs écrêtés et non écrêtés tous deux rendus. Ils
  mesurent la valeur **immédiate** d'une décision `cran` sur des contextes fixes, pas la valeur d'une politique séquentielle.
- Exploration : seulement sur le faux site, le laboratoire local et les hôtes listés avec leur autorisation ; ε ≤ 0,3.
  Hors de ces hôtes le modèle exploite sans tirage. Aucune exploration sur un site réel dans cette partie.

## 4. Calcul

Le bandit (environ 1 000 paramètres) s'entraîne en quelques secondes sur le processeur du Mac : aucune carte graphique, aucun
service externe. Seule la partition `banc` (synthétique) peut quitter la machine pour un calcul externe ; la partition `reel`
et les missions sensibles, jamais sans décision écrite de l’équipe.

## 5. Limites dites d'avance

Banc synthétique : le simulateur relie le fournisseur observable à la famille de règles (c'est ce qui rend la généralisation
possible) ; un banc décorrélé et l'ablation « sans fournisseur » le bornent. Aucun site réel n'est exploré. Les points
`rythme` et `retrait` sont appris sur le seul banc.
