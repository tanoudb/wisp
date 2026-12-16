# Champs imbriqués d'une API — lu sans recette, mesuré sur l'API Live Nation (16/12/2026, core, `t_29698366`)

Suite des essais réels sur les billetteries (`docs/essais/billetteries-drop-2026-12-16.md`, carte produit
`t_8a03d04e`), qui classait ce manque **premier** des vrais défauts : *« les champs imbriqués d'une API ne sont pas
trouvés automatiquement : `plan._cle_json` / `chemin_json` ne cherchent qu'à plat, plus un objet « lieu ». Il manque la
descente `documents[*].localizations[0].name` et `documents[*].venue.name` »*.

## Ce qui change (deux fichiers, trois règles)

- `src/wisp/lexique.py`
  - **concept `lieu`** (nouveau) : mots `lieu, salle, endroit, venue, salle de spectacle, lieu de spectacle, salle de
    concert` ; indices `lieu, venue, salle, hall, endroit, salle de spectacle, salle de concert` ; proches `location,
    localisation, place, address, adresse`. Le mot `lieu` n'était **pas au lexique** (la demande de l'essai le disait
    `inconnu`).
  - `ville` : `venue` ajouté à ses mots proches (un objet `venue` porte sa ville : `venue.city`).
  - `_NEGATIFS_PRIX` : `to`, `max`, `maximum`, `upper`, `end`, `fin` ajoutés (le `priceTo` est le haut de la
    fourchette, pas le prix ; le `priceFrom` est le prix d'entrée).
- `src/wisp/plan.py`
  - `_chemin_dans_une_liste` (neuf), appelée par `chemin_json` quand la clé ne se lit ni à plat ni dans un objet
    « lieu » : chaque **liste d'objets** de l'élément est fouillée dans son premier élément (`tickets[0].priceFrom`),
    par la clé du champ (nom ou concept), valeur remplie exigée (un `""`, un booléen ou un `null` ne compte pas) ;
    **une seule liste candidate**, sinon rien.
  - `chemin_json` : `_chemin_dans_un_lieu` puis `_chemin_dans_une_liste` quand la clé à plat est absente.

Rien n'est deviné : `name` n'est jamais lu pour « titre » (`name` désigne le `nom`, le concept `titre` l'écarte),
`timeZoneInfoId` n'est jamais lu pour « date » (aucun objet « lieu » n'est fouillé pour la date), `priceTo` est
écarté, deux listes qui portent un prix ne se départagent pas, une liste de scalaires (`[149]`) reste l'affaire de la
clé à plat.

## Ce que ça vaut — mesuré sur la réponse réelle, hors ligne

Réponse de l'API gardée le 16/12 : `https://www.livenation.fr/__api/search/events` (celle qu'a lue la recette écrite à
la main `ln-recette`, l'adresse `/__api/search/events?IncludePostponed=true&IncludeCancelled=true&Url=%2Fevent%2Fallevents&PageSize=20&Page=1&culture=fr-FR` ;
sonde `outputs/ln-nested/mesure.py`, réponse `outputs/ln-nested/api.json` — texte reçu 95 944 o, fichier resérialisé
103 491 o, SHA-256 `d5d44c5d…`, copie gardée sous `/Volumes/ssd 1 to /ecosysteme-hermes/cache/sonde-champs-imbriques/`
— `documents` 20 éléments, `total` 372, **18 des 20** événements portent `tickets`). Zéro réseau dans la mesure : la
réponse est relue par `_meilleure_liste` et `_lignes_json`, le code d'avant est l'archive de `HEAD` (`ca69371`,
`/Volumes/ssd 1 to /caches/worktrees/wisp/t_29698366/outputs/ln-nested/avant/src`).

### 1. Demande « titre, date, ville et prix de chaque concert » (`livenation-v2`)

