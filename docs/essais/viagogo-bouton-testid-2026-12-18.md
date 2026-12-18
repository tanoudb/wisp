# Viagogo — le bouton « Afficher plus » : son `data-testid` passe avant ses classes hachées (18/12/2026, core, carte `t_6ef1f078`)

Suite de `docs/essais/viagogo-evenement-2026-12-17.md` (carte `t_e35e012c`) : la page d'événements de Viagogo
(`https://www.viagogo.fr/Billets-de-concert/Pop-Rock/U2-Billets`, page gardée le 17/12, rejouée hors ligne) porte un
bouton « Afficher plus » (`button[data-testid="restGrid-see-more"]`) : l'essai n'a pas cliqué (limite dite), et la
fabrique écrirait son sélecteur dans la recette (`chargement: {cliquer: …}`) pour prouver le chargement par 3 lots.

## Mesuré hors ligne (page gardée, aucun réseau)

`ecosysteme-hermes/cache/viagogo-evenement-2026-12-17/pages/003-essai-M7-www.viagogo.fr.html` (194 464 car),
`bouton.bouton_de_chargement(Selector(text=html).root)` — avant / après :

| | avant | après |
|---|---|---|
| sélecteur rendu | `button.bway-bedJrB.bway-llolYE.bway-fryQMh.bway-iAnmRS.bway-hfQyOC.bway-cnGuWZ.bway-czwTHF` | **`button[data-testid="restGrid-see-more"]`** |
| texte | « Afficher plus » | « Afficher plus » |
| éléments désignés | 1 | 1 |
| classes hachées | **7** (`bway-bedJrB` … `bway-czwTHF`) | 0 |

- Le bouton porte bien `data-testid="restGrid-see-more"` (1 élément), mais `_selecteur_de` (`src/wisp/bouton.py`)
  essayait l'`id`, puis les classes, puis `data-testid` : les sept classes `bway-…` (jetons hachés, majuscules mêlées)
  passaient avant le nom stable.
- Contrôles : page d'accueil de Viagogo du 17/12 (297 962 car) — aucun bouton « voir plus » (`None`), inchangé ;
  les **2 094 pages HTML** gardées du cache (`ecosysteme-hermes/cache/**/*.html`) : **1** bouton « voir plus »
  trouvé (celui de Viagogo), classes hachées 1 → **0** (9 pages illisibles, sans changement).
- `reperage` sur la page gardée (essai du 17/12, 9 cartes) : inchangé — `li.bway-epUWUS.performerEventGridListItem__listItem`,
  `titre` 100 %, `date` 100 %, `prix` 0 %, `lieu` 0 %, complétude 50 %, essai arrêté (code 1, aucune recette).

## Changement isolé

`src/wisp/bouton.py` : `_selecteur_de` essaie `data-testid` **avant** les classes (`id` d'abord, inchangé) ; docstring à
jour (`bouton.py`), `docs/recettes.md` § « Défilement infini et bouton « voir plus » » (le sélecteur du bouton :
`id`, sinon `data-testid`, sinon classes). `tests/test_bouton_testid.py` (4 tests neufs) : le bouton de Viagogo
(classes hachées + `data-testid`), l'`id` reste avant, un `data-testid` qui n'est pas un nom (`a b`) laisse les classes,
un bouton à seul `data-testid`. Aucun seuil changé.

## Tests

- `tests/test_bouton_testid.py` **4 verts** (0,2 s) ; sur `HEAD` (`e416b45`) : **1 échec / 4**
  (`test_le_data_testid_passe_avant_les_classes_hachees` : `button.bway-bedJrB…` rendu ; les trois autres gardent le
  même résultat sur `HEAD`).
- `tests/test_bouton_auto.py` (10), `tests/test_pagination_reelle.py` (1), `tests/test_fabrique_chargement.py` :
  15 verts en 3,25 s ; sélection de 18 fichiers (bouton, chargement, pagination, profil, fabrique, boucle,
  attendre, lecture d'avance) **191 verts** en 32,25 s (`-n 4`, temporaires sur le SSD) ; Chrome
  (`test_chargement_chrome.py`, `test_fabrique_rendu.py`, `test_attendre_chrome.py`) **14 verts** en 7 min 05.
- `ruff check src tests`, `ruff format --check src tests` (494 fichiers), `pyright` : 0 erreur.
- Suite complète `-n 12` (temporaires sur le SSD) : **3 920 passés, 9 échecs** en 17 min 21 — 8 budgets de temps
  sous charge (`test_blocage.py` × 5, `test_json_inventaire.py`, `test_ia_bandit.py::test_decision_sous_5_ms`,
  `test_api_etapes.py::test_une_etape_lente_est_dite_au_journal_avec_sa_pile`) et `test_ia_criteres.py::
  test_activer_puis_revenir_de_bout_en_bout` (entraînement), **tous repassés verts seuls** (113 passés en 18,63 s,
  puis 15 passés en 0,68 s pour `test_api_etapes.py`).

## Fichiers

- `src/wisp/bouton.py`, `tests/test_bouton_testid.py`, `docs/recettes.md`, `docs/essais/viagogo-bouton-testid-2026-12-18.md`,
  `notes/ia/journal.md`.
- Mesures hors ligne (hors dépôt, non gardées) : `outputs/bouton-testid/` (`mesure.py`, `mesure_cache.py`,
  `avant.json`, `apres.json`, `cache-avant.json`, `cache-apres.json`).
