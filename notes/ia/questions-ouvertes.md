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

## Régime rapide (2026-12-13)
Ethan a donné le régime rapide : un changement isolé à la fois, mesuré avant/après (vitesse + taux de défis/403) ;
protocole écrit d'avance dans `docs/ia/objectifs-et-metriques-v6.md` (graines 801 à 808, hôtes de test 1200 à 1259,
seuils de verdict fixés avant la mesure). Ce qui est tranché et ce qui bloque :

1. **Mesuré le 14/12 (annulé)** : la concurrence par transport, 6 contre 12, sur les 60 hôtes de test (graines 801
   à 808) : écart de vitesse −9,69 page/s, IC 95 % [−18,73 ; −1,26], défis/403/exactitude inchangés → **le défaut
   reste 6** (banc `scripts/mesure_regime_rapide.py`, rapport `docs/essais/regime-rapide-2026-12-14.md`). La cause
   mesurée : le faux site local borne la passe (0,07 à 0,27 s les 40 pages ; 129 passes sur 180 arrêtées par des 429),
   donc l'écart dit la capacité du faux site, pas la latence d'un vrai réseau.
   **Tranché (ancien)** : la concurrence par transport (`CONCURRENCE_AUTO = 6`) ne se lève que si le transport `nu` est **prouvé**
   (`fabrique.py:1779`, une page à la fois sinon) — on mesure 6 contre 12 avant de toucher au code ; le défaut reste
   6 tant que la mesure ne montre pas un gain sans hausse des défis.
