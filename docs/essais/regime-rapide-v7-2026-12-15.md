# Régime rapide — mesures du 2026-12-15 (protocole v7)

Mesure du banc `scripts/mesure_regime_v7.py`, protocole écrit d'avance
(`docs/ia/objectifs-et-metriques-v7.md`), conduit par `docs/regles.md` (« Conduite / régime rapide »).

## Jeu (écrit d'avance, le même pour les deux jeux et tous les bras)

- **60 hôtes de test** `hote-1200.localhost` à `hote-1259.localhost`, tirés sur l'empreinte du gel C5
  (`docs/essais/gel-c5-2026-12-03.json`, `generer_hotes_apres_gel`, fournisseur indépendant).
- **3 jours**, **40 pages par passe et par hôte**, `--pages-max 40`,
  fenêtre de 40 pages tirée par les graines 801 à 808 (un huitième des hôtes par graine),
  **appariement par hôte**, IC 95 % par bootstrap (2 000 tirages, graine 20261213).
- **Faux site** : structure `suivie` (80 listes, fiches et zones, lien `a.suivante` vers la
  page de même type qui suit), **latence par page 0.25 s** sur chaque hôte simulé,
  moteur `http`, `concurrence 8`, rythme `libre`, `robots.txt` ignoré,
  mémoire des sites isolée par bras.
- **Chaque hôte** : sa chaîne est le premier type rendu en HTTP simple au jour 0 (`liste`, `fiche`, `zone`).
- **Jeu A (suite devinée, plafond 4)** : la recette part de la seule page `s` de la chaîne et ne suit que le
  lien `a.suivante` ; les 39 pages suivantes s'obtiennent par la lecture d'avance (`LECTURE_AVANCE_MAX`
  pages d'avance, 4 contre 7 à largeur 8).
- **Jeu B (sitemap, plafond 5)** : la recette part du sitemap de l'hôte (`/sm/suite-<type>-<debut>.xml` : les
  40 pages de la chaîne, puis 960 adresses de remplissage, 1 000 en tout), sans règle `suivre` ; la borne de
  mise en file vaut `SITEMAP_FACTEUR_PAGES × 40` = 400 contre 800.
- **Témoin** : les plafonds d'aujourd'hui, aucun changement ; **changement** : le seul plafond du bras,
  appliqué dans le processus de la mesure (aucun fichier touché par la mesure).

## Résultats

| plafond | jeu | changement | vitesse | s/page | défis | 403 | limites | exactitude | verdict |
|---|---|---|---|---|---|---|---|---|---|
| 4 | A | wisp.parcours.LECTURE_AVANCE_MAX 4 → 8 | 0.85 | 1.179 | 0.00 % | 0.00 % | 7.2 | 48.9 % | **gardé** |
| 5 | B | wisp.parcours.SITEMAP_FACTEUR_PAGES 10 → 20 | 1.60 | 0.625 | 0.00 % | 0.00 % | 14.4 | 48.9 % | **non démontré** |

## Témoins (plafonds d'aujourd'hui)

### Jeu A — suite devinée

- 180 passes (60 hôtes × 3 jours) en 1217.9 s.
- Vitesse médiane 0.88 pages/s ; secondes par page médiane 1.138 ; p95 1.722.
- Défis 0.00 % ; 403 0.00 % ; limites 6.8 par hôte ; exactitude 48.9 %.

### Jeu B — sitemap

- 180 passes (60 hôtes × 3 jours) en 978.3 s.
- Vitesse médiane 1.56 pages/s ; secondes par page médiane 0.642 ; p95 0.812.
- Défis 0.00 % ; 403 0.00 % ; limites 14.3 par hôte ; exactitude 48.9 %.


## Détail par plafond

### Plafond 4 — wisp.parcours.LECTURE_AVANCE_MAX 4 → 8 (jeu A, suite devinée)

- Écart de vitesse (changement − témoin) : +2.191 pages/s, IC 95 % [+1.505 ; +2.914], 60 hôtes appariés.
- Écart de défis : +0.000 point [+0.000 ; +0.000] ; 403 : +0.000 point [+0.000 ; +0.000] ; exactitude : +0.000 point [+0.000 ; +0.000].
- Verdict : **gardé** (gain : True ; sans perte : True ; perte démontrée : False). Durée du bras : 1128.3 s.
- Suite : le plafond passe à demain et le changement est commité.

