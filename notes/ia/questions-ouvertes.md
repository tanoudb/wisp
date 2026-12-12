---
permalink: wisp/questions-ouvertes
title: questions-ouvertes
type: note
---

# Questions ouvertes

Ce qui attend l’équipe.

## Installation et serveur (2026-12-06, branche `installation`)
1. **Installer Wisp sans garder le dossier cloné ?** Aujourd'hui l'installation est **éditable** (`uv tool install --editable .`) et le dossier
   cloné doit rester : Wisp lit ses seuils de qualité dans `docs/essais/` et écrit `outputs/` à côté de `src/` (`reglages.RACINE`). Un
   `uv tool install .` ordinaire déplacerait les deux dans l'environnement de l'outil (seuils introuvables). Pour un produit livré à un
   client, il faudrait embarquer les seuils dans le paquet et choisir le dossier de travail par une variable (`WISP_DONNEES`). Recommandation :
   le faire après les critères 1 à 3 ; c'est un changement de `src/` (`qualite.py`, `plan.py`, `reglages.py`) que cette mission n'a pas fait.

## Étape 3 : la commande `wisp "<demande>" <adresse>` (2026-12-04)
1. ~~**Un seul registre pour deux droits.**~~ **Réglée (04/12, décision de la coordination)** : deux registres. La garde de
   `wisp "<demande>"` lit `autorisations.yaml` (emplacement réglable par `WISP_AUTORISATIONS`, absent du dépôt, absent ou vide =
   aucun hôte) ; `experiences/sites-autorises.yaml` ne sert plus qu'à l'exploration et reste vide. Être autorisé à récolter ne
   donne donc aucun droit d'explorer. `--autorisation « … »` reste. Code : `wisp.autorisations` ; test :
   `tests/test_autorisations.py` (le registre des expériences ne donne pas le droit de récolter).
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

## Anti-blocage et contournements (2026-12-09)
1. **Un 403 « sans signe de WAF » doit-il encore ouvrir un navigateur ?** Aujourd'hui oui : `escalade` monte
   `rapide → stealthplex → navigateur` même quand le corps et les en-têtes ne montrent aucune protection (refus applicatif
   probable : ACL, API `forbidden`, nginx nu). La montée coûte ~5 s et une ouverture de Chrome, et insiste pour un refus
   qui ne changera pas. L'arrêter après la première lecture HTTP est un changement de conduite (il pourrait couper un WAF
   muet). Recommandation : garder la montée tant qu'une mesure réelle ne montre pas de refus applicatifs fréquents ; à
   trancher après le prochain passage du banc des 43 cibles. Détail : `docs/audit-anti-blocage-2026-12-09.md` (F4).
2. **Un 403 de défi à la première page est classé « banni » pour l'identité**, pas « alerte » (`verdict_identite`).
   C'est conservateur (on retire l'identité plutôt que d'insister) mais ça la retire pour un CAPTCHA, pas pour un
   bannissement. Faut-il distinguer les deux ? Recommandation : oui, seulement si les identités multi-comptes deviennent
   un usage réel ; le changement touche `verdict_identite`, donc mérite sa propre mesure.

## Matrice anti-bot autorisée (2026-12-10)
1. **Texte d'autorisation par hôte** : la liste des 32 sites est reçue ; pour peupler `autorisations.yaml` (jamais
   commité), il faut le texte exact de chaque accord (une ligne `hote` + `autorisation`). Recommandation : l’équipe le
   remplit lui-même ; l'IA fournit le gabarit (`docs/essais/cibles-autorisees-2026-12-10.md`).
2. **Clé de solveur** : pour tester la voie optionnelle (DataDome slider via SurSolver, Turnstile), une clé est requise.
   Décision de l’équipe (coût à la résolution) ; le solveur reste désactivé par défaut.
3. **Ordre de priorité** : commencer la mesure par DataDome/leboncoin (cas d'usage pivot) puis Cloudflare, ou couvrir les
   6 fournisseurs d'abord en détection seule (profiler) ? À trancher.
