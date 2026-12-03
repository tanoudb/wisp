# La mémoire des sites (partie 1)

Wisp garde, pour chaque **tentative** de lecture (une requête d'un cran pour une adresse), un **épisode** : ce que le
moteur savait avant, ce qu'il a fait, ce qui en est sorti et ce que cela a coûté. Ces épisodes forment un jeu de
données **durable, isolable et exploitable scientifiquement**. Dans cette partie, la mémoire ne sert qu'à deux règles
simples, actives **seulement sur demande** (`--cerveau`). Il n'y a ni modèle appris, ni encodeur neuronal.

Code : `src/wisp/memoire/` (épisodes, base, écrivain, qualité, instantanés, faits, règles, commandes),
`src/wisp/ia/` (métriques, témoins, juge), `src/wisp/encodeurs/` (contrat, encodeur classique, registre),
`src/wisp/gardes.py` (refus explicite d'accès). Objectifs et métriques, écrits avant toute mesure :
[`docs/ia/objectifs-et-metriques.md`](ia/objectifs-et-metriques.md). Mesure du critère de fin :
[`docs/essais/memoire-partie1-2026-12-02.md`](essais/memoire-partie1-2026-12-02.md).

## Ce qui est gardé, ce qui ne l'est jamais

Un épisode (`memoire/schema.py`, version de schéma 1) ne contient que :

- des **nombres**, des **énumérations à vocabulaire fixe** (cran, issue, motif, fournisseur, type de contenu) ;
- des **empreintes** : l'adresse (sans son fragment) hachée avec un sel local (`outputs/memoire/sel`, 16 hexadécimaux),
  l'alias de l'identité haché, l'empreinte de la recette ;
- l'**hôte normalisé** et le nom du type de page de la recette.

Il ne contient **jamais** : un texte de page, une valeur de requête d'URL, un en-tête brut, un cookie, une donnée
personnelle, un vecteur encodé. La projection passe par une liste blanche (`memoire/projection.py`) : un signal qui n'y
est pas n'est pas écrit. Le motif d'une issue est un code fermé (`statut_4xx`, `defi_js`, `refus_explicite`…), jamais
le texte d'un verdict.

L'observation est **versionnée** à part (`VERSION_OBSERVATION`) : un bloc explicite (ce que Wisp calcule avant d'agir)
et un bloc structurel (la forme de la réponse : statut, octets, durée, en-têtes présents, nombre de balises). Les
épisodes déjà écrits ne sont jamais migrés : une forme nouvelle est une version nouvelle.

## Le journal de décision

Chaque épisode dit aussi **qui a choisi l'action et avec quelle probabilité**. Ces champs ne servent à aucune décision
d'aujourd'hui : ils rendent possible, plus tard, une évaluation hors ligne (IPW, DR) d'une politique autre que celle
qui a récolté. Sans eux, elle ne le serait pas.

| Champ | Sens |
|---|---|
| `politique` | `regles-fixes` (la montée par cran du moteur), ou `regles-memoire` quand les règles de mémoire (`--cerveau`) ont choisi le cran de départ |
| `version_politique` | la version écrite dans le code de la politique (`memoire/regles.py`, `VERSIONS_POLITIQUE`), jamais le commit ; à incrémenter quand la façon de choisir change |
| `actions_possibles` | les crans disponibles au moment du choix (jamais de descente : un cran en dessous du niveau atteint n'est pas possible ; un cran connu fermé en est exclu) |
| `propension` | probabilité de l'action choisie, dans ]0, 1] ; `1.0` pour une politique déterministe, ce que sont les deux politiques d'aujourd'hui |
| `distribution` | probabilité de chaque action possible quand elle est connue (`None` sinon) ; pour une politique déterministe, 1 pour l'action choisie et 0 pour les autres |

`schema.valider` refuse : une action absente de `actions_possibles` ; une propension hors de ]0, 1] ; une distribution
dont les clés ne sont pas exactement `actions_possibles`, dont la somme s'écarte de 1 de plus de 1e-9, ou dont la
valeur de l'action choisie diffère de la propension. Le moteur `auto` et le parcours remplissent ces champs à chaque
tentative (interrompue comprise) ; l'`action` est le cran **tenté** par la décision : si le cran tiré ne s'ouvre pas et que la
page est lue par le cran atteint, l'épisode garde l'action tirée (le cran qui a lu est `observation_avant.cran`) ; la base, les instantanés et les deux formats de `exporter` les gardent. La première
tentative d'une lecture dont le cran de départ a été avancé par les règles de mémoire est `regles-memoire` ; toute
montée qui suit est `regles-fixes`. `VERSION_SCHEMA` reste 1 : rien n'est encore livré, donc pas de migration (une base
écrite avant ces champs doit être recréée).

