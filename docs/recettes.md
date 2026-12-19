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
| `hotes` | Les seuls hôtes demandés comme pages : un hôte exact (`exemple.fr`) ou un joker de sous-domaines (`*.exemple.fr`, voir « Hôtes et jokers »). Un lien vers un autre hôte est écarté et compté, par hôte. | obligatoire |
| `depart` | Liste de départs : `{url, type}` (une adresse de départ, hôte dans `hotes`) ou `{sitemap, type, …}` (toutes les adresses d'un sitemap : voir « Partir d'un sitemap »). | obligatoire |
| `variables` | Variables nommées, avec leur valeur par défaut, utilisables dans `garder_si` (voir plus bas). | aucune |
| `parametres_ignores` | Paramètres d'adresse sans effet sur le contenu (`utm_source`…) : retirés pour reconnaître qu'une page est déjà vue. | aucun |
| `rythme` | `libre`, `prudent`, ou un détail (voir plus bas). | `libre` si tous les hôtes sont locaux, `prudent` sinon |
| `concurrence` | De 1 à 8 : pages lues en parallèle (moteur `http` seulement ; voir « Pages lues en parallèle » plus bas). | `1` |
| `transport` | `nu` ou `empreinte` : comment le cran rapide parle au site (voir « Transport » plus bas). | `empreinte` |
| `cafile` | Le magasin de CA de la vérification TLS du cran rapide et du lecteur de `robots.txt` : un fichier PEM nommé (voir « Sites à certificat TLS incomplet »). | celui du venv (`certifi`) |
| `niveau_par_type` | `true` ou `false` (moteur `auto`) : une montée due à un contenu vide, sans protection vue sur l'hôte, ne vaut que pour le type de page concerné (voir « Niveau par type de page » plus bas). `false` : le cran atteint vaut pour toute la passe. | `true` |
| `flanerie` | `humaine` ou `reduite` : durée de lecture des pages (voir « Flânerie » plus bas). | `humaine` |
| `robots` | `{respecter: true, agent: nom, cache_h: N, proxy: http://hote:port}` : `respecter`, **vrai pour appliquer robots.txt** (pages interdites et `Crawl-delay` strict, comme `--robots` ; faux par défaut : robots.txt est ignoré, décision du 05/12) ; `agent`, le nom sous lequel `robots.txt` est lu ; `cache_h`, combien d'heures un `robots.txt` lu est gardé sur disque (de 1 à 168) ; `proxy`, la sortie réseau de cette lecture (HTTP, sans identifiants ; jamais le proxy d'une identité ni `WISP_PROXY` : refus avant toute requête). Voir « `robots.txt` lu à part » plus bas. | `{agent: wisp, cache_h: 24}`, sortie directe |
| `porte_entree` | Un défi qui se valide seul, attendu sans aucune action (voir plus bas). | aucune |
| `bornes` | `{pages_max: N, par_type: {fiche: N}, profondeur: N}` : plafonds de pages ; `profondeur` = sauts maximum depuis une page de `depart` (0) : une page à cette profondeur est lue mais ses liens ne sont pas suivis (évite de plonger dans un arbre infini). | aucune |
| `renouvellement` | Récolte partagée entre identités (`--identites`) : remplacer une identité bannie ou retirée (usée) par une neuve. `{max: N, prefixe: …, proxys: […], seuil_usure: S}` : voir « Renouveler les identités ». `--renouveler N` et `--seuil-usure S` l'emportent. | aucun renouvellement |
| `conditionnel` | `true` : une page relue à une passe suivante est demandée avec `If-None-Match` (son `ETag`) et `If-Modified-Since` (son `Last-Modified`) ; si le serveur répond `304 Not Modified`, la page est « non modifiée » : rien n'est retéléchargé, ses enregistrements restent, ses liens à suivre sont ceux de sa dernière lecture (gardés dans l'état, jamais le corps de la page). Moteurs `http` et `auto` (cran rapide) ; le moteur `navigateur` n'envoie rien. Une page sans validateur, ou jamais lue, est relue normalement. `false` coupe le mécanisme (ou `--sans-cache` à un lancement). Un 304 n'est jamais une alerte ni une montée de cran. Voir « Pages non modifiées par le serveur ». | `true` |
| `resoudre_defis` | Le moteur clique-t-il la case d'un défi ? Voir le README, « Les défis ». | `true` |
| `intervention_humaine` | Avec `resoudre_defis: false` et une fenêtre visible : pause pour qu'une personne résolve le défi. | `false` |
| `attente_humain_s` | Durée maximale de cette pause, en secondes. | `300` |
| `cerveau` | `true` : les règles de mémoire sont actives (cran de départ conseillé par la mémoire des sites, ralentissement après des limites ou des défis récents ; voir [`docs/memoire.md`](memoire.md)). `--sans-cerveau` l'emporte sur la recette, `--cerveau` l'active sans elle. Sans effet avec `--sans-memoire`. | `false` |
| `pages` | Les types de page (au moins un). | obligatoire |
| `sources` | Plusieurs sources pour les mêmes données (nom, recette, hôte, protection déclarée, coût, champs, plafond ; au moins deux) : `wisp recolte lancer` les joue en une seule commande, avec un seul budget de volume par hôte (voir « Plusieurs sources » plus bas). | aucune (la recette seule) |

Toute clé inconnue est refusée (une faute de frappe ne passe pas en silence).

## Plusieurs sources (`sources:`)

Une recette peut déclarer **plusieurs sources pour les mêmes données** : `sources:` est une liste d'au moins deux
sources (nom unique dans la recette). La recette reste une recette (ses `pages`, son `depart`) : sans `sources:`, rien
ne change et `wisp recolte lancer` la joue seule ; avec `sources:`, la **même commande** joue toutes ses sources, dans
l'ordre de `sources.selectionner` (la moins protégée, puis la moins chère, puis le nom), avec **un seul budget de volume
par hôte** : chaque page demandée y est comptée (`sources.BudgetVolume.enregistrer`), et avant la page suivante
`sources.choisir_source` décide — une source à son seuil (`volume + 1 > plafond × marge`) arrête sa passe (`statut`
« budget »), la source suivante est essayée, jamais d'insistance.

```yaml
recette: 1
nom: multi
hotes: [a.localhost, b.localhost]   # la recette reste valable seule (sans `sources:`)
depart: [{url: 'http://a.localhost:8765/annonces?page=1', type: liste}]
sources:
  - nom: a                # unique dans la recette
    recette: a.yaml       # le fichier YAML de cette source (relatif à cette recette ou absolu)
    hote: a.localhost     # son hôte exact (sans joker) : celui que le budget compte
    protection: ouverte   # DÉCLARÉE : ouverte, legere, moderee, forteresse (ou 0 à 3), jamais devinée
    cout: 1               # relatif, ≥ 0 (1 par défaut)
    champs: [titre, prix] # ce qu'elle couvre (vide = tout)
    plafond: 3            # pages par hôte dans la fenêtre (absent : aucun plafond)
  - nom: b
    recette: b.yaml
    hote: b.localhost
    protection: moderee
    cout: 2
pages:
  ...
```

- `plafond` est un **réglage de l'opérateur**, jamais une valeur mesurée ; la fenêtre (3600 s) et la marge (0,8)
  sont celles de `multisource.PlanSources` ; `cle` du recoupement : `lien` (comme `fusionner_sources.py --cle`).
- `champs` est lu par `sources.selectionner` quand des champs sont demandés ; la commande ne filtre pas par champ :
  chaque source est jugée sur sa complétude (une source qui ne couvre pas tout rend moins de champs, sans invention).
- Chaque source garde ses propres gardes : l'autorisation et le `robots.txt` de **sa** recette sont contrôlés avant sa
  passe. Un `hote` déclaré hors des hôtes de sa recette est refusé sans aucune page (`hôte déclaré … hors des hôtes
  de sa recette`) ; une source dont la recette déclare elle-même `sources:` est refusée (pas de commande dans la
  commande) ; une recette de source introuvable arrête la commande avant toute page.
- Les sources retenues (passe terminée avec des données) sont recoupées (`sources.recouper_entites`) :
  `fusion/fusion.jsonl` et `fusion/divergences.md` dans `--sortie` ; une divergence laisse `null` (jamais une valeur
  inventée) et les valeurs de chaque source sont dites. Une ligne par source est affichée (`a : code 1 (…)`,
  `source(s) retenue(s) : b`). Code de sortie : 0 avec au moins une source retenue, 1 sinon. Une source dont la passe
  s'arrête sur son seuil n'est pas retenue (données partielles) : la suivante est essayée.
- Le budget se garde d'une commande à l'autre avec `--budget FICHIER.json` (`wisp recolte lancer <recette>
  --budget budget.json`) : relu au début de la commande (les mesures encore dans la fenêtre, à l'horloge murale ;
  absent : un budget neuf) et écrit à la fin (écriture atomique, même si aucune source ne rend de données ou sur un
  échec de lecture) ; les plafonds, la fenêtre et la marge restent ceux de la recette d'aujourd'hui. Un fichier
  illisible est refusé avant toute page (code 2), jamais remplacé ; `--budget` sans `sources:` (ou avec
  `--identites`) est refusé avant toute page. Sans l'option, le budget reste en mémoire pour la commande.
  `scripts/recolter_sources.py --budget` garde le sien dans un fichier, par source (plan YAML). Le même fichier se
  lit aussi comme un plan de sources par `wisp.multisource.charger` (plan de `scripts/recolter_sources.py`).
