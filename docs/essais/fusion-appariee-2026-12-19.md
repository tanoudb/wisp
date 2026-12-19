# La fusion appariée — `scripts/fusionner_sources.py --apparier REGLES.yaml` (19/12/2026, core)

Suite de `t_86d4d390` (`docs/appariement-entites.md`, `docs/essais/appariement-entites-2026-12-19.md`,
`wisp.appariement.apparier`, `scripts/apparier_sources.py`) et reste écrit de `docs/appariement-entites.md` (§ Limites)
et de `docs/conception-multi-source-2026-12-08.md` (§ 4 et § 6). Avant : `scripts/fusionner_sources.py` ne savait
recouper que par une clé commune (`--cle lien`) ; sans clé commune il rendait le code 2.

## Mesure avant

Sonde `ecosysteme-hermes/cache/fusion-appariee-2026-12-19/sonde.py` (hors dépôt, SSD, non gardée ; aucun réseau) :
le même jeu de **200 et 200 logements** que `t_86d4d390`, **sans clé commune** (chacune son `ref` : `a-NNNN` /
`b-NNNN`), mêmes champs (`adresse`, `code_postal`, `surface`, `pieces`, `titre`, `prix`), la droite bruyante (casse,
virgule, `av.` pour `avenue`, surface ±1) et 30 logements propres à elle.

`scripts/fusionner_sources.py --source a=… --source b=… --cle lien --sortie …` (HEAD `e96f3f5`) :

| Mesure | avant |
|---|---|
| code de sortie | **2** |
| message | `fusionner_sources.py: error: aucune entité avec la clé 'lien' dans les sources` |
| `fusion.jsonl` | **aucun** |
| entités | **0** |
| paires retenues | **0** |

## Ce qui change (une chose)

- `src/wisp/appariement.py` : la lecture du YAML de l'opérateur y est déplacée pour être **partagée, jamais recopiée** :
  `Config(regles, seuil, avance=0.0, blocage=None)`, `_nombre_yaml`, `lire_config(chemin)` (clés inconnues, `seuil`
  obligatoire, `regles:` non vide, `blocage` nettoyé, règles refusées et dites : genre, poids, tolérance, obligatoire),
  `GENRES`, `CLES_REGLES`, `CLES_CONFIG` ; `scripts/apparier_sources.py` les importe (même comportement).
- `scripts/fusionner_sources.py` :
  - `--apparier REGLES.yaml` : même YAML que `scripts/apparier_sources.py`, lu par `wisp.appariement.lire_config` ;
    exige **exactement deux sources** (une seule ou plus de deux : `parser.error`, dit) ; sans `--apparier`, rien ne
    change (ni sortie ni code nouveaux) ;
  - `apparier_les_sources(sources, config, cle, prefixe)` : identifiants `<source>:<n>` (position 1 à N), appelle
    `wisp.appariement.apparier` (règles, seuil, avance, blocage de l'opérateur), écrit dans le champ `--cle` une clé
    générée (`--prefixe`, défaut `apparie`, puis le rang sur au moins 4 chiffres : `apparie-0001`…) : **clé commune**
    sur les deux lignes d'une paire retenue, **clé propre** sur chaque ligne sans paire (douteuse comprise) qui reste
    seule (entité à source unique) ; aucune clé devinée, aucun seuil changé ;
  - passe ensuite les lignes à `recouper_entites` / `fusionner` comme aujourd'hui : une divergence de la fusion reste
    dite (`divergences.md`) et ne remplit jamais la valeur ; les entités se gardent en `fusion.jsonl` (`_statuts`,
    `_sources`) ;
  - un doute n'est **jamais apparié** : `doutes.jsonl` (`gauche`, `droite`, `score`, `raison`, écrit seulement avec
    `--apparier`) et `divergences.md` (`## Doutes (jamais appariés)`) le disent ; les lignes sans paire sont comptées
    et dites (`## Lignes sans paire (gardées seules)`, identifiants par source) ; l'en-tête du rapport donne paires,
    doutes, lignes sans paire par côté ;
  - `--echec-sur-doute` : code 1 s'il existe un doute (avec `--apparier` seulement ; seul, il est refusé) ;
  - `--prefixe` vide refusé (`parser.error`) ;
  - un YAML mal écrit, un fichier absent ou une valeur non numérique sont refusés et dits (`parser.error`, le message
    nomme le lieu : `a:1 ↔ b:1 · surface : nombre attendu, reçu 'NC'`).
- Docs : `docs/appariement-entites.md` (§ « Fusion avec appariement », limites),
  `docs/conception-multi-source-2026-12-08.md` (§ 4 et § 6).

## Mesure après

Même sonde, même jeu, `--apparier regles.yaml --prefixe apparie --cle lien` (règles de `t_86d4d390` : `adresse`
adresse poids 2 obligatoire, `surface` nombre poids 1 tolérance 1, `pieces` nombre poids 0,5 ; seuil 0,7 ; avance 0,1 ;
blocage `code_postal`) ; sortie `ecosysteme-hermes/cache/fusion-appariee-2026-12-19/sortie/apres/sortie/` :

| Mesure | avant | après |
|---|---:|---:|
| code de sortie | **2** | **0** |
| paires retenues | 0 | **170** (170 / 170 justes : `ref` de chaque paire `a-NNNN` / `b-NNNN` lu dans `divergences.md`) |
| entités fusionnées | 0 | **230** = 170 paires à deux sources + 60 lignes seules (30 de `a`, 30 de `b`) |
| champs en divergence | 0 | **277** (`ref` 170, `adresse` 50, `surface` 57) sur **170 entités** |
| champs en accord | 0 | **743** |
| champs en unique | 0 | **560** (dont 170 `prix` des paires, 390 des lignes seules) |
| doutes | 0 | **0** (`doutes.jsonl` vide) |
| lignes sans paire | 0 | **30 + 30** |
| clés générées | — | `apparie-0001` … `apparie-0230` (`--prefixe` réglable) |

