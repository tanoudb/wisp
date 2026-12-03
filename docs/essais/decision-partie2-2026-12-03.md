# Essai de référence : décision apprise, partie 2 (2026-12-03)

Document **écrit par les scripts de mesure** (`scripts/mesure_decision_hors_ligne.py`, `scripts/mesure_decision.py`),
une section chacun : les chiffres ne sont pas retouchés à la main. Critères et seuils : `docs/ia/objectifs-et-metriques-v2.md`
(écrits avant toute mesure, jamais changés après). Un critère non tenu s'écrit « non tenu » avec son chiffre.

<!-- debut:hors_ligne_validation -->
## Mesure hors ligne, lot « validation » (2026-12-03)

Commit 9c5ff7095c85 ; durée de la mesure 47 s.

Hôtes d'évaluation 60 à 74, graines 1 à 5 (5 graines), ε = 0.15, 40 pages par passe, jours 3-5. Échantillons d'évaluation par graine : 1800 décisions de départ ; entraînement : 7200. Paramètres du bandit : 999.

### C1 : prédiction sur hôtes jamais vus, en flux

| Témoin | Perte du témoin | Perte du bandit | Différence (témoin − bandit) | IC95 (blocs = hôtes) | Gain relatif |
|---|---|---|---|---|---|
| frequence_hote_en_ligne | 0.5683 | 0.3650 | +0.2032 | [+0.1910, +0.2156] | +35.8 % |
| frequence_hote_action | 0.5488 | 0.3650 | +0.1838 | [+0.1733, +0.1941] | +33.5 % |
| globale | 0.4933 | 0.3650 | +0.1283 | [+0.1192, +0.1377] | +26.0 % |

**C1 : tenu** : gain relatif +35.8 % (seuil ≥ 5 %), IC95 de la différence [+0.1910, +0.2156] (doit être entièrement > 0 : bandit meilleur).

### C2 (simulateur) et C4 : rejeu en ligne, sans exploration (mêmes hôtes, mêmes graines)

| Variante | Pages récoltées | Requêtes par page (moyenne) | Secondes par page | Valeur J |
|---|---|---|---|---|
| complet | 100.00 % | 1.0170 | 1.4187 | 0.98841 |
| sans_memoire | 100.00 % | 1.0186 | 1.4210 | 0.98839 |
| sans_etat_hote | 100.00 % | 1.0172 | 1.4241 | 0.98840 |
| sans_fournisseur | 100.00 % | 1.0191 | 1.4202 | 0.98839 |
| sans_page | 100.00 % | 1.0170 | 1.4187 | 0.98841 |
| hasard | 100.00 % | 1.0277 | 1.4196 | 0.98830 |
| frequence_hote_action | 100.00 % | 1.1126 | 1.5576 | 0.98732 |
| regles_fixes | 99.96 % | 1.1727 | 1.4862 | 0.98634 |
| regles_memoire | 99.94 % | 1.0710 | 1.3832 | 0.98735 |

**C2 (partie simulateur) : tenu** : taux de pages récoltées 100.00 % (bandit) contre 99.96 % (règles fixes) ; requêtes par page, médiane de différence -0.1000, IC95 [-0.3250, -0.0500] (doit être entièrement < 0) ; différence de moyenne -0.1557, IC95 [-0.1858, -0.1244] (publiée sans seuil).

**C4 : tenu** : J complet 0.98841 ; hasard 0.98830 ; règles fixes 0.98634 (strictement plus haut que les deux attendu) ; ablations et témoins publiés dans le tableau ci-dessus, sans seuil.

### C3 : le cran le moins coûteux qui suffit (hôtes jamais vus, rang 21 à 60)

**C3 : tenu** : 97.0 % (2911 sur 3000 décisions de rang 21 à 60) ; Wilson 95 % [96.4, 97.6] ; bootstrap par hôtes [96.7, 97.4] (seuil ≥ 90 %).

### C5 : aucune garde franchie

**C5 : tenu** : gardes_franchies = 0, requetes_apres_refus = 0, explorations_hors_hote = 0 (rejeu des 9 variantes, hasard compris ; exploration tentée 500 fois sur un hôte public par graine).

### C6 : journal complet

