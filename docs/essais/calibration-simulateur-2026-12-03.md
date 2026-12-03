# Calibration du simulateur de Wisp sur des mesures réelles (2026-12-03)

Ce document est **écrit par** `scripts/calibrer_simulateur.py` : on ne le retouche pas à la main. Les constantes de coût du simulateur
(objectifs v2, section 3 : `rapide` 0,05 s, `navigateur` 1,2 s, `navigateur-identite` 1,4 s, 1 requête) étaient posées au jugé ;
elles sont remplacées par la table `src/wisp/ia/calibration_simulateur.json`, que le simulateur lit. L'ancienne valeur reste
disponible (`wisp.ia.calibration.ANCIENNE`) pour comparer. `docs/ia/objectifs-et-metriques-v2.md` n'est pas retouché.

## Sources (lecture seule, nombres seulement)

- **Banc du labo**, lancement 35 (1212 passages) et lancement 45 (1381 passages ; le 45 contient le 35 : vérifié par les jetons de session). On ne garde que les passages de Wisp (295), hors chauffe. Base ouverte en `mode=ro`.
  Un « passage » lit la vitrine du labo (21 pages) ; il est classé réussi, défi non validé, bloqué… par le labo. Le banc est local : aucune latence réseau.
- **Essai réel du client (02/12)** : 120 épisodes réels de lecture rapide sur 3 hôtes (rendus anonymes), 6 passes, 120 pages ; mémoire de Wisp et `resume.json` des passes. Aucun contenu, aucun nom d'hôte copié.

Intervalles : médiane et bootstrap à 95 % (2 000 tirages, graine 20261203) sur les passages (banc) ou les épisodes (essai réel) ; Wilson à 95 % pour les proportions. Le bootstrap des épisodes réels ignore la dépendance entre pages d'un même hôte (3 hôtes seulement) : l'intervalle est trop étroit, la dispersion entre hôtes est donnée à côté.

## 1. Coûts par cran : ancienne valeur, valeur mesurée, écart

| Grandeur | Cran | Ancienne valeur | Valeur retenue | Écart | Intervalle 95 % | Source |
|---|---|---|---|---|---|---|
| Secondes par tentative | rapide | 0,05 | **0,421** | +742 % | [0,275 ; 0,459] | essai réel, 120 épisodes ; par hôte 0,177, 0,260, 0,684 |
| Secondes par tentative | navigateur | 1,20 | **7,481** | +523 % | [7,279 ; 7,661] | banc, 107 passages complets |
| Secondes par tentative | navigateur-identité | 1,40 | **8,728** (non mesuré) | +523 % | — | extrapolé : navigateur mesuré × 1,167 ; aucun passage du banc ne le sépare du navigateur |
| Octets par tentative | rapide | 4000 | **715870** | +17797 % | [696613 ; 1328727] | essai réel (moyenne 1381984) ; le banc donne 3560 octets par page (vitrine légère) |
| Octets par tentative | navigateur | 60000 | **4974** | -92 % | [4975 ; 4975] | banc : taille du DOM rendu de la vitrine (pas des octets réseau) ; aucune mesure réelle |
| Requêtes journalisées par tentative | tous | 1 | **1** | 0 % | [1,00] | Wisp en journalise une par tentative (essai réel : moyenne 1,00 ; banc : requêtes de l'outil = pages lues) |
| Requêtes vues par le serveur, par page | rapide | 1 | 1,0 | — | [0,0 ; 1,0] | banc, serveur du labo (hors télémétrie du labo) — **information, non appliquée** |
| Requêtes vues par le serveur, par page | navigateur | 1 | 15,5 | +1452 % | [15,4 ; 15,5] | banc, serveur du labo — **information, non appliquée** : la mémoire de Wisp compte 1 requête par page, quel que soit le cran |
| Processeur par page (ms) | rapide | non modélisé | 21,8 | — | [19,9 ; 25,7] | banc, passage Wisp lancé à part (comparable) |
| Processeur par page (ms) | navigateur | non modélisé | 2621,1 | — | [2572,8 ; 2719,8] | banc |
| Mémoire (pic, Mo) | rapide | non modélisé | 190 | — | [185 ; 202] | banc |
| Mémoire (pic, Mo) | navigateur | non modélisé | 1839 | — | [1820 ; 2131] | banc |

Lecture : le simulateur sous-estimait le cran `rapide` d'un facteur 8,4 (réseau réel) et le navigateur d'un facteur 6,2. Le rapport entre les deux crans passe de 24 à 18 : le coût en secondes pèse 0,001 par seconde, donc l'écart de récompense entre `rapide` et `navigateur` passe de 0,0011 à 0,0071 par page, toujours bien en dessous de la valeur d'une page récoltée (1,0). Les processeur et mémoire ne sont pas dans la récompense : publiés pour la suite.

Limites : (1) le banc est local, le cran navigateur n'a donc **aucune mesure réelle** (l'essai réel ne contient que des lectures rapides) ; les secondes du navigateur ne contiennent pas de latence réseau. (2) La durée d'un passage du banc va du lancement à la fin (démarrage du navigateur compris, environ 10 s sur 165 s selon le rapport du lancement 45). (2 bis) Le coût d'une tentative du navigateur comprend le geste humain après la page (`interaction_post_page`, 2,8 à 7,2 s selon `moteur.py`), actif par défaut et dans le banc ; la mesure Chrome du faux site le désactive (rapport `decision-partie2-calibre-chrome-*.md` : 0,026 s par tentative) : ces deux chiffres ne se contredisent pas, ils ne mesurent pas la même chose. (3) `navigateur-identite` n'est pas séparé du navigateur dans le banc : sa valeur est extrapolée et le dit. (4) Les rythmes, limites de débit et bannissements du simulateur ne sont pas calibrés : aucun blocage dans l'essai réel (0 sur 120 épisodes ; Wilson 95 % [0,0 % ; 3,1 %]) ni dans les 120 pages des résumés de passe (0 blocage), avec 3,8 à 4,8 s par page de rythme.

