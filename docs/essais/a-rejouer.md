# Rejouer les essais réels

Les essais réels (les vrais sites de l'audit du 05/12/2026 et la recherche leboncoin) se rejouent d'une commande ; la
correction part ensuite des traces rangées, pas de commandes recopiées à la main.

## Rejouer

```bash
uv run python scripts/rejouer_essais.py --a-blanc          # affiche les commandes, ne lance et n'écrit rien
uv run python scripts/rejouer_essais.py                    # les sept essais
uv run python scripts/rejouer_essais.py laforet ewrc       # seulement ceux-là
```

`--a-blanc` d'abord : il montre, pour chaque essai, la commande exacte (`wisp "<demande>" <adresse> …`) et ce qui est
attendu. Les essais sont dans `scripts/essais_reels.yaml` : nom, demande, adresse, options, et le résultat attendu.
Les six premiers sont ceux du lot du 05/12 (`bienici`, `laforet`, `foncia`, `iad`, `openfoodfacts`, `ewrc`), le septième la
recherche `leboncoin`. Chaque essai est lancé avec `--essai` (la recette et les 5 premières lignes), `--oui` (aucune
question) et `--robots` (robots.txt respecté, comme le dit l'autorisation de la liste). `bienici` ajoute `--navigateur`.

Autres options : `--liste <fichier>` (une autre liste), `--date AAAA-MM-JJ`, `--racine-sortie <dossier>` (défaut : `outputs/`).
Code de sortie : `0` si tous les essais lancés sont tenus, `1` si l'un manque, `2` pour une erreur d'usage (liste invalide,
essai inconnu).

Un essai ne dure pas plus de `delai_s` (600 s par défaut dans la liste) : au-delà il est arrêté et noté « délai dépassé ».
Seules les adresses de la liste sont lues. Chaque essai est une passe, et la liste ne s'élargit pas sans décision.

## Où vont les traces

```text
outputs/essais-<date>/
  bilan.md                  le tableau : une ligne par essai
  <nom>/
    essai.json              le journal de la commande (écrit par wisp : demande, champs, méthodes essayées, arrêt)
    journal.txt             tout ce que la commande a affiché
    execution.json          commande, code, temps, méthode, part de chaque champ rempli, attendu, tenu, ce qui manque
    recette.yaml            la recette écrite (quand elle l'a été)
    essai/passe-001/        les 5 premières lignes (.jsonl, .csv, rapport.md, resume.json)
```

Un second lancement le même jour écrit dans `outputs/essais-<date>-2/` (puis `-3`…) : une récolte n'est jamais reprise par
erreur et les traces d'un lancement ne sont jamais écrasées. `outputs/` est ignoré par git.

## Lire le bilan

```text
| Essai | Attendu | Obtenu | Tenu |
| laforet | code 0 · méthode M4/M5/M6/M9 · titre, prix, ville, lien à 100 % · ≤ 120 s | code 1 · méthode — · … · 8.2 s | non tenu : code 1 au lieu de 0 ; … |
```

- **Attendu** : ce que la liste demande : le code de sortie, la méthode du plan qui convient (`M1` à `M9`, lue dans `essai.json`),
  les champs de la demande qui doivent être remplis dans 100 % des lignes lues, le temps maximal de la commande entière.
- **Obtenu** : ce qui a été mesuré : le code, la méthode retenue, la part de chaque champ attendu (sans ligne lue : 0 %),
  le nombre de lignes, le temps.
- **Tenu** : « tenu » seulement si les quatre le sont ; sinon « non tenu : » suivi de chaque manque (`code 1 au lieu de 0`,
  `champ prix à 60 %`, `méthode M6 hors de M4/M9`, `temps … au-delà de …`).

**Un attendu est un objectif, pas une mesure** : il dit ce qu'un Wisp prêt à servir doit tenir. Un essai « non tenu » n'est
pas une panne du script, c'est ce qu'il reste à corriger. Les méthodes listées sont larges tant que le site n'a pas été
essayé : on les resserre une fois la méthode réelle connue.

## Pour une correction

Partir de `<nom>/execution.json` (le résumé), puis de `<nom>/journal.txt` (le déroulé), puis de `<nom>/essai.json` (méthodes
essayées, avertissements, arrêt). Pour comprendre un arrêt avant la recette, `essai.json` porte la clé `arret` et le détail
de l'essai du plan. Ajouter un essai : une entrée dans `scripts/essais_reels.yaml` (un test lit la liste : `tests/test_rejouer_essais.py`).

## Les pages lues restent dans le lot (`--garder-pages`)

`rejouer_essais.py` lance chaque essai avec `--garder-pages <dossier>/pages` : chaque page que Wisp lit (HTTP, page rendue
par Chrome, robots.txt) est rangée dans `<nom>/pages/` sous le nom `NNN-<étape>-<hôte>.<ext>`, avec un `index.jsonl`
(adresse, statut, moteur, étape, taille, fichier). Les valeurs de paramètres secrets (`token`, `key`, `session`…) sont masquées dans
les adresses ; bornes : 200 pages, 5 Mo par page, 100 Mo en tout (l'index le dit quand une page est ignorée).

Chaque essai a aussi sa mémoire de méthodes dans le lot (`WISP_METHODES=<lot>/methodes`) : un essai ne dépend plus de ce qu'un
essai précédent, ni le banc, a laissé dans `~/.local/state/wisp/methodes/`. `--a-blanc` affiche ce réglage.

## Rejouer hors ligne (`--rejouer-pages`)

```bash
uv run wisp "<demande>" <adresse> --essai --rejouer-pages outputs/essais-2026-12-06/ewrc/pages
```

Les moteurs répondent depuis les fichiers : **aucun accès au réseau**, pas même robots.txt (absent du dossier : 404). Une adresse
absente du dossier n'est pas lue : l'essai s'arrête en disant laquelle manque (`PageAbsente`), avec le code `1` (un arrêt à
l'exécution, pas une erreur d'usage ni un défi : aucune réponse n'a eu lieu). Le rejeu ne rejoue pas les
appels d'API que le navigateur observe (`--navigateur`, relevé de l'API de la page) : seule la page rendue est rejouée.
Sert à corriger un site réel à partir de ses traces, sans y retourner.

## Accepter un lot sur ses valeurs (`scripts/accepter_lot.py`)

```bash
uv run python scripts/accepter_lot.py /chemin/du/lot --attendus scripts/essais_attendus/2026-12-07.yaml          # tous
uv run python scripts/accepter_lot.py /chemin/du/lot --attendus scripts/essais_attendus/2026-12-07.yaml iad ewrc  # ceux-là
```

Chaque essai du lot est rejoué hors ligne (`--rejouer-pages <lot>/<nom>/pages`, sortie et mémoire des méthodes temporaires : rien n'est
écrit dans le lot) et jugé sur ce que la liste attendue dit : `code`, `methode`, `lignes` (la récolte), `liste` (les lignes lues dans la
liste avant l'arrêt, `liste_lue` de `essai.json`), `fiche_demandee` (le rejeu s'arrête en demandant l'une de ces adresses : `PageAbsente`),
`arret_contient`, `enregistrements` (le nombre d'enregistrements de la méthode retenue), `liens_distincts` (aucun lien en double), `identique_au_lot` (ewrc : l'essai rejoué redonne les mêmes valeurs que `essai.json` du lot). Une valeur attendue `null`
veut dire « vide » ; une liste de valeurs : l'une d'elles. Code 0 si tout est tenu.

Les appels d'API que Chrome observe (`--navigateur`) sont gardés avec les pages et rejoués hors ligne (bienici).

### État sur le lot du 07/12 (tour 3)
Sept essais tenus sur sept (`scripts/accepter_lot.py`, réseau coupé). **bienici sort en code 0** : l'essai (M1) lit les liens exacts dans la
page rendue et la recette sait les écrire, avec un **modèle à correspondances** :
`https://www.bienici.com/annonce/vente/bordeaux/{propertyType|table:propertyType}/{roomsQuantity|table:roomsQuantity}/{id}?q=…`,
tables `flat → appartement`, `house → maison`, `1 → 1piece`… ; `adTypeFR` et `city` (constants) sont surveillés. Chaque morceau a une seule
source prouvée sur les 26 annonces ; deux sources candidates = pas de modèle (lien vide, candidats nommés). **Limite** : une valeur jamais
vue (une annonce de 7 pièces, une annonce de Mérignac dans une recherche sur Bordeaux) donne un lien **vide** et une alerte qui nomme le
champ et la valeur ; il faut rejouer l'essai pour l'apprendre. Un modèle raccourci n'est plus prouvé par une coquille : la fiche doit porter
le titre ou le prix de l'annonce. Les attendus comptent aussi les enregistrements (`enregistrements` : laforet 40, iad 30) et refusent les
liens en double (`liens_distincts`). leboncoin : la description n'est que sur la fiche
(vide dans 35 annonces sur 35) ; les fiches sont lues par le même Chrome que la liste, avec une pause de 3 à 8 s entre deux fiches ; un défi sur une fiche se passe comme sur la liste (le passage existant, `--defis oui`, le défaut) et la lecture continue ; une fiche qui reste un défi ou un refus arrête net (code 1, « défi sur la fiche <n> (<fournisseur>) non passé : aucune autre fiche ouverte »), les fiches lues avant gardent leurs valeurs et les autres lignes ce que la liste a donné ; `--defis non` coupe cette lecture. Le lot du 07/12 de 18 h n'a aucune fiche gardée : le rejeu s'arrête proprement (code 1, fiches sans réponse). Le lot composé (`scripts/composer_lot.py` : la liste de 18 h, six fiches de 16 h indexées comme lues par Chrome ; ce n'est pas un lot réel) donne code 0, méthode M4, description comprise. Le rejeu hors ligne n'applique aucune pause (0 s).

### État sur le lot du 07/12 de l'après-midi (tour 4)
```bash
uv run python scripts/accepter_lot.py /chemin/essais-2026-12-07-2 --attendus scripts/essais_attendus/2026-12-07-2.yaml
```
Sept sur sept, et le lot du matin aussi (`2026-12-07.yaml`). Nouvelles vérifications : `aucun_champ_contient` (`{ville: "à vendre"}` : aucune ligne de
l'échantillon) et `{commence_par: "…"}` pour un début de description. **iad** : la ville vient des données structurées de la fiche
(`addressLocality`), plus du bloc « Villes à proximité » ; un champ texte dont l'élément réunit plusieurs liens vers des adresses différentes est
refusé. **openfoodfacts** : la marque, absente de la liste JSON, se lit dans le HTML des fiches (`itemprop="brand"`), la recette la lit pareil.

### État sur le lot du 07/12 de 16 h (tour 5)
```bash
uv run python scripts/accepter_lot.py /chemin/essais-2026-12-07-3 --attendus scripts/essais_attendus/2026-12-07-3.yaml
```
Les trois lots du 07/12 sont tenus sept sur sept (réseau coupé). Nouvelles vérifications : `{contient: "titre"}` (la liste d'une ligne contient
ce nom : `_vide_dans_la_source`) et `rejouer_essais: tenu` (le jugement de `rejouer_essais.py` sur les lignes du rejeu hors ligne).
- **iad : des fiches variées.** L'échantillon d'iad (trois lots d'un même programme d'appartements) n'a pas appris la maison. Une règle de
  données structurées vise maintenant la **famille** schema.org du bien (`fiches_structurees.FAMILLES` : `Accommodation`, `Apartment`, `House`,
  `SingleFamilyResidence`, `Room`, `Suite`… ; `Product` et ses sous-types), écrite en clair dans la recette (`[@type=Accommodation|Apartment|…]`),
  jamais une agence, une organisation, une personne, un site ou un fil d'Ariane (`NON_BIENS`). Le motif d'adresse des fiches est appris sur
  **tous les liens de fiche de la liste** (`liste_fiches.motif_de_la_liste`), pas sur les fiches lues. L'essai choisit une fiche de chaque forme
  d'adresse avant d'en lire deux de la même (`liste_fiches.echantillon_varie`), parmi les pages qu'il peut lire de toute façon
  (`FENETRE_DE_FORMES` = 6) : aucune requête de plus ; le premier lien reste le premier ; une forme rare (moins d'un dixième des liens) ne passe
  pas avant les formes courantes. Un champ lu par la donnée structurée n'affiche plus de repérage HTML, et le garde-fou « liste de liens » juge
  aussi les valeurs trouvées par un **libellé** (« Villes à proximité » + liste de liens n'est plus jamais la ville).
- **bienici : un vide qui vient de la source.** 5 annonces du lot ont `"title": ""` dans l'API. Un champ lu par un chemin JSON dont la clé existe
  avec une valeur vide est marqué `_vide_dans_la_source` (voir `docs/recettes.md`) et compté à part, essai comme récolte. **Règle de
  `rejouer_essais.py`** (décidée par la coordination) : pour `champs_a_100`, un champ vide **avec** cette marque ne fait pas manquer l'essai ;
  le bilan écrit « titre 100% des lignes où la source le donne ; 5 vides dans la source ». Un champ vide **sans** marque reste un échec
  (« champ titre à 96% »). Raison : « 100 % » mesurait le site, pas Wisp (Wisp ne remplit jamais une valeur que la source ne donne pas).

## Codes de sortie de `wisp "<demande>" <adresse>`

| Code | Sens |
|---|---|
| `0` | fait |
| `1` | arrêt : aucune méthode ne donne les champs, méthode non fabriquée, récolte arrêtée, contrôle de qualité `BLOQUÉ` (dont : des lignes lues, aucune gardée ; la cause est dite en une ligne) |
| `2` | refus avant toute page (garde, demande vide ou ambiguë, option) |
| `3` | la page de départ a **répondu** par un **défi ou un refus** (403, DataDome, Cloudflare…) et aucune méthode n'a lu une page qui n'en est pas un (si Chrome l'a passé et a lu des annonces, c'est le code `1` avec la cause du champ manquant) : l'arrêt dit lequel. Wisp ne franchit pas ce défi plus loin : reformuler la demande n'y change rien. Une page **sans réponse** (réseau coupé, délai, nom introuvable, certificat, adresse absente d'un rejeu hors ligne) n'est pas un défi : code `1`, « aucune réponse du site : … » |

`recolte lancer` rend `1` quand le contrôle de qualité est `BLOQUÉ` (jamais un succès silencieux).