Clés : les 170 paires retenues ont une clé commune (`apparie-0001` … `apparie-0170`), les 60 lignes sans paire une
clé propre (`apparie-0171` … `apparie-0230`) ; la fusion garde les 230 entités. Une paire appariée peut être dite en
divergence par la fusion (`ref` est le `ref` propre à chaque site ; `adresse` diffère pour « avenue » / « av. ») : la
valeur reste `None`, les deux valeurs sont dites. La sonde relit 170 divergences `ref` et **170 / 170 paires justes**.

Sans `--apparier`, après le changement : même résultat qu'avant (code 2, « aucune entité avec la clé 'lien' dans les
sources », aucun `fusion.jsonl`, 0 entité, 0 paire) — rien ne change.

Mesure du doute (`sonde.py doute` : 2 + 2 lignes, deux lignes de droite identiques, `--echec-sur-doute`) :
code **1**, **1 doute** (`a:1` ↔ `b:1`, score 1,000, « à égalité avec b:2 (score 1.000) : jamais choisi au hasard »),
**0 paire**, **4 entités seules** (toutes en `unique`), doute dit dans `doutes.jsonl` et dans `divergences.md`
(`## Doutes (jamais appariés)`), lignes sans paire comptées et dites (`## Lignes sans paire (gardées seules)`).

## Tests et vérifications

- `tests/test_fusion_appariee.py` (neuf, **13 tests**) : bout en bout (clé commune écrite sur chaque paire, `ref` en
  divergence, `adresse` en divergence sur `avenue` / `av.`, lignes sans paire seules en `unique`, en-tête et sections
  du rapport, `doutes.jsonl` vide) ; `--prefixe` réglable ; doute jamais apparié, dit dans les deux sorties et
  `--echec-sur-doute` code 1 ; sans `--apparier` rien ne change ; une seule source ou trois refusées (y compris par
  `--sources`) ; `--prefixe` vide et `--echec-sur-doute` sans `--apparier` refusés ; YAML mal écrit (4 cas), fichier
  absent et valeur non numérique refusés et dits ; lecture du YAML partagée (`lire_config` est le même objet dans
  `wisp.appariement`, `fusionner_sources.py` et `apparier_sources.py`).
- `tests/test_appariement.py` (**25 → 28**) : `lire_config` lit le YAML et ses défauts (blocage nettoyé, règles),
  refuse un nombre mal typé avec son lieu (`seuil : un nombre attendu`, `poids : un nombre attendu`), refuse un fichier
  absent (`illisible`).
- Sélection (appariement, apparier sources, fusionner, fusion appariée) : **61 verts** (0,26 s à 0,29 s).
- **11 mutations rétablies** (une à la fois, fichier remis, SHA-256 identique `837c9ac5…` pour
  `scripts/fusionner_sources.py` et `0a2bbb43…` pour `src/wisp/appariement.py`) :

| mutation | échecs |
|---|---|
| paire : clé commune non partagée des deux côtés | 2 `failed` |
| ligne sans paire à gauche : clé non écrite | 3 `failed` |
| préfixe ignoré : clé de paire toujours `apparie` | 1 `failed` |
| trois sources acceptées avec `--apparier` | 1 `failed` |
| `--echec-sur-doute` ignoré (code 0) | 1 `failed` |
| `doutes.jsonl` : aucun doute écrit | 1 `failed` |
| `doutes.jsonl` écrit même sans `--apparier` | 2 `failed` |
| `--echec-sur-doute` sans `--apparier` accepté | 1 `failed` |
| `lire_config` : blocage non nettoyé | 1 `failed` |
| `_nombre_yaml` : booléen accepté comme nombre | 1 `failed` |
| `rapport` : section des lignes sans paire absente | 2 `failed` |

- `ruff check src tests scripts/fusionner_sources.py scripts/apparier_sources.py` : 0 erreur ; `ruff format --check`
  idem ; `pyright` : 0 erreur. (Le dossier `scripts/` entier garde 58 erreurs d'avant, hors fichiers touchés.)
- Suite complète `-n 12` (temporaires sur le SSD, 16 min 35) : **4 116 passés, 0 échec** (sortie gardée hors dépôt
  dans `ecosysteme-hermes/cache/fusion-appariee-2026-12-19/suite-complete.txt`).

## Limites

- Mesure hors ligne sur données synthétiques : aucun site réel, aucun réseau ; la sonde et les tests n'ont aucun réseau.
- La clé générée est un rang (`prefixe-NNNN`), pas une valeur lue : `--prefixe` et `--cle` sont les seuls réglages ;
  `recouper_entites` n'est pas modifié.
- Un champ `ref` propre à chaque site diverge dans la fusion (170 entités) : c'est dit, jamais rempli ; l'appariement
  garde `ref` comme un champ comparé.
- Le Jaccard d'adresse laisse `av.` et `avenue` différents : 50 adresses appariées sont dites en divergence par la
  fusion (50 des 277 champs en divergence).
- `--apparier` exige exactement deux sources ; au-delà, la fusion par clé commune reste le chemin d'aujourd'hui.
- Aucun seuil changé, aucune valeur devinée, aucun `git push`.
