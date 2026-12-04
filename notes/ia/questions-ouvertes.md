---
permalink: wisp/questions-ouvertes
title: questions-ouvertes
type: note
---

# Questions ouvertes

Ce qui attend l’équipe.

## Étape 3 : la commande `wisp "<demande>" <adresse>` (2026-12-04)
1. **Un seul registre pour deux droits.** La garde de la commande lit `experiences/sites-autorises.yaml`, qui sert déjà à
   dire où l'exploration (`--exploration`) est permise. Un hôte ajouté pour récolter devient donc aussi un hôte d'exploration
   (qui reste une option explicite). Recommandation : garder un seul fichier pour l'instant (comme le § 6 de la conception) et
   ajouter une clé `exploration: oui` seulement quand on ouvrira l'exploration sur un site réel.
2. **Le vocabulaire de la demande** (`demande._VOCABULAIRE`) : prix, loyer, surface, ville, lien, titre, nom, description,
   référence, pièces, chambres, note ; ambigus : adresse, taille, numéro. Recommandation : le relire avec une vraie demande de
   client et ajouter les mots qui manquent, un par un (un mot inconnu devient un champ texte et est dit, rien n'est faux).
3. **Une autorisation donnée par `--autorisation` n'est pas enregistrée.** Recommandation : ne pas l'enregistrer seule
   (le registre reste à toi) ; la recette fabriquée en garde le texte.
4. **M7 (page rendue par Chrome) et M9 (liste puis fiches) ne sont pas fabriquées** : la mission de l'étape 3 les exclut.
   Recommandation : M7 d'abord (même recette que M6 avec `moteur: navigateur`), à mesurer sur le banc avant de l'ajouter.

## Partie 2 (plan du 2026-12-03)
1. **Sites d'expérience réels** : `experiences/sites-autorises.yaml` reste vide (faux site et laboratoire seulement). Recommandation : le laisser vide jusqu'au verdict de la partie 2 ; ajouter un site (avec son `autorisation` écrite) seulement si l’équipe le veut.
2. **Colab** : recommandation : ne pas l'utiliser pour la partie 2 (le bandit tient en secondes sur le Mac) ; pour les encodeurs et le modèle du monde, n'y envoyer que la partition `banc`. Accord à confirmer.
3. **Activer le modèle appris ?** Les critères C1 à C9 sont tenus sur le banc (rapport du 2026-12-03), mais la marge de C4 est
   très faible et rien n'a été mesuré sur un site réel. Recommandation : ne pas l'activer par défaut ; le laisser disponible
   (`wisp modele activer`) pour des essais sur les sites autorisés, avec `--sans-modele` pour revenir aux règles fixes.
4. **Version 3 des objectifs** : mesurer les coûts réels par cran (secondes sur Chrome : 0,02 s contre 1,2 s dans le simulateur) et
   réécrire les constantes du simulateur. Recommandation : oui, avant d'élargir le banc ; la version 2 n'est pas retouchée.
