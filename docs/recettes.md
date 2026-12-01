# Format d'une recette

Une recette est un fichier YAML qui décrit **un site** : où commencer, quelles pages existent, quoi lire dedans et
quels liens suivre. Wisp la contrôle avant toute requête : une recette fautive est refusée avec la clé fautive, son
chemin (`pages.fiche.enregistrements[0].champs.prix.format`) et sa ligne. Exemple complet et commenté :
[`exemples/annonces.yaml`](../exemples/annonces.yaml).

```yaml
recette: 1
nom: annonces
hotes: [127.0.0.1]
depart: [{url: 'http://127.0.0.1:8765/annonces?page=1', type: liste}]
pages:
  liste:
    url: '^/annonces\?page=\d+$'
    requis: ".fiche"
    suivre:
      - {liens: "a.fiche", vers: fiche}
      - {liens: "a.suivante", vers: liste}
  fiche:
    url: '^/annonces/REF-\d+$'
    enregistrements:
      - collection: annonces
        cle: reference
        champs:
          reference: ".ref"
          prix: {css: ".prix", format: entier}
```

## Clés de premier niveau

| Clé | Rôle | Défaut |
|---|---|---|
| `recette` | Version du format. Toujours `1`. | obligatoire |
| `nom` | Nom court (minuscules, chiffres, `-`, `_`). Il sert de dossier de sortie : `outputs/recoltes/<nom>`. | obligatoire |
| `autorisation` | Texte libre qui dit en vertu de quoi on récolte ce site. **Obligatoire dès qu'un hôte n'est pas local** (`127.0.0.1`, `localhost`, `*.localhost`, `*.test`). | aucune |
| `moteur` | `http`, `navigateur` ou `auto` (voir le README). La ligne de commande (`--moteur`) l'emporte. | `http` |
| `hotes` | Les seuls hôtes demandés comme pages. Un lien vers un autre hôte est écarté et compté. | obligatoire |
| `depart` | Liste de `{url, type}` : les adresses de départ (hôte dans `hotes`) et le type de page de chacune. | obligatoire |
| `variables` | Variables nommées, avec leur valeur par défaut, utilisables dans `garder_si` (voir plus bas). | aucune |
| `parametres_ignores` | Paramètres d'adresse sans effet sur le contenu (`utm_source`…) : retirés pour reconnaître qu'une page est déjà vue. | aucun |
| `rythme` | `libre`, `prudent`, ou un détail (voir plus bas). | `libre` si tous les hôtes sont locaux, `prudent` sinon |
| `robots` | `{agent: nom}` : le nom sous lequel `robots.txt` est lu. | `wisp` |
| `porte_entree` | Un défi qui se valide seul, attendu sans aucune action (voir plus bas). | aucune |
| `bornes` | `{pages_max: N, par_type: {fiche: N}}` : plafonds de pages. | aucune |
| `resoudre_defis` | Le moteur clique-t-il la case d'un défi ? Voir le README, « Les défis ». | `true` |
| `intervention_humaine` | Avec `resoudre_defis: false` et une fenêtre visible : pause pour qu'une personne résolve le défi. | `false` |
| `attente_humain_s` | Durée maximale de cette pause, en secondes. | `300` |
| `pages` | Les types de page (au moins un). | obligatoire |

Toute clé inconnue est refusée (une faute de frappe ne passe pas en silence).

## Un type de page

Chaque entrée de `pages` porte le nom du type (minuscules, chiffres, `_`) et :