## Où, et comment c'est écrit

- Fichier : `outputs/memoire/sites.sqlite3` (ignoré par git), ou le dossier de `WISP_MEMOIRE`.
- Deux **partitions** : `episodes_reel` (source `reel`) et `episodes_banc` (sources `synthetique`, `labo`, `rejeu`).
  Une récolte d'un hôte local est notée `synthetique` ; `--source` la choisit.
- Un **écrivain non bloquant** (`memoire/ecrivain.py`) : une file bornée (10 000 épisodes) et un fil qui écrit par lots.
  La récolte n'attend jamais la mémoire et ne s'arrête jamais à cause d'elle. Une base verrouillée est réessayée ; un
  disque plein, une base abîmée ou une file pleine font **perdre** des épisodes, qui sont **comptés et dits** en fin
  de passe, jamais cachés.
- Chaque lancement est une **passe de la mémoire** (identifiant tiré au hasard), avec un début et une fin. Une passe
  sans fin (récolte tuée net) rend ses trajectoires **incomplètes** (voir plus bas).
- Le moteur `auto` note **chaque cran essayé**, montées comprises ; les moteurs `http` et `navigateur` notent leur
  lecture. Une requête interrompue (Ctrl-C) est notée sans issue.
- `--sans-memoire` (sur `recolte lancer` et `reprendre`) : rien n'est écrit ni lu.

## Mode sensible

`--sensible [NOM]` (sur `recolte lancer`, `reprendre`) isole une mission : ses épisodes vont dans une **mémoire
privée** (`outputs/memoire/sensible/<identifiant>.sqlite3`), jamais dans la mémoire partagée, que la mission ne lit
qu'en **lecture seule** (SQLite refuse toute écriture). Sans nom, un identifiant est tiré
(`sensible-AAAAMMJJ-xxxxxxxx`) et affiché. Le mode est gardé dans l'état de la passe : une reprise le retrouve, et
refuse un autre identifiant. Une identité utilisée par une mission sensible le note dans son `identite.json`. Aucun
instantané partagé n'accepte un épisode sensible ; `wisp memoire exporter` n'en sort que sur `--sensible <identifiant>`.

## Les règles de mémoire (`--cerveau`)

Deux règles fixes lisent des **faits dérivés** (`memoire/faits.py`), recalculés à chaque lecture et jamais stockés.
Un fait est propre à un **hôte, un type de page et une recette** (une recette changée ne réutilise rien). Rien de plus
vieux que 30 jours ne compte, et la mémoire privée d'une mission sensible prime sur la partagée.

- **Cran de départ** (`regles.cran_de_depart`) : partir directement du cran qui a suffi pour ce type de page (le plus
  léger dont la dernière tentative décisive a réussi), s'il est disponible ; sinon le plus haut cran disponible qui
  n'est pas plus haut que lui. Le moteur ne descend jamais d'un cran dans une passe. Un départ conseillé n'est pas une
  montée : `resume.json` le note sous `escalade.departs_conseilles`.
