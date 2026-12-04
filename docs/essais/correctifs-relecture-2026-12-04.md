# Correctifs de la relecture de la partie 2 : ce qu'ils peuvent changer aux chiffres publiés (2026-12-04)

Six défauts relevés par la relecture indépendante sont corrigés (un commit chacun, un test écrit d'abord et vu échouer).
**Aucune mesure lourde n'a été relancée** (une mesure du laboratoire occupait la machine). Les rapports existants
(`decision-partie2-*.md`, `intelligence-decision-2026-12-03.md`, `generations-2026-12-03.md`) ne sont **pas touchés** et
aucun critère n'est réécrit : ils décrivent ce qui a été mesuré avec l'ancien code. Ce document dit, point par point, quels
chiffres sont concernés, dans quel sens, et comment refaire les mesures dans de **nouveaux** fichiers.

Légende : *simulateur* = tout ce qui passe par `ia/collecte.py` (C2 calibré, C3, C5) ; *Chrome* = `scripts/mesure_decision.py`
(vrai moteur, mémoire réelle).

## Ce que chaque point peut changer

| # | Correctif | Chiffres publiés concernés | Sens |
|---|---|---|---|
| 1 | Séparation apprentissage / évaluation : les contrôles de `wisp modele evaluer` et `activer` couvrent aussi les décisions `rythme` / `retrait` apprises | Aucun. Les mesures entraînent sur les hôtes 0 à 59 et évaluent sur d'autres hôtes : les décisions apprises sont déjà disjointes (non relancé, vrai par construction du protocole). | Ne peut que **refuser davantage** un candidat dont des décisions recoupent l'évaluation. |
| 2 | Contexte figé avant le choix du modèle ; l'ouverture du cran reste dans le coût de l'épisode | *Simulateur* : aucun (le simulateur ne passe pas par `escalade`). *Chrome* : les épisodes où un cran s'ouvre portent désormais `secondes_depuis_derniere` d'avant l'ouverture (plus petit) et un `cout_ms` qui contient l'ouverture (plus grand). | Dans les mesures Chrome, `J` (−0,001 par seconde) et les secondes par page **baissent / montent un peu** pour les politiques qui ouvrent un navigateur ; la page concernée perd de l'ordre de `durée d'ouverture × 0,001`. Les apprentissages sur des épisodes réels voient un contexte plus fidèle. |
| 3 | Signaux du simulateur alignés sur le produit : `defis_hote_passe` compte les défis ; `secondes_depuis_derniere` part de la **fin** de la requête précédente ; `debit_recent_par_min` compte les fins | Tous les chiffres du *simulateur* qui dépendent d'un modèle appris ou d'une règle qui lit ces signaux : C2 calibré (cellules A à D), C3 (tous les entraînements, ablations, adaptation, fuites), C5 (`auto-bandit`, diagnostics, `hasard` appris). Les politiques sans modèle (HTTP, navigateur, `auto-regles`, `oracle`) ne lisent pas ces signaux. | **Non prévisible**, probablement faible : avant, `defis_hote_passe` était constant à 0 (un groupe de signaux sans information) ; il peut maintenant servir aux têtes de rythme et de retrait, donc le gain du bandit (surtout rythme et retrait, +0,0004 mesuré) peut **monter ou baisser** ; « bandit contre mémoire seule : non démontré » peut changer de verdict. Les écarts de temps depuis la dernière requête diminuent de la durée de la requête (0,05 s rapide, 1,2 à 1,4 s navigateur). L'empreinte de l'ancien simulateur (test `test_l_ancien_simulateur_reste_reproductible`) a changé pour cette raison ; le gel C3 se reproduit encore avec `SIGNAUX_DU_PRODUIT = False`. |
| 4 | Le temps publié est le temps écoulé complet (`secondes_ecoulees` : pauses de rythme et `Retry-After` compris), à part du coût des requêtes (`secondes`) | Toutes les colonnes « secondes par page » de C3 et C5 (« Secondes/page », « Temps (s par page) ») : elles mesuraient le coût des requêtes seul. Les phrases « le bandit économise des requêtes et paie en secondes » comparent donc des coûts de requêtes, pas des vitesses. | Le temps écoulé par page vaut environ `1 s × multiplicateur de rythme + coût des requêtes` : **il monte** pour toute politique qui ralentit (multiplicateur 1,5 à 4) et **efface presque** l'écart HTTP / navigateur / Auto (≈ 1,05 s contre ≈ 2,2 s au lieu de 0,05 contre 1,2). Une comparaison de vitesse peut changer de verdict. Le coût des requêtes (donc `J`) ne change pas par ce correctif. |
| 5 | Le témoin « hasard » du banc C5 ne tire plus de retrait d'identité (le produit le refuse avec `--generation hasard`) ; il tire toujours le cran et le rythme | C5 : la ligne `hasard` (0,9810 publié) et les écarts publiés contre elle (« Auto bandit contre hasard », « générations contre hasard »). Les écarts entre les autres générations (par exemple mémoire contre règles fixes, +0,00073) ne dépendent pas du témoin. Pas touchés : le `hasard` de C3 (`hasard`, `cran_hasard`, `autres_hasard`) et `j_hasard` de `wisp modele evaluer`, qui sont des **témoins de protocole** (uniforme sur les trois points, objectifs v2 et v4) et non la génération de la ligne de commande : l'écart est **déclaré**, pas corrigé. | `J` du hasard C5 **baisse ou reste égal** (il bénéficiait d'un retrait que le réglage ne permet pas, surtout sur les hôtes qui bannissent après trente lectures : 0,9810 avant) ; les écarts des autres générations contre lui **montent ou restent égaux** ; un « non démontré » peut devenir « démontré ». |
| 6 | Le lot final se lit une fois : un registre versionné (`docs/essais/lots-lus.json`) le reconnaît par son nom et par ses hôtes et graines, sans date ni dossier de sortie | Aucun. | Aucun (garde). Les lots `final` à `final4`, déjà lus le 03/12, y sont inscrits. |

Ce que ces six points ne changent pas : les seuils, les critères C1 à C9, les coûts de la table de calibration, les hôtes
et graines des protocoles.

## Refaire les mesures plus tard (nouveaux fichiers)

Le gel de chaque famille se **commite avant** les cellules ou les graines. Choisir une date `AAAA-MM-JJ` postérieure au
03/12 et un dossier de sortie neuf ; les deux variables ci-dessous écartent la mesure des fichiers existants (sans elles,
les scripts C3 et C5 écriraient dans `gel-c3-2026-12-03.json`, `generations-2026-12-03.md` et **reliraient les modèles
mis en cache** dans `outputs/essais/modeles-c3` et `modeles-c5`, entraînés avec les anciens signaux).

```bash
export WISP_DATE_MESURE=2026-12-08                         # C3 et C5 : nom du gel et du rapport
export WISP_SORTIE_MESURE=outputs/essais-relecture-2026-12-08   # C3 et C5 : JSON bruts et modèles
```

**C2 (simulateur calibré)** — la date des fichiers est celle du jour (aucune variable) ; chaque appel sous 10 minutes :

```bash
uv run python scripts/mesure_decision_calibre.py geler        # puis commiter docs/essais/gel-calibre-<date>.json
uv run python scripts/mesure_decision_calibre.py cellule A    # idem B, C, D
uv run python scripts/mesure_decision_calibre.py rapport      # écrit docs/essais/decision-partie2-calibre-<date>.md
```

Chrome sur les hôtes du nouveau gel (vrai Chrome ; `WISP_FENETRE_POSITION=-1680,0` devant, point 2 concerné) :

```bash
uv run python scripts/mesure_decision.py --hotes-apres-gel docs/essais/gel-calibre-<date>.json --document <autre fichier>
```

Le lot final de la mesure hors ligne ne peut pas être refait : `final` à `final4` sont lus et le registre le refuse. Un
nouveau lot (`final5`, hôtes et graines jamais lus : hôtes au-delà de 194 hors 500-649 et 1000-1059, graines hors
1-5, 101-105, 201-205, 301-305, 401-405, 501-505, 601-608, 701-708) est une **décision à prendre** avant de le définir. Le
lot `validation` peut se relire : `uv run python scripts/mesure_decision_hors_ligne.py --lot validation`.

**C3** (graines 601 à 608, protocole `docs/ia/objectifs-et-metriques-v4.md`, chaque appel sous 10 minutes) :

```bash
uv run python scripts/intelligence_decision.py geler          # puis commiter docs/essais/gel-c3-<date>.json
uv run python scripts/intelligence_decision.py principal --graine 601-608     # ≈ 80 s par graine
uv run python scripts/intelligence_decision.py departs --graine 601-608
uv run python scripts/intelligence_decision.py courbes --graine 601-608
uv run python scripts/intelligence_decision.py adaptation --graine 601-608    # ≈ 80 s par graine
uv run python scripts/intelligence_decision.py fuites --graine 601-608        # ≈ 130 s par graine
uv run python scripts/intelligence_decision_rapport.py        # écrit docs/essais/intelligence-decision-<date>.md
```

(découper `--graine a-b` en tranches pour tenir sous 10 minutes par appel.)

**C5** (graines 701 à 708, protocole `docs/ia/objectifs-et-metriques-v5.md`) :

```bash
uv run python scripts/generations_banc.py geler               # puis commiter docs/essais/gel-c5-<date>.json
uv run python scripts/generations_banc.py mesurer --graine 701-706     # ≈ 100 s par graine
uv run python scripts/generations_banc.py mesurer --graine 707-708
uv run python scripts/generations_rapport.py                  # écrit docs/essais/generations-<date>.md
```

À savoir avant de publier les nouveaux rapports :

- Les tableaux de C3 et C5 ont deux colonnes de temps : « Coût des requêtes (s/page) » (l'ancienne grandeur) et « Temps
  écoulé (s/page) » (le temps réel simulé). Les anciens JSON bruts n'ont pas la clé `secondes_ecoulees` : ne pas les mêler
  aux nouveaux.
- Les scripts de rapport portent des phrases de lecture écrites à la main (ex. « le bandit économise des requêtes et paie
  en secondes ») : elles décrivaient les anciens chiffres. À **relire** contre les nouveaux avant de les publier.
- Le gel C3 d'origine se reproduit encore (test `test_les_poids_du_gel_se_reproduisent`, avec `SIGNAUX_DU_PRODUIT = False`) :
  c'est la preuve que les anciens rapports viennent bien de l'ancien comportement.

## Ce qui n'est pas vérifié

- Aucune des quatre mesures n'a été relancée : tous les sens ci-dessus sont des raisonnements sur le code et sur les
  anciens chiffres, pas des résultats.
- Le point 2 n'a été exercé qu'avec de faux crans (horloge simulée), pas avec un vrai navigateur.
