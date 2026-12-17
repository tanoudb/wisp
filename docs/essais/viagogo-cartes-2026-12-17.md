# Viagogo — le squelette de chargement compté pour un élément, et les dates de billetterie non lues (17/12/2026, core, carte `t_5da2e367`)

Suite des essais réels sur les billetteries (`docs/essais/billetteries-drop-2026-12-16.md`, tableau du verdict :
« **viagogo.fr** | titre, date, prix, lieu | M7 | 1 | 68 | 15 % | Page 403 sur l'API ; le navigateur rend 68 cartes,
**date et prix introuvables** »). La carte demande de mesurer pourquoi la date et le prix ne sont pas lus, puis un
changement isolé à la fois.

## Mesuré le 17/12 (rejeu hors ligne sur la page gardée du 17/12)

Page du 17/12 `https://www.viagogo.fr/` lue **une fois** par l'essai public (17:31, `--essai --oui --robots
--garder-pages … --autorisation "Essai de lecture publique demandé par l'équipe (échantillon de 5 lignes, robots.txt
respecté)"`, proxy local, transport `empreinte` puis Chrome pour M7 ; profil 403 `CAPTCHA DataDome` que Chrome passe),
puis rejouée hors ligne (`--rejouer-pages`, aucune requête, aucun Chrome) avec la même commande :

```bash
uv run wisp "titre, date, prix et lieu de chaque billet" https://www.viagogo.fr/ --essai --oui --robots \
  --rejouer-pages <SSD>/ecosysteme-hermes/cache/viagogo-mesure-2026-12-17/pages \
  --sortie <SSD>/ecosysteme-hermes/cache/viagogo-mesure-2026-12-17/rejeu-apres \
  --autorisation "Essai de lecture publique demandé par l'équipe (échantillon de 5 lignes, robots.txt respecté)"
```

La page rendue (`003-essai-M7-www.viagogo.fr.html`, 298 173 o) : 40 cartes d'artiste (`h3` = le nom, un `p` de date,
un `p` « N événements près de chez vous », un lien `/Billets-de-concert/<style>/<artiste>-Billets`) et **28 squelettes
de chargement** (`div` à largeur `70%` / `50%`, aucun texte) qui ont **la même liste de classes** que les cartes
(`bway-jTBMCa … group`) et se trouvent sous un ancêtre `<div aria-hidden="true">`.

| | avant (`9b2127c`) | après (`_groupes_notes` + `_DATE`) |
|---|---|---|
| blocs de la liste | **68** (40 cartes + 28 squelettes) | **40** (les cartes) |
| `titre` | 40/68 = **59 %** | 40/40 = **100 %** (`h3`) |
| `date` | **0 %** — « aucun élément de la page ne ressemble à ce champ » | 40/40 = **100 %** (`p.bway-govlJg:nth-of-type(1)`, motif de date, confiance 0,75) |
| `prix` | 0 % | 0 % |
| `lieu` | 0 % | 0 % |
| complétude | **15 %** | **50 %** |
| verdict | M7 gardée, essai arrêté (code 1, aucune recette) | M7 gardée, essai arrêté « lieu 0% : champ trop vide » (code 1, aucune recette) |

Après le premier changement seul (squelettes écartés) : 40 lignes, `titre` 40/40 = 100 %, `date` 0 %, complétude 25 %.
Après le second (motif de date) : `date` 40/40 = 100 %, complétude 50 %.

## Cause 1 : le squelette de chargement sous `aria-hidden` était un élément de la liste

`blocs_repetes` groupait les 40 cartes et les 28 squelettes dans le même groupe (même balise, mêmes classes : le
squelette « charge » la carte) ; `_note_de_groupe` notait `nombre × contenu moyen` (les huit premiers blocs, des
cartes) : le groupe de 68 (score 68 × c) battait celui des 40 cartes (40 × c). `reperage` lisait donc 68 blocs, dont
28 sans aucun texte : 28 lignes vides, et `titre` 40/68 = 59 % (`h3` lu sur 40 blocs seulement, le score 0,8 tenu
malgré la couverture : `_noter_titre` ne demande pas 90 % des blocs, contrairement à `_noter_date`).

**Changement** : `_groupes_notes` (`src/wisp/reperage.py`) écarte d'un groupe les blocs **sans aucune cellule**
(`comptes[id(g)] == 0`) avant de noter, et un groupe qui tombe sous `BLOCS_MIN` blocs est écarté. Un squelette n'est
pas un élément de données : il ne compte ni dans le nombre, ni comme ligne vide.

