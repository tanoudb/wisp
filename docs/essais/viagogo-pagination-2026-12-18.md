# Viagogo — la page d'événements sert deux variantes, et l'API `POST ?method=GetPerformerSeoTableRows` (18/12/2026, core, cycle `t_b80d4b92`)

Suite de `docs/essais/viagogo-clic-2026-12-18.md` (carte `t_a51047b6`) et de
`docs/essais/viagogo-bouton-testid-2026-12-18.md` (carte `t_6ef1f078`). Le cycle reprend la page
d'événements `https://www.viagogo.fr/Billets-de-concert/Pop-Rock/U2-Billets` : hors ligne sur la
page gardée du 18/12 (236 361 o, pagination numérotée), puis lecture publique avec Chrome et
UN clic demandé sur « Page suivante » (`--navigateur --cliquer`, garde-pages), puis une page et
aucun clic pour le corps du POST et la variante servie.

**Ce qui est mesuré.** La page d'événements est servie en **au moins deux variantes** : l'une avec
le bouton « Afficher plus » (`button[data-testid="restGrid-see-more"]`), l'autre avec une pagination
numérotée (`button[data-testid="restGrid-1"…]`, « Page suivante »). Les deux essais d'aujourd'hui
ont reçu l'une et l'autre dans la **même commande** (profil Chrome : pagination numérotée ; essai
M7 : « Afficher plus »). Dans les deux variantes, la page appelle en POST
`…/U2-Billets?method=GetPerformerSeoTableRows` avec l'en-tête `x-csrf-token`, et la réponse JSON
porte **20 lignes** à `performerEventTableRows[*]` (14 021 o). Le bouton de pagination n'est pas un
lien (`<button>`, aucun `href`) : `sans_recette.lien_page_suivante` rend `None`, aucun `suivre: liens`
n'est écrit et la pagination numérotée n'est pas suivie. Le POST n'a pas de corps lisible par
Playwright (`post_data` et `post_data_buffer` valent `None`) : le plan n'a proposé que M7 et M8.

## 1. Hors ligne sur la page gardée du 18/12 (14:25, 236 361 o)

Rejeu `--rejouer-pages` (14:57) de la lecture du 18/12 14:25
(`ecosysteme-hermes/cache/viagogo-clic-2026-12-18/apres-clic.html`, copiée dans
`cache/viagogo-pagination-2026-12-18/pages/003-essai-M7-www.viagogo.fr.html`, robots et 403 du
17/12), aucun réseau, aucun Chrome :

```bash
uv run wisp "titre, date, lieu et prix de chaque billet" https://www.viagogo.fr/Billets-de-concert/Pop-Rock/U2-Billets \
  --essai --oui --robots --rejouer-pages <SSD>/ecosysteme-hermes/cache/viagogo-pagination-2026-12-18/pages \
  --sortie <SSD>/ecosysteme-hermes/cache/viagogo-pagination-2026-12-18/rejeu-avant \
  --autorisation "Essai de lecture publique demandé par l'équipe (échantillon de 5 lignes, robots.txt respecté)"
```

