# L'appariement des entités sans clé commune — `wisp.appariement` et `scripts/apparier_sources.py` (19/12/2026, core)

Reste écrit de `docs/conception-multi-source-2026-12-08.md` (§ 4 : « l'appariement d'entités sans clé commune
(adresse, surface…) est un autre chantier ») et de `docs/objectif-wisp-2026-12-09.md` (J3 : « l'appariement des
entités sans clé commune »), après le budget persistant du 19/12 (`t_137ccfab`) et la recette `sources:` en cours
(`t_a677a29d`). Avant : `wisp.sources.recouper_entites` ne rapproche que par une clé commune (`lien`).

## Mesure avant

Sonde `ecosysteme-hermes/cache/appariement-entites-2026-12-19/sonde.py` (hors dépôt, SSD, non gardée ; aucun réseau) :
deux sources JSONL de **200 et 200 logements** publiés par le même jeu, **sans clé commune** (chacune son `ref` :
`a-NNNN` / `b-NNNN`), mêmes champs (`adresse`, `code_postal`, `surface`, `pieces`, `titre`, `prix`), la droite
bruyante (casse, virgule, `av.` pour `avenue`, surface ±1) et 30 logements propres à elle.

`scripts/fusionner_sources.py --source a=… --source b=… --cle lien --sortie …` :

| Mesure | avant (HEAD `4ac76f4`) |
|---|---|
| code de sortie | **2** |
| message | `fusionner_sources.py: error: aucune entité avec la clé 'lien' dans les sources` |
| `fusion.jsonl` | **aucun** |
| paires | **0** |

## Ce qui change (une chose)

- `src/wisp/appariement.py` (neuf, 289 lignes) :
  - `Regle(champ, genre="texte", poids=1.0, tolerance=0.0, obligatoire=False)` — contrôle à la construction
    (champ nommé, genre `texte`/`adresse`/`nombre`, poids > 0 fini, tolérance ≥ 0) ;
  - `Paire(gauche, droite, score, identiques, differents)`, `Doute(gauche, droite, score, raison)`,
    `Appariement(paires, doutes, gauche_sans_paire, droite_sans_paire, compares)` ;
  - `apparier(gauche, droite, regles, *, seuil, avance=0.0, blocage=None) -> Appariement` :
    - similitudes : `texte` (casse, accents, espaces ignorés → 0 ou 1), `adresse` (jetons sans casse, accents ni
      ponctuation → Jaccard), `nombre` (|a − b| ≤ tolérance → 0 ou 1 ; texte numérique `45,5` lu comme un nombre ;
      booléen ou texte non numérique refusé, `AppariementInvalide`, « g ↔ d · surface : nombre attendu, reçu 'NC' ») ;
    - score = moyenne pondérée des similitudes des champs comparables (présents des deux côtés) ; un champ vide
      n'entre ni au numérateur ni au poids ; un champ obligatoire vide écarte la paire (`None` au score) ;
    - appariement un à un, déterministe (score décroissant, puis identifiants) ; une paire n'est retenue que si
      score ≥ `seuil` **et** aucun rival libre (de l'un ou l'autre côté) n'a un score à moins de `avance` du sien ;
      à égalité de score ou d'avance insuffisante → `Doute` dit (« à égalité avec … » / « avance insuffisante sur … »),
      et ses deux entités et ses rivaux restent sans paire ;
    - `blocage` : seules les lignes de même forme du champ sont comparées (un entier et son texte sont le même bloc) ;
      une ligne dont le champ de blocage est vide n'est jamais appariée ; `compares` dit le coût ;
    - `gauche_sans_paire` / `droite_sans_paire` : toutes les entités sans paire (douteuses comprises).
- `scripts/apparier_sources.py` (neuf, 325 lignes) : `--gauche NOM=CHEMIN`, `--droite NOM=CHEMIN` (fichier JSONL ou
  dossier de récolte : `items.jsonl`, puis `passe-*/items.jsonl`), `--regles regles.yaml` (seuil, avance, blocage,
  `regles:` : champ, genre, poids, tolérance, obligatoire ; clé inconnue refusée), `--identifiant` (défaut `lien`),
  `--sortie`, `--echec-sur-doute` ; écrit `appariement.jsonl`, `doutes.jsonl`, `rapport.md` ; code 0, 1 s'il existe
  un doute avec `--echec-sur-doute`, 2 pour un usage faux.
- Docs : `docs/appariement-entites.md` ; `docs/conception-multi-source-2026-12-08.md` § 4 pointe vers lui.
- **Aucun code existant touché**, aucun seuil changé, aucune valeur devinée, aucun réseau dans le module, l'outil, les
  tests ni la sonde.

## Mesure après

Même sonde, même jeu de données, `scripts/apparier_sources.py --identifiant ref` ; règles écrites dans `regles.yaml`
(`adresse` : adresse, poids 2, obligatoire ; `surface` : nombre, poids 1, tolérance 1 ; `pieces` : nombre, poids 0,5 ;
seuil 0,7 ; avance 0,1 ; blocage `code_postal`) ; sortie
`ecosysteme-hermes/cache/appariement-entites-2026-12-19/sortie/apres/sortie/` :