| Clé | Rôle |
|---|---|
| `url` | Motif (expression régulière) appliqué au **chemin et aux paramètres** de l'adresse, sans l'hôte. Une page dont l'adresse n'y correspond pas est une alerte `hors_motif`. Les quantificateurs imbriqués évidents (`(a+)+`) sont refusés. |
| `requis` | Sélecteur CSS qui doit se trouver dans une vraie page de ce type. Absent : page « anormale ». Il sert aussi au détecteur de blocage du moteur `auto` : une page sans lui peut être une coquille vide. Pour un type dont les enregistrements se lisent en JSON, le bloc JSON vaut contenu attendu (voir « Enregistrements lus en JSON ») : n'y mettre `requis` que si ce sélecteur est vraiment dans la page reçue, car une page sans lui est « anormale ». |
| `enregistrements` | Les enregistrements à lire dans la page (voir plus bas). |
| `suivre` | Les liens à suivre (voir plus bas). |
| `revisiter` | `toujours`, `jamais` ou `7j` : quand relire une page déjà lue pendant une passe suivante. Par défaut `toujours` si le type a des `suivre` (une liste change), `jamais` sinon. |
| `attendre` | Sélecteur CSS accepté par la recette, **mais pas branché** : rien n'attend encore cet élément. |

## Enregistrements et champs

```yaml
enregistrements:
  - collection: annonces      # nom du fichier de sortie (annonces.jsonl, annonces.csv)
    cle: reference            # un champ, ou une liste de champs, qui identifie l'enregistrement
    champs:
      reference: ".ref"
      prix: {css: ".prix", format: entier}
```

- Par défaut, **un enregistrement par page**. `lignes: "<sélecteur de lignes>"` en lit un par ligne de tableau (les
  champs désignent alors une `colonne`, par nom d'en-tête ou rang à partir de 1) ; `similaires: "<sélecteur>"` en lit
  un par bloc répété. Les deux s'excluent.
- `cle` doit nommer des champs qui existent et qui ne sont pas des listes (`tous`). Deux lectures de la même clé
  mettent l'enregistrement à jour, elles n'en créent pas deux.
- Un champ s'écrit `'sélecteur'` (le texte de l'élément, espaces réduites à une) ou en détail :

| Clé du champ | Rôle |
|---|---|
| `css` | Sélecteur CSS de l'élément. |
| `attribut` | Lire cet attribut (`href`, `src`…) au lieu du texte. |
| `adresse` | Lire le chemin et les paramètres de l'adresse de la page, par un motif à groupe (le groupe 1 est la valeur), sans hôte (pour l'adresse complète : `adresse_page`). Ne se combine avec rien d'autre. |
| `adresse_page` | `true` : l'adresse absolue de la page (schéma, hôte, chemin, paramètres, sans `#fragment`). S'écrit seul : `{adresse_page: true}`. |
| `colonne` | Dans un enregistrement à `lignes` : la cellule (nom d'en-tête ou rang). |
| `json` | Dans un enregistrement lu en JSON (voir plus bas) : le chemin de la valeur dans l'élément (`author.name`, `tags[*]`). Ne se combine pas avec `css`, `attribut`, `colonne`, `adresse`, `adaptatif`, `adresse_page`. |
| `motif` | Expression régulière appliquée au texte lu ; le **groupe 1** est la valeur gardée. Sans correspondance : valeur vide **et** alerte de lecture. |
| `format` | `texte` (défaut), `entier` (`« 401 500 € »` → `401500`), `nombre` (convention française par défaut : virgule décimale), `duree_ms` (`9:58.7` → `598700`). Un symbole ou des lettres collés avant ou après le nombre (`£51.77`, `12 €`, `EUR 12`) sont ignorés. Une valeur illisible donne une valeur vide et une alerte, jamais une valeur devinée. |
| `decimale` | Avec `format: entier` ou `nombre` : `virgule` (défaut : `1 234,5` et `1.234,5` → `1234.5`, `1.234` → `1234`) ou `point` (le point est la virgule décimale, la virgule sépare les milliers : `1,234.56` → `1234.56`, `£51.77` → `51.77`). Refusé sans format numérique. |
| `correspondance` | Table `{texte lu: valeur}` (`{One: 1, Two: 2}`), appliquée après `motif` et avant `format`. Sans `format`, la valeur de la table est rendue telle quelle (`1` reste un nombre) ; avec un `format`, elle est prise en texte et lue par lui. Un texte absent de la table donne une valeur vide et une alerte. Refusée avec `tous`, `present`, `adresse`. |
| `vide_si` | Textes qui valent « pas de valeur ». |
| `tous` | Rendre la liste de toutes les valeurs au lieu de la première. |
| `lien` | Avec `attribut` : rendre l'adresse absolue et sans `#fragment`. |
| `present` | Rendre vrai ou faux selon que l'élément existe. |
| `adaptatif` | Si le sélecteur casse, retrouver l'élément par ressemblance avec ce qu'on y a lu la dernière fois ; chaque relocalisation est signalée dans l'enregistrement. |

Un texte vide est une valeur absente (`null` en JSON Lines, cellule vide en CSV).

Trois cas courants, tirés de [`exemples/books-toscrape.yaml`](../exemples/books-toscrape.yaml) :

```yaml
champs:
  # « £51.77 » → 51.77 : point décimal, symbole ignoré
  prix: {css: ".price_color", format: nombre, decimale: point}
  # classe CSS « star-rating Three » → 3 : le mot est lu par le motif, traduit, puis lu comme entier
  note:
    css: ".star-rating"
    attribut: class
    motif: 'star-rating (\w+)'
    correspondance: {One: 1, Two: 2, Three: 3, Four: 4, Five: 5}
    format: entier
  # adresse complète de la page, sans #fragment (`adresse` ne rend que le chemin)
  lien: {adresse_page: true}
```

## Enregistrements lus en JSON

Une page livre souvent ses données dans un bloc JSON de son HTML. Les lire évite de rendre la page dans un
navigateur : sur `quotes.toscrape.com/js/` (10 citations par page dans un `var data = […]`), 10 s en HTTP au lieu de
70 s en navigateur. Wisp **n'exécute aucun JavaScript** : il découpe le bloc à crochets et accolades équilibrés (en
respectant les chaînes) puis le décode.

