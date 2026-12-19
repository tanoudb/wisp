# Viagogo — le clic « Afficher plus » (`button[data-testid="restGrid-see-more"]`) mesuré : +50 puis +4 cartes, 63 cartes pour 60 événements, bouton disparu (19/12/2026, core, carte `t_e6785a56`)

Suite de `docs/essais/viagogo-cookies-refus-2026-12-19.md` § 1 et des cartes `t_4d51fcfb`, `t_6d4f7626` : le clic
« Afficher plus » de la page d'événements Viagogo (`https://www.viagogo.fr/Billets-de-concert/Pop-Rock/U2-Billets`) n'avait
jamais été joué. Mesures publiques **une page par passe** (Chrome M7, robots.txt 200 permis, 13 594 o, aucun `Crawl-delay`,
autorisation écrite sur la ligne de commande, proxy `http://192.168.1.201:8888`), hors dépôt dans
`ecosysteme-hermes/cache/viagogo-clic-afficher-plus-2026-12-19/` (`sonde_clic_afficher_plus.py`, `sonde.json`, `sonde.txt`,
`sortie.txt`, `avant.html`, `lot-1.html`, `lot-2.html`, `apres-code.html`, captures `lot-1.png`, `lot-2.png`,
`apres-code.png`). Le bandeau de cookies est refusé par le code (`defis/bandeau_cookies.py` + `moteur._resoudre_defis` /
`cliquer_une_fois` : « Gérer les préférences » puis « Tout rejeter »), `defis_resolus` = `["bandeau_cookies"]` ; « Tout
autoriser » n'est jamais cliqué. Aucun seuil changé, aucune valeur devinée, aucun `git push`.

## 1. La variante servie est « Afficher plus » (19/12 ~04:53–04:55, deux passes)

Les deux passes reçoivent la **variante « Afficher plus »** :

- page 200, **195 861 o** (passe 2 avant le clic) / **468 846 o** (passe 1 après les clics) ;
- **9 cartes** `li.performerEventGridListItem__listItem` : **3** cartes dans `ul.localEventsBlock__list` (bloc « Le plus
  proche de Parmain », étiquette `stickyEventsHeader__tagLabel` **3**) et **6** cartes dans une autre `ul` (la liste
  principale) ; **9 identifiants `E-` distincts**, 9 dates distinctes ;
