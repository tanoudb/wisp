# Eventbrite — l'égalité de `objet_des_fiches` sur les fiches, et le lieu lu dans un identifiant (17/12/2026, core, `t_b1e0cb92` / `t_dc71c7ed`)

Suite des essais réels sur les billetteries (`docs/essais/billetteries-drop-2026-12-16.md`, carte produit
`t_8a03d04e`) : l'essai du 16/12 sur `https://www.eventbrite.fr/d/France--Paris/` rendait 10 lignes à 25 %
(titre seul) et refusait les fiches : « deux objets de leur bloc portent date, lieu, prix à égalité
(« buckets[0].events[0] », « buckets[0].events[1] ») : rien n'est deviné ». La question de la carte : que portent
vraiment ces deux objets (identité, champs remplis), pourquoi ils sont à égalité dans le score
`[identité, nombre de champs]`, et si un critère de plus (tous les champs demandés, plus profond, plus court…)
ne devine pas.

## Mesuré (17/12, hors ligne sur les pages gardées ; la page du 17/12 relue une fois par le proxy local `http://192.168.1.201:8888`, robots.txt respecté, autorisation écrite de l'essai du 16/12)

- **La liste du 16/12 était la liste des villes du pied de page** (`__SERVER_DATA__.footerLinks.thirdFooterColumn` :
  10 éléments `{pk, link, title, locale, position}` — « Événements Paris », « Événements Lyon », … , « Toutes les
  villes ») : `titre` 100 %, `date` / `lieu` / `prix` 0 %. Les 6 fiches lues étaient les **pages de ville**
  (`https://www.eventbrite.fr/d/france--<ville>/events/`, HTTP 200, bloc `etat:__SERVER_DATA__` 209–275 Ko ;
  pages gardées `outputs/eventbrite-objet/ville-*.html`).
- **Les deux objets à égalité sont deux événements différents** du premier bucket de la page de ville
  (`buckets[0]` = « Après 20 h ») : `buckets[0].events[0]`, `[1]`, `[2]` — pas une seule annonce en double.
  - Avec le code d'avant les champs imbriqués (`d31b7b0`) : chaque événement ne porte que `date` = `published`
    (la date de **publication** de l'événement : `2026-10-14T07:15:51Z`, `2026-11-05T15:24:57Z`, …), lu par le mot
    direct `published` du concept `date` ; `lieu` et `prix` ne sont pas lus. Score `[identité 0, 6 champs]`
    (1 champ × 6 fiches) pour 6 événements ou plus, à égalité. Le message nomme les trois champs manquants
    (« portent date, lieu, prix »), ce n'est pas ce que chacun porte.
  - Avec le code d'aujourd'hui (`3c2daa6`, champs imbriqués `051933b`) : chaque événement porte en plus `lieu` =
    `primary_venue_id` (« 297424707 », un identifiant en texte) ; score `[0, 12]` pour `buckets[0].events[0..2]`
    (et `buckets[0]` avant le correctif du lieu ci-dessous). `date` reste `published`, `prix` reste vide, `titre`
    reste vide (`name` est écarté par le concept `titre`).
  - **Identité 0** : l'événement ne redit pas le lien de la fiche (`/d/france--paris/events/`) et l'élément de la
    liste ne porte pas de clé à jeton `id` (`pk`), donc `_identite` ne rend ni 2 ni 1. Rien ne dit que ces
    événements sont « celui de la fiche ».
- **Aucun critère de plus ne tranche sans deviner** : « le premier objet qui porte tous les champs demandés » ne
  choisit rien (aucun objet ne porte `prix`, et `titre` n'est pas lu dans ces objets ; `lieu` était même un
  identifiant) ; « plus profond » et « plus court » ne distinguent pas les événements frères (même profondeur,
  même longueur de chemin). **Le garde-fou est confirmé** : pas de changement dans `objet_des_fiches`, un test
  le fixe (`tests/test_fiches_json.py::test_deux_evenements_sans_identite_ne_sont_pas_departages`).

## Ce qui manque vraiment (en amont) — cartes créées

1. `date` = `published` avant `start_date` : le mot direct `published` du concept `date` gagne ; sur une
   billetterie, la date d'un événement est `start_date`. Avec `titre` (`name` écarté), c'est la décision humaine
   `t_aa82dc0c` (autre carte core, même jour).
2. La liste choisie par M4 est **une liste de conteneurs** (`buckets`, 10 sections, champs lus dans
   `events[0]` par `_chemin_dans_une_liste`) ou, avant le correctif, la liste des villes du pied de page — pas
   les événements. Champs de la page réelle du 17/12 : `buckets` 10 (score 2 champs) contre `buckets[1].events` 8
   (score 2) ; la longueur fait gagner les sections. Carte core « Eventbrite : la liste des événements ».

## Changement isolé : le lieu n'est plus lu dans un identifiant (`primary_venue_id`)

- `src/wisp/lexique.py` : concept `lieu`, `contre` = `("id", "uuid")` — une clé qui porte le jeton `id` n'est pas
  la valeur du lieu ; l'objet `primary_venue` reste lu par sa sous-clé `name` (`primary_venue.name`, comme
  `venue.name` de Live Nation).
- **Mesuré avant/après** (`outputs/eventbrite-objet/mesure_lieu.py`, 45 événements Eventbrite des pages gardées
  + 5 documents Live Nation gardés, aucun réseau) :
  - page Eventbrite (27 événements) : avant `lieu` = `primary_venue_id` pour 27/27 (24 identifiants numériques,
    3 « None » d'événements en ligne) ; après `primary_venue.name` pour 24/27 (« Reflet Médicis »,
    « Conservatoire Serge Rachmaninoff de Paris », « Chez Prince Saint-Germain », …) et vide pour les 3 en ligne ;
  - pages de ville (18 événements) : avant 18/18 identifiants, après 18/18 noms ;
  - Live Nation (5 documents) : avant et après `venue.name` (5/5), inchangé.
- **Essai réel de la commande** (`wisp "titre, date, lieu et prix de chaque concert"
  https://www.eventbrite.fr/d/France--Paris/ --essai --oui --robots --autorisation "…"`, même sortie
  `outputs/eventbrite-objet/essai-avant|essai-apres`, 9 pages, 1,74 s, code 1) :
  - avant : M4 retenue, 5 enregistrements, `titre` 100 % (structure des 6 fiches), `date` 100 % (`published`),
    `lieu` 100 % (`primary_venue_id`), `prix` 0 % — 75 % ;
  - après : M4 retenue, **6 enregistrements** (les 8 événements de `buckets[1].events`), même 75 % — mais `lieu`
    = « 45 Rue d'Ulm », « Palais de la Porte Dorée », « 29 Rue d'Ulm », « Campus Cyber », … (le site dit ces
    noms) ; `date` reste `published` (décision `t_aa82dc0c`).
- Tests : `tests/test_cle_json_imbrique.py` +1 (`test_le_lieu_ne_se_lit_pas_dans_un_identifiant`),
  `tests/test_fiches_json.py` +1 ; fichier 75 verts (0,70 s) ; `ruff check`, `ruff format --check`, `pyright`
  0 erreur ; suite complète `-n 12` : voir le journal.

## Fichiers

- `src/wisp/lexique.py`, `tests/test_cle_json_imbrique.py`, `tests/test_fiches_json.py`, `docs/demande.md`
  (§ 5 JSON), `docs/essais/eventbrite-egalite-2026-12-17.md`, `notes/ia/journal.md`.
- Hors dépôt : `outputs/eventbrite-objet/` (pages gardées, essais avant/après, mesure JSON, script de mesure).
