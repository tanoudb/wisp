# Comparaison des générations de Wisp à budget identique (consolidation C5)

> Écrit par `scripts/generations_rapport.py` : ne pas retoucher à la main. Protocole écrit d'avance : `docs/ia/objectifs-et-metriques-v5.md`.

## Ce qui a été mesuré

- Simulateur calibré (table versionnée, sha256 `36beff11466e…`), fournisseur tiré indépendamment de la famille.
- Budget identique : 60 hôtes jamais vus (n° 1000 à 1059, tirés depuis l'empreinte du gel `c2b5cc26ab22…`), jours 3 à 5, 40 pages par passe et par hôte, 8 graines (701 à 708), sans exploration. Familles : 19 légères, 19 standard, 22 lourdes.
- Intervalles : IC 95 % par bootstrap par hôte (2 000 tirages), les graines regroupées par hôte ; les écarts sont appariés par hôte.
- Récompense J = 1 si la page est récoltée, moins 0,01 par requête et 0,001 par seconde. Regret : écart au départ de l'oracle exact.
- Le simulateur ne connaît ni le processeur ni la mémoire vive : « non mesuré ici » ; le banc du labo les mesurera.

## 1. Les sept générations (jeu de référence, niveau qui ne redescend jamais)

| Génération | Réglage | Exactitude | Requêtes par page | Temps (s simulées par page) | Récompense J | Regret contre l'oracle | Processeur | Mémoire vive |
|---|---|---|---|---|---|---|---|---|
| Wisp HTTP | `--generation http` | 40,7639 % [35,2496 % ; 46,1408 %] | 1,2087 [1,1618 ; 1,2534] | 0,5088 [0,4891 ; 0,5277] | 0,39504 [0,33985 ; 0,44872] | 0,01090 [0,00970 ; 0,01212] | non mesuré ici | non mesuré ici |
| Wisp navigateur | `--generation navigateur` | 72,9132 % [68,3896 % ; 77,9187 %] | 1,0191 [1,0159 ; 1,0223] | 7,6236 [7,6002 ; 7,6480] | 0,71132 [0,66607 ; 0,76138] | 0,00481 [0,00394 ; 0,00559] | non mesuré ici | non mesuré ici |
| Auto, règles fixes | `--generation auto-regles` | 99,9340 % [99,8142 % ; 99,9983 %] | 1,0729 [1,0614 ; 1,0923] | 8,2862 [7,8383 ; 8,6240] | 0,98032 [0,97906 ; 0,98111] | 0,00058 [0,00053 ; 0,00063] | non mesuré ici | non mesuré ici |
| Auto, mémoire | `--generation auto-memoire` | 99,9705 % [99,9270 % ; 99,9948 %] | 1,0374 [1,0320 ; 1,0452] | 8,2767 [7,8242 ; 8,6126] | 0,98105 [0,98071 ; 0,98145] | 0,00023 [0,00021 ; 0,00025] | non mesuré ici | non mesuré ici |
| Auto, bandit | `--generation auto-bandit` | 100,0000 % [100,0000 % ; 100,0000 %] | 1,0114 [1,0106 ; 1,0123] | 8,8277 [8,8204 ; 8,8356] | 0,98106 [0,98104 ; 0,98107] | 0,00010 [0,00009 ; 0,00011] | non mesuré ici | non mesuré ici |
| Politique aléatoire | `--generation hasard` | 100,0000 % [100,0000 % ; 100,0000 %] | 1,0222 [1,0205 ; 1,0241] | 8,8075 [8,7898 ; 8,8259] | 0,98097 [0,98093 ; 0,98101] | 0,00024 [0,00022 ; 0,00025] | non mesuré ici | non mesuré ici |
| Oracle exact | (théorique, hors de Wisp) | 99,9427 % [99,8281 % ; 100,0000 %] | 1,0280 [1,0178 ; 1,0460] | 8,1370 [7,6989 ; 8,4622] | 0,98101 [0,97977 ; 0,98175] | 0,00000 [0,00000 ; 0,00000] | non mesuré ici | non mesuré ici |

### Gain de chaque génération sur la précédente

| Génération contre la précédente | Écart de J | Écart d'exactitude | Écart de requêtes par page | Verdict |
|---|---|---|---|---|
| Wisp navigateur − Wisp HTTP | 0,31627 [0,26281 ; 0,37355] | 32,1493 % [26,8086 % ; 37,8509 %] | -0,1896 [-0,2341 ; -0,1437] | gain mesurable |
| Auto, règles fixes − Wisp navigateur | 0,26901 [0,21974 ; 0,31455] | 27,0208 % [22,0293 % ; 31,5905 %] | 0,0539 [0,0435 ; 0,0720] | gain mesurable |
| Auto, mémoire − Auto, règles fixes | 0,00073 [0,00022 ; 0,00166] | 0,0365 % [-0,0087 % ; 0,1198 %] | -0,0355 [-0,0469 ; -0,0289] | gain mesurable |
| Auto, bandit − Auto, mémoire | 0,00000 [-0,00040 ; 0,00035] | 0,0295 % [0,0052 % ; 0,0730 %] | -0,0260 [-0,0338 ; -0,0205] | non démontré |
| Auto, bandit − Politique aléatoire | 0,00009 [0,00005 ; 0,00012] | 0,0000 % [0,0000 % ; 0,0000 %] | -0,0108 [-0,0127 ; -0,0089] | gain mesurable |
| Oracle exact − Auto, bandit | -0,00005 [-0,00129 ; 0,00069] | -0,0573 % [-0,1719 % ; 0,0000 %] | 0,0165 [0,0064 ; 0,0345] | non démontré |
| Politique aléatoire − Auto, règles fixes | 0,00065 [-0,00013 ; 0,00191] | 0,0660 % [0,0017 % ; 0,1858 %] | -0,0507 [-0,0701 ; -0,0394] | non démontré |

Part des pages selon l'enjeu du choix de départ (Auto règles fixes) : 68,7 % sans choix de cran (un seul départ permis), 0,0 % où les départs se valent, 22,6 % où le choix compte peu, 8,7 % où il compte (enjeu ≥ 0,005).

## 2. Généralisation

**Hôtes jamais vus** : tout le jeu ci-dessus (aucun hôte de test n'a servi à entraîner le bandit).

**Famille de règles absente** : le bandit évalué sur la famille f n'a vu aucun hôte de f à l'entraînement ; le témoin a vu autant d'exemples, de toutes les familles. J, sur les seuls hôtes de f.

| Famille absente de l'entraînement | Hôtes | J Auto règles | J Auto mémoire | J bandit (famille absente) | J bandit témoin (toutes familles) | J oracle | Bandit absent − mémoire | Bandit absent − témoin | Bandit absent − règles |
|---|---|---|---|---|---|---|---|---|---|
| legere | 19 | 0,97981 [0,97605 ; 0,98219] | 0,98139 [0,98047 ; 0,98249] | 0,98108 [0,98105 ; 0,98110] | 0,98108 [0,98105 ; 0,98110] | 0,98047 [0,97678 ; 0,98284] | -0,00031 [-0,00142 ; 0,00062] → non démontré | 0,00000 [0,00000 ; 0,00000] → non démontré | 0,00127 [-0,00112 ; 0,00503] → non démontré |
| standard | 19 | 0,98040 [0,97998 ; 0,98078] | 0,98078 [0,98043 ; 0,98111] | 0,98108 [0,98106 ; 0,98110] | 0,98108 [0,98106 ; 0,98110] | 0,98120 [0,98100 ; 0,98144] | 0,00030 [-0,00003 ; 0,00065] → non démontré | 0,00000 [0,00000 ; 0,00000] → non démontré | 0,00068 [0,00031 ; 0,00110] → gain mesurable |
| lourde | 22 | 0,98071 [0,98037 ; 0,98106] | 0,98100 [0,98071 ; 0,98132] | 0,98107 [0,98104 ; 0,98110] | 0,98107 [0,98104 ; 0,98110] | 0,98131 [0,98104 ; 0,98158] | 0,00007 [-0,00025 ; 0,00036] → non démontré | 0,00000 [0,00000 ; 0,00000] → non démontré | 0,00036 [0,00002 ; 0,00070] → gain mesurable |

## 3. Jeu de plus : le niveau peut redescendre pendant une passe

Avant chaque page, le niveau atteint retombe au cran le plus bas avec la probabilité 0,2 (flux à part). Mêmes hôtes, mêmes graines, mêmes modèles. Les jeux de C1 à C9 ne sont pas touchés.

Part des pages selon l'enjeu du choix de départ (Auto règles fixes) : 40,7 % sans choix de cran (un seul départ permis), 0,0 % où les départs se valent, 20,5 % où le choix compte peu, 38,8 % où il compte (enjeu ≥ 0,005).

| Génération | Réglage | Exactitude | Requêtes par page | Temps (s simulées par page) | Récompense J | Regret contre l'oracle | Processeur | Mémoire vive |
|---|---|---|---|---|---|---|---|---|
| Wisp HTTP | `--generation http` | 40,7639 % [35,2496 % ; 46,1408 %] | 1,2087 [1,1618 ; 1,2534] | 0,5088 [0,4891 ; 0,5277] | 0,39504 [0,33985 ; 0,44872] | 0,01090 [0,00970 ; 0,01212] | non mesuré ici | non mesuré ici |
| Wisp navigateur | `--generation navigateur` | 72,9132 % [68,3896 % ; 77,9187 %] | 1,0191 [1,0159 ; 1,0223] | 7,6236 [7,6002 ; 7,6480] | 0,71132 [0,66607 ; 0,76138] | 0,00537 [0,00452 ; 0,00614] | non mesuré ici | non mesuré ici |
| Auto, règles fixes | `--generation auto-regles` | 99,8438 % [99,7083 % ; 99,9444 %] | 1,3400 [1,3161 ; 1,3617] | 8,0078 [7,5244 ; 8,4496] | 0,97703 [0,97568 ; 0,97817] | 0,00390 [0,00354 ; 0,00424] | non mesuré ici | non mesuré ici |
| Auto, mémoire | `--generation auto-memoire` | 99,9149 % [99,8490 % ; 99,9688 %] | 1,1272 [1,1176 ; 1,1362] | 7,4115 [6,9800 ; 7,7819] | 0,98047 [0,97982 ; 0,98109] | 0,00131 [0,00119 ; 0,00142] | non mesuré ici | non mesuré ici |
| Auto, bandit | `--generation auto-bandit` | 100,0000 % [100,0000 % ; 100,0000 %] | 1,0179 [1,0162 ; 1,0197] | 8,7790 [8,7511 ; 8,8048] | 0,98104 [0,98100 ; 0,98108] | 0,00092 [0,00083 ; 0,00100] | non mesuré ici | non mesuré ici |
| Politique aléatoire | `--generation hasard` | 99,9983 % [99,9948 % ; 100,0000 %] | 1,1146 [1,1031 ; 1,1260] | 8,7899 [8,6795 ; 8,8985] | 0,98005 [0,97982 ; 0,98028] | 0,00206 [0,00192 ; 0,00219] | non mesuré ici | non mesuré ici |
| Oracle exact | (théorique, hors de Wisp) | 99,9358 % [99,8299 % ; 99,9913 %] | 1,0345 [1,0226 ; 1,0545] | 7,0602 [6,6627 ; 7,4098] | 0,98195 [0,98086 ; 0,98262] | 0,00000 [0,00000 ; 0,00000] | non mesuré ici | non mesuré ici |

| Génération contre la précédente | Écart de J | Écart d'exactitude | Écart de requêtes par page | Verdict |
|---|---|---|---|---|
| Wisp navigateur − Wisp HTTP | 0,31627 [0,26281 ; 0,37355] | 32,1493 % [26,8086 % ; 37,8509 %] | -0,1896 [-0,2341 ; -0,1437] | gain mesurable |
| Auto, règles fixes − Wisp navigateur | 0,26571 [0,21650 ; 0,31103] | 26,9306 % [21,9339 % ; 31,5078 %] | 0,3209 [0,2978 ; 0,3422] | gain mesurable |
| Auto, mémoire − Auto, règles fixes | 0,00344 [0,00282 ; 0,00427] | 0,0712 % [0,0139 % ; 0,1493 %] | -0,2128 [-0,2271 ; -0,1971] | gain mesurable |
| Auto, bandit − Auto, mémoire | 0,00058 [-0,00003 ; 0,00122] | 0,0851 % [0,0313 % ; 0,1510 %] | -0,1093 [-0,1182 ; -0,1006] | non démontré |
| Auto, bandit − Politique aléatoire | 0,00100 [0,00080 ; 0,00119] | 0,0017 % [0,0000 % ; 0,0052 %] | -0,0967 [-0,1072 ; -0,0862] | gain mesurable |
| Oracle exact − Auto, bandit | 0,00091 [-0,00019 ; 0,00158] | -0,0642 % [-0,1701 % ; -0,0087 %] | 0,0166 [0,0042 ; 0,0372] | non démontré |
| Politique aléatoire − Auto, règles fixes | 0,00302 [0,00194 ; 0,00436] | 0,1545 % [0,0538 % ; 0,2917 %] | -0,2254 [-0,2429 ; -0,2096] | gain mesurable |

Bandit entraîné dans ce monde (`bandit-redescente`) : J 0,98109 [0,98107 ; 0,98111] ; contre Auto mémoire 0,00063 [0,00001 ; 0,00127] → gain mesurable ; contre Auto règles fixes 0,00406 [0,00293 ; 0,00542] → gain mesurable ; contre le bandit entraîné dans le monde de référence 0,00005 [0,00002 ; 0,00008] → gain mesurable.

**Généralisation, même jeu :**

| Famille absente de l'entraînement | Hôtes | J Auto règles | J Auto mémoire | J bandit (famille absente) | J bandit témoin (toutes familles) | J oracle | Bandit absent − mémoire | Bandit absent − témoin | Bandit absent − règles |
|---|---|---|---|---|---|---|---|---|---|
| legere | 19 | 0,97711 [0,97354 ; 0,97997] | 0,98099 [0,97947 ; 0,98249] | 0,98108 [0,98105 ; 0,98110] | 0,98117 [0,98110 ; 0,98126] | 0,98177 [0,97865 ; 0,98381] | 0,00009 [-0,00143 ; 0,00162] → non démontré | -0,00010 [-0,00018 ; -0,00002] → perte mesurable | 0,00397 [0,00109 ; 0,00755] → gain mesurable |
| standard | 19 | 0,97687 [0,97509 ; 0,97835] | 0,98019 [0,97899 ; 0,98118] | 0,98100 [0,98093 ; 0,98106] | 0,98103 [0,98098 ; 0,98108] | 0,98222 [0,98178 ; 0,98267] | 0,00080 [-0,00017 ; 0,00199] → non démontré | -0,00004 [-0,00008 ; 0,00000] → non démontré | 0,00412 [0,00268 ; 0,00587] → gain mesurable |
| lourde | 22 | 0,97710 [0,97625 ; 0,97800] | 0,98025 [0,97963 ; 0,98082] | 0,98103 [0,98094 ; 0,98112] | 0,98103 [0,98095 ; 0,98111] | 0,98188 [0,98158 ; 0,98222] | 0,00077 [0,00026 ; 0,00136] → gain mesurable | -0,00000 [-0,00002 ; 0,00002] → non démontré | 0,00393 [0,00308 ; 0,00478] → gain mesurable |

**Les conclusions changent-elles ?** Non : les quatre verdicts de la chaîne sont les mêmes dans les deux jeux.

## 4. Diagnostic, ajouté après la première lecture (hors protocole, à lire comme tel)

Le bandit décide du cran, du rythme et du retrait ; l'oracle (comme Auto mémoire) ne décide que du cran. Pour savoir où le bandit gagne, on remplace un point à la fois (mêmes hôtes, mêmes graines).

**Jeu de référence :**

| Variante | Exactitude | Temps (s par page) | Récompense J |
|---|---|---|---|
| Auto, mémoire | 99,9705 % [99,9270 % ; 99,9948 %] | 8,2767 [7,8242 ; 8,6126] | 0,98105 [0,98071 ; 0,98145] |
| Cran du bandit, rythme et retrait par règles | 100,0000 % [100,0000 % ; 100,0000 %] | 8,8944 [8,8671 ; 8,9229] | 0,98091 [0,98085 ; 0,98097] |
| Cran par règles de mémoire, rythme et retrait du bandit | 99,9983 % [99,9948 % ; 100,0000 %] | 8,2059 [7,7635 ; 8,5336] | 0,98147 [0,98119 ; 0,98184] |
| Auto, bandit (complet) | 100,0000 % [100,0000 % ; 100,0000 %] | 8,8277 [8,8204 ; 8,8356] | 0,98106 [0,98104 ; 0,98107] |
| Cran de l'oracle, rythme et retrait du bandit | 99,9983 % [99,9948 % ; 100,0000 %] | 8,0712 [7,6400 ; 8,3937] | 0,98175 [0,98148 ; 0,98210] |

| Écart de J | Valeur | Verdict |
|---|---|---|
| le cran du bandit, seul, contre Auto mémoire | -0,00014 [-0,00053 ; 0,00019] | non démontré |
| le rythme et le retrait du bandit, seuls, contre Auto mémoire | 0,00042 [0,00020 ; 0,00078] | gain mesurable |
| le cran du bandit contre celui des règles de mémoire (rythme et retrait du bandit) | -0,00041 [-0,00078 ; -0,00013] | perte mesurable |
| ce qui reste à gagner sur le cran (oracle de cran contre bandit) | 0,00069 [0,00043 ; 0,00104] | gain mesurable |

**Jeu où le niveau redescend :**

| Variante | Exactitude | Temps (s par page) | Récompense J |
|---|---|---|---|
| Auto, mémoire | 99,9149 % [99,8490 % ; 99,9688 %] | 7,4115 [6,9800 ; 7,7819] | 0,98047 [0,97982 ; 0,98109] |
| Cran du bandit, rythme et retrait par règles | 100,0000 % [100,0000 % ; 100,0000 %] | 8,8270 [8,7841 ; 8,8663] | 0,98091 [0,98084 ; 0,98099] |
| Cran par règles de mémoire, rythme et retrait du bandit | 100,0000 % [100,0000 % ; 100,0000 %] | 7,3561 [6,9259 ; 7,7284] | 0,98146 [0,98105 ; 0,98191] |
| Auto, bandit (complet) | 100,0000 % [100,0000 % ; 100,0000 %] | 8,7790 [8,7511 ; 8,8048] | 0,98104 [0,98100 ; 0,98108] |
| Cran de l'oracle, rythme et retrait du bandit | 100,0000 % [100,0000 % ; 100,0000 %] | 6,9965 [6,5918 ; 7,3528] | 0,98282 [0,98250 ; 0,98319] |

| Écart de J | Valeur | Verdict |
|---|---|---|
| le cran du bandit, seul, contre Auto mémoire | 0,00045 [-0,00015 ; 0,00109] | non démontré |
| le rythme et le retrait du bandit, seuls, contre Auto mémoire | 0,00099 [0,00047 ; 0,00162] | gain mesurable |
| le cran du bandit contre celui des règles de mémoire (rythme et retrait du bandit) | -0,00041 [-0,00085 ; -0,00003] | perte mesurable |
| ce qui reste à gagner sur le cran (oracle de cran contre bandit) | 0,00178 [0,00148 ; 0,00213] | gain mesurable |

## Limites

- L'« oracle exact » est l'oracle du **cran de départ** : il ne décide ni du rythme ni du retrait. Un bandit qui apprend le rythme peut donc l'égaler ou le dépasser en J sans mieux choisir le cran (section 4).
- Tout est mesuré sur un simulateur dont les coûts sont calibrés sur le banc du labo et l'essai réel du client, mais dont les hôtes, les familles de règles et le niveau de protection sont **inventés** : aucun site réel, aucun vrai navigateur ici.
- Processeur et mémoire vive : non mesurés (le banc du labo, avec un vrai Chrome, doit les donner).
- Les passes d'une génération à l'autre ne jouent pas la même suite de pages : l'écart apparié est par hôte, pas par page, et la différence entre l'oracle et une génération peut être légèrement négative par le seul hasard du tirage des pages.
- Wisp HTTP et Wisp navigateur sont modélisés comme un moteur sans montée (un seul cran, aucune reprise) ; la récolte HTTP d'une page qui exige un navigateur échoue, celle d'un navigateur coûte plus cher que nécessaire.
- Le hasard tire aussi le rythme et le retrait (comme l'exploration à 1 du réglage `hasard`) ; l'oracle ne décide que du cran.
- Le jeu où le niveau redescend est un jeu de plus, choisi (probabilité 0,2) avant la mesure ; ce n'est pas un modèle d'un site réel.
