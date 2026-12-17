# Banc du régime rapide, voie `api` après le geste 429 — décision du 17/12/2026

Carte `t_a40f10fb` (suite de `t_b783e138`). Ce document **décide** ce que mesure la voie `api` du banc du
régime rapide (`scripts/mesure_regime_rapide.py`, plafond 2 `api.TRAVAUX_DEFAUT` 4 → 8) après le geste 429
de `src/wisp/api.py` (`426a210`, fusionné le 16/12 : `_attente_de_limite` 2 s puis 4 s, `ESSAIS_LIMITE` 2,
`_Porte` resserrée à une lecture au premier 429). Aucun changement de `src/` : `TRAVAUX_DEFAUT` reste à 8.

## Ce qui a été constaté (mesuré)

### 1. Le protocole v6 ne décrit plus le code

- `api.TRAVAUX_DEFAUT = 8` (le changement 4 → 8 du 15/12, commit `0f97cf0`, est appliqué).
  `scripts/mesure_regime_rapide.py plafond 2` sort maintenant sur :
  `SystemExit: wisp.api.TRAVAUX_DEFAUT vaut 8 et non 4 : le protocole (v6) ne décrit plus le code`
  (`plafond_change(2)` vérifie la valeur d'aujourd'hui = 4).
- Le témoin du 15/12 (`outputs/regime-rapide/2026-12-15/temoin-api.json`, 180 passes en 1 623,9 s,
  `workers=4`) a été mesuré sur l'`api.py` de `4e174d5` (avant le geste 429). Le comparer au code
  d'aujourd'hui comparerait deux codes, pas le plafond 2.
- Un bras du protocole v6 sur le code d'aujourd'hui demanderait les deux bras refaits (le témoin et le
  changement, sur le code actuel) : voir le coût ci-dessous.

### 2. Sur le code d'aujourd'hui, le faux site voie `api` est dominé par les 429 en rafale

Sonde de coût du 17/12 (`ecosysteme-hermes/cache/sonde-regime-api-2026-12-17/sonde.py`, sortie
`sonde.jsonl` ; mêmes hôtes du jeu 1200–1259, mêmes 40 fiches tirées par `fiches_de_l_hote`, jour 0, un
appel `api.lire_pages(urls, workers=w)` par essai, faux site local `SiteMesure`) :

| hôte | règle du jeu | `workers` | durée | requêtes servies (statuts) | fiches 200 |
|---|---|---|---|---|---|
| `hote-1205.localhost` | 429 en rafale (35 hôtes sur 60) | 8 | **58,97 s** | 79 : 33 × 403 + 46 × 429 | 0 |
| `hote-1205.localhost` | idem | 4 | **61,08 s** | 78 : 33 × 403 + 45 × 429 | 0 |
| `hote-1203.localhost` | sans 429 | 8 | **5,16 s** | 40 × 200 | 40 |
| `hote-1203.localhost` | sans 429 | 4 | **8,82 s** | 40 × 200 | 40 |

- Sur l'hôte à 429, `workers=8` et `workers=4` prennent le même temps (~59–61 s) : le geste 429 resserre la
  porte à une lecture au premier 429, attend 2 s puis 4 s (les 429 sont relus : 46 et 45 réponses 429 vues
  par le site pour 79 et 78 requêtes), et le plafond 2 n'y joue plus.
- Une passe sur `hote-1205` est passée de 5,2 s (`4e174d5`) à ~59 s (`ca69371`) ; `hote-1206` 67,5 s
  (`t_b783e138`).
- Coût d'un bras du protocole v6 sur le code d'aujourd'hui : 35 hôtes × 3 jours × ~60 s ≈ 1 h 45, plus
  25 hôtes × 3 jours × ~6 s ≈ 7 min → ~1 h 50 par bras, ~3 h 40 pour les deux (témoin et changement), au
  lieu de 1 624 s + 958 s le 15/12 (43 min).
- Avec le geste en place, la médiane des passes resterait au-dessus d'une seconde (~60 s) : la résolution du
  protocole v6 serait tenue, mais ce qu'il mesurerait serait l'attente sur les 429 du faux site, pas le
  plafond 2.
- Le rapport v6 du 15/12 le disait déjà : « L'écart de vitesse mesure la capacité du faux site local et du
  Chrome de ce poste (le nombre d'onglets qu'il tient), pas la latence d'un vrai réseau : un gain mesuré ici ne
  prouve rien pour un site réel hors du protocole. »

## Décision

**La voie `api` du banc du régime rapide (plafond 2, `api.lire_pages`, `api.TRAVAUX_DEFAUT`) se mesure sur
le réseau réel autorisé — Vinted, accord d'Ethan du 16/12/2026 (« on a full autorisation ») —, plus sur le
faux site.** La voie `recolte` (plafonds 1, 4, 5) et les mesures du faux site qui ne passent pas par
`api.lire_pages` restent comme avant : le geste 429 ne les touche pas.

- **Protocole** : `docs/ia/objectifs-et-metriques-v8.md`, écrit d'avance (17/12/2026) : la page 1 de la
  recherche Vinted (`catalog?search_text=mini%20pc`), 96 adresses de fiches en 8 blocs de 12, appariement par
  bloc, `workers` 4 contre 8, même règle de verdict que v6 (gain d'IC 95 % de vitesse au-dessus de 0 ET sans
  perte : 429 et 403 au plus +1 point, exactitude au moins −1 point).
- **Le protocole v6 ne se retouche pas** : il garde son jeu, son verdict et son rapport du 15/12
  (`docs/essais/regime-rapide-2026-12-15.md`), qui sont la mesure du plafond 2 sur l'ancien code (avant le
  geste 429) et sur le faux site. Le verdict « gardé » du 15/12 ne vaut plus pour le code d'aujourd'hui.
- **Aucun changement de `src/`** : `api.TRAVAUX_DEFAUT` reste à 8 ; `api.py` garde le geste 429. Un
  changement de `TRAVAUX_DEFAUT` n'aura lieu qu'après la mesure réelle du protocole v8 (si le verdict n'est
  pas « gardé », le changement 4 → 8 est annulé et `TRAVAUX_DEFAUT` revient à 4 ; sinon il reste à 8).
- **Le script `scripts/mesure_regime_rapide.py`** garde son garde-fou (il refuse `plafond 2` quand
  `TRAVAUX_DEFAUT` vaut 8 : « le protocole (v6) ne décrit plus le code ») et un commentaire dit que la voie
  `api` se mesure désormais sur le réseau réel (v8).

## Suite

Carte `t_48cd82c2` (core) : mesurer le plafond 2 sur le réseau réel (Vinted) avec le protocole v8 : garder
les 96 adresses de la page 1, jouer les 8 blocs × 2 bras (16 passes, un Chrome par passe, alternance des
bras), écrire le rapport `docs/essais/regime-rapide-v8-<date>.md` et dire le verdict (gardé, annulé, non
démontré).
