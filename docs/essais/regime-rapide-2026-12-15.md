# Régime rapide — mesures du 2026-12-15

Mesure du banc `scripts/mesure_regime_rapide.py`, protocole écrit d'avance
(`docs/ia/objectifs-et-metriques-v6.md`), conduit par `docs/regles.md` (« Conduite / régime rapide »).

## Jeu (écrit d'avance, le même pour tous les bras)

- **60 hôtes de test** `hote-1200.localhost` à `hote-1259.localhost`, tirés sur l'empreinte du gel C5
  (`docs/essais/gel-c5-2026-12-03.json`, `generer_hotes_apres_gel`, fournisseur indépendant).
- **3 jours**, **40 pages par passe et par hôte**, pages tirées par les graines
  801 à 808 (un huitième des hôtes par graine), **appariement par hôte**,
  IC 95 % par bootstrap (2 000 tirages, graine 20261213).
- **Voie `recolte` (plafonds 1, 4, 5)** : `wisp recolte lancer` sur les pages que l'hôte rend en HTTP
  simple (règle `rapide` du jour 0) — 41 pages au moins par hôte (`rc_elements` 80, catalogue) : une
  liste puis des catégories. Une coquille JavaScript et un refus d'identité coûtent une page de
  navigateur que ces plafonds ne changent pas ; ces pages restent hors du jeu, les taux de 403 et de
  limites sont mesurés (`bannir_apres` 30 pages par visiteur, `limite_par_fenetre` 4 ou 6 par 10 s).
- **Voie `api` (plafond 2)** : chaque passe appelle `api.lire_pages(urls, workers=api.TRAVAUX_DEFAUT)`
  sur **40 fiches** `/rc/fiche/K` de l'hôte, tirées parmi les 80 fiches du catalogue par la graine de
  l'hôte (les mêmes pour les deux bras et les trois jours), **un Chrome (une fenêtre) par passe**, un
  onglet par adresse, `workers` lectures de front, résultats dans l'ordre. `workers` reçoit la valeur du
  module au moment de l'appel (`plafond_change`) : `lire_pages` lie son défaut à l'import, un processus
  neuf y lit le code, et le seul changement du plafond 2 est `TRAVAUX_DEFAUT` 4 → 8. Défis : une fiche
  servie en coquille JavaScript (règle `navigateur`, même rendue par le Chrome) ; 403 : un hôte qui
  exige un visiteur connu (`navigateur-identite`) ou qui bannit le visiteur au 30ᵉ page ; limites : 429
  (`limite_par_fenetre` 4 ou 6 par 10 s, le Chrome n'attend pas `Retry-After` dans `lire_pages`) ;
  exactitude : une `Reponse` de statut 200 qui porte l'annonce (`class="annonce"`, coquille JavaScript
  rendue comprise) sur les pages demandées. L'API ne rend pas de cran (`crans` vide : elle lit en
  navigateur).
