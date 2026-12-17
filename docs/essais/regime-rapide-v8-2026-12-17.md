# Banc du régime rapide, voie `api` sur le réseau réel — protocole v8, 2026-12-17

Carte `t_48cd82c2` (suite de `t_a40f10fb`). Protocole écrit d'avance :
`docs/ia/objectifs-et-metriques-v8.md` ; décision : `docs/essais/banc-api-reseau-reel-2026-12-17.md`.
Rapport **généré** par `ecosysteme-hermes/outils/sondes-wisp/sonde_vinted_v8.py rapport`
(sorties sous le SSD : `ecosysteme-hermes/cache/regime-rapide-v8-2026-12-17/`, `resultats.json`) ;
jamais retouché à la main. Aucun critère n'a été changé après la mesure.

## Jeu (écrit d'avance, le même pour les deux bras)

- **Cible** : `https://www.vinted.fr/catalog?search_text=mini%20pc`, page 1 (recette livrée `vinted-liste.yaml`), ses 96 adresses de
  fiches, gardées une fois avant les deux bras (`adresses.json`) ; le même ordre pour les deux bras.
- **8 blocs de 12 adresses** dans l'ordre de la liste : chaque bloc = **une passe**
  `api.lire_pages(urls_du_bloc, workers=w)` (un Chrome par passe, un onglet par adresse), dans un
  sous-processus neuf (`WISP_RACINE` et `TMPDIR` neufs sous le SSD : aucune mémoire d'un bloc à l'autre).
- **Bras** : témoin `workers=4` ; changement `workers=8` (`api.TRAVAUX_DEFAUT = 8`). Même code
  (geste 429 en place : `_attente_de_limite` 2 s puis 4 s, `ESSAIS_LIMITE` 2, `_Porte` resserrée à 1 au
  premier 429), même Chrome (`channel=chrome`, headful, profil neuf par passe), `robots.txt` ignoré (le défaut).
- **Alternance** : bloc pair → 4 puis 8 ; bloc impair → 8 puis 4 (16 passes).
- **Appariement par bloc** (changement − témoin) ; **IC 95 %** par bootstrap sur les 8 blocs appariés
  (2000 tirages, graine 20261213).
- **Lecture de la liste** : la recette livrée `vinted-liste.yaml` lue une fois avant les deux bras, en
  `navigateur` (0 : 96 adresses, 53.35 s, {'annonces': 96}) ;
  le HTTP seul (`curl_cffi`) a rendu le code 1 en 0.61 s :
  « signe d'alerte (statut 403 : WAF probable, cloudflare (en-tête cf-ray)) » (0 adresse) — la même recette livrée, pas un autre jeu.

## Résultats par passe