| hôte | pages | pages/s | s/page | défis | 403 | limites | taux 403 | exactitude |
|---|---|---|---|---|---|---|---|---|
| hote-1200.localhost | 120 | 19.04 | 0.052 | 0 | 0 | 0 | 0.00 % | 100.0 % |
| hote-1201.localhost | 120 | 16.36 | 0.061 | 0 | 0 | 0 | 0.00 % | 100.0 % |
| hote-1202.localhost | 120 | 13.39 | 0.075 | 0 | 0 | 0 | 0.00 % | 100.0 % |
| hote-1203.localhost | 120 | 16.93 | 0.059 | 0 | 0 | 0 | 0.00 % | 100.0 % |
| hote-1204.localhost | 120 | 16.62 | 0.060 | 0 | 0 | 0 | 0.00 % | 100.0 % |
| hote-1205.localhost | 22 | 0.78 | 1.274 | 0 | 0 | 10 | 0.00 % | 15.0 % |
| hote-1206.localhost | 19 | 0.70 | 1.430 | 0 | 0 | 13 | 0.00 % | 10.0 % |
| hote-1207.localhost | 120 | 18.98 | 0.053 | 0 | 0 | 0 | 0.00 % | 100.0 % |
| hote-1208.localhost | 19 | 0.69 | 1.453 | 0 | 0 | 13 | 0.00 % | 10.0 % |
| hote-1209.localhost | 20 | 0.74 | 1.358 | 0 | 0 | 14 | 0.00 % | 10.0 % |
| hote-1210.localhost | 19 | 0.72 | 1.398 | 0 | 0 | 13 | 0.00 % | 10.0 % |
| hote-1211.localhost | 120 | 18.81 | 0.053 | 0 | 0 | 0 | 0.00 % | 100.0 % |
| hote-1212.localhost | 23 | 0.82 | 1.221 | 0 | 0 | 11 | 0.00 % | 15.0 % |
| hote-1213.localhost | 120 | 19.11 | 0.052 | 0 | 0 | 0 | 0.00 % | 100.0 % |
| hote-1214.localhost | 19 | 0.71 | 1.407 | 0 | 0 | 13 | 0.00 % | 10.0 % |
| hote-1215.localhost | 120 | 14.68 | 0.068 | 0 | 0 | 0 | 0.00 % | 100.0 % |
| hote-1216.localhost | 120 | 16.36 | 0.061 | 0 | 0 | 0 | 0.00 % | 100.0 % |
| hote-1217.localhost | 24 | 0.82 | 1.219 | 0 | 0 | 12 | 0.00 % | 15.0 % |
| hote-1218.localhost | 22 | 0.79 | 1.272 | 0 | 0 | 10 | 0.00 % | 15.0 % |
| hote-1219.localhost | 23 | 0.81 | 1.232 | 0 | 0 | 11 | 0.00 % | 15.0 % |
| hote-1220.localhost | 21 | 0.79 | 1.260 | 0 | 0 | 15 | 0.00 % | 10.0 % |
| hote-1221.localhost | 21 | 0.80 | 1.245 | 0 | 0 | 15 | 0.00 % | 10.0 % |
| hote-1222.localhost | 19 | 0.71 | 1.404 | 0 | 0 | 13 | 0.00 % | 10.0 % |
| hote-1223.localhost | 24 | 0.86 | 1.163 | 0 | 0 | 12 | 0.00 % | 15.0 % |
| hote-1224.localhost | 120 | 19.11 | 0.052 | 0 | 0 | 0 | 0.00 % | 100.0 % |
| hote-1225.localhost | 120 | 19.40 | 0.051 | 0 | 0 | 0 | 0.00 % | 100.0 % |
| hote-1226.localhost | 25 | 0.89 | 1.122 | 0 | 0 | 13 | 0.00 % | 15.0 % |
| hote-1227.localhost | 23 | 0.84 | 1.194 | 0 | 0 | 11 | 0.00 % | 15.0 % |
| hote-1228.localhost | 25 | 0.90 | 1.111 | 0 | 0 | 13 | 0.00 % | 15.0 % |
| hote-1229.localhost | 120 | 19.29 | 0.052 | 0 | 0 | 0 | 0.00 % | 100.0 % |
| hote-1230.localhost | 23 | 0.79 | 1.260 | 0 | 0 | 11 | 0.00 % | 15.0 % |
| hote-1231.localhost | 120 | 16.10 | 0.062 | 0 | 0 | 0 | 0.00 % | 100.0 % |
| hote-1232.localhost | 23 | 0.82 | 1.213 | 0 | 0 | 11 | 0.00 % | 15.0 % |
| hote-1233.localhost | 19 | 0.71 | 1.407 | 0 | 0 | 13 | 0.00 % | 10.0 % |
| hote-1234.localhost | 120 | 14.73 | 0.068 | 0 | 0 | 0 | 0.00 % | 100.0 % |
| hote-1235.localhost | 19 | 0.70 | 1.439 | 0 | 0 | 13 | 0.00 % | 10.0 % |
| hote-1236.localhost | 120 | 16.43 | 0.061 | 0 | 0 | 0 | 0.00 % | 100.0 % |
| hote-1237.localhost | 23 | 0.85 | 1.182 | 0 | 0 | 11 | 0.00 % | 15.0 % |
| hote-1238.localhost | 120 | 19.13 | 0.052 | 0 | 0 | 0 | 0.00 % | 100.0 % |
| hote-1239.localhost | 18 | 0.70 | 1.437 | 0 | 0 | 12 | 0.00 % | 10.0 % |
| hote-1240.localhost | 19 | 0.72 | 1.395 | 0 | 0 | 13 | 0.00 % | 10.0 % |
| hote-1241.localhost | 19 | 0.71 | 1.415 | 0 | 0 | 13 | 0.00 % | 10.0 % |
| hote-1242.localhost | 19 | 0.71 | 1.399 | 0 | 0 | 13 | 0.00 % | 10.0 % |
| hote-1243.localhost | 120 | 18.99 | 0.053 | 0 | 0 | 0 | 0.00 % | 100.0 % |
| hote-1244.localhost | 25 | 0.88 | 1.131 | 0 | 0 | 13 | 0.00 % | 15.0 % |
| hote-1245.localhost | 23 | 0.79 | 1.260 | 0 | 0 | 11 | 0.00 % | 15.0 % |
| hote-1246.localhost | 23 | 0.83 | 1.211 | 0 | 0 | 11 | 0.00 % | 15.0 % |
| hote-1247.localhost | 24 | 0.85 | 1.176 | 0 | 0 | 12 | 0.00 % | 15.0 % |
| hote-1248.localhost | 19 | 0.76 | 1.325 | 0 | 0 | 13 | 0.00 % | 10.0 % |
| hote-1249.localhost | 120 | 19.10 | 0.052 | 0 | 0 | 0 | 0.00 % | 100.0 % |
| hote-1250.localhost | 19 | 0.71 | 1.403 | 0 | 0 | 13 | 0.00 % | 10.0 % |
| hote-1251.localhost | 19 | 0.73 | 1.365 | 0 | 0 | 13 | 0.00 % | 10.0 % |
| hote-1252.localhost | 120 | 16.90 | 0.059 | 0 | 0 | 0 | 0.00 % | 100.0 % |
| hote-1253.localhost | 120 | 19.19 | 0.052 | 0 | 0 | 0 | 0.00 % | 100.0 % |
| hote-1254.localhost | 120 | 19.14 | 0.052 | 0 | 0 | 0 | 0.00 % | 100.0 % |
| hote-1255.localhost | 19 | 0.71 | 1.406 | 0 | 0 | 13 | 0.00 % | 10.0 % |
| hote-1256.localhost | 120 | 16.83 | 0.059 | 0 | 0 | 0 | 0.00 % | 100.0 % |
| hote-1257.localhost | 23 | 0.82 | 1.217 | 0 | 0 | 11 | 0.00 % | 15.0 % |
| hote-1258.localhost | 120 | 19.28 | 0.052 | 0 | 0 | 0 | 0.00 % | 100.0 % |
| hote-1259.localhost | 120 | 19.35 | 0.052 | 0 | 0 | 0 | 0.00 % | 100.0 % |

