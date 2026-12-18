# Viagogo — page de billets `E-162353257` : ce que le `ld+json` `MusicEvent` et le `<title>` donnent, hors ligne (18/12/2026)

Carte `t_297c6a61` (suite de `t_df119854`, `docs/essais/viagogo-billet-2026-12-18.md`). Tout est mesuré **hors
ligne** sur la page gardée (`ecosysteme-hermes/cache/viagogo-billet-2026-12-18/pages/003-essai-M7-www.viagogo.fr.html`,
244 019 o) : aucun réseau, aucun seuil changé. Sondes hors dépôt :
`ecosysteme-hermes/cache/viagogo-billet-2026-12-18/sonde_ldjson.py`, `sonde_ldjson2.py` (sorties `.txt` à côté).

## 1. Le `ld+json` `MusicEvent` et les lecteurs JSON

La page porte 3 blocs `ld+json` (`MusicEvent`, `WebSite`, `Organization`) ; `json_embarque.lire_bloc(html, "ld+json")`
les réunit en une **liste de 3 objets** (`lire_bloc` fait `blocs.extend(...)`, 3 537 o, `_objets` de
`fiches_structurees` les rend un par un). `MusicEvent` porte : `name` « U2 », `startDate` `2027-02-23T21:00:00`,
`location.name` « Estadio GNP Seguros Mexico City (formerly Foro Sol) », `location.address.addressLocality`
« Mexico City », `offers` = `AggregateOffer` `price` 0.0, `lowPrice` 0.0, `highPrice` 0.0, `description`
(« … le 23/02/2027 »), `url`, `image`, `performer.name` « U2 ».

### `plan.chemin_json` sur l'objet `MusicEvent` seul

| champ | `chemin_json` | valeur | cause dite (`cause_non_lu_json`) |
|---|---|---|---|
| `titre` | **None** | — | aucune clé du concept (« title », « titre », « headline »…) ; indice faible seulement (« name ») |
| `date` | **`startDate`** | `2027-02-23T21:00:00` | (lu : 1 seule clé du concept) |
| `lieu` | **None** | — | aucune clé du concept (« lieu », « venue », « salle »…) |
| `prix` | **None** | — | aucune clé du concept (« price », « prix », « preis »…) |

- `titre` : `name` est dans le `contre` du concept (`lexique.py`), donc écarté — décision `t_aa82dc0c`.
- `lieu` : `location` n'est qu'un « proche » du concept (`_chemin_dans_un_lieu`) ; la sous-clé `name` n'est pas un
  synonyme de `lieu`, rien n'est lu — décision `t_3a50cc96` (`location.name`).
- `prix` : `price` est dans `offers` (imbriqué), et `offers` n'est ni un indice ni un proche du concept ; rien
  n'est lu — décision `t_3a50cc96` (`offers.price`, qui vaut 0.0 ici).
- `ville` (hors demande, mesuré) : `chemin_json(VILLE, MusicEvent)` = **None** (`location.address.addressLocality`
  est à deux niveaux sous `location`), alors que `fiches_structurees` la lit (`location.address.addressLocality`).

### `_meilleure_liste` / `_lignes_json` / `_juger` (M4 sur la page rendue)

`plan._json_de_la_page_rendue` (M7 tente M4 sur le HTML rendu) prend le plus grand bloc JSON :
`profil._bloc_utile` → **`ld+json`** (3 537 o ≥ `TAILLE_JSON_UTILE` 100 ; `etat:ddoptions` 152 o écarté).

