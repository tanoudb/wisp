# Les types du code (`pyright`)

`pyright` tient les types de `src/wisp` : `uv run pyright` ne rend **aucune** erreur (mesuré le 14/12/2026 : 879
avant le contrat des modules du parcours, 0 après). Ce n'est pas un rapport de style : une erreur de type est un
appel qui ne peut pas marcher — une fonction appelée avec les mauvais arguments, un attribut qui n'existe pas, un
`None` déréférencé. `tests/test_types.py` refuse une seule erreur, et refuse aussi un fichier du moteur resté hors
du périmètre.

## Le contrat (dans `pyproject.toml`)

| Réglage | Valeur | Pourquoi |
|---|---|---|
| `include` | `src/wisp` | le moteur seulement : `scripts/` et `tests/` sont des outils, pas le produit |
| `typeCheckingMode` | `basic` | le mode tenu : il signale les appels impossibles et les `None` déréférencés, sans exiger une annotation partout (`strict` demanderait d'annoter tout le code d'un coup) |
| `pythonVersion` | `3.12` | la version du produit (`requires-python`) |
| `venvPath` + `venv` | `.` + `.venv` | les paquets tiers (`patchright`, `parsel`, `pydantic`…) se lisent dans le venv du projet : sans eux, chaque `import` serait une erreur |

`pyright` est dans l'extra `dev` (`uv sync --extra dev`) : `uv run pyright` marche comme `uv run ruff`. Le paquet
Python installe son propre `node` dans le venv, donc rien du poste n'est touché.

## Ce que le type d'un attribut partagé demande

Le moteur est écrit sans annotations partout : chaque module dit le type de ses arguments et de ses retours, et
`pyright` déduit le reste. Trois endroits demandent une déclaration explicite, parce que le type ne se déduit pas :

- **Les modules du parcours** (`src/wisp/parcours/`) sont assemblés en une classe (`Parcours` de treize modules,
  `_Demarrage`, `_Boucle`…). Aucun module ne voit les attributs ni les méthodes des autres : ce qu'ils partagent
  (attributs posés par `_Demarrage.__init__` ou `_Boucle._preparer`, méthodes d'un module appelées par un autre) est
  déclaré **une fois** dans `parcours/socle.py`, dont chaque module hérite. Une signature qui change d'un côté sans
  l'autre est alors signalée (`reportIncompatibleMethodOverride`), donc le contrat ne se périme pas en silence.
- **Le protocole `Moteur`** (`parcours/_base.py`) ne dit que ce que **tout** moteur a (`ouvrir`, `fermer`, `lire`,
  `relire`, `description`). Ce que seuls certains moteurs savent — `lire_borne` (un fichier de sitemap), un POST
  (`corps_post`), les en-têtes de recette, `derniere_penalite` — est appelé par le parcours, qui sait à quel moteur il
  parle (le moteur `auto` et le cran `rapide`). Ces appels passent par une variable locale au type large
  (`moteur: Any = self.moteur`), avec le commentaire qui dit pourquoi ; un moteur qui ne l'a pas lève, comme avant.
- **Les types tiers plus étroits que la réalité** : les `TypedDict` de Playwright (`ProxySettings`, `ViewportSize`,
  `SetCookieParam`) et de `curl_cffi` (`verify: bool`) décrivent moins que ce que leurs fonctions acceptent (un
  dictionnaire de proxy, une taille de fenêtre, un chemin de magasin de CA). Ces passages-là sont un `cast` ou un
  `# pyright: ignore[…]` **avec sa raison** : jamais un `cast` muet.

## Ce qui n'est pas fait

- **Aucun type déclaré « strictement »** (`typeCheckingMode = "strict"`) : il demanderait d'annoter chaque fonction
  du moteur (50 000 lignes) avant de rendre un seul résultat utile.
- **Aucune vérification des `scripts/` ni des `tests/`** : ce sont des outils, et les faux sites du banc y changent
  de signature à chaque essai.
- **`StealthPlex`** (sous-moteur optionnel, absent du dépôt) est importé dans un `try`, et son import est ignoré par
  `pyright` avec sa raison (`moteur_stealthplex.manque()` dit s'il est là avant tout lancement).

## Refuser une erreur de type

Une erreur de `pyright` n'est jamais « corrigée » en changeant le mode ou en ajoutant un `cast` muet :

1. dire ce que le code fait vraiment (lire la fonction et ses appelants) ;
2. corriger la déclaration, ou le code s'il est faux (`None` déréférencé, mauvais argument) ;
3. garder la raison écrite : `assert` pour un état que l'appelant garantit, `Any` local pour un protocole
   volontairement partiel, `# pyright: ignore[règle]` pour un type tiers plus étroit que la réalité.
