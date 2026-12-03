# Essai de référence : décision apprise, partie 2 (2026-12-03)

Document **écrit par les scripts de mesure** (`scripts/mesure_decision_hors_ligne.py`, `scripts/mesure_decision.py`),
une section chacun : les chiffres ne sont pas retouchés à la main. Critères et seuils : `docs/ia/objectifs-et-metriques-v2.md`
(écrits avant toute mesure, jamais changés après). Un critère non tenu s'écrit « non tenu » avec son chiffre.

<!-- debut:chrome_calibre -->
## Mesure avec le vrai moteur et un vrai Chrome (faux site à hôtes simulés), 2026-12-03

Commit 304b75590102 ; 5 unités (un hôte `chrome-NNN.localhost` et une graine chacune, graines 21 à 25) ; période de règles du jour 3 ; 2 lancement(s) ; 3.12.15, Darwin 27.2.0 arm64. Candidat : version `32d4c055b812`, empreinte des poids `sha256:32d4c055b812…`, instantané `chrome-entrainement` (empreinte `sha256:8a94013426c1…`, 7605 épisodes dont 42 du vrai moteur), graine 21.

Trois passes par unité, chacune dans un état de site neuf, `--sans-cache`, moteur `auto`, une identité : `regles_fixes` (apprentissage de la mémoire), `regles_memoire` (`--cerveau`), `bandit` (`--cerveau` et le candidat actif du registre de test). **Les durées, le processeur et la mémoire sont indicatifs** (machine non isolée) ; les comptes de requêtes et de pages valent.

| Passe | Pages récoltées | Requêtes par page (médiane) | Requêtes par page (moyenne) | Montées évitables (M1) | Secondes | CPU (s) | Pic mémoire (Mo) |
|---|---|---|---|---|---|---|---|
| regles_fixes | 100.0 % | 1.600 | 1.619 | 8 | 43 | 20 | 1464 |
| regles_memoire | 100.0 % | 1.167 | 1.283 | 0 | 21 | 14 | 1466 |
| bandit | 100.0 % | 1.167 | 1.283 | 0 | 20 | 14 | 1472 |

Différences bandit − règles fixes, unité par unité :

| Unité | Requêtes par page | Taux de pages récoltées |
|---|---|---|
| chrome-000-g21 | -0.583 | +0.0 points |
| chrome-001-g22 | -0.300 | +0.0 points |
| chrome-002-g23 | -0.182 | +0.0 points |
| chrome-003-g24 | -0.433 | +0.0 points |
| chrome-004-g25 | -0.182 | +0.0 points |

**C2 (partie Chrome réel) : tenu** : taux du bandit 100.0 % contre 100.0 % pour les règles fixes (≥ : tenu) ; requêtes par page médianes 1.167 contre 1.600 (strictement plus basses : tenu). Cinq unités ne donnent pas d'intervalle de bootstrap : le critère se lit sur les médianes et sur les différences ci-dessus.

Journal du bandit sur le vrai moteur : 45 épisodes écrits par `bandit-reference`, 0 sans `version_politique` ; gardes franchies 0 (décisions invalides 0, multiplicateurs sous 1 : 0).

### Calibration des coûts du simulateur (tableau daté 2026-12-03)

Secondes réelles par tentative et par cran sur ces passes (Chrome réel), contre les constantes du simulateur. Elles préparent une version 3 des objectifs ; **la version 2 n'est pas retouchée**.

| Cran | Tentatives mesurées | Secondes réelles par tentative | Constante du simulateur |
|---|---|---|---|
| navigateur | 47 | 0.026 | 1.2 |
| navigateur-identite | 80 | 0.024 | 1.4 |
| rapide | 13 | 0.001 | 0.05 |

<!-- fin:chrome_calibre -->

