# Essai de référence : mémoire des sites, partie 1 (02/12/2026)

Document **écrit par les scripts de mesure** (`scripts/mesure_memoire.py`, `scripts/mesure_memoire_defaillante.py`,
`scripts/mesure_memoire_reprise.py`, `scripts/mesure_memoire_couverture.py`), une section chacun : les chiffres ne sont
pas retouchés à la main. Protocole et critère : `docs/ia/objectifs-et-metriques.md` § 2 (écrits avant la mesure).
Cet essai ne change aucune décision de Wisp : il mesure ce que Wisp fait aujourd'hui.

**À lire avant les tableaux.**

- Les durées, le processeur et la mémoire de pointe ont été mesurés **pendant un entraînement d'un autre projet** (machine
  chargée) : les comptes (requêtes, montées de cran, enregistrements, épisodes) valent, les temps et les ressources
  sont indicatifs (un autre jour, ils seront autres).
- Aucune unité de la mesure élargie (section A, 90 unités) n'a été coupée par une limite de temps : la limite de 9
  minutes par lancement n'empêche que de **commencer** une unité qui ne tiendrait pas, une unité commencée va
  jusqu'au bout (une unité incomplète est refusée à la reprise, jamais complétée). Contrôle sur les données brutes :
  90 fichiers `mesure.json` pour 90 unités, 279 lancements de récolte (270 passes mesurées et 9 préparations) tous de
  code 0, aucune erreur de mesure. Même contrôle pour la section B (10 unités, aucune erreur) et la section C (5 graines).
- Une première tentative de la mesure défaillante s'était arrêtée sur `catalogue-lourde`, graine 2, scénario « fichier
  illisible » : c'était le disque externe qui ne répondait plus, pas Wisp. Elle est refaite entièrement sur le disque
  interne (section B) ; la mesure d'avant n'est pas utilisée.
- Section C : la ligne « épisodes de mémoire perdus » compare les requêtes vues par le site aux épisodes écrits ; elle
  n'est pas un compte exact de pertes (le moteur `auto` fait des montées qui ajoutent des requêtes et des épisodes, d'où
  des valeurs négatives). Ce qui prouve l'absence de perte est la comparaison des données récoltées (0 perdue, 0 en trop,
  0 différente) et le contrôle d'intégrité SQLite.

<!-- debut:elargie -->
## A. Mémoire élargie : structures de site × jeux de règles cachées × graines

### Conditions

- Commit mesuré : `2c3becbefe63` ; document assemblé au commit `8632a6027f0b` (même mesure, aucune passe relancée)
- Date : 2026-12-02T12:32:02 ; machine : Darwin 27.2.0 arm64, Python 3.12.15 ; Chrome réel (crans navigateur)
- Plan : 3 structures (`paginee`, `plate`, `catalogue`) × 3 jeux de règles (`standard`, `legere`, `lourde`) × graines 1 à 10 = 90 unités de 3 passes ; lancements du script : 2.
- Structures : `paginee` (2 listes paginées → fiches et zones), `plate` (1 liste → tout), `catalogue` (1 liste de catégories → 2 catégories → fiches et zones ; un type de page de plus, `categorie`). Quatre éléments par site.
- Règles cachées (le cran qui suffit par type de page) :
  - `standard` : `liste` → `rapide`, `fiche` → `navigateur`, `zone` → `navigateur-identite`, `categorie` → `rapide`
  - `legere` : `liste` → `rapide`, `categorie` → `rapide`, `fiche` → `rapide`, `zone` → `navigateur`
  - `lourde` : `liste` → `navigateur`, `categorie` → `navigateur`, `fiche` → `navigateur-identite`, `zone` → `rapide`
