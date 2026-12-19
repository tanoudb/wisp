# Une recette qui casse se répare seule

Un site change : il renomme ses classes, déplace un champ, change une clé de son JSON, déplace son API, change sa
pagination. La recette écrite hier ne lit plus rien, ou lit autre chose. `wisp "<demande>" <adresse> --reparer`
reprend la recette déjà écrite dans la sortie, la relit sur la page d'aujourd'hui, et la répare si elle est cassée.
**Aucune valeur n'est devinée** : un champ qu'on ne retrouve pas reste vide, et l'écran le dit.

## Lancer

```
uv run wisp "prix, ville et lien de chaque annonce" https://exemple.test/ --sortie outputs/boucle/exemple          # 1re fois
uv run wisp "prix, ville et lien de chaque annonce" https://exemple.test/ --sortie outputs/boucle/exemple --reparer # ensuite
```

La première fois écrit `recette.yaml` et, si la qualité accepte la récolte, `signatures.json`. Avec `--reparer` :
sans recette ni signatures dans la sortie, la commande fabrique à neuf comme d'habitude ; sinon elle suit le déroulé
ci-dessous. La récolte repart toujours de zéro (`--tout-refaire`) : une réparation ne reprend pas des enregistrements
lus par une recette cassée.

## Ce qui est gardé (`signatures.json`, à chaque récolte réussie)

Par champ : où il était (sélecteur ou chemin JSON), la **forme** de ses valeurs (« 9 9 € », « Aa », une adresse…),
quelques valeurs vues, sa **place** dans le bloc, la balise, le parent, les classes, le texte voisin (« Ville : »), le
type JSON, sa **complétude** et la forme des valeurs écrites. Pour la récolte : le volume (nombre de lignes). Les
signatures sont lues dans les pages qui ont servi à écrire la recette (`Fabrication.modeles`), puis mises à jour par
les lignes de chaque récolte réussie. Une récolte bloquée par la qualité ne les change jamais.

## Le déroulé de `--reparer`

1. **Avant la récolte**, l'échantillon d'aujourd'hui (la page de départ, ses pages suivantes trouvées sans la recette,
   2 ou 3 fiches) est relu avec la recette. Chaque champ est comparé à sa signature : complétude qui perd plus de 20
   points, valeurs qui n'ont plus la forme attendue. Le sélecteur des blocs, le lien « page suivante », les liens des
   fiches et le motif d'adresses de chaque type de page sont revus de même. Les fiches d'une règle `suivre: json`
   (adresses lues dans le JSON de la liste, `bloc: next_data`) sont lues aussi : une clé renommée côté fiche est
   relocalisée dans le type `fiche`.
   Rien de cassé : la récolte part avec la recette telle quelle. Une recette cassée ne récolte pas.
2. **Relocaliser** : pour chaque champ cassé, tous les éléments du bloc (ou toutes les clés de l'objet JSON) sont des
   candidats, notés de 0 à 1 par leur ressemblance à la signature (poids dans `reparation.POIDS` : forme des valeurs
   0,50 ; valeurs déjà vues 0,15 ; place 0,12 ; texte voisin 0,10 ; classes proches 0,10 ; balise 0,06 ; source 0,05 ;
   parent 0,03 — un indice absent ne compte ni pour ni contre). Un champ est repris à **0,75 ou plus**, et seulement
   s'il n'a pas de rival aussi probable (écart de moins de 0,05, valeurs différentes : « ambigu », le champ reste vide).
   Chaque candidat ne sert qu'un champ. Entre 0,50 et 0,75 : « à vérifier », valeurs non écrites. Dessous : non retrouvé.
3. **Refaire l'essai du plan** si la page de départ ne se lit plus (l'API a changé d'adresse, la liste JSON n'est plus
   là), si la clé de la recette n'est pas retrouvée, ou si plus de la moitié des champs restent introuvables :
   profil, méthodes dans l'ordre, essai, fabrique (comme à la première fois). La recette de la méthode suivante n'est
   gardée que si elle relit chaque champ connu à 90 % de sa complétude de référence.
   Une API en POST (M3) dont la recette porte `entetes` rejoue son POST **avec** ces en-têtes : le POST seul d'abord ;
   s'il ne rend pas le JSON, chaque en-tête relevé est relu sur sa page de départ (une lecture par page, `adresse` de
   la recette ou premier départ de son type), puis le même corps est renvoyé avec eux. Un jeton introuvable dans la
   page arrête la réparation et le dit (nom et source, jamais sa valeur) ; sans `post_entetes`, le POST part seul.
4. **Relire** la recette réparée sur l'échantillon : complétude revenue à 90 % de la référence, forme des valeurs
   gardée. Sinon le champ est **retiré de la recette** (la colonne n'existe plus : le contrôle de qualité ne l'exige
   plus) et dit. Si la clé est perdue ou que rien ne tient : arrêt (code 1), l'ancienne recette est gardée, rien n'est
   récolté.
5. **Garder la trace** : l'ancienne recette devient `recette.v1.yaml` (puis `v2`…), la nouvelle est `recette.yaml`
   avec sa raison en tête, `reparations.json` ajoute une entrée (version, date, raison, champs, scores).
6. **Récolter**, puis comparer le contrôle de qualité aux signatures. Une casse que l'échantillon ne montrait pas
   (volume chuté de moitié ou plus, complétude, forme) est réparée **une seule fois** (jamais de boucle) ; si la
   recette relit pourtant l'échantillon comme avant, la casse vient du site (moins d'annonces) : l'alerte est dite.

Un défi, un refus ou une limite n'est pas une casse : la sentinelle a arrêté la passe (`arret` du résumé), la
commande s'arrête sans rien réparer.

## L'écran

```
[4/6] Recette      version 2 écrite dans …/recette.yaml ; l'ancienne est gardée (…/recette.v1.yaml) ; raison : …
                   réparation : « ville » : `span.ville` → `span.x3` (confiance 0.86 : forme 1.00 · place 1.00 · …)
                   réparation : blocs de « liste » : `article.annonce` → `article.bl-a1`
                   réparation : « ville » non retrouvé, retiré de la recette (jamais deviné) : …
```

## Limites connues

- Les champs `tous: true` (listes) ne sont pas relocalisés : un champ en liste cassé est retiré de la recette et dit.
- La relocalisation lit des **éléments** : un champ qui était un morceau de texte (`motif`) dans un élément, ou qui
  fusionne deux valeurs, n'est pas retrouvé tel quel.
- Une page rendue par Chrome (M7) se relit par le navigateur, mais le banc de perturbations n'en couvre pas (aucun
  Chrome dans ce banc) ; la recette M7 ne suit toujours ni clic ni défilement.
- Une API dont l'adresse change est retrouvée par l'essai du plan (relevé du navigateur) : sans `--navigateur`, la
  méthode refaite ne peut pas la retrouver.
- Seuils et poids écrits avant la mesure ; les trois poids de structure (place, balise, parent) ont été abaissés une
  fois, après un seul cas d'essai (voir le rapport `docs/essais/reparation-2026-12-04.md`).

## Le banc de perturbations (sans réseau)

`tests/banc_perturbations.py` change le visage des faux sites du banc des méthodes entre deux récoltes (le même
serveur local) ; `tests/test_reparation_banc.py` mesure et affiche (`uv run python -m pytest tests/test_reparation_banc.py -q -s`,
environ 15 s) la part des champs retrouvés sans intervention et l'exactitude après réparation.
`tests/test_reparation.py` (signatures, détection, relocalisation, traces) et `tests/test_cli_reparation.py` (vrai
moteur, faux site) complètent.
