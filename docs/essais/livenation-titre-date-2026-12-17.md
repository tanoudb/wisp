# Live Nation — le titre (`name`) et la date (six clés à égalité) : ce qui est sûr, ce qui est mesuré, ce qui se décide (17/12/2026, core, `t_ca289a9e`)

Suite de `docs/essais/champs-imbriques-2026-12-16.md` (carte `t_29698366`) : sur l'API Live Nation
(`https://www.livenation.fr/__api/search/events`), `lieu`, `ville` et `prix` se lisent, `titre` et `date` restent
vides (47,5 %). Cette carte mesure les deux, sans réseau, sur la réponse gardée le 16/12
(`/Volumes/ssd 1 to /ecosysteme-hermes/cache/sonde-champs-imbriques/api.json` : `documents` 20 événements, `total`
372, sonde `mesure.py` à côté).

## Ce qui a été mesuré sur la réponse gardée (20 événements)

### 1. Le titre : `name`, un indice faible du concept `titre` (pas un jeton « contre »)

La carte disait « le concept `titre` (`lexique.py`, `contre`) écarte `name` » : **c'est faux** — `contre` est vide pour
`titre` ; `name` est dans ses **`proches`** (indice faible : moitié de la force en HTML, jamais lu en JSON) et dans les
`mots` (directs) du concept `nom`. D'où :

- `name` : rempli 20/20, **12 valeurs distinctes** (chaque événement a la sienne) ; c'est le titre de l'événement
  (« Nono la Grinta », « Muse – The Wow! Signal Europa Tour »).
- `localizations[0].name` : **égale `name` sur 20/20** (une seule localisation par événement, `cultureName` `fr-FR`,
  `defaultCulture` `fr-FR` dans la réponse).
- `lineup[0].name` (12 distincts) et `venue.name` (14 distincts) : d'autres `name` (artiste, salle), pas le titre.
- `chemin_json(TITRE, EVENEMENT)` = `None` ; `_candidats_du_concept` pour `titre` : **0 clé** (les indices `title`,
  `headline`, `heading`… sont absents).
- La recette écrite à la main du 16/12 (`outputs/drops/ln-recette`) lit `titre: {json: "localizations[0].name"}` —
  un `name` aussi.

### 2. La date : six clés de date et trois autres candidates (mesurées)

Le jeton `date` (indice du concept) est dans **six** clés remplies sur 20/20 :

| clé | exemple (événement 1) | valeurs distinctes | remarque |
|---|---|---|---|
| `eventDate` | `2026-12-17T00:00:00Z` | 10 | **le jour** ; égale `eventDateTo` 20/20 |
| `eventDateTo` | `2026-12-17T00:00:00Z` | 10 | égale `eventDate` 20/20 |
| `eventDateUtc` | `2026-12-17T22:59:00Z` | 11 | l'instant UTC ; égale `eventSortDateUtc` et `eventDateToUtc` 20/20 |
| `eventDateToUtc` | `2026-12-17T22:59:00Z` | 11 | idem |
| `eventSortDateUtc` | `2026-12-17T22:59:00Z` | 11 | idem |
| `announceDateUtc` | `2026-05-27T14:47:18Z` | 16 | la **date d'annonce**, pas celle de l'événement |

Le même jour pour `eventDate` et `eventDateUtc` : 20/20 (`eventDate` à minuit UTC, `eventDateUtc` à 22:59 UTC =
23:59 à Paris). La recette écrite à la main lit `date: {json: "eventDate"}` (le jour).

**Trois clés de plus étaient candidates** avant ce changement, par le jeton `time` des indices du concept `date` :
`curfewTime`, `doorTime`, `showTime` (toutes **vides** `""` sur les 20 événements) et `ianaTimeZone`
(« Europe/Paris ») — soit **10 candidates** en tout, pas six.

## Les essais qui n'ont pas été gardés (mesurés puis annulés)

| essai | effet mesuré | verdict |
|---|---|---|
| départage par **la clé la plus courte** (tous les champs) | **6 tests en échec** : `test_deux_cles_voisines_de_meme_type_ne_sont_pas_departagees` (`priceWithoutFees` l'emporte sur `pricePerSquareMeter`), `test_chemin_json_ambigu_dans_l_objet_reste_vide`, `test_le_titre_ne_se_devine_pas_dans_une_liste_d_objets`, `test_la_date_ne_se_devine_pas_dans_un_objet_ou_une_liste`, `test_la_meilleure_liste_choisit_les_evenements_et_non_les_villes`, `test_deux_marques_sans_mot_direct_restent_non_departagees` | **annulé** |
| le même, pour la date seule | 2 tests en échec (`test_la_date_se_devine…`, `test_la_meilleure_liste…`) | **annulé** |
| `name` **indice fort** du concept `titre` (`indices`) | 3 tests en échec : `test_cle_json_par_la_forme_ambigu_reste_vide` (`copy` et `name` ne se départagent plus), `test_le_titre_ne_se_devine_pas_dans_une_liste_d_objets` (`localizations[0].name` lu), `test_la_meilleure_liste…` (`titre` 100 %) | **annulé** (décision) |

Aucun seuil n'a bougé (`docs/essais/seuils-plan-2026-12-04.json`), ni le banc des 21 sites factices.

## Ce qui est gardé (sûr, un changement à la fois)

1. **Un vide n'est pas une valeur du champ** (`src/wisp/plan.py`, `_cle_json_brute` puis `_candidats_du_concept`) :
   une clé dont tous les exemples sont vides (`""`, `null`, `[]`, `{}` : `_plein`) n'est plus une candidate. Mesure :
   les candidates de `date` passent de 10 à 7 (`curfewTime`, `doorTime`, `showTime` sortent).
2. **Un fuseau horaire n'est pas une date** (`src/wisp/lexique.py`, `contre` du concept `date` : `zone`,
   `timezone`) : `ianaTimeZone` n'est plus candidat (son jeton `time`, celui de `TimeZone`, ne la désigne pas).
   Mesure : les candidates de `date` passent de 7 à **6** (exactement les six clés du tableau ci-dessus).