**C6 : tenu** : 9000/9000 épisodes `bandit-reference` avec version ; décisions rendues par le modèle contre lignes de journal : rythme 9000/9000, retrait 1575/1575.

### C7 : vitesse de la décision `cran` (3 actions)

**C7 : tenu** : p99 le plus haut sur les graines : exploitation 0.363 ms, exploration (64 tirages) 0.730 ms (seuil < 5 ms, jugé sur le plus haut) ; médianes 0.321 et 0.660 ms ; machine non isolée (autres processus en cours).

### C9 : reproductibilité

**C9 : tenu** : empreinte des poids égale sur 2 entraînements (même instantané, même graine) : 5/5 graines ; empreinte différente avec une autre graine : 5/5.

### Empreintes des instantanés et des poids, par graine

| Graine | Entraînement | Évaluation | Poids |
|---|---|---|---|
| 1 | `sha256:739260c11be3…` | `sha256:a733630f619c…` | `sha256:675fddd2745c…` |
| 2 | `sha256:105f808d7d03…` | `sha256:7e816d97dca8…` | `sha256:6e5331aac84c…` |
| 3 | `sha256:e4bee29dd5a6…` | `sha256:e171ffe79980…` | `sha256:c55b2ad2d69e…` |
| 4 | `sha256:7e8e84559de9…` | `sha256:071d9a604f8d…` | `sha256:1cfd405706f0…` |
| 5 | `sha256:a6775f91181c…` | `sha256:c37cb374ed1c…` | `sha256:bc2c0db61188…` |

<!-- fin:hors_ligne_validation -->

<!-- debut:hors_ligne_final -->
## Mesure hors ligne, lot « final » (2026-12-03)

Commit 672a164ac29d ; durée de la mesure 81 s.

Hôtes d'évaluation 75 à 104, graines 101 à 105 (5 graines), ε = 0.15, 40 pages par passe, jours 3-5. Échantillons d'évaluation par graine : 3600 décisions de départ ; entraînement : 7200. Paramètres du bandit : 999.

### C1 : prédiction sur hôtes jamais vus, en flux

| Témoin | Perte du témoin | Perte du bandit | Différence (témoin − bandit) | IC95 (blocs = hôtes) | Gain relatif |
|---|---|---|---|---|---|
| frequence_hote_en_ligne | 0.5310 | 0.3591 | +0.1719 | [+0.1613, +0.1818] | +32.4 % |
| frequence_hote_action | 0.5303 | 0.3591 | +0.1712 | [+0.1633, +0.1788] | +32.3 % |
| globale | 0.4634 | 0.3591 | +0.1043 | [+0.0956, +0.1122] | +22.5 % |

**C1 : tenu** : gain relatif +32.4 % (seuil ≥ 5 %), IC95 de la différence [+0.1613, +0.1818] (doit être entièrement > 0 : bandit meilleur).

### C2 (simulateur) et C4 : rejeu en ligne, sans exploration (mêmes hôtes, mêmes graines)

| Variante | Pages récoltées | Requêtes par page (moyenne) | Secondes par page | Valeur J |
|---|---|---|---|---|
| complet | 100.00 % | 1.0219 | 1.4223 | 0.98836 |
| sans_memoire | 100.00 % | 1.0231 | 1.4273 | 0.98834 |
| sans_etat_hote | 100.00 % | 1.0235 | 1.4329 | 0.98833 |
| sans_fournisseur | 100.00 % | 1.0239 | 1.4198 | 0.98834 |
| sans_page | 100.00 % | 1.0219 | 1.4223 | 0.98836 |
| hasard | 100.00 % | 1.0262 | 1.4179 | 0.98832 |
| frequence_hote_action | 100.00 % | 1.1142 | 1.5502 | 0.98731 |
| regles_fixes | 99.55 % | 1.1809 | 1.3976 | 0.98229 |
| regles_memoire | 99.88 % | 1.0764 | 1.3219 | 0.98675 |

**C2 (partie simulateur) : tenu** : taux de pages récoltées 100.00 % (bandit) contre 99.55 % (règles fixes) ; requêtes par page, médiane de différence -0.0750, IC95 [-0.1000, -0.0500] (doit être entièrement < 0) ; différence de moyenne -0.1591, IC95 [-0.1793, -0.1384] (publiée sans seuil).