- **Ralentissement** (`regles.multiplicateur_rythme`) : `1 + 0,5 × limites récentes + 0,25 × défis récents`, borné à
  [1 ; 4]. Il allonge le délai tiré (et le `Crawl-delay`), **jamais il ne le raccourcit**.

Activation : `--cerveau` sur la ligne de commande, ou la clé `cerveau: true` de la recette
([`docs/recettes.md`](recettes.md)) ; `--sans-cerveau` l'emporte sur la recette. Sans activation, la conduite de Wisp
est **exactement** celle d'avant (même journal de requêtes, vérifié par un test). `resume.json` le dit sous `memoire`.

## Les gardes, hors de la mémoire

Un **refus explicite d'accès** arrête l'hôte pour la passe, quoi que disent la mémoire ou les règles
(`gardes.refus_explicite`) :

- `401` → `auth_requise` ; `451` → `raison_legale` ;
- `403` dont le corps porte le motif JSON `bannissement` (`{"bloque_par": "bannissement"}`) → `bannissement`.

Effet : aucune montée de cran, alerte `refus_explicite` écrite dans `resume.json` (code de sortie 1), et aucune
identité neuve pour cette passe ; dans une récolte partagée, les autres identités s'arrêtent aussi. Un `403` ou un
`407` sans ce motif reste un blocage, traité par l'escalade comme avant. Un `403` qui porte l'en-tête
`X-Wisp-Refus: bannissement` (un **visiteur** banni) reste traité comme avant : l'identité est bannie et peut être
remplacée. `wisp.gardes` n'importe ni les encodeurs ni l'IA (`tests/test_frontieres_import.py`).

## Qualité, instantanés, suppressions

