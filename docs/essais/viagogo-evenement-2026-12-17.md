# Viagogo — page d'événements : la date de billetterie, la salle et le prix en HTML rendu (17/12/2026, core, carte `t_e35e012c`)

Suite de la carte `t_5da2e367` (`docs/essais/viagogo-cartes-2026-12-17.md` : sur la page d'accueil `https://www.viagogo.fr/`,
M7 lisait 40 cartes, `titre` 100 %, `date` 100 %, `prix` 0 %, `lieu` 0 %, essai arrêté à 50 % — la page d'accueil ne porte
aucun prix et 4 cartes sur 40 seulement une salle). La carte demande d'essayer une **page d'événements** — celle que la page
d'accueil donne pour un artiste (`https://www.viagogo.fr/Billets-de-concert/Pop-Rock/U2-Billets`) — et de mesurer hors ligne
ce que le repérage lit : méthode retenue (M7 ou M4/JSON-LD), `titre`, `date`, `lieu` (salle), `prix`, pagination.

## Mesuré le 17/12 (lecture publique, puis rejeu hors ligne)

Page d'événements lue **une fois** par l'essai public (18:57, `--essai --oui --robots --garder-pages … --autorisation
"Essai de lecture publique demandé par l'équipe (échantillon de 5 lignes, robots.txt respecté)"`, proxy local
`http://192.168.1.201:8888`, aucun contournement de défi), puis rejouée hors ligne (`--rejouer-pages`, aucune requête,
aucun Chrome) avec la même commande :

```bash
uv run wisp "titre, date, prix et lieu de chaque billet" https://www.viagogo.fr/Billets-de-concert/Pop-Rock/U2-Billets \
  --essai --oui --robots \
  --garder-pages <SSD>/ecosysteme-hermes/cache/viagogo-evenement-2026-12-17/pages \
  --sortie <SSD>/ecosysteme-hermes/cache/viagogo-evenement-2026-12-17/rejeu-apres \
  --autorisation "Essai de lecture publique demandé par l'équipe (échantillon de 5 lignes, robots.txt respecté)"
```

- `robots.txt` : 200 (13 594 o, 504 règles, aucun `Crawl-delay`, le chemin est permis). HTTP nu : **403** `CAPTCHA
  DataDome` (773 o, comme sur l'accueil) ; Chrome rend la page (**200**, 194 601 o) et passe le défi. Profil : page 403,
  recommandation `navigateur`.
- Essai (Chrome, 24,97 s, 1 page) : **M7 retenue**, 15 enregistrements, `titre` 100 %, `date` 0 %, `prix` 0 %, `lieu`
  0 % — complétude **25 %**, essai arrêté (`lieu 0% : champ trop vide`, code 1, aucune recette).
- Pages gardées (hors dépôt) : `ecosysteme-hermes/cache/viagogo-evenement-2026-12-17/pages/` — `001-profil-www.viagogo.fr.txt`
  (robots.txt), `002-profil-www.viagogo.fr.html` (403), `003-essai-M7-www.viagogo.fr.html` (page rendue, 194 601 o),
  `index.jsonl` ; sorties `essai/`, `rejeu-avant/`, `rejeu-apres/`, `accueil-apres/`.

## La page rendue : 9 cartes d'événement, 6 vignettes d'artiste, un bouton « Afficher plus »

9 cartes `li.performerEventGridListItem__listItem` > `a.…ensemble_eventGridListItem__container` (une par événement) :

```html
<time … datetime="2027-05-05T19:30:00+02:00">mai 5 mer.</time>     (les 9 : 2027-05-05, 05-08, 05-09, 02-23, 02-26, 02-28, 03-02, 03-10, 03-12)
<h3 data-testid="event-grid-item-title-text" …>U2</h3>            (le nom de l'artiste, 9/9)
<div … ensemble_eventGridListItemSubtitle__subtitle>19:30 · Saint-Denis, France · Stade de France</div>
```

- **La salle est en texte seulement** : « Stade de France » (3 cartes), « Estadio GNP Seguros Mexico City (formerly Foro
  Sol) » (4), « Morumbi Stadium » (2) — dans un `span.…contentPart` (`onlyTabletDesktop` et `onlyMobile`, en double) et un
  `div.…ensemble_eventGridListItemSubtitle__subtitle`, **aucune classe ni libellé** qui la désigne (les classes sont des
  jetons hachés `bway-…`, ou génériques `ensemble_eventGridListItemContent__contentPart`).
- **Aucun prix** dans le HTML rendu : 0 « € » dans les cartes ; le seul « € » de la page est le sélecteur de devise de
  l'en-tête (`France … Français (FR) € Euro`). Aucun nombre monétaire (`aucun élément de la page ne ressemble à ce champ`).
- **6 vignettes d'artiste** `a.…performerGridEntry__container` (« U2 Suivi Suivre 17,8 k », Olivia Rodrigo, Oasis, Stray
  Kids, Harry Styles, Charli XCX) : un `h3` mais aucune date ; elles partagent avec les cartes **3 classes génériques**
  (`bway-fPSCSl`, `bway-fXZpbv`, `bway-jTBMCa`).
