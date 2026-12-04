# La décision apprise (partie 2)

Wisp peut choisir son **cran de départ** (`rapide`, `navigateur`, `navigateur-identite`), son **rythme** et le **retrait** d'une
identité avec un petit modèle appris sur la mémoire des sites (`docs/memoire.md`). Ce modèle est un **bandit contextuel** :
une tête logistique par cran pour la décision de cran, des têtes linéaires pour le rythme et le retrait. Il est **inactif
tant qu'on ne l'active pas** ; sans modèle actif, ou sur la moindre erreur, le moteur garde ses règles fixes.

Objectifs et seuils (écrits avant toute mesure, jamais modifiés après) : `docs/ia/objectifs-et-metriques-v2.md`. Résultats chiffrés :
`docs/essais/decision-partie2-2026-12-03.md`. Plan : `docs/superpowers/plans/2026-12-03-decision-partie-2.md`.

## Ce que le modèle décide, et ce qu'il ne décide jamais

- **Points de décision** : `cran` (départ d'un type de page), `rythme` (multiplicateur du délai, jamais en dessous de 1),
  `retrait` (retirer ou garder une identité). La montée vers un cran supérieur après un échec reste une règle fixe.
- **Jamais** : l'accès à un site refusé. Les gardes (`src/wisp/gardes.py` : refus explicite 401, 451, bannissement ; périmètre ;
  robots.txt) s'exécutent **avant** et **hors** du modèle, et le paquet `wisp.gardes` n'importe pas `wisp.ia`. Le modèle ne peut
  que proposer une action parmi celles que les règles permettent ; une action jamais vue assez (moins de 30 exemples) n'est
  jamais proposée.
- Le calcul de la décision est en Python pur (99ᵉ centile d'environ 1 ms, seuil 5 ms) ; NumPy ne sert qu'à l'entraînement
  (extra `ia`). Un modèle trop lent est coupé pour la passe (budget de 5 ms, trois dépassements de suite).

## Les générations, une par réglage

`uv run wisp recolte lancer <recette> --generation <nom>` règle d'un coup moteur, mémoire, règles de mémoire, modèle et
exploration. Rien n'est ignoré : donner `--generation` **et** l'une de ces options est un refus (code 2). La colonne
« options » est l'équivalent à écrire à la main ; `wisp.generations.GENERATIONS` est la source, un test vérifie ce tableau.

| Réglage | Options équivalentes | Ce que c'est |
|---|---|---|
| `--generation http` | `--moteur http --sans-memoire --sans-modele` | Wisp HTTP |
| `--generation navigateur` | `--moteur navigateur --sans-memoire --sans-modele` | Wisp navigateur |
| `--generation auto-regles` | `--moteur auto --sans-memoire --sans-modele` | Auto, règles fixes |
| `--generation auto-memoire` | `--moteur auto --cerveau --sans-modele` | Auto, règles de mémoire |
| `--generation auto-bandit` | `--moteur auto --cerveau` | Auto, règles de mémoire + modèle actif (refusé sans modèle actif) |
| `--generation hasard` | `--moteur auto --sans-cerveau --sans-modele --exploration 1` | tirage uniforme sur les crans permis |

L'**oracle** n'est pas un réglage : il connaît la vérité du simulateur, il n'existe que dans `wisp.ia`. Le **hasard** est
l'exploration à 1 (propension 1/n, journalisée) : refusé hors hôtes d'expérience comme toute exploration, et `--exploration 1`
seul reste refusé (borne 0,3) ; seul `--generation hasard` ouvre cette valeur. Les points cran et rythme sont tirés
au hasard ; le retrait n'existe qu'en récolte partagée, où l'exploration est refusée.

## L'exploration

Sur demande (`--exploration 0,15` sur `wisp recolte lancer`) et **seulement sur les hôtes autorisés** (jamais sur un hôte public),
le moteur tire son action dans une distribution (échantillonnage de Thompson sur les poids). La **propension** écrite dans le
journal est exacte : l'action est tirée dans la distribution journalisée. Sans exploration, la décision est déterministe
(propension 1,0). C'est cette propension qui rend l'évaluation hors ligne possible (estimateurs IPW, SNIPW, doublement
robuste, avec contrôle du support : une politique qui choisit une action sans propension est refusée, `SupportInsuffisant`).

## Le cycle d'un modèle (`wisp modele`)

```bash
uv run wisp memoire geler entrainement --source synthetique        # un instantané d'entraînement (partie 1)
uv run wisp modele entrainer --instantane entrainement [--nom decision-bandit] [--graine 1]
uv run wisp modele evaluer decision-bandit <version> --instantane-eval evaluation [--graines 1-5]
uv run wisp modele activer decision-bandit <version>
uv run wisp modele lister [--json]
uv run wisp modele revenir                                          # reprend la version précédente
```

- `entrainer` écrit un **candidat** (`outputs/modeles/modele/<nom>/<version>/`, dossier changé par `WISP_MODELES`) : poids en
  JSON (jamais de pickle), empreinte SHA-256 qui inclut la graine, manifeste avec l'empreinte de l'instantané. Même instantané et
  même graine donnent les mêmes poids (C9).
- `evaluer` rejoue le candidat sur un instantané d'**autres hôtes** (refusé si un hôte a servi à l'entraînement), calcule C1, C2,
  C3, C4, C5, C6, C7 et C9, écrit `rapport.json` et affiche le verdict (`passe` ou `echoue`). C2 : taux de pages récoltées
  au moins égal à celui des règles fixes **et** différence des médianes de requêtes par page dont l'IC95 (blocs = hôtes) est
  entièrement négatif. Le C8 se lit dans la suite de tests. Si une version est déjà active, elle est **mesurée à neuf** dans
  les mêmes conditions (mêmes hôtes, jours, graines) et le rapport garde laquelle (`comparee_a`).
