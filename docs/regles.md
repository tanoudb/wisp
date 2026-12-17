# Règles de conduite — Wisp (et le régime rapide)

`AGENTS.md` reste la carte du projet. Ce fichier-ci dit **comment on travaille** : il est lu avant toute mesure et avant
tout changement de plafond. Les règles permanentes de l'écosystème (`REGLES.md`, 13/12/2026) passent avant ce fichier.

## Conduite / régime rapide (autorisation d'Ethan, 13/12/2026)

Ethan a donné le **régime rapide** : les plafonds par défaut **non mesurés** peuvent être levés, à condition de
mesurer. La règle est une seule, et elle passe avant toute envie d'aller vite.

- **Un changement à la fois, mesuré avant et après.** Toute levée de plafond se juge sur deux chiffres : la **vitesse**
  (pages par seconde, secondes par page — médiane et p95) **et** le **taux de défis / 403** (défis et 403 divisés par les
  pages demandées). Garder le gain ou annuler, et noter ce qui a été appris. Un plafond « non démontré » reste à
  aujourd'hui : on passe au suivant.
- **Ne jamais changer les critères d'évaluation pour gonfler un score.** Le verdict est écrit **avant** la mesure
  (`docs/ia/objectifs-et-metriques-v6.md`) ; il ne se retouche pas après avoir vu un résultat.
- **Un seul changement dans le commit**, et le commit s'annule proprement si le verdict n'est pas tenu (le plafond
  d'aujourd'hui revient, pas de réécriture d'historique).
- **La voie `api` du banc (plafond 2) se mesure sur le réseau réel** (Vinted, accord d'Ethan du 16/12) depuis le
  17/12, protocole v8 (`docs/ia/objectifs-et-metriques-v8.md`) : le faux site rend 429 en rafale depuis le geste
  429 et ne mesure plus le plafond (`docs/essais/banc-api-reseau-reel-2026-12-17.md`).

## Les sept plafonds

| # | plafond | où, aujourd'hui |
|---|---|---|
| 1 | concurrence par transport | `fabrique.CONCURRENCE_AUTO = 6` (seulement si le transport `nu` est prouvé, sinon 1) |
| 2 | fiches M9 en parallèle | `api.lire_pages(workers=…)`, `TRAVAUX_DEFAUT = 4` (le changement 4 → 8 du 15/12, protocole v6 sur le faux site, est annulé le 17/12 par la mesure sur le réseau réel : Vinted, protocole v8 `docs/ia/objectifs-et-metriques-v8.md`, décision `docs/essais/banc-api-reseau-reel-2026-12-17.md`, verdict « annulé », `docs/essais/regime-rapide-v8-2026-12-17.md` ; **mais v8 reposait sur un faux négatif de la façade** : la vérification Cloudflare de la rafale initiale passe seule en ~2–5 s et pose `cf_clearance`, l'en-tête `cf-mitigated: challenge` de la première réponse, gardé à chaque tour, la disait « non passée » après 30 s — corrigé le 17/12, `_suivre_le_document` : la `Reponse` est celle de la page relue, `docs/essais/banc-api-vinted-defi-2026-12-17.md` ; le plafond 2 se mesure avec le protocole v9 `docs/ia/objectifs-et-metriques-v9.md`, Chrome neuf, sans profil persistant ni échauffement ; mesuré le 17/12 : verdict « non démontré » — écart de vitesse −0,13 fiches/s [−0,45 ; +0,21], 429 +18,75 points [−2,08 ; +45,83] (19/96 à `workers=8` contre 1/96 à `workers=4`), exactitude −17,71 points [−43,75 ; +2,08], `docs/essais/regime-rapide-v9-2026-12-17.md` ; `TRAVAUX_DEFAUT` reste 4) ; un HTTP 429 attend (`Retry-After` ou 2 s puis 4 s, deux essais au plus) et resserre la porte à une seule lecture pour le reste du lot (mesuré le 16/12 sur Vinted : 96/96 en 227,07 s, 0 erreur, `docs/essais/limite-429-2026-12-16.md`) |
| 3 | Chrome chaud | `veiller.CHROME_CHAUD = True` : une seule fenêtre réutilisée pour les passes d'une même commande (mesuré le 15/12 : gardé, `docs/essais/regime-rapide-plafonds-2026-12-15.md`) |
| 4 | lecture d'avance | `parcours.LECTURE_AVANCE_MAX = 8` (levé le 15/12, protocole v7) |
| 5 | sitemap | `parcours.SITEMAP_FACTEUR_PAGES = 10`, plancher 20 |
| 6 | 403 muet | `blocage.SANS_MONTEE_403_MUET = True` : `escalade` ne monte que sur un signe de protection (mesuré le 15/12 : gardé, `docs/essais/regime-rapide-plafonds-2026-12-15.md`) |
| 7 | pose aveugle ~1,5 s | `api.POSE_SEULEMENT_SANS_SUITE = True` : la pose est sautée quand la page porte un indice de suite (mesuré le 15/12 : gardé, `docs/essais/regime-rapide-plafonds-2026-12-15.md`) |

Ordre : 1 → 2 → 3 → 4 → 5 → 6 → 7. Les plafonds 6 et 7 touchent la furtivité
(`furtivite/entetes.py`, `moteur.py`, `profils/generateur.py`) : si ces fichiers sont modifiés non commités par un
autre cycle, on ne les touche pas et on commence par 1 à 5.

## Ce qui reste inviolable, même en régime rapide

- Aucun `.env`, aucune clé, aucun mot de passe lu ni écrit ; aucun secret dans un message.
- **Stok** : tests sur simulations ou fixtures seulement — aucune annonce réelle, aucune transaction, aucun contact
  avec un vendeur sans l'accord d'Ethan.
- **eWRC** : jamais de donnée inventée ; données confidentielles protégées ; tests sur données synthétiques ou
  publiques.
- **Veille** : jamais d'enchère ni d'achat automatique.
- Aucun contournement de CAPTCHA sans accord explicite d'Ethan ; aucun achat, abonnement ni service payant.
- Ce qui demande l'accord d'Ethan (compte réel, action sur un site tiers, homelab, achat…) : carte « Décision
  humaine : … » assignée à personne, bloquée avec la raison, et on passe à autre chose.

## Git et boucle

- Branche locale `hermes-dev` dans chaque dépôt ; commits petits et clairs. `git push` autorisé **sur `hermes-dev`
  seulement** — jamais `main`/`master`, jamais de force-push, jamais de déploiement en production.
- Une étape finie = tests réellement passés (`pytest`, `ruff`), commit local, carte terminée avec un résumé (fait,
  fichiers, tests et résultats), puis la carte de l'étape suivante. Bloqué = carte bloquée avec la raison précise, et on
  passe à autre chose ; pas de travail artificiel pour paraître occupé.
- Travail long : `hermes kanban heartbeat` au moins une fois par heure.

## Mémoire

- Une entrée datée en ajout dans `notes/ia/journal.md` (fait, fichiers, décisions, reste).
- Une ligne par étape finie dans `/Volumes/ssd 1 to /ecosysteme-hermes/PROGRESSION.md` (date, agent, projet, quoi).
- Les questions à trancher par l'équipe vont dans `notes/ia/questions-ouvertes.md`. `notes/ia/ETAT.md` est généré le
  soir : ne pas l'éditer.
- Répondre et écrire en français.