Mesuré hors ligne sur la page gardée : 68 blocs → **40** ; 68 lignes → **40** ; `titre` 40/68 (59 %) → **40/40
(100 %)** ; `blocs_pour_champs` garde la signature de la carte (`div … group`).

## Cause 2 : les dates d'une carte de billetterie ne sont pas une date pour `_DATE`

Les 40 dates réelles de la page : `05 May 2027 - 09 May 2027`, `Fri, 02 Apr • 18:00`, `23 Apr 2027 - 24 Apr 2027`,
`17 Dec - 20 Feb 2027`, `18 Dec - 28 Dec`, `Sat, 12 Jun 2027 • 19:00`, `Thu, 14 Jan 2027 • 20:00`… `_DATE`
(`src/wisp/reperage.py`) exigeait **un seul** motif complet : `AAAA-MM-JJ`, `j/m/a`, `12 mai 2027` ou `May 12, 2027`
— ni une **plage**, ni le **jour de la semaine** devant, ni l'**heure après le point médian** `•`, ni l'**année
absente** (`18 Dec - 28 Dec`) : 0 des 40 dates n'étaient reconnues.

**Changement** : `_DATE` accepte maintenant, sur le même moule, un jour de semaine facultatif devant
(`_JOUR_DE_SEMAINE`), une date simple (`_DATE_SIMPLE`: ISO, `j/m/a`, `jour mois [année]`, `mois jour, année`) ou une
**plage** de deux dates simples séparées par ` - `, et l'heure facultative après `•` ou `·` (`_MOIS_DATE` : les mois
nommés, français et anglais, abrégés ou non — un mot quelconque n'est pas un mois : « 3 chambres » n'est pas une date).

Mesuré hors ligne : `date` 0 % → **40/40 (100 %)** ; exemple de valeurs lues : `"05 May 2027 - 09 May 2027"`,
`"Fri, 02 Apr • 18:00"`, `"18 Dec - 28 Dec"` (recette de M7 : `date: p.bway-govlJg:nth-of-type(1)`, motif de date).

## Ce qui reste dit, non corrigé ici (mesuré)

- **`prix` 0 %** : la page d'accueil ne montre aucun prix (les cartes d'artiste n'en portent pas) ; les prix sont sur
  une page d'événement (« billets »). Rien n'est deviné.
- **`lieu` 0 %** : 4 cartes seulement portent un 6ᵉ `p` avec la salle (`Accor Arena…`, `Guldensporen Stadion`,
  `Cultural Center Marius Staquet`), sans classe parlante ni place fixe : le repérage ne le lit pas, et ce n'est pas
  une raison suffisante pour le deviner. **Prochaine carte** : un essai sur une page d'événements (la page de l'artiste
  ou de l'événement, qui porte date, salle et prix) pour mesurer les trois champs ensemble.
- L'essai s'arrête encore (complétude 50 %, « lieu 0% : champ trop vide ») et n'écrit aucune recette : c'est le
  chemin honnête, aucun seuil n'a été changé.

## Changement

- `src/wisp/reperage.py` : `_groupes_notes` (blocs sans cellule écartés, groupe sous `BLOCS_MIN` écarté) ; `_DATE`
  (jour de semaine facultatif, plage, heure après `•`, mois nommés français et anglais, année facultative ;
  `_MOIS_DATE`, `_JOUR_DE_SEMAINE`, `_DATE_SIMPLE`). Aucun seuil changé (`docs/essais/seuils-plan-2026-12-04.json`).
- `tests/test_squelettes_et_dates.py` (22 tests : squelette sous `aria-hidden` et bloc sans contenu écartés, date
  lue sur une carte, 12 formes reconnues, 6 mots et nombres refusés) ; sur `HEAD` : **8 échecs / 22**.
- `docs/demande.md` (§ « Le repérage des champs », bloc sans contenu, motif de date).
- Mesuré hors ligne avant/après sans réseau (`/tmp/viag_mesure.py` : `blocs_repetes`, `blocs_pour_champs`,
  `lignes_de_pages` sur la page gardée) ; page gardée et sorties hors dépôt (SSD)
  `ecosysteme-hermes/cache/viagogo-mesure-2026-12-17/` : `pages/` (robots.txt, page 403, page rendue 298 ko),
  `essai/essai.json` (avant), `rejeu-apres/essai.json` (après, rejeu hors ligne).

## Fichiers

- `src/wisp/reperage.py`, `tests/test_squelettes_et_dates.py`, `docs/demande.md`,
  `docs/essais/viagogo-cartes-2026-12-17.md`, `notes/ia/journal.md`.
- Hors dépôt (SSD) : `ecosysteme-hermes/cache/viagogo-mesure-2026-12-17/` (`pages/`, `essai/`, `rejeu-apres/`).
