# Viagogo — le bandeau de cookies refusé par « Gérer les préférences » puis « Tout rejeter », puis le clic « Page suivante » mesuré (19/12/2026, core, carte `t_00d46e48`, suite de `t_e668b2cd`)

Suite de `docs/essais/viagogo-clic-page-2026-12-19.md` : le clic sur « Page suivante » échouait (TimeoutError 5 s) parce
que le bandeau `div[data-testid="cookie-compliance-banner"]` interceptait le pointeur. Mesures publiques **une page à la
fois** sur `https://www.viagogo.fr/Billets-de-concert/Pop-Rock/U2-Billets` (Chrome M7, robots.txt 200 permis, autorisation
écrite, proxy `http://192.168.1.201:8888`), hors dépôt dans
`ecosysteme-hermes/cache/viagogo-cookies-gerer-2026-12-19/` (`sonde.json`, `sonde-tour2.json`, `sonde-tour3.json`,
`avant-clic.html`, `apres-gerer.html`, `tour2-*.html`, `tour3-*.html`, captures PNG). Jamais « Tout autoriser », aucun
seuil changé, aucune valeur devinée, aucun `git push`.

## 1. Le bandeau, et ce que montre « Gérer les préférences » (19/12 ~01:10)

Le bandeau est le même dans les deux variantes de pagination servies ce jour-là :

- **Première page reçue** (19/12 01:10) : 200, **149 853 o**, variante **« Afficher plus »** — 9 cartes,
  `button[data-testid="restGrid-see-more"]` 1, `button[aria-label="Page suivante"]` 0. La sonde s'arrête sur un sélecteur
  parsel (`:has-text()` inconnu de parsel), **avant tout clic**.
- **Deuxième page** (sonde corrigée) : 200, **172 285 o**, variante **numérotée** — 9 cartes, « Page suivante » 1 active
  (`aria-disabled: false`), « Page précédente » 1 désactivée (`aria-disabled: true`), 5 numéros (`restGrid-1`…4, « 10 »),
  `restGrid-see-more` 0.
- Dans les deux : `div[data-testid="cookie-compliance-banner"]` **1**, `#onetrust-consent-sdk` **0** (pas OneTrust), et
  **deux boutons seulement** : `Tout autoriser` (`button[data-testid="cookie-compliance-allow-all-button"]`) et
  `Gérer les préférences` (sans testid, libellé seul). Aucun « Tout refuser » ni « Continuer sans accepter » dans le bandeau.
  Texte : « En cliquant sur "Tout autoriser", vous acceptez l'utilisation de cookies … Dans le cas contraire, nous
  n'utiliserons que les cookies strictement nécessaires. » (lien vers `https://www.viagogo.com/help/cookies`).

**Clic unique sur « Gérer les préférences »** (par son libellé, dans le bandeau seulement :
`div[data-testid="cookie-compliance-banner"] button:not([data-testid="cookie-compliance-allow-all-button"]):has-text("Gérer les préférences")`,
par `moteur.cliquer_une_fois`, comme la commande) : **fait** (`cible_gerer` 1 bouton, texte « Gérer les préférences »,
testid `None`). Ce que la page montre alors (0,5 s) :

- le bandeau **disparaît** (`bandeau` 0) et un **dialogue** `div role="dialog" aria-modal="true" data-state="entering"`
  s'ouvre (`#voile` modal de base web, `[data-dialog-title]`) ; titre : « **Centre de confidentialité** » ;
- la liste de gauche : « Avis sur le droit de se désengager », « Cookies strictement nécessaires », « Cookies relatifs aux
  préférences », « Cookies d'analyse et de performance », « Cookies publicitaires » ;
- le texte à droite : « Avis sur le droit de se désengager — Vous pouvez demander à vous désinscrire de la fonctionnalité de
  "partage" … Pour soumettre une demande de désinscription, désactivez les cookies publicitaires dans la colonne de gauche. » ;
- **trois boutons** : « **Tout rejeter** » (sans testid), « **Tout autoriser** »
  (`data-testid="cookie-banner-allow-all-button"` — autre testid que celui du bandeau) et « **Confirmer les choix** »
  (sans testid) ; **aucune case à cocher** (`input[type=checkbox]` / `[role=switch]` : 0) ;
- la page sous le dialogue : 9 cartes, adresse inchangée
  (`https://www.viagogo.fr/Billets-de-concert/Pop-Rock/U2-Billets`), aucune réponse nouvelle (seule `POST /jsa/v1/events`
  200, 43 o, déjà là avant).

## 2. Le refus : « Gérer les préférences » puis « Tout rejeter » (19/12 01:27, tour 2)