- **Pagination** : bouton « Afficher plus » (`button[data-testid="restGrid-see-more"]`) après les 9 cartes — un `button`, pas
  un lien ; aucun lien « page suivante » (`plan.lien_page_suivante` → `None`). L'essai ne clique pas : rien au-delà des
  9 cartes n'est vérifié.
- **JSON-LD** : 3 blocs `ld+json` (7 468 car pour le bloc `ld+json` : BreadcrumbList, ProfilePage, **10 MusicEvent**) —
  `name` « U2 » (10/10, constant), `startDate` (10 : 2027-02-23 … 2027-03-25), `location.name` (**3 salles**), `offers.price`
  (« 75,01 », « 90,66 », … « 181,34 », `priceCurrency: EUR`, 10/10), `url` `…/E-16…`. Les 10 MusicEvent ne sont **pas** les
  9 cartes rendues : ni les 3 dates de Paris (5, 8, 9 mai), et 4 événements de plus (14, 16, 23, 25 mars).

## Avant le changement : 15 blocs (9 cartes + 6 vignettes), la date sous 0,60

`blocs_pour_champs` essayait les **6 premiers** groupes candidats, par score — 129 groupes candidats sur la page :

| rang | score | blocs | champs lus | groupe |
|---|---|---|---|---|
| 0 | 173,2 | 22 | 0 | `a` `bway-bPtheG` (mélange : Se connecter, cartes, vignettes, liens externes) — `blocs_repetes` |
| 1 | 153,8 | 15 | 1 (`titre`) | `a` partageant `bway-jTBMCa` : 9 cartes d'événement + 6 vignettes d'artiste |
| 2–6 | 129,4 → 94,5 | 7–10 | 0 ou 1 (`titre`) | conteneurs `div` (`bodyLayout__container`, `bway-gFOrVQ`…) |
| **8** | **92,2** | **9** | **2 (`titre`, `date`)** | **`li.performerEventGridListItem__listItem` — les 9 cartes d'événement** |
| 9 | 92,2 | 9 | 2 | `a.ensemble_eventGridListItem__container` — les 9 cartes |

- Les 6 premiers groupes (rangs 0 à 5) ne lisaient qu'un titre ou rien : `blocs_pour_champs` s'arrêtait à 15 blocs
  (`a` + vignettes) — 9 `time @datetime` sur 15 → confiance **0,54** (< 0,60) → `date` **0 %**.
