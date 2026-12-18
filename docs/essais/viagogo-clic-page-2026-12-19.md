# Viagogo — page d'événements : le clic « Page suivante » bloqué par le bandeau de cookies, et un `ProfilePage` dans le `ld+json` qui casse la liste (19/12/2026, core, cycle `t_e668b2cd`)

Suite de `docs/essais/viagogo-ldjson-multiples-2026-12-18.md` (carte `t_41aa9c80`). Une lecture
publique **une fois** de la page d'événements `https://www.viagogo.fr/Billets-de-concert/Pop-Rock/U2-Billets`
(Chrome M7, robots.txt respecté, autorisation écrite, proxy `http://192.168.1.201:8888`), puis **un seul
clic** demandé sur le bouton de page de la variante servie, et mesure hors ligne sur la page gardée
(`ecosysteme-hermes/cache/viagogo-clic-variante-2026-12-19/` : `avant.html`, `apres-clic.html`,
`sonde.json`, `sonde.txt`, `sonde_ldjson_liste.py`, `mesure-avant.txt`, `mesure-apres.txt`).

## 1. Lecture publique (19/12 00:10)

- robots.txt 200, 13 594 o, sortie direct, aucun `Crawl-delay`, chemin permis ; cible : ligne de commande.
- page **200**, **217 461 o** (moteur 41,2 s avec le clic) ; **variante numérotée** encore une fois :
  9 cartes `li.performerEventGridListItem__listItem`, `button[aria-label="Page suivante"]` 1
  (`aria-disabled: false`), `button[aria-label="Page précédente"]` 1 (`aria-disabled: true`), 5 boutons
  numérotés (`restGrid-1` à `restGrid-4`, puis un bouton « 10 » (`restGrid-` suivi de `10`)), `button[data-testid="restGrid-see-more"]`
  **0**, « 60 événements dans tous les lieux » présent ; aucune redirection
  (`https://www.viagogo.fr/Billets-de-concert/Pop-Rock/U2-Billets`).
- Cartes : 9 titres `h3` « U2 », 9 dates `time @datetime` (2027-05-05 … 2027-05-09 et 2027-02-23 … 2027-03-12).

### Le clic demandé n'est pas fait : le bandeau de cookies intercepte le pointeur

Le clic sur `button[aria-label="Page suivante"]` **échoue après 5 s** :

```
clic non fait : TimeoutError: Locator.click: Timeout 5000ms exceeded.
  - waiting for locator('button[aria-label="Page suivante"]').first
    - locator resolved to <button type="button" aria-disabled="false" aria-label="Page suivante" …>
  - attempting click action
    - element is visible, enabled and stable
    - scrolling into view if needed
    - done scrolling
    - <div class="sc-4ry64e-5 iuzIPN"></div> from <div data-testid="cookie-compliance-banner">…</div>
      subtree intercepts pointer events
```

Le bandeau `div[data-testid="cookie-compliance-banner"]` (présent aussi dans les pages gardées des
essais précédents du 18/12, jamais refusé) porte deux boutons seulement : `Tout autoriser`
(`button[data-testid="cookie-compliance-allow-all-button"]`) et `Gérer les préférences` — **aucun
« Tout refuser » ni « Continuer sans accepter »** ; `#onetrust-consent-sdk` **0** (ce n'est pas
OneTrust). Le texte dit : « En cliquant sur "Tout autoriser", vous acceptez l'utilisation de
cookies … Dans le cas contraire, nous n'utiliserons que les cookies strictement nécessaires. »

`moteur.DriverWisp.cliquer_une_fois` ne connaît que le bandeau OneTrust
(`defi_onetrust.est_banniere` = `#onetrust-consent-sdk`) : il n'y en a pas ici, aucun refus n'est
tenté, le clic de Playwright se heurte au bandeau. Conséquence mesurée : **clic non fait**, page
inchangée (9 cartes, 5 numéros, « Page précédente » toujours `aria-disabled: true`, adresse
inchangée), **aucune nouvelle réponse** après le clic (`autres_hotes` 0, 4 réponses avant) et rien ne
dit ce que le clic de « Page suivante » apporterait. Le sort du clic demandé par la commande le
15:06 n'est plus non mesuré : il est **bloqué par ce bandeau**, pas par le bouton.