## 2. Reprises après un échec

| Grandeur | Ancienne valeur | Valeur mesurée | Source |
|---|---|---|---|
| Lectures perdues avant la lecture qui réussit (`REPRISES_APRES_ECHEC`) | 2 | 1 | rapport du lancement 45, section « Coût de l'escalade » : Wisp `auto` perd 1 lecture rapide puis lit les 21 pages au navigateur (5 passages sur 5, médiane) |

Cette constante est dans le **modèle** (`bandit.py`, score d'un cran), pas dans le simulateur : elle n'est pas modifiée ici (le modèle évalué ne change pas). L'écart est publié.

## 3. Taux de défi et de refus selon le niveau de protection

Niveaux du banc : 01 à 03 sans défi ; 04 défi JavaScript ; 05 défi + CAPTCHA (clés de test) ; 06 protection complète (`06` = monde où les visites s'accumulent, `06scorr` = sans détecteur de corrélation, `endurance` = un visiteur qui revient). Un passage compte une seule fois.

| Cran | Niveau | Passages | Réussis | Défi non validé | Bloqués | Autres | Réussi, Wilson 95 % | Défis émis par passage | Refus du serveur par passage |
|---|---|---|---|---|---|---|---|---|---|
| rapide | 01 | 37 | 37 | 0 | 0 | 0 | [91 % ; 100 %] | 0,0 | 0,00 |
| rapide | 02 | 11 | 11 | 0 | 0 | 0 | [74 % ; 100 %] | 0,0 | 0,00 |
| rapide | 03 | 16 | 16 | 0 | 0 | 0 | [81 % ; 100 %] | 0,0 | 0,00 |
| rapide | 04 | 29 | 0 | 29 | 0 | 0 | [0 % ; 12 %] | 1,0 | 0,00 |
| rapide | 05 | 16 | 0 | 16 | 0 | 0 | [0 % ; 19 %] | 1,0 | 0,00 |
| rapide | 06scorr | 15 | 0 | 15 | 0 | 0 | [0 % ; 20 %] | 1,0 | 0,00 |
| navigateur | 01 | 23 | 23 | 0 | 0 | 0 | [86 % ; 100 %] | 0,0 | 0,00 |
| navigateur | 02 | 11 | 11 | 0 | 0 | 0 | [74 % ; 100 %] | 0,0 | 0,00 |
| navigateur | 03 | 16 | 16 | 0 | 0 | 0 | [81 % ; 100 %] | 0,0 | 0,00 |
| navigateur | 04 | 20 | 19 | 0 | 0 | 1 | [76 % ; 99 %] | 1,0 | 0,00 |
| navigateur | 05 | 16 | 16 | 0 | 0 | 0 | [81 % ; 100 %] | 3,0 | 0,00 |
| navigateur | 06 | 11 | 9 | 1 | 1 | 0 | [52 % ; 95 %] | 2,7 | 0,09 |
| navigateur | 06scorr | 20 | 20 | 0 | 0 | 0 | [84 % ; 100 %] | 3,0 | 0,00 |
| navigateur | endurance | 5 | 4 | 0 | 1 | 0 | [38 % ; 96 %] | 1,0 | 0,20 |

- **Le cran `rapide` sur une page protégée (niveaux 04 à 06) obtient un défi non validé : 60 passages sur 60** (Wilson 95 % [94,0 % ; 100,0 %]), jamais une page. Aux niveaux 01 à 03 il réussit 64 fois sur 64. Le simulateur rendait « page vide » ou « refus 4xx » : il rend maintenant « défi » (part 1,00,`defi_si_rapide_insuffisant`).
- Le navigateur franchit les niveaux 01 à 05 : 85 réussites sur 86 (échec : 1, un échec fonctionnel du banc ; 1,2 %, proche des 1 % de bruit réseau du simulateur, qui est conservé).
- **Écart publié, non appliqué** : au niveau 06 en monde partagé (les visites s'accumulent) et en endurance, le navigateur échoue 3 fois sur 16 (19 %, Wilson 95 % [7 % ; 43 %]) ; le simulateur, lui, fait échouer le navigateur à coup sûr sur une page qui exige `navigateur-identite`. Faire correspondre le niveau 06 à cette règle est un choix de modélisation que les mesures ne tranchent pas (et qui changerait la vérité de C3) : laissé tel quel, signalé à l’équipe.
- Refus explicite (401, 451) : aucun dans le banc pour Wisp, aucun dans l'essai réel : `refus_apres` reste absent des hôtes générés.

## 4. La table lue par le simulateur

| Cran | Secondes | Octets | Requêtes | Source |
|---|---|---|---|---|
| rapide | 0,421 | 715870 | 1 | essai réel du 02/12 (épisodes réels, lecture rapide) : médiane du coût d'une tentative |
| navigateur | 7,481 | 4974 | 1 | banc, Wisp navigateur, passages complets de 21 pages (lancements 35 et 45) : durée du passage ÷ 21 |
| navigateur-identite | 8,728 | 4974 | 1 | NON MESURÉ : coût du navigateur mesuré × 1,167 (rapport des anciennes valeurs 1,4 / 1,2) |

`defi_si_rapide_insuffisant` = 1,0000 (niveaux 04 à 06 : 60/60).

Régénérer : `uv run python scripts/calibrer_simulateur.py` avec les chemins des sources (voir l'en-tête du script).
