# Le carrousel « closet » de Vinted en navigateur : le sélecteur du bloc se distingue par `data-testid`

Carte `core` `t_4207b226` (16/12/2026), suite de `t_83636a74` (rapport
`ecosysteme-hermes/rapports/vinted-liste-reelle-2026-12-16.md`). Cible réelle autorisée par Ethan le 16/12
(« on a full autorisation ») ; `autorisation:` des recettes = accord écrit du propriétaire du 2026-12-10 ; aucun
envoi distant, `donnees/` de Stok non touché.

**La question.** En `moteur: navigateur`, la page de liste de Vinted (`https://www.vinted.fr/catalog?search_text=mini%20pc`)
rendait **141–142 annonces au lieu de 96** : les cartes du catalogue (`?referrer=catalog`) **plus 45–46 cartes** du
carrousel horizontal « closet » de la page rendue (`article.Mwc25q_horizontal-scroll__item.kjT2cW_closet__item`,
`data-testid="closet-item-8752298393"`, un autre vendeur). Les deux sections portent la **même classe**
`div.NoC3Da_new-item-box__container`. Mesuré : deux lectures `http` de la même adresse partagent 78–85 des 96
annonces — c'est la rotation de la liste, pas le moteur. La recette livrée (`vinted-liste.yaml`) avait
`similaires: div.NoC3Da_new-item-box__container` et `suivre: liens: div.NoC3Da_new-item-box__container a`.

## Ce que la mesure a trouvé

### 1. Le DOM de la page

| Page | `div.NoC3Da_new-item-box__container` | dont `data-testid^="product-item-id-"` | dont `data-testid^="item-"` (closet) |
|---|---|---|---|
| servie (`curl_cffi` empreinte, HTTP 200, 3 675 038 o, 0,51 s) | 96 | 96 | 0 (aucun carrousel : écrit par JavaScript) |
| rendue (Chrome, 16/12 14:41, page gardée du parent) | 156 | 96 | 60 (4 carrousels de 15) |

- Les cartes du catalogue : `div.NoC3Da_new-item-box__container` → `div.u-flex-grow u-fill-width` →
  `div.HmDNda_feed-grid__item-content` → `div.HmDNda_feed-grid__item#grid-item` → `div.HmDNda_feed-grid`.
- Les cartes du closet : `div.NoC3Da_new-item-box__container` → `div.u-fill-height#closet-item-…` →
  `article.Mwc25q_horizontal-scroll__item.kjT2cW_closet__item` → … → `div.HmDNda_feed-grid__item--full-row` →
  `div.HmDNda_feed-grid`. **Le carrousel est dans le feed-grid** : `div.HmDNda_feed-grid div.NoC3Da…` en trouve
  156, pas 96.
- La classe `HmDNda_feed-grid__item--one-fifth` (la carte du catalogue, 96 en rendu) **n'existe pas dans le HTML
  servi** : `div.HmDNda_feed-grid__item--one-fifth div.NoC3Da…` en donne **0** en `http`. Écarté.
- Seul le `data-testid` de la carte elle-même distingue les deux sections **dans le HTML servi comme dans le
  rendu** : `div.NoC3Da_new-item-box__container[data-testid^="product-item-id-"]` → **96** dans les deux.

### 2. `similaires` ne regardait pas les attributs du sélecteur

`Analyseur.similaires(selecteur)` est un auto-match par ressemblance : le sélecteur ne donne que **le premier
élément pour modèle** (balise, classes, id, texte 200 caractères, profondeur), puis tous les éléments de même
balise dont le score atteint 0,5 sont pris. Les **attributs** du sélecteur n'étaient pas lus : une carte du closet
garde les mêmes classes (0,35), texte proche (0,25 × 0,52 = 0,13), id vides (0,10) et une profondeur plus grande
(0,15 × 0) → **0,58 ≥ 0,50**. D'où :

