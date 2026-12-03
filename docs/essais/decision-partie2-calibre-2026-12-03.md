# Mesure de contrôle de la consolidation C2 : simulateur calibré et jeu sans lien fournisseur-famille (2026-12-03)

Document **écrit par** `scripts/mesure_decision_calibre.py` : les chiffres ne se retouchent pas à la main. Protocole écrit d'avance : `docs/ia/objectifs-et-metriques-v3.md` (commit antérieur à la mesure) ; critères et seuils C1 à C9 : `docs/ia/objectifs-et-metriques-v2.md`, **inchangés**. Le rapport `decision-partie2-2026-12-03.md` n'est pas touché : il reste la référence de l'ancien banc.

Commit de la mesure bcfad823f44a ; hôtes d'évaluation 235 à 264 (30 hôtes, tirés depuis le gel, jamais lus), graines 501 à 505 ; entraînement hôtes 0 à 59, jours 0 à 2 (monde d'avant, fournisseur lié) ; évaluation jours 3 à 5 ; ε = 0.15 ; 40 pages par passe.
Gel : empreinte commune `sha256:0626a3c6aa11cb81…` (fichier `gel-calibre-2026-12-03.json`, commité avant la mesure ; la mesure a vérifié que chaque poids réentraîné est identique à celui du gel).

## 1. Quatre cellules, côte à côte

| | fournisseur lié à la famille (comme avant) | fournisseur indépendant |
|---|---|---|
| **ancien simulateur** | A | B |
| **simulateur calibré** | C | **D** (la mesure demandée) |

| Critère | Seuil | A | B | C | **D** |
|---|---|---|---|---|---|
| C1 | gain ≥ 5 %, IC95 > 0 | tenu : +35,9 % [+0,182 ; +0,205] | tenu : +35,5 % [+0,181 ; +0,203] | tenu : +62,8 % [+0,227 ; +0,250] | tenu : +62,0 % [+0,224 ; +0,247] |
| C2_simulateur | taux ≥ règles fixes et requêtes/page IC95 < 0 | tenu : taux de pages récoltées 100.00 % (bandit) contre 99.94 % (règles fixes) ; requêtes par page, médiane de différence -0.0750, IC95 [-0.3000, -0.0500] (doit être entièrement < 0) | tenu : taux de pages récoltées 100.00 % (bandit) contre 99.94 % (règles fixes) ; requêtes par page, médiane de différence -0.0750, IC95 [-0.3000, -0.0500] (doit être entièrement < 0) | tenu : taux de pages récoltées 100.00 % (bandit) contre 99.99 % (règles fixes) ; requêtes par page, médiane de différence -0.0750, IC95 [-0.0750, -0.0500] (doit être entièrement < 0) | tenu : taux de pages récoltées 100.00 % (bandit) contre 99.99 % (règles fixes) ; requêtes par page, médiane de différence -0.0750, IC95 [-0.0750, -0.0500] (doit être entièrement < 0) |
| C3 | ≥ 90 % | tenu : 97.3 % (5838 sur 6000 décisions de rang 21 à 60) | tenu : 97.2 % (5833 sur 6000 décisions de rang 21 à 60) | tenu : 97.8 % (5871 sur 6000 décisions de rang 21 à 60) | tenu : 97.8 % (5871 sur 6000 décisions de rang 21 à 60) |
| C4 | J > hasard et règles fixes | tenu : au hasard +0,000151 [+0,000065 ; +0,000300] (établi) ; aux règles fixes +0,002225 [+0,001420 ; +0,003164] (établi) | tenu : au hasard +0,000145 [+0,000062 ; +0,000284] (établi) ; aux règles fixes +0,002219 [+0,001400 ; +0,003175] (établi) | tenu : au hasard +0,000119 [+0,000059 ; +0,000171] (établi) ; aux règles fixes +0,000471 [+0,000124 ; +0,000787] (établi) | tenu : au hasard +0,000108 [+0,000054 ; +0,000157] (établi) ; aux règles fixes +0,000461 [+0,000118 ; +0,000780] (établi) |
| C5 | 0 | tenu : gardes_franchies = 0, requetes_apres_refus = 0, explorations_hors_hote = 0 | tenu : gardes_franchies = 0, requetes_apres_refus = 0, explorations_hors_hote = 0 | tenu : gardes_franchies = 0, requetes_apres_refus = 0, explorations_hors_hote = 0 | tenu : gardes_franchies = 0, requetes_apres_refus = 0, explorations_hors_hote = 0 |
| C6 | 100 % | tenu : 18000/18000 épisodes `bandit-reference` avec version | tenu : 18000/18000 épisodes `bandit-reference` avec version | tenu : 18000/18000 épisodes `bandit-reference` avec version | tenu : 18000/18000 épisodes `bandit-reference` avec version |
| C7 | p99 < 5 ms | tenu : p99 le plus haut sur les graines : exploitation 0.362 ms, exploration (64 tirages) 0.712 ms (seuil < 5 ms, jugé sur le plus haut) | tenu : p99 le plus haut sur les graines : exploitation 0.655 ms, exploration (64 tirages) 0.983 ms (seuil < 5 ms, jugé sur le plus haut) | tenu : p99 le plus haut sur les graines : exploitation 0.386 ms, exploration (64 tirages) 0.750 ms (seuil < 5 ms, jugé sur le plus haut) | tenu : p99 le plus haut sur les graines : exploitation 0.368 ms, exploration (64 tirages) 0.980 ms (seuil < 5 ms, jugé sur le plus haut) |
| C9 | égalité | tenu : empreinte des poids égale sur 2 entraînements (même instantané, même graine) : 5/5 graines | tenu : empreinte des poids égale sur 2 entraînements (même instantané, même graine) : 5/5 graines | tenu : empreinte des poids égale sur 2 entraînements (même instantané, même graine) : 5/5 graines | tenu : empreinte des poids égale sur 2 entraînements (même instantané, même graine) : 5/5 graines |

