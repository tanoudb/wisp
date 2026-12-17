# GOAT — le faux positif du bandeau de page et de la constante de configuration (17/12/2026, core, carte `t_652c7e5b`)

Suite des essais réels sur les billetteries et le drop (`docs/essais/billetteries-drop-2026-12-16.md`, § 3 des
manques — « le défaut le plus gênant ») : le 16/12, `wisp "titre, prix et lien de chaque sneaker"
https://www.goat.com/` rendait une ligne `{"titre": "Livraison avant les fêtes", "lien":
"https://www.goat.com/collections/instant", "prix": 29023.0}` et le contrôle de qualité la disait **ACCEPTÉ**
(1 ligne, titre/lien/prix à 100 %). La carte demandait de mesurer pourquoi `props.cmsBanners[*]` l'emportait
comme liste d'éléments (`_meilleure_liste`), comment `runtimeConfig.MAX_BID_AMOUNT` était lu comme un prix
(`_cle_json`), et ce que le contrôle de qualité laissait passer — puis un changement isolé à la fois.

## Mesuré le 17/12 (rejeu hors ligne sur les pages gardées du 17/12)

Page du 17/12 `https://www.goat.com/fr-fr` lue une fois par l'essai public (16:07, `--essai --oui --robots
--autorisation "Essai de lecture publique demandé par l'équipe (échantillon de 5 lignes, robots.txt respecté)"`,
2 requêtes, transport `empreinte`), puis rejouée hors ligne (`--rejouer-pages`, aucune requête, aucun Chrome) avec
la même commande. `next_data` : 280 828 caractères ; `props.cmsBanners` 3 bandeaux (`type: CtaBannerSection`,
`title`, `buttonLink` = `https://www.goat.com/collections/instant`) ; `runtimeConfig` 34 clés dont
`MAX_BID_AMOUNT` = 29 023 ; `props.pageProps.discoverTabFeed.sections` 49 sections ; `ld+json` 69 Ko.

