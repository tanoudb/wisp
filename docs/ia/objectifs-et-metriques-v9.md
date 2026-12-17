# Régime rapide — protocole écrit d'avance (version 9) : voie `api` sur le réseau réel, vérification Cloudflare passée

Écrit et commité **avant** toute mesure du plafond 2 (17/12/2026). Aucun seuil ne se change après avoir vu un
résultat. Les protocoles v2 à v8 et les seuils C1 à C9 ne bougent pas. v9 **remplace la mesure du plafond 2**
(voie `api`, `api.lire_pages`, `api.TRAVAUX_DEFAUT` 4 → 8) après la décision
`docs/essais/banc-api-vinted-defi-2026-12-17.md` : la vérification Cloudflare de la rafale initiale d'un
Chrome neuf passe seule en ~2–5 s et pose `cf_clearance` ; la façade la disait « non passée » après 30 s
(en-têtes `cf-mitigated: challenge` de la première réponse gardés à chaque tour). La façade est corrigée
(`_suivre_le_document`, la `Reponse` est celle de la page relue) : le jeu, la question et la règle de verdict
de v8 sont gardés ; seule la mesure est refaite avec la façade corrigée.

## Question

Sur le réseau réel autorisé (Vinted, accord d'Ethan du 16/12/2026), avec la façade corrigée (un Chrome neuf par
passe, aucun profil persistant, aucun échauffement), `api.lire_pages(adresses, workers=8)`
(plafond 2, `api.TRAVAUX_DEFAUT = 8`) apporte-t-il un gain de vitesse par rapport à
`api.lire_pages(adresses, workers=4)`, le geste 429 en place (`_attente_de_limite` 2 s puis 4 s,
`ESSAIS_LIMITE` 2, `_Porte` resserrée à une lecture au premier 429) et `delai_defi_s` à 30 s, sans hausse
du taux de 429 ni du taux de 403, et sans perte d'exactitude ?

## Le jeu v9 — la page 1 de la recherche Vinted

- **Cible** : `https://www.vinted.fr/catalog?search_text=mini%20pc`, page 1 (recette livrée
  `vinted-liste.yaml`), **relue en `navigateur` une fois avant les deux bras** (le HTTP seul rend un 403
  `cf-mitigated: challenge` sur la liste et les fiches : vérification Cloudflare que seul un navigateur passe ;
  `docs/essais/banc-api-vinted-defi-2026-12-17.md`). Ses **96 premières adresses de fiches**, dans l'ordre de la
  liste, gardées dans un fichier (`adresses.json`) : les deux bras lisent les mêmes 96 adresses, dans le même
  ordre. La liste est relue le jour de la mesure (les annonces changent : une fiche du jeu v8 rendait 404).
  Si la liste rend moins de 96 adresses, la mesure s'arrête et le dit (aucune adresse devinée, aucun autre jeu).
