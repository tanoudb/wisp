# Viagogo — `plan.py` sur le `ld+json` à plusieurs objets et la ville à deux niveaux (18/12/2026)

Carte `t_41aa9c80`, suite de `t_297c6a61` (`docs/essais/viagogo-billet-ldjson-title-2026-12-18.md`).
Tout est mesuré **hors ligne** sur la page gardée
`https://www.viagogo.fr/Billets-de-concert/Pop-Rock/U2-Billets/E-162353257`
(`ecosysteme-hermes/cache/viagogo-billet-2026-12-18/pages/003-essai-M7-www.viagogo.fr.html`, aucun réseau) :
la sonde `sonde.py` (avant : `avant.txt`, après : `apres.txt`) lit `json_embarque.lire_bloc(html, "ld+json")`
(3 scripts en une liste de 3 objets, 3 283 o JSON resérialisés), `_meilleure_liste`, `_lignes_json`, `_juger`,
`chemin_json`, `_chemin_dans_un_lieu` et `fiches_structurees.chercher` ; la sonde `sonde_essai.py` joue M4 seule
avec un accès local qui rend la page gardée (aucun accès réseau). Aucun seuil changé, aucune valeur devinée.

## (a) `_meilleure_liste` : les `NON_BIENS` écartés, un seul `@type` par liste

`json_embarque.lire_bloc(html, "ld+json")` réunit les trois scripts en
`[MusicEvent, WebSite, Organization]` (avant : `_meilleure_liste` prenait cette liste comme trois enregistrements).

| `_meilleure_liste(lecture.valeur, [titre, date, lieu, prix])` | avant | après |
|---|---|---|
| éléments retenus | 3 : `MusicEvent`, `WebSite`, `Organization` | **1 : `MusicEvent`** |
| lignes (`_lignes_json`) | 3 (2 vides) | **1** |
| `date` | 33 % | **100 %** |
| `titre` / `lieu` / `prix` | 0 % / 0 % / 0 % | 0 % / 0 % / 0 % |
| jugement (`_juger`) | **0,083** (« lieu 0% : champ trop vide ») | **0,25** (même motif) |
| `[MusicEvent]` seul | 1 ligne, `date` 100 %, 0,25 | 0,25 (inchangé) |
| HTML M7 (`t_297c6a61`) | 0,50 (10 cartes) | 0,50 (inchangé) |

→ le `ld+json` ne change rien au choix : **M7 reste retenue à 0,50** contre M4 à 0,25 ; le défaut mesuré
(3 lignes pour 1 événement) est corrigé : `_meilleure_liste` rend maintenant la même liste que `[MusicEvent]` seul.

