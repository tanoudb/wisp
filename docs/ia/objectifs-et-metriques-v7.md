# Régime rapide — protocole écrit d'avance (version 7)

Écrit et commité **avant** toute mesure. Aucun seuil ne se change après avoir vu un résultat. Les protocoles v2 à v6 et
les seuils C1 à C9 ne bougent pas ; v7 ne lit aucun jeu déjà lu par eux (v6 a lu les hôtes 1200 à 1259 avec les graines
801 à 808, mais sur **d'autres pages** : 40 pages écrites en `depart` d'une structure `catalogue`, sans suite devinée ni
sitemap — ce que v7 mesure n'a jamais été mesuré).

## Question

Les deux plafonds que v6 n'a pas pu mesurer (mesure du 14/12, carte `t_603b1cca`) :

- **plafond 4** : `parcours.LECTURE_AVANCE_MAX` 4 → 8 (pages d'après lues d'avance quand la suite se devine) ;
- **plafond 5** : `parcours.SITEMAP_FACTEUR_PAGES` 10 → 20 (adresses de sitemap mises en file avec `--pages-max N`,
  plancher 20).

Le changement isolé apporte-t-il un gain de vitesse **sans** hausse du taux de défis, du taux de 403 ni perte
d'exactitude ? (Conduite : `docs/regles.md`, « Conduite / régime rapide ».)

## Ce que v6 ne pouvait pas déclencher, et ce que v7 change

- v6 partait de 40 pages écrites en `depart` : la suite ne s'y devinait jamais (aucun lien `suivante` suivi, aucune
  `concurrence` : largeur 1, donc `combien = min(LECTURE_AVANCE_MAX, largeur − 1) = 0`), et aucun sitemap n'y était
  mis en file (`depart` sans sitemap).
- v6 mesurait 0,07 à 0,27 s les 40 pages d'une passe complète : la différence cherchée était sous le bruit (leçon du
  plafond 1, mesure du 14/12). v7 ajoute une **latence par page** au faux site.

## Latence par page du faux site

Le faux site (`tests/site_factice.py`, `SiteFactice(latence_page=0,25)`) attend **0,25 s** avant de répondre à chaque
requête d'un **hôte simulé** (`/rc/…`), quel que soit le statut (200, 401, 403, 429). Aucune autre latence : le rythme
reste `libre` (aucun délai de recette), aucun Crawl-delay (`robots.txt` ignoré, le défaut), les pages `/sm/…` ne paient
pas cette latence. Une passe complète de 40 pages dure donc plus d'une seconde (≈ 2 s à 5 pages en vol, ≈ 1,3 s à 8).

## Le jeu v7 — mêmes 60 hôtes, 3 jours, 40 pages, graines 801 à 808

- **60 hôtes de test** `hote-1200.localhost` à `hote-1259.localhost`, tirés sur l'empreinte du gel C5
  (`docs/essais/gel-c5-2026-12-03.json`, `generer_hotes_apres_gel`, fournisseur indépendant) — les mêmes hôtes qu'en v6,
  avec leurs règles cachées (`wisp.ia.banc`).
- **3 jours** (0, 1, 2 : le changement de règle des hôtes tombe au jour 3), **40 pages par passe et par hôte**,
  `--pages-max 40`.
- **Faux site** : structure `suivie` (`SiteFactice(rc_structure="suivie", rc_elements=80, rc_par_page=1,
  latence_page=0,25, hotes_simules=…)`) : 80 pages de liste `/rc/liste?page=1..80`, 80 fiches `/rc/fiche/1..80`, 80
  zones `/rc/zone/1..80` ; **chaque** page porte le lien `a.suivante` vers la page de même type qui suit
  (`/rc/fiche/k` → `/rc/fiche/k+1`), sauf la dernière de son type.
- **La chaîne d'un hôte** est le premier type de page rendu en HTTP simple (règle `rapide` au jour 0) dans l'ordre
  `liste`, `fiche`, `zone` : 36 hôtes sur `liste`, 23 sur `zone`, 1 sur `fiche` (propriété du gel C5 et de la graine des
  hôtes, constatée en écrivant le banc, pas un résultat de mesure ; chaque hôte a un type rapide). Toutes les pages de la
  chaîne sont donc rendues en HTML simple.
- **La fenêtre de 40 pages d'un hôte** est tirée par la graine du jeu (graines 801 à 808, un huitième des hôtes par
  graine, `rang % 8`) : `rng = random.Random(f"regime-rapide-v7:{graine}:{hote.nom}")`, début `s = rng.randint(1, 41)`,
  pages **`s` à `s + 39`** de la chaîne. Mêmes 40 pages les 3 jours, pour les deux jeux et les deux bras.
- **Moteur** : `http` (`MoteurRapide`, seul moteur qui lit en parallèle), `rythme: libre`, `robots.txt` ignoré (défaut),
  `concurrence: 8`, mémoire des sites active et isolée par bras (`WISP_MEMOIRE` à part), aucun site réel, aucun CAPTCHA,
  aucun compte.

### Jeu A — suite devinée (pour le plafond 4)

Recette d'un hôte, écrite par le banc (`scripts/mesure_regime_v7.py`) :

