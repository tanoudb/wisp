# Une lecture de la façade prend parfois ~31 s : la fermeture du navigateur, nommée et mesurée

Mesure du 2026-12-14 (Mac mini, Chrome 158, Patchright), par l'agent `core`, carte `t_c4449a8c` : `produit` a
mesuré une lecture Chrome de `wisp.api` qui prend parfois **~31 s au lieu de 1,6 s**, et **réussit** (statut 200).
La façade ne disait rien : ni le lancement, ni la pose, ni un délai ne nommaient l'attente. Chaque étape d'une
lecture est maintenant chronométrée, et la prochaine occurrence laisse une trace nommée.

## Ce qui a été trouvé : les 30 s sont dans `nav.close()`

Deux mesures, l'une sous charge, l'autre déterministe :

- **sous charge**, la suite de Wisp (`-n 4`) tournant en même temps que 3 processus de la sonde (15 lectures
  chacun) : **6 lectures lentes sur 45** (tours 1 et 5 de chaque processus), toutes à **30 026–30 055 ms** dans
  l'étape `fermeture` ; les 39 autres à 1,8–2,2 s. Aucune autre étape ne dépasse 0,7 s (`pose` 618–691 ms,
  `lancement` 543–699 ms, `onglet` 470–720 ms, `goto` 10–24 ms).
- **déterministe** : le processus du navigateur gelé (`SIGSTOP`, il ne sort plus) — `nav.close()` attend
  **30,03 s** puis rend la main (30 022–30 070 ms sur 4 essais) ; `sync_playwright()` sans `nav.close()` attend
  aussi **30,04 s** ; `contexte.close()` attend, lui, **plus de 120 s** (aucune borne).

C'est donc la borne interne de Playwright (30 s) pour un navigateur qui ne sort pas : la lecture, elle, était
**déjà faite et correcte** — la `Reponse` porte la page lue, statut 200. La fermeture est un nettoyage, pas la
lecture.

## Ce que la façade fait maintenant

| Étape (`Reponse.etapes_ms`) | Ce qu'elle mesure | Repos | Sous charge (lecture lente) |
| --- | --- | --- | --- |
| `lancement` | `sync_playwright` + `chromium.launch` | 335–347 ms | 543–699 ms |
| `onglet` | `nav.new_page()` | 141–458 ms | 470–720 ms |
| `goto` | `page.goto(url, timeout=45000)` | 12–13 ms | 10–24 ms |
| `défi` | `_attendre_fin_du_defi` | 27–290 ms | 65–88 ms |
| `chargement` | `wait_for_load_state("domcontentloaded")` | 0 ms | 0 ms |
| `attente` | `_attendre_le_contenu` (sélecteur, texte, réseau) | 0 ms | 0 ms |
| `pose` | `_poser_la_page` (réseau au repos, DOM immobile) | 420–682 ms | 618–691 ms |
| `état` | en-têtes, statut, octets (`reponse.body()`) | 1 ms | 1 ms |
| `lecture` | `page.content()` / `inner_text` | 1 ms | 1 ms |
| `fermeture` | `nav.close()` | 70–101 ms | **30 026–30 055 ms** |

Trois traces pour la prochaine occurrence, aucune requête, aucune écriture :

1. **`Reponse.etapes_ms`** : chaque `Reponse` de la façade porte les durées de ses étapes (les projets les
   lisent ; une `Reponse` construite à la main par un moteur reste vide). `Reponse.duree_ms`, lui, ne compte
   **que la lecture** (il s'arrête avant la fermeture) : un projet qui veut la durée de la page lit `duree_ms`,
   pas l'horloge murale de l'appel.
2. **le journal `wisp.api`** : chaque lecture est dite en `debug` avec le détail de ses étapes ; une étape
   au-delà de **3 s** et une lecture au-delà de **5 s** sont dites en `warning`, avec la pile qui a attendu.
3. **l'annonce pendant l'attente** : une fermeture qui dure est annoncée au bout de **3 s** (« étape fermeture
   toujours en cours… », avec la pile du fil principal) : plus 30 s muettes, même quand la fermeture, elle, prend
   son temps.

La fermeture n'est **pas** coupée : Playwright n'expose aucun délai sur `close()`, et la fermeture depuis un
autre fil est refusée par l'API synchrone (mesuré : « cannot switch to a different thread »). Fermer d'abord
l'onglet, puis le navigateur, a été essayé (comme le recommande Playwright) : **1 lecture lente sur 45** sous
une charge comparable — la lenteur reste, le gain n'est pas établi, le changement a été annulé.

## Ce que les projets font en attendant (dit par `produit`, sa décision du 14/12 et son rapport)

Ne pas lancer les trois suites de l'écosystème **en même temps** sur cette machine : chacune ouvre plusieurs
Chrome, et les fermetures de navigateurs se gênent. Mesure de `produit` : 60 lectures seules → 0/60 lente ; 3
sondes ensemble → aucune lente ; 12 lancements bruts → 0,35 s ; la suite de la Veille sous `-n auto` → 4
passages à 37,2–37,7 s et 2 à 66,8 s / 67,9 s sur 6, avec ~30 s de plus dans une fermeture.

## Sonde rejouable

```
.venv/bin/python scripts/sonde_lecture_etapes.py lectures 30
.venv/bin/python scripts/sonde_lecture_etapes.py processus 3 --tours 15
```

La première monte son serveur en boucle locale (aucune requête ne sort du poste) et lit 30 fois : chaque lecture
imprime son total et son étape la plus longue. La seconde lance 3 processus **en même temps** (3 Chrome) : c'est
la charge qui fait apparaître la fermeture de 30 s — mesurée le 14/12 contre la suite de Wisp, 6 lectures
lentes sur 45, toutes en `fermeture`.