Règle écrite (`plan._liste_du_meme_type`, appelée par `_meilleure_liste`) : une liste dont les éléments portent un
`@type` ne garde que ceux qui sont du **même type** (sans casse, sans le début d'adresse `https://schema.org/`), après
avoir écarté les `fiches_structurees.NON_BIENS` (`WebSite`, `Organization`, `ListItem`…). Sans `@type` dans la liste,
elle est rendue telle quelle (`__NEXT_DATA__`, GOAT `CtaBannerSection`) ; une liste qui mêle plusieurs types après
l'écartement, ou qui n'a que des objets écartés, n'est pas une liste d'enregistrements : vide.

- **Non-régression mesurée** (sonde) : Eventbrite `buckets[*].events` (3 événements) → `['a1', 'a2', 'b1']` ;
  `next_data` sans `@type` (4 annonces) → 4 ; `tests/test_cle_json_imbrique.py` (sections et pied de page leurre),
  `tests/test_nextdata*.py`, `tests/test_fabrique_banc.py` (M4 `ld+json` `ItemList` et `next_data`) restent verts.
- **Recette M4 cohérente** (`fabrique._chemin_de_la_liste`) : sur la même liste, avant `[*]` (les 3 objets lus à la
  récolte), après **`[@type=MusicEvent]`** (1 seul objet lu : `evaluer(liste, "[@type=MusicEvent]")` rend
  `[('MusicEvent', 'U2')]`), sans quoi la recette aurait lu les `NON_BIENS` que l'essai écarte désormais.

## (b) `_chemin_dans_un_lieu` : un niveau de plus sous le lieu (`location.address.addressLocality`)

| `MusicEvent` seul | avant | après |
|---|---|---|
| `titre` (`name`) | None | None (décision `t_aa82dc0c`) |
| `date` | `startDate` | `startDate` (inchangé) |
| `lieu` (`location.name`) | None | None (décision `t_3a50cc96`) |
| `prix` (`offers.price`) | None | None (décision `t_3a50cc96`) |
| `ville` | **None** | **`location.address.addressLocality` → « Mexico City » (100 %)** |
| `fiches_structurees.chercher` | `{'titre': 'name', 'prix': 'offers.price', 'ville': 'location.address.addressLocality'}` | identique |

Règle écrite : sous un objet que le lexique du champ désigne comme son lieu (`location` pour `ville`), un seul
niveau de plus est fouillé (`location.address.addressLocality`), et seulement dans un objet de ce lieu que le lexique
désigne encore (`address` est un proche de `ville`). Un seul chemin : deux candidats (`location.city` et
`location.address.addressLocality` ensemble) ne se départagent pas ; au-delà de deux niveaux ou hors d'un objet
« lieu » (`images.address.addressLocality`), rien n'est lu.

## Vérification

- `tests/test_ldjson_a_plusieurs_objets.py` **8 verts** (0,19 s ; sur `HEAD` : 5 échouent, 3 passent — la liste des
  3 objets rend 3 lignes, `ville` None, la recette M4 lit `[*]` à 3 éléments, deux chemins pour `ville`).
- Ciblés 24 fichiers, `-n 8` : **296 verts** (14,19 s) — `test_cle_json_*`, `test_plan*`, `test_fabrique_banc.py`,
  `test_fabrique_json_embarque.py`, `test_fabrique_post.py`, `test_nextdata.py`, `test_goat_bandeau.py`,
  `test_champ_par_champ.py`, `test_famille_de_types.py`, `test_faux_plein_libelle.py`, `test_fiches_structurees.py`,
  `test_fiches_html_apres_json.py`, `test_m9_formes_bout_en_bout.py`, `test_schema_annonces.py`,
  `test_vide_dans_la_source.py`, `test_reparation.py`, `test_lien_fiche.py`, `test_reperage_json.py`.
- `ruff check src tests`, `ruff format --check src tests` (502 fichiers), `pyright` : **0 erreur**.
- Suite complète `-n 12` (temporaires sur le SSD, 11 min 43) : **4 011 passés, 1 échec de budget de temps sous
  charge** — `tests/test_fiches_par_chrome_cli.py::test_les_fiches_lues_par_chrome_sont_gardees_et_se_rejouent_hors_ligne`
  (`_vu_le` à `23:39:18` contre `23:39:17`, une seconde d'écart) ; **vert seul** (47,62 s).

## Fichiers

- `src/wisp/plan.py` (`NON_BIENS` importé, `_type_schema`, `_liste_du_meme_type`, `_meilleure_liste`,
  `_chemin_dans_un_lieu`), `src/wisp/fabrique.py` (`_chemin_de_la_liste`, `_type_de`, chemin `[@type=…]`),
  `tests/test_ldjson_a_plusieurs_objets.py` (8 tests).
- Hors dépôt (SSD) : `ecosysteme-hermes/cache/viagogo-ldjson-t_41aa9c80/` (`sonde.py`, `sonde_essai.py`,
  `avant.txt`, `apres.txt`, `suite-complete.txt`).
- Journal `notes/ia/journal.md`, ligne `PROGRESSION.md`. Aucun `git push`, aucun seuil changé.