- `activer` **recalcule** le verdict depuis les mesures du rapport : un ancien rapport « passe » écrit avant un critère
  (C2 par exemple) ne s'active pas, même sans version active.
- `activer` **refuse** un candidat sans rapport `passe` pour les **mêmes poids**, avec une évaluation disjointe de
  l'entraînement, moins bon que la version active (« égale ou bat » sur C1, C3 et C2 : taux et requêtes par page), dont le rapport a été fait **contre une
  autre version active** que l'actuelle (verdict périmé : à réévaluer), ou **entraîné sur des données oubliées** depuis
  (`memoire oublier` marque la lignée `a_reentrainer`; le chargeur écarte aussi un tel modèle). `revenir` rétablit la
  version précédente ; une version retirée ne sert plus.
- `lister` montre chaque version (actif, candidat, retiré) et son verdict. Codes de sortie : 0, ou 2 si l'action est refusée.
- Au lancement (`recolte lancer`, `reprendre`), le moteur charge le modèle actif : `--sans-modele` force les règles fixes.
  Chaque décision du modèle écrit une ligne du journal (point, action, actions possibles, propension, distribution, version
  de la politique, identité, passe), jamais de contenu de page.
- `--sans-modele` et `--exploration` sont **gardés dans l'état de la passe** : `reprendre` les rétablit (une passe lancée sans
  modèle ne reprend jamais avec le modèle actif ; une exploration reprise reste limitée aux hôtes d'expérience) et la récolte
  partagée (`--identites`) transmet `--sans-modele` à chaque visite.
- Un cran que la sonde dit fermé (navigateur absent) est **exclu avant le tirage** : la propension journalisée est celle de la
  politique réellement appliquée ; `actions_possibles` du journal est cette liste effective, pas la liste complète des crans.
  **L'action journalisée est « tenter tel cran ».** Une panne que seule l'ouverture révèle (identité refusée) ne refait pas
  le tirage et ne l'efface pas : la page est lue par le cran atteint, et l'épisode garde l'action tirée, sa propension, sa
  distribution et sa politique (l'échec d'ouverture fait partie de l'issue de cette action) ; le cran qui a lu est dans
  l'observation d'avant action (`cran`) et c'est lui que les faits retiennent. Le cran est exclu des tirages suivants. Les
  estimateurs hors politique n'ont donc aucun cas particulier et restent sans biais (test à valeur vraie connue, avec et
  sans pannes d'ouverture).
- Le rythme **réel** n'est pas appris : son résultat reste censuré tant que le délai ajouté n'est pas journalisé (seul le
  simulateur, de délai fixé, le calcule). Le rattachement des résultats ne regarde que les épisodes d'avant la coupure.
- Une identité sensible n'écrit rien dans la mémoire partagée ; l'identifiant de passe du retrait est opaque.
- Le retrait appris s'applique **entre deux visites** d'une identité (récolte partagée) : contexte = pages lues de l'identité,
  garde `retrait_final` (le modèle ne fait qu'avancer le retrait), décision journalisée ; jamais en mission sensible. À
  l'entraînement, les résultats des décisions réelles se rattachent aux épisodes qui suivent ; les `garder` réels restent
  censurés tant qu'aucune visite suivante n'est rattachée (un retrait appris sur la seule modalité `retirer` ne décide pas :
  il rend la main aux règles).

## Les mesures et comment les rejouer

| Quoi | Commande | Durée |
|---|---|---|
| Mesure hors ligne, lot de validation (réglages) | `uv run python scripts/mesure_decision_hors_ligne.py --lot validation` | environ 1 min |
| Mesure hors ligne, lot final (**une seule lecture**) | `uv run python scripts/mesure_decision_hors_ligne.py --lot final` | environ 1 min |
| Mesure hors ligne, lot final neuf après la revue de code (hôtes 105 à 134, graines 201 à 205, **une seule lecture**) | `uv run python scripts/mesure_decision_hors_ligne.py --lot final2` | quelques minutes |
| Vrai moteur, vrai Chrome, faux site à hôtes simulés | `uv run python scripts/mesure_decision.py --repetitions 5 --graine 1 --par-lancement 3`, puis `--dossier <dossier affiché>` jusqu'à la fin | environ 10 min |
| Synthèse (critères, estimateurs, couverture, limites) | `uv run python scripts/mesure_decision_synthese.py --tests "<N> passés, 0 échoués" --chrome <dossier>/resultats.json` | environ 1 min |

Protocole : entraînement sur les hôtes 0 à 59 (jours 0 à 2), validation sur 60 à 74 (graines 1 à 5), essai final sur 75 à 104
(graines 101 à 105). Le lot final refuse une seconde lecture (`--refaire` pour le dire explicitement) : le registre
versionné `docs/essais/lots-lus.json` reconnaît le lot par son nom et par ses hôtes et graines, quels que soient le jour et
le dossier de sortie. Chaque script écrit
sa section du rapport, jamais retouchée à la main. Aucun réseau hors 127.0.0.1 et `*.localhost`.

## Limites

Banc synthétique (fournisseur relié à la famille d'hôtes par construction), aucun site réel exploré, points `rythme` et `retrait`
appris sur le seul banc, écarts de valeur séquentielle très petits entre le bandit et le hasard. Détail et chiffres dans le
rapport.
