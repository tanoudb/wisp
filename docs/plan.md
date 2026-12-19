# Le plan de méthodes (`wisp profiler --plan` et `--essayer`)

Étape 2 de la conception (`docs/conception/boucle-produit-2026-12-04.md`, § 3 et § 7) : le profil d'une adresse donne une
**liste ordonnée de méthodes d'acquisition**, puis un **essai sur échantillon** garde la première qui remplit les champs
demandés. Code : `src/wisp/plan.py`. Seuils et bornes : `docs/essais/seuils-plan-2026-12-04.json` (dans la roue
installée : `wisp/seuils/` ; on ne les change pas après avoir vu un résultat : version nouvelle du fichier).

## Les neuf méthodes

| # | Méthode | Ce que le profil doit avoir vu |
|---|---|---|
| M1 | API GET du même hôte | réponse JSON relevée au rendu (`--navigateur`) |
| M2 | API GET d'un sous-domaine du site | idem, `sous_domaine` |
| M3 | API POST | requête POST relevée (corps rejoué tel quel, jamais inventé ; **sans corps** vu : POST sans corps, jamais l'objet vide `{}`) |
| M4 | JSON embarqué | bloc `ld+json`, `next_data`, `etat:`, `variable:` assez gros |
| M5 | sitemap comme source d'adresses, puis les fiches | sitemap annoncé, page lisible en HTTP |
| M6 | HTML servi en HTTP | texte visible suffisant, pas de signe de JavaScript |
| M7 | HTML rendu par le navigateur | page non lisible en HTTP (coquille, `#root` vide) |
| M8 | navigateur avec identité | défi vu en HTTP ou au rendu |
| M9 | liste puis fiches | page lisible en HTTP ; les champs ne sont que dans les fiches |

Ordre : M4 → M1/M2 → M3 → M5 → M6 → M9 → M7 → M8, en sautant ce que le profil exclut. Chaque rang porte sa raison.

**M5 n'est jamais proposée pour une page de recherche ou une liste filtrée** (paramètres `text=`, `q=`, `query=`, `search=`,
`category=`, `filter=`… ou un chemin `/recherche`, `/search`, `/resultats`) : les fiches du sitemap n'ont aucun rapport avec
la recherche. Une adresse du site entier (accueil, liste sans filtre) garde M5.
**L'échantillon du sitemap lit d'abord les adresses qui changent** (17/12, billetweb) : un sitemap range souvent ses
pages fixes en tête (sans `<lastmod>`) puis ses fiches derrière (avec `<lastmod>`) ; les adresses qui portent un `lastmod`
sont lues d'abord, les autres gardent leur ordre (sans `lastmod`, l'ordre du fichier ne change pas). Une page fixe lue en
tête ne dit pas ce que sont les fiches.

## Utiliser

```
uv run wisp profiler https://exemple.fr/annonces --navigateur --plan --champs titre,prix:nombre,ville,lien:lien
uv run wisp profiler https://exemple.fr/annonces --navigateur --essayer --champs titre,prix:nombre,ville,lien:lien
```

- `--champs nom[:type][?]` : type `texte` (défaut), `entier`, `nombre`, `lien`, `duree_ms` ; `?` = champ facultatif.
- `--plan` : le plan, aucune requête de plus. `--essayer` : joue le plan (3 pages par méthode, 20 éléments d'une API),
  sous `robots.txt` (une adresse interdite n'est pas demandée), et écrit `outputs/plan/<hôte>/essai.json`.
- Sans `--navigateur`, M7 est essayée seulement si le profil la propose et que le navigateur existe ; M8 est toujours
  « impossible » dans la commande (pas de navigateur à identité : l'escalade de la récolte la gère).

## Le jugement

Complétude calculée par `wisp.qualite` : part des enregistrements où le champ est rempli **et du bon type**. Une méthode
passe si la complétude globale des champs obligatoires est **≥ 90 %** et qu'aucun n'est sous **70 %** (sous 50 % : rejet
à lui seul). On garde la **première** qui passe ; sinon la meilleure, avec un avertissement. Moins de 5 enregistrements :
3 pages de plus avant de juger. Coût borné (pages et secondes par méthode et au total) et journalisé.

## Limites connues

- Le HTML se lit par le **nom du champ** (classe, `itemprop`, `data-champ`) ; un site dont les classes ne portent pas les
  noms demandés donnera une complétude basse, jamais une valeur devinée. Le lexique de `sans_recette` (annonces) n'y est
  pas branché.
- M3 : la commande rejoue le POST relevé ; un POST sans corps vu (le navigateur n'a vu ni texte ni octets envoyés)
  est rejoué **sans corps** (`post: {}` dans la recette) ; un corps binaire ou trop long, ou un POST dont le corps
  n'est pas lisible (`corps_requete` `None`), n'est pas rejoué (pas de M3).
- Le banc (`tests/banc_methodes.py`) simule ce que Chrome rend et relève : aucun vrai navigateur dans les tests.
- Le plan de sources (`--essayer --multi-source`, P5 : `plan.essayer(multi_source=True)`) retient les méthodes qui
  passent le seuil mais n'écrit pas `sources:` dans la recette fabriquée : la déclaration `sources:` (plusieurs
  sources pour les mêmes données) est écrite par l'opérateur dans une recette (`docs/recettes.md`, « Plusieurs
  sources »), que `wisp recolte lancer` joue en une seule commande avec le budget de volume par hôte dans `parcours`
  (rapport `docs/essais/sources-recette-2026-12-19.md`).