- Le **bilan de qualité de la commande** est écrit dans `<sortie>/resume.json` (à côté des dossiers par source
  `a/`, `b/` et `fusion/`) : `sources` est une ligne par source, dans l'ordre de `selectionner` — `nom`,
  `hote` (l'hôte déclaré de la source), `code` (le code de sortie de sa passe), `retenue` (vrai/faux), `raison`
  (celle de `multisource.decrire` : `réussi`, `à son seuil, laissée (N pages)`, `page de défi (cloudflare)`,
  `aucune donnée`…), `pages` demandées, `enregistrements` et `qualite` relus dans le `resume.json` de la dernière
  passe de la source (le verdict et les chiffres ; `null` s'il n'y en a pas : source laissée à son seuil dès le
  début ou refusée avant le site — aucune valeur inventée, aucune ligne recopiée à la main) ; `fusion` donne
  `{entites, divergences}` (entités recoupées, champs en divergence) ou `null` s'il n'y a rien à recouper. Le
  bilan est écrit aussi sans source retenue (code 1) ou sans source qui couvre les champs (`sources: []`, `fusion:
  null`) ; sans `sources:`, rien ne change (aucun `resume.json` à la sortie) et le `resume.json` de chaque passe
  par source reste tel quel.
  Tests : `tests/test_recettes_sources.py`, `tests/test_budget_parcours.py`, `tests/test_multisource_recolte.py`,
  `tests/test_budget_recette.py`. Rapports : `docs/essais/sources-recette-2026-12-19.md`,
  `docs/essais/budget-recette-2026-12-19.md`.

## Un type de page

Chaque entrée de `pages` porte le nom du type (minuscules, chiffres, `_`) et :

| Clé | Rôle |
|---|---|
| `url` | Motif (expression régulière) appliqué au **chemin et aux paramètres** de l'adresse, sans l'hôte. Une page dont l'adresse n'y correspond pas est une alerte `hors_motif`. Les quantificateurs imbriqués évidents (`(a+)+`) sont refusés. |
| `reponse` | `html` (défaut) ou `json` : le corps de la réponse est du JSON (une API), pas une page. Voir « Réponses JSON d'une API ». |
| `requis` | Sélecteur CSS qui doit se trouver dans une vraie page de ce type. Absent : page « anormale ». Il sert aussi au détecteur de blocage du moteur `auto` : une page sans lui peut être une coquille vide. Pour un type dont les enregistrements se lisent en JSON, le bloc JSON vaut contenu attendu (voir « Enregistrements lus en JSON ») : n'y mettre `requis` que si ce sélecteur est vraiment dans la page reçue, car une page sans lui est « anormale ». |
| `enregistrements` | Les enregistrements à lire dans la page (voir plus bas). |
| `suivre` | Les liens à suivre (voir plus bas). |
| `entetes` | En-têtes envoyés avec chaque lecture de ce type, fixes ou relevés sur la page de départ (voir « En-têtes de recette »). |
| `statuts_de_fin` | Statuts (403, 404, 410) qui ferment une suite sans alerte (voir « En-têtes de recette »). |
| `chargement` | Défilement infini ou bouton « voir plus » d'une page rendue : le navigateur défile ou clique jusqu'à ce qu'aucun élément nouveau n'arrive. Voir « Défilement infini et bouton « voir plus » ». |
| `revisiter` | `toujours`, `jamais` ou `7j` : quand relire une page déjà lue pendant une passe suivante. Par défaut `toujours` si le type a des `suivre` (une liste change), `jamais` sinon. |
| `attendre` | Sélecteur CSS que la page rendue doit porter avant de la lire (`moteur: navigateur`) : Wisp l'attend au plus 8 s (`navigateur.ATTENTE_ELEMENT_S`), puis lit la page — s'il n'apparaît pas, la page est lue quand même et `resume.json` (clé `attentes`, `present: false`) le dit. Un sélecteur déjà là n'attend pas et n'écrit rien. La fabrique M7 l'écrit quand la page servie en HTTP ne porte pas les éléments que la page rendue porte et que l'essai le prouve. Voir « Attendre un élément (`attendre`) ». | |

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
- **`similaires` : le sélecteur donne un exemple, la ressemblance fait le reste** (classe, id, texte, profondeur, seuil
  0,5) : les sœurs de même forme sont prises même quand leur classe diffère un peu. **Mais les attributs du sélecteur
  sont une condition stricte** : `similaires: 'div.NoC3Da_new-item-box__container[data-testid^="product-item-id-"]'` ne
  retient que les éléments dont `data-testid` commence par `product-item-id-` — une autre section de la page qui porte
  la même classe (le carrousel « closet » de Vinted, `data-testid="item-873…"`, mesuré le 16/12/2026 : 45–46 cartes de
  plus en `navigateur`) est écartée. La fabrique ajoute ce préfixe quand les blocs portent un `data-testid` numéroté
  (`product-item-id-11233772252` → `[data-testid^="product-item-id-"]`) et le garde dans `suivre: liens`
  (`div.… [data-testid^="product-item-id-"] a`). Rapport : `docs/essais/carrousel-closet-2026-12-16.md`.
- **Les jetons de classe hachés** (`bway-epUWUS` de Viagogo, `sc-…` de styled-components) ne sont pas écrits
  dans `similaires` quand la partie parlante (`performerEventGridListItem__listItem`) désigne exactement les mêmes
  blocs dans la page ; sinon ils restent (page d'accueil de Viagogo, 18/12/2026 : `div.group` y désignerait
  50 blocs au lieu de 40). La signature de `blocs_comme` suit la même règle. Rapport :
  `docs/essais/viagogo-hachage-2026-12-18.md`.
- `cle` doit nommer des champs qui existent et qui ne sont pas des listes (`tous`). Deux lectures de la même clé
  mettent l'enregistrement à jour, elles n'en créent pas deux. **La clé peut être un champ lu par `css` + `attribut`** :
  `identifiant: {css: 'a.ensemble_listingCard__root', attribut: data-listing-id}`, puis `cle: [identifiant]` :
  deux billets de même section et de même prix (`titre`, `prix`) restent deux lignes (`doublons` 0, Viagogo 18/12/2026,
  `docs/essais/viagogo-cle-2026-12-18.md`). Un champ de la clé vide laisse l'enregistrement de côté, avec une alerte
  qui nomme le champ.
- **Tous les champs d'une recette sont obligatoires** pour le contrôle de qualité (`qualite.specs_de_recette`) : un champ
  vide sur plus de 10 % des lignes bloque (seuil `obligatoire_vide.bloque_au_dessus`, 3 % à 10 % : alerte). Un champ que
  la page ne porte pas reste vide et le contrôle le dit : il n'est jamais deviné.
- `fusion: true` (liste puis fiches) : la lecture **complète** l'enregistrement de même clé au lieu de le remplacer ; une
  valeur vide n'efface jamais une valeur déjà lue. Deux types de page (la liste et la fiche) l'écrivent avec la même
  `cle` (le lien de la fiche : `{css: "h3 a", attribut: href, lien: true}` dans la liste, `{adresse_page: true}` dans la
  fiche) et chacun y met les champs qu'il lit le mieux. Sans `fusion`, le dernier lu remplace, comme avant.
- **Recette à deux niveaux (liste puis fiche) : une ligne n'est écrite que si ses deux niveaux sont lus.** Une collection
  que deux types de page écrivent avec `fusion` est « à deux niveaux ». Quand une borne tombe avant la fiche d'une ligne
  (`--pages-max`, `--essai`, coupure), la ligne reste **en attente** dans l'état (elle n'est ni écrite, ni jugée, ni comptée
  comme défaut) et `wisp recolte reprendre <nom>` lit sa fiche. Le rapport (`rapport.md`, `resume.json` clé `en_attente`,
  écran) dit « N fiches restent à lire ». Une ligne dont la fiche a été essayée et a échoué (interdite, introuvable) n'attend
  plus rien : elle est écrite telle quelle, et le contrôle de qualité compte son vide. Le parcours lit les fiches d'une liste
  avant la liste suivante. `--essai` lit une page de plus pour montrer ses 5 lignes complètes. Le contrôle de qualité juge
  chaque champ **à l'endroit où la recette le prend** (liste ou fiche), pas seulement ceux du dernier type.
- **Prix en centimes.** Quand l'objet JSON qui porte le prix porte aussi le même prix en centimes (`price_cents`,
  `priceInCents`, `amount_minor`) et que les deux redisent la même valeur à l'unité près, la recette lit ce champ avec
  `diviseur: 100` : le prix exact (286,46) et non l'arrondi (`price: [287]`). Deux champs en centimes possibles : aucun n'est
  pris.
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
| `format` | `texte` (défaut), `entier` (`« 401 500 € »` → `401500`), `nombre` (convention française par défaut : virgule décimale), `duree_ms` (`9:58.7` → `598700`). Un symbole monétaire ou un code de 3 majuscules avant le nombre (`£51.77`, `EUR 12`) et une unité après (`12 €`) sont ignorés ; tout autre texte devant (`Page 3`, `x12`) donne une valeur vide et une alerte. Le signe moins typographique (`−12`, `–12`) vaut `-12`. Au-delà de 30 chiffres, le champ est vide, avec une alerte. Une valeur illisible donne une valeur vide et une alerte, jamais une valeur devinée. |
| `decimale` | Avec `format: entier` ou `nombre` : `virgule` (défaut : `1 234,5` et `1.234,5` → `1234.5`, `1.234` → `1234`) ou `point` (le point est la virgule décimale, la virgule sépare les milliers : `1,234.56` → `1234.56`, `£51.77` → `51.77`). Refusé sans format numérique. |
| `montant` | Avec `format: entier` ou `nombre` : `seul` (défaut) ou `premier`. Par défaut, un texte qui colle plusieurs montants (`259,00 € 309,00 € -16%` : prix remisé, ancien prix, remise) donne une valeur vide **et** une alerte : Wisp ne choisit jamais un des montants en silence. `premier` est un choix **explicite** de la recette : si le texte entier n'est pas lisible, le premier montant est lu (`259,00 € 309,00 € -16%` → `259.0`). Il faut une unité ou un symbole après ce premier montant (`€`, `£`, `km`…) ; sans cela, ou si le texte commence par un pourcentage, le champ reste vide avec une alerte. À utiliser quand on a vérifié que le site écrit le prix à payer en premier ; sinon, viser l'élément du prix avec un `css` plus précis. `motif` (groupe 1) reste possible pour un cas particulier. Refusé sans format numérique. |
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

**Blocs répétés et moteur `auto`.** Pour un type de page dont toutes les règles d'enregistrements se lisent dans des
blocs (`similaires` ou `lignes`), `auto` regarde aussi les blocs : une page jugée `ok` (le `requis` est là) qui n'en
porte aucun est un `vide` (« blocs attendus absents »), et le cran monte. C'est le cas d'une page dont le conteneur est
dans le HTML mais dont les cartes sont écrites par JavaScript : sans ce contrôle, elle serait lue à 0 enregistrement,
sans alerte. Une liste vide pour de bon (dernière page, recherche sans résultat) ne fait monter qu'**une fois** par type :
dès qu'un bloc a été vu pour ce type dans la passe, ou qu'un cran de plus n'en montre pas non plus, le contrôle se tait.
Rien à régler ; les types lus en JSON ou à une règle sans bloc ne sont pas concernés.

**Niveau par type de page (`niveau_par_type`).** Sur un site où seule la liste a besoin de JavaScript, le moteur `auto`
montait au navigateur à la première liste puis lisait toutes les fiches au navigateur aussi : le cran atteint valait pour
toute la passe. Désormais, une montée du cran HTTP au navigateur causée par un `vide` (coquille, blocs absents) ne vaut
que pour le type de page concerné ; les autres types restent lus en HTTP. Mesuré sur le faux site (1 liste JavaScript +
20 fiches) : 1 lecture navigateur au lieu de 21, dans les deux ordres de lecture.
Règle de sécurité : mélanger HTTP et Chrome sur un hôte protégé le fait reconnaître. Dès qu'une protection est vue sur
l'hôte dans la passe (défi, refus, limite 429/503, fournisseur reconnu), le niveau par type s'arrête et tous les types
montent au plus haut cran déjà atteint, comme avant. Toute autre montée (vers le cran à identité) vaut pour toute la
passe. Un site qui masquerait un blocage par une page vide est lu une fois de plus en HTTP par type avant de monter.
`niveau_par_type: false` rend le comportement d'avant.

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
| `bloc` | Où est le JSON : `ld+json` (les `<script type="application/ld+json">`, un tableau racine est aplati : la valeur est la liste de leurs contenus), `next_data` (`<script id="__NEXT_DATA__">`), `etat:NOM` (`window.NOM = {…}`), `variable:NOM` (`var`, `let` ou `const NOM = […]`) ou `reponse` (le corps tout entier de la réponse : réservé au type `reponse: json`, voir plus bas). |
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
caractères de la page, 100 niveaux d'imbrication, 20 affectations d'un même nom essayées, et un **budget de caractères
commun** à tous les découpages d'une même page (autant que la page en compte : 200 `var aN = [` jamais fermés ne font
pas balayer 200 fois la page ; le motif « budget de lecture épuisé » le dit). Un bloc `JSON.parse('…')` ou rempli après
coup par la page n'est pas lu.