### Plafond 5 — wisp.parcours.SITEMAP_FACTEUR_PAGES 10 → 20 (jeu B, sitemap)

- Écart de vitesse (changement − témoin) : +0.035 pages/s, IC 95 % [-0.041 ; +0.117], 60 hôtes appariés.
- Écart de défis : +0.000 point [+0.000 ; +0.000] ; 403 : +0.000 point [+0.000 ; +0.000] ; exactitude : +0.000 point [+0.000 ; +0.000].
- Verdict : **non démontré** (gain : False ; sans perte : True ; perte démontrée : False). Durée du bras : 969.7 s.
- Suite : le plafond reste à aujourd'hui ; aucun changement de code.

| hôte | pages | pages/s | s/page | défis | 403 | limites | taux 403 | exactitude |
|---|---|---|---|---|---|---|---|---|
| hote-1200.localhost | 120 | 22.53 | 0.044 | 0 | 0 | 0 | 0.00 % | 100.0 % |
| hote-1201.localhost | 120 | 22.52 | 0.044 | 0 | 0 | 0 | 0.00 % | 100.0 % |
| hote-1202.localhost | 120 | 22.33 | 0.045 | 0 | 0 | 0 | 0.00 % | 100.0 % |
| hote-1203.localhost | 120 | 22.26 | 0.045 | 0 | 0 | 0 | 0.00 % | 100.0 % |
| hote-1204.localhost | 120 | 22.51 | 0.044 | 0 | 0 | 0 | 0.00 % | 100.0 % |
| hote-1205.localhost | 34 | 1.47 | 0.679 | 0 | 0 | 22 | 0.00 % | 15.0 % |
| hote-1206.localhost | 32 | 1.34 | 0.744 | 0 | 0 | 26 | 0.00 % | 10.0 % |
| hote-1207.localhost | 120 | 21.99 | 0.045 | 0 | 0 | 0 | 0.00 % | 100.0 % |
| hote-1208.localhost | 33 | 1.36 | 0.738 | 0 | 0 | 27 | 0.00 % | 10.0 % |
| hote-1209.localhost | 25 | 1.01 | 0.991 | 0 | 0 | 19 | 0.00 % | 10.0 % |
| hote-1210.localhost | 29 | 1.20 | 0.832 | 0 | 0 | 23 | 0.00 % | 10.0 % |
| hote-1211.localhost | 120 | 22.09 | 0.045 | 0 | 0 | 0 | 0.00 % | 100.0 % |
| hote-1212.localhost | 39 | 1.61 | 0.621 | 0 | 0 | 27 | 0.00 % | 15.0 % |
| hote-1213.localhost | 120 | 22.55 | 0.044 | 0 | 0 | 0 | 0.00 % | 100.0 % |
| hote-1214.localhost | 34 | 1.45 | 0.690 | 0 | 0 | 28 | 0.00 % | 10.0 % |
| hote-1215.localhost | 120 | 22.44 | 0.045 | 0 | 0 | 0 | 0.00 % | 100.0 % |
| hote-1216.localhost | 120 | 23.47 | 0.043 | 0 | 0 | 0 | 0.00 % | 100.0 % |
| hote-1217.localhost | 33 | 1.35 | 0.741 | 0 | 0 | 21 | 0.00 % | 15.0 % |
| hote-1218.localhost | 37 | 1.56 | 0.641 | 0 | 0 | 25 | 0.00 % | 15.0 % |
| hote-1219.localhost | 35 | 1.49 | 0.671 | 0 | 0 | 23 | 0.00 % | 15.0 % |
| hote-1220.localhost | 30 | 1.25 | 0.799 | 0 | 0 | 24 | 0.00 % | 10.0 % |
| hote-1221.localhost | 31 | 1.29 | 0.774 | 0 | 0 | 25 | 0.00 % | 10.0 % |
| hote-1222.localhost | 30 | 1.25 | 0.799 | 0 | 0 | 24 | 0.00 % | 10.0 % |
| hote-1223.localhost | 35 | 1.46 | 0.683 | 0 | 0 | 23 | 0.00 % | 15.0 % |
| hote-1224.localhost | 120 | 22.37 | 0.045 | 0 | 0 | 0 | 0.00 % | 100.0 % |
| hote-1225.localhost | 120 | 22.62 | 0.044 | 0 | 0 | 0 | 0.00 % | 100.0 % |
| hote-1226.localhost | 36 | 1.53 | 0.655 | 0 | 0 | 24 | 0.00 % | 15.0 % |
| hote-1227.localhost | 37 | 1.50 | 0.668 | 0 | 0 | 25 | 0.00 % | 15.0 % |
| hote-1228.localhost | 38 | 1.62 | 0.616 | 0 | 0 | 26 | 0.00 % | 15.0 % |
| hote-1229.localhost | 120 | 22.42 | 0.045 | 0 | 0 | 0 | 0.00 % | 100.0 % |
| hote-1230.localhost | 37 | 1.59 | 0.630 | 0 | 0 | 25 | 0.00 % | 15.0 % |
| hote-1231.localhost | 120 | 22.35 | 0.045 | 0 | 0 | 0 | 0.00 % | 100.0 % |
| hote-1232.localhost | 39 | 1.68 | 0.595 | 0 | 0 | 27 | 0.00 % | 15.0 % |
| hote-1233.localhost | 35 | 1.42 | 0.703 | 0 | 0 | 29 | 0.00 % | 10.0 % |
| hote-1234.localhost | 120 | 22.31 | 0.045 | 0 | 0 | 0 | 0.00 % | 100.0 % |
| hote-1235.localhost | 29 | 1.22 | 0.822 | 0 | 0 | 23 | 0.00 % | 10.0 % |
| hote-1236.localhost | 120 | 23.04 | 0.043 | 0 | 0 | 0 | 0.00 % | 100.0 % |
| hote-1237.localhost | 37 | 1.53 | 0.653 | 0 | 0 | 25 | 0.00 % | 15.0 % |
| hote-1238.localhost | 120 | 21.83 | 0.046 | 0 | 0 | 0 | 0.00 % | 100.0 % |
| hote-1239.localhost | 32 | 1.34 | 0.747 | 0 | 0 | 26 | 0.00 % | 10.0 % |
| hote-1240.localhost | 32 | 1.32 | 0.756 | 0 | 0 | 26 | 0.00 % | 10.0 % |
| hote-1241.localhost | 29 | 1.26 | 0.793 | 0 | 0 | 23 | 0.00 % | 10.0 % |
| hote-1242.localhost | 30 | 1.26 | 0.791 | 0 | 0 | 24 | 0.00 % | 10.0 % |
| hote-1243.localhost | 120 | 22.55 | 0.044 | 0 | 0 | 0 | 0.00 % | 100.0 % |
| hote-1244.localhost | 37 | 1.53 | 0.653 | 0 | 0 | 25 | 0.00 % | 15.0 % |
| hote-1245.localhost | 36 | 1.52 | 0.656 | 0 | 0 | 24 | 0.00 % | 15.0 % |
| hote-1246.localhost | 40 | 1.66 | 0.603 | 0 | 0 | 28 | 0.00 % | 15.0 % |
| hote-1247.localhost | 36 | 1.54 | 0.651 | 0 | 0 | 24 | 0.00 % | 15.0 % |
| hote-1248.localhost | 30 | 1.27 | 0.785 | 0 | 0 | 24 | 0.00 % | 10.0 % |
| hote-1249.localhost | 120 | 22.35 | 0.045 | 0 | 0 | 0 | 0.00 % | 100.0 % |
| hote-1250.localhost | 33 | 1.39 | 0.720 | 0 | 0 | 27 | 0.00 % | 10.0 % |
| hote-1251.localhost | 26 | 1.06 | 0.946 | 0 | 0 | 20 | 0.00 % | 10.0 % |
| hote-1252.localhost | 120 | 22.38 | 0.045 | 0 | 0 | 0 | 0.00 % | 100.0 % |
| hote-1253.localhost | 120 | 22.43 | 0.045 | 0 | 0 | 0 | 0.00 % | 100.0 % |
| hote-1254.localhost | 120 | 22.20 | 0.045 | 0 | 0 | 0 | 0.00 % | 100.0 % |
| hote-1255.localhost | 33 | 1.37 | 0.730 | 0 | 0 | 27 | 0.00 % | 10.0 % |
| hote-1256.localhost | 120 | 22.39 | 0.045 | 0 | 0 | 0 | 0.00 % | 100.0 % |
| hote-1257.localhost | 39 | 1.66 | 0.604 | 0 | 0 | 27 | 0.00 % | 15.0 % |
| hote-1258.localhost | 120 | 22.32 | 0.045 | 0 | 0 | 0 | 0.00 % | 100.0 % |
| hote-1259.localhost | 120 | 22.33 | 0.045 | 0 | 0 | 0 | 0.00 % | 100.0 % |