- **un seul bouton** `button[data-testid="restGrid-see-more"]` (`aria-disabled="false"`, texte « **Afficher plus** ») ;
  aucun bouton numéroté (`restGrid-1`… : il n'y a que `restGrid-see-more`), **aucune** « Page suivante » ni « Page
  précédente » ;
- l'adresse est celle de la page, sans `restPage` ; `link[rel=canonical]` sans requête ;
- **« 60 événements dans tous les lieux » n'est pas dans cette variante** (0 occurrence) : on lit à la place un `h5`
  « **Tous les lieux de l'événement** » avec l'étiquette `stickyEventsHeader__tagLabel` « **60** », et un `h5` « **Le plus
  proche de Parmain** » avec l'étiquette « **3** » ; le `ul` n'a pas `data-testid="restGrid"` (le testid
  `restGrid-see-more` est celui du bouton) ; titre de la page : « Billets U2 | Places de Concert U2 2027 - viagogo », `h1`
  « Billets pour U2 ». Le « 60 » **ne change pas** après les lots (60 avant, 60 après le lot 1, 60 après le lot 2) ;
  la variante numérotée, elle, portait `h2` « 60 événements dans tous les lieux » (rapport du 19/12 sur le refus du bandeau).

Réponses JSON relevées **avant le clic** (passe 2, 6 réponses, `autres_hotes` 14) : `POST /jsa/v1/events` 200 43 o (×2),
`POST crowdcontrol.viagogo.fr/…` 200 231 o (×2), `POST ?method=GetPerformerSeoTableRows` 200 JSON 14 021 o, **20
éléments** `performerEventTableRows[*]` (en-tête `x-csrf-token`, corps 0 o), `POST ?method=GetCarouselItems&…` 200 JSON
15 686 o, **6 éléments** `altPerformersCarousel[*]`. Aucune réponse `restGrid.items[*]` avant le clic : les 6 cartes de la
liste principale sont dans le HTML rendu, pas dans une réponse de ce relevé.

## 2. Un clic à la fois : +50 cartes, puis +4, puis plus de bouton (passe 2)

Chaque clic passe par `moteur.cliquer_une_fois('button[data-testid="restGrid-see-more"]')` (le bandeau est déjà refusé,
`defis_resolus` reste `["bandeau_cookies"]`, `bandeau_reel` 0, `dialogue_reel` 0) ; relevé après chaque lot :

| Mesure (passe 2) | avant | après lot 1 | après lot 2 |
|---|---|---|---|
| cartes `li.performerEventGridListItem__listItem` (total DOM) | 9 | **59** (+50) | **63** (+4) |
| — bloc `localEventsBlock__list` (« Le plus proche de Parmain ») | 3 | 3 | 3 |
| — liste principale (autre `ul`) | 6 | **56** | **60** |
| identifiants `E-` distincts | 9 | 56 | **60** |
| bouton `restGrid-see-more` | 1 « Afficher plus » | **1 « Afficher tous les événements »** (`aria-disabled="false"`) | **0** |
| adresse | `…/U2-Billets` | `…/U2-Billets?restPage=2` | `…/U2-Billets?restPage=3` |
| `link[rel=canonical]` | `…/U2-Billets` | inchangé | inchangé |
| étiquette « Tous les lieux de l'événement » | 60 | 60 | 60 |
| octets de la page | 195 861 | 469 225 | 489 325 |
| nouveaux `E-` | — | 47 | 4 |
| anciens `E-` encore là / partis | — | 9 / 0 | 56 / 0 |

- **Lot 1** (19/12 04:55) : clic **fait** en 3,4 s, changement vu en **0,3 s** ; **50 cartes ajoutées** (la liste
  principale passe de 6 à 56), **aucune remplacée** (les 9 anciennes cartes sont toujours là). Le bouton reste, avec le même
  `data-testid="restGrid-see-more"` et `aria-disabled="false"`, mais son texte devient « **Afficher tous les événements** ».
  L'adresse devient `?restPage=2`. Les 50 éléments ont **47 identifiants neufs** : les 3 autres sont les 3 événements du
  bloc « Le plus proche de Parmain » (`E-162469225` 05-08, `E-162469233` 05-05, `E-162520236` 05-09), qui sont aussi dans
  la liste principale.
- **Lot 2** (19/12 04:55) : clic **fait** en 4,2 s, changement vu en **0,3 s** ; **4 cartes ajoutées** (56 → 60 dans la
  liste principale), **aucune remplacée** (les 56 anciennes sont toujours là). Le bouton **disparaît** (0 après ce lot).
  L'adresse devient `?restPage=3`.
- **Total** : **63 cartes** dans la page pour **60 événements distincts** (60 identifiants `E-`) : les 3 événements du bloc
  « Le plus proche de Parmain » sont comptés deux fois (une fois dans le bloc local, une fois dans « Tous les lieux de
  l'événement ») ; aucune carte retirée en cours de route. Les numéros, « Page suivante » et « Page précédente » restent
  absents à chaque étape.

## 3. Les réponses d'API du clic (passe 2)

- **Lot 1** : une réponse `POST https://www.viagogo.fr/Billets-de-concert/Pop-Rock/U2-Billets?gridFilterType=0&
  homeAwayFilterType=0&sortBy=0&dates=0%2Cnull%2Cnull&location=49.116%2C2.212&nearbyGridRadius=50&venueIdFilterType=0&
  eventViewType=0&round=0&opponentCategoryId=0&passLengthType=0&timeOfDayType=0&eventBooleanFilters=…&pageIndex=1&
  primaryPage=1&restPage=2&method=GetPerformerSurface&categoryId=11881&searchGuid=null&auth=null&
  paidSearchLocation=null&from=null&to=null&lat=49.116&lon=2.212&cc=FR&genreId=undefined&radiusFrom=80467&
  radiusTo=null&eventCountryType=0&seeMore=true` → **200 `application/json` 88 281 o**, **50 éléments**
  `restGrid.items[*]` (clés `eventId`, `name`, `url`, `dayOfWeek`, `formattedDate`, `formattedTime`,
  `formattedDateYear`, `formattedDateWithoutYear`), en-tête de requête `x-csrf-token` (1), **corps 0 o** (POST sans
  corps), même hôte, `autres_hotes` 0.
- **Lot 2** : même adresse avec `pageIndex=2`, `primaryPage=1`, `restPage=3` → **200 `application/json` 11 924 o**, **4
  éléments** `restGrid.items[*]`, en-tête `x-csrf-token`, corps 0 o, même hôte, `autres_hotes` 2 (réponses d'autres hôtes
  comptées, non lues).
- **Total** : `6` (liste principale à l'ouverture) `+ 50 + 4 = 60` événements distincts ; l'API du chargement est
  `GetPerformerSurface` avec `restPage`, `pageIndex` et `seeMore=true` (ce n'est pas `GetPerformerSeoTableRows`, dont la
  réponse à 20 lignes existe à part sur la page).

## 4. Le même clic par le code : `lire_charge` (passe 1, 19/12 04:54)

`MoteurNavigateur.lire_charge(ADRESSE, {"cliquer": 'button[data-testid="restGrid-see-more"]', "element":
"li.performerEventGridListItem__listItem", "lots_max": 3})` — le chemin de `fabrique._chargement_prouve` /
`chargement.charger_la_suite` :

- lecture : 53,7 s, page **200**, 468 846 o, `defis_resolus` = `["bandeau_cookies"]`, `attentes` = `[]` ;
- **`chargements`** : `[{"adresse": ADRESSE, "type": "essai", "lots": 2, "avant": 9, "elements": 63, "arret": "le bouton
  n'est plus là", "secondes": 9,7}]` — le code joue **2 lots** (9 → 59 → 63 cartes) et s'arrête parce que le bouton
  n'est plus là, **avant** `lots_max` 3 ; aucun `secondes_max` atteint ;
- état final : 63 cartes, bouton 0, « Page suivante » 0, numéros 0, adresse `?restPage=3`, canonical inchangé, bandeau 0,
  dialogue 0 ; cookies (noms seuls) : 18, dont `CookieConsent`, `_uetmsdns`, `datadome`, `wsso-session` (jamais « Tout
  autoriser ») ;
- `releve_json` de la passe : 8 réponses JSON listées (`autres_hotes` 16) — les 6 de l'ouverture (dont `GetPerformerSeoTableRows`
  20 éléments, `GetCarouselItems` 6) et les **2 réponses du clic** (88 281 o 50 éléments ; 11 924 o 4 éléments).

## 5. Ce qui n'est pas mesuré

- La cause de la variante servie (A/B, edge) : une seule page par passe, rien en boucle.
- Le corps complet des réponses JSON (seuls méthode, statut, taille, clés, liste et nombre d'éléments sont relevés) et les
  réponses des autres hôtes (16 en passe 1, 2 au lot 2 : comptées, non lues).
- Aucun code changé, aucun seuil changé, aucune décision ouverte modifiée (les cartes `t_f29de83c`, `t_5599f546`,
  `t_3a50cc96`, `t_aa82dc0c`, `t_ff0c05fa` restent telles quelles ; un commentaire de mesure est ajouté sur
  `t_5599f546` et `t_f29de83c`).

## 6. Fichiers et vérification

- Hors dépôt (SSD, non gardé) : `ecosysteme-hermes/cache/viagogo-clic-afficher-plus-2026-12-19/` — `sonde_clic_afficher_plus.py`,
  `sonde.json`, `sonde.txt`, `sortie.txt`, `avant.html`, `lot-1.html`, `lot-2.html`, `apres-code.html`, `lot-1.png`,
  `lot-2.png`, `apres-code.png`.
- Docs : ce rapport, `notes/ia/journal.md`, `PROGRESSION.md` de l'écosystème. Aucun fichier de `src/` ni de `tests/` touché
  (le chemin `chargement.charger_la_suite` et le refus du bandeau fonctionnent tels quels : `lots` 2, `arret` « le bouton
  n'est plus là »), aucun `git push`.