**Contenu attendu et moteur `auto`.** Pour un type de page dont des enregistrements se lisent en JSON, le contenu
attendu est le bloc JSON, avec au moins un élément (en plus de `requis` s'il est donné : l'un des deux suffit). S'il
est là, la page HTTP n'est pas `vide` et `auto` ne monte pas ; s'il manque, est cassé ou vide, le verdict est `vide`
(« contenu attendu absent : bloc JSON ») et `auto` monte au navigateur comme avant, où la page rendue est lue par la
même recette (`var data` reste dans le HTML rendu).

**`_source`.** Chaque enregistrement exporté (JSON Lines et CSV) porte `_source` : `json` s'il a été lu dans un bloc JSON,
`dom` sinon. Ce n'est pas une donnée de l'enregistrement : changer la source ne compte pas comme une modification.

**`_vide_dans_la_source`.** Quand un champ est lu par un chemin JSON (API, bloc embarqué, données structurées) et que la
**clé existe avec une valeur vide** (`""`, `null`, liste vide) dans l'élément, la ligne porte `_vide_dans_la_source:
["titre"]` : c'est la source qui ne donne rien, pas Wisp qui n'a rien lu. Le champ reste vide (rien n'est jamais rempli).
Une **clé absente** n'est pas un vide de la source (le chemin peut être faux) : le champ reste « non lu », sans marque.
Le rapport de qualité compte ces vides à part (« titre 96,0 % : 4 vides dans la source ») ; l'essai du plan fait de même
(`titre 96% (4 vides dans la source)`). Une fiche qui remplit le champ efface la marque de la ligne de la liste.

Exemple réel : [`exemples/quotes-toscrape-json.yaml`](../exemples/quotes-toscrape-json.yaml).

## Réponses JSON d'une API

Une page remplit souvent ses données par un appel `fetch` ou XHR dont la réponse est du JSON. `wisp profiler <url>
--navigateur [--cliquer <sélecteur>]` trouve l'adresse de l'appel (voir le README) ; la recette lit alors cette adresse
directement, sans navigateur et sans page HTML :

```yaml
depart: [{url: 'https://exemple.test/api/citations?page=1', type: api}]
pages:
  api:
    url: '^/api/citations'
    reponse: json
    enregistrements:
      - collection: citations
        cle: id
        json: {bloc: "reponse", elements: "results[*]"}
        champs:
          id: {json: "id", format: entier}
          texte: {json: "texte"}
    suivre:
      - {json: "next", vers: api}
```

- **`reponse: json`** : le corps de la réponse est décodé comme JSON (jamais comme HTML). Ses enregistrements se lisent
  par `json: {bloc: "reponse", elements: "…"}` (`elements: "[*]"` pour un tableau à la racine, `results[*]` pour une clé),
  avec les mêmes champs `{json: "chemin"}` et les mêmes règles de nombres que pour un bloc de page.
- **Contenu attendu** : un JSON valide qui donne au moins un élément (au chemin `elements` de chaque enregistrement, ou un
  JSON lisible si le type ne fait que suivre des liens). Sinon le verdict est `vide` (« JSON attendu absent, illisible ou
  sans élément ») et la page est « anormale » : rien n'est lu. Le moteur `auto` **ne monte pas** au navigateur sur ce
  `vide` (un navigateur ne rend pas plus de JSON) ; il monte toujours sur un refus ou un défi. Avec le moteur
  `navigateur` (ou `auto` après une montée), une réponse dont le `Content-Type` est du JSON est lue par son **corps
  brut**, pas par le HTML que Chrome fabrique autour (`<pre>`, texte échappé). Un lien JSON est lu au plus 10 000 fois
  par page (les suivants sont ignorés, avec une alerte). Un corps vide, coupé, de HTML, avec `NaN`, ou de plus de 20 000 000 caractères
  est `vide`.
- **`requis` et `attendre` sont refusés** pour ce type : ils décrivent un élément d'une page HTML. Un type sans `reponse`
  refuse le bloc `reponse`, et un type `reponse: json` refuse tout autre bloc, tout champ `css` ou `colonne`, tout
  enregistrement sans `json`, et `suivre` par `liens`.
- **Liens à suivre** : `suivre: [{json: "chemin", vers: type}]` lit une ou plusieurs adresses dans la réponse
  (`next`, `pages[*]`). Une valeur relative se résout contre l'adresse de la page ; le fragment est retiré ; seuls `http`
  et `https` sont suivis ; une adresse d'un autre hôte que `hotes` est écartée et comptée (`hors_site`), comme un lien
  HTML. Une valeur absente, `null` ou vide est la fin de la liste ; une valeur qui n'est pas un texte donne une alerte.
  `garder_si` ne se combine pas avec `json`. Une règle `suivre` a `liens` (page HTML) **ou** `json`, jamais les deux.
- Le moteur `http` suffit (les moteurs `navigateur` et `auto` ne conviennent qu'aux pages ; voir le README).
- **API en POST** : `post: {corps: {…}}` sur un type `reponse: json` envoie une requête POST avec `Content-Type:
  application/json` et ce corps, **écrit dans la recette** (jamais deviné : sans `post`, la lecture reste un GET).
  **Sans corps** (`post: {}`) : la requête part en POST **sans aucun corps** (aucun `corps`, aucun `Content-Type`) —
  mesuré sur Viagogo le 18/12 : un POST sans corps rend le JSON, l'objet vide `{}` envoyé en JSON rend la page HTML.
  Les **en-têtes de recette** (`entetes` du type de page) partent aussi avec ce POST, avec ou sans corps : fixes ou
  relevés sur la page de départ à chaque passe (voir « En-têtes de recette ») — mesuré le 18/12 : `lire(...,
  entetes=...)` n'en envoyait aucun pour un POST.
  Pour une recherche GraphQL ou Elasticsearch :

  ```yaml
  pages:
    recherche:
      url: '^/api/recherche$'
      reponse: json
      post: {corps: {query: "appartement", taille: 50}}
      enregistrements:
        - {collection: annonces, cle: id, json: {bloc: reponse, elements: "hits[*]"}, champs: {id: {json: id}}}
  ```

  **Pagination par le corps** (curseur GraphQL, numéro de page, décalage) : `post.variable` dit quelle valeur du corps
  porte la page, et une règle `suivre: suite` de même `parametre` dit d'où vient la valeur suivante (voir « Pagination
  d'une API »). Le `parametre` est virtuel : il n'existe que dans l'adresse suivie par Wisp, jamais envoyé au site.

  ```yaml
  pages:
    avis:
      url: '^/api/graphql(?:\?.*)?$'
      reponse: json
      post:
        corps: {query: "query ($first: Int, $after: String) { … }", variables: {first: 20, after: ""}}
        variable: {chemin: variables.after, parametre: _suite}
      suivre:
        - suite: {parametre: _suite, jeton: data.reviews.pageInfo.endCursor, tant_que: data.reviews.pageInfo.hasNextPage}
          vers: avis
      enregistrements:
        - {collection: avis, cle: rid, json: {bloc: reponse, elements: "data.reviews.edges[*].node"}, champs: {…}}
  ```

  La première page envoie le corps tel qu'écrit ; les suivantes, une copie où `chemin` vaut la valeur lue (un nombre
  reste un nombre). `wisp "<demande>" <adresse>` écrit cette forme tout seul quand le corps relevé porte `after`,
  `cursor`, `page` ou `offset`, que la réponse donne la suite, et que la page suivante apporte des éléments neufs.
  Les connexions GraphQL (`edges[*].node`) sont reconnues. Un POST **sans corps** (le navigateur n'a vu ni texte ni
  octets envoyés : Viagogo, 18/12) s'écrit `post: {}` : aucun corps n'est envoyé, jamais l'objet vide `{}` (mesuré :
  `post: {corps: {}}` envoie `{}` en JSON et le site rend la page HTML).

  Limites : sans `post.variable`, une requête par adresse de départ ; avec lui, une seule variable de page, un seul
  corps relevé (pas de requêtes enchaînées dont le corps dépend de la réponse autrement que par cette valeur), et les
  pages se lisent l'une après l'autre (la lecture en avance de `concurrence` ne rejoue pas les POST) ; moteur `http`
  ou `auto` (jamais `navigateur`, refusé à la lecture de la recette) ; avec `auto`,
  le POST reste au cran HTTP et ne monte pas (un navigateur ne rejoue pas un POST) ; une redirection d'un POST n'est
  pas suivie ; corps de 20 000 caractères au plus ; `robots.txt`, périmètre et rythme s'appliquent comme à toute page.

### Pagination d'une API (`suite`)

Une API livre sa liste par lots. Une règle `suivre` peut dire comment elle donne la suite, avec `suite` (à la place de
`liens` et de `json`, un seul des trois) : la page suivante est l'**adresse de la page lue dont un paramètre change**.

```yaml
suivre:
  - {suite: {parametre: page, tant_que: has_next}, vers: api}                       # numéro de page et drapeau de fin
  - {suite: {parametre: page, dernier: meta.total_pages}, vers: api}                 # jusqu'au numéro de la dernière page
  - {suite: {parametre: offset, premier: 0, pas: 20, total: total}, vers: api}       # décalage, par lots de 20
  - {suite: {parametre: pageToken, jeton: nextPageToken}, vers: api}                 # curseur donné par le corps
  - {suite: {parametre: filters, dans: from, premier: 0, pas: 24, total: total}, vers: api}  # décalage dans un JSON
