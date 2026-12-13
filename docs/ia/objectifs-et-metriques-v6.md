# Régime rapide — protocole écrit d'avance (version 6)

Écrit et commité **avant** toute mesure. Aucun seuil ne se change après avoir vu un résultat. Les protocoles v2 à v5 et
les seuils C1 à C9 ne bougent pas ; v6 ne lit aucun jeu déjà lu par eux.

## Question

Lever **un** plafond par défaut non mesuré apporte-t-il un gain de vitesse **sans** hausse du taux de défis ni du taux de
403 ? (Conduite : `AGENTS.md`, « Conduite / régime rapide ».)

## Les sept plafonds, un changement isolé chacun

| # | plafond | où, aujourd'hui | changement mesuré |
|---|---|---|---|
| 1 | concurrence par transport | `fabrique.CONCURRENCE_AUTO = 6`, appliqué seulement si le transport `nu` est prouvé (`fabrique.py:1779`), une page à la fois sinon | 6 → 12 |
| 2 | fiches M9 en parallèle | `api.lire_pages(workers=…)`, `TRAVAUX_DEFAUT = 4`, un onglet par adresse | 4 → 8 |
| 3 | Chrome chaud | un seul Chrome par commande, relancé entre deux passes | garder la fenêtre entre deux passes de la même commande |
| 4 | lecture d'avance | `parcours.LECTURE_AVANCE_MAX = 4` (`parcours.py:80`) | 4 → 8 |
| 5 | sitemap | `parcours.SITEMAP_FACTEUR_PAGES = 10`, plancher 20 (`parcours.py:78-79`) | 10 → 20 |
| 6 | 403 muet | `escalade` monte `rapide → stealthplex → navigateur` même sans signe de WAF (`docs/audit-anti-blocage-2026-12-09.md`, F4) | arrêter après la première lecture HTTP si le corps et les en-têtes ne montrent aucun signe de protection |
| 7 | pose aveugle ~1,5 s | attente fixe avant chaque page d'une liste (journal 13/12 11:25) | ne poser que si la réponse ne porte aucun indice de suite (ni jeton, ni `body` vide) |

Chacun est un commit séparé ; le changement est **annulé** (commit annulé, jambe d'aujourd'hui revenue) quand le verdict
n'est pas tenu. Un plafond « non démontré » reste à aujourd'hui et on passe au suivant.

## Budget identique

Mêmes hôtes (60), mêmes jours (3 à 5), 40 pages par passe et par hôte, mêmes graines (801 à 808), même simulateur
calibré (`ia/calibration_simulateur.json`, inchangé), même tirage des pages d'une étape à l'autre : l'appariement se fait
**par hôte**, pas par page. Aucune exploration en évaluation.

## Jeux (jamais lus)

- Graines **801 à 808** (C5 a lu 701 à 708 ; rien au-delà de 800 n'est lu par ce protocole hors de ces huit).
- Hôtes de test **1200 à 1259**, tirés depuis l'empreinte du gel (`generer_hotes_apres_gel`, fournisseur indépendant) ;
  C5 a lu jusqu'à 1059.
- Témoin : mêmes graines, mêmes hôtes, plafond d'aujourd'hui (aucun changement).
- **Lot de défis et de 403 provoqués** : faux site du banc (`tests/`) qui répond 200, 403 muet, 403 avec signe de WAF
  (corps ou en-têtes), et un défi (Turnstile factice). Aucun site réel sans autorisation, aucun CAPTCHA contourné.
- Le lot des 43 cibles (`docs/audit-anti-blocage-2026-12-09.md`) ne sert qu'aux plafonds 6 et 7, sur simulations.

## Mesures

- Vitesse : pages par seconde, secondes par page (médiane et p95, par hôte puis regroupées).
- Coût réseau : requêtes par page, octets par page.
- Taux de défis (défis / pages demandées) et taux de 403 (403 / pages demandées) ; exactitude (pages récoltées / pages).
- Intervalles : IC 95 % par bootstrap par hôte (2 000 tirages, graine 20261213).
- Processeur et mémoire vive : **non mesurés ici** (le simulateur ne les connaît pas ; le banc du labo le fera).

## Règle de verdict (fixée maintenant)

- « **Gain** » : l'IC 95 % de l'écart apparié de la vitesse (changement − aujourd'hui) est entièrement au-dessus de 0.
- « **Sans perte** » : ni le taux de défis ni le taux de 403 n'augmente de plus de 1 point (IC 95 % de l'écart au plus
  1 point) ; l'exactitude ne perd pas plus de 1 point.
- « **Gardé** » : gain ET sans perte. Sinon « **annulé** ». Si l'un des deux écarts n'est pas démontré : « **non
  démontré** » et le plafond reste à aujourd'hui.
- Une mesure qui exigerait un compte réel, un achat ou un contournement de CAPTCHA n'est pas faite : carte « Décision
  humaine : … », bloquée, et on passe au plafond suivant.

## Ordre

1 concurrence par transport → 2 M9 parallèle → 3 Chrome chaud → 4 lecture d'avance → 5 sitemap → 6 403 muet → 7 pose.
Les plafonds 6 et 7 touchent `furtivite/entetes.py`, `moteur.py` et `profils/generateur.py` : ces trois fichiers sont
modifiés par un autre cycle (non commités) — ne pas y écrire tant qu'ils ne sont pas commités par ce cycle-là, et
commencer par les plafonds 1 à 5.
