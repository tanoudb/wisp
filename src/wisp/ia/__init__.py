"""Ce qui sert à juger une décision apprise, sans aucun modèle appris : métriques, prédicteurs témoins, juge.

- `metriques` : perte logarithmique, Brier, calibration (ECE), PSI, intervalle de Wilson, oubli ;
- `temoins` : deux prédicteurs de fréquence (globale, par hôte), la référence minimale qu'un modèle doit battre ;
- `juge` : l'évaluation indépendante d'un prédicteur sur des épisodes qu'il n'a jamais vus.

Ce paquet n'importe aucun module du moteur (`escalade`, `parcours`, `navigateur`, `moteur`, `rapide`, `gestionnaire`,
`cli`) : un test de frontière d'import le vérifie. Objectifs et critères : `docs/ia/objectifs-et-metriques.md`.
"""