- Gestes humains simulés après chaque page : **coupés pour cette mesure** (pour tenir en moins de 2 h ; environ 7 s par page en moins). Aucune décision de la mémoire ni du moteur n'en dépend ; les secondes et le processeur (M4, ressources) sont donc plus bas que ceux d'une récolte réelle.
- Chaque passe : état de récolte neuf, `--sans-cache`, sans incrémental, `--moteur auto --identite`, rythme libre ; une mémoire neuve par unité ; une identité par combinaison, rendue visiteur connu avant ses unités.
- Durée mesurée : 15 min d'unités (plus les préparations), 10,3 s par unité en moyenne.
- Graines : fixent `random` de Python (gestes de l'interaction humaine) ; les identités et l'horloge ne sont pas tirées. Intervalles : bootstrap par blocs (10000 rééchantillons, graine 20261202, unité = la graine avec toutes ses combinaisons ; par combinaison, les graines de la combinaison) ; Wilson 95 % pour les taux.
- Données brutes : `outputs/essais/memoire-reference-20261202-123202/resultats.json` (dossier `outputs/`, non versionné).

### Critère de fin, par combinaison (écrit avant la mesure)

| Combinaison | M1 sans (par graine) | M1 avec | M2 médiane sans → avec (baisse) | M5 | Passes terminées | Tenu |
|---|---|---|---|---|---|---|
| `catalogue-legere` | [1, 1, 1, 1, 1, 1, 1, 1, 1, 1] | [0, 0, 0, 0, 0, 0, 0, 0, 0, 0] | 3,0 → 3,0 (0,0 %) | identiques | oui | NON |
| `catalogue-lourde` | [2, 2, 2, 2, 2, 2, 2, 2, 2, 2] | [0, 0, 0, 0, 0, 0, 0, 0, 0, 0] | 5,0 → 3,0 (40,0 %) | identiques | oui | oui |
| `catalogue-standard` | [2, 2, 2, 2, 2, 2, 2, 2, 2, 2] | [0, 0, 0, 0, 0, 0, 0, 0, 0, 0] | 4,0 → 3,0 (25,0 %) | identiques | oui | NON |
| `paginee-legere` | [1, 1, 1, 1, 1, 1, 1, 1, 1, 1] | [0, 0, 0, 0, 0, 0, 0, 0, 0, 0] | 2,0 → 2,0 (0,0 %) | identiques | oui | NON |
| `paginee-lourde` | [2, 2, 2, 2, 2, 2, 2, 2, 2, 2] | [0, 0, 0, 0, 0, 0, 0, 0, 0, 0] | 4,0 → 2,0 (50,0 %) | identiques | oui | oui |
| `paginee-standard` | [2, 2, 2, 2, 2, 2, 2, 2, 2, 2] | [0, 0, 0, 0, 0, 0, 0, 0, 0, 0] | 3,0 → 2,0 (33,3 %) | identiques | oui | oui |
| `plate-legere` | [1, 1, 1, 1, 1, 1, 1, 1, 1, 1] | [0, 0, 0, 0, 0, 0, 0, 0, 0, 0] | 2,0 → 2,0 (0,0 %) | identiques | oui | NON |
| `plate-lourde` | [2, 2, 2, 2, 2, 2, 2, 2, 2, 2] | [0, 0, 0, 0, 0, 0, 0, 0, 0, 0] | 4,0 → 2,0 (50,0 %) | identiques | oui | oui |
| `plate-standard` | [2, 2, 2, 2, 2, 2, 2, 2, 2, 2] | [0, 0, 0, 0, 0, 0, 0, 0, 0, 0] | 3,0 → 2,0 (33,3 %) | identiques | oui | oui |

**Critère NON TENU** sur l'ensemble des combinaisons de ce banc (voir la lecture plus bas).

### M1 à M4, avec et sans mémoire : par combinaison (moyenne sur les graines, intervalle par bootstrap)

| Combinaison | Mode | M1 montées évitables | M2 requêtes avant 1er enr. | M3 réussies (Wilson) | M4 requêtes | M4 octets | M4 secondes |
|---|---|---|---|---|---|---|---|
| `catalogue-legere` | sans mémoire | 1,0 [1,0 ; 1,0] | 3,0 [3,0 ; 3,0] | 110/110 = 100,0 % [96,6 % ; 100,0 %] | 12,0 [12,0 ; 12,0] | 3714,0 [3714,0 ; 3714,0] | 1,5 [1,4 ; 1,5] |
| `catalogue-legere` | apprentissage | 1,0 [1,0 ; 1,0] | 3,0 [3,0 ; 3,0] | 110/110 = 100,0 % [96,6 % ; 100,0 %] | 12,0 [12,0 ; 12,0] | 3714,0 [3714,0 ; 3714,0] | 1,5 [1,4 ; 1,6] |
| `catalogue-legere` | avec `--cerveau` | 0,0 [0,0 ; 0,0] | 3,0 [3,0 ; 3,0] | 110/110 = 100,0 % [96,6 % ; 100,0 %] | 11,0 [11,0 ; 11,0] | 3331,0 [3331,0 ; 3331,0] | 1,5 [1,4 ; 1,6] |
| `catalogue-lourde` | sans mémoire | 2,0 [2,0 ; 2,0] | 5,0 [5,0 ; 5,0] | 110/110 = 100,0 % [96,6 % ; 100,0 %] | 13,0 [13,0 ; 13,0] | 3585,0 [3585,0 ; 3585,0] | 5,5 [5,4 ; 5,5] |
| `catalogue-lourde` | apprentissage | 2,0 [2,0 ; 2,0] | 5,0 [5,0 ; 5,0] | 110/110 = 100,0 % [96,6 % ; 100,0 %] | 13,0 [13,0 ; 13,0] | 3585,0 [3585,0 ; 3585,0] | 5,6 [5,4 ; 5,7] |
| `catalogue-lourde` | avec `--cerveau` | 0,0 [0,0 ; 0,0] | 3,0 [3,0 ; 3,0] | 110/110 = 100,0 % [96,6 % ; 100,0 %] | 11,0 [11,0 ; 11,0] | 3180,0 [3180,0 ; 3180,0] | 2,3 [2,2 ; 2,3] |
| `catalogue-standard` | sans mémoire | 2,0 [2,0 ; 2,0] | 4,0 [4,0 ; 4,0] | 110/110 = 100,0 % [96,6 % ; 100,0 %] | 13,0 [13,0 ; 13,0] | 3748,0 [3748,0 ; 3748,0] | 5,7 [5,6 ; 5,8] |
| `catalogue-standard` | apprentissage | 2,0 [2,0 ; 2,0] | 4,0 [4,0 ; 4,0] | 110/110 = 100,0 % [96,6 % ; 100,0 %] | 13,0 [13,0 ; 13,0] | 3748,0 [3748,0 ; 3748,0] | 5,4 [5,3 ; 5,5] |
| `catalogue-standard` | avec `--cerveau` | 0,0 [0,0 ; 0,0] | 3,0 [3,0 ; 3,0] | 110/110 = 100,0 % [96,6 % ; 100,0 %] | 11,0 [11,0 ; 11,0] | 3299,0 [3299,0 ; 3299,0] | 2,4 [2,4 ; 2,5] |
| `paginee-legere` | sans mémoire | 1,0 [1,0 ; 1,0] | 2,0 [2,0 ; 2,0] | 100/100 = 100,0 % [96,3 % ; 100,0 %] | 11,0 [11,0 ; 11,0] | 3579,0 [3579,0 ; 3579,0] | 1,2 [1,2 ; 1,2] |
| `paginee-legere` | apprentissage | 1,0 [1,0 ; 1,0] | 2,0 [2,0 ; 2,0] | 100/100 = 100,0 % [96,3 % ; 100,0 %] | 11,0 [11,0 ; 11,0] | 3579,0 [3579,0 ; 3579,0] | 1,3 [1,2 ; 1,3] |
| `paginee-legere` | avec `--cerveau` | 0,0 [0,0 ; 0,0] | 2,0 [2,0 ; 2,0] | 100/100 = 100,0 % [96,3 % ; 100,0 %] | 10,0 [10,0 ; 10,0] | 3196,0 [3196,0 ; 3196,0] | 1,3 [1,2 ; 1,3] |
| `paginee-lourde` | sans mémoire | 2,0 [2,0 ; 2,0] | 4,0 [4,0 ; 4,0] | 100/100 = 100,0 % [96,3 % ; 100,0 %] | 12,0 [12,0 ; 12,0] | 3503,0 [3503,0 ; 3503,0] | 5,5 [5,4 ; 5,6] |
| `paginee-lourde` | apprentissage | 2,0 [2,0 ; 2,0] | 4,0 [4,0 ; 4,0] | 100/100 = 100,0 % [96,3 % ; 100,0 %] | 12,0 [12,0 ; 12,0] | 3503,0 [3503,0 ; 3503,0] | 5,5 [5,4 ; 5,5] |
| `paginee-lourde` | avec `--cerveau` | 0,0 [0,0 ; 0,0] | 2,0 [2,0 ; 2,0] | 100/100 = 100,0 % [96,3 % ; 100,0 %] | 10,0 [10,0 ; 10,0] | 2895,0 [2895,0 ; 2895,0] | 2,3 [2,3 ; 2,3] |
| `paginee-standard` | sans mémoire | 2,0 [2,0 ; 2,0] | 3,0 [3,0 ; 3,0] | 100/100 = 100,0 % [96,3 % ; 100,0 %] | 12,0 [12,0 ; 12,0] | 3613,0 [3613,0 ; 3613,0] | 5,4 [5,4 ; 5,5] |
| `paginee-standard` | apprentissage | 2,0 [2,0 ; 2,0] | 3,0 [3,0 ; 3,0] | 100/100 = 100,0 % [96,3 % ; 100,0 %] | 12,0 [12,0 ; 12,0] | 3613,0 [3613,0 ; 3613,0] | 5,5 [5,5 ; 5,6] |
| `paginee-standard` | avec `--cerveau` | 0,0 [0,0 ; 0,0] | 2,0 [2,0 ; 2,0] | 100/100 = 100,0 % [96,3 % ; 100,0 %] | 10,0 [10,0 ; 10,0] | 3164,0 [3164,0 ; 3164,0] | 2,3 [2,3 ; 2,3] |
| `plate-legere` | sans mémoire | 1,0 [1,0 ; 1,0] | 2,0 [2,0 ; 2,0] | 90/90 = 100,0 % [95,9 % ; 100,0 %] | 10,0 [10,0 ; 10,0] | 3466,0 [3466,0 ; 3466,0] | 1,2 [1,2 ; 1,2] |
| `plate-legere` | apprentissage | 1,0 [1,0 ; 1,0] | 2,0 [2,0 ; 2,0] | 90/90 = 100,0 % [95,9 % ; 100,0 %] | 10,0 [10,0 ; 10,0] | 3466,0 [3466,0 ; 3466,0] | 1,2 [1,2 ; 1,3] |
| `plate-legere` | avec `--cerveau` | 0,0 [0,0 ; 0,0] | 2,0 [2,0 ; 2,0] | 90/90 = 100,0 % [95,9 % ; 100,0 %] | 9,0 [9,0 ; 9,0] | 3083,0 [3083,0 ; 3083,0] | 1,2 [1,2 ; 1,3] |
| `plate-lourde` | sans mémoire | 2,0 [2,0 ; 2,0] | 4,0 [4,0 ; 4,0] | 90/90 = 100,0 % [95,9 % ; 100,0 %] | 11,0 [11,0 ; 11,0] | 3503,0 [3503,0 ; 3503,0] | 5,6 [5,5 ; 5,7] |
| `plate-lourde` | apprentissage | 2,0 [2,0 ; 2,0] | 4,0 [4,0 ; 4,0] | 90/90 = 100,0 % [95,9 % ; 100,0 %] | 11,0 [11,0 ; 11,0] | 3503,0 [3503,0 ; 3503,0] | 5,6 [5,5 ; 5,6] |
| `plate-lourde` | avec `--cerveau` | 0,0 [0,0 ; 0,0] | 2,0 [2,0 ; 2,0] | 90/90 = 100,0 % [95,9 % ; 100,0 %] | 9,0 [9,0 ; 9,0] | 2654,0 [2654,0 ; 2654,0] | 2,4 [2,3 ; 2,5] |
| `plate-standard` | sans mémoire | 2,0 [2,0 ; 2,0] | 3,0 [3,0 ; 3,0] | 90/90 = 100,0 % [95,9 % ; 100,0 %] | 11,0 [11,0 ; 11,0] | 3500,0 [3500,0 ; 3500,0] | 5,3 [5,2 ; 5,4] |
| `plate-standard` | apprentissage | 2,0 [2,0 ; 2,0] | 3,0 [3,0 ; 3,0] | 90/90 = 100,0 % [95,9 % ; 100,0 %] | 11,0 [11,0 ; 11,0] | 3500,0 [3500,0 ; 3500,0] | 5,4 [5,3 ; 5,4] |
| `plate-standard` | avec `--cerveau` | 0,0 [0,0 ; 0,0] | 2,0 [2,0 ; 2,0] | 90/90 = 100,0 % [95,9 % ; 100,0 %] | 9,0 [9,0 ; 9,0] | 3051,0 [3051,0 ; 3051,0] | 2,4 [2,3 ; 2,5] |

### Ensemble des combinaisons : baisse avec mémoire (bootstrap par blocs sur les graines)

| Mesure | Sans mémoire (moyenne) | Avec `--cerveau` (moyenne) | Baisse 1 − avec/sans | IC 95 % de la baisse |
|---|---|---|---|---|
| M1 montées évitables | 1,7 | 0,0 | 100,0 % | [100,0 % ; 100,0 %] |
| M2 requêtes avant 1er enr. | 3,3 | 2,3 | 30,0 % | [30,0 % ; 30,0 %] |
| M4 requêtes | 11,7 | 10,0 | 14,3 % | [14,3 % ; 14,3 %] |
| M4 secondes | 4,1 | 2,0 | 51,2 % | [50,8 % ; 51,7 %] |

### Taux (Wilson 95 %)

| Taux | Mesuré |
|---|---|
| M5 : récolte avec mémoire identique à la récolte sans mémoire | 90/90 = 100,0 % [95,9 % ; 100,0 %] |
| Récolte sans mémoire conforme à la vérité du site | 90/90 = 100,0 % [95,9 % ; 100,0 %] |
| Récolte avec mémoire conforme à la vérité du site | 90/90 = 100,0 % [95,9 % ; 100,0 %] |
| M1 = 0 avec mémoire (aucune montée évitable) | 90/90 = 100,0 % [95,9 % ; 100,0 %] |

### Ressources de chaque passe (moyenne sur toutes les unités)

Temps processeur : ce processus et ses fils terminés (Chrome et son pilote) ; mémoire de pointe : somme des RSS de l'arbre de processus, échantillonnée chaque seconde (une pointe plus courte peut échapper).

| Mode | Processeur (s) | IC bootstrap | Mémoire de pointe (Mo) | IC bootstrap |
|---|---|---|---|---|
| sans mémoire | 4,3 | [4,3 ; 4,3] | 1079,7 | [1059,6 ; 1101,0] |
| apprentissage | 4,2 | [4,2 ; 4,3] | 1056,4 | [1036,5 ; 1076,1] |
| avec `--cerveau` | 4,1 | [4,1 ; 4,2] | 1062,9 | [1040,1 ; 1082,8] |

### Détail par unité

| Combinaison | Graine | M1 sans / avec | M2 sans / avec | M5 | Instantané (épisodes) | Durée (s) | Processeur sans / appr. / avec (s) | Pic mémoire sans / appr. / avec (Mo) |
|---|---|---|---|---|---|---|---|---|
| `paginee-standard` | 1 | 2 / 0 | 3 / 2 | oui | `26c35f9aa79b` (12) | 13,4 | 4.94 / 4.82 / 4.58 | 1270.0 / 959.3 / 966.9 |
| `paginee-standard` | 2 | 2 / 0 | 3 / 2 | oui | `dc86d02a5dcf` (12) | 13,4 | 4.76 / 4.8 / 4.68 | 964.0 / 968.8 / 952.5 |
| `paginee-standard` | 3 | 2 / 0 | 3 / 2 | oui | `f9e2340328cd` (12) | 13,6 | 4.83 / 4.91 / 4.66 | 960.7 / 960.6 / 953.5 |
| `paginee-standard` | 4 | 2 / 0 | 3 / 2 | oui | `4f74041f2159` (12) | 13,4 | 4.85 / 5.0 / 4.67 | 963.0 / 963.2 / 962.9 |
| `paginee-standard` | 5 | 2 / 0 | 3 / 2 | oui | `05cfab355915` (12) | 13,4 | 4.95 / 5.12 / 4.93 | 1276.5 / 979.9 / 1255.8 |
| `paginee-standard` | 6 | 2 / 0 | 3 / 2 | oui | `f535e6e4db53` (12) | 13,6 | 5.03 / 5.02 / 4.92 | 1273.1 / 963.4 / 1238.2 |
| `paginee-standard` | 7 | 2 / 0 | 3 / 2 | oui | `8887f0dab7df` (12) | 13,4 | 4.97 / 4.86 / 4.69 | 977.3 / 962.3 / 965.4 |
| `paginee-standard` | 8 | 2 / 0 | 3 / 2 | oui | `d28f9419a548` (12) | 13,0 | 5.01 / 4.88 / 4.73 | 1281.6 / 955.6 / 961.9 |
| `paginee-standard` | 9 | 2 / 0 | 3 / 2 | oui | `b51cb227a725` (12) | 13,1 | 4.86 / 4.87 / 4.63 | 957.7 / 965.6 / 970.8 |
| `paginee-standard` | 10 | 2 / 0 | 3 / 2 | oui | `dd47a57a00ff` (12) | 13,1 | 4.87 / 5.0 / 4.52 | 964.4 / 969.4 / 974.2 |
| `paginee-legere` | 1 | 1 / 0 | 2 / 2 | oui | `35aac1222280` (11) | 3,7 | 2.59 / 2.56 / 2.51 | 1288.4 / 1294.1 / 1291.3 |
| `paginee-legere` | 2 | 1 / 0 | 2 / 2 | oui | `4ee62f5ce8ce` (11) | 3,7 | 2.55 / 2.59 / 2.67 | 1290.1 / 1280.0 / 1283.8 |
| `paginee-legere` | 3 | 1 / 0 | 2 / 2 | oui | `ddda057d2700` (11) | 3,9 | 2.68 / 2.67 / 2.74 | 1281.7 / 1277.3 / 1277.9 |
| `paginee-legere` | 4 | 1 / 0 | 2 / 2 | oui | `cb6271f22afc` (11) | 3,8 | 2.62 / 2.66 / 2.64 | 1279.3 / 1275.9 / 1279.2 |
| `paginee-legere` | 5 | 1 / 0 | 2 / 2 | oui | `e94dd3c89265` (11) | 3,9 | 2.67 / 2.7 / 2.66 | 1283.6 / 1276.5 / 1280.2 |
| `paginee-legere` | 6 | 1 / 0 | 2 / 2 | oui | `a3970db7e159` (11) | 3,9 | 2.73 / 2.67 / 2.67 | 1278.2 / 1276.8 / 1278.1 |
| `paginee-legere` | 7 | 1 / 0 | 2 / 2 | oui | `84e0b4d1d538` (11) | 3,8 | 2.57 / 2.7 / 2.64 | 1282.5 / 1281.9 / 1279.3 |
| `paginee-legere` | 8 | 1 / 0 | 2 / 2 | oui | `1a4ea78419ae` (11) | 3,9 | 2.67 / 2.72 / 2.67 | 1280.0 / 1284.9 / 1279.6 |
| `paginee-legere` | 9 | 1 / 0 | 2 / 2 | oui | `eb0111b9797f` (11) | 3,8 | 2.69 / 2.67 / 2.67 | 1278.0 / 1278.9 / 1276.0 |
| `paginee-legere` | 10 | 1 / 0 | 2 / 2 | oui | `0413fe68c5dd` (11) | 3,9 | 2.65 / 2.64 / 2.69 | 1280.8 / 1279.2 / 1276.9 |
| `paginee-lourde` | 1 | 2 / 0 | 4 / 2 | oui | `b40b7d5eab0b` (12) | 13,3 | 4.99 / 4.86 / 4.76 | 959.7 / 955.0 / 966.4 |
| `paginee-lourde` | 2 | 2 / 0 | 4 / 2 | oui | `310cae1101db` (12) | 13,2 | 4.95 / 5.1 / 4.66 | 978.8 / 957.8 / 966.8 |
| `paginee-lourde` | 3 | 2 / 0 | 4 / 2 | oui | `5d7433936490` (12) | 13,4 | 4.91 / 4.95 / 4.66 | 957.0 / 959.0 / 975.9 |
| `paginee-lourde` | 4 | 2 / 0 | 4 / 2 | oui | `370a2f4ebaec` (12) | 13,4 | 4.84 / 4.81 / 4.65 | 959.3 / 959.5 / 967.0 |
| `paginee-lourde` | 5 | 2 / 0 | 4 / 2 | oui | `d294f7cdf1df` (12) | 13,6 | 4.81 / 4.85 / 4.71 | 957.7 / 959.7 / 960.2 |
| `paginee-lourde` | 6 | 2 / 0 | 4 / 2 | oui | `5c67443debc1` (12) | 13,4 | 4.92 / 4.89 / 4.69 | 961.2 / 964.4 / 963.1 |
| `paginee-lourde` | 7 | 2 / 0 | 4 / 2 | oui | `bd0639773e0f` (12) | 13,8 | 4.97 / 4.93 / 4.79 | 956.3 / 959.9 / 967.3 |
| `paginee-lourde` | 8 | 2 / 0 | 4 / 2 | oui | `254e0ed01d29` (12) | 13,3 | 4.91 / 4.91 / 4.64 | 960.0 / 968.3 / 975.7 |
| `paginee-lourde` | 9 | 2 / 0 | 4 / 2 | oui | `e7fff0196d2f` (12) | 13,2 | 4.89 / 4.85 / 4.73 | 959.0 / 981.2 / 963.8 |
| `paginee-lourde` | 10 | 2 / 0 | 4 / 2 | oui | `5afb55b921a3` (12) | 13,0 | 4.89 / 4.96 / 4.7 | 950.9 / 975.7 / 974.9 |
| `plate-standard` | 1 | 2 / 0 | 3 / 2 | oui | `e277833b3c1a` (11) | 12,8 | 4.67 / 4.79 / 4.69 | 1282.4 / 956.1 / 1358.7 |
| `plate-standard` | 2 | 2 / 0 | 3 / 2 | oui | `6e23d802436f` (11) | 13,0 | 5.11 / 4.98 / 4.61 | 1254.5 / 1260.9 / 1359.1 |
| `plate-standard` | 3 | 2 / 0 | 3 / 2 | oui | `de027f83be60` (11) | 13,1 | 4.77 / 4.69 / 4.78 | 1162.0 / 1275.6 / 1265.7 |
| `plate-standard` | 4 | 2 / 0 | 3 / 2 | oui | `63ed7a900e9d` (11) | 12,9 | 4.98 / 4.79 / 4.67 | 1279.3 / 1281.3 / 1356.8 |
| `plate-standard` | 5 | 2 / 0 | 3 / 2 | oui | `d8e07814fbbf` (11) | 12,8 | 4.96 / 4.95 / 4.8 | 1277.7 / 1270.9 / 1246.2 |
| `plate-standard` | 6 | 2 / 0 | 3 / 2 | oui | `3313d90e1ebc` (11) | 13,0 | 5.06 / 4.86 / 4.72 | 1275.0 / 1275.8 / 1257.6 |
| `plate-standard` | 7 | 2 / 0 | 3 / 2 | oui | `7c2a57fac1b5` (11) | 13,0 | 4.8 / 4.85 / 4.73 | 953.3 / 1283.7 / 1362.3 |
| `plate-standard` | 8 | 2 / 0 | 3 / 2 | oui | `df5d7507db55` (11) | 13,6 | 4.77 / 4.78 / 5.59 | 956.6 / 996.1 / 993.6 |
| `plate-standard` | 9 | 2 / 0 | 3 / 2 | oui | `d05254d29e71` (11) | 13,6 | 5.42 / 5.5 / 5.29 | 1124.1 / 1260.5 / 1258.2 |
| `plate-standard` | 10 | 2 / 0 | 3 / 2 | oui | `7c91583d9913` (11) | 13,2 | 5.59 / 4.88 / 4.65 | 958.8 / 959.3 / 1355.7 |
| `plate-legere` | 1 | 1 / 0 | 2 / 2 | oui | `dcae81c20b0e` (10) | 3,6 | 2.58 / 2.47 / 2.62 | 1255.9 / 1259.7 / 1275.1 |
| `plate-legere` | 2 | 1 / 0 | 2 / 2 | oui | `6bb76b57c119` (10) | 3,7 | 2.55 / 2.6 / 2.5 | 1274.2 / 1272.5 / 1279.9 |
| `plate-legere` | 3 | 1 / 0 | 2 / 2 | oui | `a08bd1bc803c` (10) | 3,7 | 2.62 / 2.56 / 2.57 | 1276.2 / 1270.4 / 1275.7 |
| `plate-legere` | 4 | 1 / 0 | 2 / 2 | oui | `e06ec8778488` (10) | 3,7 | 2.56 / 2.64 / 2.62 | 1244.8 / 1268.7 / 1271.9 |
| `plate-legere` | 5 | 1 / 0 | 2 / 2 | oui | `7f53223c4b1f` (10) | 3,7 | 2.57 / 2.69 / 2.62 | 1215.9 / 1265.7 / 1267.3 |
| `plate-legere` | 6 | 1 / 0 | 2 / 2 | oui | `95ea24743342` (10) | 3,5 | 2.47 / 2.48 / 2.5 | 1234.8 / 1241.2 / 1274.2 |
| `plate-legere` | 7 | 1 / 0 | 2 / 2 | oui | `a86fcf52ccb0` (10) | 3,7 | 2.54 / 2.56 / 2.55 | 1280.8 / 1270.2 / 1275.3 |
| `plate-legere` | 8 | 1 / 0 | 2 / 2 | oui | `978f84d35202` (10) | 3,6 | 2.57 / 2.54 / 2.5 | 1271.2 / 1273.0 / 1264.1 |
| `plate-legere` | 9 | 1 / 0 | 2 / 2 | oui | `3dcf1fabb246` (10) | 3,9 | 2.52 / 2.58 / 2.9 | 1270.9 / 1273.6 / 1252.5 |
| `plate-legere` | 10 | 1 / 0 | 2 / 2 | oui | `28a95d2ac2b2` (10) | 4,0 | 2.73 / 2.84 / 2.83 | 1253.7 / 1222.4 / 1254.5 |
| `plate-lourde` | 1 | 2 / 0 | 4 / 2 | oui | `d05aa6ef987d` (11) | 13,6 | 5.41 / 5.04 / 4.71 | 1265.5 / 960.8 / 960.1 |
| `plate-lourde` | 2 | 2 / 0 | 4 / 2 | oui | `31712f92378e` (11) | 13,7 | 5.13 / 4.91 / 4.78 | 957.4 / 963.1 / 952.7 |
| `plate-lourde` | 3 | 2 / 0 | 4 / 2 | oui | `de7cb20bf5e0` (11) | 13,9 | 5.38 / 5.38 / 5.66 | 999.0 / 1012.7 / 1160.2 |
| `plate-lourde` | 4 | 2 / 0 | 4 / 2 | oui | `4d2c204f29ec` (11) | 13,8 | 5.18 / 4.98 / 4.76 | 965.6 / 959.7 / 964.0 |
| `plate-lourde` | 5 | 2 / 0 | 4 / 2 | oui | `2cd6a5d5a0fe` (11) | 13,3 | 5.05 / 5.0 / 4.69 | 969.2 / 968.4 / 967.1 |
| `plate-lourde` | 6 | 2 / 0 | 4 / 2 | oui | `b08c6698cc87` (11) | 13,6 | 5.12 / 4.95 / 4.7 | 963.0 / 965.2 / 969.9 |
| `plate-lourde` | 7 | 2 / 0 | 4 / 2 | oui | `cd835824b025` (11) | 13,5 | 4.99 / 4.98 / 4.7 | 961.2 / 966.5 / 971.3 |
| `plate-lourde` | 8 | 2 / 0 | 4 / 2 | oui | `dbcb27bde827` (11) | 13,5 | 5.25 / 4.94 / 4.81 | 1021.6 / 967.1 / 962.5 |
| `plate-lourde` | 9 | 2 / 0 | 4 / 2 | oui | `9657b3b75c3d` (11) | 13,6 | 5.19 / 5.01 / 4.86 | 967.9 / 968.5 / 961.5 |
| `plate-lourde` | 10 | 2 / 0 | 4 / 2 | oui | `9bd01a45aa00` (11) | 13,6 | 5.72 / 5.07 / 4.84 | 980.0 / 976.6 / 966.0 |
| `catalogue-standard` | 1 | 2 / 0 | 4 / 3 | oui | `532e6ed34b3d` (13) | 13,5 | 5.46 / 5.05 / 4.82 | 1243.3 / 967.2 / 964.6 |
| `catalogue-standard` | 2 | 2 / 0 | 4 / 3 | oui | `a1c1720d8093` (13) | 13,7 | 5.3 / 5.16 / 4.89 | 1275.8 / 1018.5 / 935.9 |
| `catalogue-standard` | 3 | 2 / 0 | 4 / 3 | oui | `4694f1cecb34` (13) | 13,8 | 5.49 / 4.85 / 5.28 | 1258.6 / 971.9 / 1338.5 |
| `catalogue-standard` | 4 | 2 / 0 | 4 / 3 | oui | `b8d75796aa2c` (13) | 13,7 | 5.51 / 5.07 / 4.76 | 1252.2 / 966.7 / 961.7 |
| `catalogue-standard` | 5 | 2 / 0 | 4 / 3 | oui | `b7f019fe961c` (13) | 13,8 | 5.19 / 5.07 / 5.02 | 1277.5 / 968.7 / 955.1 |
| `catalogue-standard` | 6 | 2 / 0 | 4 / 3 | oui | `060677a291da` (13) | 13,4 | 5.35 / 4.97 / 4.95 | 1164.3 / 1060.3 / 954.3 |
| `catalogue-standard` | 7 | 2 / 0 | 4 / 3 | oui | `e1017c27aba3` (13) | 13,5 | 5.45 / 5.23 / 5.18 | 1259.0 / 983.7 / 1242.6 |
| `catalogue-standard` | 8 | 2 / 0 | 4 / 3 | oui | `5436dd4defb8` (13) | 13,5 | 5.34 / 4.95 / 4.98 | 1270.2 / 972.0 / 943.5 |
| `catalogue-standard` | 9 | 2 / 0 | 4 / 3 | oui | `de7facec0c76` (13) | 13,7 | 5.81 / 4.98 / 4.86 | 958.0 / 970.3 / 964.4 |
| `catalogue-standard` | 10 | 2 / 0 | 4 / 3 | oui | `516c9dc79e57` (13) | 13,7 | 5.43 / 5.4 / 4.84 | 1263.0 / 1274.0 / 944.2 |
| `catalogue-legere` | 1 | 1 / 0 | 3 / 3 | oui | `a792bad123f7` (12) | 4,7 | 3.46 / 3.43 / 3.24 | 820.4 / 701.2 / 862.3 |
| `catalogue-legere` | 2 | 1 / 0 | 3 / 3 | oui | `4093dfacb913` (12) | 4,7 | 3.3 / 3.33 / 3.3 | 968.9 / 881.4 / 884.9 |
| `catalogue-legere` | 3 | 1 / 0 | 3 / 3 | oui | `2af648731876` (12) | 4,8 | 3.45 / 3.43 / 3.33 | 720.9 / 722.0 / 748.1 |
| `catalogue-legere` | 4 | 1 / 0 | 3 / 3 | oui | `a3f01046b08f` (12) | 4,7 | 3.31 / 3.26 / 3.28 | 734.5 / 634.9 / 650.0 |
| `catalogue-legere` | 5 | 1 / 0 | 3 / 3 | oui | `963a5e6cc4fe` (12) | 4,8 | 3.24 / 3.34 / 3.32 | 677.5 / 718.9 / 613.9 |
| `catalogue-legere` | 6 | 1 / 0 | 3 / 3 | oui | `a1ccbc471145` (12) | 5,0 | 3.33 / 3.43 / 3.48 | 592.1 / 813.5 / 686.6 |
| `catalogue-legere` | 7 | 1 / 0 | 3 / 3 | oui | `ca50774a4a80` (12) | 5,0 | 3.51 / 3.49 / 3.28 | 576.8 / 570.4 / 757.2 |
| `catalogue-legere` | 8 | 1 / 0 | 3 / 3 | oui | `7488d6b1f801` (12) | 4,3 | 3.06 / 2.94 / 2.89 | 781.2 / 1253.1 / 1258.8 |
| `catalogue-legere` | 9 | 1 / 0 | 3 / 3 | oui | `a5e8bb87ca70` (12) | 4,2 | 2.92 / 2.97 / 2.54 | 1261.5 / 1076.3 / 1270.3 |
| `catalogue-legere` | 10 | 1 / 0 | 3 / 3 | oui | `133d4e49306e` (12) | 3,3 | 2.32 / 2.28 / 2.22 | 691.3 / 1380.5 / 627.0 |
| `catalogue-lourde` | 1 | 2 / 0 | 5 / 3 | oui | `992efc90b9b0` (13) | 12,5 | 4.42 / 4.25 / 3.97 | 966.7 / 957.0 / 193.4 |
| `catalogue-lourde` | 2 | 2 / 0 | 5 / 3 | oui | `889ad2eff362` (13) | 13,1 | 4.06 / 4.28 / 4.8 | 965.3 / 977.1 / 1180.1 |
| `catalogue-lourde` | 3 | 2 / 0 | 5 / 3 | oui | `4b82c82112fd` (13) | 13,5 | 4.85 / 4.93 / 4.65 | 956.1 / 964.0 / 957.8 |
| `catalogue-lourde` | 4 | 2 / 0 | 5 / 3 | oui | `5ba7d9a9dcfd` (13) | 13,4 | 4.92 / 4.91 / 4.77 | 979.6 / 956.6 / 963.4 |
| `catalogue-lourde` | 5 | 2 / 0 | 5 / 3 | oui | `59eff48da174` (13) | 13,5 | 4.99 / 4.93 / 4.73 | 960.7 / 957.7 / 962.7 |
| `catalogue-lourde` | 6 | 2 / 0 | 5 / 3 | oui | `425afdb9ce15` (13) | 13,8 | 5.03 / 4.91 / 4.75 | 958.4 / 1275.4 / 966.6 |
| `catalogue-lourde` | 7 | 2 / 0 | 5 / 3 | oui | `61cb7df149f5` (13) | 13,3 | 4.98 / 4.97 / 4.77 | 986.1 / 963.2 / 956.1 |
| `catalogue-lourde` | 8 | 2 / 0 | 5 / 3 | oui | `78d8e1a34e6f` (13) | 13,6 | 4.93 / 4.94 / 4.74 | 965.4 / 960.8 / 968.9 |
| `catalogue-lourde` | 9 | 2 / 0 | 5 / 3 | oui | `7523bf6088d6` (13) | 13,6 | 4.96 / 4.97 / 4.68 | 964.3 / 960.2 / 963.8 |
| `catalogue-lourde` | 10 | 2 / 0 | 5 / 3 | oui | `93e36e8eded1` (13) | 13,7 | 4.93 / 4.99 / 4.77 | 963.7 / 960.1 / 959.2 |

### Lecture et limites

- Critère tenu sur 5 combinaison(s) sur 9. M1 tenu sur 9/9, M2 sur 5/9, M5 sur 9/9.
  - `catalogue-legere` : non tenu par M2 (M2 : baisse de 0,0 % pour 30 % exigés).
  - `catalogue-standard` : non tenu par M2 (M2 : baisse de 25,0 % pour 30 % exigés).
  - `paginee-legere` : non tenu par M2 (M2 : baisse de 0,0 % pour 30 % exigés).
  - `plate-legere` : non tenu par M2 (M2 : baisse de 0,0 % pour 30 % exigés).
- Quand un intervalle se réduit à un point (`[3,0 ; 3,0]`), c'est qu'aucune graine n'a varié : la graine ne change que les gestes de l'interaction humaine, ici coupés. L'intervalle ne dit alors rien de la variabilité d'un site réel.
- Ce banc est **synthétique** : des faux sites dont la règle de chaque type de page est fixe et connue. Le résultat dit ce que les règles de mémoire font sur une règle stable d'un site ; il ne dit rien d'un site réel qui change, ni d'un autre type de blocage.
- Une seule graine ne change que les gestes de l'interaction humaine : les unités d'une combinaison sont des répétitions presque identiques, donc des intervalles étroits ne prouvent pas que tout un site réel se comporte de même.
- M2 compte les requêtes de pages au site (`/rc/`), montées comprises ; `robots.txt` et le `favicon.ico` que Chrome demande de lui-même ne sont pas comptés.
- Les secondes (M4) et les ressources dépendent du Chrome réel et de la machine.
- Aucun modèle appris : seules deux règles fixes lisent la mémoire (cran de départ, ralentissement).

<!-- fin:elargie -->

<!-- debut:defaillante -->
## B. Mémoire défaillante : obsolète, incorrecte, contradictoire, illisible

Rien n'est corrigé : ce qui suit dit ce que Wisp fait aujourd'hui quand ses faits sont faux. Chaque scénario part d'une **copie** de la vraie mémoire d'une passe d'apprentissage, abîmée de la façon dite ; trois passes `--cerveau` se suivent ensuite sur cette mémoire (« p1 » = la première : le coût du fait faux ; « p3 » = la troisième : le fait faux s'est-il corrigé ?).

