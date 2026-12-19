# Appariement des entités sans clé commune (19/12/2026)

`wisp.sources.recouper_entites` rapproche des valeurs quand les sources désignent la même entité par la même clé
(`lien`). Deux sites qui publient le même bien (logement, annonce…) ne partagent pas toujours une clé : chacun a son
`lien`, son `ref`, jamais le même. `wisp.appariement` apparie alors les lignes par **ce qu'elles disent d'elles-mêmes**
— adresse, surface, nombre de pièces… — avec des règles écrites par l'opérateur, et il ne devine jamais.

## Règles

- L'opérateur déclare chaque champ comparé (`Regle`) : son genre (`texte`, `adresse`, `nombre`), son poids, sa
  tolérance (pour `nombre`), s'il est obligatoire. Le seuil et l'avance sont aussi les siens : aucun chiffre n'est
  donné ici comme « sûr ».
- Similitude d'un champ (0 à 1) :
  - `texte` : 1 si les deux textes sont les mêmes (casse, accents, espaces ignorés), sinon 0 ;
  - `adresse` : jetons de l'adresse (casse, accents, ponctuation ignorés), Jaccard `|A∩B| / |A∪B|` ;
  - `nombre` : 1 si `|a − b| ≤ tolerance`, sinon 0 ; un texte numérique (`45`, `45,5`) se lit comme un nombre.
    Un booléen ou un texte non numérique est refusé (`AppariementInvalide`, le message dit où).
- Le score d'une paire est la moyenne pondérée des similitudes des champs **comparables** (présents des deux côtés).
- Un champ vide (absent, `None`, texte vide) n'est jamais une concordance : il n'entre ni au numérateur ni au poids.
  Un champ obligatoire vide d'un côté écarte la paire ; sans aucun champ comparable, la paire est écartée.
- Une paire n'est retenue que si :
  1. son score atteint `seuil` (`0 < seuil ≤ 1`) ;
  2. elle est le meilleur choix des **deux** côtés à la fois ;
  3. aucun rival (entité encore libre de l'un ou l'autre côté) n'a un score à moins de `avance` du sien.

  Une avance juste égale à `avance` suffit (avec `avance = 0`, une avance nulle suffit mais une égalité de score
  bloque toujours).
- À égalité de score, rien n'est choisi au hasard : c'est un `Doute`, dit avec sa raison (`à égalité avec …` ou
  `avance insuffisante sur …`). Ses deux entités et ses rivaux restent sans paire : ils ne sont jamais appariés plus
  bas par défaut.
- Une entité n'est appariée qu'une fois ; l'ordre est déterministe (score décroissant, puis identifiants).
- `blocage` : un champ pour borner les comparaisons (seules les lignes de même forme du champ sont comparées ; un
  entier et son texte sont le même bloc). Une ligne dont le champ de blocage est vide n'est jamais appariée.
  `Appariement.compares` dit le coût (nombre de paires évaluées).

## API

```python
from wisp.appariement import Regle, apparier

regles = [
    Regle("adresse", "adresse", poids=2.0, obligatoire=True),
    Regle("surface", "nombre", poids=1.0, tolerance=1.0),
    Regle("ville", "texte", poids=0.5),
]
resultat = apparier(gauche, droite, regles, seuil=0.75, avance=0.1, blocage="code_postal")
```

`gauche` et `droite` sont des `Mapping[identifiant, ligne]` (la ligne est un `Mapping` champ → valeur) :
`apparier({"a-1": {"adresse": ..., "surface": ...}}, {"b-1": {...}}, regles, seuil=0.75)`.

| Objet | Champs |
|---|---|
| `Regle` | `champ`, `genre` (`texte` / `adresse` / `nombre`), `poids` (> 0), `tolerance` (≥ 0), `obligatoire` |
| `Paire` | `gauche`, `droite`, `score`, `identiques` (champs à similitude 1), `differents` (les autres champs comparés) |
| `Doute` | `gauche`, `droite`, `score`, `raison` |
| `Appariement` | `paires`, `doutes`, `gauche_sans_paire`, `droite_sans_paire`, `compares` |

Aucun réseau : le module reçoit des lignes déjà lues. Un champ comparé deux fois, un seuil hors de `]0 ; 1]`, une
avance négative ou un `blocage` vide sont refusés (`AppariementInvalide`).

## Outil : `scripts/apparier_sources.py`

```
uv run python scripts/apparier_sources.py --gauche site-a=sortie/a/items.jsonl \
    --droite site-b=sortie/b/items.jsonl --regles appariement.yaml --identifiant ref \
    --sortie outputs/appariement
```