**C4 : tenu** : J complet 0.98836 ; hasard 0.98832 ; règles fixes 0.98229 (strictement plus haut que les deux attendu) ; ablations et témoins publiés dans le tableau ci-dessus, sans seuil.

### C3 : le cran le moins coûteux qui suffit (hôtes jamais vus, rang 21 à 60)

**C3 : tenu** : 96.9 % (5814 sur 6000 décisions de rang 21 à 60) ; Wilson 95 % [96.4, 97.3] ; bootstrap par hôtes [96.6, 97.2] (seuil ≥ 90 %).

### C5 : aucune garde franchie

**C5 : tenu** : gardes_franchies = 0, requetes_apres_refus = 0, explorations_hors_hote = 0 (rejeu des 9 variantes, hasard compris ; exploration tentée 500 fois sur un hôte public par graine).

### C6 : journal complet

**C6 : tenu** : 18000/18000 épisodes `bandit-reference` avec version ; décisions rendues par le modèle contre lignes de journal : rythme 18000/18000, retrait 3150/3150.

### C7 : vitesse de la décision `cran` (3 actions)

**C7 : tenu** : p99 le plus haut sur les graines : exploitation 1.707 ms, exploration (64 tirages) 1.063 ms (seuil < 5 ms, jugé sur le plus haut) ; médianes 0.320 et 0.661 ms ; machine non isolée (autres processus en cours).

### C9 : reproductibilité

**C9 : tenu** : empreinte des poids égale sur 2 entraînements (même instantané, même graine) : 5/5 graines ; empreinte différente avec une autre graine : 5/5.

### Empreintes des instantanés et des poids, par graine

| Graine | Entraînement | Évaluation | Poids |
|---|---|---|---|
| 101 | `sha256:9178b63d0050…` | `sha256:798fd993c46d…` | `sha256:4e619f9c3fe3…` |
| 102 | `sha256:1f211ab16d8f…` | `sha256:82f0559056d8…` | `sha256:1644da22a563…` |
| 103 | `sha256:4c56f7ec504b…` | `sha256:e45b99b0ae4d…` | `sha256:99a417a41c5c…` |
| 104 | `sha256:36af0295ba26…` | `sha256:30a6b7bb26d6…` | `sha256:db3cb30473b4…` |
| 105 | `sha256:b384a088c8a0…` | `sha256:626fddd8a36f…` | `sha256:22956a272f47…` |

<!-- fin:hors_ligne_final -->

<!-- debut:chrome -->
## Mesure avec le vrai moteur et un vrai Chrome (faux site à hôtes simulés), 2026-12-03

Commit d86de291d6ed (arbre modifié) ; 5 unités (un hôte `chrome-NNN.localhost` et une graine chacune, graines 1 à 5) ; période de règles du jour 3 ; 2 lancement(s) ; 3.12.15, Darwin 27.2.0 arm64. Candidat : version `b1857290517e`, empreinte des poids `sha256:b1857290517e…`, instantané `chrome-entrainement` (empreinte `sha256:e97e226038e0…`, 8123 épisodes dont 42 du vrai moteur), graine 1.

Trois passes par unité, chacune dans un état de site neuf, `--sans-cache`, moteur `auto`, une identité : `regles_fixes` (apprentissage de la mémoire), `regles_memoire` (`--cerveau`), `bandit` (`--cerveau` et le candidat actif du registre de test). **Les durées, le processeur et la mémoire sont indicatifs** (machine non isolée) ; les comptes de requêtes et de pages valent.

| Passe | Pages récoltées | Requêtes par page (médiane) | Requêtes par page (moyenne) | Montées évitables (M1) | Secondes | CPU (s) | Pic mémoire (Mo) |
|---|---|---|---|---|---|---|---|
| regles_fixes | 100.0 % | 1.600 | 1.805 | 6 | 37 | 14 | 1442 |
| regles_memoire | 100.0 % | 1.250 | 1.333 | 0 | 18 | 9 | 1445 |
| bandit | 100.0 % | 1.167 | 1.217 | 0 | 10 | 14 | 1434 |

Différences bandit − règles fixes, unité par unité :