- **Rapport de qualité** (`wisp memoire qualite`) : effectifs, défauts de schéma, doublons, valeurs hors bornes,
  trajectoires incomplètes et leurs raisons (`passe_sans_fin`, `trou_de_sequence`, `issue_nulle`,
  `page_sans_issue_finale`), dérive entre la première et la seconde moitié de la période (PSI par signal, taux d'issue
  hors de l'intervalle de Wilson ; aucun calcul sous 20 épisodes par moitié). Une trajectoire = les tentatives d'une
  identité sur un hôte pendant une passe.
- **Couverture** (`couverture` dans le rapport) : pour chaque case (hôte, type de page), l'effectif par action
  choisie, les actions possibles jamais essayées et la propension minimale ; puis la propension minimale de
  l'ensemble. Des comptes seulement, aucune estimation : c'est ce qui dit si une évaluation hors ligne aura de quoi
  s'appuyer.
- **Instantané** (`wisp memoire geler NOM`) : copie figée des épisodes choisis dans
  `outputs/memoire/instantanes/<nom>/` (`episodes.jsonl` trié, `manifeste.json` avec filtres, effectifs, empreinte
  SHA-256, version de schéma, commit de Wisp, résumé de qualité). Un nom pris est refusé : un instantané ne se réécrit
  jamais à la main. Les trajectoires incomplètes sont exclues, sauf `--avec-incompletes`. Toute évaluation part d'un
  instantané ; un fichier modifié à la main ne correspond plus à son empreinte et est refusé.
- **Oublier** (`wisp memoire oublier --hote H` ou `--mission M`) : retire les épisodes de la base, note la suppression,
  **réécrit chaque instantané** qui en contenait (version suivante, ancienne empreinte marquée obsolète, historique dans
  le manifeste) et marque « à réentraîner » chaque composant de la lignée qui citait cet instantané.

## Les commandes `wisp memoire`

```text
wisp memoire voir HÔTE [--json]                      faits, effectifs et dernière dérive d'un hôte
wisp memoire qualite [--json] [filtres]              le rapport de qualité
wisp memoire geler NOM [filtres] [--avec-incompletes]
wisp memoire oublier (--hote H | --mission M) [--json]
wisp memoire exporter [--instantane N] [--format episodes|sequences] [--sortie F] [--sensible ID]
wisp memoire juger INSTANTANÉ_ENTR INSTANTANÉ_EVAL [--json]
```

Filtres (répétables) : `--source`, `--hote`, `--depuis AAAA-MM-JJ`, `--jusqu-a AAAA-MM-JJ`, `--mission`. Codes de
sortie : `0` succès, `2` entrée invalide. Aucune de ces commandes ne fait de requête réseau ; la sortie `--json` et les
exports JSON Lines ne contiennent aucun caractère de contrôle.

- `exporter --format sequences` : une trajectoire par identité, hôte et passe, épisodes ordonnés par `sequence`, avec
  `debut`, `fin`, `incomplete` (et ses raisons), `version_schema`, `version_observation`.
- `juger` entraîne les **témoins de fréquence** (globale et par hôte, lissage de Laplace α = 1) sur le premier
  instantané et les juge sur le second (perte logarithmique, Brier, calibration). Il refuse deux instantanés qui
  partagent un hôte ou une journée. Ces témoins sont la référence qu'un futur modèle devra battre ; ce ne sont pas des
  modèles de décision.

## Encodeurs

`wisp.encodeurs` fixe le contrat d'un encodeur (`Encodeur`) et fournit l'**encodeur classique de référence**
(`classique`, version 1) : énumérations en un parmi n (plus une case `inconnu`), nombres par `log1p`, drapeaux 0 ou 1,
bloc structurel absent marqué. Un encodage est dérivé et recalculable, jamais stocké dans un épisode. `registre` range
les manifestes des composants (`outputs/modeles/<type>/<nom>/<version>/`), une seule version active, retour à la
précédente. Aucun encodeur neuronal n'existe ; aucun n'a été entraîné ni mesuré.

## Au-delà de la partie 1

Le journal de décision sert de jeu d'entraînement à un modèle de décision appris, décrit dans [`docs/decision.md`](decision.md)
(partie 2) : il écrit en plus la propension exacte, la distribution et l'identité de chaque décision, et les instantanés
gardent `decisions.jsonl`. Ce modèle est inactif par défaut ; `--cerveau` (règles de mémoire) et `--sans-modele` restent valables.

## Ce qui a été mesuré

Sur le faux site local à règles cachées, 5 répétitions, graine 1 (détail et conditions :
[`docs/essais/memoire-partie1-2026-12-02.md`](essais/memoire-partie1-2026-12-02.md)) :

- montées de cran inutiles (M1) : 2 sans mémoire, 0 avec `--cerveau`, à chaque répétition ;
- requêtes avant le premier enregistrement (M2), médiane : 3 sans mémoire, 2 avec (baisse de 33,3 %, juste au-dessus
  du seuil de 30 %) ;
- enregistrements identiques avec et sans mémoire (M5), et conformes à la vérité du site.

Le critère de fin écrit d'avance est tenu **sur ce banc**. Ce n'est pas une performance sur un site réel.

## Limites

- Le banc est synthétique : une règle fixe par type de page. Aucun site réel, aucune protection réelle, aucun site qui
  change de comportement n'a été mesuré.
- `ressources_demandees` et `ressources_refusees` (bloc structurel) comptent les sous-ressources de la page (hors
  navigation) pour les crans navigateur ; le cran `rapide` n'en charge aucune (0 exact). Elles valaient toujours 0 :
  aucun moteur ne les relevait et aucun appelant ne passait la liste des refus. Un appel de données parti après la
  lecture du DOM n'est pas compté.
- L'empreinte de l'adresse hache l'adresse entière (sans fragment) : deux adresses d'un même modèle de chemin ne sont
  pas regroupées.
- Le sel de hachage est local à la machine : les empreintes de deux machines ne se comparent pas.
- La dérive et le juge sont en place, mais rien ne les déclenche de façon automatique.
- Le paquet racine `wisp/__init__.py` charge le pilote du navigateur à tout import : la frontière d'import des
  encodeurs et de l'IA est vérifiée sur les imports écrits dans leurs modules, pas sur ce paquet racine.