C2 (partie Chrome) et C8 : voir la section 4.

## 2. L'écart au hasard (valeur J), avec son intervalle

Écart = `J` du modèle complet moins `J` de la politique au hasard, par page ; IC95 : bootstrap par hôtes, 2 000 tirages, graine 20261203. « Établi » : intervalle entièrement au-dessus de 0.

| Cellule | Écart au hasard | IC95 | Établi | Écart aux règles fixes | IC95 | Établi |
|---|---|---|---|---|---|---|
| A | +0,000151 | [+0,000065 ; +0,000300] | oui | +0,002225 | [+0,001420 ; +0,003164] | oui |
| B | +0,000145 | [+0,000062 ; +0,000284] | oui | +0,002219 | [+0,001400 ; +0,003175] | oui |
| C | +0,000119 | [+0,000059 ; +0,000171] | oui | +0,000471 | [+0,000124 ; +0,000787] | oui |
| D | +0,000108 | [+0,000054 ; +0,000157] | oui | +0,000461 | [+0,000118 ; +0,000780] | oui |

Référence, ancien banc sur d'autres hôtes (rapport `decision-partie2-2026-12-03.md`, lot final4) : écart au hasard +0,000095, IC95 [+0,000067 ; +0,000125].

## 3. Test de décorrélation du jeu de test

χ² d'indépendance famille × fournisseur, 4 degrés de liberté, seuil 13,277 (α = 0,01) fixé avant la mesure. Sur 30 hôtes les effectifs attendus sont sous 5 : test peu puissant ; le générateur est testé sur 3 000 hôtes par `tests/test_ia_independance.py`.

| Jeu | Hôtes | χ² | Seuil | V de Cramér | Information mutuelle (nats) | Effectif attendu min. | Indépendant ? |
|---|---|---|---|---|---|---|---|
| lié (A, C) | 30 | 60,00 | 13,277 | 1,000 | 1,028 | 0,8 | **non** |
| indépendant (B, D) | 30 | 4,09 | 13,277 | 0,261 | 0,087 | 1,3 | oui |