Sur la même page (200, 188 336 o, variante numérotée) : « Gérer les préférences » **une fois** (0,5 s → dialogue), puis
« **Tout rejeter** » **une fois dans le dialogue seulement** (`[role="dialog"][aria-modal="true"] button:has-text("Tout rejeter")`,
`moteur.cliquer_une_fois`) :

| Mesure (sonde 2, Chrome) | avant | après « Tout rejeter » |
|---|---|---|
| bandeau `[data-testid="cookie-compliance-banner"]` | 1 | **0** |
| dialogue `[role="dialog"][aria-modal="true"]` | 0 | **0** |
| cartes `li.performerEventGridListItem__listItem` | 9 | 9 |
| adresse | `…/U2-Billets` | `…/U2-Billets` |
| cookies (noms seulement) | 16 noms (`_fbp`, `_rvt`, `datadome`, `wsso-session`…) | **+ `CookieConsent`** et `_uetmsdns` |
| pointeur au centre de « Page suivante » | bandeau (hors fenêtre avant défilement) | **`svg` dans le bouton** (`est_le_bouton_ou_dedans: true`) |

Le refus ne pose que `CookieConsent` (et `_uetmsdns`) ; aucune autre réponse, aucun autre hôte, aucune valeur de cookie
écrite. « Tout autoriser » n'est **jamais** cliqué, ni dans le bandeau (`cookie-compliance-allow-all-button`), ni dans le
dialogue (`cookie-banner-allow-all-button`), ni « Confirmer les choix ».

## 3. Changement isolé : `defis/bandeau_cookies.py` et le moteur

- `src/wisp/defis/bandeau_cookies.py` (neuf) : `est_banniere(page)` (bandeau ou son dialogue), `refuser(page, souris,
  timeout)` — « Gérer les préférences » dans le bandeau seulement (sélecteur qui **exclut** `cookie-compliance-allow-all-button`),
  attente du dialogue (au plus `TIMEOUT_S` = 10 s, `page.wait_for_timeout`, jamais `time.sleep`), 400 ms pour l'animation
  `data-state="entering"`, puis « Tout rejeter » dans le dialogue seulement ; rend `True` seulement si le dialogue s'est
  refermé ; clic borné à 5 s (`bouton.click(timeout=5_000)`). Libellés de refus : « Tout rejeter », « Tout refuser »,
  « Reject all ». Jamais un bouton du site hors du bandeau ou du dialogue (même libellé).
- `src/wisp/moteur.py` : import `bandeau_cookies as defi_bandeau_cookies` ; dans `_resoudre_defis` (après OneTrust) :
  `refuser` → `defis_resolus.append("bandeau_cookies")` et rappel de `_resoudre_defis` ; dans `cliquer_une_fois`, avant le
  clic : si le bandeau (ou son dialogue) est là, `refuser` puis 800 ms (comme OneTrust). Aucun seuil changé.
- `tests/test_bandeau_cookies.py` : 9 tests unitaires sur page factice (détection bandeau/dialogue, ordre « Gérer » →
  « Tout rejeter », bandeau déjà remplacé par le dialogue, ni bandeau ni dialogue, bouton du site hors bandeau jamais
  cliqué, bandeau sans « Gérer » → aucun clic, dialogue qui n'apparaît pas / ne se referme pas → `False`, bouton caché
  jamais cliqué, jamais « Tout autoriser » ni « Confirmer les choix », sélecteurs jamais hors portée) et 3 tests
  `integration` sur un faux site local (Chrome, `127.0.0.1`) : le bandeau plein écran **intercepte** le clic sur
  `#suivante` (`TimeoutError` Playwright, « intercepts pointer events », aucun clic compté) ; `refuser` referme bandeau et
  dialogue, `data-refus` = 1, jamais `data-autorise`, `data-site-clique`, `data-confirmer`, puis le clic `#suivante` passe
  (`page 2`) ; `MoteurDriver.lire` refuse dès le chargement (`defis_resolus` contient `bandeau_cookies`), le clic suit sans
  second refus. `banc_methodes.py` (21 sites factices) inchangé.

## 4. Mesure du clic « Page suivante » après le refus (sonde 2, puis par le code, sonde 3)