```

| Clé de `suite` | Rôle |
|---|---|
| `parametre` | Le paramètre de l'adresse qui change (`page`, `offset`, `cursor`…). S'il n'y est pas, il est ajouté. Les autres paramètres sont gardés. |
| `premier` | Sa valeur quand l'adresse ne le porte pas (1 par défaut ; 0 pour un décalage). |
| `pas` | De combien il avance (1 pour un numéro de page ; la taille du lot pour un décalage). |
| `tant_que` | Chemin d'un drapeau (`has_next`, `meta.hasMore`) : la suite continue tant qu'il est vrai (absent, nul, faux ou 0 : fin). |
| `dernier` | Chemin du numéro de la dernière page : la suite s'arrête au-delà. |
| `total` | Chemin du nombre total d'éléments : la suite s'arrête quand le décalage l'atteint. |
| `jeton` | Chemin d'un curseur dans le corps : sa valeur devient celle du paramètre ; absent, nul ou vide, c'est la fin. Ne va pas avec `pas`, `dernier` ni `total`. |
| `dans` | Le nombre n'est pas le paramètre mais une clé de l'objet JSON que le paramètre porte (`filters={"size":24,"from":0,"page":1}` : `parametre: filters`, `dans: from`). La clé avance, le reste de l'objet et des autres paramètres est gardé tel quel. Ne va pas avec `jeton`. Un paramètre qui n'est pas un JSON lisible est une alerte et la fin de la suite. |

Un seul signe de fin parmi `tant_que`, `dernier` et `total` ; sans aucun, la suite s'arrête au premier lot vide. Un `next`
qui est déjà une adresse se lit plus simplement avec `json: "next"`.

**Garde-fous, jamais de boucle sans fin.** (1) Une page **sans enregistrement** n'ouvre pas de suite, même si le drapeau
dit encore « oui » (lots vides). (2) Au plus **1 000 pages** par règle (`PAGES_SUITE_MAX` : le paramètre n'avance pas de
plus de 1 000 pas). (3) `--pages-max` et `bornes.pages_max` bornent comme pour toute page. (4) Un enregistrement déjà
lu (même `cle`) n'est jamais compté deux fois : une API qui rend toujours la même page ne gonfle pas le résultat. Le
rythme, `robots.txt` et le périmètre s'appliquent à chaque page d'API, comme à toute page. Un paramètre qui n'est pas un
nombre (pour un numéro ou un décalage) est une alerte et la fin de la suite.

**Limites.** Le paramètre est dans l'adresse (GET) ; une pagination par le corps d'un POST ne s'écrit pas (un type par
page ou une recette par corps). `tant_que`, `dernier`, `total` et `jeton` lisent la réponse JSON de la page courante,
jamais ses en-têtes (`Link:`).

**Sur une page HTML** (lots servis comme des fragments HTML, `hx-get` d'htmx), `suite` n'avance qu'un numéro
(`parametre`, `premier`, `pas`) et s'arrête au premier lot sans enregistrement ; `jeton` est refusé, et `tant_que`,
`dernier` et `total` ne s'écrivent qu'avec `bloc` (voir ci-dessous). Le `statuts_de_fin` du type dit quel refus ferme la
suite (voir plus bas).

**Suite lue dans le JSON embarqué de la page (`bloc`, `lot`).** Une page de recherche Next.js porte ses annonces et la
fin de sa liste dans le même `__NEXT_DATA__` : `suite` y lit `tant_que`, `dernier` ou `total` quand `bloc` désigne ce bloc
(`next_data`, `etat:NOM`…). `lot` (avec `total`) dit combien d'éléments tient une page : la dernière page est `total / lot`
arrondi au-dessus.

```yaml
suivre:
  - {suite: {parametre: page, dernier: props.pageProps.searchData.max_pages, bloc: next_data}, vers: liste}
  - {suite: {parametre: page, total: props.pageProps.searchData.total, lot: 35, bloc: next_data}, vers: liste}
```

La commande l'écrit seule quand la page n'a pas de lien « page suivante » : `pagination.reconnaitre(…, bloc=…)` reconnaît
`max_pages`, `total` ou un drapeau dans le bloc, et la fabrique **lit la page suivante** (son bloc doit porter d'autres
éléments) avant d'écrire la règle. Sans signe de fin dans le bloc, rien n'est deviné : une seule page est lue, et
l'avertissement le dit.

### En-têtes de recette (`entetes`) et fin de suite (`statuts_de_fin`)

Certains sites ne servent un lot que si la requête porte les en-têtes que leur page envoie elle-même (un `referer`, un
jeton posé dans la page). Un type de page les écrit (moteurs `http` et `auto`, cran rapide ; un navigateur lit comme
toujours) :

```yaml
pages:
  lot:
    url: '^/api/testimonials'
    entetes:
      referer: https://web-scraping.dev/testimonials          # fixe : aucune information de compte
      x-secret-token: {script: appData, cle: x-secret-token}   # relevé sur la page de départ à chaque passe
    statuts_de_fin: [403, 404]                                 # le site refuse la page qui n'existe pas : fin de suite
```

| Valeur d'un en-tête | Rôle |
|---|---|
| un texte | Valeur fixe (`referer`, `accept-language`…). Une ligne, 2 000 caractères au plus. |
| `{script: id, cle: chemin}` | Valeur d'une clé du JSON du `<script id="…">` de la page de départ. |
| `{selecteur: css, attribut: nom}` | Attribut du premier élément qui correspond (`meta[name=csrf]` → `content`). |
| `{cookie: nom}` | Cookie posé par la page de départ. Un cookie de session ou de compte (`sessionid`, `auth_token`…) est refusé. |
| `{motif: regex}` | Groupe 1 d'une expression régulière sur le HTML de la page de départ. |

`page: type` (dans un relevé) choisit le départ où relever (sinon le premier départ de la recette) ; `adresse: https://…`
donne directement la page de relevé quand ce n'est pas un départ (l'API est le départ, la page qui l'appelle porte le jeton). Les relevés sont faits
**une fois par passe**, avant la première page du type, avec `robots.txt` et le rythme comme pour toute page : un jeton
qui change d'une visite à l'autre n'est donc jamais écrit dans la recette. Source introuvable : la passe s'arrête avant
toute page lue, avec le nom de l'en-tête et sa source.

**Jamais d'identification d'un compte en clair.** `authorization`, `proxy-authorization`, `cookie`, `set-cookie` sont
refusés, et toute valeur **fixe** d'un en-tête dont le nom dit un jeton, une clé, un secret ou une session
(`x-api-key`, `x-session-token`…) aussi : ces valeurs se relèvent sur la page, elles ne s'écrivent pas.

`statuts_de_fin` (parmi 403, 404, 410) : un de ces statuts sur ce type veut dire « plus de page » ; la page est faite
(décision `fin`), sans alerte de la sentinelle, sans montée de transport ni de cran, et sans réduire la largeur de
lecture. Un refus **explicite** (401, 451, 403 qui dit « banni ») reste une alerte. À n'écrire que pour une suite dont on
a vu le site refuser la page d'après : un vrai blocage au milieu de la suite arrêterait la récolte plus tôt, sans alerte
(le rapport compte les pages « fins » dans `pages.fins`, et ce n'est pas un échec de lecture). Un 404 d'une page que la
recette **n'a pas** déclaré comme fin est un échec de lecture : compté, tracé dans `echecs.jsonl` (voir la fin de ce
document).

**Écrite par la commande.** Quand une page charge ses lots par htmx (`hx-get` + `hx-trigger`, `hx-headers`), le profil
relève l'appel, lit le lot **sans** en-tête puis avec ceux de la page (et le `referer` de la page), retire un à un ceux
dont le lot se passe, retrouve l'origine de chaque valeur gardée dans la page de départ (script JSON, sinon motif) et
écrit le type `lot` avec ces en-têtes ; une valeur qui ne se retrouve pas dans la page n'est jamais rejouée : la méthode
n'est pas fabriquée.

**Appels `fetch` et XHR.** Avec `--navigateur`, Chrome relève aussi les en-têtes de **requête** que le script de la page
ajoute à ses appels de données (pas ceux que le navigateur pose seul : `user-agent`, `accept`, `sec-*`, `referer`,
`origin`…, ni `authorization` ni `cookie`). Si l'API (méthodes 1 et 2, et le POST M3 : voir plus bas) est refusée telle
quelle, la commande fait comme pour htmx : essai avec tous ces en-têtes (et le `referer` de la page), retrait de ceux dont
l'API se passe, origine de chaque valeur gardée dans la page de départ. La recette écrit alors, sur le type de l'API,
`entetes` avec des relevés qui portent `adresse` (la page où lire le jeton, lue pour son jeton et non récoltée) :

```yaml
pages:
  api:
    entetes:
      x-api-token: *** https://exemple.fr/produits, script: appData, cle: csrf}
```

Le jeton n'est écrit ni dans la recette, ni dans le rapport, ni dans la sortie `--json` (les valeurs relevées sont
masquées). Un jeton calculé dans le script (introuvable dans la page servie) n'est pas rejoué : la méthode n'est pas
fabriquée.