| bloc | ordre des bras | `workers` | durée (s) | vitesse (fiches/s) | s/fiche | fiches lues | exactitude | 429 | 403 | erreurs | requêtes | défis |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 0 | 4 → 8 | 4 | 43.29 | 0.277 | 3.607 | 8/12 | 66.67 % | 4 | 0 | 4 | 8 | 4 |
| 0 | 4 → 8 | 8 | 37.06 | 0.324 | 3.088 | 4/12 | 33.33 % | 8 | 0 | 8 | 4 | 8 |
| 1 | 8 → 4 | 8 | 37.41 | 0.321 | 3.118 | 4/12 | 33.33 % | 8 | 0 | 8 | 4 | 8 |
| 1 | 8 → 4 | 4 | 39.38 | 0.305 | 3.282 | 8/12 | 66.67 % | 4 | 0 | 4 | 8 | 4 |
| 2 | 4 → 8 | 4 | 55.52 | 0.216 | 4.627 | 8/12 | 66.67 % | 4 | 0 | 4 | 8 | 4 |
| 2 | 4 → 8 | 8 | 36.92 | 0.325 | 3.077 | 4/12 | 33.33 % | 8 | 0 | 8 | 4 | 8 |
| 3 | 8 → 4 | 8 | 36.85 | 0.326 | 3.071 | 4/12 | 33.33 % | 8 | 0 | 8 | 4 | 8 |
| 3 | 8 → 4 | 4 | 40.43 | 0.297 | 3.369 | 8/12 | 66.67 % | 4 | 0 | 4 | 8 | 4 |
| 4 | 4 → 8 | 4 | 40.33 | 0.298 | 3.361 | 8/12 | 66.67 % | 4 | 0 | 4 | 8 | 4 |
| 4 | 4 → 8 | 8 | 37.70 | 0.318 | 3.141 | 4/12 | 33.33 % | 8 | 0 | 8 | 4 | 8 |
| 5 | 8 → 4 | 8 | 37.53 | 0.320 | 3.127 | 4/12 | 33.33 % | 8 | 0 | 8 | 4 | 8 |
| 5 | 8 → 4 | 4 | 39.05 | 0.307 | 3.254 | 8/12 | 66.67 % | 4 | 0 | 4 | 8 | 4 |
| 6 | 4 → 8 | 4 | 41.29 | 0.291 | 3.441 | 8/12 | 66.67 % | 4 | 0 | 4 | 8 | 4 |
| 6 | 4 → 8 | 8 | 42.55 | 0.282 | 3.546 | 4/12 | 33.33 % | 8 | 0 | 8 | 4 | 8 |
| 7 | 8 → 4 | 8 | 43.69 | 0.275 | 3.641 | 4/12 | 33.33 % | 8 | 0 | 8 | 4 | 8 |
| 7 | 8 → 4 | 4 | 42.00 | 0.286 | 3.500 | 8/12 | 66.67 % | 4 | 0 | 4 | 8 | 4 |

### Moyennes par bras

| bras | passes | durée moyenne (s) | vitesse moyenne (fiches/s) | s/fiche moyen | fiches lues | exactitude | 429 | 403 | erreurs | requêtes | défis |
|---|---|---|---|---|---|---|---|---|---|---|---|
| `workers=4` | 8 | 42.66 | 0.285 | 3.555 | 64/96 | 66.67 % | 32 | 0 | 32 | 64 | 32 |
| `workers=8` | 8 | 38.71 | 0.311 | 3.226 | 32/96 | 33.33 % | 64 | 0 | 64 | 32 | 64 |

## Écarts appariés par bloc (changement − témoin)

| bloc | vitesse 4 (fiches/s) | vitesse 8 (fiches/s) | écart vitesse | 429 4 (pts) | 429 8 (pts) | écart 429 | 403 4 (pts) | 403 8 (pts) | écart 403 | exactitude 4 | exactitude 8 | écart exactitude |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 0 | 0.277 | 0.324 | +0.047 | 33.33 | 66.67 | +33.33 | 0.00 | 0.00 | +0.00 | 66.67 % | 33.33 % | -33.33 |
| 1 | 0.305 | 0.321 | +0.016 | 33.33 | 66.67 | +33.33 | 0.00 | 0.00 | +0.00 | 66.67 % | 33.33 % | -33.33 |
| 2 | 0.216 | 0.325 | +0.109 | 33.33 | 66.67 | +33.33 | 0.00 | 0.00 | +0.00 | 66.67 % | 33.33 % | -33.33 |
| 3 | 0.297 | 0.326 | +0.029 | 33.33 | 66.67 | +33.33 | 0.00 | 0.00 | +0.00 | 66.67 % | 33.33 % | -33.33 |
| 4 | 0.298 | 0.318 | +0.021 | 33.33 | 66.67 | +33.33 | 0.00 | 0.00 | +0.00 | 66.67 % | 33.33 % | -33.33 |
| 5 | 0.307 | 0.320 | +0.013 | 33.33 | 66.67 | +33.33 | 0.00 | 0.00 | +0.00 | 66.67 % | 33.33 % | -33.33 |
| 6 | 0.291 | 0.282 | -0.009 | 33.33 | 66.67 | +33.33 | 0.00 | 0.00 | +0.00 | 66.67 % | 33.33 % | -33.33 |
| 7 | 0.286 | 0.275 | -0.011 | 33.33 | 66.67 | +33.33 | 0.00 | 0.00 | +0.00 | 66.67 % | 33.33 % | -33.33 |