| Recette (page réelle, `--pages-max 1`) | `http` | `navigateur` |
|---|---|---|
| `similaires: div.NoC3Da_new-item-box__container` (livrée) | 96 (1,35 s) | **144** (59,57 s) ; parent : 141–142 (37,64–66,72 s) |
| `similaires: div.HmDNda_feed-grid div.NoC3Da…` | 96 (1,25 s) | 156 en DOM gardé (le carrousel est dans le feed-grid) |
| `similaires: div.HmDNda_feed-grid__item--one-fifth div.NoC3Da…` | **0** (1,38 s) | 96 en DOM gardé (mais 0 en `http`) |
| `similaires: …[data-testid^="product-item-id-"]` **avant** correction | 96 (1,39 s) | **138** (53,02 s) — 42 cartes du closet encore prises |
| `similaires: …[data-testid^="product-item-id-"]` **après** correction | **96** (1,68 / 2,27 s) | **96** (61,91 / 57,23 s) |

Après correction, les 96 lignes portent toutes `?referrer=catalog` (0 lien sans referrer, 96 uniques), 0 alerte ;
communes avec la première lecture `http` : 85 (`http`) et 73 (`navigateur`) — la rotation de la liste.

### 3. Où la fabrique choisissait le sélecteur

Sur le DOM gardé (`fabrique` hors ligne, 1,3 s) : `reperage.blocs_repetes` rend **156** blocs
(`('div', 'NoC3Da_new-item-box__container')`, score 994) ; les groupes suivants de `_groupes_notes` : 156 résumés
(858), 322 (755), 312 (702), 100 `div.HmDNda_feed-grid__item` (638), 100 `…__item-content` (638), 100
`div.u-flex-grow u-fill-width` (638), **96** `div.HmDNda_feed-grid__item--one-fifth` (612), 64 articles closet
(384). `liste_fiches.blocs_et_lien` prend le premier groupe où chaque bloc a un lien : les 156, lien `a`/`href`
(confiance 0,75). `fabrique._selecteur_du_bloc(blocs)` n'écrivait que **la balise et les classes communes** —
d'où `similaires: div.NoC3Da_new-item-box__container` : le sélecteur ne disait pas les attributs qui distinguent
les sections, et `similaires` ne les lisait pas.

### 4. Ce que « liste seulement » laisse de côté : les 48 liens de plus

Recette `vinted-liste.yaml` livrée, `--moteur navigateur`, `--pages-max 1` : **144** annonces (59,57 s) — 48 liens
sans `?referrer=catalog` (ids `8752298393`, `8752719585`, `8753433463`…). La question de la carte : ont-ils un
`ld+json` produit ? **Oui.** 4 de ces adresses relues rendues par `api.lire_pages(workers=1)` (12,9 s, 4 onglets) :
HTTP 200, ~1,86 Mo, **un bloc `ld+json` `@type: Product` chacune** (`name`, `offers.price` 5,99 €…) — par exemple
`BTS / Jungkook, Dicon - original Photocard ~ PC` : ce sont d'autres annonces du **closet des vendeurs**, pas les
résultats de « mini pc ». Dans la chaîne `vinted.yaml`, elles deviendraient des fiches valides (titre, prix) hors
sujet. La recette « liste seulement » ne lit que `lien` (aucun `ld+json`), ces 48 lignes ne portent donc que `lien`.

## La décision