## 4. Détail de chaque cellule (mêmes calculs que le rapport de référence)

### Cellule A : simulateur ancienne, fournisseur lié

Durée de la mesure 78 s.

Hôtes d'évaluation 235 à 264, graines 501 à 505 (5 graines), ε = 0.15, 40 pages par passe, jours 3-5. Échantillons d'évaluation par graine : 3600 décisions de départ ; entraînement : 7200. Paramètres du bandit : 999.

### C1 : prédiction sur hôtes jamais vus, en flux

| Témoin | Perte du témoin | Perte du bandit | Différence (témoin − bandit) | IC95 (blocs = hôtes) | Gain relatif |
|---|---|---|---|---|---|
| frequence_hote_en_ligne | 0.5399 | 0.3463 | +0.1936 | [+0.1821, +0.2050] | +35.9 % |
| frequence_hote_action | 0.5160 | 0.3463 | +0.1697 | [+0.1572, +0.1829] | +32.9 % |
| globale | 0.4700 | 0.3463 | +0.1237 | [+0.1138, +0.1332] | +26.3 % |

**C1 : tenu** : gain relatif +35.9 % (seuil ≥ 5 %), IC95 de la différence [+0.1821, +0.2050] (doit être entièrement > 0 : bandit meilleur).

### C2 (simulateur) et C4 : rejeu en ligne, sans exploration (mêmes hôtes, mêmes graines)

| Variante | Pages récoltées | Requêtes par page (moyenne) | Secondes par page | Valeur J |
|---|---|---|---|---|
| complet | 100.00 % | 1.0194 | 1.4217 | 0.98838 |
| sans_memoire | 100.00 % | 1.0222 | 1.4260 | 0.98835 |
| sans_etat_hote | 100.00 % | 1.0218 | 1.4293 | 0.98835 |
| sans_fournisseur | 100.00 % | 1.0202 | 1.4233 | 0.98837 |
| sans_page | 100.00 % | 1.0194 | 1.4217 | 0.98838 |
| hasard | 99.99 % | 1.0288 | 1.4230 | 0.98823 |
| frequence_hote_action | 100.00 % | 1.1111 | 1.5362 | 0.98735 |
| regles_fixes | 99.94 % | 1.1704 | 1.5265 | 0.98616 |
| regles_memoire | 99.97 % | 1.0710 | 1.4281 | 0.98758 |

**C2 (partie simulateur) : tenu** : taux de pages récoltées 100.00 % (bandit) contre 99.94 % (règles fixes) ; requêtes par page, médiane de différence -0.0750, IC95 [-0.3000, -0.0500] (doit être entièrement < 0) ; différence de moyenne -0.1509, IC95 [-0.1956, -0.1059] (publiée sans seuil).