### Réponses relevées (avant le clic)

`DriverWisp.releve_json` : 4 réponses sur le site (aucune valeur de cookie ni de jeton écrite) :

- `POST ?method=GetPerformerSeoTableRows` → 200, `application/json`, 14 021 o, 20 éléments à
  `performerEventTableRows[*]`, 1 en-tête ajouté par la page : `x-csrf-token` (corps 0 o) ;
- `POST ?method=GetCarouselItems&topLevelCategoryId=3&categoryId=11881&recentlyViewedCarousel=true`
  → 200, `application/json`, 15 625 o, 6 éléments à `altPerformersCarousel[*]` ;
- `POST https://www.viagogo.fr/jsa/v1/events` → 200, 43 o, corps 839 o ;
- `POST https://crowdcontrol.viagogo.fr/d6631957--js/` → 200, 231 o, corps 6 753 o ;
- `autres_hotes` : 14.

## 2. Le `ld+json` de la page du 19/12 : 12 objets, `ProfilePage` en trop dans `NON_BIENS`

La page porte **3 scripts `ld+json`** : `BreadcrumbList`, `ProfilePage`, puis une **liste de 10
`MusicEvent`** (le dernier script est un tableau). `json_embarque.lire_bloc(html, "ld+json")` rendait
`[BreadcrumbList, ProfilePage, MusicEvent ×10]` (12 objets, `ecartes` vide) ; le 18/12 les trois
scripts étaient `[MusicEvent, WebSite, Organization]`.

`fiches_structurees.NON_BIENS` écartait `WebSite`, `WebPage`, `BreadcrumbList`… mais **pas
`ProfilePage`** (type schema.org de page, comme `WebPage`). `plan._liste_du_meme_type` voyait donc
deux types restants (`ProfilePage` et `MusicEvent`) : sa règle « un seul `@type` » rendait `[]` —
**`plan._meilleure_liste` ne trouvait plus aucune liste** :

| Mesure hors ligne (page du 19/12, aucun réseau) | avant | après |
|---|---|---|
| `_meilleure_liste` (titre, date, lieu, prix) | **0 ligne** | **10 lignes** `MusicEvent` |
| lignes (`_lignes_json`, max 20) | 0 | 10 (`date` = `startDate`, `titre`/`lieu`/`prix` vides) |
| `date` / `titre` / `lieu` / `prix` | 0 % / 0 % / 0 % / 0 % | **100 %** / 0 % / 0 % / 0 % |
| jugement `_juger` | 0,0 (« aucun enregistrement lu ») | **0,25** (« lieu 0% : champ trop vide ») |
| essai M4 | rejetée, 0 enregistrement | **retenue M4**, 10 enregistrements, 25 % |
| `fabrique._chemin_de_la_liste` | `Infabricable` (« aucune liste d'objets… ») | `[@type=MusicEvent]` |

**Changement isolé** : `src/wisp/fiches_structurees.py`, `NON_BIENS` reçoit `"ProfilePage"` (comme
`WebPage`, avec sa docstring). Aucun seuil changé, aucune clé de champ changée : `name` reste écarté
de `titre` (décision `t_aa82dc0c`), `location.name` et `offers.price` restent hors de `plan.chemin_json`
(décision `t_3a50cc96`) ; `ville` se lit à deux niveaux
(`location.address.addressLocality`), `date` = `startDate`, `lien` = `url`. Sur cette page,
`offers.price` est un **texte à virgule** (`"74,82"`, `"138,01"`…), pas un nombre : même avec la
décision de `t_3a50cc96`, il faudra dire comment le lire.

Avec ce correctif, M4 reste à 0,25 et HTML M7 à 0,50 (9 cartes : `titre` 100 %, `date` 100 %,
`lieu` 0 %, `prix` 0 %) → **M7 reste retenue**, aucun changement du plan complet.

- **Autres constats (aucun changement)** : `fiches_structurees.chercher` sur cette page rend
  `Structure('ld+json', 'MusicEvent', {'titre': 'name', 'prix': 'offers.price', 'ville':
  'location.address.addressLocality'})` et 1 ligne ; `chemin_json` sur un `MusicEvent` :
  `date` `startDate`, `ville` `location.address.addressLocality`, `lien` `url`, `titre`/`lieu`/`prix`
  `None`.

## 3. Cartes de suite

- **Carte neuve (core)** : « Wisp : Viagogo — le bandeau de cookies
  (`[data-testid="cookie-compliance-banner"]`) intercepte le clic sur « Page suivante » (TimeoutError
  5 s) — refuser le consentement par « Gérer les préférences » (jamais « Tout autoriser »), puis
  mesurer le clic » : mesure d'abord (une page, un clic « Gérer les préférences », ce que le menu
  montre), puis changement isolé dans `defis/` + `moteur.py` (`cliquer_une_fois` / `_resoudre_defis`),
  tests sur faux site local, aucun seuil changé.
