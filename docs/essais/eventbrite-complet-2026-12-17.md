# Eventbrite — les 68 événements de toutes les sections (17/12/2026, core, `t_a91f3e16` / cycle `t_dc71c7ed`)

Suite de `docs/essais/eventbrite-egalite-2026-12-17.md` (carte `t_b1e0cb92`). Là, M4 choisissait la liste
`buckets[1].events` (8 événements d'un seul bucket) au lieu des 68 événements que portent les 10 sections
`buckets[*]` de `etat:__SERVER_DATA__` (4, 8 × 8, 0). La page gardée du 17/12 est relue hors ligne
(`/Volumes/ssd 1 to /ecosysteme-hermes/cache/eventbrite-egalite-2026-12-17/` et sa copie `eventbrite-complet-2026-12-17/`) ;
l'essai réel passe par le proxy local `http://192.168.1.201:8888`, robots.txt respecté, même autorisation.

## Mesuré avant (hors ligne, page gardée)

- `plan._meilleure_liste` sur `etat:__SERVER_DATA__` : `buckets[1].events` (8 événements, score 2 : `published` et
  `primary_venue.name`), `buckets[0].events` (4, score 2), `buckets` (10 sections, score 1 : date par
  `events[0].published`), `footerLinks.thirdFooterColumn` (10 villes, score 1 : titre seul) → **8 événements** retenus ;
- `plan._lignes_json` (maximum 20) : 8 lignes ; `liste_lue` de l'essai : 8 lignes ;
- essai réel (`wisp "titre, date, lieu et prix de chaque concert" https://www.eventbrite.fr/d/France--Paris/ --essai
  --oui --robots --autorisation "…"`, proxy local, 9 pages, 1,74 s, code 1) : M4 retenue, 6 enregistrements (6 fiches
  lues), `titre` 100 %, `date` 100 % (`published`), `lieu` 100 %, `prix` 0 % — complétude 75 %.

## Changement isolé : réunir les listes des sections

- `src/wisp/plan.py` : `listes_des_sections(sections)` rend les listes de dicts qu'une liste de sections porte sous une
  même clé simple, quand au moins deux sections la portent (`buckets[*].events` : 9 sections, 68 événements réunis dans
  l'ordre des sections). `_listes_de_dicts` rend aussi cette liste réunie (`buckets[*].events[*]`), donc
  `_meilleure_liste` la note comme une autre liste.
- `src/wisp/fabrique.py` : `_chemins_de_listes` rend le même chemin `buckets[*].events[*]` (le même parcours que
  `plan._meilleure_liste`, en gardant le chemin) ; `json_embarque.evaluer(valeur, "buckets[*].events[*]")` donne les
  68 événements. La réparation (`reparation._chemins_de_listes`) voit la même liste.
- Aucun seuil changé, aucun nom de champ codé : `titre` (`name` reste écarté, décision `t_aa82dc0c`) et `date`
  (`published`, décision `t_aa82dc0c`) ne sont pas touchés ; `prix` reste vide (aucun prix dans ce JSON).

## Mesuré après (hors ligne, page gardée)

- `listes_des_sections(buckets)` : `("events", 68 événements)` ; `_chemin_de_la_liste` →
  `buckets[*].events[*]`, 68 éléments ; `evaluer` → 68 éléments ;
- `plan._meilleure_liste` : **68 événements** (score 2, longueur 68) — les 10 sections (score 1) et un seul bucket
  (2, longueur 8) ne gagnent plus ;
- `plan._lignes_json` (maximum 20, seuils inchangés) : **20 lignes** (première : `published` 2026-10-14T07:15:51Z,
  « Reflet Médicis » ; avant : 8 lignes de `buckets[1].events`) ; la fabrique écrit `buckets[*].events[*]` pour la
  liste entière (`_chemin_de_la_liste` → 68 éléments ; `evaluer(valeur, "buckets[*].events[*]")` → 68 événements) ;
- essai réel (même commande, proxy local, 9 pages, 1,78 s, code 1) : M4 retenue, 6 enregistrements, `titre` 100 %
  (structure des 6 fiches), `date` 100 % (`published`), `lieu` 100 % (structure et HTML des fiches), `prix` 0 % —
  complétude 75 %, `liste_lue` **20 lignes** (avant 8 ; `essai.json` hors dépôt :
  `outputs/eventbrite-complet/essai-apres/essai.json`).

## Tests

- `tests/test_cle_json_imbrique.py` +3 (`test_les_evenements_de_tous_les_buckets_sont_lus_ensemble`,
  `test_la_recette_ecrit_le_chemin_de_toutes_les_sections`, `test_une_seule_section_n_est_pas_aplatie`).
- Fichiers ciblés (`test_cle_json_imbrique`, `test_fiches_json`, `test_plan`, `test_reparation`,
  `test_cle_json_audit`, `test_nextdata`) : 152 passés ; banc 21 sites factices + boucle + marchands : 12 passés
  (`test_boucle_banc`, `test_plan_banc`, `test_marchands_banc`) ; `test_fabrique_reel`, `test_reperage_json`,
  `test_liste_fiches`, `test_plan_motifs` : 28 passés ; `ruff check`, `ruff format --check`, `pyright` 0 erreur.
- Suite complète `-n 12` (temporaires sur le SSD) : **3 878 passés, 1 échec de temps sous charge**
  (`tests/test_api_lot_reel.py::test_une_page_statique_ne_paie_plus_la_pose_entiere` : lecture Chrome 7,3 s,
  fichier `api.py` non touché) ; repris seul : **1 passé** en 4,37 s (même note que les tests à budget de temps
  sous `-n 12`). Aucun autre échec.

## Fichiers

- `src/wisp/plan.py`, `src/wisp/fabrique.py`, `tests/test_cle_json_imbrique.py`, `docs/demande.md` (§ 5 JSON,
  « Sections réunies »), `docs/essais/eventbrite-complet-2026-12-17.md`, `notes/ia/journal.md`.
- Hors dépôt : `outputs/eventbrite-complet/` (essai-apres, scripts de mesure, journal de la suite), pages gardées dans
  `/Volumes/ssd 1 to /ecosysteme-hermes/cache/eventbrite-egalite-2026-12-17/`.