| lecture | lignes | `date` | `titre`/`lieu`/`prix` | jugement |
|---|---|---|---|---|
| liste des 3 objets `[MusicEvent, WebSite, Organization]` (`_meilleure_liste` aujourd'hui) | **3** (2 vides) | 33 % | 0 % | **0,083** (`lieu 0 % : champ trop vide`) |
| `[MusicEvent]` seul (`_meilleure_liste([MusicEvent])`) | 1 | 100 % | 0 % | **0,25** |
| HTML M7 (les 10 cartes, `reperage.lignes_de_pages`) | 10 | 0 % | `titre`/`prix` 100 % | **0,50** |

(`_meilleure_liste` reçoit toujours une liste de `lire_bloc` : le dict `MusicEvent` seul, sans liste, lui rend `[]` —
`_listes_de_dicts` ne fouille que des listes d'objets.)

→ **aucun gain du `ld+json` pour M7** : 0,083 (ou 0,25 pour le seul `MusicEvent`) reste sous le HTML 0,50 ; M7
reste retenue avec 50 % (`date` 0 %, `lieu` 0 %, `titre` = section, `prix` 100 %). La cause de `date` : `reperage`
ne trouve aucun élément de date dans les cartes (`Vide` : aucun élément ne ressemble à ce champ) ; pour `lieu`, même
chose ; `titre` = `h3.bway-cjDPbm` (« Section NA 18 », 0,90, 10 valeurs), `prix` = `div.bway-jciJBV` (1,00).

**Manque mesuré (hors décision)** : `lire_bloc("ld+json")` réunit les scripts en une liste, et `_meilleure_liste`
prend cette liste comme une liste d'enregistrements (`[MusicEvent, WebSite, Organization]` → 3 lignes, 2 vides) :
elle ne filtre pas les `NON_BIENS` (`fiches_structurees.NON_BIENS`) ni les types mêlés. En isolant `MusicEvent`,
1 ligne / 25 % (et 4 champs sur 4 = 100 % si `name`→`titre`, `location.name`→`lieu` et `startDate`→`date` étaient
lus ; le prix resterait 0.0 par `offers.price`) — les trois clés sont les décisions ouvertes, pas un changement fait ici.

### `fiches_structurees.chercher` (chemin M9 ; pas appelé par M7)

Mesuré sur la même page (1 page, 1 adresse) :

| | résultat |
|---|---|
| `chercher([html], [titre, date, lieu, prix], [adresse])` | `Structure(bloc 'ld+json', type 'MusicEvent', chemins={'titre': 'name', 'prix': 'offers.price'})` ; `prefere` = **True** |
| `lignes_structurees` | `{'titre': 'U2', 'date': None, 'lieu': None, 'prix': 0.0}` |
| complétude (`qualite._vide(0.0)` = False) | `titre` 100 %, **`prix` 100 % (0.0)**, `date` 0 %, `lieu` 0 % |
| avec `ville` en plus | `chemins` ajoute `ville: location.address.addressLocality` → `'Mexico City'` (100 %) |
| `cause_non_lu_json(DATE, [MusicEvent])` | « la clé « startDate » porte un objet ou une liste, pas une valeur `texte` » (message de repli, qui ne sert pas quand `chemin_json` lit) |

- `date` et `lieu` ne sont **jamais** lus par `fiches_structurees` : `CHEMINS_PRODUIT` n'a ni `date` ni `lieu`
  (`voulus` filtre les champs absents du dictionnaire) — décisions `t_aa82dc0c` (clé de date) et `t_3a50cc96`
  (`location.name`).
- `titre ← name` (« U2 ») et `prix ← offers.price` (0.0, compté rempli) viennent de `CHEMINS_PRODUIT` écrit pour
  les `Product`/annonces : décisions `t_aa82dc0c` et `t_3a50cc96` (sur la page de billets `offers.price` = 0.0).
- Avec la page répétée 3 ou 10 fois : `titre ← name` est rejeté (« « U2 » sur chacune des 3 fiches : un intertitre
  ou un nom de site ») et `prix ← offers.price` reste (le HTML ne le lit pas par `reperer`, `_constante_contre_html`
  ne s'applique pas) → `{'prix': 'offers.price'}`. Sur cette page, ces règles ne changent pas le prix 0.0.

## 2. Le `<title>` de la page de billets

`<title>` = « Billets U2 Estadio GNP Seguros Mexico City (formerly Foro Sol) Mexico City | Tue 23 Feb 2027 - viagogo ».

| `sans_recette.typer` sur | résultat | couverture |
|---|---|---|
| le `<title>` entier | **[]** | 12 / 80 alphanumériques = **0,15** (< `COUVERTURE_TYPE_MIN` 0,60) |
| `Tue 23 Feb 2027` | `date_publication` **2027-02-23** | 12 / 12 = 1,00 |
| `23 Feb 2027` | `date_publication` 2027-02-23 | 1,00 |
| `\| Tue 23 Feb 2027` | `date_publication` 2027-02-23 | 1,00 |
| `Tue 23 Feb 2027 - viagogo` | `date_publication` 2027-02-23 | 12 / 20 = 0,60 (juste au seuil) |
| `Section NA 18` / `viagogo` | [] | — |

- Le typeur **connaît** la date anglaise abrégée (`Tue 23 Feb 2027` → `2027-02-23`) ; il ne lit rien du `<title>`
  entier, la date n'y couvrant que 15 % des caractères.
- **Aucun code ne lit le `<title>` comme source d'un champ** : `reperage._titre_de_page` ne sert qu'au départage
  `accord` (`_SANS_AMBIGUITE_DE_TITRE` = `titre`, `nom` : part des valeurs de 3 caractères ou plus qui se retrouvent
  dans le titre). `accord` mesuré sur cette page : `h3` « Section NA 18 » **0,0**, `h1` « viagogo » **1,0**,
  « U2 » **0,0** (moins de 3 caractères).
  Lire `titre` ou `date` dans le `<title>` (texte composé, séparé par `|` et ` - viagogo`) serait une règle neuve :
  décision d'Ethan (`t_aa82dc0c`).
- **Défaut mesuré et corrigé (un seul changement)** : `_titre_de_page` faisait `racine.iter("title")`, ce qui prend
  aussi chaque `<title>` d'icône SVG de la page : la chaîne rendue finissait par « … - viagogo **eye open eye open** »
  (les icônes du bouton d'aisance). Le `<title>` n'est le titre de la page que sous `<head>` (`t.getparent().tag ==
  "head"`) ; `og:title` reste lu. **Après** : `_titre_de_page` rend « billets u2 … - viagogo » sans les titres d'icônes,
  `_accord_avec_le_titre(["eye open"], …)` = 0,0 (avant 1,0). Aucun seuil changé ; le choix des champs de cette page
  ne change pas (le `h1` « viagogo » reste dans le titre).

## 3. Ce qui manque au code (dit, rien de décidé ici)

1. **`_meilleure_liste` prend la liste réunie des `ld+json` comme une liste d'enregistrements** : 3 lignes pour 1
   événement (2 vides), `8,3 %` au lieu de `25 %` avec `MusicEvent` seul ; ni `NON_BIENS` ni l'égalité de `@type` ne
   sont vérifiés (hors décision ; aucun gain pour M7 sur cette page : 0,25 < 0,50).
2. **`fiches_structurees.CHEMINS_PRODUIT` n'a ni `date` ni `lieu`** (jamais lus sur un `MusicEvent`) et lit
   `titre ← name` et `prix ← offers.price` (0.0 compté rempli) — décisions `t_aa82dc0c`, `t_3a50cc96`.
3. **`plan.chemin_json` n'atteint pas `location.name`** (lieu : `location` proche, sous-clé `name` non reconnue),
   **ni `offers.price`** (`offers` n'est ni indice ni proche), **ni `location.address.addressLocality`** pour `ville`
   (deux niveaux) — `location.name` et `offers.price` : décisions `t_3a50cc96` ; `ville` : mesure ajoutée.
4. **Le `<title>` n'est pas une source de champ** (seulement départage `accord`) : lire la date ou le titre du
   `<title>` serait une règle neuve — décision `t_aa82dc0c`.
5. **Défaut corrigé** : les `<title>` SVG comptés dans le titre de la page (`_titre_de_page`), voir point 2.

## 4. Vérification

- `tests/test_titre_de_page.py` **3 verts** (sur `HEAD` : **3 échouent** — « eye open » dans le titre, accord
  « eye open » 1,0, titre non vide sans `<title>` sous `<head>`).
- Sélection ciblée (9 fichiers, `-n 8`, 19,03 s) : `tests/test_titre_de_page.py tests/test_reperage_fiches.py
  tests/test_reperage.py tests/test_reperage_json.py tests/test_reperage_lourd.py tests/test_reperage_cartes.py
  tests/test_fabrique_banc.py tests/test_fiches_structurees.py tests/test_sans_recette_typer_dates.py` → **94 verts**.
- `uv run ruff check src tests` (All checks passed), `uv run ruff format --check src tests` (500 fichiers), `uv run
  pyright` (0 erreur) : 0 erreur.
- Suite complète `-n 12` (temporaires sur le SSD, 13 min 50) : **3 999 passés, 1 échec de budget de temps sous
  charge** — `tests/test_fiches_par_chrome_cli.py::test_les_fiches_lues_par_chrome_sont_gardees_et_se_rejouent_hors_ligne`
  (les deux passes lisent `_vu_le` à `22:28:54` et `22:28:55` : une seconde d'écart, aucun champ lisible changé) ;
  **vert seul** (53,16 s).

## 5. Fichiers

- `src/wisp/reperage.py` (`_titre_de_page`), `tests/test_titre_de_page.py` (3 tests).
- Hors dépôt : `ecosysteme-hermes/cache/viagogo-billet-2026-12-18/` — `pages/` (page gardée), `sonde_ldjson.py`,
  `sonde_ldjson2.py` et leurs sorties `.txt`.
- Journal `notes/ia/journal.md`, ligne `PROGRESSION.md`. Aucun `git push`. Aucun seuil changé.