- **Après ce clic seulement** : décider si Wisp suit une pagination par bouton (`<button>`, aucun
  `href`) — `sans_recette.lien_page_suivante` ne lit que les liens `<a href>` ; le clic de page
  suivante (état remplacé ou ajouté, arrêt) est une décision de produit, non prise ici.
- Décisions déjà ouvertes, inchangées : `t_3a50cc96` (`location.name`, `offers.price`),
  `t_aa82dc0c` (`name` comme titre, la date), `t_5599f546` (les 60 événements par l'API),
  `t_ff0c05fa` (le cookie `datadome` du Chrome).

## 4. Non mesuré

- Ce que le clic sur « Page suivante » déclenche (cartes de la page 2, adresse, appels d'API) : le
  clic est bloqué par le bandeau.
- Ce que montre « Gérer les préférences » (un bouton « Tout refuser » ? des cases ?) : aucun clic.
- La cause de la variante servie (déploiement, A/B, cache d'edge) ; trois lectures publiques du
  18/12 (15:06, 15:17, 22:50) et celle du 19/12 00:10 ont reçu la variante numérotée.
- Ce que donnent les fiches `E-…` de la liste (aucune page gardée ici : l'essai M4 hors ligne n'a pas
  de fiche à lire, il dit « aucune des 6 fiches essayées ne se lit avec un bloc ld+json »).

## 5. Fichiers et vérification

- `src/wisp/fiches_structurees.py` (`NON_BIENS` : `ProfilePage`), `tests/test_ldjson_a_plusieurs_objets.py`
  (+2 tests : `test_une_page_de_profil_ne_casse_plus_la_liste_d_evenements`,
  `test_la_page_de_profil_seule_n_est_pas_une_liste_d_enregistrements` ; 10 verts, 0,28 s ; les 2 neufs
  échouent sur `HEAD` `7f9e617`).
- Sélection 8 fichiers (fiches structurées, fiches JSON, clé JSON imbriquée, M9 formes bout en bout,
  nextdata, fiches banc, fabrique banc, plan banc) : **141 verts** (24,21 s, `-n 4`).
- `ruff check`, `ruff format --check` (502 fichiers), `pyright` : 0 erreur.
- Hors dépôt (SSD, non gardé) : `ecosysteme-hermes/cache/viagogo-clic-variante-2026-12-19/` —
  `sonde_clic_variante.py`, `sonde.json`, `sonde.txt`, `avant.html`, `apres-clic.html`,
  `sonde_ldjson_liste.py`, `mesure-avant.txt`, `mesure-apres.txt`.
- Docs : ce rapport, `notes/ia/journal.md`, `PROGRESSION.md` de l'écosystème. Aucun `git push`.
