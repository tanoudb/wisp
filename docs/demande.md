# La commande `wisp "<demande>" <adresse>`

Étape 3 de la conception (`docs/conception/boucle-produit-2026-12-04.md`, § 2 et § 7) : une seule commande, de la demande en
français à la recette et à la récolte. Aucun service extérieur de modèle de langue : des règles et un vocabulaire.

```
uv run wisp "prix, ville, surface et lien de chaque annonce" https://exemple.fr/annonces
uv run wisp "titre, prix et lien" https://exemple.fr/annonces --essai
```

## Ce que la commande fait, dans l'ordre

| Étape | Ce qui se passe | Code |
|---|---|---|
| 0. Garde | l'hôte est local, ou au registre `autorisations.yaml`, ou `--autorisation « … »` ; puis `robots.txt` doit permettre l'adresse. **Avant toute page** | `boucle.verifier_cible` |
| 1. Demande | la phrase devient des champs : nom, type, obligatoire ou non | `demande.comprendre` |
| 2. Profil, plan, essai | le profil du site, la liste ordonnée des méthodes M1 à M9, l'essai sur échantillon (étape 2, `docs/plan.md`) | `plan` |
| 3. Recette | la recette de la méthode retenue, relue sur l'échantillon, écrite dans `<sortie>/recette.yaml` | `fabrique.fabriquer` |
| 4. Récolte | la récolte existante avec cette recette, le contrôle de qualité (`rapport.md`, `qualite.csv`), les exports | `parcours` |

`--essai` s'arrête à la recette et aux **5 premières lignes** (récolte limitée à 5 pages, dans `<sortie>/essai`). Les
sorties sont dans `outputs/boucle/<nom>` (`--sortie` pour un autre dossier) ; `essai.json` dit la méthode, la complétude, le
verdict de qualité et le **temps de la commande** (total et récolte).

Codes de sortie : `0` fait, `1` arrêt (aucune méthode ne donne les champs, méthode non fabriquée, récolte arrêtée ou
`BLOQUÉ` par le contrôle de qualité), `2` refus avant toute page (garde, demande vide ou ambiguë, option).

## La demande en champs

- Les articles, les verbes d'entrée (« donne-moi », « extraire »…) et « de chaque annonce » sont absorbés ; « chaque annonce »
  donne la collection de sortie (`annonces`).
- Séparateurs : virgule, point-virgule, « et », « ainsi que ». `(facultatif)`, « si possible », « éventuellement » : champ
  facultatif.
- Vocabulaire (`demande._VOCABULAIRE`) : `prix`, `loyer`, `surface` (nombre) ; `ville`, `titre`, `nom`, `description`,
  `reference` (texte) ; `lien`, `url`, `adresse web` (adresse) ; `pieces`, `chambres` (entier) ; `note` (nombre).
- **Un mot inconnu** devient un champ texte, et la commande le dit (« n'est pas dans le vocabulaire »).
- **Un mot ambigu** (`adresse`, `taille`, `numero`) **n'est jamais deviné** : la commande s'arrête (code 2) avec les deux
  lectures. Écrire « adresse web » ou « adresse postale ».

## Les méthodes fabriquées

| Méthode retenue | Recette écrite |
|---|---|
| M1, M2 (API GET) | type `reponse: json`, `json: {bloc: reponse, elements: <chemin de la liste>}` ; M2 ajoute l'hôte de l'API à `hotes` |
| M4 (JSON embarqué) | `json: {bloc: <next_data, ld+json…>, elements: <chemin>}` |
| M5 (sitemap) | départ `sitemap:`, un type `fiche`, un enregistrement par fiche |
| M6 (HTML servi) | blocs répétés (`similaires`), liens « page suivante » suivis |

M3 (POST), M7, M8 et M9 **ne sont pas fabriquées** à cette étape : la commande s'arrête et dit pourquoi.

Règles de la fabrique : un champ introuvable sous son nom dans la source **n'est pas écrit** (avertissement) ; un corps POST
n'est jamais inventé ; la pagination d'une API n'est pas devinée (étape 5) ; la recette est relue sur ses pages modèles avec
les seuils du plan, et n'est pas rendue si elle ne les passe pas. L'HTML est lu **par le nom du champ** (classe, `itemprop`,
`data-champ`, `data-field`), comme l'essai : un site aux classes différentes donne une complétude basse et la commande
s'arrête (jamais de valeur devinée). Les pages modèles coûtent quelques requêtes de plus (`pages lues pour écrire`).

## Le registre des cibles

`autorisations.yaml` à la racine (emplacement réglable par `WISP_AUTORISATIONS` ; **absent du dépôt**, un fichier absent ou
vide = aucun hôte) : une ligne par hôte, `hote` et `autorisation` (le texte de l'accord, sa date, sa référence). Le texte est
repris dans la recette. Ce registre est **à part** de `experiences/sites-autorises.yaml` (hôtes où l'exploration est permise,
qui reste vide) : être autorisé à récolter ne donne aucun droit d'explorer. Code : `wisp.autorisations`.

Sans ligne pour l'hôte : `--autorisation « … »` (pour cette commande seulement, rien n'est enregistré), ou, avec un terminal
et sans `--oui`, la commande pose **une** question (le texte de l'accord). Avec `--oui` ou sans terminal : arrêt.

## Le banc

`uv run python -m pytest tests/test_boucle_banc.py -q -s` : sur les 10 sites factices de M1, M2, M4, M5 et M6
(`tests/banc_methodes.py`), la commande entière produit les mêmes lignes que la recette écrite à la main
(`tests/banc_recettes.py`, textes sans aucun code de fabrication). Le taux s'affiche. `tests/test_fabrique_banc.py` fait la même
comparaison sans la commande (fabrique seule). Seule valeur écartée de la comparaison : `_vu_le`, l'heure de lecture.