## Témoin du jeu A — détail par hôte

| hôte | pages | pages/s | s/page | défis | 403 | limites | taux 403 | exactitude |
|---|---|---|---|---|---|---|---|---|
| hote-1200.localhost | 120 | 11.95 | 0.084 | 0 | 0 | 0 | 0.00 % | 100.0 % |
| hote-1201.localhost | 120 | 11.94 | 0.084 | 0 | 0 | 0 | 0.00 % | 100.0 % |
| hote-1202.localhost | 120 | 12.10 | 0.083 | 0 | 0 | 0 | 0.00 % | 100.0 % |
| hote-1203.localhost | 120 | 12.05 | 0.083 | 0 | 0 | 0 | 0.00 % | 100.0 % |
| hote-1204.localhost | 120 | 12.06 | 0.083 | 0 | 0 | 0 | 0.00 % | 100.0 % |
| hote-1205.localhost | 25 | 0.85 | 1.176 | 0 | 0 | 13 | 0.00 % | 15.0 % |
| hote-1206.localhost | 16 | 0.60 | 1.679 | 0 | 0 | 10 | 0.00 % | 10.0 % |
| hote-1207.localhost | 120 | 12.12 | 0.083 | 0 | 0 | 0 | 0.00 % | 100.0 % |
| hote-1208.localhost | 17 | 0.61 | 1.646 | 0 | 0 | 11 | 0.00 % | 10.0 % |
| hote-1209.localhost | 16 | 0.57 | 1.748 | 0 | 0 | 10 | 0.00 % | 10.0 % |
| hote-1210.localhost | 16 | 0.59 | 1.689 | 0 | 0 | 10 | 0.00 % | 10.0 % |
| hote-1211.localhost | 120 | 12.00 | 0.083 | 0 | 0 | 0 | 0.00 % | 100.0 % |
| hote-1212.localhost | 25 | 0.84 | 1.197 | 0 | 0 | 13 | 0.00 % | 15.0 % |
| hote-1213.localhost | 120 | 12.03 | 0.083 | 0 | 0 | 0 | 0.00 % | 100.0 % |
| hote-1214.localhost | 16 | 0.58 | 1.722 | 0 | 0 | 10 | 0.00 % | 10.0 % |
| hote-1215.localhost | 120 | 12.52 | 0.080 | 0 | 0 | 0 | 0.00 % | 100.0 % |
| hote-1216.localhost | 120 | 13.20 | 0.076 | 0 | 0 | 0 | 0.00 % | 100.0 % |
| hote-1217.localhost | 25 | 0.84 | 1.188 | 0 | 0 | 13 | 0.00 % | 15.0 % |
| hote-1218.localhost | 25 | 0.89 | 1.122 | 0 | 0 | 13 | 0.00 % | 15.0 % |
| hote-1219.localhost | 25 | 0.84 | 1.183 | 0 | 0 | 13 | 0.00 % | 15.0 % |
| hote-1220.localhost | 16 | 0.59 | 1.700 | 0 | 0 | 10 | 0.00 % | 10.0 % |
| hote-1221.localhost | 16 | 0.57 | 1.747 | 0 | 0 | 10 | 0.00 % | 10.0 % |
| hote-1222.localhost | 16 | 0.60 | 1.665 | 0 | 0 | 10 | 0.00 % | 10.0 % |
| hote-1223.localhost | 25 | 0.87 | 1.150 | 0 | 0 | 13 | 0.00 % | 15.0 % |
| hote-1224.localhost | 120 | 12.44 | 0.080 | 0 | 0 | 0 | 0.00 % | 100.0 % |
| hote-1225.localhost | 120 | 12.75 | 0.078 | 0 | 0 | 0 | 0.00 % | 100.0 % |
| hote-1226.localhost | 25 | 0.87 | 1.152 | 0 | 0 | 13 | 0.00 % | 15.0 % |
| hote-1227.localhost | 25 | 0.86 | 1.167 | 0 | 0 | 13 | 0.00 % | 15.0 % |
| hote-1228.localhost | 25 | 0.92 | 1.092 | 0 | 0 | 13 | 0.00 % | 15.0 % |
| hote-1229.localhost | 120 | 13.18 | 0.076 | 0 | 0 | 0 | 0.00 % | 100.0 % |
| hote-1230.localhost | 25 | 0.85 | 1.182 | 0 | 0 | 13 | 0.00 % | 15.0 % |
| hote-1231.localhost | 120 | 11.99 | 0.083 | 0 | 0 | 0 | 0.00 % | 100.0 % |
| hote-1232.localhost | 25 | 0.83 | 1.200 | 0 | 0 | 13 | 0.00 % | 15.0 % |
| hote-1233.localhost | 16 | 0.60 | 1.674 | 0 | 0 | 10 | 0.00 % | 10.0 % |
| hote-1234.localhost | 120 | 12.10 | 0.083 | 0 | 0 | 0 | 0.00 % | 100.0 % |
| hote-1235.localhost | 16 | 0.58 | 1.722 | 0 | 0 | 10 | 0.00 % | 10.0 % |
| hote-1236.localhost | 120 | 12.22 | 0.082 | 0 | 0 | 0 | 0.00 % | 100.0 % |
| hote-1237.localhost | 25 | 0.86 | 1.167 | 0 | 0 | 13 | 0.00 % | 15.0 % |
| hote-1238.localhost | 120 | 12.05 | 0.083 | 0 | 0 | 0 | 0.00 % | 100.0 % |
| hote-1239.localhost | 19 | 0.70 | 1.420 | 0 | 0 | 13 | 0.00 % | 10.0 % |
| hote-1240.localhost | 18 | 0.66 | 1.509 | 0 | 0 | 12 | 0.00 % | 10.0 % |
| hote-1241.localhost | 16 | 0.60 | 1.666 | 0 | 0 | 10 | 0.00 % | 10.0 % |
| hote-1242.localhost | 16 | 0.59 | 1.690 | 0 | 0 | 10 | 0.00 % | 10.0 % |
| hote-1243.localhost | 120 | 13.05 | 0.077 | 0 | 0 | 0 | 0.00 % | 100.0 % |
| hote-1244.localhost | 25 | 0.89 | 1.124 | 0 | 0 | 13 | 0.00 % | 15.0 % |
| hote-1245.localhost | 25 | 0.90 | 1.116 | 0 | 0 | 13 | 0.00 % | 15.0 % |
| hote-1246.localhost | 25 | 0.88 | 1.135 | 0 | 0 | 13 | 0.00 % | 15.0 % |
| hote-1247.localhost | 25 | 0.87 | 1.148 | 0 | 0 | 13 | 0.00 % | 15.0 % |
| hote-1248.localhost | 16 | 0.60 | 1.680 | 0 | 0 | 10 | 0.00 % | 10.0 % |
| hote-1249.localhost | 120 | 13.20 | 0.076 | 0 | 0 | 0 | 0.00 % | 100.0 % |
| hote-1250.localhost | 17 | 0.66 | 1.519 | 0 | 0 | 11 | 0.00 % | 10.0 % |
| hote-1251.localhost | 16 | 0.61 | 1.639 | 0 | 0 | 10 | 0.00 % | 10.0 % |
| hote-1252.localhost | 120 | 13.07 | 0.076 | 0 | 0 | 0 | 0.00 % | 100.0 % |
| hote-1253.localhost | 120 | 13.10 | 0.076 | 0 | 0 | 0 | 0.00 % | 100.0 % |
| hote-1254.localhost | 120 | 13.09 | 0.076 | 0 | 0 | 0 | 0.00 % | 100.0 % |
| hote-1255.localhost | 16 | 0.60 | 1.671 | 0 | 0 | 10 | 0.00 % | 10.0 % |
| hote-1256.localhost | 120 | 12.98 | 0.077 | 0 | 0 | 0 | 0.00 % | 100.0 % |
| hote-1257.localhost | 25 | 0.88 | 1.141 | 0 | 0 | 13 | 0.00 % | 15.0 % |
| hote-1258.localhost | 120 | 13.10 | 0.076 | 0 | 0 | 0 | 0.00 % | 100.0 % |
| hote-1259.localhost | 120 | 13.02 | 0.077 | 0 | 0 | 0 | 0.00 % | 100.0 % |

