# Viagogo — le clic « Afficher plus » de la page d'événements : le bouton n'est plus dans la page rendue (pagination numérotée) (18/12/2026, core, carte `t_a51047b6`)

Suite de `docs/essais/viagogo-evenement-2026-12-17.md` (carte `t_e35e012c`) et du cycle `t_6ef1f078`
(`docs/essais/viagogo-bouton-testid-2026-12-18.md` : le sélecteur du bouton trouve d'abord
`data-testid` → `button[data-testid="restGrid-see-more"]`). La carte demande de mesurer si le clic sur
« Afficher plus » apporte des cartes de plus (combien par lot, combien en tout, le bouton reste-t-il après un
lot ?), hors ligne d'abord, puis par une lecture publique d'une page (`--essai --oui --robots`, autorisation,
proxy local), sans contourner aucun défi.

**Mesuré : la page rendue par Chrome le 18/12 (14:25, `200`, 236 361 o) ne porte plus de bouton « Afficher
plus »** — ni `button[data-testid="restGrid-see-more"]`, ni aucun bouton dont le texte dit « charger la
suite ». Elle porte une **pagination numérotée** (`restGrid-1` … `restGrid-4`, … `restGrid-9`, puis la page 10, « Page
suivante ») : le clic n'a donc pas pu être joué (`DriverWisp.cliquer` → `False`, 0 lot, 9 → 9 cartes). Les
questions (combien par lot, combien en tout, le bouton reste-t-il après un lot) restent **sans réponse** : il
n'y a plus de bouton à cliquer sur la page d'aujourd'hui. Aucun code ni seuil changé, aucune valeur devinée.

## 1. Hors ligne (page gardée du 17/12, aucun réseau, aucun Chrome)

`bouton.bouton_de_chargement(Selector(text=html).root)` sur
`ecosysteme-hermes/cache/viagogo-evenement-2026-12-17/pages/003-essai-M7-www.viagogo.fr.html` (194 601 o) :

| | mesure |
|---|---|
| sélecteur du bouton | `button[data-testid="restGrid-see-more"]` |
| texte du bouton | « Afficher plus » |
| éléments désignés | **1** |
| cartes d'événement (`li.performerEventGridListItem__listItem`) | **9** |

Conforme à la boucle précédente : le bouton de la page gardée porte bien `restGrid-see-more` (1 élément).
Sortie gardée : `ecosysteme-hermes/cache/viagogo-clic-2026-12-18/hors-ligne.json` (`mesure_hors_ligne.py`).

