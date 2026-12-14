# Régime rapide — mesures du 2026-12-14

Mesure du banc `scripts/mesure_regime_rapide.py`, protocole écrit d'avance
(`docs/ia/objectifs-et-metriques-v6.md`), conduit par `docs/regles.md` (« Conduite / régime rapide »).

## Jeu (écrit d'avance, le même pour tous les bras)

- **60 hôtes de test** `hote-1200.localhost` à `hote-1259.localhost`, tirés sur l'empreinte du gel C5
  (`docs/essais/gel-c5-2026-12-03.json`, `generer_hotes_apres_gel`, fournisseur indépendant).
- **3 jours**, **40 pages par passe et par hôte**, pages tirées par les graines
  801 à 808 (un huitième des hôtes par graine), **appariement par hôte**,
  IC 95 % par bootstrap (2 000 tirages, graine 20261213).
- **Pages mesurées** : celles que l'hôte rend en HTTP simple (règle `rapide` du jour 0) — 41 pages au moins
  par hôte (`rc_elements` 80, catalogue). Une coquille JavaScript et un refus d'identité coûtent une page de
  navigateur (interaction humaine, ~12 s) que les plafonds 1, 4 et 5 ne changent pas ; un refus d'identité
  arrête en plus la passe. Ces pages-là restent hors du jeu, et les taux de 403 et de limites, eux, sont
  mesurés (`bannir_apres` 30 pages par visiteur, `limite_par_fenetre` 4 ou 6 par 10 s).
- **Témoin** : les plafonds d'aujourd'hui, aucun changement. **Changement** : le seul plafond du bras,
  appliqué dans le processus de la mesure (aucun fichier touché par la mesure ; le code ne change qu'après
  le verdict).
- Mémoire des sites active et isolée par bras (aucune passe n'apprend d'un autre bras), robots.txt ignoré
  (le défaut), moteur `auto`, aucun site réel, aucun CAPTCHA, aucun compte.

## Résultats

| plafond | changement | vitesse (pages/s) | secondes/page | défis | 403 | limites | exactitude | verdict |
|---|---|---|---|---|---|---|---|---|
| 1 | wisp.fabrique.CONCURRENCE_AUTO 6 → 12 | 0.99 | 1.013 | 0.00 % | 0.83 % | 5.2 | 44.1 % | **annulé** |
| 4 | lecture d'avance | — | — | — | — | — | — | non mesuré |
| 5 | sitemap | — | — | — | — | — | — | non mesuré |

## Témoin (plafonds d'aujourd'hui)

- 180 passes (60 hôtes × 3 jours) en 1193.0 s.
- Vitesse médiane 0.99 pages/s ; secondes par page médiane 1.009 ; p95 1.467.
- Défis 0.00 % ; 403 0.83 % ; limites 5.2 par hôte ; exactitude 44.1 %.

## Détail par plafond

### Plafond 1 — wisp.fabrique.CONCURRENCE_AUTO 6 → 12

- Écart de vitesse (changement − témoin) : -9.690 pages/s, IC 95 % [-18.727 ; -1.258], 60 hôtes appariés.
- Écart de défis : +0.000 point [+0.000 ; +0.000] ; 403 : +0.000 point [+0.000 ; +0.000] ; exactitude : +0.000 point [+0.000 ; +0.000].
- Verdict : **annulé** (gain : False ; sans perte : True ;
  perte démontrée : False). Durée du bras : 1168.9 s.
- Suite : le plafond reste à aujourd'hui ; aucun changement de code.

