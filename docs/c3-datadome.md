# Kit de mesure C3 : DataDome, rang du défi (base contre `lecture_humaine`)

Mode d'emploi pour l’équipe. Le kit mesure **à quelle page DataDome pose son défi**, avec Wisp tel quel (« base ») puis avec
`--lecture-humaine` (« levier », option C2). Il s'arrête au défi, il ne le franchit pas. Protocole d'origine :
`docs/recherche/c3-c4-mesures-arena-2026-12-08.md` du dépôt du labo (chantier C3, le cap : furtivité, une IP, pas de pool massif).

**Statut : écrit et testé sans aucun accès au site.** Rien de ce kit n'a été lancé sur `bounty-nodejs.datashield.co`.
Les essais réels sont à toi ; ce qui est à confirmer au premier run est listé en bas.

## Ce que contient le kit

| Pièce | Rôle |
|---|---|
| `exemples/c3-datadome-bounty.yaml` | La recette : liste, pagination, fiches, faible volume, `robots.txt` respecté, jamais un clic sur un défi |
| `scripts/c3_datadome.py` | Le lanceur A/B (`lancer`) et le bilan (`bilan`) ; écrit une ligne par run |
| `tests/test_c3_datadome.py` | 26 tests, dont une série de bout en bout contre un faux site local qui injecte un défi à la 3e fiche |

Cible : `bounty-nodejs.datashield.co` seulement, par la ligne `hotes` de la recette et la ligne `autorisation` (règle règle : une recette hors de chez nous porte une ligne `autorisation` :
programme public DataDome Bot Bounty). Le lanceur **refuse** toute recette dont un hôte n'est ni cette cible ni local.

Choix de périmètre : `experiences/sites-autorises.yaml` reste **vide**. Ce registre autorise l'*exploration* (Wisp essaie un
cran que son modèle n'a pas choisi) : y ajouter l'hôte changerait le comportement d'un bras et fausserait l'A/B. Le
périmètre global (`WISP_HOTES_AUTORISES`) reste à `*`, ce qui est nécessaire : un périmètre strict couperait le script
DataDome (`js.datadome.co`) et la mesure n'aurait plus de sens. La page demandée, elle, ne sort jamais de l'hôte de la
recette.

## Règles dures

- **On mesure, on ne franchit pas.** Chaque run passe `--defis non` (et la recette `resoudre_defis: false`) : aucun clic sur
  un défi, aucun solveur, aucun jeton fabriqué (règle : aucun solveur de CAPTCHA ni forge de jeton). Ne passe jamais `--defis oui` ni `--humain` dans ce kit.
- **Pas de pool d'IP.** Protocole v2 : une IP **fraîche** par run (bascule 4G à la main entre deux runs, voir « Ordre des runs »), jamais de rotation automatique. **Faible volume** : 150 pages au plus par run (`--pages-max`, plafond de la recette), et la recette borne la **profondeur** du parcours (`bornes.profondeur: 4`) pour rester dans les pages valides de l'arbre `/scraping` au lieu de marteler des 404 profonds.
- **`robots.txt` respecté** (Wisp l'ignore par défaut ; la recette et la commande le demandent).
- **Option `--godmode` du lanceur (, décision de l’équipe)** : `scripts/c3_datadome.py lancer --godmode` retire `--robots` et
  passe `--godmode` à Wisp (lève robots.txt, rythme de la recette, plafonds, abandons mous ; un robots.txt `Disallow: /` ne
  bloque plus). Les règles dures ne bougent pas : `--defis non` reste, aucun solveur, aucun jeton fabriqué. Le rythme de la
  recette saute aussi : une série godmode n'est pas comparable à une série sans (noté dans `serie.json`, `godmode: true` ;
  une série ne se reprend pas avec l'autre protocole). Le texte d'autorisation de la recette dit « robots.txt respecté » :
  godmode le contredit, à toi de le vouloir.
- **Cible autorisée seulement.** Pas de site de production, pas eWRC. Ne change pas l'hôte de la recette.
- **Un seul levier change** entre les deux bras. Ne modifie pas la recette, le rythme, `--pages-max` ni le moteur entre la
  base et le levier. Le lanceur coupe aussi la mémoire des sites et le modèle appris (`--sans-memoire --sans-modele`) : rien
  n'est appris d'un run à l'autre.
- **Même heure, même jour, même réseau** pour les deux bras (voir « Ordre des runs »).

## L'IP : une 4G mobile, pas l'IP du bureau

Le vrai mur de DataDome est l'IP. **Utilise une 4G mobile en partage de connexion (téléphone), pas l'IP fixe du bureau** :
une IP résidentielle mobile est fraîche, et surtout on ne « brûle » pas l'IP du bureau. Branche le Mac au partage de
connexion avant de lancer. Une IP déjà « chaude » (récemment bloquée ailleurs) donne des défis plus tôt et rend la mesure
inutilisable : si le tout premier run tombe au rang 1 ou 2, arrête, change d'IP (coupe/rallume la 4G pour en obtenir une
autre) et recommence la série, sans mélanger les deux IP dans une même série.

