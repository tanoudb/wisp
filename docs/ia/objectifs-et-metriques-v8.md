# Régime rapide — protocole écrit d'avance (version 8) : voie `api` sur le réseau réel

Écrit et commité **avant** toute mesure (17/12/2026). Aucun seuil ne se change après avoir vu un résultat.
Les protocoles v2 à v7 et les seuils C1 à C9 ne bougent pas ; v8 remplace la **voie `api`** du banc du
régime rapide (plafond 2) : elle se mesure sur le réseau réel autorisé (Vinted), plus sur le faux site
(décision : `docs/essais/banc-api-reseau-reel-2026-12-17.md`).

## Question

Sur le réseau réel autorisé (Vinted, accord d'Ethan du 16/12/2026), `api.lire_pages(adresses, workers=8)`
(plafond 2, `api.TRAVAUX_DEFAUT = 8`) apporte-t-il un gain de vitesse par rapport à
`api.lire_pages(adresses, workers=4)`, le geste 429 en place (`_attente_de_limite` 2 s puis 4 s,
`ESSAIS_LIMITE` 2, `_Porte` resserrée à une lecture au premier 429), sans hausse du taux de 429 ni du taux
de 403, et sans perte d'exactitude ?

## Le jeu v8 — la page 1 de la recherche Vinted

- **Cible** : `https://www.vinted.fr/catalog?search_text=mini%20pc`, page 1 (recette livrée
  `vinted-liste.yaml`) ; **ses 96 adresses de fiches**, lues **une fois** avant les deux bras et gardées dans
  un fichier (`adresses.json`) : les deux bras lisent les mêmes 96 adresses, dans le même ordre.
- **8 blocs de 12 adresses** dans l'ordre de la liste (bloc `i` = adresses `12i` à `12i + 11`) : chaque bloc
  est une **passe** (`api.lire_pages(urls_du_bloc, workers=w)`, un Chrome par passe, un onglet par adresse,
  résultats dans l'ordre de la liste du bloc). Aucune autre lecture entre les blocs. C'est l'unité appariée.
- **Bras** : témoin `workers=4` ; changement `workers=8` (`TRAVAUX_DEFAUT = 8`). Même code (geste 429 en
  place), même profil Chrome et même identité pour les deux bras, `robots.txt` ignoré (le défaut),
  `WISP_RACINE` et sorties sous le SSD ; aucune mémoire d'un bloc à l'autre.
- **Ordre** : alternance pour équilibrer le temps et la fenêtre de limite : bloc pair `i` → 4 puis 8 ; bloc
  impair → 8 puis 4. 16 passes au total, un Chrome par passe. Aucune exploration en évaluation.

## Mesure par passe (bloc de 12)

- **Vitesse** : 12 / durée réelle de la passe (fiches par seconde) ; secondes par fiche = durée / 12.
- **Fiches lues (exactitude)** : `Reponse` de statut 200 qui porte un bloc `ld+json` `@type: Product` avec
  `titre` et `prix` non vides (jamais devinés) ; exactitude = fiches lues / 12.
- **429** : `Reponse` de statut 429 rendue par `lire_pages` (après `ESSAIS_LIMITE` = 2 essais) ; **403** :
  `Reponse` de statut 403 ; **erreurs** : exceptions rendues par adresse (dites à part, hors taux) ;
  taux de 429 (resp. 403) = nombre / 12, en points de pourcentage.
- **Défis** : le site réel n'injecte pas de coquille JavaScript : un défi est une `Reponse` de statut 403/429
  dont le contenu porte un défi (`sentinelle.detecter_blocage`) ou une exception de délai de défi — compté
  comme 429/403 et dit à part.
- **Requêtes** : nombre de `Reponse` non-exception rendues par `lire_pages` (12 adresses au plus ; une
  exception par adresse est comptée à part).

## Appariement et IC

- **Appariement par bloc** (jamais par adresse) : l'écart d'un bloc = changement − témoin (même bloc lu dans
  les deux bras). 8 blocs appariés.
- **IC 95 %** par bootstrap sur les 8 blocs (2 000 tirages, graine 20261213), pour l'écart de vitesse, de
  taux de 429, de taux de 403 et d'exactitude.

## Règle de verdict (la même qu'en v6, fixée maintenant)

- « **Gain** » : l'IC 95 % de l'écart apparié de la vitesse (changement − témoin) est entièrement au-dessus
  de 0.
- « **Sans perte** » : l'IC 95 % des écarts de taux de 429 et de taux de 403 est au plus **1 point** ;
  celui de l'exactitude au moins **−1 point**.
- « **Gardé** » : gain ET sans perte. « **Annulé** » : IC 95 % de la vitesse entièrement au-dessous de 0, ou
  une perte démontrée (IC 95 % d'un taux entièrement au-dessus de 1 point, ou de l'exactitude entièrement
  sous −1 point). Sinon « **non démontré** ».
- **Suite** : gardé → `TRAVAUX_DEFAUT = 8` reste (aucun changement de code). Sinon (annulé ou non démontré) :
  le changement 4 → 8 est annulé et `api.TRAVAUX_DEFAUT` revient à 4 (le plafond reste à son plafond
  d'avant, comme le prévoit v6 ; commit séparé). Une mesure qui exigerait un compte réel, un achat ou un
  contournement de CAPTCHA n'est pas faite : carte « Décision humaine : … », bloquée.

## Limites écrites d'avance

- Un seul hôte réel (Vinted) et une seule liste (page 1 d'une recherche) : l'IC par bootstrap sur 8 blocs
  mesure la variation d'un seul moment et d'un seul site.
- La liste Vinted n'est pas un jeu simulé : les annonces peuvent disparaître entre les deux bras ; les
  adresses gardées avant les bras sont les mêmes pour tous.
- Le geste 429 resserre la porte à 1 au premier 429 : dans un bloc de 12, le plafond 2 ne joue qu'au départ
  du bloc (les lectures initiales) ; c'est ce que le plafond change dans un lot de 12, pas la totalité d'un
  lot de 96.
- Un gain mesuré ici ne prouve rien pour un autre site.
