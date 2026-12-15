# Le délai de défi de la façade reste **30 s** : le 32,1 s d'une lecture n'était pas le défi

Mesure du 2026-12-14 (Mac mini, Chrome 158, Patchright), par l'agent `core`, carte `t_9fe9cfa0`. La carte
demandait de relever le délai de défi par défaut de `wisp.api.lire_page_detail` de **30 s à 45 s**, sur la foi
d'une lecture de `https://www.interencheres.com/sitemap.sales.xml` qui avait pris **32,1 s** et réussi (13/12,
200 OK, 1 548 ventes FR). La mesure dit l'inverse : le défi de cette lecture ne prenait pas 30 s, et la même
adresse ne cesse pas d'être bloquée si on attend plus. **Le défaut reste à 30 s** ; il est désormais nommé
(`DELAI_DEFI_S_DEFAUT`) pour qu'un relèvement demande une mesure.

## Ce qui a été mesuré : 45 s et 60 s ne lisent aucune page de plus

Le même jour, trois lectures de la même adresse par la façade, avec le seul budget du défi changé (aucun
fichier touché par la mesure) :

| `delai_defi_s` | Résultat | Temps total | Étape `défi` (`Reponse.etapes_ms`) |
| --- | --- | --- | --- |
| **30** (défaut) | `DefiNonPasse` — page `403` « Attention Required! \\| Cloudflare » | **35,2 s** | 30 000 ms (le budget entier) |
| **45** | `DefiNonPasse` — la même page | **47,3 s** | 45 000 ms (le budget entier) |
| **60** | `DefiNonPasse` — la même page | **62,2 s** | 60 000 ms (le budget entier) |

Le serveur rend **403** (HTML de 5 583 o, texte de 694 o, `server: cloudflare`, sans `cf-mitigated`) : c'est
une page de **blocage**, pas une vérification qui passe. Attendre 45 s ou 60 s n'y change rien : la page ne
cesse jamais de l'être, et le budget est la seconde attendue une par regard (`_attendre_fin_du_defi`).
**Relever le défaut ajoute 15 attentes d'une seconde par page bloquée** : 15 s de plus par page, aucune page
lue de plus. Sur un lot de 153 adresses bloquées à `workers=4`, cela fait ~10 minutes de plus (28,7 min au lieu
de 19,1).

## D'où venaient les 30 s du 32,1 s : de la fermeture, pas du défi

La lecture du 13/12 n'a pas été chronométrée par étape (le chronomètre est du 14/12). Mais la mesure du
14/12 (`docs/essais/lecture-lente-2026-12-14.md`, carte `t_c4449a8c`) a trouvé où passent **les ~31 s d'une
lecture qui réussit** :

- **déterministe** : un Chrome gelé (`SIGSTOP`) fait attendre `nav.close()` **30,03 s** (30 022–30 070 ms sur
  4 essais), et `sync_playwright()` sans `nav.close()` 30,04 s ; une lecture aux 9 autres étapes sous 0,7 s.
- **sous charge** (suite de Wisp `-n 4` + 3 processus de sonde) : **6 lectures lentes sur 45**, toutes à
  30 026–30 055 ms dans l'étape **`fermeture`** ; les 39 autres à 1,8–2,2 s.

C'est la borne interne de Playwright (30 s) pour un navigateur qui ne sort pas : la page, elle, était **déjà
lue et correcte** (statut 200). Deux explications restaient possibles pour les 30 s du 32,1 s sans chrono : la
**fermeture** (mesurée, reproduite : 30,03 s déterministe, 6 lectures sur 45 sous charge) ou un défi passé
juste avant la dernière seconde du budget (jamais mesuré : une coïncidence, et le même sitemap servi aujourd'hui
en 403 ne passe ni à 45 s ni à 60 s). C'est la fermeture qui explique les ~31 s d'une lecture qui réussit ; le
32,1 s du 13/12 est ~1,6 à 2 s de lecture **plus** ~30 s de fermeture.

Et aucune mesure ne montre une vérification qui passe après 30 s d'attente : le 403 du jour montre exactement
l'inverse (un `défi` au budget entier **sans** lecture). Le relèvement de 30 à 45 s ne répare donc rien de
mesuré, et il renchérit chaque page bloquée.

## Ce qui change dans le code (aucun changement de valeur)

- `src/wisp/api.py` : le défaut est nommé **`DELAI_DEFI_S_DEFAUT = 30`** (commentaire qui dit la mesure), porté
  par les huit signatures qui l'écrivaient en clair (`lire_page_detail`, `lire_page`, `lire_pages` et les cinq
  gestes internes du lot), présent dans `__all__` et dans la docstring de `lire_page_detail`. La valeur ne bouge
  pas : 30 s, comme avant.
- `README.md` : la section de la façade dit que le délai de défi reste **30 s** (mesuré), et pourquoi.
- `tests/test_api_detail.py` : deux tests de plus. `test_le_delai_de_defi_par_defaut_reste_30_s` tient la
  constante, `__all__` et les trois signatures publiques d'accord ; `test_le_delai_de_defi_est_ce_qu_on_attend_vraiment`
  montre qu'un budget de 3 s fait exactement trois attentes d'une seconde (une page de vérification n'est jamais
  lue) : c'est ce qui donne le coût de 15 s par page bloquée.

## Ce que la mesure laisse à faire (carte créée, pas faite ici)

Un **blocage** (`403` « Attention Required! \\| Cloudflare ») n'est pas une vérification qui passe : la façade y
brûlait tout le budget (30 s, mesuré 60 s sans résultat) avant de rendre `DefiNonPasse`. **Fait le 15/12/2026**
(carte `t_92d7d4dc`, `docs/essais/blocage-defi-2026-12-15.md`) : `sentinelle.detecter_blocage` dit un blocage
(`403`/`429` « Attention Required », « You have been blocked », erreur 1020/1015), la façade le rend tout de
suite (`DefiNonPasse` nommé « blocage », statut, titre) sans brûler le budget — mesuré sur un faux site local :
31,2 s → 1,00 s, étape `défi` 30 203 ms → 45 ms ; seul un vrai défi (« Just a moment… »,
`challenges.cloudflare.com`) attend le budget et garde ses 30 s (`DELAI_DEFI_S_DEFAUT`).

## Sonde rejouable

```
.venv/bin/python <sonde>/mesure_defi_plus_long.py 30 45 60   # trois budgets, même adresse publique
.venv/bin/python <sonde>/mesure_bloc_interencheres.py        # statut, titre, en-têtes de la page
```

Les deux sondes lisent **une** adresse publique, sans compte ni achat, sans clic ni contournement de défi ; elles
n'écrivent rien dans le dépôt (`outputs/` est ignoré). Le 14/12, l'adresse répond **403** à ce Chrome : la
lecture de 13/12 (200) ne se rejoue plus telle quelle, ce qui est dit ici plutôt que supposé.
