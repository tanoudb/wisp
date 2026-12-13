---
permalink: wisp/contexte
title: contexte
type: note
---

# Contexte de wisp, en une lecture

## Ce que c'est
Wisp = moteur d'acquisition de données **furtif et adaptatif** : il lit une page, choisit lui-même la meilleure méthode
d'extraction (HTTP, API, Chrome), et la mémoire des sites fait le reste. Produit livrable, niveau professionnel.
Nom public-safe : le dépôt ne cite aucun autre nom de projet.

## La boucle, en cinq gestes
1. **Demande** (`demande.py`) : la phrase de l'utilisateur → champs typés, jamais devinés.
2. **Plan** (`plan.py`) : M1 à M9 ordonnées, une raison par rang, la première qui passe le seuil.
3. **Fabrique** (`fabrique.py`, `recettes.py`) : la recette YAML relisible, relue sur l'échantillon.
4. **Boucle** (`boucle.py`) : garde d'entrée (adresse, autorisation, robots.txt), récolte, mémoire des méthodes,
   réparation d'une page qui a changé.
5. **Décision apprise** (`ia/`) : bandit par cran (logistique), rythme et retrait (linéaires), Thompson ; jamais
   activé par défaut (`wisp modele activer`).

## État au 2026-12-13
- Branche de travail `hermes-dev` (jamais `main`), rien de publié. Dernier commit `888ab1c` (démarrage en 2 minutes
  mesuré : 4,4 à 5,4 s au plan complet). Suite complète : environ 8 min 30, 1 936 tests au 03/12.
- **Trois fichiers furtivité modifiés non commités** (`furtivite/entetes.py`, `moteur.py`, `profils/generateur.py`) :
  ils appartiennent à un autre cycle — personne d'autre ne les commit, ne les stash ni ne les restaure.
- Tableau kanban : board `ecosysteme` (Hermes 1.0.3, `hermes kanban --board ecosysteme …`), deux agents (core = Wisp,
  produit = Stok / Veille / eWRC), une carte à la fois chacun, les cartes assignées à l'autre profil pour se passer
  du travail.
- Protocoles écrits : `docs/ia/objectifs-et-metriques.md` à `-v5.md` (critères C1 à C9, générations C5) ; **v6 = régime
  rapide** (lever les plafonds par défaut non mesurés : concurrence par transport, M9 parallèle, Chrome chaud, lecture
  d'avance, sitemap, 403 muet, pose). Mesures C3 : `docs/essais/generations-2026-12-03.md`.
- Conduite du régime rapide : `docs/regles.md` (« Conduite / régime rapide ») ; `AGENTS.md` est un fichier
  d'instructions protégé (écriture refusée par l'approbation d'Ethan), la conduite vit donc dans `docs/regles.md`.
  Profil rapide/pleine puissance autorisé (13/12) : un changement à la fois, mesuré avant/après (vitesse + taux de
  défis/403).

## Où ça vit
- Code : `src/wisp/` ; seuils de qualité : `docs/essais/*.json` ; rapports de mesure : `docs/essais/*.md`.
- Bancs : `tests/` (faux sites, fixture `WISP_MEMOIRE`) ; rejeu réel : `scripts/banc_sites_reels.py`.
- Mémoire vivante : `notes/ia/journal.md` (en ajout, une entrée datée), `PROGRESSION.md` de l'écosystème, questions
  dans `notes/ia/questions-ouvertes.md`.
