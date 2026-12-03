---
permalink: wisp/questions-ouvertes
title: questions-ouvertes
type: note
---

# Questions ouvertes

Ce qui attend l’équipe.

## Partie 2 (plan du 2026-12-03)
1. **Sites d'expérience réels** : `experiences/sites-autorises.yaml` reste vide (faux site et laboratoire seulement). Recommandation : le laisser vide jusqu'au verdict de la partie 2 ; ajouter un site (avec son `autorisation` écrite) seulement si l’équipe le veut.
2. **Colab** : recommandation : ne pas l'utiliser pour la partie 2 (le bandit tient en secondes sur le Mac) ; pour les encodeurs et le modèle du monde, n'y envoyer que la partition `banc`. Accord à confirmer.
3. **Activer le modèle appris ?** Les critères C1 à C9 sont tenus sur le banc (rapport du 2026-12-03), mais la marge de C4 est
   très faible et rien n'a été mesuré sur un site réel. Recommandation : ne pas l'activer par défaut ; le laisser disponible
   (`wisp modele activer`) pour des essais sur les sites autorisés, avec `--sans-modele` pour revenir aux règles fixes.
4. **Version 3 des objectifs** : mesurer les coûts réels par cran (secondes sur Chrome : 0,02 s contre 1,2 s dans le simulateur) et
   réécrire les constantes du simulateur. Recommandation : oui, avant d'élargir le banc ; la version 2 n'est pas retouchée.