2. **Mesuré le 15/12 (gardé)** : `api.lire_pages(workers=…)` sur les 60 hôtes de test (40 fiches par passe, un Chrome
   par passe, graines 801 à 808) : écart de vitesse +3,06 pages/s, IC 95 % [+3,01 ; +3,10], défis/403/exactitude sans
   perte (défis −0,01 point [−0,04 ; 0], 403 +0,08 point [0 ; +0,21], exactitude −0,04 point [−0,11 ; 0]) →
   **`TRAVAUX_DEFAUT` passe à 8** (banc `scripts/mesure_regime_rapide.py` voie `api`, rapport
   `docs/essais/regime-rapide-2026-12-15.md`). Résolution mesurée : passes de 8,62 à 10,09 s au témoin, 4,84 à 7,06 s
   au plafond (leçon du plafond 1 tenue) ; limites : 1 passe sur 180 en `TargetClosedError`, défis = coquilles
   JavaScript servies (17,8 %). Restent les plafonds 4 (lecture d'avance) et 5 (sitemap), qui demandent un protocole v7
   écrit d'avance (`t_0642a4f8`).
3. **Blocage réel (mesure)** : la lecture d'avance (`LECTURE_AVANCE_MAX = 4`) et le sitemap
   (`SITEMAP_FACTEUR_PAGES = 10`, plancher 20) n'ont **aucune** mesure avant/après sur site réel ; le banc des méthodes
   (21 sites factices) ne dit rien du taux de défis. **Mesurés sur faux site local le 15/12** : plafond 2 (fiches M9,
   gardé), 3 (Chrome chaud), 6 (403 muet) et 7 (pose aveugle) — les trois derniers le même jour, gardés et appliqués le
   16/12 (`docs/essais/regime-rapide-plafonds-2026-12-15.md`) ; le faux site mesure la capacité du moteur, pas la latence
   d'un vrai réseau. Recommandation : mesurer sur les hôtes autorisés, sinon la carte « Décision humaine » pour un site réel
   avec accord écrit.
4. **Blocage réel (furtivité)** : le 403 muet et la pose ~1,5 s touchaient `furtivite/entetes.py`, `moteur.py` et
   `profils/generateur.py`, modifiés non commités par un autre cycle ; ces trois fichiers sont **commités** (arbre propre) et
   les plafonds 6 et 7 ont été mesurés sur le faux site local (15/12 : gardés, appliqués le 16/12), sans écrire dans ces
   trois fichiers (le 403 muet vit dans `wisp.blocage`/`wisp.escalade`, la pose dans `wisp.api` et `wisp.moteur`). Reste à
   mesurer sur un site réel autorisé le taux de défis et de 403 (le faux site ne prouve pas la furtivité) ; les plafonds 4 et
   5 (`LECTURE_AVANCE_MAX`, `SITEMAP_FACTEUR_PAGES`) restent à mesurer avec un protocole v7 écrit d'avance
   (`t_0642a4f8`).
5. **Blocage réel (coût)** : le taux de 403 par le lot des 43 cibles (`docs/audit-anti-blocage-2026-12-09.md`) ne se
   mesure que sur simulations ou faux site ; un compte réel, un achat ou un contournement de CAPTCHA = carte « Décision
   humaine » bloquée.
6. **Banc voie `api` après le geste 429 — tranché le 17/12 (carte `t_a40f10fb`)** : la voie `api` du banc du régime
   rapide (plafond 2) se mesure désormais sur le **réseau réel autorisé** (Vinted, accord d'Ethan du 16/12), protocole
   **v8** écrit d'avance (`docs/ia/objectifs-et-metriques-v8.md`), plus sur le faux site : depuis le geste 429 le faux
   site rend 429 en rafale (35 hôtes sur 60) et une passe sur `hote-1205` prend ~59 s à `workers=8` comme à 4
   (58,97 s contre 61,08 s) ; le protocole v6 ne décrit plus le code (`TRAVAUX_DEFAUT = 8`, `plafond_change(2)` sort
   en `SystemExit`) et son verdict du 15/12 (gardé) sort de l'ancien code. Décision :
   `docs/essais/banc-api-reseau-reel-2026-12-17.md`. **Mesuré le 17/12 (carte `t_48cd82c2`)** : liste lue en
   `navigateur` (le HTTP seul a rendu un 403 avec `cf-ray`, WAF probable ; 96 adresses, 53,35 s), 16 passes (8 blocs
   de 12, alternance, un Chrome par passe) : dans chaque passe, la rafale initiale (`workers` adresses) reste une
   page de défi Cloudflare (`DefiNonPasse` après 30 s) ; `workers=4` lit 8/12 fiches, `workers=8` 4/12 ; 96 défis,
   0 `Reponse` 429 ni 403 ; IC 95 % de l'écart de vitesse +0,0267 fiches/s [+0,0054 ; +0,0554], exactitude
   −33,33 points [−33,33 ; −33,33], 429 +33,33 points → **verdict « annulé »** : `api.TRAVAUX_DEFAUT` revient à 4
   (commit séparé) ; rapport `docs/essais/regime-rapide-v8-2026-12-17.md`.
   **Corrigé le 17/12 (carte `t_effff457`)** : ces « défis » étaient des vérifications Cloudflare passées en
   ~2–5 s et mal jugées — l'en-tête `cf-mitigated: challenge` de la première réponse, gardé à chaque tour par
   `_attendre_fin_du_defi`, la disait « non passée » après 30 s (`docs/essais/banc-api-vinted-defi-2026-12-17.md`) ;
   le HTTP seul rend 403 `cf-mitigated: challenge` (vérification, pas blocage WAF). **Décision** : pas de profil
   persistant ni d'échauffement, le Chrome neuf reste ; la façade suit le document courant
   (`_suivre_le_document`, la `Reponse` est celle de la page relue) ; le plafond 2 se mesure avec le protocole v9
   écrit d'avance (`docs/ia/objectifs-et-metriques-v9.md`, liste page 1 relue en navigateur une fois avant les
   bras) ; `TRAVAUX_DEFAUT` reste 4 en attendant la mesure v9 (gardé → 8, sinon reste 4).

## Veille : plafond de volume par hôte (2026-12-19, carte `t_c0614a3b`)

1. **Quel plafond de volume par hôte donner par défaut à `wisp recolte veiller`, et sur quelle fenêtre ?** Aujourd'hui
   `--budget FICHIER.json` demande au moins un `--plafond HOTE=N` (réglage de l'opérateur, fenêtre 3600 s, marge 0,8 :
   un plafond de N laisse `plafond × marge` pages permises, donc 2 au moins) ; aucun chiffre n'est deviné. Une recette
   de veille ne déclare pas `sources:` : un plafond par défaut par hôte (par exemple « le rythme `intervalle_s` × une
   marge » ou un nombre de pages par heure fixé par l'opérateur) est une décision de conduite, pas une mesure. Décision
   demandée : un plafond par défaut dans la recette (clé `plafond:` sous `sources:` ou un réglage `WISP_PLAFOND`), ou
   aucun (le `--plafond` reste obligatoire avec `--budget`). Détail : `docs/essais/budget-veille-2026-12-19.md`.