## IC 95 % et verdict

- Écart de vitesse (changement − témoin) : **+0.0267 fiches/s**, IC 95 % [+0.0054 ; +0.0554], 8 blocs appariés.
- Écart de taux de 429 : **+33.3333 point**, IC 95 % [+33.3333 ; +33.3333].
- Écart de taux de 403 : **+0.0000 point**, IC 95 % [+0.0000 ; +0.0000].
- Écart d'exactitude : **-33.3340 point**, IC 95 % [-33.3340 ; -33.3340].
- Règle écrite d'avance : « Gain » = IC 95 % de l'écart de vitesse entièrement au-dessus de 0 → oui ; « Sans perte » = 429 et 403 au plus +1 point, exactitude au moins −1 point → non ; perte démontrée → oui.
- **Verdict : annulé**.
- Suite : le changement 4 → 8 est annulé ; `api.TRAVAUX_DEFAUT` revient à 4 (commit séparé).

## Résolution, erreurs et limites

- Durée d'une passe : de 36.85 à 55.52 s (médiane 39.85 s) ; au-dessus d'une seconde : la différence cherchée est résoluble.
- Passes fermées sur une erreur : 0 sur 16.
- **Défis** : 96 au total — 96 exception(s) `DefiNonPasse` (contenu de défi, après 30 s de délai de défi) et 0 `Reponse` de statut 403/429 au contenu de défi ; blocages : 0. Ils sont **comptés dans 429/403 selon leur statut** (pour une exception, qui ne porte pas de statut HTTP, comptés comme 429 dans le tableau) et **dits à part** (protocole v8).
- **`Reponse` rendues** : 0 de statut 429, 0 de statut 403 sur 96 `Reponse` non-exception (96 / 192 adresses). Les colonnes 429 et 403 du tableau comptent donc ici des exceptions de défi, pas des refus HTTP.
  Si ces défis étaient comptés comme 403 au lieu de 429, l'écart de 403 serait +33.33 point par bloc (comme l'écart de 429) : le verdict ne change pas.
- **Motif** : dans chaque passe, les défis sont exactement les `workers` premières adresses du bloc (la rafale initiale) ; les adresses suivantes sont des `Reponse` 200, toutes des fiches lues. `workers=8` perd donc 8 fiches sur 12 par passe (4 lues), `workers=4` en perd 4 (8 lues) ; le gain d'IC de vitesse (+0.0267 fiches/s, 12 / durée) vient de ce que le bras à 8 n'a que 4 adresses à lire après le défi, pas d'une lecture plus rapide. La perte d'exactitude et la hausse des défis/429 font tomber le verdict (« sans perte » faux).
- Autres statuts que 200/403/429 : 0.
- Code mesuré : `wisp` de la copie `wt/t_48cd82c2` (commit `c19a582`), `api.py` = `/Volumes/ssd 1 to /caches/worktrees/wisp/t_48cd82c2/src/wisp/api.py` (`TRAVAUX_DEFAUT` = 8, `ESSAIS_LIMITE` = 2).
- Requêtes = `Reponse` non-exception rendues par `lire_pages` (12 adresses au plus) ; une exception par
  adresse est comptée à part. Fiches lues = `Reponse` 200 portant un bloc `ld+json` `@type: Product`
  avec titre et prix non vides (jamais devinés).
- Limites écrites d'avance (protocole v8) : un seul hôte réel (Vinted) et une seule liste (page 1 d'une
  recherche) : l'IC mesure la variation d'un seul moment et d'un seul site ; les annonces peuvent
  disparaître entre les deux bras (les adresses gardées sont les mêmes pour tous) ; le geste 429 resserre
  la porte à 1 au premier 429 : dans un bloc de 12, le plafond 2 ne joue qu'au départ du bloc (les
  lectures initiales), pas la totalité d'un lot de 96 ; un gain mesuré ici ne prouve rien pour un autre site.