| hôte | pages | pages/s | s/page | défis | 403 | limites | taux 403 | exactitude | crans |
|---|---|---|---|---|---|---|---|---|---|
| hote-1200.localhost | 120 | 225.56 | 0.004 | 0 | 0 | 0 | 0.00 % | 100.0 % | rapide |
| hote-1201.localhost | 93 | 1.47 | 0.681 | 0 | 6 | 0 | 6.25 % | 72.5 % | navigateur |
| hote-1202.localhost | 93 | 1.77 | 0.564 | 0 | 6 | 0 | 6.25 % | 72.5 % | navigateur |
| hote-1203.localhost | 120 | 256.41 | 0.004 | 0 | 0 | 0 | 0.00 % | 97.5 % | rapide |
| hote-1204.localhost | 120 | 301.51 | 0.003 | 0 | 0 | 0 | 0.00 % | 100.0 % | rapide |
| hote-1205.localhost | 21 | 0.99 | 1.014 | 0 | 0 | 9 | 0.00 % | 15.0 % | rapide |
| hote-1206.localhost | 15 | 0.71 | 1.410 | 0 | 0 | 9 | 0.00 % | 10.0 % | rapide |
| hote-1207.localhost | 120 | 175.70 | 0.006 | 0 | 0 | 0 | 0.00 % | 97.5 % | rapide |
| hote-1208.localhost | 15 | 0.66 | 1.524 | 0 | 0 | 9 | 0.00 % | 10.0 % | rapide |
| hote-1209.localhost | 15 | 0.68 | 1.462 | 0 | 0 | 9 | 0.00 % | 10.0 % | rapide |
| hote-1210.localhost | 15 | 0.70 | 1.433 | 0 | 0 | 9 | 0.00 % | 10.0 % | rapide |
| hote-1211.localhost | 120 | 302.27 | 0.003 | 0 | 0 | 0 | 0.00 % | 100.0 % | rapide |
| hote-1212.localhost | 21 | 0.95 | 1.056 | 0 | 0 | 9 | 0.00 % | 12.5 % | rapide |
| hote-1213.localhost | 120 | 162.82 | 0.006 | 0 | 0 | 0 | 0.00 % | 97.5 % | rapide |
| hote-1214.localhost | 15 | 0.70 | 1.426 | 0 | 0 | 9 | 0.00 % | 10.0 % | rapide |
| hote-1215.localhost | 120 | 178.57 | 0.006 | 0 | 0 | 0 | 0.00 % | 97.5 % | rapide |
| hote-1216.localhost | 120 | 229.45 | 0.004 | 0 | 0 | 0 | 0.00 % | 97.5 % | rapide |
| hote-1217.localhost | 21 | 0.97 | 1.026 | 0 | 0 | 9 | 0.00 % | 12.5 % | rapide |
| hote-1218.localhost | 21 | 0.97 | 1.034 | 0 | 0 | 9 | 0.00 % | 15.0 % | rapide |
| hote-1219.localhost | 21 | 0.96 | 1.036 | 0 | 0 | 9 | 0.00 % | 12.5 % | rapide |
| hote-1220.localhost | 15 | 0.67 | 1.482 | 0 | 0 | 9 | 0.00 % | 7.5 % | rapide |
| hote-1221.localhost | 15 | 0.71 | 1.417 | 0 | 0 | 9 | 0.00 % | 7.5 % | rapide |
| hote-1222.localhost | 15 | 0.69 | 1.449 | 0 | 0 | 9 | 0.00 % | 7.5 % | rapide |
| hote-1223.localhost | 21 | 0.94 | 1.069 | 0 | 0 | 9 | 0.00 % | 12.5 % | rapide |
| hote-1224.localhost | 93 | 1.94 | 0.514 | 0 | 6 | 0 | 6.25 % | 72.5 % | navigateur |
| hote-1225.localhost | 93 | 2.10 | 0.475 | 0 | 6 | 0 | 6.25 % | 72.5 % | navigateur |
| hote-1226.localhost | 21 | 0.99 | 1.012 | 0 | 0 | 9 | 0.00 % | 12.5 % | rapide |
| hote-1227.localhost | 21 | 0.99 | 1.014 | 0 | 0 | 9 | 0.00 % | 12.5 % | rapide |
| hote-1228.localhost | 21 | 0.95 | 1.048 | 0 | 0 | 9 | 0.00 % | 15.0 % | rapide |
| hote-1229.localhost | 93 | 1.59 | 0.630 | 0 | 6 | 0 | 6.25 % | 72.5 % | navigateur |
| hote-1230.localhost | 21 | 1.02 | 0.984 | 0 | 0 | 9 | 0.00 % | 15.0 % | rapide |
| hote-1231.localhost | 120 | 184.90 | 0.005 | 0 | 0 | 0 | 0.00 % | 97.5 % | rapide |
| hote-1232.localhost | 21 | 0.95 | 1.055 | 0 | 0 | 9 | 0.00 % | 12.5 % | rapide |
| hote-1233.localhost | 15 | 0.74 | 1.356 | 0 | 0 | 9 | 0.00 % | 7.5 % | rapide |
| hote-1234.localhost | 120 | 188.09 | 0.005 | 0 | 0 | 0 | 0.00 % | 97.5 % | rapide |
| hote-1235.localhost | 15 | 0.69 | 1.455 | 0 | 0 | 9 | 0.00 % | 7.5 % | rapide |
| hote-1236.localhost | 93 | 1.98 | 0.505 | 0 | 6 | 0 | 6.25 % | 75.0 % | navigateur |
| hote-1237.localhost | 21 | 0.99 | 1.009 | 0 | 0 | 9 | 0.00 % | 15.0 % | rapide |
| hote-1238.localhost | 120 | 237.62 | 0.004 | 0 | 0 | 0 | 0.00 % | 97.5 % | rapide |
| hote-1239.localhost | 15 | 0.72 | 1.389 | 0 | 0 | 9 | 0.00 % | 7.5 % | rapide |
| hote-1240.localhost | 15 | 0.67 | 1.503 | 0 | 0 | 9 | 0.00 % | 10.0 % | rapide |
| hote-1241.localhost | 15 | 0.69 | 1.454 | 0 | 0 | 9 | 0.00 % | 10.0 % | rapide |
| hote-1242.localhost | 15 | 0.69 | 1.454 | 0 | 0 | 9 | 0.00 % | 10.0 % | rapide |
| hote-1243.localhost | 120 | 241.94 | 0.004 | 0 | 0 | 0 | 0.00 % | 97.5 % | rapide |
| hote-1244.localhost | 21 | 0.99 | 1.011 | 0 | 0 | 9 | 0.00 % | 15.0 % | rapide |
| hote-1245.localhost | 21 | 0.96 | 1.044 | 0 | 0 | 9 | 0.00 % | 15.0 % | rapide |
| hote-1246.localhost | 21 | 0.95 | 1.057 | 0 | 0 | 9 | 0.00 % | 15.0 % | rapide |
| hote-1247.localhost | 21 | 0.95 | 1.049 | 0 | 0 | 9 | 0.00 % | 12.5 % | rapide |
| hote-1248.localhost | 15 | 0.66 | 1.514 | 0 | 0 | 9 | 0.00 % | 7.5 % | rapide |
| hote-1249.localhost | 120 | 191.39 | 0.005 | 0 | 0 | 0 | 0.00 % | 97.5 % | rapide |
| hote-1250.localhost | 15 | 0.72 | 1.394 | 0 | 0 | 9 | 0.00 % | 10.0 % | rapide |
| hote-1251.localhost | 15 | 0.67 | 1.489 | 0 | 0 | 9 | 0.00 % | 7.5 % | rapide |
| hote-1252.localhost | 93 | 2.06 | 0.486 | 0 | 6 | 0 | 6.25 % | 72.5 % | navigateur |
| hote-1253.localhost | 93 | 2.27 | 0.441 | 0 | 6 | 0 | 6.25 % | 75.0 % | navigateur |
| hote-1254.localhost | 120 | 216.61 | 0.005 | 0 | 0 | 0 | 0.00 % | 100.0 % | rapide |
| hote-1255.localhost | 15 | 0.66 | 1.520 | 0 | 0 | 9 | 0.00 % | 7.5 % | rapide |
| hote-1256.localhost | 120 | 185.19 | 0.005 | 0 | 0 | 0 | 0.00 % | 100.0 % | rapide |
| hote-1257.localhost | 21 | 1.03 | 0.967 | 0 | 0 | 9 | 0.00 % | 12.5 % | rapide |
| hote-1258.localhost | 120 | 193.24 | 0.005 | 0 | 0 | 0 | 0.00 % | 97.5 % | rapide |
| hote-1259.localhost | 120 | 181.82 | 0.005 | 0 | 0 | 0 | 0.00 % | 97.5 % | rapide |