Le lanceur note l'IP de sortie dans chaque ligne (`--ip auto` : un seul GET vers `api.ipify.org` avant chaque run ; ou
`--ip 1.2.3.4`, ou `--ip aucune`). Si la 4G change d'IP en cours de série, la colonne `ip` le montre.

## Lancer

Depuis `~/dev/wisp`. D'abord à blanc (affiche les commandes, ne lance rien, n'écrit rien) :

```bash
uv run python scripts/c3_datadome.py lancer --a-blanc
```

**Étape 0 (recommandée, une fois) : confirmer la recette sur une page.** Regarde le site dans ton navigateur, repère l'adresse
de la page de liste du catalogue, et vérifie les sélecteurs (voir « À confirmer »). Pour une page de départ qui n'est pas la
racine, sans toucher à la recette :

```bash
uv run python scripts/c3_datadome.py lancer --a-blanc --depart "https://bounty-nodejs.datashield.co/<chemin du catalogue>"
```

**Runs alternés, une IP fraîche par run** (8 répétitions par bras par défaut) :

```bash
# La MÊME commande, relancée après chaque bascule 4G (mode avion ON puis OFF). Elle joue le run suivant de la série
# (base-01, levier-01, base-02, levier-02…), puis REFUSE (code 2) dès que l'IP est celle du run précédent.
uv run python scripts/c3_datadome.py lancer --serie c3-v2-2026-12-10 -n 8
```

