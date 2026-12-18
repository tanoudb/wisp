# Viagogo — page de billets `E-162353257` : le prix est dans le HTML rendu, et une classe écrite deux fois comptait chaque carte deux fois (18/12/2026)

Carte `t_df119854` (cycle de mission core, 18/12 19:56) ; suite de la mesure de la page d'événements
(`docs/essais/viagogo-evenement-2026-12-17.md`) et de la décision humaine `t_3a50cc96` (salle et prix de la page
d'événements), qui demande d'abord de mesurer une **page de billets** (option C). Aucun seuil changé.

## 1. La lecture publique (une page)

```bash
WISP_PROXY=http://192.168.1.201:8888 uv run wisp "titre, date, prix et lieu de chaque billet" \
  https://www.viagogo.fr/Billets-de-concert/Pop-Rock/U2-Billets/E-162353257 \
  --essai --oui --robots \
  --garder-pages <SSD>/ecosysteme-hermes/cache/viagogo-billet-2026-12-18/pages \
  --sortie <SSD>/ecosysteme-hermes/cache/viagogo-billet-2026-12-18/essai \
  --autorisation "Essai de lecture publique demandé par l'équipe (échantillon de 5 lignes, robots.txt respecté)"
```

- `robots.txt` : 200 (13 594 o, 504 règles, aucun `Crawl-delay`, aucune règle ne touche ce chemin : permis).
- Profil : HTTP nu **403** (773 o, `CAPTCHA DataDome (captcha-delivery.com)`), recommandation `navigateur` ; Chrome
  rend la page **200**, 244 019 o, aucun défi. Journal : `lecture lente … 16 802 ms (goto 903 ms, interaction 15 850 ms,
  défi 49 ms, statut 0 ms)` (hors attentes réglées : l'interaction est la pose humaine du pilote, déjà connue).
- Plan : **M7** et M8 seulement (le profil recommande le navigateur ; la page ne fait aucun appel d'API relevé).
- Essai (Chrome, 1 page, 19,92 s) : **M7 retenue**, `date 0 %` arrête (code 1, aucune recette) — **20
  enregistrements**, `titre` 100 %, `prix` 100 %, `date` 0 %, `lieu` 0 %, complétude 50 %.

## 2. Ce que la page de billets porte

- **10 cartes** `a.ensemble_listingCard__root` (l'essai en comptait 20) : `data-listing-id` unique
  (`15175131250`, `15206049229`, …), `aria-label` « Section NA 18, Rangée 19, 91 € », `data-price`.
  Texte : « Section NA 18 | Rangée 19 | 2 billets ensemble | … | 91 € | Pas de frais supplémentaires | 8.4 | Excellent ».
- **Le prix est dans le HTML rendu** : `h3` « 91 € », « 115 € », « 94 € », « 91 € », « 103 € », « 123 € », « 129 € »,
  « 117 € », « 187 € », « 99 € » (10/10, motif monétaire) — sur la page d'événements il n'y avait **aucun** « € »
  dans les cartes (le seul « € » était le sélecteur de devise). Le `div` de la classe hachée `bway-jciJBV`
  (`ensemble_listingCardPriceRegion__priceRow`) porte ce `h3`.
- **Aucune date ni salle dans les cartes** : le `<title>` dit « Billets U2 Estadio GNP Seguros Mexico City (formerly
  Foro Sol) Mexico City | Tue 23 Feb 2027 - viagogo », `h1` = « viagogo ».
- **3 blocs `ld+json`** : `MusicEvent` (`name` « U2 », `startDate` `2027-02-23T21:00:00`, `location.name` « Estadio GNP
  Seguros Mexico City (formerly Foro Sol) », `offers` = `AggregateOffer` **`price` 0.0**, `lowPrice` 0.0, `highPrice` 0.0,
  `inventoryLevel.name` 2338), `WebSite`, `Organization`.
- **Il n'y a pas de `date` lisible** sur cette page (ni `time`, ni date dans les cartes) et la salle n'est que dans le
  `ld+json` (`location.name`) ou le `<title>`.

**Pour la décision `t_3a50cc96`** : sur la page d'événements, la page rendue ne portait aucun prix (les prix
étaient dans `ld+json offers.price` : « 75,01 » …) ; sur une page de billets, le prix est **dans le HTML rendu**
(10/10, motif monétaire : les 10 prix des billets) et le `offers.price` du `ld+json` y vaut **0.0** (`AggregateOffer`).
Lire `offers.price` comme le prix d'un billet ne donnerait donc pas le prix réel de cette page. La salle reste
`location.name` du `ld+json` (une seule valeur sur cette page) ; `date` reste vide.

## 3. Le défaut mesuré : une classe écrite deux fois compte chaque carte deux fois

Rejeu hors ligne de la page gardée (`--rejouer-pages`, aucun réseau) : même résultat que l'essai — 20
enregistrements, 50 % (0,89 s).

**Cause** : chaque carte porte `bway-jQrWBx` **deux fois** dans son `class` (29 jetons, 28 distincts). Dans
`reperage._candidats_de_blocs`, `par_classe[(tag, classe)]` reçoit la carte une fois par jeton de classe :
`_classes` rendait le jeton en double → la carte était rangée deux fois dans le groupe `(a, bway-jQrWBx)` →
`blocs_repetes` rendait **20 blocs pour 10 cartes** (10 `id` distincts), `_affiner` gardait ce groupe
(score doublé), le sélecteur du bloc gardait 25 classes hachées, et `lire_bloc` produisait 20 lignes.

**Mesuré avant** (page gardée, hors ligne) :

| | avant |
|---|---|
| `blocs_repetes` | 20 (10 distincts) |
| `blocs_pour_champs` | 20 (10 distincts) |
| `titre` | `div.…TicketDetails__row:nth-of-type(1) p` (« 2 billets ensemble », confiance 0,80) |
| `prix` | `div.bway-jciJBV` (motif monétaire, 1,00) |
| lignes | 20 : `{"titre": "2 billets ensemble", "prix": 91.0}` ×2, `{"titre": "Billets 2", "prix": 115.0}` ×2, … |
| contrôle de qualité (clé = champs obligatoires) | 11 doublons sur 20 (55 %) → **BLOQUÉ** |

**Changement (un seul)** : `reperage._classes` rend les classes **dans l'ordre et sans doublon**
(`dict.fromkeys`) — `class` est un ensemble de jetons.

**Mesuré après** :

| | après |
|---|---|
| `blocs_repetes` | **10** (10 distincts) |
| `blocs_pour_champs` | **10** (10 distincts) |
| sélecteur du bloc | `a.ensemble_listingCard__root` (avant : `a.` + 25 classes hachées) |
| `titre` | `h3.bway-cjDPbm` (« Section NA 18 », confiance 0,90, niveau h3) |
| `prix` | `div.bway-jciJBV` (inchangé) |
| lignes | **10** : `{"titre": "Section NA 18", "prix": 91.0}`, `{"titre": "Section Box", "prix": 115.0}`, … |
| essai M7 (rejeu hors ligne) | **10 enregistrements**, `titre` 100 %, `prix` 100 %, `date` 0 %, `lieu` 0 %, 50 % (0,75 s) |
| contrôle de qualité | 1 doublon sur 10 (10 %) → **BLOQUÉ** aussi (hors de ce changement) |

Le titre lu change (avant : le texte du `p` « 2 billets ensemble » ; après : le `h3` « Section NA 18 » — le nom de
section du stade, pas le nom de l'événement). Les deux restent des textes de la carte ; la date et la salle restent
vides. Le doublon restant (1 sur 10) est deux billets de même section et de même prix (« Section NA 18 » à 91 €,
rangées 19 et 21) : la clé est l'empreinte des champs obligatoires, la page a `data-listing-id` unique.

## 4. Vérification

- `tests/test_classes_dupliquees.py` **5 verts** ; sur le code d'avant : **3 échouent** (classes dupliquées,
  `blocs_repetes` 12 blocs pour 6 cartes, `blocs_pour_champs`).
- Ciblés `test_classes_dupliquees.py test_reperage.py test_fabrique_banc.py test_boucle_banc.py
  test_groupes_candidats.py test_carrousel_meme_classe.py test_bouton_testid.py` : **50 verts** (17,81 s, `-n 8`).
- `uv run ruff check src tests`, `uv run ruff format --check src tests`, `uv run pyright` : 0 erreur, 498 fichiers
  formatés.
- Suite complète `-n 12` (temporaires sur le SSD, 11 min 25) : **3 992 passés, 0 échec** (au cycle précédent :
  3 978 passés et 3 budgets de temps sous charge, verts seuls).

## 5. Fichiers

- `src/wisp/reperage.py` (`_classes`), `tests/test_classes_dupliquees.py` (5 tests), `docs/demande.md` (point 1,
  blocs répétés).
- Hors dépôt : `ecosysteme-hermes/cache/viagogo-billet-2026-12-18/` — `pages/` (`001-profil-www.viagogo.fr.txt`
  robots, `002-profil-www.viagogo.fr.html` 403, `003-essai-M7-www.viagogo.fr.html` 244 019 o, `index.jsonl`), `essai/`
  (essai avant), `rejeu/` (avant), `rejeu-apres/` (après).
- Journal `notes/ia/journal.md`, ligne `PROGRESSION.md`. Aucun `git push`.