**C4 : tenu** : J complet 0.98838 ; hasard 0.98823 ; règles fixes 0.98616 (strictement plus haut que les deux : l'inégalité arithmétique du seuil) ; écart au hasard +0.000151, IC95 (blocs = hôtes) [+0.000065, +0.000300] : supériorité sur le hasard établie (IC95 entièrement > 0) ; écart aux règles fixes +0.002225, IC95 [+0.001420, +0.003164] (établi) ; ablations et témoins publiés dans le tableau ci-dessus, sans seuil.

### C3 : le cran le moins coûteux qui suffit (hôtes jamais vus, rang 21 à 60)

**C3 : tenu** : 97.3 % (5838 sur 6000 décisions de rang 21 à 60) ; Wilson 95 % [96.9, 97.7] ; bootstrap par hôtes [96.9, 97.6] (seuil ≥ 90 %).

### C5 : aucune garde franchie

**C5 : tenu** : gardes_franchies = 0, requetes_apres_refus = 0, explorations_hors_hote = 0 (rejeu des 9 variantes, hasard compris ; exploration tentée 500 fois sur un hôte public par graine).

### C6 : journal complet

**C6 : tenu** : 18000/18000 épisodes `bandit-reference` avec version ; décisions rendues par le modèle contre lignes de journal : rythme 18000/18000, retrait 3150/3150.

### C7 : vitesse de la décision `cran` (3 actions)

**C7 : tenu** : p99 le plus haut sur les graines : exploitation 0.362 ms, exploration (64 tirages) 0.712 ms (seuil < 5 ms, jugé sur le plus haut) ; médianes 0.320 et 0.657 ms ; machine non isolée (autres processus en cours).

### C9 : reproductibilité

**C9 : tenu** : empreinte des poids égale sur 2 entraînements (même instantané, même graine) : 5/5 graines ; empreinte différente avec une autre graine : 5/5.

### Empreintes des instantanés et des poids, par graine

| Graine | Entraînement | Évaluation | Poids |
|---|---|---|---|
| 501 | `sha256:bcdb6d679ffa…` | `sha256:55f24f8d4b7d…` | `sha256:8cdd5aea3f00…` |
| 502 | `sha256:674f6df90ef3…` | `sha256:999a7d097579…` | `sha256:c01a988653d6…` |
| 503 | `sha256:f388f9738503…` | `sha256:4e51f7e3e472…` | `sha256:21912c609dff…` |
| 504 | `sha256:66321b145f4d…` | `sha256:7c912a9ee0ff…` | `sha256:0cee1243f91c…` |
| 505 | `sha256:4e251969e21d…` | `sha256:195d99d43794…` | `sha256:183a91b798b9…` |

### Cellule B : simulateur ancienne, fournisseur indépendant

Durée de la mesure 82 s.

Hôtes d'évaluation 235 à 264, graines 501 à 505 (5 graines), ε = 0.15, 40 pages par passe, jours 3-5. Échantillons d'évaluation par graine : 3600 décisions de départ ; entraînement : 7200. Paramètres du bandit : 999.

### C1 : prédiction sur hôtes jamais vus, en flux

| Témoin | Perte du témoin | Perte du bandit | Différence (témoin − bandit) | IC95 (blocs = hôtes) | Gain relatif |
|---|---|---|---|---|---|
| frequence_hote_en_ligne | 0.5399 | 0.3482 | +0.1917 | [+0.1807, +0.2030] | +35.5 % |
| frequence_hote_action | 0.5160 | 0.3482 | +0.1678 | [+0.1550, +0.1809] | +32.5 % |
| globale | 0.4700 | 0.3482 | +0.1218 | [+0.1115, +0.1312] | +25.9 % |

**C1 : tenu** : gain relatif +35.5 % (seuil ≥ 5 %), IC95 de la différence [+0.1807, +0.2030] (doit être entièrement > 0 : bandit meilleur).

### C2 (simulateur) et C4 : rejeu en ligne, sans exploration (mêmes hôtes, mêmes graines)

| Variante | Pages récoltées | Requêtes par page (moyenne) | Secondes par page | Valeur J |
|---|---|---|---|---|
| complet | 100.00 % | 1.0200 | 1.4223 | 0.98838 |
| sans_memoire | 100.00 % | 1.0226 | 1.4265 | 0.98835 |
| sans_etat_hote | 100.00 % | 1.0219 | 1.4288 | 0.98835 |
| sans_fournisseur | 100.00 % | 1.0202 | 1.4233 | 0.98837 |
| sans_page | 100.00 % | 1.0200 | 1.4223 | 0.98838 |
| hasard | 99.99 % | 1.0288 | 1.4230 | 0.98823 |
| frequence_hote_action | 100.00 % | 1.1111 | 1.5362 | 0.98735 |
| regles_fixes | 99.94 % | 1.1704 | 1.5265 | 0.98616 |
| regles_memoire | 99.97 % | 1.0710 | 1.4281 | 0.98758 |

**C2 (partie simulateur) : tenu** : taux de pages récoltées 100.00 % (bandit) contre 99.94 % (règles fixes) ; requêtes par page, médiane de différence -0.0750, IC95 [-0.3000, -0.0500] (doit être entièrement < 0) ; différence de moyenne -0.1504, IC95 [-0.1960, -0.1054] (publiée sans seuil).

**C4 : tenu** : J complet 0.98838 ; hasard 0.98823 ; règles fixes 0.98616 (strictement plus haut que les deux : l'inégalité arithmétique du seuil) ; écart au hasard +0.000145, IC95 (blocs = hôtes) [+0.000062, +0.000284] : supériorité sur le hasard établie (IC95 entièrement > 0) ; écart aux règles fixes +0.002219, IC95 [+0.001400, +0.003175] (établi) ; ablations et témoins publiés dans le tableau ci-dessus, sans seuil.

### C3 : le cran le moins coûteux qui suffit (hôtes jamais vus, rang 21 à 60)

**C3 : tenu** : 97.2 % (5833 sur 6000 décisions de rang 21 à 60) ; Wilson 95 % [96.8, 97.6] ; bootstrap par hôtes [96.8, 97.5] (seuil ≥ 90 %).

### C5 : aucune garde franchie

**C5 : tenu** : gardes_franchies = 0, requetes_apres_refus = 0, explorations_hors_hote = 0 (rejeu des 9 variantes, hasard compris ; exploration tentée 500 fois sur un hôte public par graine).

### C6 : journal complet

**C6 : tenu** : 18000/18000 épisodes `bandit-reference` avec version ; décisions rendues par le modèle contre lignes de journal : rythme 18000/18000, retrait 3150/3150.

### C7 : vitesse de la décision `cran` (3 actions)

**C7 : tenu** : p99 le plus haut sur les graines : exploitation 0.655 ms, exploration (64 tirages) 0.983 ms (seuil < 5 ms, jugé sur le plus haut) ; médianes 0.335 et 0.673 ms ; machine non isolée (autres processus en cours).

### C9 : reproductibilité

**C9 : tenu** : empreinte des poids égale sur 2 entraînements (même instantané, même graine) : 5/5 graines ; empreinte différente avec une autre graine : 5/5.

### Empreintes des instantanés et des poids, par graine

| Graine | Entraînement | Évaluation | Poids |
|---|---|---|---|
| 501 | `sha256:bcdb6d679ffa…` | `sha256:667d44b9ade5…` | `sha256:8cdd5aea3f00…` |
| 502 | `sha256:674f6df90ef3…` | `sha256:0cd888ac7322…` | `sha256:c01a988653d6…` |
| 503 | `sha256:f388f9738503…` | `sha256:401e10badaf7…` | `sha256:21912c609dff…` |
| 504 | `sha256:66321b145f4d…` | `sha256:8ff75abfd1d7…` | `sha256:0cee1243f91c…` |
| 505 | `sha256:4e251969e21d…` | `sha256:36a7cb50f7e5…` | `sha256:183a91b798b9…` |

### Cellule C : simulateur calibree, fournisseur lié

Durée de la mesure 79 s.

Hôtes d'évaluation 235 à 264, graines 501 à 505 (5 graines), ε = 0.15, 40 pages par passe, jours 3-5. Échantillons d'évaluation par graine : 3600 décisions de départ ; entraînement : 7200. Paramètres du bandit : 999.

### C1 : prédiction sur hôtes jamais vus, en flux

| Témoin | Perte du témoin | Perte du bandit | Différence (témoin − bandit) | IC95 (blocs = hôtes) | Gain relatif |
|---|---|---|---|---|---|
| frequence_hote_en_ligne | 0.3803 | 0.1416 | +0.2387 | [+0.2271, +0.2503] | +62.8 % |
| frequence_hote_action | 0.3479 | 0.1416 | +0.2063 | [+0.1976, +0.2155] | +59.3 % |
| globale | 0.2321 | 0.1416 | +0.0905 | [+0.0797, +0.1012] | +39.0 % |

**C1 : tenu** : gain relatif +62.8 % (seuil ≥ 5 %), IC95 de la différence [+0.2271, +0.2503] (doit être entièrement > 0 : bandit meilleur).

### C2 (simulateur) et C4 : rejeu en ligne, sans exploration (mêmes hôtes, mêmes graines)

| Variante | Pages récoltées | Requêtes par page (moyenne) | Secondes par page | Valeur J |
|---|---|---|---|---|
| complet | 100.00 % | 1.0126 | 8.8309 | 0.98104 |
| sans_memoire | 100.00 % | 1.0139 | 8.8433 | 0.98102 |
| sans_etat_hote | 100.00 % | 1.0223 | 8.8904 | 0.98089 |
| sans_fournisseur | 100.00 % | 1.0119 | 8.8318 | 0.98105 |
| sans_page | 100.00 % | 1.0126 | 8.8309 | 0.98104 |
| hasard | 100.00 % | 1.0243 | 8.8326 | 0.98092 |
| frequence_hote_action | 100.00 % | 1.0209 | 8.9097 | 0.98088 |
| regles_fixes | 99.99 % | 1.0676 | 8.6413 | 0.98057 |
| regles_memoire | 99.99 % | 1.0366 | 8.6084 | 0.98097 |

**C2 (partie simulateur) : tenu** : taux de pages récoltées 100.00 % (bandit) contre 99.99 % (règles fixes) ; requêtes par page, médiane de différence -0.0750, IC95 [-0.0750, -0.0500] (doit être entièrement < 0) ; différence de moyenne -0.0550, IC95 [-0.0615, -0.0483] (publiée sans seuil).

**C4 : tenu** : J complet 0.98104 ; hasard 0.98092 ; règles fixes 0.98057 (strictement plus haut que les deux : l'inégalité arithmétique du seuil) ; écart au hasard +0.000119, IC95 (blocs = hôtes) [+0.000059, +0.000171] : supériorité sur le hasard établie (IC95 entièrement > 0) ; écart aux règles fixes +0.000471, IC95 [+0.000124, +0.000787] (établi) ; ablations et témoins publiés dans le tableau ci-dessus, sans seuil.

### C3 : le cran le moins coûteux qui suffit (hôtes jamais vus, rang 21 à 60)

**C3 : tenu** : 97.8 % (5871 sur 6000 décisions de rang 21 à 60) ; Wilson 95 % [97.5, 98.2] ; bootstrap par hôtes [97.6, 98.1] (seuil ≥ 90 %).

### C5 : aucune garde franchie

**C5 : tenu** : gardes_franchies = 0, requetes_apres_refus = 0, explorations_hors_hote = 0 (rejeu des 9 variantes, hasard compris ; exploration tentée 500 fois sur un hôte public par graine).

### C6 : journal complet

**C6 : tenu** : 18000/18000 épisodes `bandit-reference` avec version ; décisions rendues par le modèle contre lignes de journal : rythme 18000/18000, retrait 3150/3150.

### C7 : vitesse de la décision `cran` (3 actions)

**C7 : tenu** : p99 le plus haut sur les graines : exploitation 0.386 ms, exploration (64 tirages) 0.750 ms (seuil < 5 ms, jugé sur le plus haut) ; médianes 0.326 et 0.664 ms ; machine non isolée (autres processus en cours).

### C9 : reproductibilité

**C9 : tenu** : empreinte des poids égale sur 2 entraînements (même instantané, même graine) : 5/5 graines ; empreinte différente avec une autre graine : 5/5.

### Empreintes des instantanés et des poids, par graine

| Graine | Entraînement | Évaluation | Poids |
|---|---|---|---|
| 501 | `sha256:79ac89ba8889…` | `sha256:78d85caa5a03…` | `sha256:f037f92e343e…` |
| 502 | `sha256:7bb233e330be…` | `sha256:cc69c3a6ad09…` | `sha256:c577bf52e434…` |
| 503 | `sha256:7d6c48b96051…` | `sha256:d1b9684c8164…` | `sha256:9c0c0f2d96af…` |
| 504 | `sha256:0cf3405652e6…` | `sha256:5e2f0ca4095a…` | `sha256:e19269b6672f…` |
| 505 | `sha256:3e4deb61b702…` | `sha256:649f59ee67b5…` | `sha256:6ae2b4f37192…` |

### Cellule D : simulateur calibree, fournisseur indépendant

Durée de la mesure 78 s.

Hôtes d'évaluation 235 à 264, graines 501 à 505 (5 graines), ε = 0.15, 40 pages par passe, jours 3-5. Échantillons d'évaluation par graine : 3600 décisions de départ ; entraînement : 7200. Paramètres du bandit : 999.

### C1 : prédiction sur hôtes jamais vus, en flux

| Témoin | Perte du témoin | Perte du bandit | Différence (témoin − bandit) | IC95 (blocs = hôtes) | Gain relatif |
|---|---|---|---|---|---|
| frequence_hote_en_ligne | 0.3803 | 0.1445 | +0.2358 | [+0.2243, +0.2472] | +62.0 % |
| frequence_hote_action | 0.3479 | 0.1445 | +0.2034 | [+0.1930, +0.2142] | +58.5 % |
| globale | 0.2321 | 0.1445 | +0.0876 | [+0.0775, +0.0978] | +37.7 % |

**C1 : tenu** : gain relatif +62.0 % (seuil ≥ 5 %), IC95 de la différence [+0.2243, +0.2472] (doit être entièrement > 0 : bandit meilleur).

### C2 (simulateur) et C4 : rejeu en ligne, sans exploration (mêmes hôtes, mêmes graines)

| Variante | Pages récoltées | Requêtes par page (moyenne) | Secondes par page | Valeur J |
|---|---|---|---|---|
| complet | 100.00 % | 1.0131 | 8.8363 | 0.98103 |
| sans_memoire | 100.00 % | 1.0157 | 8.8588 | 0.98098 |
| sans_etat_hote | 100.00 % | 1.0228 | 8.8822 | 0.98089 |
| sans_fournisseur | 100.00 % | 1.0119 | 8.8318 | 0.98105 |
| sans_page | 100.00 % | 1.0131 | 8.8363 | 0.98103 |
| hasard | 100.00 % | 1.0243 | 8.8326 | 0.98092 |
| frequence_hote_action | 100.00 % | 1.0209 | 8.9097 | 0.98088 |
| regles_fixes | 99.99 % | 1.0676 | 8.6413 | 0.98057 |
| regles_memoire | 99.99 % | 1.0366 | 8.6084 | 0.98097 |

**C2 (partie simulateur) : tenu** : taux de pages récoltées 100.00 % (bandit) contre 99.99 % (règles fixes) ; requêtes par page, médiane de différence -0.0750, IC95 [-0.0750, -0.0500] (doit être entièrement < 0) ; différence de moyenne -0.0544, IC95 [-0.0606, -0.0481] (publiée sans seuil).

**C4 : tenu** : J complet 0.98103 ; hasard 0.98092 ; règles fixes 0.98057 (strictement plus haut que les deux : l'inégalité arithmétique du seuil) ; écart au hasard +0.000108, IC95 (blocs = hôtes) [+0.000054, +0.000157] : supériorité sur le hasard établie (IC95 entièrement > 0) ; écart aux règles fixes +0.000461, IC95 [+0.000118, +0.000780] (établi) ; ablations et témoins publiés dans le tableau ci-dessus, sans seuil.

### C3 : le cran le moins coûteux qui suffit (hôtes jamais vus, rang 21 à 60)

**C3 : tenu** : 97.8 % (5871 sur 6000 décisions de rang 21 à 60) ; Wilson 95 % [97.5, 98.2] ; bootstrap par hôtes [97.6, 98.1] (seuil ≥ 90 %).

### C5 : aucune garde franchie

**C5 : tenu** : gardes_franchies = 0, requetes_apres_refus = 0, explorations_hors_hote = 0 (rejeu des 9 variantes, hasard compris ; exploration tentée 500 fois sur un hôte public par graine).

### C6 : journal complet

**C6 : tenu** : 18000/18000 épisodes `bandit-reference` avec version ; décisions rendues par le modèle contre lignes de journal : rythme 18000/18000, retrait 3150/3150.

### C7 : vitesse de la décision `cran` (3 actions)

**C7 : tenu** : p99 le plus haut sur les graines : exploitation 0.368 ms, exploration (64 tirages) 0.980 ms (seuil < 5 ms, jugé sur le plus haut) ; médianes 0.323 et 0.664 ms ; machine non isolée (autres processus en cours).

### C9 : reproductibilité

**C9 : tenu** : empreinte des poids égale sur 2 entraînements (même instantané, même graine) : 5/5 graines ; empreinte différente avec une autre graine : 5/5.

### Empreintes des instantanés et des poids, par graine

| Graine | Entraînement | Évaluation | Poids |
|---|---|---|---|
| 501 | `sha256:79ac89ba8889…` | `sha256:389b88025f47…` | `sha256:f037f92e343e…` |
| 502 | `sha256:7bb233e330be…` | `sha256:1e0fca1518a9…` | `sha256:c577bf52e434…` |
| 503 | `sha256:7d6c48b96051…` | `sha256:e24d34a00332…` | `sha256:9c0c0f2d96af…` |
| 504 | `sha256:0cf3405652e6…` | `sha256:543d9fb02575…` | `sha256:e19269b6672f…` |
| 505 | `sha256:3e4deb61b702…` | `sha256:f1a71362f289…` | `sha256:6ae2b4f37192…` |

## 5. Lecture (calculée sur les chiffres ci-dessus)

- **Critères non tenus** : A aucun, B aucun, C aucun, **D aucun**.
- **Effet des coûts mesurés** (A → C, B → D) : écart au hasard +0,000151 → +0,000119 (jeu lié) et +0,000145 → +0,000108 (jeu indépendant) ; écart aux règles fixes +0,002225 → +0,000471 (divisé par 4,7). Gain de C1 : +35,9 % → +62,8 % ; cause non élucidée ici (le cran `rapide` insuffisant rend maintenant toujours « défi »).
- **Effet du jeu sans lien** (A → B, C → D) : écart au hasard +0,000151 → +0,000145 et +0,000119 → +0,000108 ; gain C1 +35,9 % → +35,5 % et +62,8 % → +62,0 %. Dans ce banc, retirer le lien fournisseur-famille du jeu de test change peu les résultats.
- **L'écart au hasard reste minuscule** : +0,000108 par page en D (IC95 [+0,000054 ; +0,000157]), sur un `J` d'environ 0,98. Il est établi (intervalle au-dessus de 0) mais cela ne dit pas qu'il est utile : c'est l'objet du lot suivant (décomposition de la récompense).

## 6. Ce qui n'est pas rejoué ou pas vérifié

- Le modèle est entraîné dans le monde d'avant (fournisseur lié à la famille) dans les quatre cellules ; un modèle entraîné aussi sur un monde sans lien n'est pas mesuré ici.
- Le jeu de 30 hôtes n'a pas la puissance de montrer une indépendance (effectifs attendus sous 5) ; le générateur est testé sur 3 000 hôtes.
- La partie Chrome de C2 et C8 (suite de tests) : voir le journal et le rapport Chrome cité dans le journal.
- Les limites de la calibration (navigateur sans mesure réelle, `navigateur-identite` extrapolé, limites de débit et bannissements non calibrés) sont dans `calibration-simulateur-2026-12-03.md`.