Séquence : lancer (run 1 joué) → le lanceur enchaîne, voit la même IP, refuse → bascule 4G → relancer la même commande (run 2 joué)
→ … soit 16 lancements pour `-n 8`. Un run déjà dans le relevé n'est jamais rejoué. `--meme-ip-ok` lève le refus (runs très
espacés sur une même IP) ; une IP illisible (service d'écho injoignable) est refusée aussi, faute de pouvoir dire qu'elle est fraîche.

Options utiles : `-n 6` à `-n 10` (répétitions par bras), `--pause 600` (entre deux runs d'un même lancement), `--pages-max 20`,
`--depart <adresse>`, `--ip auto|<adresse>|aucune`, `--demander-type` (le script te demande, après un défi, ce que tu as vu :
`s` surimpression, `i` interstitiel, `d` device_check, `b` blocage dur ; la fenêtre Chrome est celle de Wisp, visible),
`--ordre base-puis-levier` (ancien ordre, déconseillé).

Si un run est interrompu (Ctrl-C, panne), relance **la même commande** : les runs déjà dans le relevé sont sautés.

### Ordre des runs

Par défaut : **alterné** (base, levier, base, levier…), pour que la dérive du site ou de l'IP pèse autant sur les deux bras ;
l'ordre réellement joué est écrit dans `serie.json` (`ordre_reel`). Chaque run exige une IP différente de celle du run précédent
(indépendance : la réputation DataDome s'accumule sur une IP). Garde le même réseau (4G) et la pause.

### Bilan

`uv run python scripts/c3_datadome.py bilan outputs/c3-datadome/<série>` : métrique = **pages tenues avant blocage** (pages lues
avant la page de défi). Un run **sans blocage** est *censuré* à ses pages lues (borne basse : gardé, jamais exclu) ; le bilan dit
combien de runs sont censurés par bras. Il donne médiane, dispersion, recouvrement des deux bras et test de permutation.

## Ce que le lanceur écrit

Dans `outputs/c3-datadome/<série>/` (ignoré par git) :

- `releve.csv` et `releve.jsonl` : **une ligne par run** (ouvrable dans Excel / `jq`) ;
- `serie.json` : les réglages de la série (recette et son empreinte, N, ordre prévu et `ordre_reel`, pages max, constantes) ;
- `<bras>-<NN>/` : la sortie de `wisp recolte lancer` du run (`passe-001/resume.json`, `etat.sqlite3`, `journal.txt`).

Colonnes du relevé :

| Colonne | Sens |
|---|---|
| `serie`, `run`, `bras`, `repetition` | identité du run ; `bras` = `base` ou `levier` |
| `horodatage_debut`, `horodatage_fin`, `duree_s` | quand, combien de temps |
| `ip` | IP de sortie (auto-détectée ou donnée) |
| `lecture_humaine` | `True` pour le levier |
| **`rang_page`** | **le critère** : rang, parmi toutes les pages lues (listes et fiches), de la page où le défi (ou le blocage) est tombé = pages lues avant + 1. Vide si aucune alerte |
| `rang_fiche` | idem parmi les seules fiches, quand la page d'alerte est une fiche |
| `pages_lues` | pages lues avant l'arrêt (ou au total si pas d'alerte) |
| `issue` | `passe_sans_defi` (aucune alerte), `defi_affiche` (Wisp a reconnu un défi), `bloque` (refus sans défi : 403 sec, 429, etc.), `erreur` (pas de `resume.json`, délai dépassé) |
| `type_defi` | `surimpression`, `interstitiel`, `device_check`, `blocage_dur`, `defi_a_classer`, `aucun` (voir limites) |
| `type_defi_confirme` | ce que **tu** as vu à l'écran (rempli par `--demander-type`, ou à la main dans le CSV) |
| `signe`, `detail`, `statut_http`, `adresse_alerte` | l'alerte telle que Wisp l'a écrite |
| `code_sortie`, `dossier` | code de `wisp` (0 fini, 1 arrêt sur défi, 3 arrêt sur alerte, -1 délai dépassé) et dossier du run |

## Lire le résultat

```bash
uv run python scripts/c3_datadome.py bilan outputs/c3-datadome/<série>
```

Le bilan donne, par bras : les rangs, la médiane, la dispersion ; si les distributions se recouvrent ; et un test de
permutation (différence des moyennes, p-valeurs). Un run **sans défi** est « censuré » : il compte pour `pages_lues + 1`
(borne basse) et son nombre est dit à part.

**Règle de lecture** (celle du protocole) : un gain n'est retenu que s'il sort du bruit, c'est-à-dire des distributions
qui ne se recouvrent pas, ou un p bas sur 6 à 10 points par bras. Un passage réussi n'est pas une preuve ; une seule
condition (une IP, une heure) non plus. Écris la conclusion avec ses réserves (une IP, un site, un jour) ; la variabilité
de DataDome domine souvent (voir la note du 08/12).

## À confirmer au premier run (rien n'est vérifié sur le site)

1. **La page de départ.** La recette part de la racine `https://bounty-nodejs.datashield.co/`. Si le catalogue est ailleurs :
   `--depart` ou ligne `depart` de la recette.
2. **Les sélecteurs de la marche.** Les liens de fiches (`main a[href], article a[href], .card a[href], …`) et de page
   suivante (`a[rel='next'], li.next a, a.next, .pagination …`) sont **génériques**, écrits sans voir le site. Si la marche
   reste sur la première page, ou saute dans le menu, resserre-les dans `exemples/c3-datadome-bounty.yaml`
   (`wisp recolte essayer exemples/c3-datadome-bounty.yaml <adresse> --moteur navigateur` lit **une** page et montre ses
   liens : à faire une fois, sur ta 4G, en acceptant que ce soit une requête réelle). Le motif d'adresse `^/.*$` est
   volontairement permissif, et aucun `requis` n'est posé : une page sans lui arrêterait la passe pour une autre raison
   qu'un défi et fausserait le rang.
3. **Le type de défi.** Wisp ne garde pas le corps de la page : le lanceur ne sait distinguer que `blocage_dur` (refus sans
   page de défi) du défi, et reconnaît `interstitiel` ou `device_check` seulement si l'alerte contient ces mots. Tout autre
   défi sort en `defi_a_classer` : surimpression ou interstitiel sont à noter **à l'œil** (`--demander-type`, colonne
   `type_defi_confirme`). Si tu veux l'automatiser ensuite, il faudra que Wisp écrive l'URL du cadre du défi
   (`…/captcha/…` ou `…/interstitial/…`) dans l'alerte : non fait ici (hors périmètre du kit).
4. **Le rythme** (3 / 8 / 20 s, 120 pages par heure) est un choix de départ, pas une mesure. Il doit rester le même pour les
   deux bras.
5. **Le rang compte les pages de liste.** Un « défi à la fiche 4 » du 08/12 est ici `rang_fiche` ; `rang_page` compte aussi
   la liste (et les pages de pagination). Les deux sont relevés ; compare toujours une même colonne d'un bras à l'autre.
6. **Chrome.** Le moteur est `navigateur` (vrai Chrome, fenêtre visible). Le premier lancement d'un run peut demander
   l'accès de Chrome à l'écran ; une fenêtre qui se ferme à la fin du run est normale. Un run dure plusieurs minutes (le levier
   plus longtemps : le séjour humain par page).

## Ce que le kit n'a pas fait

- Aucune requête vers `datashield.co`, `captcha-delivery.com`, `datadome.co` ni aucun site réel. La seule requête réseau que
  le lanceur peut faire seul est la détection d'IP (`--ip auto`, un GET vers `api.ipify.org`), au moment où **tu** le lances.
- Aucun solveur de CAPTCHA, aucune forge de token, aucune rotation d'IP.
- Validé localement seulement : tests unitaires (fixtures de `resume.json`), et une série de bout en bout contre un faux
  site `127.0.0.1` qui sert une page de défi à la 3e fiche (moteur `http` dans les tests ; un run `navigateur` avec
  `--lecture-humaine` a aussi été joué à la main contre ce faux site : défi relevé au rang de page 4, rang de fiche 3).
