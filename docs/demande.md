# La commande `wisp "<demande>" <adresse>`

Étape 3 de la conception (`docs/conception/boucle-produit-2026-12-04.md`, § 2 et § 7) : une seule commande, de la demande en
français à la recette et à la récolte. Aucun service extérieur de modèle de langue : des règles et un vocabulaire.

```
uv run wisp "prix, ville, surface et lien de chaque annonce" https://exemple.fr/annonces
uv run wisp "titre, prix et lien" https://exemple.fr/annonces --essai
```

## Ce que la commande fait, dans l'ordre

| Étape | Ce qui se passe | Code |
|---|---|---|
| 0. Garde | l'hôte est local, ou au registre `autorisations.yaml`, ou `--autorisation « … »` ; avec `--robots` seulement, `robots.txt` doit permettre l'adresse (sans l'option il est ignoré). **Avant toute page** | `boucle.verifier_cible` |
| 1. Demande | la phrase devient des champs : nom, type, obligatoire ou non | `demande.comprendre` |
| 2. Profil, plan, essai | le profil du site, la liste ordonnée des méthodes M1 à M9, l'essai sur échantillon (étape 2, `docs/plan.md`) | `plan` |
| 3. Recette | la recette de la méthode retenue, relue sur l'échantillon, écrite dans `<sortie>/recette.yaml` | `fabrique.fabriquer` |
| 4. Récolte | la récolte existante avec cette recette, le contrôle de qualité (`rapport.md`, `qualite.csv`), les exports | `parcours` |

`--essai` s'arrête à la recette et aux **5 premières lignes** (récolte limitée à 5 pages, dans `<sortie>/essai`). Les
sorties sont dans `outputs/boucle/<nom>` (`--sortie` pour un autre dossier) ; `essai.json` dit la méthode, la complétude, le
verdict de qualité et le **temps de la commande** (total et récolte).

Codes de sortie : `0` fait, `1` arrêt (aucune méthode ne donne les champs, méthode non fabriquée, récolte arrêtée ou
`BLOQUÉ` par le contrôle de qualité), `2` refus avant toute page (garde, demande vide ou ambiguë, option).

## Le rythme de la récolte (`--rythme prudent|normal|rapide`)

La recette fabriquée porte `rythme: <nom>` (`rapide` par défaut depuis le 05/12/2026) ; `essai.json` et la ligne `rythme :` de l'étape 5 disent
lequel a servi. Sur un hôte local, la recette ne dit rien (aucun délai). Définition : `src/wisp/rythme.py`.

| Rythme | Délai entre deux pages (min, médiane, max) | Adaptation | Plafond par hôte |
|---|---|---|---|
| `prudent` | 3 s, 8 s, 30 s ; 300 pages par heure ; pauses longues | non (celui d'avant, à l'identique) | — |
| `normal` | 0,2 s, 0,5 s, 1,5 s | oui | 4 départs par seconde |
| `rapide` (défaut) | 0 s, 0,005 s, 0,02 s | oui | 100 départs par seconde |

Rythme adaptatif : le délai tiré est multiplié par un facteur propre à l'hôte, entre 0,5 et 8. Il double sur un 429, un 503
ou un refus, monte de moitié quand une réponse est deux fois plus lente que la moyenne (et dépasse 0,5 s), et redescend de
15 % à chaque succès. Avec `--robots`, le `Crawl-delay` de robots.txt passe avant (le délai n'est jamais plus court), de même que
le plafond par hôte ; sans l'option (le défaut) robots.txt n'est pas lu. Le `Retry-After`, le ralentissement sur 429 et 503
et l'attente après un blocage restent ceux de `DebitHote`, **toujours actifs**.

`robots.txt` (décision du 05/12) : ignoré par défaut, comme Scrapling et Crawl4AI. `--robots` ou `robots: {respecter: true}`
dans la recette l'applique (pages interdites, `Crawl-delay` strict dès la première requête). La ligne « Cible » du rapport dit
lequel des deux s'est produit et, avec `--robots`, le groupe retenu, les règles qui touchent l'adresse et le `Crawl-delay`.

Pages de défi (décision du 05/12 : tout est actif par défaut, les options servent à désactiver) : une page de défi recommande
`navigateur` ; le plan essaie la méthode M7 (Chrome qui clique la case du défi), puis M8 avec `--identite NOM` (Chrome à
identité persistante). `--defis non` (ou `--sans-defis`, ou `resoudre_defis: false` dans la recette) coupe ce passage : la
commande s'arrête alors avec un message qui nomme l'option. `--defis oui` le rend explicite.

Pendant l'essai, une page déjà lue (profil, méthode précédente, fabrique) n'est pas redemandée au site
(`plan.lectures_gardees_en_memoire`).

## La demande en champs

- Les articles, les verbes d'entrée (« donne-moi », « extraire »…) et « de chaque annonce » sont absorbés ; « chaque annonce »
  donne la collection de sortie (`annonces`).
- Séparateurs : virgule, point-virgule, « et », « ainsi que ». `(facultatif)`, « si possible », « éventuellement » : champ
  facultatif.
- Vocabulaire (`lexique.CONCEPTS`, **français et anglais**, un tableau de synonymes par type, sans modèle de langue) :
  nombre : `prix` (tarif, montant, price, cost…), `loyer`, `surface` (superficie, area, m2), `note` (rating, score,
  étoiles) ; entier : `pieces`, `chambres`, `population`, `annee` (year) ; adresse : `lien` (url, link, href…), `image`
  (photo, vignette, thumbnail…) ; texte : `titre` (title, intitulé…), `nom` (name), `description`, `reference` (sku, id…),
  `ville` (city), `pays`, `region`, `code_postal`, `adresse_postale`, `date`, `auteur` (author), `categorie`,
  `etiquettes` (tags, mots-clés : une liste), `texte` (citation, quote), `capitale`, `marque`, `couleur`, `stock`,
  `telephone`, `email`. Le même tableau donne, au repérage, les mots qu'un site écrit dans ses classes pour ce champ.
- **Un mot inconnu** devient un champ texte, et la commande le dit (« n'est pas dans le vocabulaire »).
- **Un mot ambigu** (`adresse`, `taille`, `numero`) **n'est jamais deviné** : la commande s'arrête (code 2) avec les deux
  lectures. Écrire « adresse web » ou « adresse postale ».

## Les méthodes fabriquées

| Méthode retenue | Recette écrite |
|---|---|
| M1, M2 (API GET) | type `reponse: json`, `json: {bloc: reponse, elements: <chemin de la liste>}` ; M2 ajoute l'hôte de l'API à `hotes` |
| M4 (JSON embarqué) | `json: {bloc: <next_data, ld+json…>, elements: <chemin>}` ; le tableau est celui qui porte le plus de champs demandés (jamais le premier ni le plus long), les champs se lisent à plat, imbriqués (`location.city`) ou en liste (`price[0]`) ; sans lien « page suivante », la suite `page=N` est lue dans le bloc (`max_pages`, `total`) et prouvée sur la page 2 |
| M5 (sitemap) | départ `sitemap:`, un type `fiche`, un enregistrement par fiche |
| M6 (HTML servi) | blocs répétés (`similaires`), liens « page suivante » suivis |
| M7 (page rendue par Chrome) | comme M6, avec `moteur: navigateur` et `requis` (le bloc répété) ; demande `--navigateur` |
| M9 (liste puis fiches) | deux types de page, `liste` et `fiche` (voir « Liste puis fiches ») |

M3 (API en POST JSON) rejoue le corps relevé ; si une de ses valeurs porte la page (`after`, `cursor`, `page`, `offset`) et que
la réponse donne la suite, la recette l'écrit (`post.variable`, voir `docs/recettes.md`). M8 (navigateur à identité) **n'est pas
fabriquée** : la commande s'arrête et dit pourquoi. M7 sans
`--navigateur` s'arrête aussi, et le dit (« ajoute --navigateur ») ; sauf si la page charge ses lots par htmx et que le lot
se lit en HTTP avec les en-têtes de la page : la recette est alors en HTTP (voir « Lots htmx »).

### Lots htmx et en-têtes de recette

Une page qui charge la suite par `hx-get` (défilement infini, bouton) annonce l'adresse du lot et les en-têtes qu'elle envoie
(`hx-headers`). Le profil les relève, essaie le lot sans en-tête puis avec (et avec le `referer` de la page), retire un à un
ceux dont le lot se passe et retrouve l'origine de chaque valeur gardée dans la page de départ : un jeton est relevé à chaque
passe (`entetes: {x-secret-token: {script: appData, cle: …}}`), jamais écrit. Le type `lot` porte `suite` (numéro de page) et
`statuts_de_fin: [403, 404]` ; l'étape 5 dit chaque en-tête nécessaire et d'où il vient, jamais sa valeur. Un en-tête
d'identification d'un compte n'est jamais relevé ni rejoué. Voir « En-têtes de recette » dans `docs/recettes.md`.

Les appels `fetch` et XHR d'une page se traitent pareil (avec `--navigateur`, Chrome relève les en-têtes de requête que le
script de la page ajoute) : l'API refusée sans en-tête est essayée avec ceux de la page, seuls les nécessaires sont gardés
et leur origine dans la page est écrite (`entetes` avec `adresse`), jamais la valeur du jeton.

### Transport et concurrence

L'étape 3 dit le transport choisi (`Transport nu (…)` ou `empreinte (…)`, avec la raison) et la recette l'écrit
(`transport:`). `nu` seulement si le profil ne voit aucun signe de protection ; au premier refus pendant la récolte,
l'hôte monte à l'empreinte et le rapport le dit (`monté de nu à empreinte …`). `--concurrence` sans valeur est **automatique** :
6 pages à la fois quand le transport nu est prouvé (moteur `http`), 1 sinon ; `--concurrence N` l'emporte. Les lignes
`Requêtes …` et `Durée par étape …` du rapport disent combien de requêtes sont parties (profil, essai, récolte) et le temps de
chaque étape.

### Liste puis fiches (M9)

Code : `src/wisp/liste_fiches.py` (partagé par l'essai et la recette), `fabrique._liste_puis_fiches`.

1. Les liens des fiches sont ceux des **blocs répétés** de la liste (`reperage`, champ `lien`) ; le sélecteur des liens est
   relu sur la page et doit retrouver exactement les adresses des blocs (sinon la commande s'arrête : recette infidèle).
   L'adresse des fiches est écrite en motif (`^/catalogue/[^/]+/index\.html$` : un nom qui change devient `[^/]+`, une
   suite de chiffres `\d+`). Trois fiches au plus sont ouvertes pour l'échantillon.
2. Chaque champ demandé est cherché **dans les blocs de la liste et dans les fiches** (le même repérage) et pris là où la
   confiance est la plus haute ; à égalité, dans la fiche. L'endroit est écrit dans la recette et à l'écran
   (`[lu dans la liste]`, `[lu dans la fiche]`). Un champ introuvable aux deux endroits reste vide, la raison est dite.
3. La recette a un type `liste` (les liens des fiches, la page suivante, et les champs pris dans la liste) et un type `fiche`.
   Les deux écrivent dans la même collection avec la clé `lien` et `fusion: true` : la fiche **complète** la ligne de la
   liste au lieu de la remplacer, et une valeur vide n'efface jamais une valeur lue (`docs/recettes.md`). Quand toute la
   demande est dans la fiche, la liste ne porte que les liens (pas de `fusion`). Le champ `lien` est toujours écrit : c'est la
   clé qui rassemble les deux lectures.
4. À l'essai (`plan.essayer`), M9 est essayée après M6 : elle ne l'est que si la liste seule ne donne pas les champs.

Limites dites : le lien d'une fiche qui redirige ailleurs (clé de la liste ≠ adresse de la fiche) donnerait deux lignes ;
une liste dont les liens sont lus dans un autre attribut que `href` n'est pas suivie.

### Page rendue par Chrome (M7)

Quand le profil dit que la page n'est pas lisible en HTTP, l'essai la lit rendue (`--navigateur`) avec le même repérage et
la recette utilise `moteur: navigateur` (`requis` : le bloc répété, pour reconnaître une page où le JavaScript n'est pas
passé). Une liste qui arrive par lots est lue en entier : si la page rendue n'a pas de lien « page suivante », la
fabrique essaie le bouton « voir plus » reconnu, puis le défilement (3 lots d'essai), et écrit `chargement` dans la recette
quand des éléments de plus arrivent (voir « Défilement infini et bouton « voir plus » » dans `docs/recettes.md`) ; sinon elle
dit que seule la page rendue est lue. Un site dont la page appelle une API ou porte un bloc JSON passe avant (M4, M1, M2 :
moins chers), et la suite d'une API paginée (page, décalage, curseur) est reconnue, vérifiée sur la page suivante puis
écrite (`suite`, « Pagination d'une API » dans `docs/recettes.md`) ; M7 n'est retenue que si rien de cela ne donne les
champs.

Règles de la fabrique : un champ que la source ne donne pas **n'est pas écrit** (avertissement et commentaire
`# Repérage : « champ » non lu : <raison>` dans la recette) ; un corps POST n'est jamais inventé ; la suite d'une API n'est écrite
que vérifiée sur la page suivante ; la recette est relue sur ses pages modèles avec les seuils du plan, et n'est pas rendue si elle
ne les passe pas. Les pages modèles coûtent quelques requêtes de plus (`pages lues pour écrire`).

## Le repérage des champs (HTML et JSON), sans que la page porte le nom du champ

Code : `src/wisp/reperage.py`, tableau de mots : `src/wisp/lexique.py`. Le même repérage sert à l'**essai** (`plan`) et à la
**recette** (`fabrique`) : ils lisent donc pareil.

1. **Blocs répétés** (`blocs_repetes`) : frères de même forme, ou éléments de même balise et de même classe n'importe où dans
   la page ; le groupe qui porte le plus de contenu ; le plus fin quand un bloc en contient d'autres (la ligne de trois pays
   n'est pas le pays). **Un bloc sans contenu n'est pas un élément** (aucune cellule : un squelette de chargement, des `div`
   vides, viagogo 17/12 : 68 blocs dont 28 squelettes → 40 blocs, `titre` 59 % → 100 %, `date` 0 % → 100 % après le
   motif ci-dessous). Sans bloc, la page est une fiche (une ligne par page, les champs cherchés sur plusieurs fiches).
   **Le groupe des champs est essayé au-delà des six premiers** (viagogo, page d'événements, 17/12) : quand les blocs
   ordinaires ne donnent pas tous les champs, les groupes candidats sont essayés par score décroissant — les **douze**
   premiers (`GROUPES_ESSAYES`), pas six : sur la page d'événements, les six premiers sont des conteneurs de mise en page
   et un groupe qui partage une classe générique (il ne lit qu'un titre), et le groupe des 9 cartes d'événement
   (`li`, `a`) est au rang 9 : `date` 0 % → 100 % (`time @datetime`), 15 blocs → 9 lignes, complétude 25 % → 50 %.
   **Une classe écrite deux fois dans `class` est une seule classe** (`class="a b a"` : `class` est un ensemble de jetons) :
   sur la page de billets de Viagogo (18/12, `…/U2-Billets/E-162353257`), `bway-jQrWBx` en double sur chaque carte
   rangeait la carte deux fois dans le groupe de même classe → 20 blocs pour 10 cartes, 20 lignes pour 10 ; sans doublon
   (`_classes`) : 10 blocs, 10 lignes, `titre` 100 %, `prix` 100 %.
2. **Candidats** : dans un bloc, chaque élément et chaque source (texte, `href`, `title`, `src`, `content`, `datetime`,
   `data-*`, mot de classe) ; le sélecteur relatif au bloc est le plus court qui désigne l'élément seul
   (`p.price_color`, `h3 a`), sans classes de mise en page (`col-2`). Il est relu dans 40 blocs au plus.
3. **Note** par type de champ : prix (motif monétaire ou indice, jamais un conteneur ni un prix barré `old/barre/was`),
   surface (unité m², indice), nombre (indice ou unité de compte : pièces, chambres), titre (h1 à h4, attribut `title`
   plus complet que le texte coupé « … »), lien (adresse propre à chaque bloc, autour du titre), image, date (motif, balise
   `time`), note (nombre, `4,5/5`, ou mot de classe « star-rating Three » avec table), texte (indice), liste (`a.tag`
   répété : `tous: true`). Le motif d'une date (`_DATE`, 17/12) lit aussi les formes d'une carte de billetterie : une
   **plage** (« 05 May 2027 - 09 May 2027 », « 18 Dec - 28 Dec »), le **jour de la semaine** devant (« Tue, 16 Mar »),
   l'heure après un point médian (« Fri, 02 Apr • 18:00 ») et un **mois nommé** en français ou en anglais, l'année
   facultative — un mot quelconque n'est pas un mois (« 3 chambres » reste une phrase : viagogo, 17/12). Les indices (`itemprop` 1,0 ; classe 0,85 ; `id`, `data-*` 0,7) viennent du lexique, comparés par
   jeton (`price_color` = price + color).
4. **Confiance et refus** : score de 0 à 1 et raison écrits dans la recette et à l'écran (`repérage : « prix » lu par
   p.price_color (confiance 1.00 : motif monétaire, classe « price_color »)`). **Sous 0,60** (`SEUIL_CONFIANCE`), ou quand deux
   candidats typés (prix, nombre, date) sont à moins de 0,08 l'un de l'autre avec des valeurs différentes, le champ reste
   **vide** et la raison est dite. Les seuils sont écrits dans le code, jamais ajustés après une mesure.
   **Cause dite même avec la structure** (17/12, billetweb) : quand la structure lit une partie des champs, les champs que
   ni elle ni le repérage HTML ne lisent gardent leur raison dans le journal (`; champs non lus : date : ambigu : …`) ; un
   `prix` sans un seul candidat et sans aucun symbole monétaire ni devise dans le texte visible (un `$` dans un script,
   « Europe/Paris » dans un texte : pas un prix) dit « aucun symbole monétaire (€, $, £…) ni devise dans le texte de la
   page : le prix n'est pas dans le HTML ».
5. **JSON** (API, `var data`, `ld+json`) : la clé est celle du champ ou son synonyme d'une autre langue (`title` pour
   « titre », `text` pour « texte »), s'il n'y en a qu'une ; un objet est lu par une sous-clé de texte (`author.name`), une
   liste seulement pour un champ qui en attend une (`tags[*]`). Deux clés possibles : aucune n'est devinée.
   **Champs imbriqués** (16/12) : un champ que l'élément ne porte pas à plat se cherche dans **un objet que le lexique
   désigne** comme son lieu (`venue` pour « lieu », `location` pour « ville » : `venue.name`, `venue.city`), puis dans
   les **listes d'objets** qu'il porte — le premier élément de la liste porte la clé du champ par son nom ou son
   concept (`tickets[0].priceFrom` : le `priceTo`, écarté par le lexique, n'est pas le prix). Une seule liste
   candidate, sinon rien ; un `name` n'est jamais un titre par le nom (`name` est un indice faible du `titre`, un mot
   direct du `nom`), et `timeZoneInfoId` n'est jamais une date. Le jeton `id` écarte une clé d'un texte :
   `primary_venue_id` n'est pas le lieu (Eventbrite, 17/12/2026 : `primary_venue.name` est lu, comme `venue.name` de
   Live Nation). Mesure sur la réponse réelle de l'API Live Nation
   (`docs/essais/champs-imbriques-2026-12-16.md`) : avant, la liste choisie était celle des villes des agrégations (64)
   et la complétude 25 % ; après, `documents` (20 événements), `lieu`, `ville` et 90 % des `prix` lus, 47,5 %
   (`titre` et `date` restent vides : la raison est dite).
   **Un vide n'est pas une valeur** (17/12) : une clé dont tous les exemples sont vides (`""`, `null`) n'est pas une
   candidate (`curfewTime`, `doorTime`, `showTime` de l'API Live Nation), et un fuseau horaire n'est pas une date
   (`ianaTimeZone` : le jeton `time` de `TimeZone` ne la désigne pas ; `contre` du concept `date`) ; les six clés de
   date qui restent (`announceDateUtc`, `eventDate`, `eventDateUtc`, `eventDateTo`, `eventDateToUtc`,
   `eventSortDateUtc`) sont à égalité : aucune n'est devinée. **La cause est dite** quand un champ JSON n'est pas lu
   (`fabrique._champs_json` → `plan.cause_non_lu_json`) : `aucune clé du concept dans le JSON (« title »…) ; indice
   faible seulement (« name ») : rien n'est deviné`, ou `6 clés du concept à égalité (« … » …) : aucune n'est devinée`.
   Décision humaine : le `name` d'un objet d'API comme titre, et laquelle des six clés de date
   (`docs/essais/livenation-titre-date-2026-12-17.md`).
   **Une adresse n'est pas un texte** (18/12, Viagogo) : une clé candidate d'un champ `texte` dont toutes les
   valeurs d'exemple sont des adresses (`http…`, `www.`, `/…`) est écartée (`cityUrl`, `venueUrl`) ; et à égalité
   de jetons, une clé qui porte un mot proche du concept (`location` de `formattedVenueLocation`) n'est pas
   préférée à une clé qui n'en porte pas (`venueName`). Le départage par une clé `…Name` a été essayé puis annulé
   (`brand_name` l'emportait sur `brand_owner`). Mesure hors ligne sur la réponse gardée du POST
   `GetPerformerSeoTableRows` (`docs/essais/viagogo-champs-2026-12-18.md`) : `ville` 100 % → 0 % (lue par
   `cityUrl`, une adresse), `lieu` 0 % (trois clés à égalité) → 100 % (`venueName`), `date` et `lien` 100 %,
   `titre` et `prix` 0 %.
   **Sections réunies** (17/12) : quand une liste d'objets est une liste de **sections** qui portent chacune une liste
   d'objets sous la même clé (`buckets[*].events`, Eventbrite), les listes des sections sont réunies en une seule
   (`plan.listes_des_sections`, au moins deux sections) : les 68 événements d'Eventbrite sont choisis ensemble au lieu
   d'un seul bucket de 8 ; la recette écrit le chemin `buckets[*].events[*]` (`fabrique._chemins_de_listes`), que
   `json_embarque.evaluer` lit en entier. Une seule section portant sa liste n'est pas aplatie (elle est déjà lue
   comme une liste à part).

## Le banc des sites d'entraînement réels

`uv run python scripts/banc_sites_reels.py` (une passe par site, rythme par défaut de la commande (`rapide`), 3 s entre deux sites) : pour chacun des 6
sites d'entraînement de `exemples/` (books, quotes, scrapethissite pays et Oscars, quotes en JavaScript, web-scraping.dev), la
recette écrite à la main donne la sortie de référence, `wisp "<demande en langage simple>" <adresse>` donne la sienne, et les
deux sont comparées champ par champ (clé d'appariement par site). Rapport : `docs/essais/sites-reels-AAAA-MM-JJ.md` (complétude,
exactitude, rappel, méthode, temps, pages). Ces sites sont les **seules adresses extérieures permises**. Critère : complétude
≥ 90 %, exactitude ≥ 95 % et rappel ≥ 95 % (un site qui passe les trois est « tenu »). Sites de la liste puis des fiches (M9) et de
la page rendue (M7) : books (UPC, stock, description), web-scraping.dev (produits puis fiche), les avis de web-scraping.dev et
quotes.toscrape.com/scroll. Les pages utilisées par les tests unitaires (aucun réseau) sont dans
`tests/pages_reelles/` (`scripts/enregistrer_pages_reelles.py` les renouvelle, robots.txt respecté).

## Quand le site change : `--reparer`

Voir `docs/reparation.md` : `wisp "<demande>" <adresse> --sortie <dossier> --reparer` reprend la recette déjà écrite,
relit l'échantillon d'aujourd'hui, relocalise les champs cassés par leur signature (ou refait l'essai du plan), garde
l'ancienne recette (`recette.v1.yaml`) et ne devine aucune valeur.

## Le registre des cibles

`autorisations.yaml` à la racine (emplacement réglable par `WISP_AUTORISATIONS` ; **absent du dépôt**, un fichier absent ou
vide = aucun hôte) : une ligne par hôte, `hote` et `autorisation` (le texte de l'accord, sa date, sa référence). Le texte est
repris dans la recette. Ce registre est **à part** de `experiences/sites-autorises.yaml` (hôtes où l'exploration est permise,
qui reste vide) : être autorisé à récolter ne donne aucun droit d'explorer. Code : `wisp.autorisations`.

Sans ligne pour l'hôte : `--autorisation « … »` (pour cette commande seulement, rien n'est enregistré), ou, avec un terminal
et sans `--oui`, la commande pose **une** question (le texte de l'accord). Avec `--oui` ou sans terminal : arrêt.

## Le banc

`uv run python -m pytest tests/test_boucle_banc.py -q -s` : sur les 10 sites factices de M1, M2, M4, M5 et M6
(`tests/banc_methodes.py`), la commande entière produit les mêmes lignes que la recette écrite à la main
(`tests/banc_recettes.py`, textes sans aucun code de fabrication). Le taux s'affiche. `tests/test_fabrique_banc.py` fait la même
comparaison sans la commande (fabrique seule). Seule valeur écartée de la comparaison : `_vu_le`, l'heure de lecture.
