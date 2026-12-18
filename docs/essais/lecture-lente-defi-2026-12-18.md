# Lecture derrière Cloudflare : le défi et les attentes réglées par l'appelant sortent des seuils de lenteur

Carte `t_911aeaec` (core), suite de la carte `produit` `t_52345934`. La carte `produit` a mesuré (18/12/2026) que
`lire_page_detail` de la façade lit enfin eWRC `/final-results` de la Balagne 2026 (`event/104271`) — **200 en 6,39 s**
avec `wisp 0.2.3` et le relais local `127.0.0.1:8890` → `192.168.1.201:8888` — mais que `wisp.api` dit
**`lecture lente`** à chaque lecture : « étape défi de 3145 ms (seuil 3000 ms) », « lecture lente … 6336 ms »
(seuil 5 000 ms). Trois lectures réelles : `défi` **2 181 / 3 145 / 3 201 ms**, lecture **5 940 / 6 037 / 6 336 ms** ;
`SEUIL_ETAPE_S = 3.0`, `SEUIL_LECTURE_S = 5.0` (`src/wisp/api.py`).

## Décision (core, 18/12/2026)

**Les attentes dont le délai est réglé par l'appelant sortent des seuils de lenteur** (`ATTENTES_REGLEES` : `défi` →
`delai_defi_s`, `attente` → `delai_attente_s`, `pose` → `delai_pose_s`). Leur durée reste **mesurée et rendue**
(`Reponse.etapes_ms`, `detail()`), mais elles ne sont plus dites « lecture lente » — ni par étape (`SEUIL_ETAPE_S`), ni
en tout (`SEUIL_LECTURE_S`) — et elles ne comptent pas dans le temps jugé (`_Chrono.lenteur_ms`). L'étape `indice`
(la lecture du contenu `page.content()` qui cherche l'indice de suite avant la pose) est séparée de la pose : elle reste
jugée par `SEUIL_ETAPE_S`.

**Les seuils restent 3 s et 5 s** (aucun relèvement) : mesuré sur la cible réelle, hors attentes réglées, les lectures
d'après durent **1 911–3 613 ms** et aucune étape ne dépasse 2 541 ms (`goto`) ; avant, la lecture entière (5 876–7 333
ms) était dite à chaque lecture (6/6) et le `défi` (2 181–3 201 ms, carte `t_52345934`) franchissait 3 s. Une attente
qui échoue a déjà sa trace : `DefiNonPasse` après `delai_defi_s` (30 s), `AttenteDepassee` après `delai_attente_s`
(30 s) ; la pose est bornée par `delai_pose_s` (1,5 s, mesurée 1 256–1 503 ms).

Pourquoi pas un relèvement : un défi Cloudflare qui passe dure 0,3–3,3 s (mesuré) et la pose 1,3–2,2 s ; relever les
seuils aurait compté ces attentes comme une lenteur de Wisp, et un défi de 4 s resterait dit « étape défi » alors
qu'il a son propre délai. Pourquoi pas garder les seuils tels quels : la lecture mesurée dépasse 5 s par la seule somme
`goto` + `défi` + `pose` à chaque page d'un site derrière Cloudflare — une lecture **normale**, pas une panne.

## Mesure avant / après (même cible, même relais, Chrome neuf par lecture)

Sonde hors dépôt : `ecosysteme-hermes/cache/lecture-lente-2026-12-18/mesure_lecture_lente.py`
(`--cible ewrc|vinted --etiquette avant|apres --essais 3`, sorties `resultats-<cible>-<étiquette>.json`).

| | avant (code de `hermes-dev`) | après 1 (`ATTENTES_REGLEES`, sans `indice`) | après 2 (+ étape `indice`) |
|---|---|---|---|
| lectures réussies | 6/6 (eWRC 3, Vinted 3) | 5/6 (eWRC 2, Vinted 3) + 1 `DefiNonPasse` | 6/6 (eWRC 3, Vinted 3) |
| lecture entière (total) | 5 876–7 333 ms | 5 027–7 833 ms | 4 467–6 036 ms |
| `défi` | 487–2 250 ms | 256–3 283 ms | 366–2 165 ms (eWRC 2 142–2 165 ; Vinted 366–373) |
| `attente` / `pose` | 0–88 / 1 414–2 246 ms | 0–103 / 1 015–1 631 ms | 0–91 / 1 256–1 503 ms |
| **hors attentes réglées** | **2 018–4 225 ms** | **1 652–5 210 ms** (4 sur 5 : 1 652–3 902) | **1 911–3 613 ms** |
| plus grande étape hors attentes | 2 629 ms (`goto`) | 4 218 ms (`goto`) | 2 541 ms (`goto`) |
| avertissements `wisp.api` | **1 « lecture lente » par lecture (6/6)** | **0 sur 4** ; 1 : `étape goto` + `lecture lente` | **0 (6/6)** |