| | mesure |
|---|---|
| cible | `www.viagogo.fr` ; robots.txt 504 règles, aucune ne touche ce chemin, pas de `Crawl-delay`, permis |
| profil | page 403 ; recommandation `navigateur` — page de défi `CAPTCHA DataDome (captcha-delivery.com)` |
| méthode | **M7 retenue**, 9 enregistrements, **1 page**, 1,79 s, **complétude 50 %** |
| par champ | `titre` 100 %, `date` 100 %, `lieu` 0 %, `prix` 0 % |
| motif | « lieu 0% : champ trop vide (M7 : champs non repérés dans la liste : titre : classe « bway-cmTHvt bway-fmxNfP bway-exiblg bway » ; date : motif de date, balise time ; lieu : aucun élément de la page ne ressemble à ce champ (type, nom de classe, place)) » |
| code | 1 (aucune méthode n'atteint le seuil, aucune recette) |

La page gardée (236 196 car, `apres-clic.html` du 18/12) : **9 cartes**
`li.performerEventGridListItem__listItem`, `button[data-testid="restGrid-see-more"]` **0**,
`button[data-testid^="restGrid-"]` **5** (`1`, `2`, `3`, `4`, `10`),
`button[aria-label="Page suivante"]` **1** (`aria-disabled: false`),
`button[aria-label="Page précédente"]` **1** (`aria-disabled: true`, page 1 active),
`a[rel~="next"]` **0**, « 60 événements dans tous les lieux » présent (3 « près de chez vous » +
6 « dans tous les lieux » = 9 cartes). Conforme à la carte `t_a51047b6` (mêmes 9 cartes, même
pagination). Les boutons n'ont pas de `href` : `sans_recette.lien_page_suivante` rend `None`,
`bouton.bouton_de_chargement` rend `None` (aucun bouton « voir plus »).

## 2. Lecture publique avec Chrome et le clic demandé (18/12 15:06)

Une lecture de la page, `--navigateur --cliquer 'button[aria-label="Page suivante"]'`, une garde par
`--garder-pages` (SSD), une sortie sur le SSD, proxy local `WISP_PROXY`, robots.txt respecté,
autorisation écrite :

```bash
WISP_PROXY=http://192.168.1.201:8888 uv run wisp "titre, date, lieu et prix de chaque billet" \
  https://www.viagogo.fr/Billets-de-concert/Pop-Rock/U2-Billets \
  --navigateur --cliquer 'button[aria-label="Page suivante"]' --essai --oui --robots \
  --garder-pages <SSD>/ecosysteme-hermes/cache/viagogo-pagination-2026-12-18/pages-public \
  --sortie <SSD>/ecosysteme-hermes/cache/viagogo-pagination-2026-12-18/public \
  --autorisation "Essai de lecture publique demandé par l'équipe (échantillon de 5 lignes, robots.txt respecté)"
```

- robots.txt : 200 (13 594 o), cible `www.viagogo.fr` permise, aucun `Crawl-delay`.
- Profil : page HTTP **403** ; **recommandation `api`** — « la page lit ses données par un appel
  JSON : `https://www.viagogo.fr/Billets-de-concert/Pop-Rock/U2-Billets?method=GetPerformerSeoTableRows`
  (objet, **20 éléments à `performerEventTableRows[*]`**, **14 021 octets**) ».
- Essai : **M7 retenue**, 9 enregistrements, 1 page, 20,74 s, **50 %** (`titre` 100 %, `date` 100 %,
  `lieu` 0 %, `prix` 0 %), même motif que hors ligne ; M8 impossible (« pas de navigateur à identité
  disponible »). Le plan ne porte **que M7 et M8** : aucun M1, M2 ni M3 (l'appel observé est un POST
  et son corps n'a pas été relevé ; voir la sonde du corps du POST).
- Pages gardées (`pages-public/`, index.jsonl 4 entrées) : robots, 403 HTTP, **`003-profil`** =
  Chrome du profil (**175 873 car**) = **pagination numérotée** (`restGrid-N` 5, « Page suivante » 1,
  « Page précédente » 1 désactivée, `restGrid-see-more` 0, « 60 événements dans tous les lieux »,
  page 1 active) ; **`004-essai-M7`** = Chrome de l'essai (**195 849 car**) = **« Afficher plus »**
  (`restGrid-see-more` 1, `restGrid-N` 0, « Page suivante » 0, aucun en-tête « 60 événements »).
  **La même commande a reçu les deux variantes** (profil puis essai).
- Le sort de l'unique clic demandé n'est pas affiché par la commande ; la page `003-profil` gardée
  est la page 1 (avant le clic).

## 3. Sondes (une page chacune, aucun fichier du dépôt touché)

Mêmes gardes que la commande : `boucle.verifier_cible` avec l'autorisation, robots.txt par
`LecteurRobots` (cache disque, sortie proxy), Chrome `MoteurNavigateur.depuis`, proxy
`WISP_PROXY`. Aucune valeur d'en-tête n'est écrite ni affichée (présence et longueur seules).

### a. `sonde_pagination.py` — une page, essai de clic sur « Page suivante » (15:17)

- Page 200, **154 711 o** (154 602 car) : **variante « Afficher plus »** (9 cartes,
  `restGrid-see-more` 1, `restGrid-N` 0, « Page suivante » 0, « Page précédente » 0, aucun en-tête
  « 60 événements ») — un troisième état de page, encore différent de 236 361 / 195 849 / 175 873 o.
- Clic : **non fait** — `ValueError: aucun élément de la page ne correspond à
  « button[aria-label="Page suivante"] »` (le bouton n'est pas dans cette variante) ; cartes 9 → 9,
  aucun clic joué.
- Réponses JSON relevées **au chargement** (avant le clic), `DriverWisp.releve_json` :
  - `POST https://www.viagogo.fr/Billets-de-concert/Pop-Rock/U2-Billets?method=GetPerformerSeoTableRows`
    → 200, `application/json`, 14 021 o, **20 éléments** à `performerEventTableRows[*]`, clés
    `performerEventTableRows`, `showCmsBottomContent`, `showGenericFaq`, `showTourFaq`,
    `isTourFaqEligible`, **1 en-tête ajouté par la page : `x-csrf-token`**, aucun `corps_requete`
    (POST sans corps lisible) ;
  - `POST https://www.viagogo.fr/jsa/v1/events` → 200, 43 o (`success`, `processed`, `received`),
    `corps_requete` 839 o ;
  - `POST https://crowdcontrol.viagogo.fr/d6631957--js/` ×2 → 200, 231 o (`status`, `cookie`),
    corps 6 185 o et 8 189 o, sous-domaine du site, 0 en-tête ajouté.
  - après le clic (aucun) : 0 réponse, 0 autre hôte.

### b. `sonde_corps_post.py` — une page, aucun clic : corps du POST et variante (15:23)

- Page 200, **237 919 o** : **pagination numérotée** (9 cartes, `restGrid-N` 5, « Page suivante » 1
  active, « Page précédente » 1 désactivée, `restGrid-see-more` 0, « 60 événements dans tous les
  lieux » : page 1).
- Un écouteur `page.on("request")` a relevé **3 requêtes `POST
  …?method=GetPerformerSeoTableRows`** au chargement (même adresse, même en-tête `x-csrf-token`,
  même `content-type`), chacune avec `post_data` **`None`** et `post_data_buffer` **`None`** :
  Playwright ne lit aucun corps du POST.
- `x-csrf-token` : **107 caractères**, **1 seule valeur distincte** sur les 3 requêtes, et cette
  valeur **se retrouve telle quelle dans le HTML de la page** (présence : vrai) — un en-tête que la
  page donne, lisible par le `ReleveEntete` de la recette (script, sélecteur ou motif), jamais à
  écrire en clair ici.
- Aucun clic : la variante n'a pas été cliquée ; les 3 POST sont du chargement.

## 4. Ce que ces mesures disent (et ce qui reste non mesuré)

- **Deux variantes, pas un changement définitif** : le 18/12 15:06 la même commande a reçu la
  pagination numérotée pour le profil Chrome et le bouton « Afficher plus » pour l'essai M7 ; la
  sonde suivante a reçu « Afficher plus », puis la suivante la pagination numérotée. La carte
  `t_a51047b6` avait vu la variante numérotée à 14:25 : elle n'a pas remplacé l'autre variante.
- **L'API de la page** : `POST …?method=GetPerformerSeoTableRows`, 20 lignes JSON à
  `performerEventTableRows[*]` (14 021 o), en-tête `x-csrf-token` (107 car., présent dans le HTML),
  appelée au chargement dans les deux variantes (1 réponse relevée dans la variante 154 711 o ;
  3 requêtes dans la variante 237 919 o) ; le profil la recommande (`api`).
- **Pourquoi le plan ne la joue pas** : l'appel est en POST et son corps n'est pas lisible par
  Playwright (`post_data` et `post_data_buffer` `None`) ; `plan.dresser_plan` ne met M1/M2 que pour
  GET, et M3 (`fabrique._api_post`) demande un objet JSON dans `corps` (`json.loads(texte)`). Le
  plan de l'essai ne porte donc que M7, puis M8.
- **Non mesuré** : la cause du choix de variante (déploiement, A/B, cache d'edge) ; le nombre de
  lignes par page de l'API au-delà de 20 (les 3 POST de la variante numérotée n'ont pas été
  comptés en réponses : un seul relevé de réponse de corpus existe, 20 lignes) ; si un GET de la
  même adresse répond aussi (non demandé, aucune valeur devinée) ; le sort de l'unique clic demandé
  par la commande du 15:06 ; le clic sur « Afficher plus » sur la variante qui le porte (non joué,
  la sonde avait « Page suivante » comme sélecteur).

## 5. Ce qui n'est pas fait

- **Aucun code ni seuil changé** : `sans_recette.lien_page_suivante` (liens `<a href>` seulement),
  `fabrique._regle_page_suivante`, `plan.dresser_plan`, `bouton._selecteur_de`, `reperage._DATE`
  inchangés. Aucune valeur devinée.
- **Aucun `suivre` par clic de page** : Wisp ne suit que les liens `<a href>` ; suivre une
  pagination par bouton (`<button>`) serait un geste nouveau (clic de page suivante, arrêt, état
  remplacé ou ajouté) : non fait ici, décision et carte de suite à trancher.
- **Aucune carte « Décision humaine »** créée pour la pagination : la mesure ne prouve pas qu'un
  clic de page soit nécessaire (l'API existe et lit 20 lignes par appel ; une page en porte 9).
  Les décisions humaines ouvertes sur Viagogo (`t_3a50cc96` salle/prix, etc.) restent inchangées.

## 6. Fichiers et vérification

- `docs/essais/viagogo-pagination-2026-12-18.md` (ce rapport), `notes/ia/journal.md` (entrée
  datée), `PROGRESSION.md` de l'écosystème (une ligne).
- Hors dépôt (SSD, non gardé, jamais versionné) :
  `ecosysteme-hermes/cache/viagogo-pagination-2026-12-18/` — `pages/` et `pages-public/` (gardes),
  `rejeu-avant/` et `rejeu-avant.txt`, `public/` et `public.txt`, `sonde_pagination.py`,
  `sonde.txt`, `sonde.json`, `apres-clic.html`, `sonde_corps_post.py`, `sonde-corps.txt`,
  `sonde-corps.json`, `requete-api.json`, `corps-requete.txt` (corps du POST `jsa/v1/events`,
  pas un secret).
- Tests (changement de documentation seule) : `tests/test_bouton_testid.py` **4 verts**,
  `tests/test_sans_recette_typer_dates.py` **32 verts** ; `ruff check` et `ruff format --check`
  verts. Aucun fichier de `src/` ni de `tests/` touché.
