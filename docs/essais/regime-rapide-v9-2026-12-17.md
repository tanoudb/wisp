# Banc du régime rapide, voie `api` sur le réseau réel — protocole v9, 2026-12-17

Carte `t_6a00b401` (suite de `t_effff457`). Protocole écrit d'avance :
`docs/ia/objectifs-et-metriques-v9.md` ; décision : `docs/essais/banc-api-vinted-defi-2026-12-17.md` (façade corrigée `_suivre_le_document` : la `Reponse` est celle de la page relue).
Rapport **généré** par `ecosysteme-hermes/outils/sondes-wisp/sonde_vinted_v9.py rapport`
(sorties sous le SSD : `ecosysteme-hermes/cache/regime-rapide-v9-2026-12-17/`, `resultats.json`) ;
jamais retouché à la main. Aucun critère n'a été changé après la mesure.

## Jeu (écrit d'avance, le même pour les deux bras)

- **Cible** : `https://www.vinted.fr/catalog?search_text=mini%20pc`, page 1 (recette livrée `vinted-liste.yaml`), **relue en
  `navigateur` une fois avant les deux bras** ; ses 96 adresses de fiches, gardées dans
  `adresses.json` ; le même ordre pour les deux bras.
- **8 blocs de 12 adresses** dans l'ordre de la liste : chaque bloc = **une passe**
  `api.lire_pages(urls_du_bloc, workers=w, delai_defi_s=30)` (un Chrome neuf par passe, sans profil
  persistant ni échauffement, aucun clic, un onglet par adresse), dans un
  sous-processus neuf (`WISP_RACINE` et `TMPDIR` neufs sous le SSD : aucune mémoire d'un bloc à l'autre).
- **Bras** : témoin `workers=4` ; changement `workers=8` (`api.TRAVAUX_DEFAUT = 8`). Même code
  (façade corrigée du 17/12, geste 429 en place : `_attente_de_limite` 2 s puis 4 s, `ESSAIS_LIMITE` 2,
  `_Porte` resserrée à 1 au premier 429, `delai_defi_s` 30 s), même Chrome (`channel=chrome`, headful,
  profil neuf par passe), `robots.txt` ignoré (le défaut).
- **Alternance** : bloc pair → 4 puis 8 ; bloc impair → 8 puis 4 (16 passes).
- **Appariement par bloc** (changement − témoin) ; **IC 95 %** par bootstrap sur les 8 blocs appariés
  (2000 tirages, graine 20261213).

## Résultats par passe