**Le rejeu hors ligne ne joue aucun clic** (`navigateur.DriverRejeu.cliquer_une_fois` lève `ValueError`,
`moteur.py` : « rejeu hors ligne : aucun clic n'est joué ») : le clic ne peut être mesuré qu'avec Chrome.

## 2. Lecture publique, une page (Chrome M7, sonde hors dépôt)

Garde d'entrée et `robots.txt` comme la commande `wisp "<demande>" <adresse> --essai --oui --robots` :
`boucle.verifier_cible` avec `--autorisation "Essai de lecture publique demandé par l'équipe (échantillon de
5 lignes, robots.txt respecté)"` (aucune ligne au registre, `experiences/sites-autorises.yaml` est vide),
`robots.txt` lu par `LecteurRobots` avant la page, `Crawl-delay` appliqué (aucun), sortie proxy
`WISP_PROXY=http://192.168.1.201:8888`, Chrome du moteur `navigateur` (`MoteurNavigateur.depuis`), chargement
joué par `lire_charge` (le même chemin que la fabrique) avec
`{"cliquer": "button[data-testid=\"restGrid-see-more\"]", "element": "li.performerEventGridListItem__listItem",
"lots_max": 3}` (les 3 lots d'essai de `CHARGEMENT_ESSAI_LOTS`). Sonde :
`ecosysteme-hermes/cache/viagogo-clic-2026-12-18/sonde_publique.py` (hors dépôt).

- `robots.txt` : **200**, 13 594 o, aucun `Crawl-delay`, le chemin est permis ; lu sur le réseau (14:23),
  puis en cache (14:25). `cible` : `www.viagogo.fr`, `ligne de commande`.
- Chrome (M7, 18/12 14:25) : **200**, `text/html; charset=utf-8`, `server: CloudFront`, 236 361 o, lecture
  16 237 ms (`goto` 1 237 ms, interaction 14 955 ms, défis 45 ms) ; **aucun défi** (ni CAPTCHA ni DataDome
  dans le HTML, statut 200) — rien à contourner.
- La sonde a été lancée **deux fois** : la première (14:23, 12 222 ms) a lu la page puis s'est arrêtée sur un
  défaut de la sonde elle-même (`Reponse.status` au lieu de `Reponse.statut`) avant d'écrire le résultat ; la
  seconde (14:25) a relu la page une fois et a écrit la mesure. Ce sont **deux lectures de la page** au total,
  une par lancement de sonde (aucune autre requête de page).

### Ce que le moteur a joué

`PiloteJournal` (enveloppe du `DriverWisp`, aucun comportement changé) a noté, sur la page rendue le 18/12 :

| instant | geste | cartes | bouton | résultat |
|---|---|---|---|---|
| 17,07 s | `compter` (`li.performerEventGridListItem__listItem`) | **9** | **0** | — |
| 17,10 s | `cliquer` (`button[data-testid="restGrid-see-more"]`) | 9 avant | 0 avant | **`ok: false`** |

`moteur.chargements` : `lots: 0`, `avant: 9`, `elements: 9`, `arrêt : « le bouton n'est plus là »`,
`secondes: 0.0`. `moteur.attentes` : vide. `DriverWisp.cliquer` rend `False` quand le sélecteur ne trouve
aucun élément (ou qu'il est invisible, désactivé, ou la page un défi) : ici `compter(bouton)` = 0, le bouton
n'est pas là. **Aucun clic n'a été joué ; aucune carte n'a été ajoutée (9 → 9).**

## 3. La page rendue aujourd'hui : 9 cartes, une pagination numérotée, aucun bouton « Afficher plus »

Dans `apres-clic.html` (236 361 o, écrit par la sonde) :

| élément | page du 17/12 (194 601 o) | page du 18/12 (236 361 o) |
|---|---|---|
| `button[data-testid="restGrid-see-more"]` | **1** (texte « Afficher plus », `aria-disabled: false`) | **0** |
| `bouton.bouton_de_chargement` | `button[data-testid="restGrid-see-more"]` | **`None`** |
| « Afficher plus » dans la page | 1 bouton | 1 `span` (bio de l'artiste, pas un bouton) |
| `button[data-testid="restGrid-1"…]` | 0 | **5** : `1`, `2`, `3`, `4`, `10` |
| `button[aria-label="Page suivante"]` | 0 | **1** (`aria-disabled: false`) |
| `button[aria-label="Page précédente"]` | 0 | 1 (`aria-disabled: true`) |
| « 60 événements dans tous les lieux » | absent | **présent** |
| cartes `li.performerEventGridListItem__listItem` | 9 | **9** |

- **Les 9 cartes d'aujourd'hui** : 3 dans `ul[data-testid="primaryGrid"]` (« 3 événements près de chez
  vous » : mai 5, 8, 9 2027, Saint-Denis, Stade de France) et 6 dans `ul[data-testid="restGrid"]` (févr. 23,
  26, 28, mars 2, 10, 12 2027 : Mexico ×4, São Paulo ×2) — même compte que les 9 cartes de l'essai du 17/12
  (3 locales + 6), sous une autre structure de blocs (`data-testid` `primaryGrid` / `restGrid` au lieu de
  `localEventsBlock__list` et des classes).
- **La pagination** : `60 événements dans tous les lieux`, 10 pages annoncées (`restGrid-1` … `restGrid-9`, puis la page 10),
  « Page suivante » actif ; la page 1 en porte 6 (de « tous les lieux ») + 3 (« près de chez vous ») = 9. Le
  nombre par page des autres pages n'est pas mesuré (aucun clic sur « Page suivante » : hors de la carte).
- **Le seul « Afficher plus » restant** est un `span` de la biographie de l'artiste (« …philanthropic causes.
  Afficher plus ») : ce n'est ni un `a`, ni un `button`, ni un rôle `button`, `bouton_de_chargement` ne le
  prend pas.
- **Cause du changement non déterminée** : la page servie le 18/12 diffère de celle du 17/12 (autre version
  déployée ou variante servie — non mesuré, non deviné). Ce qui est sûr : entre le 17/12 18:57 (essai) et le
  18/12 14:25 (sonde), la page rendue par Chrome n'a plus le bouton `restGrid-see-more`.

## Ce qui n'est pas fait

- Aucune modification de `bouton._selecteur_de` ni de `reperage._DATE`, aucun seuil changé, aucune valeur
  devinée.
- Le clic « Afficher plus » n'a **pas** apporté de cartes (il n'a pas été joué : bouton absent) : la condition
  de la carte pour une carte de suite (« si le clic apporte des cartes : carte de suite “l'essai ne mesure pas
  le chargement” ») n'est pas remplie — **aucune carte de suite créée**. La pagination numérotée
  (`Page suivante`, `restGrid-N`) n'est pas suivie ici : c'est un autre geste que la carte n'a pas demandé.

## Fichiers et tests

- `docs/essais/viagogo-clic-2026-12-18.md` (ce rapport), `notes/ia/journal.md` (entrée datée).
- Hors dépôt (SSD, non gardés) : `ecosysteme-hermes/cache/viagogo-clic-2026-12-18/` — `mesure_hors_ligne.py`,
  `hors-ligne.json`, `sonde_publique.py`, `clic.json`, `apres-clic.html`, `travail/` (cache `robots.txt`).
- `tests/test_bouton_testid.py` : **4 verts** (0,27 s) ; aucun fichier de `src/` ni de `tests/` touché.