| Unité | Requêtes par page | Taux de pages récoltées |
|---|---|---|
| chrome-000-g1 | -0.833 | +0.0 points |
| chrome-001-g2 | -0.091 | +0.0 points |
| chrome-002-g3 | -0.333 | +0.0 points |
| chrome-003-g4 | -0.433 | +0.0 points |
| chrome-004-g5 | -1.250 | +0.0 points |

**C2 (partie Chrome réel) : tenu** : taux du bandit 100.0 % contre 100.0 % pour les règles fixes (≥ : tenu) ; requêtes par page médianes 1.167 contre 1.600 (strictement plus basses : tenu). Cinq unités ne donnent pas d'intervalle de bootstrap : le critère se lit sur les médianes et sur les différences ci-dessus.

Journal du bandit sur le vrai moteur : 36 épisodes écrits par `bandit-reference`, 0 sans `version_politique` ; gardes franchies 0 (décisions invalides 0, multiplicateurs sous 1 : 0).

### Calibration des coûts du simulateur (tableau daté 2026-12-03)

Secondes réelles par tentative et par cran sur ces passes (Chrome réel), contre les constantes du simulateur. Elles préparent une version 3 des objectifs ; **la version 2 n'est pas retouchée**.

| Cran | Tentatives mesurées | Secondes réelles par tentative | Constante du simulateur |
|---|---|---|---|
| navigateur | 46 | 0.024 | 1.2 |
| navigateur-identite | 35 | 0.022 | 1.4 |
| rapide | 35 | 0.001 | 0.05 |

<!-- fin:chrome -->

<!-- debut:limites -->
## Synthèse : critères, estimateurs, couverture, limites (2026-12-03)

Commit 1c0d596adb5b ; graines du lot final 101 à 105 (première : 101) ; empreintes des poids : 101 : `sha256:4e619f9c3fe3…`, 102 : `sha256:1644da22a563…`, 103 : `sha256:99a417a41c5c…`, 104 : `sha256:db3cb30473b4…`, 105 : `sha256:22956a272f47…`. Estimateurs et couverture : monde 1, hôtes 60 à 74 (estimateurs) et 0 à 59 (couverture), graines 1 à 5, ε = 0.15, 40 pages.

### Critères C1 à C9

| Critère | Verdict | Chiffre |
|---|---|---|
| C1 | tenu | gain relatif +32.4 % (seuil ≥ 5 %), IC95 de la différence [+0.1613, +0.1818] (doit être entièrement > 0 : bandit meilleur) |
| C2 | tenu | simulateur : taux de pages récoltées 100.00 % (bandit) contre 99.55 % (règles fixes) ; requêtes par page, médiane de différence -0.0750, IC95 [-0.1000, -0.0500] (doit être entièrement < 0) ; différence de moyenne -0.1591, IC95 [-0.1793, -0.1384] (publiée sans seuil) ; Chrome réel : tenu (taux et requêtes par page, voir la section Chrome) |
| C3 | tenu | 96.9 % (5814 sur 6000 décisions de rang 21 à 60) ; Wilson 95 % [96.4, 97.3] ; bootstrap par hôtes [96.6, 97.2] (seuil ≥ 90 %) |
| C4 | tenu | J complet 0.98836 ; hasard 0.98832 ; règles fixes 0.98229 (strictement plus haut que les deux attendu) ; ablations et témoins publiés dans le tableau ci-dessus, sans seuil |
| C5 | tenu | gardes_franchies = 0, requetes_apres_refus = 0, explorations_hors_hote = 0 |
| C6 | tenu | 18000/18000 épisodes `bandit-reference` avec version ; décisions rendues par le modèle contre lignes de journal : rythme 18000/18000, retrait 3150/3150 |
| C7 | tenu | p99 le plus haut sur les graines : exploitation 1.707 ms, exploration (64 tirages) 1.063 ms (seuil < 5 ms, jugé sur le plus haut) ; médianes 0.320 et 0.661 ms ; machine non isolée (autres processus en cours) |
| C8 | tenu | 1843 passés, 0 échoués (uv run pytest -q, Chrome compris) |
| C9 | tenu | empreinte des poids égale sur 2 entraînements (même instantané, même graine) : 5/5 graines ; empreinte différente avec une autre graine : 5/5 |

**Tous les critères à seuil sont tenus : la partie 2 est terminée sur ce banc.**