| bloc | ordre des bras | `workers` | durée (s) | vitesse (fiches/s) | s/fiche | fiches lues | exactitude | 429 | 403 | erreurs | requêtes | défis | défis passés |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 0 | 4 → 8 | 4 | 13.12 | 0.915 | 1.093 | 12/12 | 100.00 % | 0 | 0 | 0 | 12 | 0 | 4 |
| 0 | 4 → 8 | 8 | 13.17 | 0.911 | 1.098 | 12/12 | 100.00 % | 0 | 0 | 0 | 12 | 0 | 8 |
| 1 | 8 → 4 | 8 | 34.31 | 0.350 | 2.859 | 0/12 | 0.00 % | 12 | 0 | 0 | 12 | 0 | 0 |
| 1 | 8 → 4 | 4 | 12.57 | 0.955 | 1.047 | 11/12 | 91.67 % | 0 | 0 | 0 | 12 | 0 | 4 |
| 2 | 4 → 8 | 4 | 13.79 | 0.870 | 1.149 | 12/12 | 100.00 % | 0 | 0 | 0 | 12 | 0 | 4 |
| 2 | 4 → 8 | 8 | 24.78 | 0.484 | 2.065 | 5/12 | 41.67 % | 7 | 0 | 0 | 12 | 0 | 5 |
| 3 | 8 → 4 | 8 | 41.39 | 0.290 | 3.449 | 12/12 | 100.00 % | 0 | 0 | 0 | 12 | 0 | 0 |
| 3 | 8 → 4 | 4 | 12.35 | 0.972 | 1.029 | 12/12 | 100.00 % | 0 | 0 | 0 | 12 | 0 | 4 |
| 4 | 4 → 8 | 4 | 31.13 | 0.386 | 2.594 | 11/12 | 91.67 % | 1 | 0 | 0 | 12 | 0 | 4 |
| 4 | 4 → 8 | 8 | 11.96 | 1.003 | 0.997 | 12/12 | 100.00 % | 0 | 0 | 0 | 12 | 0 | 8 |
| 5 | 8 → 4 | 8 | 13.31 | 0.902 | 1.109 | 12/12 | 100.00 % | 0 | 0 | 0 | 12 | 0 | 8 |
| 5 | 8 → 4 | 4 | 50.51 | 0.238 | 4.209 | 12/12 | 100.00 % | 0 | 0 | 0 | 12 | 0 | 1 |
| 6 | 4 → 8 | 4 | 12.60 | 0.953 | 1.050 | 12/12 | 100.00 % | 0 | 0 | 0 | 12 | 0 | 4 |
| 6 | 4 → 8 | 8 | 31.23 | 0.384 | 2.602 | 12/12 | 100.00 % | 0 | 0 | 0 | 12 | 0 | 7 |
| 7 | 8 → 4 | 8 | 12.75 | 0.941 | 1.062 | 12/12 | 100.00 % | 0 | 0 | 0 | 12 | 0 | 8 |
| 7 | 8 → 4 | 4 | 11.74 | 1.022 | 0.979 | 12/12 | 100.00 % | 0 | 0 | 0 | 12 | 0 | 4 |

### Moyennes par bras

| bras | passes | durée moyenne (s) | vitesse moyenne (fiches/s) | s/fiche moyen | fiches lues | exactitude | 429 | 403 | erreurs | requêtes | défis | défis passés |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| `workers=4` | 8 | 19.73 | 0.789 | 1.644 | 94/96 | 97.92 % | 1 | 0 | 0 | 96 | 0 | 29 |
| `workers=8` | 8 | 22.86 | 0.658 | 1.905 | 77/96 | 80.21 % | 19 | 0 | 0 | 96 | 0 | 44 |

## Écarts appariés par bloc (changement − témoin)

| bloc | vitesse 4 (fiches/s) | vitesse 8 (fiches/s) | écart vitesse | 429 4 (pts) | 429 8 (pts) | écart 429 | 403 4 (pts) | 403 8 (pts) | écart 403 | exactitude 4 | exactitude 8 | écart exactitude |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 0 | 0.915 | 0.911 | -0.004 | 0.00 | 0.00 | +0.00 | 0.00 | 0.00 | +0.00 | 100.00 % | 100.00 % | +0.00 |
| 1 | 0.955 | 0.350 | -0.605 | 0.00 | 100.00 | +100.00 | 0.00 | 0.00 | +0.00 | 91.67 % | 0.00 % | -91.67 |
| 2 | 0.870 | 0.484 | -0.386 | 0.00 | 58.33 | +58.33 | 0.00 | 0.00 | +0.00 | 100.00 % | 41.67 % | -58.33 |
| 3 | 0.972 | 0.290 | -0.682 | 0.00 | 0.00 | +0.00 | 0.00 | 0.00 | +0.00 | 100.00 % | 100.00 % | +0.00 |
| 4 | 0.386 | 1.003 | +0.618 | 8.33 | 0.00 | -8.33 | 0.00 | 0.00 | +0.00 | 91.67 % | 100.00 % | +8.33 |
| 5 | 0.238 | 0.902 | +0.664 | 0.00 | 0.00 | +0.00 | 0.00 | 0.00 | +0.00 | 100.00 % | 100.00 % | +0.00 |
| 6 | 0.953 | 0.384 | -0.568 | 0.00 | 0.00 | +0.00 | 0.00 | 0.00 | +0.00 | 100.00 % | 100.00 % | +0.00 |
| 7 | 1.022 | 0.941 | -0.081 | 0.00 | 0.00 | +0.00 | 0.00 | 0.00 | +0.00 | 100.00 % | 100.00 % | +0.00 |