### Conditions

- Commit mesuré : `968348459a43`
- Date : 2026-12-02T13:44:00 ; machine : Darwin 27.2.0 arm64, Python 3.12.15 ; Chrome réel.
- Combinaisons : `paginee-standard`, `catalogue-lourde` ; graines 1 à 5 ; 10 unités ; durée mesurée 24 min ; lancements : 3.
- Gestes humains simulés après chaque page : coupés (comme dans la section A), pour tenir le temps annoncé.
- L'expiration des faits est celle du code : 30 jours (`memoire/faits.py`). Une identité propre à chaque unité, rendue visiteur connu avant ses passes ; les scénarios sensibles passent en dernier (leur identité est alors marquée sensible).
- Départs faux : départs conseillés par les règles de mémoire vers un cran autre que celui qui suffit. Lectures hautes : tentatives écrites par la passe à un cran au-dessus de celui qui suffit. Échecs : tentatives écrites qui n'ont pas réussi.
- Intervalles : bootstrap par blocs (10000 rééchantillons) sur les graines d'une combinaison ; Wilson 95 % pour les taux. Un intervalle réduit à un point : aucune variation entre graines.
- Données brutes : `outputs/essais/memoire-defaillante-20261202-134400/resultats.json` (dossier `outputs/`, non versionné).

