# L'intelligence de décision de Wisp, mesurée (consolidation C3, 2026-12-03)

Document **écrit par** `scripts/intelligence_decision_rapport.py` depuis les JSON de `scripts/intelligence_decision.py` : les chiffres ne se retouchent pas à la main. Protocole écrit d'avance : `docs/ia/objectifs-et-metriques-v4.md` (commit antérieur à la mesure). Aucun modèle n'a été changé : c'est une mesure.

Commit de la mesure `a0e2889a9b34` ; gel `gel-c3-2026-12-03.json` (empreinte commune `sha256:1d4aa54faa05a3c3…`, commité avant). Simulateur calibré, hôtes à fournisseur indépendant de la famille. Graines 601 à 608 ; hôtes de test 305 à 364 (60), 400 à 459, 500 à 649, tous tirés depuis l'empreinte du gel ; évaluation jours 3 à 5, 40 pages par passe, mémoire initiale vide ; intervalles à 95 % par bootstrap par hôtes (2 000 tirages, graine 20261203).

**Ajouts faits après la première lecture des résultats** (aucun résultat déjà lu n'a été modifié : mêmes graines, mêmes poids du gel) : la mesure `departs` (§ 1.4b), les compteurs par classe d'enjeu de la question 5 (§ 5.3b, la mesure du protocole se révélant aveugle), les colonnes limites et bannissements des hybrides (§ 1.7) et les effectifs par cran des courbes (§ 4).

## Réponses en bref

**1. Pourquoi presque le hasard.** Trois causes mesurées. (a) 96,1 % des pages du bandit n'ont qu'un cran de départ permis (règles fixes 64,0 %, règles + mémoire 65,7 %) : le niveau ne redescend jamais dans une passe, et le bandit se ferme lui-même l'option, car à niveau 0 il part de `navigateur-identite` dans 84 % des cas et de `rapide` dans 0 % (`rapide` pris quand il suffit : 0 sur 628 ; règles fixes : 4169 sur 4169). Sans choix, le regret est nul par construction ; seules 2,6 % des pages du bandit ont un enjeu d'au moins 0,005. (b) Quand l'action compte, elle pèse peu : le cran rate, la montée par règles fixes récolte quand même, la récolte est d'au moins 99,97 % pour toutes les politiques ; l'écart possible se réduit à un coût (≈ 0,01 par page au plus) : la marge totale d'un oracle sur les règles fixes est de 0,00056 par page, et le bandit en prend 79 %. (c) Sur les pages à choix, le bandit prend le cran suffisant dans 26 % des cas (hasard 34 %, règles fixes 70 %, règles + mémoire 81 %) : c'est cohérent avec une tête qui compte l'échec de la première tentative pour 1 (son score est P(réussite) moins les coûts) alors que `J` le rend par la montée : elle prend le cran le plus sûr et le plus cher et évite `rapide`, même quand il suffit. Sous la définition « première tentative », il bat le hasard de +0,00743 [+0,00602 ; +0,00880] et les règles fixes de +0,0389 [+0,0343 ; +0,0444] ; sous `J` : +0,00009 [+0,00006 ; +0,00012] et +0,00006 [−0,00051 ; +0,00054]. Écart au hasard sur `J` : +0,00009 [+0,00006 ; +0,00012].

**2. Contre la mémoire seule.** Le bandit ne fait pas mieux que « règles + mémoire » sur `J` (−0,00043 [−0,00095 ; −0,00001]), il économise 0,0215 requête par page (2,1 %) mais coûte 0,75 s de plus par page (9,3 %). Contre les règles fixes : `J` +0,00006 [−0,00051 ; +0,00054], requêtes −0,0525 [−0,0592 ; −0,0469], secondes +0,740 [+0,325 ; +1,255].

**3. Contributions.** Gains mesurables sur `J`, tous minuscules : groupe `memoire` (retrait réentraîné); groupe `etat_hote` (retrait réentraîné); tous les signaux (biais seul); bloc têtes du retrait (sans signal); bloc têtes du retrait (règle fixe); bloc tête `navigateur` (sans signal). Le plus net est le **retrait** (`J` +0,00011 [+0,00007 ; +0,00016] ; bannissements par page 0,0071 → 0,0009). La mémoire (groupe `memoire`) fait gagner de la prédiction (perte), presque rien sur `J`. Sans gain mesurable : groupe `fournisseur` (retrait réentraîné), groupe `page` (retrait réentraîné), bloc tête de cran (les trois) (sans signal), bloc têtes du rythme (sans signal), bloc têtes du rythme (règle fixe), bloc tête `rapide` (sans signal), bloc tête `navigateur-identite` (sans signal). Le groupe `fournisseur` dégrade la prédiction sur des hôtes à fournisseur indépendant. Le groupe `page` est constant à 0 dans ce simulateur : il ne sert à rien ici.

**4. Courbes.** Perte logarithmique de 1,9459 (N = 0) à 0,1385 (N = 10 000), à moins de 2 % de la fin dès N = 5000 ; `J`, regret et coût sont plats (écart aux règles fixes jamais établi, sauf pour la mémoire). Sur 10 000 expériences, 16 % seulement sont des départs `rapide` ou `navigateur` : le reste est le cran le plus haut, déjà forcé.

**5. Adaptation.** Sur les pages à choix, le regret de « règles + mémoire » passe de 0,3 à 4,9 (× 1 000) le jour du changement et ne revient pas au plateau dans la fenêtre : non (8/8). Avec `memoire oublier` au jour 5 : 2 j (8/8) ; regret des jours 5 à 7 3,0 → 0,4, mais au retour (jours 8 à 11) 1,0 → 2,9 : oublier accélère l'adaptation, au prix de l'historique. Le regret du bandit sur ces pages ne bouge pas (3,6 → 4,6) : il est élevé avant comme après le changement, le bandit n'était pas ajusté à ces hôtes au départ (voir 1.4b).

**6. Calibration.** ECE de la réussite : `rapide` 0,064 [0,047 ; 0,104], `navigateur` 0,044 [0,028 ; 0,060], `navigateur-identite` 0,0028 [0,0004 ; 0,0053] (ce dernier annonce presque toujours 98 % : calibration facile, sans choix). Les deux têtes qui décident sont mal calibrées, dans les deux sens.

**7. Fuites et surapprentissage.** Aucune fuite trouvée : séparation des hôtes, jours et épisodes respectée à 8 graines sur 8 ; le modèle à étiquettes permutées fait +0,0131 [+0,0110 ; +0,0149] de plus que la fréquence globale (il n'apprend rien, comme il faut). Écart entraînement/test : gain de perte sur la fréquence globale +0,0979 [+0,0900 ; +0,1055] dans l'échantillon contre +0,0796 [+0,0682 ; +0,0896] sur hôtes neufs ; `J` bandit − règles fixes +0,00038 [−0,00003 ; +0,00075] contre +0,00006 [−0,00051 ; +0,00054] (aucune différence détectable). Famille absente de l'entraînement : perte en plus contre le contrôle legere +0,0079 [+0,0019 ; +0,0155], standard +0,0044 [+0,0026 ; +0,0065], lourde +0,0062 [+0,0040 ; +0,0085] ; écart de `J` (absente − contrôle) au plus 0,00001 en valeur absolue.

## Question 1 — Pourquoi le bandit fait presque comme le hasard

### 1.1 Les politiques côte à côte (60 hôtes jamais vus, 8 graines, 40 pages par passe, jours 3 à 5)

| Politique | J [IC95] | Récoltes | Requêtes/page | Secondes/page | Regret/page | J + regret (≈ J de l'oracle) | Départ au cran suffisant |
|---|---|---|---|---|---|---|---|
| bandit complet | 0,98107 [0,98104 ; 0,98109] | 100,00 % | 1,0119 | 8,81 | 0,00012 | 0,98119 | 97,9 % |
| hasard | 0,98098 [0,98095 ; 0,98101] | 100,00 % | 1,0218 | 8,80 | 0,00024 | 0,98122 | 97,1 % |
| règles fixes | 0,98100 [0,98052 ; 0,98158] | 99,97 % | 1,0645 | 8,07 | 0,00056 | 0,98156 | 96,9 % |
| règles + mémoire (sans modèle) | 0,98150 [0,98106 ; 0,98202] | 99,99 % | 1,0334 | 8,06 | 0,00022 | 0,98172 | 98,2 % |
| fréquence (hôte, cran) en ligne | 0,98095 [0,98090 ; 0,98101] | 100,00 % | 1,0170 | 8,88 | 0,00010 | 0,98106 | 98,0 % |

Regret = valeur de l'oracle moins valeur du départ choisi, par page, calculé sur le simulateur sans bruit (section 3 du protocole). « J + regret » est une estimation de ce qu'aurait obtenu un oracle sur les mêmes pages ; les autres points de décision (rythme, retrait) étant ceux de la politique.

### 1.2 Écarts appariés (même hôtes, mêmes graines), IC95 par hôtes

| Écart | J | Requêtes/page | Secondes/page | Verdict (protocole §5) |
|---|---|---|---|---|
| bandit − hasard | +0,00009 [+0,00006 ; +0,00012] | −0,0098 [−0,0115 ; −0,0082] | +0,009 [−0,006 ; +0,026] | gain mesurable sur J, établi, minuscule |
| bandit − règles fixes | +0,00006 [−0,00051 ; +0,00054] | −0,0525 [−0,0592 ; −0,0469] | +0,740 [+0,325 ; +1,255] | gain mesurable en coût seulement (requêtes) ; dégradation établie sur secondes |
| bandit − règles + mémoire (sans modèle) | −0,00043 [−0,00095 ; −0,00001] | −0,0215 [−0,0248 ; −0,0183] | +0,751 [+0,341 ; +1,261] | gain mesurable en coût seulement (requêtes) ; dégradation établie sur J, secondes |
| bandit − fréquence (hôte, cran) en ligne | +0,00011 [+0,00007 ; +0,00016] | −0,0051 [−0,0077 ; −0,0026] | −0,062 [−0,088 ; −0,037] | gain mesurable sur J, établi, minuscule |

Écart négatif en requêtes ou en secondes = le bandit en fait moins (c'est un gain).

### 1.3 Où va la récompense d'une page : 1 − (coûts)

Par page, en unités de récompense (complète). `départ` : coût de la première tentative ; `montée` : tentatives suivantes après un échec de cran ; `reprise` : tentatives après limite, erreur réseau ou bannissement ; `perte` : pages non récoltées (valent 1 chacune).

| Politique | Départ | Montée | Reprise | Perte | Total (1 − J) |
|---|---|---|---|---|---|
| bandit complet | 0,01871 | 0,00002 | 0,00020 | 0,00000 | 0,01893 |
| hasard | 0,01862 | 0,00021 | 0,00019 | 0,00000 | 0,01902 |
| règles fixes | 0,01760 | 0,00074 | 0,00038 | 0,00028 | 0,01900 |
| règles + mémoire (sans modèle) | 0,01781 | 0,00025 | 0,00033 | 0,00010 | 0,01850 |

### 1.4 Pages où l'action compte, et pages où elle ne compte pas

Classes d'enjeu fixées d'avance : `unique` (un seul cran de départ permis, car le niveau ne redescend jamais dans une passe), `se_valent` (enjeu < 0,001), `compte_peu` (< 0,005), `compte` (≥ 0,005). Enjeu = valeur de l'oracle moins celle du pire départ permis.

| Classe | Part des pages (bandit) | Regret par page de la classe : bandit | hasard | règles fixes | règles + mémoire |
|---|---|---|---|---|---|
| unique | 96,11 % | 0,00000 (0,000 % de la récompense) | 0,00000 (0,000 % de la récompense) | 0,00000 (0,000 % de la récompense) | 0,00000 (0,000 % de la récompense) |
| se_valent | 0,00 % | — (0 % de la récompense) | — (0 % de la récompense) | — (0 % de la récompense) | — (0 % de la récompense) |
| compte_peu | 1,30 % | 0,00019 (0,000 % de la récompense) | 0,00064 (0,001 % de la récompense) | 0,00000 (0,000 % de la récompense) | 0,00000 (0,000 % de la récompense) |
| compte | 2,59 % | 0,00450 (0,012 % de la récompense) | 0,00719 (0,023 % de la récompense) | 0,00537 (0,056 % de la récompense) | 0,00246 (0,022 % de la récompense) |

Dans la classe `compte` (2,59 % des pages), part de départs au cran suffisant : bandit complet 25,8 % ; hasard 34,3 % ; règles fixes 69,9 % ; règles + mémoire (sans modèle) 81,2 %.

### 1.4b Quel cran de départ, quand un choix existe

Niveau 0 : les trois crans sont permis ; niveau 1 : `navigateur` et `navigateur-identite` (le niveau monte après un échec, ou parce que la politique a choisi un cran plus haut, et ne redescend pas dans la passe). Comptes sur 8 graines.

| Politique | Pages à niveau 0 | Départ rapide / navigateur / identité | `rapide` pris quand `rapide` suffit | Cran suffisant pris (niveau 0) | Pages à niveau 1 | Départ navigateur / identité | Cran suffisant pris (niveau 1) |
|---|---|---|---|---|---|---|---|
| bandit complet | 1440 (2,5 %) | 0 % / 16 % / 84 % | 0 % (0/628) | 24 % | 800 (1,4 %) | 81 % / 19 % | 84 % |
| hasard | 1689 (2,9 %) | 34 % / 33 % / 33 % | 33 % (249/760) | 32 % | 1065 (1,8 %) | 48 % / 52 % | 49 % |
| règles fixes | 5541 (9,6 %) | 100 % / 0 % / 0 % | 100 % (4169/4169) | 75 % | 15209 (26,4 %) | 100 % / 0 % | 97 % |
| règles + mémoire (sans modèle) | 4998 (8,7 %) | 82 % / 7 % / 11 % | 93 % (3629/3893) | 83 % | 14745 (25,6 %) | 99 % / 1 % | 99 % |

### 1.5 La marge qu'un oracle aurait, en tout

| Grandeur (par page) | Valeur [IC95] |
|---|---|
| Regret des règles fixes (marge de l'oracle sur elles) | 0,00056 [0,00050 ; 0,00061] |
| Regret du hasard | 0,00024 [0,00022 ; 0,00026] |
| Regret du bandit | 0,00012 [0,00011 ; 0,00013] |
| Part de la marge (règles fixes → oracle) prise par le bandit | 79 % |
| *Hypothèse analytique* : marge de l'oracle sur les règles fixes si les 3 départs étaient permis à chaque page | 0,00974 [0,00857 ; 0,01089] |
| *Hypothèse analytique* : même marge sur le hasard | 0,00697 [0,00648 ; 0,00743] |
| *Hypothèse analytique* : part de pages où l'enjeu serait ≥ 0,005 | 100,0 % |

### 1.6 Sensibilité à la définition de la récompense (colonnes ajoutées ; C4 garde la complète)

`J` et regret par page selon la définition (section 3 du protocole). `succes` : 1 si la page est récoltée, sans coût ; `requetes` : moins 0,01 par requête ; `temps` : moins 0,001 par seconde ; `premiere` : 1 si la **première tentative** réussit (ce que la tête de cran prédit), sans coût.

| Définition | J bandit | J hasard | J règles fixes | J règles+mémoire | bandit − hasard [IC95] | bandit − règles fixes [IC95] | Regret bandit | Regret hasard | Regret règles fixes |
|---|---|---|---|---|---|---|---|---|---|
| complete | 0,98107 | 0,98098 | 0,98100 | 0,98150 | +0,00009 [+0,00006 ; +0,00012] | +0,00006 [−0,00051 ; +0,00054] | 0,00012 | 0,00024 | 0,00056 |
| succes | 1,00000 | 1,00000 | 0,99972 | 0,99990 | +0,00000 [+0,00000 ; +0,00000] | +0,00028 [+0,00010 ; +0,00050] | 0,00000 | 0,00000 | 0,00000 |
| requetes | 0,98988 | 0,98978 | 0,98908 | 0,98956 | +0,00010 [+0,00008 ; +0,00012] | +0,00080 [+0,00061 ; +0,00104] | 0,00001 | 0,00011 | 0,00041 |
| temps | 0,99119 | 0,99120 | 0,99165 | 0,99183 | −0,00001 [−0,00003 ; +0,00001] | −0,00046 [−0,00104 ; +0,00000] | 0,00011 | 0,00013 | 0,00014 |
| premiere | 0,98816 | 0,98073 | 0,94931 | 0,97156 | +0,00743 [+0,00602 ; +0,00880] | +0,03885 [+0,03427 ; +0,04438] | 0,00109 | 0,00918 | 0,03109 |

### 1.7 Quel point de décision fait la différence ? (un point remplacé à la fois)

`cran_fixe` : le bandit décide du rythme et du retrait, les règles fixes du cran ; etc. Écart à `complet`, apparié.

| Hybride | J | Écart J à complet | Écart requêtes/page | Écart secondes/page | Limites/page | Bannissements/page |
|---|---|---|---|---|---|---|
| `cran_bandit_seul` (cran : bandit ; rythme et retrait : règles fixes) | 0,98095 | −0,00012 [−0,00017 ; −0,00007] | +0,0061 [+0,0036 ; +0,0087] | +0,058 [+0,036 ; +0,080] | 0,0000 | 0,0071 |
| `cran_fixe` (cran : règles fixes ; rythme et retrait : bandit) | 0,98143 | +0,00036 [−0,00008 ; +0,00091] | +0,0426 [+0,0387 ; +0,0460] | −0,786 [−1,308 ; −0,374] | 0,0013 | 0,0017 |
| `rythme_fixe` (rythme : règles fixes, le reste bandit) | 0,98106 | −0,00000 [−0,00001 ; +0,00000] | −0,0001 [−0,0003 ; +0,0001] | +0,004 [−0,000 ; +0,008] | 0,0000 | 0,0009 |
| `retrait_fixe` (retrait : règles fixes, le reste bandit) | 0,98095 | −0,00011 [−0,00016 ; −0,00007] | +0,0061 [+0,0036 ; +0,0087] | +0,053 [+0,032 ; +0,076] | 0,0000 | 0,0071 |
| `cran_hasard` (cran : hasard ; rythme et retrait : bandit) | 0,98096 | −0,00010 [−0,00014 ; −0,00007] | +0,0107 [+0,0088 ; +0,0126] | −0,003 [−0,020 ; +0,014] | 0,0000 | 0,0009 |
| `autres_hasard` (cran : bandit ; rythme et retrait : hasard) | 0,98108 | +0,00001 [+0,00000 ; +0,00002] | −0,0007 [−0,0014 ; −0,0000] | −0,006 [−0,011 ; +0,000] | 0,0000 | 0,0003 |
| `complet` | 0,98107 | — | — | — | 0,0000 | 0,0009 |

## Question 2 — Valeur ajoutée par rapport à la mémoire seule

Même hôtes, mêmes jours, mêmes 40 pages par passe, même mémoire initiale vide : le budget est identique. La mémoire seule = `regles_memoire` : le cran qui a suffi, le ralentissement selon limites et défis, aucun modèle.

| Politique | J | Récoltes | Requêtes/page | Secondes/page | Récoltes par 100 requêtes | Récoltes par 1 000 s | Départ suffisant | Limites/page | Bannissements/page |
|---|---|---|---|---|---|---|---|---|---|
| règles fixes | 0,98100 | 99,97 % | 1,0645 | 8,07 | 93,92 | 123,83 | 96,9 % | 0,0061 | 0,0071 |
| règles + mémoire (sans modèle) | 0,98150 | 99,99 % | 1,0334 | 8,06 | 96,76 | 124,02 | 98,2 % | 0,0026 | 0,0071 |
| bandit complet | 0,98107 | 100,00 % | 1,0119 | 8,81 | 98,82 | 113,47 | 97,9 % | 0,0000 | 0,0009 |
| `cran_memoire_reste_bandit` | 0,98173 | 100,00 % | 1,0254 | 8,01 | 97,52 | 124,79 | 98,2 % | 0,0006 | 0,0010 |
| `cran_bandit_rythme_memoire` | 0,98095 | 100,00 % | 1,0180 | 8,87 | 98,23 | 112,75 | 97,9 % | 0,0000 | 0,0071 |

| Comparaison | Gain J | Requêtes économisées | Secondes économisées | Verdict |
|---|---|---|---|---|
| bandit contre mémoire seule | gain J −0,00043 [−0,00095 ; −0,00001] | requêtes économisées par page +0,0215 [+0,0183 ; +0,0248] (2,1 %) | secondes économisées par page −0,751 [−1,261 ; −0,341] (−9,3 %) | gain mesurable en coût seulement (requêtes) ; dégradation établie sur J, secondes |
| mémoire seule contre règles fixes | gain J +0,00050 [+0,00035 ; +0,00067] | requêtes économisées par page +0,0311 [+0,0276 ; +0,0351] (2,9 %) | secondes économisées par page +0,011 [−0,014 ; +0,034] (0,1 %) | gain mesurable sur J, établi, minuscule |
| bandit contre règles fixes | gain J +0,00006 [−0,00051 ; +0,00054] | requêtes économisées par page +0,0525 [+0,0469 ; +0,0592] (4,9 %) | secondes économisées par page −0,740 [−1,255 ; −0,325] (−9,2 %) | gain mesurable en coût seulement (requêtes) ; dégradation établie sur secondes |

Le gain est compté positif quand le premier nommé est meilleur : (J en plus ; requêtes ou secondes en moins).

## Question 3 — Ce que chaque composant apporte (ablations)

### 3.1 Par groupe de variables (chaque groupe retiré, modèle réentraîné)

Perte logarithmique : prédiction en flux des issues, hôtes jamais vus (plus bas = mieux). Un groupe retiré est mis à zéro, la forme du modèle ne change pas.

| Groupe retiré | Perte sans le groupe | Perte sans − complet [IC95] | J sans le groupe | Gain J du groupe | Requêtes économisées | Secondes économisées | Verdict du groupe |
|---|---|---|---|---|---|---|---|
| memoire | 0,1651 | +0,0260 [+0,0224 ; +0,0300] | 0,98105 | gain J +0,00001 [+0,00000 ; +0,00002] | requêtes économisées par page +0,0010 [+0,0003 ; +0,0016] (0,1 %) | secondes économisées par page +0,004 [−0,002 ; +0,009] (0,0 %) | gain mesurable sur J, établi, minuscule |
| etat_hote | 0,1431 | +0,0040 [+0,0020 ; +0,0059] | 0,98096 | gain J +0,00011 [+0,00006 ; +0,00016] | requêtes économisées par page +0,0059 [+0,0035 ; +0,0084] (0,6 %) | secondes économisées par page +0,050 [+0,029 ; +0,072] (0,6 %) | gain mesurable sur J, établi, minuscule |
| fournisseur | 0,1328 | −0,0062 [−0,0088 ; −0,0037] | 0,98106 | gain J +0,00001 [−0,00001 ; +0,00002] | requêtes économisées par page −0,0006 [−0,0013 ; +0,0001] (−0,1 %) | secondes économisées par page +0,011 [−0,000 ; +0,025] (0,1 %) | pas de gain mesurable |
| page | 0,1391 | +0,0000 [+0,0000 ; +0,0000] | 0,98107 | gain J +0,00000 [+0,00000 ; +0,00000] | requêtes économisées par page +0,0000 [+0,0000 ; +0,0000] (0,0 %) | secondes économisées par page +0,000 [+0,000 ; +0,000] (0,0 %) | pas de gain mesurable |
| tous (biais seul) | 0,1572 | +0,0181 [+0,0140 ; +0,0224] | 0,98095 | gain J +0,00011 [+0,00006 ; +0,00016] | requêtes économisées par page +0,0050 [+0,0026 ; +0,0076] (0,5 %) | secondes économisées par page +0,063 [+0,038 ; +0,089] (0,7 %) | gain mesurable sur J, établi, minuscule |

Perte du bandit complet : 0,1391 ; fréquence globale d'entraînement : 0,2187.

### 3.2 Par bloc de paramètres

« Sans signal » : la tête est remplacée par la même tête entraînée sans aucun signal (le biais seul : la fréquence moyenne de l'action). « Règle fixe » : le point est rendu aux règles fixes.

| Bloc retiré | Retiré par | J sans le bloc | Gain J du bloc | Requêtes économisées | Secondes économisées | Verdict du bloc |
|---|---|---|---|---|---|---|
| tête de cran (les trois) | sans signal | 0,98107 | gain J −0,00001 [−0,00002 ; +0,00001] | requêtes économisées par page −0,0013 [−0,0018 ; −0,0008] (−0,1 %) | secondes économisées par page +0,008 [−0,003 ; +0,021] (0,1 %) | pas de gain mesurable ; dégradation établie sur requêtes |
| tête de cran (les trois) | règle fixe | 0,98143 | gain J −0,00036 [−0,00091 ; +0,00008] | requêtes économisées par page +0,0426 [+0,0387 ; +0,0460] (4,0 %) | secondes économisées par page −0,786 [−1,308 ; −0,374] (−9,8 %) | gain mesurable en coût seulement (requêtes) ; dégradation établie sur secondes |
| têtes du rythme | sans signal | 0,98107 | gain J +0,00000 [−0,00001 ; +0,00001] | requêtes économisées par page +0,0000 [−0,0003 ; +0,0003] (0,0 %) | secondes économisées par page +0,000 [−0,002 ; +0,003] (0,0 %) | pas de gain mesurable |
| têtes du rythme | règle fixe | 0,98106 | gain J +0,00000 [−0,00000 ; +0,00001] | requêtes économisées par page −0,0001 [−0,0003 ; +0,0001] (−0,0 %) | secondes économisées par page +0,004 [−0,000 ; +0,008] (0,0 %) | pas de gain mesurable |
| têtes du retrait | sans signal | 0,98095 | gain J +0,00011 [+0,00007 ; +0,00016] | requêtes économisées par page +0,0061 [+0,0036 ; +0,0087] (0,6 %) | secondes économisées par page +0,053 [+0,032 ; +0,075] (0,6 %) | gain mesurable sur J, établi, minuscule |
| têtes du retrait | règle fixe | 0,98095 | gain J +0,00011 [+0,00007 ; +0,00016] | requêtes économisées par page +0,0061 [+0,0036 ; +0,0087] (0,6 %) | secondes économisées par page +0,053 [+0,032 ; +0,076] (0,6 %) | gain mesurable sur J, établi, minuscule |
| tête `rapide` | sans signal | 0,98107 | gain J +0,00000 [+0,00000 ; +0,00000] | requêtes économisées par page +0,0000 [+0,0000 ; +0,0000] (0,0 %) | secondes économisées par page +0,000 [+0,000 ; +0,000] (0,0 %) | pas de gain mesurable |
| tête `navigateur` | sans signal | 0,98100 | gain J +0,00006 [+0,00004 ; +0,00008] | requêtes économisées par page +0,0039 [+0,0027 ; +0,0049] (0,4 %) | secondes économisées par page +0,026 [+0,013 ; +0,039] (0,3 %) | gain mesurable sur J, établi, minuscule |
| tête `navigateur-identite` | sans signal | 0,98107 | gain J −0,00001 [−0,00002 ; +0,00001] | requêtes économisées par page −0,0013 [−0,0018 ; −0,0008] (−0,1 %) | secondes économisées par page +0,008 [−0,003 ; +0,021] (0,1 %) | pas de gain mesurable ; dégradation établie sur requêtes |

### 3.3 Importance des poids et des signaux

**Par permutation** (variation de la perte logarithmique quand le groupe est mélangé entre les échantillons d'évaluation ; moyenne de 8 graines, intervalle de Student) :

| Groupe | Perte en plus [IC95] |
|---|---|
| etat_hote | +0,02308 [+0,01676 ; +0,02940] |
| fournisseur | +0,00275 [+0,00107 ; +0,00442] |
| page | +0,00000 [+0,00000 ; +0,00000] |
| memoire | +0,06474 [+0,06156 ; +0,06792] |

**Par les poids** (somme sur les classes de |poids| × écart-type du signal, moyenne sur les graines, part du total de la tête) :

| Tête | etat_hote | fournisseur | page | memoire | Quatre signaux les plus lourds |
|---|---|---|---|---|---|
| rapide | 20 % | 21 % | 0 % | 59 % | `memoire.cran_qui_suffit=aucun` 11 %; `memoire.perdant=rapide` 10 %; `explicite.fournisseur=aucun` 9 %; `explicite.pages_hote_passe` 9 % |
| navigateur | 22 % | 28 % | 0 % | 50 % | `memoire.perdant=navigateur` 15 %; `explicite.fournisseur=aucun` 11 %; `memoire.cran_qui_suffit=aucun` 10 %; `explicite.fournisseur=datadome` 9 % |
| navigateur-identite | 39 % | 23 % | 0 % | 38 % | `explicite.pages_hote_passe` 13 %; `explicite.secondes_depuis_derniere` 11 %; `explicite.fournisseur=aucun` 9 %; `explicite.debit_recent_par_min` 9 % |

Effectifs d'entraînement du modèle principal (graine 601) : `cran:navigateur` 880, `cran:navigateur-identite` 5992, `cran:rapide` 328, `retrait:garder` 743, `retrait:retirer` 91, `rythme:1.0` 5903, `rythme:1.5` 260, `rythme:2.0` 244, `rythme:4.0` 253.

## Question 4 — Courbes d'apprentissage

Un modèle entraîné sur N expériences (N décisions de départ tirées au hasard dans 18 000 collectées sur les hôtes 0 à 149, jours 0 à 2, ε = 0,15), évalué sur 60 hôtes jamais vus. N = 0 : aucun modèle, les règles fixes s'appliquent. Huit graines ; intervalle de Student sur les graines, et écart aux règles fixes avec IC95 par hôtes.

| N expériences | dont départs rapide / navigateur / identité (moyenne) | Perte log. [IC95 graines] | J [IC95 graines] | J − règles fixes [IC95 hôtes] | Regret/page | Requêtes/page | Secondes/page | Départ suffisant |
|---|---|---|---|---|---|---|---|---|
| 0 | 0 / 0 / 0 | 1,9459 [1,9459 ; 1,9459] | 0,98100 [0,98094 ; 0,98107] | +0,00000 [+0,00000 ; +0,00000] | 0,00056 | 1,0645 | 8,07 | 96,9 % |
| 10 | 0 / 1 / 9 | 1,9459 [1,9459 ; 1,9459] | 0,98100 [0,98094 ; 0,98107] | +0,00000 [+0,00000 ; +0,00000] | 0,00056 | 1,0645 | 8,07 | 96,9 % |
| 50 | 3 / 5 / 42 | 0,3784 [0,3614 ; 0,3954] | 0,98095 [0,98093 ; 0,98097] | −0,00005 [−0,00061 ; +0,00044] | 0,00010 | 1,0169 | 8,88 | 98,1 % |
| 100 | 4 / 10 / 86 | 0,3742 [0,3616 ; 0,3868] | 0,98095 [0,98093 ; 0,98097] | −0,00005 [−0,00061 ; +0,00044] | 0,00010 | 1,0169 | 8,88 | 98,1 % |
| 500 | 25 / 57 / 418 | 0,2006 [0,1767 ; 0,2246] | 0,98093 [0,98091 ; 0,98095] | −0,00007 [−0,00062 ; +0,00040] | 0,00016 | 1,0211 | 8,86 | 97,5 % |
| 1000 | 48 / 116 / 836 | 0,1495 [0,1422 ; 0,1569] | 0,98095 [0,98091 ; 0,98100] | −0,00005 [−0,00060 ; +0,00042] | 0,00014 | 1,0200 | 8,85 | 97,7 % |
| 5000 | 231 / 562 / 4207 | 0,1401 [0,1329 ; 0,1473] | 0,98108 [0,98106 ; 0,98110] | +0,00007 [−0,00050 ; +0,00055] | 0,00012 | 1,0113 | 8,81 | 97,9 % |
| 10000 | 461 / 1104 / 8435 | 0,1385 [0,1319 ; 0,1451] | 0,98108 [0,98105 ; 0,98111] | +0,00008 [−0,00050 ; +0,00056] | 0,00011 | 1,0103 | 8,82 | 98,0 % |
| fréquence globale (perte seulement) | — | 0,2187 [0,2123 ; 0,2251] | — | — | — | — | — | — |
| règles fixes | — | — | 0,98100 | 0 | 0,00056 | 1,0645 | 8,07 | 96,9 % |
| règles + mémoire | — | — | 0,98150 | +0,00050 [+0,00035 ; +0,00067] | 0,00022 | 1,0334 | 8,06 | 98,2 % |

La perte logarithmique passe de 1,9459 (N = 0) à 0,1385 (N = 10 000) ; elle est à moins de 2 % de sa valeur finale dès N = 5000.

## Question 5 — Adaptation temporelle et oubli

60 hôtes de la partie 5, isolés de toute limite et de tout bannissement : règles A (jours 0 à 3), règles B (jours 4 à 7), retour aux règles A (jours 8 à 11), 40 pages par jour. Quatre sortes de changement, à tour de rôle (15 hôtes chacune). Le bandit est le modèle principal (entraîné sur les jours 0 à 2 des hôtes 0 à 59). Moyenne sur 8 graines. `sans_exploration` : politique en production ; `avec_exploration` : ε = 0,15 (hôtes d'expérience) ; `oubli_jour_5` : la mémoire des hôtes est effacée avant la passe du jour 5 (`wisp memoire oublier`).

### 5.1 Part de départs au cran suffisant, par jour (tous les hôtes, moyenne des graines)

| Politique / condition | j0 | j1 | j2 | j3 | j4 | j5 | j6 | j7 | j8 | j9 | j10 | j11 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| bandit / sans_exploration | 98 | 98 | 98 | 98 | 98 | 98 | 98 | 98 | 98 | 98 | 98 | 98 |
| bandit / oubli_jour_5 | 98 | 98 | 98 | 98 | 98 | 98 | 97 | 98 | 98 | 98 | 98 | 98 |
| bandit / avec_exploration | 98 | 98 | 98 | 98 | 97 | 97 | 97 | 97 | 98 | 97 | 98 | 98 |
| memoire / sans_exploration | 96 | 99 | 99 | 99 | 97 | 97 | 97 | 98 | 98 | 98 | 98 | 98 |
| memoire / oubli_jour_5 | 96 | 99 | 99 | 99 | 97 | 97 | 99 | 99 | 97 | 98 | 98 | 98 |
| memoire / avec_exploration | 96 | 98 | 98 | 98 | 97 | 97 | 97 | 97 | 98 | 98 | 98 | 98 |
| regles_fixes / sans_exploration | 96 | 97 | 96 | 96 | 97 | 97 | 97 | 97 | 97 | 96 | 96 | 96 |
| regles_fixes / avec_exploration | 96 | 96 | 96 | 96 | 96 | 96 | 96 | 96 | 96 | 96 | 96 | 96 |

Jours 4 à 7 : règles B ; jours 8 à 11 : retour aux règles A. La part reste vers 97-98 % tout du long : 96 % des pages n'ont qu'un départ permis (le niveau ne redescend pas dans une passe), donc le cran de départ y est forcé et « suffisant » presque toujours.

### 5.2 Regret × 1 000 par page, toutes pages, par jour

| Regret × 1 000 par page | j0 | j1 | j2 | j3 | j4 | j5 | j6 | j7 | j8 | j9 | j10 | j11 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| bandit / sans_exploration | 0,12 | 0,15 | 0,12 | 0,12 | 0,15 | 0,12 | 0,12 | 0,12 | 0,12 | 0,12 | 0,11 | 0,12 |
| bandit / oubli_jour_5 | 0,12 | 0,15 | 0,12 | 0,12 | 0,15 | 0,12 | 0,14 | 0,12 | 0,15 | 0,13 | 0,12 | 0,12 |
| bandit / avec_exploration | 0,14 | 0,14 | 0,14 | 0,15 | 0,16 | 0,14 | 0,15 | 0,14 | 0,15 | 0,14 | 0,13 | 0,14 |
| memoire / sans_exploration | 0,59 | 0,07 | 0,07 | 0,07 | 0,29 | 0,19 | 0,17 | 0,15 | 0,10 | 0,10 | 0,10 | 0,10 |
| memoire / oubli_jour_5 | 0,59 | 0,07 | 0,07 | 0,07 | 0,29 | 0,48 | 0,07 | 0,07 | 0,38 | 0,17 | 0,15 | 0,14 |
| memoire / avec_exploration | 0,50 | 0,10 | 0,11 | 0,11 | 0,24 | 0,20 | 0,18 | 0,16 | 0,15 | 0,13 | 0,13 | 0,12 |
| regles_fixes / sans_exploration | 0,59 | 0,59 | 0,59 | 0,59 | 0,48 | 0,48 | 0,48 | 0,48 | 0,59 | 0,59 | 0,59 | 0,59 |
| regles_fixes / avec_exploration | 0,50 | 0,50 | 0,49 | 0,49 | 0,41 | 0,41 | 0,42 | 0,42 | 0,51 | 0,52 | 0,50 | 0,49 |

### 5.3 Temps de récupération du protocole (part de départs suffisants ≥ 90 % du plateau des jours 2 et 3), tous les hôtes

| Politique / condition | Après le changement (j4) | Après le retour (j8) |
|---|---|---|
| bandit / sans_exploration | 0,0 j (0 non) | 0,0 j (0 non) |
| bandit / oubli_jour_5 | 0,0 j (0 non) | 0,0 j (0 non) |
| bandit / avec_exploration | 0,0 j (0 non) | 0,0 j (0 non) |
| memoire / sans_exploration | 0,0 j (0 non) | 0,0 j (0 non) |
| memoire / oubli_jour_5 | 0,0 j (0 non) | 0,0 j (0 non) |
| memoire / avec_exploration | 0,0 j (0 non) | 0,0 j (0 non) |
| regles_fixes / sans_exploration | 0,0 j (0 non) | 0,0 j (0 non) |
| regles_fixes / avec_exploration | 0,0 j (0 non) | 0,0 j (0 non) |

Résultat du protocole : 0 jour partout, c'est-à-dire que cette mesure ne détecte aucun changement. Elle est aveugle : elle compte les départs forcés. La mesure suivante, **ajoutée après cette première lecture** (elle n'est pas dans le protocole), ne compte que les pages où un vrai choix existait.

### 5.3b (ajouté après coup) Pages à vrai choix seulement : regret × 1 000 par page à choix, par jour

| Politique / condition | j0 | j1 | j2 | j3 | j4 | j5 | j6 | j7 | j8 | j9 | j10 | j11 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| bandit / sans_exploration | 4,6 | 3,9 | 3,6 | 3,6 | 4,6 | 4,1 | 4,0 | 4,0 | 3,8 | 3,9 | 3,8 | 4,0 |
| bandit / oubli_jour_5 | 4,6 | 3,9 | 3,6 | 3,6 | 4,6 | 4,8 | 3,9 | 3,7 | 4,4 | 4,2 | 3,9 | 4,0 |
| bandit / avec_exploration | 4,6 | 4,5 | 4,3 | 4,4 | 4,6 | 4,0 | 4,3 | 4,0 | 4,3 | 4,1 | 3,7 | 3,8 |
| memoire / sans_exploration | 1,8 | 0,2 | 0,2 | 0,3 | 4,9 | 3,3 | 3,1 | 2,5 | 1,0 | 1,0 | 0,9 | 1,0 |
| memoire / oubli_jour_5 | 1,8 | 0,2 | 0,2 | 0,3 | 4,9 | 0,9 | 0,1 | 0,1 | 5,3 | 2,2 | 2,0 | 1,9 |
| memoire / avec_exploration | 3,4 | 1,3 | 1,3 | 1,2 | 4,6 | 3,6 | 3,3 | 2,6 | 2,6 | 1,8 | 1,8 | 1,5 |
| regles_fixes / sans_exploration | 1,8 | 1,8 | 1,8 | 1,8 | 0,9 | 0,9 | 0,9 | 0,9 | 1,8 | 1,8 | 1,8 | 1,8 |
| regles_fixes / avec_exploration | 3,4 | 3,5 | 3,5 | 3,5 | 1,9 | 1,8 | 2,0 | 2,0 | 3,8 | 3,2 | 3,4 | 3,2 |

Nombre moyen de pages à choix par jour (bandit, 2 400 pages par jour) : 96.

Part de départs suffisants sur ces pages (%) :

| Politique / condition | j0 | j1 | j2 | j3 | j4 | j5 | j6 | j7 | j8 | j9 | j10 | j11 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| bandit / sans_exploration | 18 | 35 | 35 | 36 | 20 | 21 | 22 | 23 | 32 | 29 | 28 | 28 |
| bandit / oubli_jour_5 | 18 | 35 | 35 | 36 | 20 | 10 | 28 | 31 | 28 | 27 | 28 | 29 |
| bandit / avec_exploration | 23 | 27 | 28 | 27 | 23 | 26 | 23 | 28 | 31 | 28 | 32 | 32 |
| memoire / sans_exploration | 89 | 96 | 95 | 95 | 46 | 53 | 55 | 61 | 80 | 79 | 80 | 79 |
| memoire / oubli_jour_5 | 89 | 96 | 95 | 95 | 46 | 94 | 98 | 98 | 52 | 71 | 72 | 74 |
| memoire / avec_exploration | 74 | 76 | 74 | 76 | 40 | 46 | 48 | 58 | 60 | 68 | 66 | 71 |
| regles_fixes / sans_exploration | 89 | 89 | 89 | 89 | 94 | 94 | 94 | 94 | 89 | 89 | 89 | 89 |
| regles_fixes / avec_exploration | 74 | 74 | 73 | 73 | 81 | 81 | 80 | 80 | 71 | 76 | 73 | 75 |

Temps de récupération sur ces pages (jours pour repasser sous 1,5 × le regret du plateau des jours 2 et 3 ; répartition sur les 8 graines) :

| Politique / condition | Après le changement (j4) | Après le retour (j8) |
|---|---|---|
| bandit / sans_exploration | 3 j (1/8) ; aucune dégradation (6/8) ; non (1/8) | 2 j (1/8) ; aucune dégradation (6/8) ; non (1/8) |
| bandit / oubli_jour_5 | 2 j (1/8) ; 3 j (1/8) ; aucune dégradation (6/8) | 2 j (1/8) ; aucune dégradation (6/8) ; non (1/8) |
| bandit / avec_exploration | aucune dégradation (8/8) | aucune dégradation (8/8) |
| memoire / sans_exploration | non (8/8) | non (8/8) |
| memoire / oubli_jour_5 | 2 j (8/8) | non (8/8) |
| memoire / avec_exploration | non (8/8) | 1 j (4/8) ; 2 j (1/8) ; 3 j (1/8) ; aucune dégradation (1/8) ; non (1/8) |
| regles_fixes / sans_exploration | aucune dégradation (8/8) | aucune dégradation (8/8) |
| regles_fixes / avec_exploration | aucune dégradation (8/8) | aucune dégradation (8/8) |

« aucune dégradation » ne veut pas dire « bon » : le bandit part d'un regret élevé sur ces pages (il prend le plus haut cran) et n'a donc rien à perdre ; les règles fixes ne regardent pas la mémoire, elles ne peuvent pas être trompées.

### 5.4 Effet de `memoire oublier` (effacement au jour 5) : regret × 1 000 par page à choix, jours 5 à 7 puis 8 à 11

| Politique | Changement | j5-j7 : sans oubli → avec oubli | j8-j11 : sans oubli → avec oubli |
|---|---|---|---|
| bandit | tous | 4,1 → 4,1 | 3,9 → 4,1 |
| bandit | legere→lourde (plus cher) | 2,4 → 2,9 | 5,6 → 5,6 |
| bandit | lourde→legere (moins cher) | 5,8 → 5,9 | 2,3 → 2,7 |
| bandit | standard→legere (moins cher) | 5,6 → 5,5 | 3,8 → 4,2 |
| bandit | standard→lourde (plus cher) | 2,5 → 2,8 | 4,0 → 4,3 |
| memoire | tous | 3,0 → 0,4 | 1,0 → 2,9 |
| memoire | legere→lourde (plus cher) | 2,5 → 2,7 | 0,6 → 3,1 |
| memoire | lourde→legere (moins cher) | 3,8 → 0,1 | 1,1 → 3,3 |
| memoire | standard→legere (moins cher) | 3,3 → 0,1 | 1,8 → 2,0 |
| memoire | standard→lourde (plus cher) | 3,4 → 3,0 | 2,6 → 4,6 |

## Question 6 — Calibration de la confiance

Probabilité annoncée de réussite (`ok` ou `304`) du cran tenté, face à la fréquence observée, sur les échantillons d'évaluation (hôtes jamais vus, ε = 0,15 : tous les crans sont tentés). Dix tranches égales. ECE = Σ n/N × |probabilité moyenne − fréquence|. IC95 par hôtes.

### Cran `rapide` : 2735 échantillons ; ECE de la réussite 0,0644 [0,0465 ; 0,1038]

| Tranche annoncée | Effectif | Probabilité moyenne annoncée | Fréquence observée | Écart |
|---|---|---|---|---|
| 0,0–0,1 | 415 | 0,022 | 0,000 | +0,022 |
| 0,1–0,2 | 88 | 0,156 | 0,375 | −0,219 |
| 0,2–0,3 | 81 | 0,247 | 0,728 | −0,482 |
| 0,3–0,4 | 141 | 0,349 | 0,695 | −0,346 |
| 0,4–0,5 | 390 | 0,456 | 0,508 | −0,052 |
| 0,5–0,6 | 571 | 0,543 | 0,513 | +0,030 |
| 0,6–0,7 | 240 | 0,651 | 0,637 | +0,013 |
| 0,7–0,8 | 222 | 0,747 | 0,694 | +0,053 |
| 0,8–0,9 | 128 | 0,856 | 0,883 | −0,027 |
| 0,9–1,0 | 459 | 0,950 | 0,959 | −0,009 |

### Cran `navigateur` : 5501 échantillons ; ECE de la réussite 0,0437 [0,0278 ; 0,0600]

| Tranche annoncée | Effectif | Probabilité moyenne annoncée | Fréquence observée | Écart |
|---|---|---|---|---|
| 0,0–0,1 | 98 | 0,052 | 0,000 | +0,052 |
| 0,1–0,2 | 23 | 0,129 | 0,000 | +0,129 |
| 0,2–0,3 | 4 | 0,247 | 0,000 | +0,247 |
| 0,3–0,4 | 12 | 0,316 | 0,083 | +0,233 |
| 0,4–0,5 | 23 | 0,443 | 0,348 | +0,095 |
| 0,5–0,6 | 33 | 0,570 | 0,576 | −0,006 |
| 0,6–0,7 | 146 | 0,669 | 0,795 | −0,126 |
| 0,7–0,8 | 735 | 0,754 | 0,891 | −0,138 |
| 0,8–0,9 | 833 | 0,848 | 0,942 | −0,094 |
| 0,9–1,0 | 3594 | 0,966 | 0,974 | −0,008 |

### Cran `navigateur-identite` : 49364 échantillons ; ECE de la réussite 0,0028 [0,0004 ; 0,0053]

| Tranche annoncée | Effectif | Probabilité moyenne annoncée | Fréquence observée | Écart |
|---|---|---|---|---|
| 0,7–0,8 | 7 | 0,765 | 1,000 | −0,235 |
| 0,8–0,9 | 24 | 0,881 | 0,958 | −0,077 |
| 0,9–1,0 | 49333 | 0,982 | 0,985 | −0,003 |

ECE par issue et par cran (une graine à la fois, moyenne des 8) :

| Cran | ok | bloque | defi | limite | vide | 304 | erreur_reseau |
|---|---|---|---|---|---|---|---|
| rapide | 0,0829 | 0,0054 | 0,0671 | 0,0312 | 0,0054 | 0,0054 | 0,0061 |
| navigateur | 0,0543 | 0,0414 | 0,0040 | 0,0034 | 0,0040 | 0,0040 | 0,0046 |
| navigateur-identite | 0,0053 | 0,0012 | 0,0025 | 0,0025 | 0,0025 | 0,0025 | 0,0035 |

## Question 7 — Fuites et surapprentissage

### 7.1 Séparation entraînement / évaluation (contrôlée à chaque graine)

| Contrôle | Résultat sur les 8 graines |
|---|---|
| `verifier_separation` (hôtes disjoints et périodes disjointes) | 8 / 8 passés |
| Hôtes d'entraînement revus à l'évaluation | 0 (max sur les graines) |
| Épisodes communs (identifiants) | 0 |
| Jours d'entraînement / d'évaluation | [0, 1, 2] / [3, 4, 5] |
| Graines de test | 601 à 608 (aucune ne figure dans les mesures précédentes : 1-5, 11-25, 75-104, 101-105, 201-205, 301-305, 401-405, 501-505) |
| Hôtes de test | 305-364 (questions 1 à 4, 6, 7), 400-459 (question 5), 500-649 (famille absente) : tous au-delà de 300, tirés depuis l'empreinte du gel |
| Poids évalués = poids gelés | oui : chaque mesure a refusé de continuer sinon (22 modèles par graine) |

Les faits d'un épisode ne viennent que de passes strictement antérieures (`faits_a_la_date`, tests de `tests/test_ia_jeux.py`).

### 7.2 Modèle entraîné sur des étiquettes permutées (il ne peut rien apprendre : toute avance serait une fuite)

| Modèle | Perte logarithmique sur hôtes jamais vus |
|---|---|
| bandit complet | 0,1391 |
| bandit sur étiquettes permutées | 0,2318 |
| fréquence globale | 0,2187 |
| bandit entraîné dans un monde à fournisseur indépendant | 0,1327 |

Permuté − fréquence globale : +0,0131 [+0,0110 ; +0,0149] (≥ 0 attendu : sans fuite, le permuté ne fait pas mieux que la fréquence). Complet − fréquence globale : −0,0796 [−0,0896 ; −0,0682].

J du bandit permuté contre les règles fixes (hôtes jamais vus) : +0,00006 [−0,00029 ; +0,00038].

### 7.3 Écart entre entraînement et test

Gain de la perte logarithmique sur la fréquence globale (positif = le modèle apprend quelque chose), sur les échantillons d'entraînement (dans l'échantillon) et sur ceux de test ; puis `J` du bandit moins `J` des règles fixes, sur trois jeux.

| Mesure | Valeur [IC95 par hôtes] |
|---|---|
| Perte du bandit, entraînement (dans l'échantillon) | 0,1209 |
| Perte du bandit, test (hôtes jamais vus) | 0,1391 |
| Gain sur la fréquence globale, entraînement | +0,0979 [+0,0900 ; +0,1055] |
| Gain sur la fréquence globale, test | +0,0796 [+0,0682 ; +0,0896] |

| Jeu | J bandit − règles fixes | J bandit − règles + mémoire | J bandit | Départ suffisant (bandit) |
|---|---|---|---|---|
| hôtes d'entraînement, jours d'entraînement | +0,00038 [−0,00003 ; +0,00075] | −0,00017 [−0,00051 ; +0,00010] | 0,98114 | 97,8 % |
| hôtes d'entraînement, jours d'évaluation | +0,00020 [−0,00020 ; +0,00055] | −0,00029 [−0,00063 ; −0,00004] | 0,98110 | 97,9 % |
| hôtes neufs, jours d'évaluation | +0,00006 [−0,00051 ; +0,00054] | −0,00043 [−0,00095 ; −0,00001] | 0,98107 | 97,9 % |

### 7.4 Une famille de règles absente de l'entraînement

Modèle `absente_X` : entraîné sur les hôtes 0 à 149 **sans** les hôtes de la famille X ; `contrôle_X` : même nombre d'expériences, toutes familles. Évalués sur les hôtes 500 à 649 (fournisseur indépendant), séparés par famille. Les hôtes dits « atypiques » (un type de page tiré au hasard) peuvent partager des règles avec d'autres familles : la famille absente l'est à 85 % près.

| Famille évaluée | J absente | J contrôle | J règles fixes | J règles + mémoire | absente − contrôle [IC95] | absente − règles fixes [IC95] | Départ suffisant (absente contre contrôle) | Perte log. (absente contre contrôle) |
|---|---|---|---|---|---|---|---|---|
| legere (48 hôtes) | 0,98109 | 0,98108 | 0,98132 | 0,98175 | +0,00001 [+0,00000 ; +0,00001] | −0,00024 [−0,00074 ; +0,00020] | 97,8 % contre 97,7 % | 0,1672 contre 0,1592 |
| standard (53 hôtes) | 0,98108 | 0,98109 | 0,98014 | 0,98096 | −0,00001 [−0,00002 ; −0,00000] | +0,00094 [+0,00048 ; +0,00150] | 97,9 % contre 98,1 % | 0,1453 contre 0,1409 |
| lourde (49 hôtes) | 0,98107 | 0,98108 | 0,98080 | 0,98127 | −0,00001 [−0,00002 ; +0,00000] | +0,00027 [−0,00002 ; +0,00054] | 97,9 % contre 98,0 % | 0,1551 contre 0,1489 |

### 7.5 Entraîné dans un monde où le fournisseur ne dit rien de la famille

| Mesure | Valeur [IC95] |
|---|---|
| J indépendant − J complet (monde d'entraînement lié) | +0,00001 [−0,00001 ; +0,00003] |
| J indépendant − J règles fixes | +0,00008 [−0,00050 ; +0,00056] |
| Perte indépendant − perte complet | −0,0063 [−0,0087 ; −0,0039] |

## Verdicts par composant (rendus par le script, protocole §5)

| Composant | Retiré par | Verdict |
|---|---|---|
| groupe `memoire` | retrait réentraîné | gain mesurable sur J, établi, minuscule |
| groupe `etat_hote` | retrait réentraîné | gain mesurable sur J, établi, minuscule |
| groupe `fournisseur` | retrait réentraîné | pas de gain mesurable |
| groupe `page` | retrait réentraîné | pas de gain mesurable |
| tous les signaux | biais seul | gain mesurable sur J, établi, minuscule |
| bloc tête de cran (les trois) | sans signal | pas de gain mesurable ; dégradation établie sur requêtes |
| bloc tête de cran (les trois) | règle fixe | gain mesurable en coût seulement (requêtes) ; dégradation établie sur secondes |
| bloc têtes du rythme | sans signal | pas de gain mesurable |
| bloc têtes du rythme | règle fixe | pas de gain mesurable |
| bloc têtes du retrait | sans signal | gain mesurable sur J, établi, minuscule |
| bloc têtes du retrait | règle fixe | gain mesurable sur J, établi, minuscule |
| bloc tête `rapide` | sans signal | pas de gain mesurable |
| bloc tête `navigateur` | sans signal | gain mesurable sur J, établi, minuscule |
| bloc tête `navigateur-identite` | sans signal | pas de gain mesurable ; dégradation établie sur requêtes |
| bandit complet contre le hasard | ensemble du modèle | gain mesurable sur J, établi, minuscule |
| bandit complet contre les règles fixes | ensemble du modèle | gain mesurable en coût seulement (requêtes) ; dégradation établie sur secondes |
| bandit complet contre règles + mémoire | ensemble du modèle | gain mesurable en coût seulement (requêtes) ; dégradation établie sur J, secondes |
| règles + mémoire contre règles fixes | ensemble des règles de mémoire | gain mesurable sur J, établi, minuscule |

## Pistes d'amélioration (propositions, non codées : cette consolidation est une mesure)

1. **Aligner l'objectif de la tête de cran sur `J`.** Elle prédit la réussite de la *première* tentative et la compte pour 1 ; `J` la rend par la montée. Lui faire compter l'échec pour ce qu'il coûte (les tentatives suivantes) rapprocherait ce qu'elle optimise de ce qui est payé. Preuve de l'écart : colonne `premiere` contre `complete` (§ 1.6) et 26 % de départs suffisants sur les pages à choix (§ 1.4).
2. **Décider du niveau par type de page, pas par passe.** Aujourd'hui le niveau ne redescend jamais dans une passe : 96 % des pages n'ont plus aucun choix. Marge analytique d'un oracle si les trois départs étaient permis à chaque page : 0,0097 par page (§ 1.5), soit environ 18 fois la marge actuelle (0,00056). C'est une règle du moteur (une garde), donc une décision pour l’équipe, pas pour le modèle.
3. **Retirer ou geler ce qui ne sert à rien** : le groupe `page` (constant à 0 ici : à vérifier sur données réelles avant de conclure), les têtes de rythme (aucun effet mesuré sur `J` ni sur les limites), et le groupe `fournisseur` tant que l'entraînement se fait dans un monde où il est lié à la famille (il dégrade la prédiction sur des hôtes indépendants).
4. **Collecter plus de choix.** Seuls 16 % des départs d'entraînement (sur 10 000) sont `rapide` ou `navigateur` : la tête `rapide` apprend sur quelques centaines d'exemples. Une collecte qui remet le niveau à zéro à chaque page, sur les hôtes d'expérience seulement, multiplierait les vrais choix.
5. **Publier requêtes par page et secondes par page à côté de `J`** (sans changer C4) : `J` pèse 0,01 par requête contre 1 pour une page, il écrase les gains de coût ; le bandit économise des requêtes et paie en secondes, ce que `J` ne montre pas.
6. **Redescendre.** « Règles + mémoire » ne retente jamais un cran moins cher après un changement vers des règles plus légères ; `memoire oublier` répare à la main. Un réessai périodique du cran moins cher (sur hôtes d'expérience) ou une expiration du fait « cran qui suffit » ferait la même chose sans intervention.

## Ce qui n'est pas vérifié

- Tout est mesuré dans le simulateur calibré : navigateur sans mesure réelle, coût de `navigateur-identite` extrapolé, limites de débit et bannissements non calibrés (voir `calibration-simulateur-2026-12-03.md`). Aucun site réel, aucun vrai navigateur. « Le bandit ne gagne pas » vaut pour ce simulateur.
- Les politiques ne voient pas exactement les mêmes pages (le tirage des types de page dépend du nombre d'identifiants tirés) : les écarts sont appariés par hôte et par graine, pas page à page ; l'intervalle par hôtes en tient compte.
- Le regret est celui du *départ*, calculé sans bruit ni limite : l'oracle ne choisit que le cran de départ, pas le rythme ni le retrait. La « marge si les trois départs étaient permis » est analytique, rien n'a été simulé.
- Les classes d'enjeu (seuils 0,001 et 0,005) sont fixées d'avance mais arbitraires ; la classe `se_valent` est vide (les coûts des crans diffèrent toujours d'au moins 0,0012).
- La mesure 5.3b (pages à choix, récupération relative à 1,5 × le plateau) est **ajoutée après la première lecture** : la mesure du protocole (part de départs suffisants) est aveugle. Elle n'a pas de seuil fixé d'avance ; le 1,5 est arbitraire.
- Question 5 : hôtes isolés de toute limite et de tout bannissement ; changements de règles complets (une famille pour une autre) ; le modèle n'a pas été réentraîné après le changement (c'est la mémoire qui devrait s'adapter, pas un nouvel entraînement).
- Le groupe `page` est constant à 0 dans le simulateur (`json_vu` et `api_vue` jamais émis) : son absence d'effet n'est pas une preuve qu'il est inutile en production.
- Une seule famille de simulateur ; huit graines, mêmes 60 hôtes pour les questions 1 à 4 et 6 ; les intervalles par hôtes ne couvrent pas une autre population d'hôtes. Pas de correction pour comparaisons multiples (verdicts sur trois métriques).