- Sonde 2 (refus joué à la main) : clic « Page suivante » **fait** (`moteur.cliquer_une_fois`), page changée
  (`changement_vu`), adresse `…/U2-Billets?restPage=2`, **9 cartes** : les 3 premières de la page 1 toujours là
  (`2027-05-05`, `05-08`, `05-09`) et **6 dates neuves** (`2027-03-14`, `03-16`, `03-23`, `03-25`, `03-27`, `03-29`,
  6 fiches `E-162353373`, `E-162353374`, `E-162406925`, `E-162452794`, `E-162457895`, `E-162598855`) ;
  « Page précédente » devient **active** (`aria-disabled: false`), « Page suivante » reste active, les numéros restent
  `restGrid-1`…4 et « 10 », `restGrid-see-more` 0 ; page 198 878 o.
- Sonde 3 (par le code : `MoteurNavigateur.depuis` + `lire` → `_resoudre_defis` refuse le bandeau, `defis_resolus` =
  `["bandeau_cookies"]`, bandeau 0, dialogue 0, lecture 37,6 s) : clic « Page suivante » **fait** en 5,5 s, changement en
  0,5 s ; page 2 : 200, 245 983 o, adresse `?restPage=2`, 9 cartes (mêmes 3 + mêmes 6 neuves), « Page précédente »
  active, numéros inchangés ; **une réponse** : `POST /Billets-de-concert/Pop-Rock/U2-Billets?…&pageIndex=1&primaryPage=1&restPage=2&method=GetPerformerSurface&categoryId=11881…`
  → 200 `application/json` **16 866 o**, **6 éléments** `restGrid.items[*]` (clés `eventId`, `name`, `url`, `dayOfWeek`,
  `formattedDate`, `formattedTime`, `formattedDateYear`, `formattedDateWithoutYear`), en-tête de requête `x-csrf-token` (1),
  corps 0 o, aucun autre hôte. En sonde 2 la même réponse faisait 15 710 o, 6 éléments `restGrid.items[*]`.
  `defis_resolus` reste `["bandeau_cookies"]` (un seul refus).
- Ce que la page 2 ne fait pas : aucune nouvelle adresse de fiche pour les 3 cartes gardées (ce sont celles de la page 1),
  `restGrid-see-more` absent, pas de changement de méthode de pagination (toujours les boutons numérotés).
- **La pagination de la page est un `<button aria-label="Page suivante">`** (aucun `<a href>`) : la recette de Wisp
  (`sans_recette.lien_page_suivante`) ne lit que les liens `<a href>`. La question « Wisp doit-il suivre une pagination par
  bouton ? » est donc une **décision de produit**, carte « Décision humaine » (voir § 6).

## 5. Fichiers et vérification

- `src/wisp/defis/bandeau_cookies.py`, `src/wisp/moteur.py` (import, `_resoudre_defis`, `cliquer_une_fois`),
  `tests/test_bandeau_cookies.py` (9 unitaires + 3 `integration`).
- `tests/test_bandeau_cookies.py` : 12 passés (33,22 s) ; sélection (`onetrust`, `defis`, `duree_defis`,
  `interaction_defis`, `pages_defi`, `banc_regles_cachees`, `bandeau_cookies`) : 126 passés (2 min 6 s) ; `ruff check`,
  `ruff format --check` (505 fichiers), `pyright` : 0 erreur.
- Suite complète `-n 12` (temporaires sur le SSD, 13 min 20) : **4 040 passés, 1 échec de limite de seconde** —
  `tests/test_fiches_par_chrome_cli.py::test_les_fiches_lues_par_chrome_sont_gardees_et_se_rejouent_hors_ligne` : les
  `_vu_le` des deux passes différaient d'une seconde (`02:58:49` au rejeu contre `02:58:48` à la lecture) sous charge ;
  **vert seul** en 65,63 s, avec `_vu_le` égaux (même seconde `03:19:31` pour `essai-1` et `essai-2` : le rejeu hors
  ligne est immédiat, il tombe normalement dans la même seconde que la fin de la lecture). Défaut de limite de seconde
  de ce test, hors du changement (le refus du bandeau n'entre pas dans ces passes).
- Hors dépôt (SSD, non gardé) : `ecosysteme-hermes/cache/viagogo-cookies-gerer-2026-12-19/` — `sonde_gerer_preferences.py`,
  `sonde_refus_et_clic.py`, `sonde_code_et_clic.py`, `sonde.json`, `sonde-tour2.json`, `sonde-tour3.json`, `sonde*.txt`,
  `avant-clic.html`, `apres-gerer.html`, `tour2-*.html`, `tour3-*.html`, captures PNG.
- Docs : ce rapport, `notes/ia/journal.md`, `PROGRESSION.md` de l'écosystème ; commentaire sur la décision ouverte
  `t_5599f546` (le clic « Page suivante » maintenant mesuré) ; carte « Décision humaine » neuve (pagination par bouton).
  Aucun `git push`.