| Mesure | après |
|---|---|
| code de sortie | **0** |
| paires retenues | **170** (toutes justes : `a-NNNN` ↔ `b-NNNN`, 170 / 170) |
| doutes | **0** |
| gauche / droite sans paire | 30 / 30 (les 30 logements propres à la droite et les 30 de même rang à gauche) |
| paires évaluées (blocage `code_postal`) | **6 800** (4 blocs de 40 × 40 + 10 × 40) |
| exemple | `a-0020` ↔ `b-0020`, score 1,000, identiques `adresse, surface, pieces` |
| ligne la plus basse | `a-0016` ↔ `b-0016`, score 0,714 (adresse différente : `Avenue` / `Av.` en majuscules, virgule du code postal) |

Même jeu **sans** `blocage` (`regles-sans-blocage.yaml`, `sortie/sans-blocage/rapport.md`) : **40 000** paires
évaluées (200 × 200), **166** paires retenues et **4 doutes** (`a-0000`, `a-0005`, `a-0010`, `a-0015` : « avance
insuffisante sur `a-0180` »…) — 4 paires justes perdues par des rivaux d'un autre code postal. Le blocage épargne donc
**83 %** des paires évaluées (40 000 → 6 800) et aucune paire juste n'est perdue.

## Tests et vérifications

- `tests/test_appariement.py` (neuf, **25 tests**) : paire identique et ses `identiques` / `differents` ; casse, accents
  et espaces d'un texte ; Jaccard d'adresse (5/6) et seuil 0,9 ; tolérance d'un nombre, texte numérique `45,5`,
  booléen refusé ; score pondéré `5/6` puis `0,625` ; champ vide jamais une concordance et ne pesant pas ; champ
  obligatoire vide qui écarte sans doute ; aucun champ comparable ; sous le seuil sans doute ; égalité de score → un
  doute, jamais un choix au hasard, les trois entités sans paire ; avance 0,5 acceptée / 0,6 → doute nommant `d2` ;
  une entité appariée une fois ; ordre de l'entrée indifférent (résultat égal) ; blocage : 144 → 72, `69001` texte et
  `69001` nombre même bloc, lignes sans bloc jamais appariées ; règle absurde (sept cas), champ comparé deux fois,
  seuil / avance / blocage / règles vides refusés, valeur non numérique refusée avec son lieu dans le message.
- `tests/test_apparier_sources.py` (neuf, **13 tests**) : bout en bout (paires, `doutes.jsonl` vide, `rapport.md` :
  `paires évaluées | 5`, `2` paires, `1` sans paire de chaque côté, deux règles lisibles), doute écrit et
  `--echec-sur-doute` → code 1, dossier de récolte `passe-001/items.jsonl` lu, ligne sans identifiant / identifiant en
  double refusés, source sans `NOM=CHEMIN` ou vide refusée, 7 fichiers de règles mal écrits refusés et dits (genre,
  poids, clé inconnue, seuil absent, `regles:` vide, blocage vide, pas un dictionnaire), règle sans champ et seuil 0.
- **7 mutations rétablies** (une à la fois, fichier remis, SHA-256 identique
  `60434e0a7e30d213469487325d1d88831686bd7f67f1a904efedff99a35b8a67`) : avance ignorée → 1 `failed` ; égalité de
  score ignorée → 1 ; champ obligatoire vide toléré → 1 ; champ vide compté comme concordance → 1 ; blocage ignoré → 1 ;
  entité appariée deux fois → 1 ; ponctuation d'adresse non ignorée → 1.
- Sélection multi-source (appariement, apparier sources, sources, fusionner, multisource, recolter, budget persistant) :
  **104 verts** (0,59 s) ; `ruff check`, `ruff format --check` et `pyright` : 0 erreur.
- Suite complète `-n 12` (temporaires sur le SSD) : **4 100 passés, 0 échec** (17 min 24 ; sortie gardée hors dépôt
  dans la copie, `outputs/suite-complete-appariement.txt`).

## Limites

- Mesure hors ligne sur données synthétiques : aucun site réel ; la sonde et les tests n'ont aucun réseau.
- L'appariement n'entre pas encore dans `scripts/fusionner_sources.py` : `recouper_entites` attend une clé commune,
  qu'il faudrait écrire sur chaque paire appariée (prochaine étape, carte à créer).
- Poids, seuil, avance et blocage sont ceux de l'opérateur ; aucun n'est donné en dur ni appris.
- Jaccard d'adresse : `av.` et `avenue` restent deux jetons différents (aucune table d'abréviations devinée), d'où les
  scores de 0,714 sur ces lignes.
- La ligne de rapport par source demandée au § 7 (`recolter_sources.py`) reste dans la carte en cours `t_a677a29d`.