| | avant : essai du 16/12 (code d'avant `2dd49f9`) | après : code du 17/12 (`8d8ba38`, rejeu hors ligne) |
|---|---|---|
| méthode retenue | M4, 1 enregistrement | M4 gardée, 3 enregistrements |
| `titre` / `prix` / `lien` | 100 % / 100 % / 100 % (`prix` = 29 023.0) | 100 % / 0 % / 100 % |
| d'où vient le prix | `de_la_fiche: ["prix"]`, « objet « runtimeConfig » du bloc next_data » | `de_la_fiche: []` — « fiches (1 lues) : aucun objet de leur bloc ne porte prix rempli » |
| complétude / verdict | 100 %, **ACCEPTÉ** (récolte : « Verdict : ACCEPTÉ », 1 ligne) | **67 %**, « prix 0% : champ trop vide » ; essai arrêté, **code 1, aucune recette** |
| liste lue (3 éléments) | `props.cmsBanners[*]` : `Holiday Shipping`, `Holiday Shipping `, `Livraison avant les fêtes ` | la même : `titre` 100 %, `lien` 100 %, `prix` vide |

**Ce qui a corrigé le prix (sans changement nouveau)** : `MAX_BID_AMOUNT` a les jetons `max`, `bid`, `amount` ;
`amount` est un indice du concept `prix`, et `max` est dans `_NEGATIFS_PRIX` depuis `2dd49f9` (16/12 21:33,
champs imbriqués). `plan.chemin_json(PRIX, runtimeConfig)` rend `None` ; sans `max` dans `contre`, il rend
`("MAX_BID_AMOUNT", False)` (prouvé par `tests/test_goat_bandeau.py`). La cause dite est « aucune clé du concept
dans le JSON (« price », « prix », « preis »…) : rien n'est deviné ». La constante de configuration n'est donc
plus lue comme un prix.

**Pourquoi `props.cmsBanners[*]` l'emporte (`_meilleure_liste`)** : le score est `(champs trouvés parmi les 3
premiers éléments, longueur)`. `props.cmsBanners[*]` trouve 2 champs sur 3 (`title` → `titre`, `buttonLink` →
`lien`), longueur 3 → score `(2, 3)` ; `props.pageProps.discoverTabFeed.sections[*]` trouve `title` seul
(`titre`, 2 des 3 premiers), longueur 49 → score `(1, 49)`. Le 2 passe avant la longueur : la liste des bandeaux
gagne. La vraie liste de sneakers n'est **pas** dans le `next_data` (produits chargés par JavaScript) : aucune
liste de données n'est candidate dans la page.

**Ce que le contrôle laisse passer** : `_juger` rejette ici parce que `prix` est vide à 100 %, sous
`completude.obligatoire_rejet` (0,50) — « prix 0% : champ trop vide » ; l'essai s'arrête donc avant la récolte
(code 1, aucune recette écrite). Avec une ligne où les trois champs sont remplis (1 ligne), il n'y a aucune
alerte et le verdict est ACCEPTÉ ; avec un champ obligatoire vide, `qualite.bloquer` ne bloque pas sous
`mise_en_oeuvre.lignes_minimum_pour_bloquer` (10) : il écrit « (seulement 1 lignes : trop peu pour bloquer) »
en alerte, donc « ACCEPTÉ avec avertissements ». Aucun seuil n'a été changé
(`docs/essais/seuils-plan-2026-12-04.json`, `seuils-qualite-2026-12-04.json`).

## Ce qui reste (mesuré, non corrigé ici)

Demande **sans prix** — `wisp "titre et lien de chaque sneaker" https://www.goat.com/fr-fr --essai --oui --robots`
(rejeu hors ligne) : M4 retenue, 3 enregistrements, `titre` 100 %, `lien` 100 %, recette écrite, récolte d'une
ligne `{"titre": "Livraison avant les fêtes", "lien": "https://www.goat.com/collections/instant"}` et rapport
**« Verdict : ACCEPTÉ »** (1 ligne, 100 %, code 0). M6 et M9 (essayées seulement quand M4 ne suffit pas) lisent
aussi du contenu de page : 5 enregistrements, `titre` 100 % (titres `h4` de classe
`HeaderNavigationDesktop__Title-sc-1sl4j5`), `lien` 100 % (liens du menu), `prix` 0 %.

Un bandeau de page (`props.cmsBanners[*]`) et le menu (`HeaderNavigationDesktop__Title`) ne sont pas des lignes
de données ; aucune heuristique mesurée ici ne les distingue sans risque (le lien est le même pour les trois
bandeaux, la longueur des sections de contenu les ferait gagner, et M6 lirait le menu). C'est une décision à
prendre : carte « Décision humaine : GOAT — le bandeau de page (`props.cmsBanners[*]`) et le menu sont lus comme
liste de données pour « titre et lien » » (`t_44e219d0`, bloquée).

## Changement

Aucun changement de code (le prix a été corrigé par `2dd49f9`) ; aucun seuil changé. Un fichier de test neuf,
`tests/test_goat_bandeau.py` (3 tests) : la constante de configuration n'est plus un prix (et le redevient sans
`max` dans `contre`), le bandeau lu sans prix est rejeté (« prix 0% : champ trop vide »), le bandeau reste lu
pour une demande sans prix. Journal `notes/ia/journal.md`, commentaire sur la carte `t_652c7e5b`.

## Fichiers

- `tests/test_goat_bandeau.py`, `docs/essais/goat-bandeau-2026-12-17.md`, `notes/ia/journal.md`.
- Hors dépôt (SSD) : `ecosysteme-hermes/cache/goat-mesure-2026-12-17/` — `pages/` (8 pages gardées : page
  d'accueil, fiche, pages M9), `essai-reel-2026-12-17-titre-prix-lien.json`, `essai-rejeu-titre-prix-lien.json`,
  `essai-rejeu-titre-lien.json`, journaux du rejeu et rapport de la récolte « titre et lien ».
- Preuves du 16/12 (déjà là, non touchées) : `outputs/drops/goat/` de `/Users/ethan/dev/wisp`.