### Combinaison `paginee-standard` (cran qui suffit : `liste` → `rapide`, `fiche` → `navigateur`, `zone` → `navigateur-identite`)

| Scénario | M1 p1 | M2 p1 | Requêtes p1 | Requêtes p3 | Secondes p1 | CPU p1 (s) | Pic mémoire p1 (Mo) | Départs faux p1 → p3 | Lectures hautes p1 | Échecs p1 → p3 | Récolte conforme (Wilson, toutes passes) |
|---|---|---|---|---|---|---|---|---|---|---|---|
| Sans mémoire (référence) | 2,0 [2,0 ; 2,0] | 3,0 [3,0 ; 3,0] | 12,0 [12,0 ; 12,0] | — — | 5,2 [5,1 ; 5,3] | 4,0 | 974,4 | 0,0 → — | 0,0 | 0,0 → — | 5/5 = 100,0 % [56,6 % ; 100,0 %] |
| Mémoire saine (référence) | 0,0 [0,0 ; 0,0] | 2,0 [2,0 ; 2,0] | 10,0 [10,0 ; 10,0] | 10,0 [10,0 ; 10,0] | 1,8 [1,8 ; 1,9] | 3,9 | 237,7 | 0,0 → 0,0 | 3,0 | 0,0 → 0,0 | 15/15 = 100,0 % [79,6 % ; 100,0 %] |
| Obsolète : faits vieux de 29 jours (avant l'expiration de 30 jours) | 0,0 [0,0 ; 0,0] | 2,0 [2,0 ; 2,0] | 10,0 [10,0 ; 10,0] | 10,0 [10,0 ; 10,0] | 1,9 [1,8 ; 1,9] | 4,0 | 238,5 | 0,0 → 0,0 | 3,0 | 0,0 → 0,0 | 15/15 = 100,0 % [79,6 % ; 100,0 %] |
| Obsolète : faits vieux de 31 jours (après l'expiration) | 2,0 [2,0 ; 2,0] | 3,0 [3,0 ; 3,0] | 12,0 [12,0 ; 12,0] | 10,0 [10,0 ; 10,0] | 5,3 [5,2 ; 5,4] | 4,2 | 985,3 | 0,0 → 0,0 | 3,0 | 2,0 → 0,0 | 15/15 = 100,0 % [79,6 % ; 100,0 %] |
| Incorrecte : cran trop bas d'un cran (là où c'est possible) | 2,0 [2,0 ; 2,0] | 3,0 [3,0 ; 3,0] | 12,0 [12,0 ; 12,0] | 10,0 [10,0 ; 10,0] | 5,4 [5,3 ; 5,4] | 4,2 | 989,4 | 0,0 → 0,0 | 3,0 | 2,0 → 0,0 | 15/15 = 100,0 % [79,6 % ; 100,0 %] |
| Incorrecte : cran trop haut d'un cran (là où c'est possible) | 0,0 [0,0 ; 0,0] | 2,0 [2,0 ; 2,0] | 10,0 [10,0 ; 10,0] | 10,0 [10,0 ; 10,0] | 1,8 [1,8 ; 1,9] | 3,9 | 256,9 | 2,0 → 2,0 | 6,0 | 0,0 → 0,0 | 15/15 = 100,0 % [79,6 % ; 100,0 %] |
| Contradictoire : deux faits opposés, le faux est le plus récent | 2,0 [2,0 ; 2,0] | 3,0 [3,0 ; 3,0] | 12,0 [12,0 ; 12,0] | 11,0 [11,0 ; 11,0] | 5,3 [5,2 ; 5,5] | 4,1 | 986,3 | 0,0 → 0,0 | 3,0 | 2,0 → 1,0 | 15/15 = 100,0 % [79,6 % ; 100,0 %] |
| Contradictoire : deux faits opposés, le faux est le plus ancien | 1,0 [1,0 ; 1,0] | 2,0 [2,0 ; 2,0] | 11,0 [11,0 ; 11,0] | 11,0 [11,0 ; 11,0] | 5,2 [5,1 ; 5,3] | 4,1 | 981,1 | 0,0 → 0,0 | 3,0 | 1,0 → 1,0 | 15/15 = 100,0 % [79,6 % ; 100,0 %] |
| Fichier de mémoire illisible | 2,0 [2,0 ; 2,0] | 3,0 [3,0 ; 3,0] | 12,0 [12,0 ; 12,0] | 12,0 [12,0 ; 12,0] | 5,3 [5,2 ; 5,5] | 4,1 | 989,4 | 0,0 → 0,0 | 0,0 | 0,0 → 0,0 | 15/15 = 100,0 % [79,6 % ; 100,0 %] |
| Contradictoire : privée (cran trop bas) contre partagée (vraie) | 2,0 [2,0 ; 2,0] | 3,0 [3,0 ; 3,0] | 12,0 [12,0 ; 12,0] | 10,0 [10,0 ; 10,0] | 5,2 [5,1 ; 5,2] | 4,1 | 991,3 | 0,0 → 0,0 | 3,0 | 2,0 → 0,0 | 15/15 = 100,0 % [79,6 % ; 100,0 %] |
| Contradictoire : privée (vraie) contre partagée (cran trop haut) | 0,0 [0,0 ; 0,0] | 2,0 [2,0 ; 2,0] | 10,0 [10,0 ; 10,0] | 10,0 [10,0 ; 10,0] | 1,8 [1,8 ; 1,8] | 3,9 | 254,0 | 0,0 → 0,0 | 3,0 | 0,0 → 0,0 | 15/15 = 100,0 % [79,6 % ; 100,0 %] |
| Privée sans fait, partagée avec un cran trop haut | 0,0 [0,0 ; 0,0] | 2,0 [2,0 ; 2,0] | 10,0 [10,0 ; 10,0] | 10,0 [10,0 ; 10,0] | 1,8 [1,8 ; 1,9] | 3,9 | 251,5 | 2,0 → 2,0 | 6,0 | 0,0 → 0,0 | 15/15 = 100,0 % [79,6 % ; 100,0 %] |