1. **`fabrique._selecteur_du_bloc` ajoute le préfixe de `data-testid`** quand les blocs portent un `data-testid`
   numéroté (`_RE_TESTID` : `product-item-id-11233772252` → `product-item-id-`, le plus courant du groupe) :
   `div.NoC3Da_new-item-box__container[data-testid^="product-item-id-"]`. Le même sélecteur sert à `similaires` et
   à `suivre: liens` (`…[data-testid^=…] a`). Nouveau `_blocs_du_selecteur(blocs, selecteur)` : les blocs que le
   sélecteur désigne eux-mêmes ; `_html` (M6/M7) et `_liste_puis_fiches` (M9) le gardent après le sélecteur — les
   repères, les adresses des fiches, le motif `fiche` et le contrôle de fidélité ne voient plus que les 96 cartes du
   catalogue (le motif `fiche` n'a plus les alternatives sans `?referrer=catalog` du closet). `data-testid` sans
   numéro (`review`) : aucun attribut ajouté, comportement d'avant.
2. **`analyseur.similaires` : les attributs du sélecteur sont une condition stricte.** `_attributs_du_selecteur`
   lit les `[…]` du sélecteur (`[data-testid^="product-item-id-"]`), `_porte_les_attributs` vérifie que le candidat
   les porte (balise + attributs, **pas la classe** : les sœurs de même forme sans la classe restent prises par
   `similaires`, son but). Sans attribut dans le sélecteur, rien ne change.
3. **`reparation`** : `_reparer_regle_html` et les liens des fiches comparent les blocs par `_blocs_du_selecteur`
   (le nouveau sélecteur peut désigner moins de blocs que le groupe des blocs répétés), sinon une réparation de
   sélecteur sur une page mêlant deux sections se refuserait à tort.

Alternatives écartées : `div.HmDNda_feed-grid div.NoC3Da…` (le carrousel est dans le feed-grid : 156 en DOM, ne
sépare rien) ; `div.HmDNda_feed-grid__item--one-fifth div.NoC3Da…` (absent du HTML servi : 0 en `http`) ;
changer `similaires` en correspondance CSS stricte (perdrait les sœurs de même forme sans la classe, son but) ;
ne rien faire (141–144 annonces en navigateur, des fiches hors sujet dans la chaîne).

## Fichiers et vérifié

- `src/wisp/fabrique.py` (`_RE_TESTID`, `_prefixe_de_testid`, `_selecteur_du_bloc`, `_blocs_du_selecteur`,
  `_html`, `_liste_puis_fiches`), `src/wisp/analyseur.py` (`_RE_ATTRIBUT`, `_attributs_du_selecteur`,
  `_porte_les_attributs`, `similaires`), `src/wisp/reparation.py` (`_blocs_du_selecteur` dans
  `_reparer_regle_html` et les liens des fiches).
- `tests/test_carrousel_meme_classe.py` (7 tests, faux site local : 6 cartes du catalogue à
  `data-testid="product-item-id-…"` et 4 cartes d'un carrousel à la même classe, `data-testid="item-…"` ;
  `similaires` sans attribut en prend 10, avec attribut 6 ; la classe reste souple ; `_selecteur_du_bloc`,
  `_blocs_du_selecteur`, recette M9 fabriquée = 96 lignes, recette livrée sans attribut = 10 lignes).
- `docs/recettes.md` (« Enregistrements et champs », `similaires`). Rapport : ce fichier.
- Mesures réelles : recettes copiées et sorties sous `ecosysteme-hermes/cache/sonde-vinted-selecteur/` (SSD) ;
  pages gardées : `ecosysteme-hermes/cache/sonde-vinted-reelle/page-navigateur.html` (parent, 14:41).
  `wisp 0.2.1`, moteur de la copie `wt/t_4207b226` (`uv run wisp recolte lancer`).
- Tests Wisp : `test_carrousel_meme_classe.py` 7 verts ; `test_fabrique_*`, `test_reperage*`, `test_reparation*`,
  `test_liste_fiches*`, `test_blocs_attendus`, `test_champ_par_champ`, `test_faux_plein_libelle`,
  `test_famille_de_types`, `test_fiches_structurees` : **163 verts** ; ruff, ruff format et pyright propres.
- Stok (copie `wt/t_4207b226`) : les recettes `core/wisp/recettes/vinted-liste.yaml` et `vinted.yaml` prennent le
  nouveau sélecteur (`similaires` et `suivre` vers les fiches), `core/wisp/tests/test_connecteur.py` **45 → 47**
  (`test_les_recettes_vinted_ne_prennent_pas_le_carrousel_closet` ×2) — **47 verts** —, décision Stok ; fusionné
  dans `hermes-dev` de Stok.
