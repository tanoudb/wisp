# Consignes du projet — Wisp

## Ce que c'est
**Wisp** = moteur d'acquisition de données **furtif et adaptatif** : il récolte des données sur le web en
choisissant lui-même la meilleure méthode d'extraction, pour réduire l'intervention humaine, le coût et le temps.
Produit livrable, niveau professionnel. **Nom public-safe** : ce dépôt ne cite aucun autre nom de projet.

## Mémoire vivante — à tenir à jour (obligatoire)
Toute IA qui travaille ici met la mémoire à jour au fil de l'eau :
- **En fin de tâche**, une entrée datée dans `notes/ia/journal.md` (ce qui a été fait, fichiers, décisions, reste).
- Questions pour l’équipe → `notes/ia/questions-ouvertes.md`.
- `notes/ia/ETAT.md` est **généré** chaque soir — ne pas l'éditer. L'état à la main = `notes/ia/contexte.md`.
- **Basic Memory** (MCP `basic-memory`) = lecture/écriture de cette mémoire : relis le contexte avant de commencer.

Outils (partagés, `~/atelier/cerveau/`) : `cerveau` (graphe 3D + spécialiste RAG), consolidation du soir automatique.

## Commandes vérifiées (02/12/2026)
- `uv run pytest -q` : toute la suite, vrai Chrome compris (environ 5 min 30).
- `uv run pytest -q -m "not integration"` : sans navigateur (environ 4 min).
- `uv run ruff check src tests` et `uv run ruff format --check src tests`.
- `uv run wisp memoire --help`, `uv run wisp memoire qualite`, `uv run wisp memoire voir <hôte>` (lecture seule).
- `uv run python scripts/mesure_memoire.py --repetitions 5 --graine 1 --par-lancement 2` puis la même commande avec
  `--dossier <dossier affiché>` jusqu'à la fin : la mesure du critère de la mémoire (un vrai Chrome s'ouvre ; une
  répétition dure environ 3 min 30, d'où `--par-lancement`).

## Carte du code : mémoire des sites (partie 1)
- `src/wisp/memoire/` : `schema` (épisode et observation versionnés), `projection` (liste blanche, empreintes salées),
  `base` (SQLite, partitions réel et banc), `ecrivain` (file bornée, jamais bloquant), `producteur` (appelé par
  `escalade` et `parcours`), `qualite`, `instantanes` (gel, oubli, lignée), `faits` et `regles` (`--cerveau`),
  `commandes` (le groupe `wisp memoire`). Guide : `docs/memoire.md`.
- `src/wisp/ia/` : métriques (perte log, Brier, ECE, PSI, Wilson, oubli), témoins de fréquence, juge. Aucun modèle
  appris. Objectifs écrits avant mesure : `docs/ia/objectifs-et-metriques.md` (ne se modifie que par une version
  nouvelle) ; version 2 (partie 2, critères C1 à C9) : `docs/ia/objectifs-et-metriques-v2.md`.
- `src/wisp/encodeurs/` : contrat `Encodeur`, encodeur `classique`, `registre` versionné. N'importe jamais le moteur.
- `src/wisp/gardes.py` : refus explicite d'accès (401, 451, motif `bannissement`), hors mémoire et hors modèle.
- Banc : `tests/site_factice.py`, chemins `/rc/` et `VERITE_CRANS` ; mesure : `scripts/mesure_memoire.py`, résultat
  `docs/essais/memoire-partie1-2026-12-02.md`.

## Pièges
- Deux Chrome pilotés par Playwright en mode synchrone ne cohabitent pas dans un même fil : fermer un cran navigateur
  avant d'en ouvrir un autre (`escalade._fermer_le_cran`). Les faux crans des tests ne le voient pas.
- `wisp/__init__.py` importe le pilote du navigateur : tout `import wisp.x` le charge à l'exécution.
- Les tests isolent la mémoire par `WISP_MEMOIRE` (fixture automatique de `tests/conftest.py`).