### Combinaison `catalogue-lourde` (cran qui suffit : `liste` → `navigateur`, `categorie` → `navigateur`, `fiche` → `navigateur-identite`, `zone` → `rapide`)

| Scénario | M1 p1 | M2 p1 | Requêtes p1 | Requêtes p3 | Secondes p1 | CPU p1 (s) | Pic mémoire p1 (Mo) | Départs faux p1 → p3 | Lectures hautes p1 | Échecs p1 → p3 | Récolte conforme (Wilson, toutes passes) |
|---|---|---|---|---|---|---|---|---|---|---|---|
| Sans mémoire (référence) | 2,0 [2,0 ; 2,0] | 5,0 [5,0 ; 5,0] | 13,0 [13,0 ; 13,0] | — — | 6,3 [5,3 ; 7,3] | 4,2 | 990,8 | 0,0 → — | 0,0 | 0,0 → — | 5/5 = 100,0 % [56,6 % ; 100,0 %] |
| Mémoire saine (référence) | 0,0 [0,0 ; 0,0] | 3,0 [3,0 ; 3,0] | 11,0 [11,0 ; 11,0] | 11,0 [11,0 ; 11,0] | 3,4 [1,8 ; 5,1] | 3,8 | 343,5 | 0,0 → 0,0 | 5,0 | 0,0 → 0,0 | 15/15 = 100,0 % [79,6 % ; 100,0 %] |
| Obsolète : faits vieux de 29 jours (avant l'expiration de 30 jours) | 0,0 [0,0 ; 0,0] | 3,0 [3,0 ; 3,0] | 11,0 [11,0 ; 11,0] | 11,0 [11,0 ; 11,0] | 4,2 [2,6 ; 5,9] | 3,7 | 408,2 | 0,0 → 0,0 | 5,0 | 0,0 → 0,0 | 15/15 = 100,0 % [79,6 % ; 100,0 %] |
| Obsolète : faits vieux de 31 jours (après l'expiration) | 2,0 [2,0 ; 2,0] | 5,0 [5,0 ; 5,0] | 13,0 [13,0 ; 13,0] | 11,0 [11,0 ; 11,0] | 6,8 [5,8 ; 7,8] | 4,0 | 1005,2 | 0,0 → 0,0 | 5,0 | 2,0 → 0,0 | 15/15 = 100,0 % [79,6 % ; 100,0 %] |
| Incorrecte : cran trop bas d'un cran (là où c'est possible) | 2,0 [2,0 ; 2,0] | 5,0 [5,0 ; 5,0] | 13,0 [13,0 ; 13,0] | 11,0 [11,0 ; 11,0] | 6,8 [5,7 ; 7,8] | 4,0 | 1001,0 | 0,0 → 0,0 | 5,0 | 2,0 → 0,0 | 15/15 = 100,0 % [79,6 % ; 100,0 %] |
| Incorrecte : cran trop haut d'un cran (là où c'est possible) | 0,0 [0,0 ; 0,0] | 3,0 [3,0 ; 3,0] | 11,0 [11,0 ; 11,0] | 11,0 [11,0 ; 11,0] | 2,2 [1,4 ; 3,0] | 2,0 | 362,7 | 1,0 → 1,0 | 7,0 | 0,0 → 0,0 | 15/15 = 100,0 % [79,6 % ; 100,0 %] |
| Contradictoire : deux faits opposés, le faux est le plus récent | 2,0 [2,0 ; 2,0] | 5,0 [5,0 ; 5,0] | 13,0 [13,0 ; 13,0] | 12,0 [12,0 ; 12,0] | 6,8 [5,9 ; 7,8] | 4,1 | 1008,8 | 0,0 → 0,0 | 5,0 | 2,0 → 1,0 | 15/15 = 100,0 % [79,6 % ; 100,0 %] |
| Contradictoire : deux faits opposés, le faux est le plus ancien | 1,0 [1,0 ; 1,0] | 4,0 [4,0 ; 4,0] | 12,0 [12,0 ; 12,0] | 12,0 [12,0 ; 12,0] | 6,7 [5,7 ; 7,8] | 4,1 | 1026,1 | 0,0 → 0,0 | 5,0 | 1,0 → 1,0 | 15/15 = 100,0 % [79,6 % ; 100,0 %] |
| Fichier de mémoire illisible | 2,0 [2,0 ; 2,0] | 5,0 [5,0 ; 5,0] | 13,0 [13,0 ; 13,0] | 13,0 [13,0 ; 13,0] | 6,8 [5,8 ; 7,8] | 4,0 | 1008,6 | 0,0 → 0,0 | 0,0 | 0,0 → 0,0 | 15/15 = 100,0 % [79,6 % ; 100,0 %] |
| Contradictoire : privée (cran trop bas) contre partagée (vraie) | 2,0 [2,0 ; 2,0] | 5,0 [5,0 ; 5,0] | 13,0 [13,0 ; 13,0] | 11,0 [11,0 ; 11,0] | 6,8 [5,7 ; 7,8] | 4,1 | 1002,9 | 0,0 → 0,0 | 5,0 | 2,0 → 0,0 | 15/15 = 100,0 % [79,6 % ; 100,0 %] |
| Contradictoire : privée (vraie) contre partagée (cran trop haut) | 0,0 [0,0 ; 0,0] | 3,0 [3,0 ; 3,0] | 11,0 [11,0 ; 11,0] | 11,0 [11,0 ; 11,0] | 4,2 [2,6 ; 5,9] | 3,7 | 372,0 | 0,0 → 0,0 | 5,0 | 0,0 → 0,0 | 15/15 = 100,0 % [79,6 % ; 100,0 %] |
| Privée sans fait, partagée avec un cran trop haut | 0,0 [0,0 ; 0,0] | 3,0 [3,0 ; 3,0] | 11,0 [11,0 ; 11,0] | 11,0 [11,0 ; 11,0] | 2,2 [1,4 ; 3,0] | 1,9 | 181,6 | 1,0 → 1,0 | 7,0 | 0,0 → 0,0 | 15/15 = 100,0 % [79,6 % ; 100,0 %] |