### Avant (code de `hermes-dev`)

| cible | essai | `défi` | `attente` | `pose` | total | hors attentes | avertissements |
|---|---|---|---|---|---|---|---|
| eWRC | 1 | 2 168 | 88 | 1 414 | 7 333 | 3 663 | 1 « lecture lente » |
| eWRC | 2 | 2 250 | 46 | 1 562 | 5 876 | 2 018 | 1 « lecture lente » |
| eWRC | 3 | 2 219 | 8 | 1 492 | 7 088 | 3 369 | 1 « lecture lente » |
| Vinted | 1 | 655 | 0 | 1 806 | 5 913 | 3 452 | 1 « lecture lente » |
| Vinted | 2 | 487 | 0 | 1 654 | 6 366 | 4 225 | 1 « lecture lente » |
| Vinted | 3 | 806 | 0 | 2 246 | 6 947 | 3 895 | 1 « lecture lente » |

Les trois lectures de `produit` (défi 2 181 / 3 145 / 3 201 ms, lecture 5 940 / 6 037 / 6 336 ms) donnent, hors
`défi` seul : 3 759 / 2 892 / 3 135 ms — sous 5 000 ms, et le `défi` au-delà de 3 000 ms deux fois sur trois.

### Après 1 — `ATTENTES_REGLEES` (défi, attente, pose)