3. **La cause est dite** quand un champ JSON n'est pas lu (`plan.cause_non_lu_json`, l'avertissement de
   `fabrique._champs_json`) :

   ```text
   avant : champ « titre » : aucune clé de ce nom dans le JSON, non lu
           champ « date » : aucune clé de ce nom dans le JSON, non lu
   après : champ « titre » : non lu, aucune clé du concept dans le JSON (« title », « titre », « headline »…) ;
                               indice faible seulement (« name ») : rien n'est deviné
           champ « date » : non lu, 6 clés du concept à égalité (« announceDateUtc », « eventDate »,
                              « eventDateUtc » …) : aucune n'est devinée
   ```

   La recette écrite change de même (`_champs_json` sur les 20 événements) : `lieu`, `ville`, `prix` inchangés
   (`venue.name`, `venue.city`, `tickets[0].priceFrom`), les deux avertissements ci-dessus.

## Mesure avant / après (même réponse gardée, aucun réseau)

| | liste choisie | lignes | complétude | titre | date | lieu | ville | prix |
|---|---|---|---|---|---|---|---|---|
| avant | `documents` (20) | 20 | **47,5 %** | 0 % | 0 % | 100 % | 100 % | 90 % |
| après | `documents` (20) | 20 | **47,5 %** | 0 % | 0 % | 100 % | 100 % | 90 % |

Le gain de complétude est **0 point** : ce qui a changé, c'est la justesse des candidates (6 clés de date, plus de
vide ni de fuseau) et la cause dite. Ce que lirait une décision (calculé par les mêmes fonctions, pas mesuré) :
titre lu → 72,5 % ; date lue → 72,5 % ; les deux → 97,5 %.

## Ce qui se décide (carte « Décision humaine »)

Deux choix ne sont pas sûrs et restent pour Ethan (carte créée, le champ reste vide en le disant) :

1. **Le titre** : un `name` d'objet d'API est-il le `titre` ? (le concept `titre` le tient en indice faible ; le `nom`
   le prend en mot direct ; `fiches_structurees`/`marchands` lisent déjà `titre: name` en schema.org et WooCommerce.)
   Options : `name` fort pour `titre` (3 tests à réécrire), ou `name` par la forme quand il est le nom entier de la
   clé (casserait `test_le_titre_ne_se_devine_pas_dans_une_liste_d_objets`), ou rien.
2. **La date** : le jour (`eventDate` = aussi `eventDateTo`), l'instant UTC (`eventDateUtc` = aussi
   `eventDateToUtc` et `eventSortDateUtc`), ou la date d'annonce (`announceDateUtc`) ? La recette écrite à la main
   lit `eventDate` (le jour). Le départage par la clé la plus courte donne `eventDate` mais casse 6 tests.

## Fichiers et vérification

- Fichiers : `src/wisp/plan.py` (`_candidats_du_concept`, `cause_non_lu_json`, le filtre `_plein` des exemples),
  `src/wisp/lexique.py` (`contre` de `date`), `src/wisp/fabrique.py` (l'avertissement), `tests/test_cle_json_imbrique.py`
  (13 → **17** tests : vide pas une valeur, fuseau pas une date, six clés à égalité, cause dite, avertissement).
- Sur l'archive de `HEAD` (`ab5ba8d`), les tests neufs tombent (import de `cause_non_lu_json` absent) et les deux
  mesures d'avant rendent `None` pour `_cle_json(DATE, ["curfewTime", "eventDate"], …)` et
  `_cle_json(DATE, ["ianaTimeZone", "eventDate"], …)` (égalité), `eventDate` après.
- `tests/test_cle_json_imbrique.py` : **17 verts** (0,3 s) ; sélection de non-régression (18 fichiers JSON, plan,
  fabrique, repérage, nextdata, fiches, réparation, demande, boucle) : **204 passés** (17 s, `-n 4`) ; `ruff check`
  et `ruff format --check` propres (487 fichiers) ; `pyright` **0 erreur**.
- Suite complète (`uv run python -m pytest -q -n 12`, `PYTEST_DEBUG_TEMPROOT` sur le SSD) : **3 874 passés, 0 échec**
  en 14 min 12 (3 870 avant, +4 tests neufs).
- Carte pour Ethan : `t_aa82dc0c` « Décision humaine : API Live Nation — le `name` d'un objet comme titre, et la
  date (le jour, l'instant UTC ou l'annonce) », bloquée.
