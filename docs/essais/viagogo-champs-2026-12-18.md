# Viagogo — `ville` lue comme l'adresse (`cityUrl`) et `lieu` à trois clés à égalité : une adresse n'est pas un texte, un lieu lit `venueName` (18/12/2026, core, carte `t_61b566a1`)

Suite de `docs/essais/viagogo-api-2026-12-18.md` (cycle `t_7577166e`, commit `3bcaa37`, fusion dans
`hermes-dev`). La réponse gardée du POST `…/U2-Billets?method=GetPerformerSeoTableRows` (18/12 16:20, 14 021 o,
20 lignes `performerEventTableRows[*]`, hors dépôt :
`/Volumes/ssd 1 to /ecosysteme-hermes/cache/viagogo-api-2026-12-18/reponses/reponse-post-2.json`) est relue
**hors ligne** (aucune requête) par `plan._lignes_json` pour la demande `titre,date,lieu,prix,ville,lien`
(script hors dépôt : `outputs/essais/mesure_viagogo_ville.py`, jamais versionné).

## 0. Protocole écrit avant la mesure

1. **Mesure de départ** : la clé lue par champ, son chemin, sa valeur, et les candidates par concept sur les
   20 clés d'une ligne (`plan._candidats_du_concept`), sans rien changer.
2. **Un changement isolé à la fois** : mesuré avant/après sur la réponse gardée (même script, mêmes 20 lignes),
   puis les tests ciblés (`test_cle_json_*`, `test_nextdata`, `test_plan`, `test_fiches_json`, `test_goat_bandeau`),
   puis la suite complète ; gardé si le gain est mesuré et la suite verte, sinon annulé et la leçon notée.
3. **Ne pas casser** : un champ déjà lu par une autre API ne change pas de clé (Live Nation `venue.name`,
   Eventbrite `primary_venue.name`, GOAT `MAX_BID_AMOUNT`…), aucun seuil ne change après mesure.
4. **Ce qui lit l'ancienne réponse** : `exemples/viagogo-api-post.yaml` nomme ses clés à la main
   (`lieu: formattedVenueLocation`, `salle: venueName`) : la détection automatique ne le change pas.

## 1. Mesure de départ (rien changé)

| champ | clé lue | rempli | valeur |
|---|---|---|---|
| `titre` | aucune | 0/20 (0 %) | `name` (« U2 ») n'est qu'un indice faible du concept `titre` |
| `date` | `formattedDate` | 20/20 (100 %) | « 23/02/2027 » (20 dates distinctes) |
| **`lieu`** | **aucune : 3 clés à égalité** | **0/20 (0 %)** | `venueName`, `venueUrl`, `formattedVenueLocation` (1 jeton `venue` chacune) |
| `prix` | aucune | 0/20 (0 %) | aucune clé de prix dans la réponse |
| **`ville`** | **`cityUrl`** | **20/20 (100 %)** | **`https://…/U2-Billets/mexico-city-city/84283` : une adresse, pas le nom de la ville** |
| `lien` | `url` | 20/20 (100 %) | `https://…/U2-Billets/E-162353257` |

Les 20 lignes : 20 `eventId`, `name` = « U2 » partout, 6 `venueName` distincts (« Estadio GNP Seguros Mexico
City (formerly Foro Sol) », « Stade de France », « Morumbi Stadium », « El Monumental Stadium », « Strawberry
Arena (formerly Friends Arena) », « Estadio Olimpic De Montjuic Lluis Companys »), 6 `formattedVenueLocation`
distincts (« Mexico City, Ciudad de México, Méxique », « Saint-Denis, France », « São Paulo, Brésil »,
« Buenos Aires, Argentine », « Stockholm - Solna, Suède », « Barcelona, Espagne »), 6 `cityUrl` et 6 `venueUrl`
distincts, 20 `formattedDate`, 20 `url`.