- `titre` 15/15 = 100 % (`h3`), mais « U2 » sur les 15 lignes (l'artiste, constant) ; `prix` 0 %, `lieu` 0 % → complétude
  **25 %** (essai arrêté, aucune recette).
- M4 sur la page rendue (le `ld+json`) : `_meilleure_liste` prend les 12 objets du bloc, trois types mêlés → `date` 10/12
  = 83 %, `titre`/`prix`/`lieu` 0 % → 20,8 % (< 25 % du HTML) → M7 gardée, `bloc_rendu: null`.

## Changement isolé : les groupes candidats essayés passent de six à douze (`GROUPES_ESSAYES`)

`src/wisp/reperage.py` : `GROUPES_ESSAYES = 12` (constante nommée, avec sa raison), et `blocs_pour_champs` boucle sur
`_groupes_notes(racine, 1)[:GROUPES_ESSAYES]` au lieu de `[:6]`. Aucun seuil de `docs/essais/seuils-plan-2026-12-04.json`
n'est changé (ni `SEUIL_CONFIANCE`, ni `ECART_AMBIGU`, ni `BLOCS_MIN`).

Mesuré hors ligne sur la page gardée du 17/12 (rejeu `--rejouer-pages`, aucun réseau, aucun Chrome) :

| | avant | après |
|---|---|---|
| blocs de la liste | 15 (9 cartes + 6 vignettes) | **9** (les cartes) |
| lignes | 15 | **9** |
| `titre` | 15/15 = 100 % (`h3`, 0,80) | 9/9 = **100 %** (`h3`, 0,80) |
| `date` | **0 %** — `time @datetime` 0,54, sous 0,60 | 9/9 = **100 %** (`time @datetime`, 0,90) |
| `prix` | 0 % | 0 % |
| `lieu` | 0 % | 0 % |
| complétude | 25 % | **50 %** |
| verdict essai | M7 gardée, arrêté (code 1, aucune recette) | M7 gardée, arrêté « lieu 0% : champ trop vide » (code 1, aucune recette) |
| essai hors ligne | 1,30 s | 1,67 s |

Valeurs lues après : `titre` « U2 » (9/9, constant — l'artiste), `date` `2027-05-05T19:30:00+02:00`, `2027-02-23T21:00:00-06:00`,
`2027-03-12T21:00:00-03:00`… (les 9 `datetime` des cartes, avec leur fuseau).

Contrôles du changement :
- page d'accueil `https://www.viagogo.fr/` (page gardée du 17/12, même rejeu) : inchangée — 40 cartes, `titre` 100 %,
  `date` 100 %, complétude 50 % (1,76 s) ;
- page lourde du test (`tests/pages_lourdes.py`, 1 Mo) : le groupe des 12 cartes est essayé le premier et lit les 4 champs
  → `blocs_pour_champs` s'arrête au premier groupe (12 blocs, 4 lus, **0,17 s**, contre 0,17 s avec six groupes) ;
- `tests/test_groupes_candidats.py` (3 tests neufs : page synthétique avec 4 conteneurs de mise en page, 9 cartes et 6
  vignettes ; le groupe des cartes est rang 7 et lit `titre` + `date` ; avec `GROUPES_ESSAYES = 6` (l'ancienne borne)
  `blocs_pour_champs` rend les 32 sections des conteneurs, aucune signature, aucun champ lu).

## Ce qui n'est pas lu, et dit (rien n'est deviné)

- **`lieu` 0 %** — les 9 cartes portent la salle en texte, mais **aucune classe ni libellé ne la désigne** : les classes des
  `span` du sous-titre sont `bway-govlJg … ensemble_eventGridListItemSubtitle__subtitle` et `…contentPart` (la même phrase
  porte l'heure et la ville) ; un libellé « Salle » n'existe pas. Cause dite par `Vide` : « aucun élément de la page ne
  ressemble à ce champ (type, nom de classe, place) ». La lire du texte serait la **deviner** : non fait.
- **`prix` 0 %** — aucun prix dans le HTML rendu (le « € » de la page est le sélecteur de devise). Les prix sont dans le
  **JSON-LD** : `offers.price` (« 75,01 » … « 181,34 », `EUR`) ; `offers` n'est pas un mot du concept `prix` (ni un de ses
  proches) et `chemin_json(PRIX, MusicEvent)` → `None` (cause : « aucune clé du concept dans le JSON (« price », « prix »,
  « preis »…) : rien n'est deviné »). À noter : `_lire_nombre("75,01", "nombre")` → **75,01** (la virgule décimale se lit).
- **`lieu` dans le JSON-LD** — `location.name` (3 salles) ; `location` est un « proche » de `lieu`, mais son `name` n'est
  pas un indice fort de `lieu` (les indices de `lieu` sont `lieu`, `venue`, `salle`, `hall`, `endroit`…) :
  `chemin_json(LIEU, MusicEvent)` → `None` (cause : « aucune clé du concept dans le JSON (« lieu », « venue », « salle »…) :
  rien n'est deviné »).
- **M4 / `ld+json` sur la page rendue** : le bloc mêle 3 types (BreadcrumbList, ProfilePage, 10 MusicEvent) ;
  `_meilleure_liste` les prend tous les douze. Filtrés aux seuls MusicEvent, la liste donnerait `date` 10/10 (100 %),
  `titre` 0 % (`name` « U2 » est un indice faible du `titre`), `prix` 0 %, `lieu` 0 % → 25 %, à égalité avec M7 avant le
  changement (et 20,8 % avec les trois types mêlés).
- **`titre` est lu à 100 % mais il est constant** (« U2 », l'artiste) sur les 9 lignes : l'événement est identifié par son
  lien (`…/E-162469233`). La page ne porte aucun titre d'événement par date (le `name` du JSON-LD est le même « U2 »).
- **Pagination** : un bouton « Afficher plus » (`restGrid-see-more`), sans `a` ni `rel=next` : l'essai ne clique pas.

## Ce qui se décide (carte « Décision humaine »)

Deux champs ne sont pas lisibles sur cette page sans deviner de quelle source les prendre : la **salle** et le **prix**.
La carte créée (bloquée, pour Ethan) pose les options mesurées :

1. **Le prix** : `offers.price` du `ld+json` (« 75,01 » … « 181,34 » EUR, 10/10 ; `priceCurrency: EUR`) — lire le nombre
   sous un sous-objet `offers` (concept `Offer` de schema.org, comme `tickets[0].priceFrom` d'une liste d'objets) ? ou
   laisser vide (le prix n'est pas dans le HTML rendu) et mesurer une page de billets (`…/E-162353257`) ?
2. **La salle** : `location.name` du `ld+json` (3 salles : « Estadio GNP Seguros Mexico City (formerly Foro Sol) »,
   « Morumbi Stadium », « El Monumental Stadium ») — lire `name` sous un objet que le lexique désigne comme le lieu
   (`location`, comme `primary_venue.name` d'Eventbrite) ? ou chercher une classe ou un libellé sur une page de billets ?
   Le texte seul du sous-titre HTML (« Stade de France ») n'a pas d'indice : non lu.

Aucun seuil changé, aucune heuristique ajoutée pour `lieu` ni `prix` : les deux restent vides, la cause est dite.

## Fichiers et vérification

- Changement : `src/wisp/reperage.py` (`GROUPES_ESSAYES = 12`, `blocs_pour_champs` l'utilise) ; `docs/demande.md`
  (§ « Le repérage des champs », point 1 : le groupe des champs est essayé au-delà des six premiers) ;
  `tests/test_groupes_candidats.py` (3 tests neufs, 0,31 s) ; `docs/essais/viagogo-evenement-2026-12-17.md` ;
  `notes/ia/journal.md`.
- `tests/test_groupes_candidats.py` : **3 verts** ; sur `HEAD` (`baab3f9`), le module ne se collecte pas
  (`ImportError: cannot import name 'GROUPES_ESSAYES'`).
- Sélection (repérage, plan, fabrique, boucle, fiches, nextdata, squelettes, 11 fichiers) : **174 verts** en 17,75 s
  (`-n 4`, temporaires sur le SSD).
- `ruff check src tests` et `ruff format --check src tests` : propres (492 fichiers) ; `pyright` : **0 erreur**.
- Suite complète `uv run python -m pytest -q -n 12` (`PYTEST_DEBUG_TEMPROOT` sur le SSD) : **3 913 passés, 1 échec**
  (715,38 s) — `tests/test_api_etapes.py::test_une_etape_lente_est_dite_au_journal_avec_sa_pile`, budget de temps
  sous charge (déjà noté le 17/12), **repassé seul vert : 15 passés en 3,35 s**.
- Pages gardées et sorties hors dépôt (SSD) : `ecosysteme-hermes/cache/viagogo-evenement-2026-12-17/` (`pages/`, `essai/`,
  `rejeu-avant/`, `rejeu-apres/`, `accueil-apres/`).