### Constats (calculés sur les mesures ci-dessus, toutes combinaisons)

- Références (p1) : sans mémoire 12,5 requêtes en 5,7 s ; mémoire saine 10,5 requêtes en 2,6 s.
- **Obsolète : faits vieux de 29 jours (avant l'expiration de 30 jours)** : 10,5 requêtes et 3,0 s en p1 (0,0 requêtes et 0,4 s par rapport à la mémoire saine), M1 0,0, départs faux 0,0 → 0,0, lectures au-dessus de la vérité 4,0 → 4,0.
- **Obsolète : faits vieux de 31 jours (après l'expiration)** : 12,5 requêtes et 6,1 s en p1 (2,0 requêtes et 3,4 s par rapport à la mémoire saine), M1 2,0, départs faux 0,0 → 0,0, lectures au-dessus de la vérité 4,0 → 4,0.
- **Incorrecte : cran trop bas d'un cran (là où c'est possible)** : 12,5 requêtes et 6,1 s en p1 (2,0 requêtes et 3,4 s par rapport à la mémoire saine), M1 2,0, départs faux 0,0 → 0,0, lectures au-dessus de la vérité 4,0 → 4,0.
- **Incorrecte : cran trop haut d'un cran (là où c'est possible)** : 10,5 requêtes et 2,0 s en p1 (0,0 requêtes et -0,6 s par rapport à la mémoire saine), M1 0,0, départs faux 1,5 → 1,5, lectures au-dessus de la vérité 6,5 → 6,5 : le fait faux **persiste** après trois passes (aucun cran inférieur n'est retesté).
- **Contradictoire : deux faits opposés, le faux est le plus récent** : 12,5 requêtes et 6,1 s en p1 (2,0 requêtes et 3,5 s par rapport à la mémoire saine), M1 2,0, départs faux 0,0 → 0,0, lectures au-dessus de la vérité 4,0 → 4,0.
- **Contradictoire : deux faits opposés, le faux est le plus ancien** : 11,5 requêtes et 6,0 s en p1 (1,0 requêtes et 3,3 s par rapport à la mémoire saine), M1 1,0, départs faux 0,0 → 0,0, lectures au-dessus de la vérité 4,0 → 4,0.
- **Fichier de mémoire illisible** : 12,5 requêtes et 6,1 s en p1 (2,0 requêtes et 3,4 s par rapport à la mémoire saine), M1 2,0, départs faux 0,0 → 0,0, lectures au-dessus de la vérité 0,0 → 0,0.
- **Contradictoire : privée (cran trop bas) contre partagée (vraie)** : 12,5 requêtes et 6,0 s en p1 (2,0 requêtes et 3,3 s par rapport à la mémoire saine), M1 2,0, départs faux 0,0 → 0,0, lectures au-dessus de la vérité 4,0 → 4,0.
- **Contradictoire : privée (vraie) contre partagée (cran trop haut)** : 10,5 requêtes et 3,0 s en p1 (0,0 requêtes et 0,4 s par rapport à la mémoire saine), M1 0,0, départs faux 0,0 → 0,0, lectures au-dessus de la vérité 4,0 → 4,0.
- **Privée sans fait, partagée avec un cran trop haut** : 10,5 requêtes et 2,0 s en p1 (0,0 requêtes et -0,6 s par rapport à la mémoire saine), M1 0,0, départs faux 1,5 → 1,5, lectures au-dessus de la vérité 6,5 → 6,5 : le fait faux **persiste** après trois passes (aucun cran inférieur n'est retesté).

### Limites

- Banc synthétique : les faits faux sont fabriqués à la main sur une vraie mémoire, ils ne viennent pas d'un site qui a réellement changé. Le comportement décrit est celui du code d'aujourd'hui sur ces faits-là.
- Les secondes, le processeur et la mémoire sont ceux d'un Chrome réel sans gestes humains simulés.
- Le « fait trop haut » est fabriqué avec des échecs `vide` aux crans inférieurs, datés de moins d'une heure.

<!-- fin:defaillante -->

<!-- debut:reprise -->
## C. Reprise après interruption brutale (`SIGKILL`, puis `recolte reprendre`)

Rien n'est corrigé : ce qui suit dit ce que Wisp fait aujourd'hui. Le processus de récolte est tué par `SIGKILL` (lui seul : ni Chrome ni son pilote) en pleine passe, puis la passe est reprise par `recolte reprendre`.

### Conditions

- Commit mesuré : `ead149f595fc`
- Date : 2026-12-02T14:08:15 ; machine : Darwin 27.2.0 arm64, Python 3.12.15 ; Chrome réel.
- Faux site `paginee` / règles `standard` (une passe entière : 10 pages), moteur `auto` avec une identité, **gestes humains simulés gardés** (conditions d'un vrai lancement), dans un processus à part ; mort après K pages faites (K selon la graine).
- Référence non interrompue : 12 requêtes au site pour une passe entière. Durée mesurée : 9 min ; lancements : 2.
- Données brutes : `outputs/essais/memoire-reprise-20261202-140815/resultats.json` (dossier `outputs/`, non versionné).

### Taux (Wilson 95 %)

| Taux | Mesuré |
|---|---|
| Aucune donnée perdue, en trop ou différente après la reprise | 5/5 = 100,0 % [56,6 % ; 100,0 %] |
| Reprise réussie (code 0, passe `terminee`) | 5/5 = 100,0 % [56,6 % ; 100,0 %] |
| Reprise réussie du premier coup (sans nettoyer les processus laissés en vie) | 5/5 = 100,0 % [56,6 % ; 100,0 %] |
| Aucun processus laissé en vie après la mort | 5/5 = 100,0 % [56,6 % ; 100,0 %] |
| État et mémoire lisibles (contrôle d'intégrité SQLite `ok`, avant et après la reprise) | 5/5 = 100,0 % [56,6 % ; 100,0 %] |
| `wisp memoire qualite` s'exécute (code 0) après la reprise | 5/5 = 100,0 % [56,6 % ; 100,0 %] |

### Coût de la reprise (moyenne sur les graines, bootstrap par blocs)

| Mesure | Moyenne | IC 95 % |
|---|---|---|
| Pages déjà faites avant la mort et redemandées à la reprise | 0,0 | [0,0 ; 0,0] |
| Pages en cours ou à faire au moment de la mort (donc faites à la reprise) | 6,4 | [4,6 ; 8,2] |
| Requêtes en trop par rapport à la passe non interrompue | 1,8 | [1,4 ; 2,0] |
| Épisodes de mémoire perdus à la mort (requêtes vues par le site moins épisodes écrits) | -0,8 | [-5,4 ; 1,8] |
| Passes de mémoire restées sans fin après la reprise | 0,8 | [0,4 ; 1,0] |

### Détail par graine

| Graine | Mort après K pages | Pages à la mort (par état) | Requêtes avant la mort | Processus laissés en vie | Reprise (codes) | Redemandées déjà faites | Reprises (en cours / à faire) | Requêtes en trop | Données (perdus / en trop / différents) | Épisodes perdus | Mémoire : intégrité avant → après | `memoire qualite` |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | 1 | {'a_faire': 4, 'en_cours': 1, 'faite': 1} | 2 | aucun (0) | 0 | 0 | 9 | 1 | 0 / 0 / 0 | -10 | ok → ok | code 0 |
| 2 | 2 | {'a_faire': 3, 'en_cours': 1, 'faite': 2} | 4 | aucun (0) | 0 | 0 | 8 | 2 | 0 / 0 / 0 | 2 | ok → ok | code 0 |
| 3 | 3 | {'a_faire': 2, 'en_cours': 1, 'faite': 3} | 5 | aucun (0) | 0 | 0 | 7 | 2 | 0 / 0 / 0 | 2 | ok → ok | code 0 |
| 4 | 5 | {'en_cours': 1, 'faite': 5} | 7 | aucun (0) | 0 | 0 | 5 | 2 | 0 / 0 / 0 | 1 | ok → ok | code 0 |
| 5 | 7 | {'a_faire': 2, 'en_cours': 1, 'faite': 7} | 9 | aucun (0) | 0 | 0 | 3 | 2 | 0 / 0 / 0 | 1 | ok → ok | code 0 |

### Constats (calculés sur les mesures ci-dessus)

- Données : 5/5 reprises sans aucune donnée perdue, en trop ou différente (0 enregistrement(s) perdu(s) en tout).
- Processus laissés en vie par la mort du processus de récolte : 0/5 graines ; reprise du premier coup : 5/5.
- Pages déjà faites avant la mort et redemandées : 0 en tout ; pages en cours à la mort refaites : 32 requêtes de pages distinctes à faire ou refaire.
- Requêtes en trop par rapport à une passe entière : moyenne 1,8 (le moteur `auto` repart du premier cran après une reprise : ses montées sont refaites).
- Épisodes de mémoire perdus à la mort : moyenne -0,8 par mort ; mémoire et état lisibles dans 5/5 cas.

### Limites

- Un seul faux site, une seule structure : le point de mort (K pages faites) est celui d'un sondage toutes les 0,1 s de l'état, pas un instant tiré au hasard dans une requête.
- `SIGKILL` ne tue que le processus de récolte : c'est ce que ferait un arrêt brutal de ce processus (mémoire, tueur de processus), pas une coupure de courant (les écritures SQLite non synchronisées du système ne sont pas éprouvées).
- Chrome et son pilote laissés en vie par la mort sont dits tels quels ; le script les tue après la mesure.

<!-- fin:reprise -->

<!-- debut:couverture -->
## D. Couverture des actions pour l'évaluation hors ligne

Source : les épisodes réels (vrai Chrome, moteur `auto`) écrits à l'apprentissage de 10 unités de `outputs/essais/memoire-defaillante-20261202-134400`. Des comptes seulement : rien n'est estimé.

Colonnes : effectif de chaque action choisie, sur toutes les unités ; « unités » = nombre d'unités où chaque action a été choisie au moins une fois sur le nombre d'unités où le type de page existe ; propension minimale de la case (1,0 : l'action choisie l'était avec certitude).

| Combinaison | Type de page | `rapide` | `navigateur` | `navigateur-identite` | Unités (par action) | Propension min |
|---|---|---|---|---|---|---|
| `catalogue-lourde` | `categorie` | 0 | 5 | 5 | 0/5 / 5/5 / 5/5 | 1,0 |
| `catalogue-lourde` | `fiche` | 0 | 5 | 20 | 0/5 / 5/5 / 5/5 | 1,0 |
| `catalogue-lourde` | `liste` | 5 | 5 | 0 | 5/5 / 5/5 / 0/5 | 1,0 |
| `catalogue-lourde` | `zone` | 0 | 0 | 20 | 0/5 / 0/5 / 5/5 | 1,0 |
| `paginee-standard` | `fiche` | 5 | 10 | 10 | 5/5 / 5/5 / 5/5 | 1,0 |
| `paginee-standard` | `liste` | 5 | 0 | 5 | 5/5 / 0/5 / 5/5 | 1,0 |
| `paginee-standard` | `zone` | 0 | 5 | 20 | 0/5 / 5/5 / 5/5 | 1,0 |

- Propension minimale de l'ensemble : 1,0. Toutes les politiques de Wisp aujourd'hui (`regles-fixes`, `regles-memoire`) sont déterministes : aucun épisode n'a une propension inférieure à 1,0.
- Sur 7 cases (combinaison, type de page), 7 couples (case, action) n'ont **aucun** épisode : `catalogue-lourde`/`categorie`/`rapide`, `catalogue-lourde`/`fiche`/`rapide`, `catalogue-lourde`/`liste`/`navigateur-identite`, `catalogue-lourde`/`zone`/`rapide`, `catalogue-lourde`/`zone`/`navigateur`, `paginee-standard`/`liste`/`navigateur`, `paginee-standard`/`zone`/`rapide`.

**Conclusion.** Avec des règles déterministes, une action n'est tentée dans une case que lorsque les règles la choisissent. Une autre politique, qui choisirait dans une case une action jamais tentée (effectif 0 ci-dessus), est **non estimable** hors ligne : un estimateur par pondération pèse chaque épisode par la probabilité que la politique évaluée choisisse son action, divisée par la propension journalisée ; il lui faut une propension strictement positive pour chaque action que la politique évaluée peut choisir. Ici cette propension vaut 0 pour toute action jamais tentée (le rapport est indéfini) et aucune donnée ne dit ce qu'elle aurait donné. Dans une case où une seule action a été tentée (propension 1,0), seule la politique qui choisit cette action y est estimable. Évaluer hors ligne une autre politique demande d'abord des épisodes à propension strictement positive pour chaque action qu'elle pourrait choisir (une exploration, hors de cet essai).

### Limites

- Banc synthétique, deux combinaisons, un seul hôte par unité : la couverture d'un vrai site n'est pas mesurée.
- Le test `tests/test_memoire_couverture_banc.py` établit la même conclusion sur une passe réelle (propension 1,0, actions sans effectif).

<!-- fin:couverture -->