- **Témoin** : les plafonds d'aujourd'hui, aucun changement (`temoin.json` pour la voie `recolte`,
  `temoin-api.json` pour la voie `api`). **Changement** : le seul plafond du bras, appliqué dans le
  processus de la mesure (aucun fichier touché par la mesure ; le code ne change qu'après le verdict).
- Mémoire des sites active et isolée par bras (aucune passe n'apprend d'un autre bras), robots.txt
  ignoré (le défaut), moteur `auto` (voie `recolte`), aucun site réel, aucun CAPTCHA, aucun compte.

## Résultats

| plafond | changement | vitesse (pages/s) | secondes/page | défis | 403 | limites | exactitude | verdict |
|---|---|---|---|---|---|---|---|---|
| 1 | wisp.fabrique.CONCURRENCE_AUTO 6 → 12 | — | — | — | — | — | — | non mesuré |
| 2 | wisp.api.TRAVAUX_DEFAUT 4 → 8 | 7.51 | 0.133 | 17.75 % | 17.81 % | 60.9 | 31.1 % | **gardé** |
| 4 | wisp.parcours.LECTURE_AVANCE_MAX 4 → 8 | — | — | — | — | — | — | non mesuré |
| 5 | wisp.parcours.SITEMAP_FACTEUR_PAGES 10 → 20 | — | — | — | — | — | — | non mesuré |

## Témoin (plafonds d'aujourd'hui) — voie `api` (témoin du plafond 2, `api.lire_pages`)

- 180 passes (60 hôtes × 3 jours) en 1623.9 s.
- Vitesse médiane 4.44 pages/s ; secondes par page médiane 0.225 ; p95 0.229.
- Défis 17.76 % ; 403 17.74 % ; limites 61.3 par hôte ; exactitude 31.2 %.
- **Résolution** : 180 passes complètes sur 180 ; durée médiane 9.02 s (de 8.62 à 10.09 s) — au-dessus d'une seconde : la différence cherchée est résoluble.

## Détail par plafond

### Plafond 2 — wisp.api.TRAVAUX_DEFAUT 4 → 8

- Écart de vitesse (changement − témoin) : +3.059 pages/s, IC 95 % [+3.006 ; +3.103], 60 hôtes appariés.
- Écart de défis : -0.014 point [-0.042 ; +0.000] ; 403 : +0.075 point [+0.000 ; +0.210] ; exactitude : -0.042 point [-0.111 ; +0.000].
- Verdict : **gardé** (gain : True ; sans perte : True ;
  perte démontrée : False). Durée du bras : 958.0 s.
- Suite : le plafond passe à demain et le changement est commité.
- `workers` appliqué dans le bras : 8.
- **Durée d'une passe** : médiane 5.33 s (de 4.84 à 7.06 s) sur 177 passes complètes — plus d'une seconde, résolution suffisante.
- **Passes en erreur** : 1 sur 180 — TargetClosedError: BrowserContext.new_page: Target page, context or browser has been closed (la passe compte dans la durée et l'exactitude telles qu'elle s'est terminée, sans être retirée).
- **Passes où le site n'a pas vu les 40 fiches** : 3 sur 180 (médiane 38 pages) : une navigation en échec ne fait aucune requête et la fiche n'est pas contenue ; la passe reste comptée.

| hôte | pages | pages/s | s/page | défis | 403 | limites | taux 403 | exactitude | crans |
|---|---|---|---|---|---|---|---|---|---|
| hote-1200.localhost | 120 | 7.32 | 0.137 | 0 | 120 | 0 | 100.00 % | 0.0 % | — |
| hote-1201.localhost | 120 | 7.74 | 0.129 | 90 | 30 | 0 | 25.00 % | 75.0 % | — |
| hote-1202.localhost | 120 | 7.54 | 0.133 | 90 | 30 | 0 | 25.00 % | 75.0 % | — |
| hote-1203.localhost | 120 | 7.52 | 0.133 | 0 | 0 | 0 | 0.00 % | 100.0 % | — |
| hote-1204.localhost | 120 | 7.50 | 0.133 | 0 | 120 | 0 | 100.00 % | 0.0 % | — |
| hote-1205.localhost | 97 | 6.43 | 0.155 | 0 | 18 | 79 | 18.56 % | 0.0 % | — |
| hote-1206.localhost | 120 | 7.32 | 0.137 | 0 | 12 | 108 | 10.00 % | 0.0 % | — |
| hote-1207.localhost | 120 | 7.66 | 0.131 | 120 | 0 | 0 | 0.00 % | 100.0 % | — |
| hote-1208.localhost | 120 | 7.73 | 0.129 | 0 | 12 | 108 | 10.00 % | 0.0 % | — |
| hote-1209.localhost | 120 | 7.45 | 0.134 | 0 | 12 | 108 | 10.00 % | 0.0 % | — |
| hote-1210.localhost | 120 | 7.60 | 0.132 | 0 | 0 | 108 | 0.00 % | 10.0 % | — |
| hote-1211.localhost | 120 | 7.58 | 0.132 | 0 | 120 | 0 | 100.00 % | 0.0 % | — |
| hote-1212.localhost | 120 | 7.47 | 0.134 | 0 | 0 | 102 | 0.00 % | 15.0 % | — |
| hote-1213.localhost | 120 | 7.55 | 0.132 | 0 | 0 | 0 | 0.00 % | 100.0 % | — |
| hote-1214.localhost | 120 | 7.68 | 0.130 | 0 | 12 | 108 | 10.00 % | 0.0 % | — |
| hote-1215.localhost | 120 | 7.51 | 0.133 | 120 | 0 | 0 | 0.00 % | 100.0 % | — |
| hote-1216.localhost | 120 | 7.62 | 0.131 | 0 | 0 | 0 | 0.00 % | 100.0 % | — |
| hote-1217.localhost | 120 | 7.48 | 0.134 | 18 | 0 | 102 | 0.00 % | 15.0 % | — |
| hote-1218.localhost | 120 | 7.43 | 0.135 | 0 | 18 | 102 | 15.00 % | 0.0 % | — |
| hote-1219.localhost | 120 | 7.35 | 0.136 | 18 | 0 | 102 | 0.00 % | 15.0 % | — |
| hote-1220.localhost | 120 | 7.53 | 0.133 | 12 | 0 | 108 | 0.00 % | 10.0 % | — |
| hote-1221.localhost | 120 | 7.45 | 0.134 | 0 | 0 | 108 | 0.00 % | 10.0 % | — |
| hote-1222.localhost | 120 | 7.35 | 0.136 | 12 | 0 | 108 | 0.00 % | 10.0 % | — |
| hote-1223.localhost | 120 | 7.49 | 0.134 | 18 | 0 | 102 | 0.00 % | 15.0 % | — |
| hote-1224.localhost | 120 | 7.71 | 0.130 | 90 | 30 | 0 | 25.00 % | 75.0 % | — |
| hote-1225.localhost | 120 | 7.68 | 0.130 | 0 | 30 | 0 | 25.00 % | 75.0 % | — |
| hote-1226.localhost | 120 | 7.41 | 0.135 | 0 | 0 | 102 | 0.00 % | 15.0 % | — |
| hote-1227.localhost | 120 | 7.50 | 0.133 | 0 | 0 | 102 | 0.00 % | 15.0 % | — |
| hote-1228.localhost | 120 | 7.57 | 0.132 | 0 | 18 | 102 | 15.00 % | 0.0 % | — |
| hote-1229.localhost | 120 | 7.58 | 0.132 | 90 | 30 | 0 | 25.00 % | 75.0 % | — |
| hote-1230.localhost | 120 | 7.59 | 0.132 | 0 | 18 | 102 | 15.00 % | 0.0 % | — |
| hote-1231.localhost | 120 | 7.75 | 0.129 | 120 | 0 | 0 | 0.00 % | 100.0 % | — |
| hote-1232.localhost | 120 | 7.52 | 0.133 | 18 | 0 | 102 | 0.00 % | 15.0 % | — |
| hote-1233.localhost | 120 | 6.85 | 0.146 | 0 | 0 | 108 | 0.00 % | 10.0 % | — |
| hote-1234.localhost | 118 | 7.35 | 0.136 | 0 | 0 | 0 | 0.00 % | 98.3 % | — |
| hote-1235.localhost | 120 | 7.59 | 0.132 | 12 | 0 | 108 | 0.00 % | 10.0 % | — |
| hote-1236.localhost | 120 | 7.52 | 0.133 | 0 | 120 | 0 | 100.00 % | 0.0 % | — |
| hote-1237.localhost | 120 | 7.42 | 0.135 | 0 | 18 | 102 | 15.00 % | 0.0 % | — |
| hote-1238.localhost | 120 | 7.55 | 0.133 | 0 | 0 | 0 | 0.00 % | 100.0 % | — |
| hote-1239.localhost | 120 | 7.50 | 0.133 | 0 | 0 | 108 | 0.00 % | 10.0 % | — |
| hote-1240.localhost | 120 | 7.58 | 0.132 | 0 | 12 | 108 | 10.00 % | 0.0 % | — |
| hote-1241.localhost | 120 | 7.47 | 0.134 | 0 | 12 | 108 | 10.00 % | 0.0 % | — |
| hote-1242.localhost | 120 | 7.44 | 0.135 | 0 | 12 | 108 | 10.00 % | 0.0 % | — |
| hote-1243.localhost | 120 | 7.62 | 0.131 | 0 | 0 | 0 | 0.00 % | 100.0 % | — |
| hote-1244.localhost | 120 | 7.39 | 0.135 | 0 | 18 | 102 | 15.00 % | 0.0 % | — |
| hote-1245.localhost | 120 | 7.48 | 0.134 | 0 | 18 | 102 | 15.00 % | 0.0 % | — |
| hote-1246.localhost | 120 | 7.36 | 0.136 | 0 | 18 | 102 | 15.00 % | 0.0 % | — |
| hote-1247.localhost | 119 | 7.36 | 0.136 | 0 | 18 | 101 | 15.13 % | 0.0 % | — |
| hote-1248.localhost | 120 | 7.45 | 0.134 | 0 | 0 | 108 | 0.00 % | 10.0 % | — |
| hote-1249.localhost | 120 | 7.72 | 0.130 | 120 | 0 | 0 | 0.00 % | 100.0 % | — |
| hote-1250.localhost | 120 | 7.62 | 0.131 | 0 | 12 | 108 | 10.00 % | 0.0 % | — |
| hote-1251.localhost | 120 | 7.51 | 0.133 | 0 | 0 | 108 | 0.00 % | 10.0 % | — |
| hote-1252.localhost | 120 | 7.59 | 0.132 | 90 | 30 | 0 | 25.00 % | 75.0 % | — |
| hote-1253.localhost | 120 | 7.50 | 0.133 | 0 | 120 | 0 | 100.00 % | 0.0 % | — |
| hote-1254.localhost | 120 | 7.52 | 0.133 | 0 | 120 | 0 | 100.00 % | 0.0 % | — |
| hote-1255.localhost | 120 | 7.48 | 0.134 | 0 | 0 | 108 | 0.00 % | 10.0 % | — |
| hote-1256.localhost | 120 | 7.48 | 0.134 | 0 | 120 | 0 | 100.00 % | 0.0 % | — |
| hote-1257.localhost | 120 | 7.68 | 0.130 | 0 | 0 | 102 | 0.00 % | 15.0 % | — |
| hote-1258.localhost | 120 | 7.66 | 0.131 | 120 | 0 | 0 | 0.00 % | 100.0 % | — |
| hote-1259.localhost | 120 | 7.34 | 0.136 | 120 | 0 | 0 | 0.00 % | 100.0 % | — |

## Résolution et limites de la mesure

- **voie `api` — résolution** : une passe complète dure 8.62 à 10.09 s (médiane 9.02 s) sur le faux site local (40 pages) ; au-dessus d'une seconde, la différence cherchée est résoluble (leçon du plafond 1).
- **voie `api` — passes** : aucune arrêtée avant leurs 40 pages (la voie `api` lit les 40 adresses quoi qu'il arrive : un 429 ou un 403 est rendu dans son résultat, pas un arrêt de la passe).
- Le taux de 403 vient des bannissements du faux site (30 pages par visiteur, un visiteur neuf par Chrome dans la voie `api`) et des hôtes dont la fiche exige un visiteur connu (`navigateur-identite`, 403 pour tout visiteur neuf) ; le taux de limites (`limite_par_fenetre` 4 ou 6 par 10 s) est dit à part, hors du verdict écrit d'avance.
- Le taux de défis de la voie `api` n'est pas nul : une fiche servie en coquille JavaScript (règle `navigateur`, familles `standard` et `lourde` et hôtes atypiques) est un défi, même quand le Chrome la rend. Le jeu est le même dans les deux bras : la garde porte sur l'écart.
- Les plafonds 3 (Chrome chaud), 6 (403 muet) et 7 (pose aveugle) ne sont pas des constantes : ils se mesurent par une carte à part (leur page de navigateur coûte 12 à 23 s d'interaction humaine).
- L'écart de vitesse mesure la capacité du faux site local et du Chrome de ce poste (le nombre d'onglets qu'il tient), pas la latence d'un vrai réseau : un gain mesuré ici ne prouve rien pour un site réel hors du protocole.