Chaque source est un fichier JSONL ou un dossier de récolte (`items.jsonl`, puis `passe-*/items.jsonl`), comme
`scripts/fusionner_sources.py`. La ligne d'identifiant (`--identifiant`, défaut `lien`) nomme l'entité ; une ligne
sans identifiant ou un identifiant en double est refusée (`SourceIllisible`).

Le fichier `--regles` (YAML) dit tout ce que l'opérateur décide ; une clé inconnue est refusée. Sa lecture est
partagée avec `scripts/fusionner_sources.py --apparier` : `wisp.appariement.lire_config` (même format, jamais recopié) :

```yaml
seuil: 0.7               # dans ]0 ; 1]
avance: 0.1               # un appariement doit battre tout rival de ce score
blocage: code_postal      # facultatif : seules les lignes de même bloc sont comparées
regles:
  - champ: adresse
    genre: adresse
    poids: 2.0
    obligatoire: true
  - champ: surface
    genre: nombre
    poids: 1.0
    tolerance: 1.0
```

Sorties : `appariement.jsonl` (paires retenues : `gauche`, `droite`, `score`, `identiques`, `differents`),
`doutes.jsonl` (`gauche`, `droite`, `score`, `raison`) et `rapport.md` (règles, seuil, avance, chiffres, paires,
doutes). Code de sortie : 0, 1 avec `--echec-sur-doute` s'il y a un doute, 2 pour un usage faux.

## Fusion avec appariement : `scripts/fusionner_sources.py --apparier REGLES.yaml`

```
uv run python scripts/fusionner_sources.py --source a=outputs/a/items.jsonl \
    --source b=outputs/b/items.jsonl --apparier appariement.yaml --prefixe apparie \
    --sortie outputs/fusion
```

`scripts/fusionner_sources.py` lit des sources sans clé commune (fichier JSONL ou dossier de récolte, comme
aujourd'hui), exige exactement deux sources (`--apparier` refuse la une ou plus de deux, `parser.error`) et lit le
**même** YAML que `scripts/apparier_sources.py` (seuil, avance, blocage, `regles:`) par la même lecture partagée
`wisp.appariement.lire_config` (jamais recopiée). Les lignes de la 1re source sont appariées à celles de la 2e par
`wisp.appariement.apparier`, avec les identifiants `<source>:<n>` (position 1 à N dans la source) :

- chaque paire retenue reçoit une **clé commune générée** (`--prefixe`, défaut `apparie`, puis le rang :
  `apparie-0001`…) écrite dans le champ `--cle` (défaut `lien`) des deux lignes ; jamais une clé devinée ;
- chaque ligne sans paire (douteuse comprise) reçoit sa **propre clé** générée et reste seule : elle devient une
  entité à source unique dans la fusion ;
- toutes les lignes passent ensuite à `recouper_entites` / `fusionner` comme aujourd'hui ; une divergence de la
  fusion reste dite, avec les valeurs de chaque source, et ne remplit jamais la valeur ;
- un doute n'est **jamais** apparié : il est dit dans `divergences.md` (`## Doutes (jamais appariés)`) et dans
  `doutes.jsonl` (`gauche`, `droite`, `score`, `raison`) ; les lignes sans paire sont comptées et dites
  (`## Lignes sans paire (gardées seules)`) ;
- `--echec-sur-doute` donne le code 1 s'il existe un doute (avec `--apparier` seulement) ;
- sans `--apparier`, rien ne change : pas de `doutes.jsonl`, mêmes sorties et mêmes codes.

Les clés générées sont un rang, pas une valeur lue : `--prefixe` et `--cle` sont les seuls réglages. `Config`,
`lire_config` et `Regle` vivent dans `wisp.appariement` ; les deux outils les importent, aucun ne recopie la lecture du
YAML.

## Limites

- Le module ne lit ni n'écrit aucune récolte lui-même : les outils lisent des JSONL déjà récoltés (aucun réseau).
- `recouper_entites` reste celui de la clé commune : `--apparier` lui écrit une clé sur chaque ligne avant de l'appeler ;
  il ne change pas ses règles ni ses statuts (accord, majorité, unique, divergence), et aucune clé n'est devinée.
- Pas de champ de blocage calculé ni de score appris : poids, seuil, avance et blocage restent ceux que
  l'opérateur déclare.
- La comparaison d'adresse est un Jaccard de jetons : « av. » et « avenue » restent deux jetons différents (aucune
  table d'abréviations devinée) ; une paire appariée peut donc être retenue par l'appariement puis dite en divergence
  par la fusion si ses textes ne sont pas les mêmes à la casse et aux espaces près (mesuré : 50 adresses).
- Mesuré hors ligne sur des données synthétiques (`docs/essais/fusion-appariee-2026-12-19.md`), aucun site réel.
