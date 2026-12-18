# Viagogo — le sélecteur d'un bloc garde un jeton haché (`bway-epUWUS`) : mesurer s'il faut le retirer (18/12/2026, core, carte `t_8696534d`)

Suite de `docs/essais/viagogo-evenement-2026-12-17.md` (carte `t_e35e012c`) et de
`docs/essais/viagogo-bouton-testid-2026-12-18.md` (carte `t_6ef1f078`) : sur la page d'événements de Viagogo
(`https://www.viagogo.fr/Billets-de-concert/Pop-Rock/U2-Billets`, page gardée le 17/12, rejouée hors ligne),
`blocs_pour_champs` rend 9 blocs `li` de classe `bway-epUWUS performerEventGridListItem__listItem`,
`fabrique._selecteur_du_bloc` écrirait `li.bway-epUWUS.performerEventGridListItem__listItem`, et la signature de
`blocs_comme` garde la classe entière (jeton haché compris). **Question** : le sélecteur d'un bloc (et la
signature de `blocs_comme`, `suivre: liens`, la réparation) peut-il se passer des jetons de classe hachés et
laisser la partie parlante (`performerEventGridListItem__listItem`) ?

## Critère écrit avant la mesure

Un jeton de classe (un mot de l'attribut `class`) est **haché** quand :

- (a) il porte un préfixe de générateur CSS-in-JS observé sur les pages gardées (`bway-` de Viagogo, `sc-` de
  styled-components), suivi d'un suffixe court (1 à 8 lettres/chiffres, puis éventuellement `-<chiffre>`) ; ou
- (b) il a la forme `préfixe-suffixe` : préfixe court en minuscules (1 à 8), tiret, suffixe court (4 à 10
  lettres/chiffres) **à majuscules mêlées** (au moins une majuscule et une minuscule : `bway-epUWUS`, `bway-bedJrB`,
  `sc-hKFxyK`).

Ne sont **pas** hachés : `performerEventGridListItem__listItem`, `ensemble_eventGridListItemContent__contentPart`
(`__`, camelCase), `group`, `carte`, `nav-item`, `col-md-6`, `responsive-carousel-next`,
`HeaderNavigationDesktop__Title-sc-1sl4j5` (classe parlante suivie de son hachage styled-components).
**Limite dite** : un jeton haché sans préfixe (`dgPOUG`, `hhjsGM`, `lcCPsN` sur la page d'événements) n'est pas
pris par ce critère ; il n'entre dans aucun sélecteur commun des blocs mesurés ici.

Règle du retrait : les jetons hachés tombent **seulement** quand la partie parlante désigne exactement les mêmes
blocs dans la page (mêmes éléments, ni plus ni moins : `fabrique._memes_blocs`, et pour la signature
`reperage._signature_du_groupe`, le groupe le plus nombreux de même signature parlante doit être ce groupe-ci) ;
sinon ils restent, et toutes les classes hachées restent quand aucune n'est parlante.

## Mesuré hors ligne (pages gardées, aucun réseau)

Sorties hors dépôt (SSD, non gardées) : `ecosysteme-hermes/cache/viagogo-hachage-2026-12-18/` — `mesure.py`,
`avant.json`, `apres.json`. `rehash_classes` réécrit tous les jetons `bway-…`/`sc-…` en jetons neufs de même forme
(comme après un déploiement CSS-in-JS). Champs demandés : `titre, date, prix:nombre, lieu`.

### Page d'événements (194 464 car ; 792 classes distinctes, 612 hachées : 529 `bway-`, 83 `sc-`)

| | avant | après |
|---|---|---|
| blocs (`blocs_pour_champs`) | 9 | 9 |
| signature | `('li', 'bway-epUWUS performerEventGridListItem__listItem')` | **`('li', 'performerEventGridListItem__listItem')`** |
| sélecteur rendu | `li.bway-epUWUS.performerEventGridListItem__listItem` | **`li.performerEventGridListItem__listItem`** |
| jetons du sélecteur | 2 (1 haché) | **1 (0 haché)** |
| éléments désignés dans la page | 9 | 9 |
| blocs du sélecteur (`_blocs_du_selecteur`) | 9 | 9 |
| champs lus | `titre` 100 %, `date` 100 %, `prix` 0 %, `lieu` 0 % | identiques |
| complétude | 50 % | 50 % |
| `blocs_comme` (même page) | 9 | 9 |
| temps (médiane de 3, page relue) | 0,875 s | 0,868 s |

### Page d'événements rehachée (`bway-epUWUS` → `bway-XhWuCk`)

| | avant | après |
|---|---|---|
| ancienne signature sur la page rehachée (`blocs_comme`) | **0** | **9** |
| ancien sélecteur sur la page rehachée | **0** | **9** |
| `_blocs_du_selecteur` sur la page rehachée | **0** | **9** |
| sélecteur rendu sur la page rehachée | `li.bway-XhWuCk.performerEventGridListItem__listItem` | `li.performerEventGridListItem__listItem` |
| signature sur la page rehachée | `('li', 'bway-XhWuCk performerEventGridListItem__listItem')` | `('li', 'performerEventGridListItem__listItem')` |
| champs lus, complétude | `titre` 100 %, `date` 100 %, 50 % | identiques |

### Page d'accueil (297 962 car ; 504 classes distinctes, 384 hachées : 285 `bway-`, 99 `sc-`)

La partie parlante commune aux 40 cartes est `group` seul (leurs 12 autres classes sont hachées). Or `div.group`
désigne **50** blocs dans la page : les 40 cartes + 10 cartes « Suivi » (elles portent `group` sans `h3`). Sans
garde-fou, `titre` tombait de 100 % à 0 % (50 blocs, dont 10 sans titre) et la complétude de 50 % à 25 %. Le
garde-fou garde donc le sélecteur et la signature entiers :

| | avant | après |
|---|---|---|
| blocs (`blocs_pour_champs`) | 40 | 40 |
| signature | `('div', 'bway-jTBMCa … bway-dYRhWt group')` (13 hachés + `group`) | **inchangée** |
| sélecteur rendu | `div.bway-cGFOOL.…bway-kwfaIH.group` (14 jetons, 13 hachés) | **inchangé** |
| éléments désignés dans la page | 40 | 40 |
| champs lus | `titre` `h3` 100 % (0,80), `date` `p.bway-govlJg:nth-of-type(1)` 100 % (0,75), `prix` 0 %, `lieu` 0 % | identiques |
| complétude | 50 % | 50 % |
| `blocs_comme` (même page) | 40 | 40 |
| temps (médiane de 3, page relue) | 0,913 s | 0,900 s |

Contre-épreuve mesurée : `div.group` → 50 blocs, `titre` **0 %** (`Vide`), `date` 100 % → complétude **25 %**.

Sur cette page, la signature garde ses jetons hachés : `blocs_comme` avec l'ancienne signature sur la page
rehachée reste à 0 (limite dite : sans classe parlante propre aux 40 cartes, le rehachage casse encore la
signature de l'accueil). Le sélecteur rehaché garde lui aussi ses 13 jetons hachés.

### `suivre: liens` (M9, page d'accueil : 50 blocs à lien de fiche `blocs_et_lien`)

| | avant | après |
|---|---|---|
| sélecteur | `div.bway-cGFOOL.…bway-kwfaIH.group` | **`div.group`** (il désigne exactement ces 50 blocs) |
| `suivre: liens` | `div.bway-…group a` | **`div.group a`** |
| liens trouvés / adresses | 50 / 50 | 50 / 50 |

Sur la page d'événements, `blocs_et_lien` ne rend aucun lien de fiche (aucun `suivre: liens` à mesurer).

### Réparation (`--reparer`)

- Sur les pages réelles, le sélecteur que la réparation réécrit vient de `blocs_repetes` : celui de la page
  d'événements est `a.bway-jTBMCa` (22 blocs, **que des jetons hachés** → rien de parlant à garder), celui de la
  page d'accueil `div.bway-dMMvtG` (41 blocs, idem) : **inchangés** avant/après.
- Sur la page réelle d'événements, une recette `similaires: li.bway-epUWUS.performerEventGridListItem__listItem`
  sur la page rehachée finit `Irreparable` (« le champ « date », clé de la recette, n'est pas retrouvé ») avant
  **comme** après : la réparation reprend le sélecteur des 22 `a` ordinaires (`a.bway-jTBMCa`), qui ne portent pas
  de `time`. Inchangé (limite dite : la réparation ne reconstruit pas le groupe des 9 cartes).
- Banc à la forme de la page d'événements (9 `li` seuls, `bway-OLDHSH` → `bway-XhWuCk`) :

| | avant | après |
|---|---|---|
| recette neuve (sélecteur du jour) sur la page rehachée | réparée vers `li.bway-XhWuCk.performerEventGridListItem__listItem` | **`SansCasse`** (le sélecteur parlant tient) |
| recette à hachage périmé sur la page rehachée | réparée vers `li.bway-XhWuCk.performerEventGridListItem__listItem` | **`li.performerEventGridListItem__listItem`** |

### Garde-fou Vinted (`data-testid`, carrousel du 16/12/2026)

`div.NoC3Da_new-item-box__container[data-testid^="product-item-id-"]` : inchangé avant/après (6 blocs du
catalogue sur 9 avec le carrousel, `_prefixe_de_testid` = `product-item-id-`). `_RE_CLASSE` inchangé, aucun seuil
changé.

## Changement isolé

- `src/wisp/reperage.py` : `_RE_JETON_HACHE`, `est_un_jeton_hache`, `classes_parlantes` (toutes les classes
  restent quand aucune n'est parlante) ; `_signature_parlante`, `_signature_du_groupe` (la signature ne laisse
  tomber les hachés que si le plus grand groupe de même signature parlante est ce groupe-ci) ;
  `blocs_pour_champs` prend sa signature ; `blocs_comme` compare la signature entière ou sa partie parlante.
- `src/wisp/fabrique.py` : `_selecteur_du_bloc` essaie la partie parlante des classes communes et ne la garde que
  si `_memes_blocs` (le sélecteur réduit désigne exactement `blocs` dans la racine de la page, ni plus ni moins) ;
  `data-testid` inchangé ; `suivre: liens` et la réparation passent par `_selecteur_du_bloc` (pas de changement
  chez eux).
- `docs/recettes.md` § « `similaires` » : la phrase du retrait des jetons hachés et le garde-fou.
- `tests/test_selecteur_hache.py` (10 tests neufs) : critère (hachés, parlants, limites), `classes_parlantes`,
  sélecteur d'événements sans hachage, garde-fou de l'accueil (11 blocs `div.group` pour 8 cartes), classes toutes
  hachées, `data-testid` de Vinted, signature retrouvée après rehachage (9), ancienne signature qui ne trouve plus
  rien, réparation d'un hachage périmé (et recette neuve `SansCasse`). Aucun seuil changé.

## Tests

- `tests/test_selecteur_hache.py` **10 verts** (0,37 s).
- Banc : `test_groupes_candidats.py`, `test_squelettes_et_dates.py`, `test_carrousel_meme_classe.py`,
  `test_reparation.py`, `test_reparation_banc.py`, `test_reparation_fiches_json.py`, `test_cli_reparation.py`,
  `test_fabrique_banc.py`, `test_boucle_banc.py`, `test_reperage.py`, `test_reperage_json.py`, `test_blocs_attendus.py`
  et le fichier neuf : **111 verts** en 24,28 s (`-n 4`, temporaires sur le SSD).
- `ruff check src tests`, `ruff format --check src tests` (496 fichiers), `pyright` : 0 erreur.
- Suite complète `-n 12` (temporaires sur le SSD) : **3 969 passés, 2 échecs** en 15 min 25 —
  `test_documents_decision.py::test_aucun_nom_interdit_dans_les_documents[docs]` (le rapport citait un numéro de
  décision interdit dans `docs/`, retiré) et `test_identite.py::test_meme_identite_meme_cookie_et_meme_stockage`
  (Chrome sous charge) ; les deux **repassés seuls verts** (2 passés en 14,55 s).

## Fichiers

- `src/wisp/reperage.py`, `src/wisp/fabrique.py`, `tests/test_selecteur_hache.py`, `docs/recettes.md`,
  `docs/essais/viagogo-hachage-2026-12-18.md`, `notes/ia/journal.md`.
- Mesures hors dépôt (SSD, non gardées) : `ecosysteme-hermes/cache/viagogo-hachage-2026-12-18/` (`mesure.py`,
  `avant.json`, `apres.json`).