| | liste choisie | lignes | complétude | titre | date | ville | prix | ligne 1 |
|---|---|---|---|---|---|---|---|---|
| **avant** | `aggregations.countryCities` (**64** villes) | 20 | **25,0 %** | 0 % | 0 % | **100 %** | 0 % | ville « Aix en Provence » (une ville des agrégations) |
| **après** | `documents` (**20** événements) | 20 | **47,5 %** | 0 % | 0 % | **100 %** | **90 %** | lieu —, ville « Amiens », prix vide (cet événement n'a pas de billet) |

### 2. Demande « titre, date, lieu et prix de chaque concert » (`livenation`)

| | liste choisie | lignes | complétude | titre | date | lieu | prix | ligne 1 |
|---|---|---|---|---|---|---|---|---|
| **avant** | **aucune** (0 élément : `lieu` n'avait pas de concept) | 0 | — | — | — | — | — | — |
| **après** | `documents` (**20** événements) | 20 | **47,5 %** | 0 % | 0 % | **100 %** | **90 %** | lieu « La Lune des Pirates », ville « Amiens », prix vide |

Lignes rendues (après, demande 2) :

```json
{"titre": null, "date": null, "lieu": "La Lune des Pirates", "ville": "Amiens", "prix": null}
{"titre": null, "date": null, "lieu": "6PAR4", "ville": "Laval", "prix": null}
{"titre": null, "date": null, "lieu": "Zénith Paris - La Villette", "ville": "Paris", "prix": 0}
{"titre": null, "date": null, "lieu": "Arkéa Arena", "ville": "Floirac", "prix": 0}
```

**Contre-épreuve** : `lieu` et `ville` sont exactement les valeurs de la recette écrite à la main
(`outputs/drops/ln-recette/passe-001/concerts.jsonl` : « La Lune des Pirates » / « Amiens », « Zénith Paris - La
Villette » / « Paris », « Arkéa Arena » / « Floirac ») ; `prix` = 0 est ce que le site dit (`tickets[0].priceFrom = 0`,
comme la recette) ; les 2 événements sans `tickets` gardent leur prix vide (jamais un 0 inventé).

### 3. Ce que la fabrique écrit

`fabrique._champs_json` sur la liste choisie (documents) :

```yaml
lieu: {json: "venue.name"}
ville: {json: "venue.city"}
prix: {json: "tickets[0].priceFrom", format: nombre}
# avertissements : champ « titre » / champ « date » : aucune clé de ce nom dans le JSON, non lu
```

Le reste à faire (dit, rien n'est deviné) : **le titre** (`localizations[0].name` est un `name`, écarté par le concept
`titre` : `name` désigne `nom` ; `venue.name` et `lineup[0].name` sont d'autres `name`) et **la date** (six clés de
date à plat à égalité : `eventDate`, `eventDateUtc`, `eventDateTo`, `eventDateToUtc`, `eventSortDateUtc`,
`announceDateUtc` — l'imbrication n'y fait rien ; il faudrait un départage de clés voisines, ce que la règle du
lexique refuse aujourd'hui : `test_deux_cles_voisines_de_meme_type_ne_sont_pas_departagees`).

## La mesure réelle (accès)

Quatre requêtes seulement, avec l'empreinte Chrome du moteur (`curl_cffi`), aucun défi, aucun clic :
`robots.txt` de `www.livenation.fr` (200, 215 o : `Disallow: /myln`, `/subscription`, `/account`, `/culture`, `/health`,
`/login`, `/register` — `/__api` est permis), la page `/event/allevents` (200, 289 724 o), l'API
`/__api/search/events` (200, 95 944 o), puis la même avec `?keyword=&sort=RELEVANCE` (502, écartée). Aucun autre site
touché.

## Fichiers et vérification

- Fichiers : `src/wisp/lexique.py`, `src/wisp/plan.py`, `tests/test_cle_json_imbrique.py` (neuf, 13 tests),
  `docs/demande.md` (§ « Le repérage des champs », point 5).
- `tests/test_cle_json_imbrique.py` : **13 verts** ; sur l'archive de `HEAD`, **6 échouent** (les 6 qui prouvent le
  changement) et les 7 autres gardent contre les faux positifs (titre, date, `priceTo`, `timeZoneInfoId`, deux listes,
  liste de scalaires).
- Sélection de non-régression (43 fichiers : repérage, fabrique, plan, demande, recettes, nextdata, fiches,
  réparation, clés JSON, demande vide…) : **519 passés** en 58,6 s (`-n 4`, `PYTEST_DEBUG_TEMPROOT` sur le SSD).
- `ruff check` et `ruff format --check` propres sur les fichiers touchés ; `pyright` **0 erreur**.
- **Suite complète** (`uv run python -m pytest -q -n 12`, `PYTEST_DEBUG_TEMPROOT` sur le SSD) : **3 854 passés,
  1 échoué** en 16 min 44 — seul échec
  `test_api_etapes.py::test_une_etape_lente_est_dite_au_journal_avec_sa_pile` (budget de temps sous charge, déjà
  sur `HEAD` : vert seul 2,7 s, fichier 15/15 vert). Aucun échec ne touche la mesure, le lexique ni le plan.