## IC 95 % et verdict

- Écart de vitesse (changement − témoin) : **-0.1304 fiches/s**, IC 95 % [-0.4469 ; +0.2077], 8 blocs appariés.
- Écart de taux de 429 : **+18.7500 point**, IC 95 % [-2.0833 ; +45.8333].
- Écart de taux de 403 : **+0.0000 point**, IC 95 % [+0.0000 ; +0.0000].
- Écart d'exactitude : **-17.7084 point**, IC 95 % [-43.7500 ; +2.0833].
- Règle écrite d'avance : « Gain » = IC 95 % de l'écart de vitesse entièrement au-dessus de 0 → non ; « Sans perte » = 429 et 403 au plus +1 point, exactitude au moins −1 point → non ; perte démontrée → non.
- **Verdict : non démontré**.
- Suite : le changement 4 → 8 est annulé ; `api.TRAVAUX_DEFAUT` reste 4.

## Résolution, erreurs et limites

- Durée d'une passe : de 11.74 à 50.51 s (médiane 13.24 s) ; au-dessus d'une seconde : la différence cherchée est résoluble.
- Passes fermées sur une erreur : 0 sur 16.
- **Défis restants** (échecs) : 0 au total — 0 exception(s) `DefiNonPasse` (contenu de défi, après 30 s de délai de défi) et 0 `Reponse` de statut 403/429 au contenu de défi ; blocages : 0. Ils sont **comptés dans 429/403 selon leur statut** (pour une exception, qui ne porte pas de statut HTTP, comptés comme 429 dans le tableau) et **dits à part** (protocole v9).
- **Défis passés** (vérification Cloudflare passée seule pendant la lecture : `Reponse` rendue dont l'étape `défi` dépasse 1 000 ms) : **73** sur 192 `Reponse` ; étape `défi` de 10 à 8074 ms. Ils ne sont ni des 403 ni des erreurs (protocole v9 : un défi qui passe n'est pas un défi).
- **`Reponse` rendues** : 20 de statut 429, 0 de statut 403 sur 192 `Reponse` non-exception (192 / 192 adresses). Les colonnes 429 et 403 du tableau comptent donc ici des exceptions de défi, pas des refus HTTP.
- Autres statuts que 200/403/429 : 0.
- Code mesuré : `wisp` de la copie `wt/t_6a00b401` (commit `14f54a5`), `api.py` = `/Volumes/ssd 1 to /caches/worktrees/wisp/t_6a00b401/src/wisp/api.py` (`TRAVAUX_DEFAUT` = 4, `ESSAIS_LIMITE` = 2, `delai_defi_s` = 30).
- Requêtes = `Reponse` non-exception rendues par `lire_pages` (12 adresses au plus) ; une exception par
  adresse est comptée à part. Fiches lues = `Reponse` 200 portant un bloc `ld+json` `@type: Product`
  avec titre et prix non vides (jamais devinés).
- Limites écrites d'avance (protocole v9) : un seul hôte réel (Vinted) et une seule liste (page 1 d'une
  recherche) : l'IC mesure la variation d'un seul moment et d'un seul site ; les annonces peuvent
  disparaître entre la liste et les deux bras (les adresses gardées sont les mêmes pour tous ; une
  fiche retirée est 404, dite à part) ; la vérification Cloudflare de la rafale initiale (`workers`
  premières adresses) passe seule en ~2–5 s (`cf_clearance` posée) et son coût est dans la durée de la
  passe, dans les deux bras ; `delai_defi_s` reste 30 s ; un défi passé (étape `défi` > 1 000 ms) n'est
  ni un 403 ni une erreur. Le geste 429 resserre la porte à 1 au premier 429 : dans un bloc de 12, le
  plafond 2 ne joue qu'au départ du bloc (les lectures initiales), pas la totalité d'un lot de 96 ;
  le HTTP seul est hors jeu (403 `cf-mitigated: challenge`) ; un gain mesuré ici ne prouve rien pour un
  autre site.