**Pourquoi `cityUrl` est lu comme `ville`** : le concept `ville` a `city` dans ses indices ; `cityUrl` donne les
jetons `city` et `url` → une candidate ; sa valeur est un texte (`_du_type` « texte » = `str`), donc retenue.
`_cle_json` ne vérifiait qu'une adresse de page du site pour un champ `lien` (`lien_du_site`), jamais pour un
champ `texte`. `formattedVenueLocation` a `location` en mot proche seulement (`proches` de `lieu`, pas ses
indices) : il n'est donc pas une candidate de `ville` par le nom.

**Pourquoi `lieu` reste vide** : `lieu` a `venue` dans ses indices ; `venueName`, `venueUrl` et
`formattedVenueLocation` portent chacune 1 jeton d'indice → les trois à égalité → `plan._cle_json_brute` rend
`None` (cause : « 3 clés du concept à égalité (« venueName », « venueUrl », « formattedVenueLocation ») :
aucune n'est devinée »). `venueId` est écarté par `contre: id`.

## 2. Changement 1 — une adresse du site n'est jamais la valeur d'un champ `texte`

`src/wisp/plan.py` : `_adresse(valeur)` (une valeur qui commence par `http://`, `https://`, `www.`, `/` ou
`//` — la même liste que `_texte_humain`, qui s'en sert maintenant) ; dans `_candidats_du_concept`, avec les
`exemples`, une clé candidate d'un champ `texte` dont **toutes** les valeurs sont des adresses est laissée de
côté. Le champ `lien` garde sa règle plus fine (`lien_du_site`) ; un nombre, une date ou un autre type ne
changent pas.

| champ | avant | après le changement 1 |
|---|---|---|
| `ville` | 100 %, `cityUrl` (une adresse) | **0/20 (0 %)** : aucune adresse n'est un texte |
| `lieu` | 0 %, 3 clés à égalité | 0 %, **2 clés à égalité** (`venueName`, `formattedVenueLocation` : `venueUrl` retirée) |
| `date`, `lien` | 100 % | 100 % (`formattedDate`, `url`) : inchangés |
| `titre`, `prix` | 0 % | 0 % : inchangés |

- La cause est dite : `ville` → « aucune clé du concept dans le JSON (« ville », « city », « commune »…) :
  rien n'est deviné » ; `lieu` → « 2 clés du concept à égalité (« venueName », « formattedVenueLocation ») :
  aucune n'est devinée ».
- **Gain** : le faux plein de `ville` disparaît (l'adresse de la page de la ville n'est plus écrite comme le
  nom de la ville) ; aucun champ lu ne se perd.
- **Tests ciblés** : `tests/test_cle_json_forme.py`, `test_cle_json_imbrique.py`, `test_cle_json_audit.py`,
  `test_cle_json_marque.py`, `test_nextdata.py`, `test_plan.py`, `test_fiches_json.py`, `test_goat_bandeau.py` :
  **144 verts** (1,07 s).
- **Suite complète** (`-n 12`, temporaires sur le SSD) : **3 971 passés, 7 échecs** — les 7 réussis sont
  marqués `budget` (temps) : sous charge (`load average` 26, d'autres agents), 5 passent seuls ; les 2 autres
  restent plus lents seuls (`test_lire_bloc_d_une_page_hostile_reste_borne_et_le_dit` 0,27 s pour 0,2 s ;
  `test_bloc_structurel_moins_de_2_ms` 3,7 ms pour 2 ms). Aucun ne lit `plan.py` : `json_embarque` n'importe
  pas `plan` (`lire_bloc` n'importe que `microdonnees` à la demande) et `memoire_producteur` n'est pas dans
  `src/wisp`. Même cause que les échecs de temps des cycles précédents.

## 3. Changement 2 — à égalité de jetons, une clé à mot proche n'est pas préférée

**Essai annulé : le départage par une clé `…Name`** (une clé dont le dernier jeton est `name` l'emporte à
égalité, pour un champ `texte`) : mesuré `lieu` 100 % (`venueName`) mais **`tests/test_cle_json_marque.py::test_deux_marques_sans_mot_direct_restent_non_departagees`
tombe** : `brand_name` (jetons `brand`, `name`) l'emportait sur `brand_owner` (`brand_owner` ET `brand_name`
sont à égalité, `marque` n'a aucun mot proche). Annulé : c'est la même leçon que le départage par la clé la
plus courte (`docs/essais/livenation-titre-date-2026-12-17.md` : six tests en échec).

**Changement gardé : un mot proche dans la clé** — dans `_candidats_du_concept`, à égalité de jetons (repli
par jetons seulement, après le filtre des exemples), pour un champ `texte`, une clé qui porte un jeton **proche**
du concept (indice faible) n'est pas préférée à une clé qui n'en porte pas, quand il en reste au moins une :
`formattedVenueLocation` porte `location` (proche de `lieu`) → `venueName` reste seul. Pour `marque`, aucun mot
proche : `brand_owner` et `brand_name` restent à égalité. Une clé qui porte seule un mot proche reste lue
quand elle est la seule candidate (la règle ne s'applique qu'à une égalité).

| champ | avant le changement 2 | après |
|---|---|---|
| `lieu` | 0 %, 2 clés à égalité | **20/20 (100 %), `venueName`** (« Estadio GNP Seguros Mexico City (formerly Foro Sol) ») |
| `ville` | 0 % | 0 % |
| `date`, `lien` | `formattedDate`, `url` | inchangés |

- `venueName` (6 valeurs distinctes : le nom de la salle) est le lieu ; `formattedVenueLocation` (« Barcelona,
  Espagne », « Mexico City, Ciudad de México, Méxique »…) est la ville et le pays mis en forme ; `venueUrl`,
  `cityUrl` sont des adresses. `lien` (`url`) lit la fiche de l'événement.
- **Tests neufs** : `tests/test_cle_json_texte.py` **6 verts** (l'adresse de la ville n'est pas un texte, la
  clé suivante est lue, `lieu` lit `venueName`, deux mots proches restent à égalité, `titre` et `lien`
  inchangés, ligne Viagogo) ; ciblés 9 fichiers **150 verts** (1,37 s).
- **Suite complète** : voir la section 5 (après le dernier changement).

## 4. Ce qui ne change pas, et ce qui reste

- `titre` 0 % (`name` n'est qu'un indice faible : « U2 »), `prix` 0 % (aucune clé) : normaux, rien n'est deviné.
- `ville` reste vide : aucune clé de la ligne ne porte le seul nom de la ville ; `formattedVenueLocation`
  (« Mexico City, Ciudad de México, Méxique ») est la ville, la région et le pays ensemble — en tirer la ville
  serait un découpage deviné, une décision humaine si on le veut un jour.
- `exemples/viagogo-api-post.yaml` (recette écrite à la main, `lieu: formattedVenueLocation`, `salle:
  venueName`) nomme ses clés : la détection automatique ne la change pas.
- Aucun seuil n'a changé ; aucune valeur devinée ; aucune requête réseau.

## 5. Vérification finale (après les deux changements)

- `uv run ruff check src tests`, `uv run ruff format --check src tests`, `uv run pyright` : 0 erreur.
- `tests/test_documents_decision.py` **11 verts**, `tests/test_cle_json_texte.py` **6 verts**.
- Suite complète `-n 12` (temporaires sur le SSD, 15 min 19) : **3 983 passés, 1 échec** —
  `tests/test_api_etapes.py::test_une_etape_lente_est_dite_au_journal_avec_sa_pile`, marqué `budget` (temps),
  **vert seul** (0,29 s) sous charge ; il n'a pas changé de code de ce cycle.
- `tests/test_cle_json_audit.py`, `test_plan.py`, `test_fiches_json.py`, `test_cle_json_marque.py` : verts.
