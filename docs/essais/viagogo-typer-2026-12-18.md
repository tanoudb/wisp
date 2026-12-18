# Viagogo — `sans_recette.typer` lit les dates de billetterie (18/12/2026, core, carte `t_7a41b168`)

Suite de la carte `t_5da2e367` (`docs/essais/viagogo-cartes-2026-12-17.md`) : `reperage._DATE` lit désormais les
dates de la page gardée de `https://www.viagogo.fr/` (40 cartes, 100 %), mais `sans_recette.typer` n'en typait
**aucune** (`_RE_DATE_FR` n'acceptait qu'un jour, un mois français et une année, collés). `typer` est le signal 1
de `sans_recette` (une date typée sur une cellule) et compte aussi les attributs `data-*` et `href` dans
`reperage._compter_cellules`.

## Mesure hors ligne avant / après (page gardée du 17/12, aucun réseau, aucun Chrome)

Page gardée : `ecosysteme-hermes/cache/viagogo-mesure-2026-12-17/pages/003-essai-M7-www.viagogo.fr.html`
(298 173 o). Script de mesure hors dépôt : `ecosysteme-hermes/cache/viagogo-mesure-2026-12-17/typer-avant-apres.txt`
(ancien `HEAD` et code neuf chargés côte à côte).

| page | avant | après |
|---|---|---|
| viagogo : cellules texte qui matchent `reperage._DATE` | **0 / 50** typées `date_publication` | **50 / 50** |
| viagogo : attributs `href` / `data-*` (1 050) | 20 typés (aucun de date) | 20 typés (inchangé) |
| page `data-date="2027-05-05"` (3 cartes) | 3 / 3 attributs typés (ISO déjà lu), une ligne `{titre, date_publication: 2027-05-05}` | identique |
| page `data-date="05 May 2027 - 09 May 2027"` | 0 / 3 attributs typés ; lignes `{titre}` seules | 3 / 3 ; `date_publication: 2027-05-05` |
| page `data-date="Sat, 12 Jun 2027 • 19:00"` | 0 / 3 ; `{titre}` | 3 / 3 ; `date_publication: 2027-06-12` |
| page `data-date="18 Dec - 28 Dec"` | 0 / 3 ; `{titre}` | 3 / 3 ; `date_publication: --12-18` |
| page `data-date="18 Dec"` | 0 / 3 ; `{titre}` | 3 / 3 ; `date_publication: --12-18` |

Le gain est réel sur les cellules texte des cartes de viagogo (0 → 50/50) et sur les attributs `data-date` écrits en
anglais ou en plage ; une `data-date` ISO (`2027-05-05`) était déjà typée, elle ne change pas. Sur la page gardée de
viagogo, aucun attribut `href` / `data-*` ne porte de date (0 sur 1 050 matchait `_DATE`) : `_compter_cellules` y
reste au même chiffre (20 attributs typés).

## Les exemples de la carte

| texte | avant | après |
|---|---|---|
| `12 mai 2027` | `date_publication: 2027-05-12` | `date_publication: 2027-05-12` (inchangé) |
| `05 May 2027 - 09 May 2027` | `[]` | `date_publication: 2027-05-05` |
| `Sat, 12 Jun 2027 • 19:00` | `[]` | `date_publication: 2027-06-12` |
| `18 Dec` | `[]` | `date_publication: --12-18` |

## Changement isolé

`src/wisp/sans_recette.py` : `_RE_DATE_FR` remplacé par `_RE_DATE_NOMMEE` (date nommée, seule ou en plage, avec
jour de semaine devant et heure après `•` / `·`), `_RE_DATE_NOMMEE_SEULE` (lecture du début), `_MOIS_MOT` (mois
français et anglais, abrégés et en toutes lettres : `May`, `Dec`, `December`, `déc.`, `févr`, `août`…), `_JOURS_DE_SEMAINE`
(jours français et anglais, abrégés et en toutes lettres), `_MOIS_NOMS` / `_mois_nomme`, `_typage_date_nommee` ; dans
`typer`, la boucle `_RE_DATE_NOMMEE.finditer` ajoute le typage avant `_RE_DATE_ISO` (même rang de priorité que
`_RE_DATE_FR`). Aucun seuil changé ; `reperage._DATE` n'est pas touché.

## Décisions dites

- **Une plage** (`05 May 2027 - 09 May 2027`, `18 Dec - 28 Dec`) : la date `date_publication` gardée est **le début**,
  la première date écrite dans la cellule ; la fin n'est pas gardée (un seul champ de date). Mesure : 50/50 suivent.
- **Sans année** (`18 Dec`, `Fri, 02 Apr • 18:00`, `18 Dec - 28 Dec`) : aucune année n'est devinée ; la valeur est
  `--MM-JJ`, date ISO 8601 sans année (`--12-18`), le jour et le mois étant vérifiés (le 31 avril est refusé, le 29 février
  reste permis avec 2000, bissextile).
- **Une année à la fin d'une plage** (`19 Dec - 16 Mar 2027`) ne remplit jamais le début : `--12-19`, pas `2026-12-19`.
- **L'heure après `•`** (`• 19:00`) est reconnue dans la forme mais n'entre pas dans la date (`2027-06-12`).
- **Un mois nommé seul** (`3 chambres`, `mai 2027`, `3 événements près de chez vous`) n'est pas une date ; une date
  impossible (`31 avril 2027`) n'est pas typée. Une cellule dont la date ne couvre pas 60 % des caractères alphanumériques
  (par exemple `3 chambres 12 mai 2027`, 9/18) n'est pas typée : même règle de couverture qu'avant.

## Tests

- `tests/test_sans_recette_typer_dates.py` : **32 verts** (formes acceptées : française, anglaise, abrégée et en toutes
  lettres, jour de semaine, heure, plage, sans année, mois d'abord ; formes refusées ; exemples de la carte ; attribut
  `data-date` ; page à `data-date` lue par `Extracteur` ; cartes typées comme `reperage._DATE`).
- Sélection (sans recette, étude réelle, LLM, CLI réparation, repérage lourd, déploiement Linux, squelettes et dates,
  rappel) : **99 verts** ; `ruff check`, `ruff format --check` (2 fichiers), `pyright` 0 erreur.
- Suite complète `-n 12` (temporaires sur le SSD) : voir `notes/ia/journal.md`.

## Limites

- `sans_recette` ne type toujours ni une date écrite sans mois nommé hors ISO / `j/m/a` (inchangé), ni un mois seul.
- `reperage._DATE` garde sa propre grammaire (année facultative, jour de semaine `[A-Za-z]{3,9}`) : `typer` la reprend avec
  des mois et des jours nommés ; il ne la remplace pas.
- La page d'accueil de viagogo ne porte pas de prix ni de salle sur toutes ses cartes (reste de `t_5da2e367`) : le
  résultat de `sans_recette` sur la page gardée n'est pas remesuré ici (la mesure porte sur `typer` et `cellules`).