```yaml
enregistrements:
  - collection: citations
    cle: texte
    json: {bloc: "variable:data", elements: "[*]"}
    champs:
      texte: {json: "text"}
      auteur: {json: "author.name"}
      etiquettes: {json: "tags[*]", tous: true}
      note: {json: "rating", format: entier}
      lien: {adresse_page: true}
```

`json` (au niveau de l'enregistrement, à la place de `lignes` et `similaires`) a deux clés :

| Clé | Rôle |
|---|---|
| `bloc` | Où est le JSON : `ld+json` (les `<script type="application/ld+json">`, un tableau racine est aplati : la valeur est la liste de leurs contenus), `next_data` (`<script id="__NEXT_DATA__">`), `etat:NOM` (`window.NOM = {…}`) ou `variable:NOM` (`var`, `let` ou `const NOM = […]`). |
| `elements` | Chemin des éléments du bloc : un enregistrement par valeur désignée (`[*]` : chaque élément d'un tableau ; `props.items[*]`). Sans lui, le bloc entier est l'enregistrement (un par page). |

Un **chemin** est une suite de clés séparées par des points, d'indices `[n]` (à partir de 0) et de `[*]` (tous les
éléments) : `author.name`, `tags[0]`, `tags[*]`, `[*].@graph[*]`. Une clé ne contient ni point, ni crochet, ni espace. Un
chemin qui ne mène à rien, ou à `null`, donne une valeur absente ; un chemin qui mène à un objet ou une liste (au lieu
d'une valeur) donne une valeur absente **et** une alerte. Avec `tous: true`, la liste de toutes les valeurs.

Dans un enregistrement lu en JSON, un champ s'écrit `json:` (un chemin), `adresse` ou `adresse_page` ; `css` et
`colonne` y sont refusés, et `json` est refusé dans un enregistrement lu dans le DOM (le message nomme le champ). `motif`,
`correspondance`, `vide_si`, `decimale`, `lien`, `present` et `tous` s'appliquent comme pour le DOM. Un nombre ou un
booléen JSON reste un nombre ou un booléen quand rien ne le transforme (`format: entier` accepte `7` et `3.0`, refuse
`2.5` avec une alerte) ; avec `motif` ou `correspondance`, il est lu par son texte JSON.

**Littéraux JavaScript.** Un bloc `etat:` ou `variable:` qui n'est pas du JSON strict est accepté s'il se normalise sans
ambiguïté : apostrophes, clés sans guillemets, virgule finale, `\xHH`. Tout ce qui n'est pas un littéral (`undefined`,
`NaN`, un appel de fonction, un opérateur, un commentaire, un gabarit entre accents graves) est **écarté avec un
motif** : alerte de lecture « bloc JSON écarté : … ». Limites de lecture (page hostile) : les 5 000 000 premiers
caractères de la page, 100 niveaux d'imbrication, 20 affectations d'un même nom essayées. Un bloc `JSON.parse('…')` ou
rempli après coup par la page n'est pas lu.

**Contenu attendu et moteur `auto`.** Pour un type de page dont des enregistrements se lisent en JSON, le contenu
attendu est le bloc JSON, avec au moins un élément (en plus de `requis` s'il est donné : l'un des deux suffit). S'il
est là, la page HTTP n'est pas `vide` et `auto` ne monte pas ; s'il manque, est cassé ou vide, le verdict est `vide`
(« contenu attendu absent : bloc JSON ») et `auto` monte au navigateur comme avant, où la page rendue est lue par la
même recette (`var data` reste dans le HTML rendu).

**`_source`.** Chaque enregistrement exporté (JSON Lines et CSV) porte `_source` : `json` s'il a été lu dans un bloc JSON,
`dom` sinon. Ce n'est pas une donnée de l'enregistrement : changer la source ne compte pas comme une modification.

Exemple réel : [`exemples/quotes-toscrape-json.yaml`](../exemples/quotes-toscrape-json.yaml).

## Liens à suivre

```yaml
suivre:
  - {liens: "a.fiche", vers: fiche}
  - liens: "table.resultats a"
    vers: fiche
    garder_si: {contient: "{ville}", contexte: "tr"}
```

`liens` est un sélecteur CSS, `vers` le type de page de la cible. Les liens vers un autre hôte que ceux de `hotes`
sont écartés. `garder_si` ne garde que les liens dont le texte (ou celui de leur `contexte`, ex. leur ligne) contient la
valeur d'une variable de la recette ; une variable vaut `*` pour tout garder. On la règle à la ligne de commande :
`--tranche ville=Lyon`.

## Rythme

`libre` : aucune attente entre les pages. `prudent` : 3 à 30 s entre deux pages (médiane 8 s), au plus 300 pages par
heure, une pause de 2 à 5 minutes toutes les 40 à 80 pages. Le détail :

```yaml
rythme:
  delai_s: [2, 5, 20]                 # minimum, médiane, maximum (tirage log-normal)
  pages_par_heure_max: 400
  pause_longue: {minutes: [2, 5], toutes_les: [40, 80]}
```

`robots.txt` peut imposer son propre `Crawl-delay` ; le plus long des deux gagne. Quand le site répond 429 ou 503 avec
`Retry-After`, Wisp obéit à la valeur (au plus 600 s) et reprend, deux fois au plus.

## Porte d'entrée

```yaml
porte_entree:
  attendre_s: 20        # secondes d'attente sans action, au plus
  repassages_max: 3     # défis revenus en cours de passe qu'on accepte d'attendre aussi (0 : un défi arrête)
  ecart_min_s: 300      # jamais moins de 300 s après le passage précédent
  duree_s: 3600         # facultatif : combien de temps le site laisse passer un visiteur connu
```

Pour un défi qui se valide tout seul (le navigateur attend la fin d'un contrôle JavaScript). Wisp regarde la page sans
rien faire, à la première page puis, si `repassages_max` le permet, quand le laissez-passer expire. C'est distinct de
l'option `resoudre_defis`, qui clique une case.

## Ce que Wisp refuse

Avant toute requête (code de sortie 2) : recette invalide, hôte non local sans `autorisation`, variable inconnue,
type de page inconnu dans `--sans`, `robots.txt` qui interdit ou ne répond pas, une passe qui tourne déjà sur la même
recette (verrou), une passe précédente non finie (`wisp recolte reprendre`).