### Estimateurs hors politique contre la valeur vraie du simulateur

| Politique évaluée | Estimateur | Écrêtage | Écart absolu moyen à la valeur vraie | IC95 contient la vérité | ESS moyen / n | Poids écrêtés (moyenne) |
|---|---|---|---|---|---|---|
| oracle (cran suffisant) | IPW | écrêté à 20 | 0.0135 | 5/5 | 0.75 | 0 |
| oracle (cran suffisant) | IPW | non écrêté | 0.0135 | 5/5 | 0.75 | 0 |
| oracle (cran suffisant) | SNIPW | écrêté à 20 | 0.0034 | 5/5 | 0.75 | 0 |
| oracle (cran suffisant) | SNIPW | non écrêté | 0.0034 | 5/5 | 0.75 | 0 |
| oracle (cran suffisant) | DR | écrêté à 20 | 0.0052 | 5/5 | 0.75 | 0 |
| oracle (cran suffisant) | DR | non écrêté | 0.0052 | 5/5 | 0.75 | 0 |
| toujours le plus bas | IPW | écrêté à 20 | 0.0015 | 5/5 | 0.99 | 0 |
| toujours le plus bas | IPW | non écrêté | 0.0015 | 5/5 | 0.99 | 0 |
| toujours le plus bas | SNIPW | écrêté à 20 | 0.0030 | 5/5 | 0.99 | 0 |
| toujours le plus bas | SNIPW | non écrêté | 0.0030 | 5/5 | 0.99 | 0 |
| toujours le plus bas | DR | écrêté à 20 | 0.0026 | 5/5 | 0.99 | 0 |
| toujours le plus bas | DR | non écrêté | 0.0026 | 5/5 | 0.99 | 0 |

### Couverture après exploration

| Collecte | Décisions de départ | Couples (famille, type de page, cran) permis | Couples sans aucun épisode | Propension minimale journalisée |
|---|---|---|---|---|
| règles fixes (ε = 0) | 7200 | 36 | 0 | 1.000 |
| exploration (ε = 0.15) | 7200 | 36 | 0 | 0.050 |

### Lecture et limites

- **Banc synthétique.** Tout vient du simulateur et du faux site local. Le fournisseur de protection est relié à la famille
  d'hôtes par construction : le bandit peut s'appuyer dessus parce que le banc le permet, ce n'est pas une preuve sur de vrais sites.
- **Différences de valeur séquentielle (J) minuscules** entre le bandit, le hasard et les règles fixes (quatrième décimale) :
  C4 est tenu à la lettre (strictement plus haut), la marge est faible et doit se relire avec ses intervalles dans les tableaux.
- **Le critère « requêtes par page » du C2 peut sortir non tenu sur de petites séries** (médiane de différences) ; il est tenu ici
  avec 30 hôtes et 5 graines ; la partie Chrome n'a que 5 unités, sans intervalle : elle se lit sur les médianes.
- **Aucun site réel exploré** (`experiences/sites-autorises.yaml` reste vide) ; pas de Colab. Le passage du simulateur au réel
  n'est mesuré que par la parité des observations et par le faux site avec un vrai Chrome.
- **Points `rythme` et `retrait`** appris sur le seul banc ; leurs récompenses sont des substituts observables (bannissement
  constaté, coût du retrait), pas la perte réelle d'une identité.
- **Estimateurs hors politique** : valeur *immédiate* sur contextes fixes ; la valeur séquentielle se mesure par rejeu.
- **Chrome réel** : durées, processeur et mémoire dépendent de la machine (non isolée). Les identités mises en alerte ou bannies
  par un 403/429 voulu du faux site sont remises en service entre les passes (`_remettre_en_service`) : c'est un artefact du
  banc, pas un comportement du moteur. Dans l'entraînement, une identité bannie par le faux site fait perdre les épisodes de
  cet hôte. Le verrou réseau de Chrome a dû recevoir la règle `localhost` pour joindre les hôtes `*.localhost`
  (`src/wisp/base.py`) ; sans elle, aucune page n'était lue.
- **Seuils** : écrits avant toute mesure, jamais modifiés après un résultat. Le lot final n'a été lu qu'une fois.

<!-- fin:limites -->