## Résolution et limites de la mesure

- **Passes arrêtées avant leurs 40 pages** (témoin) : 129 sur 180
  (médiane 7 pages lues) — un hôte banni au 30ᵉ
  page (403 `bannissement`), et surtout les hôtes qui limitent à 4 ou 6 requêtes par 10 s : le moteur lit
  6 pages à la fois, prend des 429 en rafale, et la sentinelle arrête la passe. C'est le comportement
  d'aujourd'hui, pas un réglage du banc : il compte dans la vitesse et dans l'exactitude des deux bras.
- **Résolution du banc** : une passe complète dure 0.07 à 0.27 s sur ce faux site local (40 pages) ;
  le coût fixe d'une passe et le bruit de l'ordonnanceur y pèsent autant que la différence cherchée.
  L'écart de vitesse mesure donc la capacité du faux site local (le nombre de connexions qu'il tient),
  pas la latence d'un vrai réseau : une hausse de 6 à 12 connexions ne prouve rien pour un site réel, et
  le plafond reste à aujourd'hui.
- Les plafonds 3 (Chrome chaud), 6 (403 muet) et 7 (pose aveugle) ne sont pas des constantes : ils se
  mesurent par une carte à part (leur page de navigateur coûte 12 à 23 s d'interaction humaine).
- Aucune page de défi (coquille JavaScript) n'est servie sur le jeu mesuré : le taux de défis est donc
  nul des deux côtés, et la garde porte sur les 403 et l'exactitude. Un défi mesuré demanderait une page de
  navigateur par page (interaction humaine), que les plafonds 1, 4 et 5 ne changent pas.
- Le taux de 403 vient des bannissements du faux site (30 pages par visiteur) ; le taux de limites
  (`limite_par_fenetre` 4 ou 6 par 10 s) est dit à part, hors du verdict écrit d'avance.