- **8 blocs de 12 adresses** dans l'ordre de la liste (bloc `i` = adresses `12i` à `12i + 11`) : chaque bloc
  est une **passe** (`api.lire_pages(urls_du_bloc, workers=w)`, un Chrome neuf par passe, `channel=chrome`,
  headful, un onglet par adresse, résultats dans l'ordre de la liste du bloc). Aucune autre lecture entre les
  blocs. C'est l'unité appariée. Chaque passe tourne dans un sous-processus neuf (`WISP_RACINE` et `TMPDIR`
  neufs sous le SSD : aucune mémoire d'un bloc à l'autre).
- **Bras** : témoin `workers=4` ; changement `workers=8` (`TRAVAUX_DEFAUT = 8`). Même code (la façade corrigée
  du 17/12, geste 429 en place, `delai_defi_s` 30 s), même Chrome, profil neuf par passe, `robots.txt` ignoré
  (le défaut). **Aucun profil persistant, aucune session, aucun échauffement, aucun clic** : un défi Cloudflare
  qui passe seul pendant la lecture est lu normalement.
- **Alternance** : bloc pair `i` → 4 puis 8 ; bloc impair → 8 puis 4. 16 passes au total, un Chrome par passe.
  Aucune exploration en évaluation.

## Mesure par passe (bloc de 12)

- **Vitesse** : 12 / durée réelle de la passe (fiches par seconde) ; secondes par fiche = durée / 12.
- **Fiches lues (exactitude)** : `Reponse` de statut **200** (la page relue après une vérification passée : le
  statut de la **dernière réponse de navigation**, jamais 403 de la vérification — `docs/essais/banc-api-vinted-defi-2026-12-17.md`)
  qui porte un bloc `ld+json` `@type: Product` avec `titre` et `prix` non vides (jamais devinés) ; exactitude =
  fiches lues / 12. Une `Reponse` 404 (fiche retirée entre la liste et la passe) n'est pas une fiche lue.
- **429** : `Reponse` de statut 429 rendue par `lire_pages` (après `ESSAIS_LIMITE` = 2 essais) ; **403** :
  `Reponse` de statut 403 (refus ou page non lue ; une vérification **passée** est la page relue 200/404, pas
  403) ; **erreurs** : exceptions rendues par adresse (dites à part, hors taux) ; taux de 429 (resp. 403) =
  nombre / 12, en points de pourcentage.
- **Défis** : le site réel n'injecte pas de coquille JavaScript : un défi est une exception de délai de défi
  (`DefiNonPasse`) ou une `Reponse` de statut 403/429 dont le contenu porte un défi
  (`sentinelle.detecter_defi` / `detecter_blocage`) — compté comme 429/403 et dit à part. Un défi **passé**
  pendant la lecture (page relue, `cf_clearance` posée, `Reponse` 200/404) n'est pas un défi ; les défis passés
  sont dits à part (`Reponse` dont l'étape `défi` dépasse 1 000 ms), jamais dans le taux de 403 ni dans les
  erreurs.
- **Requêtes** : nombre de `Reponse` non-exception rendues par `lire_pages` (12 adresses au plus ; une
  exception par adresse est comptée à part).

## Appariement et IC

- **Appariement par bloc** (jamais par adresse) : l'écart d'un bloc = changement − témoin (même bloc lu dans
  les deux bras). 8 blocs appariés.
- **IC 95 %** par bootstrap sur les 8 blocs (2 000 tirages, graine 20261213), pour l'écart de vitesse, de
  taux de 429, de taux de 403 et d'exactitude.

## Règle de verdict (la même qu'en v6 et v8, fixée maintenant)

- « **Gain** » : l'IC 95 % de l'écart apparié de la vitesse (changement − témoin) est entièrement au-dessus
  de 0.
- « **Sans perte** » : l'IC 95 % des écarts de taux de 429 et de taux de 403 est au plus **1 point** ; celui
  de l'exactitude au moins **−1 point**.
- « **Gardé** » : gain ET sans perte. « **Annulé** » : IC 95 % de la vitesse entièrement au-dessous de 0, ou
  une perte démontrée (IC 95 % d'un taux entièrement au-dessus de 1 point, ou de l'exactitude entièrement
  sous −1 point). Sinon « **non démontré** ».
- **Suite** : gardé → `api.TRAVAUX_DEFAUT = 8` (le changement 4 → 8 est appliqué par un commit séparé, avec
  commentaire, docstring et test). Sinon (annulé ou non démontré) : le changement 4 → 8 est annulé et
  `api.TRAVAUX_DEFAUT` reste **4** (le plafond reste à son plafond d'avant, comme le prévoit v6). Une mesure qui
  exigerait un compte réel, un achat ou un contournement de CAPTCHA n'est pas faite : carte « Décision
  humaine : … », bloquée.

## Limites écrites d'avance

- Un seul hôte réel (Vinted) et une seule liste (page 1 d'une recherche) : l'IC par bootstrap sur 8 blocs
  mesure la variation d'un seul moment et d'un seul site ; les annonces peuvent disparaître entre la liste et
  les deux bras (les adresses gardées sont les mêmes pour tous ; une fiche retirée est 404, dite à part).
- La vérification Cloudflare de la rafale initiale (`workers` premières adresses de chaque passe) passe seule
  en ~2–5 s (`cf_clearance` posée) ; `delai_defi_s` reste 30 s : une vérification qui ne cesse pas dans les
  30 s lève `DefiNonPasse` (comptée 429 et dit à part). Le coût de cette vérification est dans la durée de la
  passe, dans les deux bras (à `workers=8`, 8 onglets la reçoivent ; à `workers=4`, 4).
- Le geste 429 resserre la porte à 1 au premier 429 : dans un bloc de 12, le plafond 2 ne joue qu'au départ du
  bloc (les lectures initiales) ; c'est ce que le plafond change dans un lot de 12, pas la totalité d'un lot
  de 96.
- Le HTTP seul (`curl_cffi`) rend un 403 `cf-mitigated: challenge` sur Vinted (vérification, pas blocage
  WAF) : la liste et les fiches se lisent en navigateur ; v9 ne mesure pas le HTTP seul.
- Un gain mesuré ici ne prouve rien pour un autre site.