**Le POST (M3) et ses en-têtes.** Quand le script de la page appelle une API en POST avec des en-têtes (`entetes_requete`
du profil) et que le POST seul ne rend pas le JSON (l'essai le dit), la commande essaie le POST avec ces en-têtes
(`post_entetes`), et la fabrique les prouve comme pour htmx : essai avec tous et le `referer` de la page, retrait de ceux
dont l'API se passe, origine de chaque valeur dans la page de départ. La recette écrite porte alors `entetes` à côté de
`post` (le corps relevé reste tel quel, jamais inventé) ; la récolte relève chaque jeton sur la page de départ et l'envoie
avec chaque POST (mesuré le 18/12 : Viagogo n'acceptait le POST qu'avec les en-têtes du script). Un en-tête dont la valeur ne
se retrouve pas dans la page n'est jamais écrit : la méthode n'est pas fabriquée, et la raison est dite. Un type de page
écrit **à la main** avec `post` et `entetes` envoie ses en-têtes avec chaque POST, avec ou sans corps.
**Réparation (`--reparer`, étape 6).** L'échantillon relu avant la récolte rejoue lui aussi le POST : le POST seul
d'abord ; s'il ne rend pas le JSON (`reponse: json`), les en-têtes de recette sont relus sur leur page de départ
(`adresse`, sinon le premier départ du type `page`, sinon le premier départ) et le POST est rejoué avec eux, même corps.
Un jeton introuvable dans la page arrête la réparation et le dit (nom, source, jamais la valeur) ; un accès sans
`post_entetes` ne rejoue aucun en-tête, il n'en invente pas.

**Pages gardées et rejeu (`--garder-pages`, `--rejouer-pages`).** Une page gardée porte l'empreinte de son corps de
POST (`corps_requete`) et celle des en-têtes de recette envoyés (`entetes_requete`, noms en minuscules et triés comme
la clé de la mémoire des pages ; jamais leurs valeurs) : deux lectures du même POST avec des en-têtes différents
(mesuré sur Viagogo le 18/12 : `accept-language: fr-FR` rend `23/02/2027`, le défaut `02/23/2027`) ne se confondent
pas. Le rejeu rend la page gardée de SA demande (mêmes méthode, corps de POST et en-têtes) ; il refuse (`PageAbsente`)
celle qui n'a pas été gardée ainsi, et une page gardée sans en-tête ne se rend jamais pour un type qui en envoie.

**Écrite par la commande.** `wisp "<demande>" <adresse>` reconnaît ces formes (`pagination.py`) : une adresse suivante dans
le corps (`next`, `links.next`, `_links.next.href`), un curseur (`nextPageToken`, `nextCursor`, `endCursor`), un décalage
(`offset`, `skip`, `start`, avec `limit`, `rows`, `size`), un numéro de page (`page`, `p`, `pg`…) et le signe de fin
(`has_next`, `hasMore`, `total_pages`, `total`…). La règle n'est écrite qu'après avoir lu la page suivante et constaté
qu'elle apporte des éléments neufs ; sinon la commande le dit et lit une seule page.

Exemple réel : [`exemples/oscars-scrapethissite.yaml`](../exemples/oscars-scrapethissite.yaml) (six adresses de départ,
une par année, pas de pagination).

## Partir d'un sitemap

Un sitemap donne d'un coup toutes les adresses d'un site, avec leur date de modification (`lastmod`) : on évite de parcourir
les listes page après page, et une passe suivante ne relit que ce qui a changé.

```yaml
depart:
  - sitemap: "https://exemple.test/sitemap.xml"   # un sitemap, ou un index de sitemaps ; compressé (.gz) ou non
    type: fiche                                    # le type de page de chaque adresse gardée
    filtre: '^/produit/\d+$'                       # facultatif : chemin et paramètres, comme `url` d'un type de page
    depuis_lastmod: true                           # facultatif : ne relire que ce dont le lastmod a changé
```

| Clé | Rôle |
|---|---|
| `sitemap` | Adresse d'un sitemap (hôte dans `hotes`), ou `robots` : les lignes `Sitemap:` du `robots.txt` du site (au plus 10, même hôte). |
| `site` | Avec `sitemap: robots` seulement (et obligatoire alors) : l'origine du site, `https://exemple.test`. |
| `type` | Le type de page donné à chaque adresse gardée. |
| `filtre` | Motif (expression régulière) sur le chemin et les paramètres, mêmes règles que `url` d'un type de page, sans groupe. Une adresse qui n'y correspond pas est écartée et comptée. Sans `filtre`, toutes les adresses sont gardées. |
| `depuis_lastmod` | `true` : à une passe suivante, une adresse dont le `lastmod` n'a pas changé depuis sa dernière lecture réussie n'est pas relue (comptée « inchangée »), même si `revisiter` la dirait due ; une adresse dont le `lastmod` a changé est relue, même si `revisiter` est `jamais`. Une adresse sans `lastmod` suit la règle `revisiter` habituelle. Par défaut `false`. |
| `fichiers_max` | Plafond de fichiers de sitemap lus pour ce départ (index compris). Par défaut 50, de 1 à 1000. |

### Pages non modifiées par le serveur (`conditionnel`)

À la 2ᵉ passe, une page que `revisiter` rend due porte `If-None-Match` et `If-Modified-Since` quand la lecture
précédente a reçu un `ETag` ou un `Last-Modified`. Réponse `304` : la page est notée lue avec succès (statut 304, décision
`ok`), sans corps. Ses **liens** viennent de la table `liens_pages` de l'état (les liens trouvés à la dernière lecture,
remplacés à chaque lecture complète), filtrés comme à la lecture (hôtes de la recette, `--sans`) : une liste en 304 met
donc ses fiches en file. Ses **enregistrements** ne bougent pas. Sans validateur reçu, la page est relue en entier (rien
n'est gardé qu'on ne puisse rejouer). Le sitemap `depuis_lastmod` qui dit « changé » l'emporte : la page est relue sans
condition. `resume.json` (`incrementale.pages_non_modifiees`, `incrementale.octets_evites`) et `wisp recolte etat`
comptent les 304 et estiment les octets évités (taille de la dernière lecture). Un validateur trop long (> 512
caractères) ou porteur d'un caractère de contrôle est ignoré.

Un départ est `url` **ou** `sitemap`, jamais les deux ; `filtre`, `depuis_lastmod`, `site` et `fichiers_max` n'existent qu'avec
`sitemap`. Les départs `url` sont mis en file d'abord, puis les sitemaps lus dans l'ordre de la recette.

