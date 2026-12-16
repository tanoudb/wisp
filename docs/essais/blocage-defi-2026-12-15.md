# Un blocage Cloudflare (`403` « Attention Required! ») n'attend plus le délai de défi

Mesure du 2026-12-15 (Mac mini, Chrome 158, Patchright), par l'agent `core`, carte `t_92d7d4dc`. La carte
de suite de `t_9fe9cfa0` (`docs/essais/defi-par-defaut-2026-12-14.md`) : la page `403` « Attention Required! |
Cloudflare » n'a jamais cessé de l'être à 30 s (35,2 s), 45 s (47,3 s) ni 60 s (62,2 s) ; c'est un **blocage**,
pas une vérification qui passe, et la façade y brûlait tout le budget de défi (étape `défi` = 30 000 ms).

## Ce qui change dans le code

- `src/wisp/sentinelle.py` : `detecter_blocage(html, *, titre=None, statut=None, entetes=None)` dit le motif
  d'un **blocage** Cloudflare (`statut 403/429` au titre « Attention Required » ou « You have been blocked »,
  corps « you have been blocked », erreur 1020/1015 `<span class="cf-error-code">`), ou None. Un `2xx`, une
  vérification que `detecter_defi` reconnaît (titre « Just a moment… », formulaire de défi, Turnstile,
  `challenges.cloudflare.com`, `cf-mitigated: challenge`), ou un statut inconnu sans marque, ne sont pas un
  blocage. `detecter_defi` dit dans sa docstring qu'un blocage n'est pas un défi (None chez lui).
- `src/wisp/api.py` : `_TITRES_DEFI` ne porte plus « attention required » (ce n'est pas un titre de
  vérification). `_attendre_fin_du_defi` et `_attendre_fin_du_defi_async` reçoivent `statut` : pour un `403`/`429`
  (ou un statut inconnu) ils regardent d'abord `detecter_blocage` et rendent `(False, "blocage (statut …, titre
  « … »)")` **sans aucune attente** ; une vérification garde la boucle d'une seconde par regard jusqu'à
  `delai_defi_s` (30 s, `DELAI_DEFI_S_DEFAUT`). `_erreur_de_defi` écrit le message une fois pour les deux
  chaînes : un blocage dit « Blocage pour <url> : statut …, titre « … », erreur Cloudflare … », une vérification
  dit « Défi non passé pour <url> (après N s) : … ».
- `src/wisp/gardes.py` : `refus_explicite` dit qu'un blocage Cloudflare (`403` « Attention Required! ») n'est
  pas un refus explicite (None) : l'hôte n'est pas arrêté, la façade le dit `DefiNonPasse` (« blocage »).
- `README.md` § façade, docstrings de `DefiNonPasse`, `_lire_detail`, `lire_page_detail`, `lire_page`,
  `sentinelle`, `gardes`.

## Mesure avant / après (même faux site local, 5 583 o de HTML, `delai_defi_s=30`)

Sondes : `outputs/defi-blocage-2026-12-15/mesure_blocage_avant.py` (ancien geste remis dans le seul processus :
titre `attention required` dans `_TITRES_DEFI`, `detecter_blocage` coupé) et `mesure_blocage.py` (code du dépôt).
Aucun site extérieur n'est visité : un serveur HTTP sur `127.0.0.1`, un vrai Chrome (Patchright), trois essais
par cas. L'ancien geste sur ce faux site reproduit les 35,2 s de la mesure publique du 14/12 (31,2 s ici, l'écart
est le lancement de Chrome et le réseau local).

| Cas (vrai Chrome, `delai_defi_s=30`) | Avant (ancien geste) | Après (code du dépôt) |
| --- | --- | --- |
| `403` « Attention Required! \| Cloudflare », erreur 1020 | `DefiNonPasse` en **31,2 s**, étape `défi` **30 203 ms** (30 attentes) | `DefiNonPasse` en **1,00 s** (0,93–1,12 s), étape `défi` **45 ms** (33–52 ms), **aucune attente d'une seconde** |
| Vérification « Just a moment… » qui passe en 2 s (meta refresh, formulaire de défi) | — | page lue en **3,65 s** (3,54–4,22 s), étape `défi` **2 347 ms** (2 043–3 052 ms) : elle garde son budget |

Le message après, pour le blocage : `Blocage pour http://127.0.0.1:…/bloque : statut 403, titre « Attention
Required! | Cloudflare », erreur Cloudflare 1020 — la page bloquée n'est jamais rendue comme lue`. Pour la
vérification qui ne passe pas, le message reste `Défi non passé pour … (après N s) : …`.

## Tests

- `tests/test_api_detail.py` : `test_un_blocage_403_rend_tout_de_suite_et_dit_blocage_statut_titre` (aucune
  attente, message « blocage » + statut 403 + titre), `test_un_blocage_429_you_have_been_blocked_rend_tout_de_suite`,
  `test_l_erreur_1015_est_un_blocage_meme_sans_titre_attention_required`,
  `test_une_verification_qui_passe_garde_son_budget_et_est_lue` (deux regards puis page lue),
  `test_une_page_200_au_titre_attention_required_n_est_pas_un_blocage`.
- `tests/test_defis.py` : `test_detecter_blocage_distingue_un_blocage_d_une_verification` (1020, 1015, 429,
  titre seul, vérification, 200, `cf-mitigated: challenge`).
- `tests/test_gardes.py` : `test_un_blocage_cloudflare_n_est_pas_un_refus_explicite`.
- Mesure du 14/12 : `test_blocage[title_sans_fin]` (durée sous charge) reste vert seul, 13/13 ; il n'est pas
  touché par ce changement (aucune expression régulière ajoutée sur ce chemin).