- `depart` = la **seule** page `s` de la chaîne de l'hôte, avec son type (sa règle est `rapide` au jour 0) ;
- le type de la chaîne a pour seule règle `suivre: - {liens: "a.suivante", vers: <type>}` ; les liens vers fiches et
  zones d'une liste ne sont pas suivis ;
- les autres types (`liste`, `fiche`, `zone`) sont déclarés avec leur `requis` (`.lien` pour `liste`, `.annonce` pour
  `fiche` et `zone`), sans `suivre` ;
- aucun sitemap dans ce jeu : la borne du sitemap n'y joue aucun rôle.

Les 39 pages suivantes ne s'obtiennent qu'en suivant `suivante` à chaque page lue, et `_deviner_la_suite` les demande
en avance : `combien = min(LECTURE_AVANCE_MAX, largeur − 1)` — largeur 8 → 4 pages d'avance (5 pages par tour) contre
7 (8 pages par tour) ; `restant` empêche de dépasser les 40 pages du budget. Une page devinée n'entre dans la récolte que
si le vrai lien `suivante` la désigne ensuite (c'est le cas : la chaîne avance d'un cran).

### Jeu B — sitemap (pour le plafond 5)

Recette d'un hôte :

- `depart` = un sitemap servi par le faux site **sur l'hôte** :
  `{sitemap: 'http://<hote>:<port>/sm/suite-<type>-<s>.xml', type: <type de la chaîne>}` ;
- ce sitemap liste, dans l'ordre du fichier (`/loc`) : d'abord les **40 pages `s` à `s + 39`** de la chaîne de l'hôte,
  puis **960 adresses de remplissage** de la même forme (`1000 + i`, même type, même hôte), 1 000 adresses de l'hôte en
  tout (`tests/site_factice.py`, `SITEMAP_SUITE_PAGES = 40`, `SITEMAP_SUITE_TOTAL = 1000`) ;
- **aucune** règle `suivre` dans ce jeu (les 40 pages viennent de la file du sitemap ; la lecture d'avance n'y joue aucun
  rôle).

Avec `--pages-max 40`, la borne de mise en file (`parcours._limite_sitemap` = `max(20, SITEMAP_FACTEUR_PAGES × 40)`)
vaut **400** (facteur 10) contre **800** (facteur 20) : les deux bras sont bornés (1 000 > 800), le sitemap est lu en
entier, les 40 premières adresses (la chaîne) sont les mêmes dans les deux bras et se lisent 8 à la fois ; seule la
longueur de la file change (400 contre 800 adresses mises en file, 600 contre 200 restantes).

## Ce que le banc mesure (`scripts/mesure_regime_v7.py`)

- **Vitesse** : pages demandées (chemins distincts du journal du faux site pour la passe) divisées par la durée réelle de
  la passe (`cli.main`, sitemap et mises en file comprises) ; secondes par page (médiane, p95 par hôte).
- **Défis** : pages servies en coquille JavaScript (`coquille` du journal) divisées par les requêtes ; **403** : réponses
  403 divisées par les requêtes ; **limites** (429, 503, 401 : 401) : dites à part, hors du verdict.
- **Exactitude** : pages de la fenêtre attendue (`s` à `s + 39`) servies en 200 et sans coquille, divisées par 40.
- **Appariement par hôte** (jamais par page), **IC 95 % par bootstrap par hôte** (2 000 tirages, graine 20261213),
  moyenne des écarts sur les 60 hôtes appariés.
- **Témoin** : plafonds d'aujourd'hui, aucun changement. **Changement** : le seul plafond du bras, appliqué dans le
  processus de la mesure (aucun fichier touché par la mesure ; le code ne change qu'après le verdict).

## Règle de verdict (la même qu'en v6, fixée maintenant)

- « **Gain** » : l'IC 95 % de l'écart apparié de la vitesse (changement − témoin) est entièrement au-dessus de 0.
- « **Sans perte** » : l'IC 95 % des écarts de taux de défis et de taux de 403 est au plus **1 point** ; celui de
  l'exactitude au moins **−1 point**.
- « **Gardé** » : gain ET sans perte. « **Annulé** » : IC 95 % de la vitesse entièrement au-dessous de 0, ou une perte
  démontrée (IC 95 % d'un taux entièrement au-dessus de 1 point, ou de l'exactitude entièrement sous −1 point). Sinon
  « **non démontré** » : le plafond reste à aujourd'hui.
- **Chaque plafond est jugé sur son jeu** : plafond 4 sur le jeu A (témoin = jeu A, `LECTURE_AVANCE_MAX` 4) ; plafond 5
  sur le jeu B (témoin = jeu B, `SITEMAP_FACTEUR_PAGES` 10). Un plafond par commit, **annulé** si le verdict n'est pas
  « gardé » (le plafond reste à aujourd'hui, aucun changement de code).
- Une mesure qui exigerait un compte réel, un achat ou un contournement de CAPTCHA n'est pas faite : carte « Décision
  humaine : … », bloquée.

## Ordre

Plafond 4 (jeu A : `temoin` puis `plafond 4`) → plafond 5 (jeu B : `temoin` puis `plafond 5`).