**Lecture sans analyseur XML.** Le fichier vient du site visé : il est lu comme un texte hostile. Wisp cherche, en un seul
passage, les `<url>` (ou `<sitemap>` d'un index) puis leur `<loc>` et leur `<lastmod>`. Il décode les cinq entités de base
(`&amp; &lt; &gt; &quot; &apos;`, en un seul passage : `&amp;lt;` donne `&lt;`) et le bloc `<![CDATA[…]]>` ; il n'interprète jamais
un `DOCTYPE`, une entité déclarée ni un commentaire. Un fichier est reconnu compressé à son en-tête gzip, pas à son nom ; un
`Content-Encoding` est déjà levé par le client.

**Bornes** (sitemaps.org, plus celles d'un fichier hostile). 50 000 adresses et 50 Mo décompressés par fichier : au-delà, la
lecture de ce fichier s'arrête, les adresses déjà lues sont gardées et le motif est écrit dans le compte rendu ; une bombe
gzip n'a jamais plus de 50 Mo en mémoire. Index imbriqué : 3 niveaux (le sitemap de départ est le premier). Nombre de
fichiers : `fichiers_max`. Une adresse de plus de 2 048 caractères, qui n'est pas en http(s) ou sans `<loc>` est écartée
(`invalides`) ; une adresse (ou un sitemap enfant) d'un autre hôte que `hotes` est écartée et comptée (`hors_hotes`). Le `lastmod`
doit commencer par une date `AAAA-MM-JJ`, sinon il est ignoré. Les plafonds de la recette (`bornes.par_type`, `--sans`)
s'appliquent aux adresses du sitemap comme à celles d'une liste.

**Requêtes.** Chaque fichier de sitemap est une requête comme une page : `robots.txt` respecté pour lui aussi (un fichier
interdit n'est pas lu et le motif est écrit), rythme et débit de la recette, redirections contrôlées une à une. Ce n'est
pas une page de récolte : ni comptée dans `bornes.pages_max` ni dans `--pages-max`, ni notée dans l'état. Un statut 401, 403,
407, 429 ou 503, ou une page de défi, arrête la passe sur une alerte (aucun nouvel essai) ; un sitemap sans aucune adresse
lisible (illisible, bombe, `robots.txt` sans ligne `Sitemap:`) arrête aussi la passe, avec le motif, avant toute page. Une
adresse écartée par le `filtre` seul n'est pas une erreur. Une reprise ne relit pas un sitemap déjà lu.

**Compte rendu.** `resume.json` porte une clé `sitemaps` : `requetes` et, par départ, les fichiers lus (forme, statut,
adresses, adresses avec `lastmod`, motif), `adresses_lues`, `avec_lastmod`, `ecartees_par_filtre`, `hors_hotes`, `invalides`,
`mises_en_file`, `exclues_par_plafond`. La clé `incrementale` y ajoute `pages_inchangees` (comptées parmi `pages_evitees`).

**Moteur.** Le moteur `http` lit le fichier tel quel et borné. Le moteur `auto` aussi : les fichiers de sitemap sont lus
par son seul cran HTTP, **sans jamais monter** au navigateur (un refus ou un défi sur le fichier arrête la passe sur une
alerte) ; les fiches, elles, suivent l'escalade habituelle. Le moteur `navigateur` est refusé avant toute requête : Chrome
affiche un fichier XML dans sa propre page au lieu de le rendre tel quel. Un départ par sitemap ne se partage pas entre
identités (`--identites`).

Exemple réel : [`exemples/web-scraping-dev-sitemap.yaml`](../exemples/web-scraping-dev-sitemap.yaml) ; essai daté :
[`docs/essais/sitemap-2026-12-01.md`](essais/sitemap-2026-12-01.md).

## Défilement infini et bouton « voir plus »

Une page rendue par Chrome (`moteur: navigateur`) qui charge sa liste par lots lit d'abord le lot de l'ouverture. Le
`chargement` du type de page demande au navigateur d'aller plus loin **avant** de lire la page :

```yaml
moteur: navigateur
pages:
  liste:
    url: '^/scroll$'
    requis: ".quote"
    chargement: {defiler: true}                 # défilement infini
    # chargement: {cliquer: "button#load-more"} # ou bouton « voir plus »
    enregistrements: [...]
```

| Clé de `chargement` | Rôle |
|---|---|
| `defiler` | `true` : défile vers le bas de la page, par gestes humains, à chaque lot. |
| `cliquer` | Sélecteur CSS du bouton « voir plus » : cliqué à chaque lot tant qu'il est là, visible et actif. Un seul des deux : `defiler` ou `cliquer`. |
| `element` | Le sélecteur des éléments comptés pour savoir si un lot est arrivé (par défaut le `requis` du type ; l'un des deux est obligatoire). |
| `lots_max` | Lots de plus que celui de l'ouverture (1 à 1 000, 100 par défaut). |
| `secondes_max` | Durée totale du chargement d'une page (5 à 900, 120 par défaut). |

La boucle (`chargement.py`) : un geste (défiler ou cliquer), puis elle attend que le nombre d'éléments augmente (6 s au
plus par lot), une courte pause de lecteur, et recommence. Elle s'arrête quand **deux gestes de suite n'apportent rien**
(« plus d'élément nouveau »), quand le bouton n'est plus là, ou aux bornes `lots_max` et `secondes_max` ; la lecture se fait
alors avec ce qui est chargé. `resume.json` (clé `chargements`) dit, par page : lots, éléments avant et après, raison de
l'arrêt, durée. Rien n'est joué sur une page refusée (statut hors 2xx), ni sans aucun élément (page vide ou défi) ; un défi
n'est jamais cliqué.

**Règles du format.** `chargement` demande `moteur: navigateur` (refusé avec `http` ou `auto`), une page HTML (pas
`reponse: json`) et un sélecteur à compter (`element` ou `requis`).

**Limites.** Une liste « virtualisée » (le site retire de la page les éléments sortis de l'écran) n'est pas comptée
entièrement : seuls ceux présents à la fin sont lus. Les appels que la page fait elle-même en défilant sont ceux de la
page : leur rythme est celui des lots (pause de lecteur entre deux), `robots.txt` et le périmètre ont été contrôlés pour la
page, pas appel par appel. Un site dont l'API se lit directement (`reponse: json` et `suite`) est plus rapide et plus
exact : la commande préfère l'API quand le profil la voit.

**Écrit par la commande.** Pour une page rendue sans lien « page suivante », la fabrique essaie, dans l'ordre, le bouton
« voir plus » reconnu (`load more`, `voir plus`, `show more`…) puis le défilement, sur 3 lots d'essai. Elle n'écrit le
`chargement` que si des éléments de plus arrivent ; sinon elle dit que ni l'un ni l'autre n'a apporté d'éléments.
Le bouton « voir plus » (texte français ou anglais, `a`, `button`, `role="button"` ou `input` bouton) est désigné par sa
balise et son `id`, sinon par son `data-testid`, sinon par ses classes : le `data-testid` passe avant les classes, qui
sont souvent des jetons hachés (`bway-bedJrB…` du bouton « Afficher plus » de Viagogo, `data-testid="restGrid-see-more"`,
mesuré le 17/12/2026) ; sans l'un des trois, aucun sélecteur n'est inventé.

## Attendre un élément (`attendre`)

Une page rendue par Chrome (`moteur: navigateur`) qui remplit sa liste après un appel de données ou un délai (React,
liste chargée en JavaScript) porte son conteneur au chargement ; la lire aussitôt ne rend rien. Le `attendre` du type de
page demande au navigateur d'**attendre le sélecteur** avant de lire la page :

```yaml
moteur: navigateur
pages:
  liste:
    url: '^/liste$'
    requis: "#liste"
    attendre: "#liste .el"     # CSS attendu (au plus 8 s), puis la page est lue
    enregistrements: [...]
```

Si la page rendue porte déjà le sélecteur (`compter` > 0), rien n'attend. Sinon le navigateur le cherche
(`wait_for_element`, élément attaché au DOM) au plus `ATTENTE_ELEMENT_S` = 8 s (`navigateur.py`), puis la page est lue,
`chargement` compris. `resume.json` (clé `attentes`) et `description()` du moteur disent, par page : adresse, type,
sélecteur, `present`, secondes. Un sélecteur qui n'apparaît pas au bout du délai **ne lève pas** : la page est lue
quand même (`present: false`), et l'extraction laisse les champs vides (alerte du contrôle de qualité) — aucune valeur
n'est devinée. Une page refusée (statut hors 2xx) n'attend pas ; un rejeu hors ligne (`--rejouer-pages`) n'attend pas
non plus (le HTML gardé est celui d'alors). Avec `moteur: http`, rien n'attend : le HTML servi n'a pas de JavaScript à
attendre. Mesuré le 17/12 sur le faux site `/retard` (vrai Chrome, liste rendue 2,5 s après la page) : sans `attendre`,
1 page et 0 enregistrement, passe en 0,9 s ; avec, 1 page et 1 enregistrement (« Élément 1 »), passe en 2,8 s,
`attentes[0]` : sélecteur `#liste .el`, `present: true`, 1,8 s. Tests : `tests/test_attendre.py` (faux pilote),
`tests/test_attendre_chrome.py` (Chrome, `integration`).

**Écrit par la fabrique (M7).** La page servie en HTTP ne porte pas les éléments que la page rendue par Chrome porte
(le plus souvent écrits par JavaScript après la page) : la fabrique le lit sur la page servie (celle que le profil a
déjà lue : aucune requête de plus), puis elle essaie `attendre` par `lire_charge` (`{attendre: "sélecteur"}` : la
page est relue sans geste de visiteur, le navigateur attend le sélecteur au plus 8 s) avant de l'écrire. Le sélecteur
essayé est celui des blocs (`similaires`, `requis` de la page : `div.quote`), ou, pour une page à un seul
enregistrement (aucun bloc répété : une page seule), celui du premier champ lu en HTML (`span` sur `/retard`). Si
l'essai retrouve le sélecteur dans la page rendue, la recette écrit `attendre: <sélecteur>` et l'avertissement le
dit ; s'il ne vient pas, ou si l'essai n'est pas possible (sans `rendu_charge` : le banc des faux sites), rien n'est
écrit. Mesuré le 17/12 sur `/retard` (vrai Chrome, `wisp "texte de chaque élément" <adresse> --navigateur --essai`) :
avant, la recette M7 (`texte: span`, sans `attendre`) relue sur l'échantillon donnait 0 enregistrement à la récolte de
`--essai` (passe 0,9 s, code 1, alerte « clé « texte » sans valeur ») ; après, la recette porte `attendre: span`, la
récolte lit 1 enregistrement (« Élément 1 ») en 2,6 s, `attentes[0]` (`present: true`, 1,8 s), code 0. Tests :
`tests/test_fabrique_attendre.py` (faux accès), `tests/test_attendre.py` (`lire_charge` avec `{attendre: …}`),
`tests/test_attendre_chrome.py::test_la_commande_ecrit_attendre_et_recolte_la_liste_tardive` (`integration`).

## Liens à suivre

```yaml
suivre:
  - {liens: "a.fiche", vers: fiche}
  - liens: "table.resultats a"
    vers: fiche
    garder_si: {contient: "{ville}", contexte: "tr"}
```

`liens` est un sélecteur CSS (ou `json`, le chemin de l'adresse dans une réponse JSON : voir « Réponses JSON d'une
API »), `vers` le type de page de la cible. Les liens vers un autre hôte que ceux de `hotes`
sont écartés. `garder_si` ne garde que les liens dont le texte (ou celui de leur `contexte`, ex. leur ligne) contient la
valeur d'une variable de la recette ; une variable vaut `*` pour tout garder. On la règle à la ligne de commande :
`--tranche ville=Lyon`.

**Les fiches d'une liste écrite par JavaScript (`bloc`).** Sur une page HTML, `json` lit l'adresse de chaque fiche dans le
JSON embarqué que `bloc` désigne (`next_data`, `etat:NOM`…). `json` sans `bloc` reste refusé sur une page HTML ; `bloc`
est refusé sans `json` et sur un type `reponse: json`. La commande l'écrit seule (type `liste`, type `fiche` à `fusion`) :

```yaml
suivre:
  - {json: "props.pageProps.searchData.ads[*].url", bloc: next_data, vers: fiche, hors_motif: true}
  - {suite: {parametre: page, dernier: props.pageProps.searchData.max_pages, bloc: next_data}, vers: liste}
```

**`hors_motif: true`** (liens `liens` ou `json`, jamais avec `suite`) : ces adresses sont celles que la liste donne **elle-même**
pour ses fiches. Elles sont lues même si elles n'entrent pas dans le `url` de leur type (une rubrique ou des paramètres que
l'échantillon n'a pas montrés), pourvu qu'elles soient du site (`hotes`). L'écart n'arrête jamais la passe : il est dit
dans les alertes de lecture (« adresse « … » hors du motif url du type « fiche » … : lue, la liste la donne », comptée au
rapport). Le `url` du type reste le garde-fou de tout autre lien. Sans `hors_motif`, une adresse hors motif arrête la passe.

## Rythme

Rythmes nommés : `prudent`, `normal`, `rapide`. La recette fabriquée par `wisp "<demande>" <adresse>` écrit `rapide` sans
`--rythme` (voir `docs/demande.md`). `libre` : aucune attente entre les pages. `prudent` : 3 à 30 s entre deux pages (médiane 8 s), au plus 300 pages par
heure, une pause de 2 à 5 minutes toutes les 40 à 80 pages. Le détail :

```yaml
rythme:
  delai_s: [2, 5, 20]                 # minimum, médiane, maximum (tirage log-normal)
  pages_par_heure_max: 400
  pause_longue: {minutes: [2, 5], toutes_les: [40, 80]}
```

Par défaut `robots.txt` est ignoré : aucun `Crawl-delay` n'est appliqué. Avec `--robots` (ou `robots: {respecter: true}`),
il peut imposer son propre `Crawl-delay`, strict (chaque requête vers l'hôte, dès la première) ; le plus long des deux
gagne. Dans les deux cas, quand le site répond 429 ou 503 avec
`Retry-After`, Wisp obéit à la valeur (au plus 600 s) et reprend, deux fois au plus.

Le lot de la façade (`wisp.api.lire_pages(workers=N)`) suit la même règle : un HTTP 429 sur une adresse l'attend
(`Retry-After` du site, sinon le recul du cran rapide 2 s puis 4 s, deux essais au plus) puis la relit, et la porte
du lot se resserre à une seule lecture de front pour le reste du lot (jamais rouverte). Mesuré le 16/12/2026 sur
Vinted (96 adresses, `workers=4`) : 96/96 fiches en 227,07 s, 0 erreur, contre 67–69 HTTP 429 et 27–29 fiches
lues sans ce geste (`docs/essais/limite-429-2026-12-16.md`).

### Pages lues en parallèle (`concurrence`)

Par défaut, une page à la fois (`concurrence: 1`) : rien ne change si la recette n'en dit rien. `concurrence: N` (de 1 à
8) lit jusqu'à N pages en même temps, ce qui recouvre le temps de réponse du site. Réservé au moteur `http` (un navigateur
ou l'escalade `auto` garde un état d'une page à l'autre : refus avec un message clair).

Ce que la concurrence ne change pas :

- le `rythme` fixe toujours le départ de chaque requête (délai, plafond par heure, `Crawl-delay`) : avec `prudent`, les
  requêtes partent à 3 à 30 s d'écart, la concurrence n'y gagne rien ; elle sert avec `libre` ou un délai court ;
- `robots.txt`, le périmètre des hôtes et les redirections se contrôlent page par page, comme sans concurrence ;
- un 429 ou un 503 divise par deux le nombre de pages lues ensemble (8 devient 4) et l'attente demandée par le site
  s'applique avant la requête suivante ; les refus d'une même rafale comptent pour un seul. Ce **plafond appris** est
  ensuite **gelé** : Wisp ne le remonte jamais de lui-même (aucune sonde sans fin, chaque essai de dépassement coûterait
  un refus et l'attente de l'hôte entier). La mémoire des sites le retient par hôte, recette et partition (réel ou
  banc), 30 jours : la passe suivante part de ce niveau, sans un seul refus, et **jamais au-dessus du `N` de la
  recette**. Une recette changée, une mémoire coupée (`--sans-memoire`) ou périmée : retour au `N`. Un refus qui n'est
  pas une limite de débit (verdict `bloque`) ramène, lui, à une page à la fois ;
- une limite de pages (`--pages-max`, `bornes.pages_max`) n'est jamais dépassée ; les pages prises en avance et non lues
  reviennent en file, la reprise les retrouve.

Les pages de départ, les liens suivis et les enregistrements sont les mêmes qu'en séquence ; seul l'ordre d'écriture
dans les fichiers de sortie peut différer. Le site voit N connexions à la fois : à choisir selon ce que l'autorisation
du client permet.

```yaml
rythme: libre
concurrence: 4
```

**Lecture d'avance.** Quand la suite d'une liste se devine (une adresse suivante qui n'avance que d'un seul numéro de
page, avec un total connu ou jusqu'à 4 pages d'avance), les pages d'après sont demandées sans attendre la fin de la
lecture de la page courante, dans le même rythme et le même `Crawl-delay`. Le garde-fou ne change pas : une page vide
ou déjà vue arrête la suite, et une page qui n'aurait pas dû exister n'est jamais comptée.

### Transport (`transport`)

Le cran rapide parle au site de deux façons. `empreinte` (défaut) : `curl_cffi` avec l'empreinte TLS d'un Chrome. `nu` :
un client HTTP simple (`httpx`, agent « Wisp/… (client HTTP nu) », en-têtes de ce client : jamais un agent Chrome sur une
poignée qui n'en est pas une), plus léger. La commande `wisp "<demande>" <adresse>` choisit `nu` seulement quand le profil
ne voit **aucun** signe de protection (marqueurs de défi, fournisseur anti-robot, cookie de défi, réponse du nu différente
de celle de l'empreinte à la même adresse) et l'écrit dans la recette, avec la raison, en commentaire d'en-tête.

Au **premier refus** ou à la première réponse anormale (401, 403, 407, 451, défi, corps de refus), l'hôte monte à
l'empreinte pour toute la passe : la page est relue à ce cran, rien n'est perdu, la montée est dite dans le rapport (adresse,
statut, raison). Les 429 et 503 relèvent du rythme, pas du transport. Un statut de `statuts_de_fin` ne fait jamais monter.
Revenir au nu après une montée est refusé.

### Proxy de sortie (`WISP_PROXY`, `HTTP(S)_PROXY`, `NO_PROXY`)

Le cran rapide **honore** le proxy de l'environnement du poste (décision du 14/12, carte `t_b716dff0`), pour ses
deux transports (`nu` et `empreinte`). Avant, chaque transport lisait l'environnement à sa façon — `curl_cffi` avec les
règles de libcurl (`http_proxy` en minuscules seulement, `HTTPS_PROXY` en majuscules seulement, jamais `WISP_PROXY`),
`httpx` avec celles d'`urllib` et les réglages de proxy de macOS — donc un `HTTP_PROXY` posé en majuscules ne voyait
rien du défaut, et `WISP_PROXY` ne voyait rien des deux.

| Variable (les deux casses) | Ce qu'elle règle |
|---|---|
| `WISP_PROXY` | la sortie des deux schémas, avant tout : la même variable que le Chrome du moteur |
| `HTTP_PROXY` / `http_proxy` | la sortie de http |
| `HTTPS_PROXY` / `https_proxy` | la sortie de https |
| `ALL_PROXY` / `all_proxy` | le repli des deux, quand aucune des deux n'est posée |
| `NO_PROXY` / `no_proxy` | ce qui reste **direct** : `*`, un nom et ses sous-domaines (`exemple.fr` couvre `www.exemple.fr`), `.exemple.fr`, `*.exemple.fr`, un `hôte:port`, une IP (`127.0.0.1`, `::1`) |

Un `hôte:port` sans schéma vaut `http://hôte:port`. Un `socks5` (ou une adresse abîmée) n'est **pas** lu : les deux
transports ne savent pas faire la même chose (le `nu` n'a pas de client SOCKS sans `socksio`), et l'avis est dit
(`moteur.proxy.avis`) plutôt que le proxy ignoré en silence. Un réseau de `NO_PROXY` (`10.0.0.0/8`) n'est pas lu non
plus, pour la même raison : le nommer un par un.

`resume.json` garde la sortie (`moteur.proxy`, masqué : `http://***@hote:port`, jamais un mot de passe) et ce qui
reste direct (`moteur.proxy.direct`). Sans proxy dans l'environnement, la description ne change pas.

Ce qui reste **hors de ce chemin** : `robots.txt` (son proxy est `robots: {proxy}` ou `--proxy-robots`, jamais celui
d'une identité ni `WISP_PROXY`, voir « `robots.txt` lu à part »), `wisp.api.lire_page_detail(..., proxy=…)` et le
Chrome du moteur (`WISP_PROXY` seulement). Le périmètre **strict** résout l'hôte ici avant la requête
(`perimetre.verifier_url`) : un hôte que seul le proxy résout y est refusé (« hôte introuvable »), donc une commande
derrière un proxy qui ne résout rien en local se lance en périmètre illimité (sans `WISP_HOTES_AUTORISES`).

### Flânerie (`flanerie`)

Dans une récolte lancée par `wisp recolte`, chaque page est lue à la façon d'un visiteur : 1,5 à 30 s par page (médiane
4,5 s, environ 7 s en moyenne avec les gestes), et des retours à la liste. C'est le réglage par défaut
(`flanerie: humaine`) et il ne change pas si la recette n'en dit rien.

Sur un site que `wisp profiler` montre sans protection, ce temps est inutile. `flanerie: reduite` le ramène à 0,5 à 3 s
par page (médiane 1 s), toujours avec l'interaction légère ; les retours à la liste et le rythme (`rythme`, `robots.txt`,
429/503) restent tels quels. Wisp ne la choisit jamais seul : c'est une ligne que la recette écrit, après lecture du
profil.

```yaml
flanerie: reduite
```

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

## Renouveler les identités

Une récolte partagée entre identités (`--identites a,b,c`, moteur `navigateur`) perd une identité **bannie** pour
toujours ; une identité très **usée** est retirée avant que le site la bannisse. Sans renouvellement, la récolte
s'arrête quand toutes les identités sont tombées. Avec, une identité neuve prend la place de chaque tombée :

```yaml
renouvellement:
  max: 5                    # identités neuves au plus pour toute la récolte (0 : aucune ; --renouveler N)
  prefixe: annonces-neuve   # noms annonces-neuve-1, -2… (défaut : nom de la recette + « -r »)
  proxys: [p1.json, p2.json, p3.json]   # facultatif : la réserve de proxys des identités neuves
  seuil_usure: 100          # score d'usure qui retire une identité (défaut 100 ; --seuil-usure S)
```

- **Une identité neuve est neuve** : un nom qu'aucun dossier d'identité ne porte déjà (le plus petit `<prefixe>-<n>` libre),
  un profil Chrome neuf et vide, une graine neuve tirée du hasard du système. Rien n'est copié d'une ancienne ; une
  bannie ou retirée n'est jamais effacée ni réutilisée. La page qu'elle tenait revient en file, comme avant.
- **Le budget est une borne** : au plus `max` identités neuves par récolte, reprises comprises (le compte est dans
  l'état de la passe). Au-delà, la récolte s'arrête proprement (`arretee`, signe `identites`) avec le motif dans
  `arret.detail` : « budget de renouvellement épuisé (N sur N) ».
- **Proxys** : sans `proxys`, une identité neuve n'a aucun proxy (refusé sur un site qui n'est pas local si une autre
  identité active sort déjà sans proxy). Avec `proxys`, chaque nom est un fichier `<identités>/proxys/<nom>` au format
  de `proxy.json` (droits 0600, jamais un lien) ; la neuve prend le premier dont le serveur et l'utilisateur ne sont
  ceux d'aucune identité de la récolte, tombées comprises ; jamais deux identités sur le même proxy. Plus aucun proxy
  libre : arrêt avec ce motif. La réserve est contrôlée avant toute requête.
- **Score d'usure** (`identite.json`, clé `usure`) : `10 × défis + 25 × alertes + 5 × refus de ressource + 0,1 × pages +
  0,5 × jours d'âge`. Entre deux visites, une identité dont le score atteint `seuil_usure` passe à l'état `retiree` :
  elle ne sert plus jamais. Ces poids sont des estimations, pas des mesures sur une vraie protection : le seuil se règle.
- **Reprise** : `wisp recolte reprendre` retrouve la politique de la passe (ou `--renouveler N`). Une identité tombée
  avant la coupure que rien ne remplace encore reçoit sa remplaçante, dans la limite du budget restant.
- `resume.json` (clés `identites` et `renouvellement`) et `wisp recolte etat` disent, pour chaque identité, son état, son
  score et ses compteurs, son origine (initiale ou renouvelée, de laquelle) ; et pour la récolte : budget, créées,
  retirées, bannies, remplacements refusés.

## Hôtes et jokers

`hotes` liste les seuls hôtes que la récolte peut demander. Rien n'est écrit en dur dans Wisp : l'hôte vient de la recette
(ou de l'adresse donnée à `wisp recette proposer`).

- `exemple.fr` : cet hôte exactement (`www.exemple.fr` n'en fait pas partie).
- `*.exemple.fr` : **tout sous-domaine** d'`exemple.fr` (`www.exemple.fr`, `a.b.exemple.fr`), **pas `exemple.fr` lui-même**
  (à lister à part : `hotes: [exemple.fr, "*.exemple.fr"]`), jamais `malexemple.fr` ni `exemple.fr.autre.com`. La
  comparaison est en minuscules, sans point final, et un nom internationalisé s'écrit comme on veut (`café.fr` ou
  `xn--caf-dma.fr`). Un joker s'écrit en tête et une seule fois ; entre guillemets en YAML (`"*.exemple.fr"`).
- **Refusés à la lecture de la recette** (le message dit pourquoi) : `*` seul, un joker sur un domaine d'un seul label
  (`*.fr`) et sur un suffixe que des sites sans lien entre eux se partagent (`*.co.uk`, `*.github.io`, `*.netlify.app`,
  `*.blogspot.com`… : la liste est dans `src/wisp/hotes.py`). `*.monsite.github.io` reste permis.
- Le même contrôle sert partout : page de départ et sitemap, liens suivis, adresse d'arrivée d'une redirection (jamais
  suivie hors périmètre), verrou réseau du navigateur, relais des identités. **Chaque hôte a son `robots.txt`**, lu et respecté
  avant sa première page.
- `autorisation` reste obligatoire dès qu'un hôte n'est pas local, joker compris.

### Sites à certificat TLS incomplet, ou dont la racine manque au magasin

Un certificat TLS ne se vérifie pas pour **deux causes distinctes**, et le message de Wisp ne les confond pas :

- **le site n'envoie pas son certificat intermédiaire** : un navigateur le retrouve parfois par un autre moyen (cache,
  téléchargement annoncé dans le certificat), pas un client HTTP ;
- **la racine du site manque au magasin de CA du moteur** : la chaîne est complète côté site, mais le magasin de
  `curl_cffi` n'est pas celui du venv. Mesuré le 13/12/2026 chez Interenchères : `openssl s_client -showcerts` montrait
  bien la chaîne entière (feuille ← intermédiaire ← `Certum Trusted Root CA`), le `certifi` du venv portait la racine,
  et pourtant le client de Wisp levait `CertificateVerifyError` ; `verify=certifi.where()` lisait (le défi Cloudflare
  répondait alors 403). Ce n'était donc pas une chaîne incomplète, et l'ancien message (« intermédiaire non envoyé »)
  était faux dans ce cas.

Wisp répond `CertificateVerifyError` (client HTTP) ou `SSLCertVerificationError` (lecteur de `robots.txt`), et
`wisp profiler` (comme la commande, sur une erreur) recommande l'arrêt en nommant la cause : « le certificat TLS du site
ne se vérifie pas avec le magasin de CA du moteur (chaîne incomplète : racine inconnue du magasin — celui du venv, ou le
`cafile` nommé —, ou certificat intermédiaire non envoyé par le site) ».

- **Le cran HTTP et le lecteur de `robots.txt` ne désactivent jamais la vérification** : il n'y a aucun booléen pour la
  couper, ni dans `MoteurRapide`, ni dans `MoteurStealthplex`, ni dans `LecteurRobots`. (Le Chrome d'un site local de
  **test** — `127.0.0.1`, `localhost`, `*.localhost`, `*.test` — garde `ignore_https_errors` : un navigateur de test,
  hors de ce réglage ; aucun site réel n'en profite.)
- **Le magasin est celui du venv** (`certifi`, dépendance du paquet), **ou un magasin nommé** : `cafile` de la recette,
  `--cafile` de la commande (qui l'emporte), ou `WISP_CAFILE`. Jamais le magasin implicite de `curl_cffi`, qui ignore une
  racine que le site sert correctement. Un fichier nommé qui n'existe pas, qui n'est pas un fichier, qui est illisible ou
  qui ne porte aucun certificat est refusé avant toute requête (code 2 pour `--cafile`).
- **Wisp ne complète pas la chaîne de lui-même.** Télécharger l'intermédiaire annoncé par le certificat serait une requête
  vers un hôte que la recette n'a pas déclaré, ce que le périmètre interdit.
- Que faire : si la racine manque **au magasin**, nommer le magasin qui la porte (`--cafile`, `cafile:` de la recette, ou
  `WISP_CAFILE`) ; si c'est l'**intermédiaire** que le site n'envoie pas, faire corriger la chaîne côté site (son
  responsable doit le servir), ou choisir une autre source de ces données avec l'accord du client. Le site reste non lu tant
  que ni le magasin ni la chaîne ne permettent la vérification.

### `robots.txt` lu à part

**Par défaut, `robots.txt` est ignoré** (comme Scrapling et Crawl4AI) : ni `Disallow`, ni `Crawl-delay`. Seules
les lignes `Sitemap:` en sont lues, quand `sitemap: robots` ou le profil en ont besoin. **`--robots`** (sur la commande,
`recolte lancer`, `recolte essayer`, `recette proposer`, `profiler`) ou **`robots: {respecter: true}`** dans la recette
le fait respecter. Le ralentissement sur 429, 503 et `Retry-After` ne dépend pas de ce réglage : il est toujours actif.
`resume.json` garde, par origine, les règles appliquées (`regles`, `crawl_delay`) ou `ignore_par` ; le rapport de la
commande les dit à la ligne « Cible ». Ce qui suit décrit la lecture quand elle a lieu.

`robots.txt` n'est jamais lu par le moteur de la récolte (client HTTP, navigateur, cran d'une identité) : un visiteur
humain n'ouvre pas ce fichier, et Chrome le demanderait avec ses cookies et la sortie réseau de l'identité. Un lecteur
unique le lit, **avant** qu'une identité ou un navigateur ne s'ouvre : récolte, sitemap annoncé (`sitemap: robots`, y
compris sans `--robots`), sous-domaine découvert en cours de route, `wisp profiler`, `wisp recette proposer`,
`wisp recolte essayer`.

- **Client** : le client HTTP de Wisp (`curl_cffi`, empreinte TLS et HTTP/2 de Chrome : la même que le cran HTTP de la
  récolte), jamais une empreinte Python reconnaissable (des protections refusaient `robots.txt` à `python-httpx` : 403
  ou 503 avant même la récolte). Sans cookie, sans variable d'environnement de proxy, sans profil ni identité. En-tête
  `User-Agent` : par défaut celui de Chrome (rien de propre à Wisp : aucun « wisp » dans un en-tête) ; réglable par
  `robots.user_agent` (ou `--user-agent-robots`, qui l'emporte).
  `robots.agent` (`wisp` par défaut) est le nom sous lequel les règles sont lues : il ne part jamais sur le réseau.
  Périmètre (`hotes`, `WISP_HOTES_AUTORISES`) vérifié ; jusqu'à 5 redirections, chacune contrôlée (une redirection vers
  un autre hôte : rien n'est permis) ; 500 Kio lus au plus. Statuts, selon la RFC 9309 : 4xx (sauf 429) = fichier
  « indisponible » (§ 2.3.1.3), tout est permis ; 5xx, 429 ou pas de réponse = fichier « injoignable » (§ 2.3.1.4), rien
  n'est permis pour la passe. **Une page n'est pas un fichier** : une réponse dont le corps est une page (balisage HTML :
  `<!doctype html`, `<html`, `challenges.cloudflare.com` — une vérification de CDN, une page d'erreur), **quel que soit
  son statut** (un CDN peut rendre son défi en 200, pas seulement en 403) dit que le fichier n'a pas été lu : état
  « non lu », rien n'est permis pour la passe (le rapport dit « robots.txt non lu (page de vérification, statut 200) :
  rien n'est permis », jamais « le site interdit »). Un vrai fichier — du texte, même vide — reste « lu » ; un vrai 404
  au corps vide reste « absent ». Règle choisie : on ne la contourne pas, on corrige la cause (l'empreinte ci-dessus) ; un
  5xx n'est jamais gardé en cache, la passe suivante relit.
- **Sortie** : `robots.proxy` (ou `--proxy-robots`, qui l'emporte) ; un proxy SOCKS5 n'est pas accepté. Sans proxy,
  la lecture sort directement, par la même adresse IP que la récolte : la passe l'écrit une fois dans son journal (« même
  adresse IP que la récolte »). Un proxy qui est celui d'une identité (`proxy.json`, réserve du renouvellement) ou
  `WISP_PROXY` est refusé (code 2).
- **Cache** : sur disque, `outputs/robots/` (ignoré par git ; `WISP_CACHE_ROBOTS` pour un autre dossier), un fichier par
  origine (schéma + hôte + port), valable `robots.cache_h` heures (24 par défaut), partagé par toutes les commandes et
  tous les processus (verrou par origine : N identités = une seule lecture). Une erreur serveur, un 429, une panne ou une
  page de vérification ne sont jamais gardés (une page n'est pas le fichier : la passe suivante relit). Un fichier de
  cache illisible est ignoré avec une alerte. `--sans-cache` force une lecture.
- **Compte rendu** : `resume.json` (`robots`, `robots_origines`) et `wisp recolte etat` (`--json` : `robots`) disent, par
  origine, `lecture` (`réseau` ou `cache`), `lu_le`, `age_s` et `sortie` (`direct` ou `proxy robots`).

**`--hote NOM`** (répétable, mêmes refus ; `recolte lancer`, `reprendre`, `essayer`, `recette proposer`) ajoute des hôtes pour
la commande **sans toucher au fichier**. Il est gardé dans l'état de la récolte : `reprendre` garde le même périmètre et le
dit, et un `--hote` de plus à la reprise s'ajoute aux précédents. `wisp recolte etat` le montre (`hotes_en_plus` en
`--json`).

**Liens écartés** : à la fin d'une récolte et dans `wisp recolte etat`, les liens hors périmètre sont comptés **par hôte**
(les 5 premiers, puis « autres ») avec la phrase à copier :

```text
Liens hors périmètre écartés : 6, par hôte :
  3 vers books.toscrape.com : ajoutez --hote books.toscrape.com
```

`--json` donne `hors_site_hotes` : `{total, hotes: [{hote, nb}], autres}` (les adresses d'un sitemap d'un autre hôte y sont
comptées aussi). Essai réel : `docs/essais/hotes-auto-2026-12-02.md` (`exemples/toscrape-hotes.yaml`).

## Recette proposée par un modèle local

`uv run wisp recette proposer <url> [--fiche <url>] [--sortie f.yaml] [--modele NOM] [--point URL]` écrit un **brouillon**
au format de ce document. Un seul appel par site, à un serveur compatible OpenAI **local** (`127.0.0.1`, `localhost`,
`::1` ; un autre hôte est refusé avant tout envoi).

- Le modèle ne propose que : `motif_adresse`, `requis`, `collection`, `champs` (sélecteur, attribut, format, décimale,
  motif, `correspondance` écrite `mot=valeur;mot=valeur`, `tous`), `cle`, et pour la liste `bloc`, `liens_fiche`,
  `lien_suivant`. **Wisp pose** `hotes` (`[B, "*.B"]`, où B est l'hôte de l'adresse sans un `www.` de tête : `www.B` est couvert ; le modèle ne
choisit jamais les hôtes), `depart`, `rythme` (courtois), `moteur` et `autorisation`.
- Le brouillon commence par des commentaires `# alerte du contrôle : …` : champ retiré (aucune valeur sur l'échantillon),
  motif d'adresse élargi, champs de la liste ignorés quand une fiche existe.
- `autorisation` vaut « À REMPLIR par un humain… » : **la recette est refusée tant qu'elle n'est pas remplie** pour un hôte
  non local. Relire aussi les sélecteurs (contrôlés sur une page d'exemple seulement) et essayer
  `wisp recolte essayer brouillon.yaml <url>` avant de lancer.
- Échec : `wisp recette proposer` sort en code 1 avec le motif (réponse non conforme deux fois, modèle injoignable,
  aucun champ lisible). `--ecraser` remplace un brouillon existant.
- `python -m wisp.sans_recette <url> --llm` : même appel, déclenché seulement quand l'extraction sans recette est peu sûre
  (moins de 2 champs reconnus ou confiance sous 0,7). Sans `--llm`, un message le suggère, rien n'est envoyé.

## Échecs de lecture (une page attendue qui n'a rien rendu)

Une page mise en file (par le départ ou par un lien suivi) qui ne rend rien d'exploitable est un **échec de lecture** :

- un statut >= 400 que la recette **n'a pas** déclaré dans `statuts_de_fin` (un 404 de fiche, un 500, un 403 refusé) ;
- son sélecteur `requis` absent du corps reçu (page « anormale », y compris une page vide après l'attente) ;
- une extraction cassée (le HTML a fait échouer la lecture de cette page).

Ce n'est pas une page faite : la passe ne la compte plus dans `pages.faites` ni dans `pages.par_type`, elle la compte
dans `pages.echecs` (`pages.fins` compte à part les fins déclarées par la recette, qui restent des pages faites). Trois
traces, toujours :

1. **Le résumé de fin** dit `N échec(s) de lecture` ; `resume.json` porte `pages.echecs` et `qualite.echecs_lecture` ;
   `wisp recolte etat` détaille (`dont N anormale(s), N introuvable(s), N fin(s) déclarée(s)`).
2. **`passe-NNN/echecs.jsonl`** : une ligne JSON par page, dans l'ordre de lecture —
   `{"adresse": "…", "type": "fiche", "statut": 404, "decision": "introuvable"}`. Le fichier n'est écrit que s'il y a
   quelque chose à dire, et il est listé dans `resume.json` (`fichiers`).
3. **`rapport.md`** : une section « Échecs de lecture » liste les pages (20 au plus, le reste est dans `echecs.jsonl`),
   la complétude est dite « lignes écrites », et le verdict est `ACCEPTÉ avec avertissements` (jamais `ACCEPTÉ` seul
   quand une page manque). Avec `--strict`, la passe rend en plus le code de sortie `1`.

Une **fin déclarée** (`statuts_de_fin`, décision `fin`) n'est pas un échec : la recette a dit que ce statut veut dire
« plus de page ». Sans `--strict`, une passe terminée avec un échec de lecture rend `0` : c'est à la commande qui
conduit Wisp (Stok) de décider sur le code, et un 404 ne se réessaie pas.

## Ce que Wisp refuse

Avant toute requête (code de sortie 2) : recette invalide, hôte non local sans `autorisation`, variable inconnue,
type de page inconnu dans `--sans`, départ par sitemap avec le moteur `navigateur` ou `auto` ou avec `--identites`, `robots.txt` qui interdit ou ne répond pas, une passe qui tourne déjà sur la même
recette (verrou), une passe précédente non finie (`wisp recolte reprendre`).