| cible | essai | `défi` | `attente` | `pose` | total | hors attentes | avertissements |
|---|---|---|---|---|---|---|---|
| eWRC | 1 | **3 283** | 103 | 1 599 | 7 833 | 2 848 | **0** (le défi > 3 s n'est plus dit) |
| eWRC | 2 | 30 000 (budget) | — | — | 32,15 s | — | 0 — `DefiNonPasse` (la vérification n'a pas cessé) |
| eWRC | 3 | 2 152 | 68 | 1 558 | 5 430 | 1 652 | **0** |
| Vinted | 1 | 314 | 0 | 1 015 | 6 539 | **5 210** | 2 : `étape goto de 4218 ms` + `lecture lente` |
| Vinted | 2 | 441 | 0 | 1 066 | 5 409 | 3 902 | **0** (`goto` 2 991 ms, sous 3 s) |
| Vinted | 3 | 256 | 0 | 1 631 | 5 027 | 3 140 | **0** |

La lecture Vinted 1 est un `goto` réellement lent (4 218 ms : le site a mis 4,2 s à répondre) : les seuils le nomment,
avec la pile — comportement attendu, non annulé. La lecture eWRC 2 (`DefiNonPasse` après 30 s, titre « Un instant… »)
est une vérification Cloudflare qui n'a pas cessé dans le délai : elle a déjà sa trace, hors seuils de lenteur.

### L'étape `pose` mesurée : `_indice_de_suite` était comptée dedans

Après 1, l'étape `pose` mesurait 1 599–1 631 ms (eWRC) et 1 015–1 631 ms (Vinted) alors que `delai_pose_s` vaut
1 500 ms. Sonde `ecosysteme-hermes/cache/lecture-lente-2026-12-18/sonde_pose.py` (une lecture Vinted, compteurs
autour de `_indice_de_suite` et `_poser_la_page`) : `indice` **292 ms**, `poser` **1 504 ms**, `pose` **1 797 ms** —
c'est la lecture du contenu (`page.content()`) qui cherchait l'indice de suite, comptée dans la pose, qui dépassait le
budget. Correctif : `_lire_detail` et `_lire_detail_async` marquent `indice` avant la pose
(`suite = _indice_de_suite(page)` → `chrono.marquer("indice")`, puis la pose si `suite` est faux). `indice` est jugée
par `SEUIL_ETAPE_S`, `pose` n'est plus que `_poser_la_page`.

### Après 2 — avec l'étape `indice`

| cible | essai | `défi` | `attente` | `indice` | `pose` | total | hors attentes | avertissements |
|---|---|---|---|---|---|---|---|---|
| eWRC | 1 | 2 142 | 8 | 55 | 1 503 | 5 758 | 2 105 | **0** |
| eWRC | 2 | 2 164 | 7 | 53 | 1 256 | 5 338 | 1 911 | **0** |
| eWRC | 3 | 2 165 | 91 | 55 | 1 502 | 6 036 | 2 278 | **0** |
| Vinted | 1 | 366 | 0 | 156 | 1 286 | 5 265 | 3 613 | **0** |
| Vinted | 2 | 373 | 0 | 290 | 1 501 | 4 553 | 2 679 | **0** |
| Vinted | 3 | 368 | 0 | 259 | 1 502 | 4 467 | 2 597 | **0** |

La pose tient maintenant dans son budget (1 256–1 503 ms pour 1 500 ms), l'`indice` est nommé (53–290 ms) et les
seuils ne disent plus rien sur ces six lectures.

## Correctif

`src/wisp/api.py` :

- `ATTENTES_REGLEES = frozenset({"défi", "attente", "pose"})` (`__all__`), avec le commentaire de la mesure.
- `_Chrono.marquer` : une étape de `ATTENTES_REGLEES` n'est jamais dite au journal (elle reste notée dans
  `etapes_ms`).
- `_Chrono.lenteur_ms` : `total_ms` moins les durées de `ATTENTES_REGLEES` ; c'est ce temps que juge
  `SEUIL_LECTURE_S`.
- `_journaliser_lecture` : le `warning` dit « lecture lente de <url> : <lenteur> ms hors attentes réglées (défi,
  attente, pose), <total> ms au total (<détail>) » ; le `debug` dit toujours le total et le détail.
- `_lire_detail` / `_lire_detail_async` : étape `indice` (`_indice_de_suite` / `_indice_de_suite_async`) avant la
  pose, sous `POSE_SEULEMENT_SANS_SUITE` ; la pose ne couvre plus que `_poser_la_page`.
- Docstrings (`_lire_detail`, `_Chrono`, `_journaliser_lecture`) et commentaire des seuils.

Inchangés : `SEUIL_ETAPE_S = 3.0`, `SEUIL_LECTURE_S = 5.0`, `DELAI_DEFI_S_DEFAUT = 30`,
`DELAI_ATTENTE_S_DEFAUT = 30.0`, `DELAI_POSE_S_DEFAUT = 1.5`, la veille de fermeture (`SEUIL_ETAPE_S`), le moteur
(`moteur.py` : `défis` et `interaction` y sont déjà marqués `annoncer=False`, `SEUIL_LECTURE_S = 12 s`).

`tests/test_api_etapes.py` (15 → 18 essais) : `test_la_facade_expose_ses_seuils` (la constante et `__all__`) ;
`test_les_attentes_reglees_ne_franchissent_pas_les_seuils` (défi, attente, pose à 20 ms avec seuils 10 ms : aucun
avertissement, durées notées) ; `test_la_lecture_lente_hors_attentes_dit_le_total_et_le_detail` (lenteur hors
attentes 20 ms, défi 10 ms : le `warning` dit la lenteur et le total, le détail dit le défi) ;
`test_l_indice_de_suite_est_lu_hors_du_budget_de_pose` (le contenu qui attend 20 ms est l'étape `indice`, la pose
avec `delai_pose_s=0` reste à 0 ms) ; liste des étapes avec `indice`.

## Tests

- `tests/test_api_etapes.py` **18 verts** (1,23 s) ; ciblés par l'API (`test_api_etapes.py test_api_detail.py
  test_api_lot.py test_api_lot_reel.py test_api_attente.py test_duree_par_etape.py`) : **115 verts** (34,95 s).
- Suite complète `-n 12` (temporaires SSD) : **3 978 passés, 3 budgets de temps sous charge** —
  `test_memoire_producteur::test_bloc_structurel_moins_de_2_ms` (2,30 ms pour 2 ms), `test_api_lot_reel::
  test_une_page_statique_ne_paie_plus_la_pose_entiere` (2 636 ms pour 2 500 ms), `test_reperage_lourd::
  test_une_page_de_pres_d_un_mo_est_analysee_en_moins_de_2_secondes` (3,1 s pour 2 s) — **les trois passent seuls**
  (`test_memoire_producteur.py test_api_lot_reel.py test_reperage_lourd.py` : 28 passés, 24,43 s) ; 14 min 56.
- `tests/test_documents_decision.py` 11 verts ; `ruff check src tests`, `ruff format --check src tests`, `pyright` :
  verts (0 erreur).

## Reste

- `SEUIL_ETAPE_S = 3 s` reste proche des `goto` mesurés sur Vinted (1 102–4 218 ms) : un `goto` de plus de 3 s est
  dit (un sur onze lectures mesurées) ; si ces avertissements se répètent, mesurer avant de relever.
- `DefiNonPasse` sur eWRC pendant la mesure après 1 (1/3) : la vérification Cloudflare n'a pas cessé en 30 s —
  événement du réseau, nommé par l'exception, aucun réglage touché.

## Mesures brutes

- `ecosysteme-hermes/cache/lecture-lente-2026-12-18/` : `mesure_lecture_lente.py`, `sonde_pose.py`,
  `resultats-{ewrc,vinted}-{avant,apres,apres-sans-indice}.json`, `journal-{ewrc,vinted}-{avant,apres}.txt`,
  `suite-complete.txt` (hors dépôt, SSD).
- Rapport de `produit` : `ecosysteme-hermes/rapports/rangs-classement-2026-12-18.md`.
