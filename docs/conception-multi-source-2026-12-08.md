# Conception : la brique multi-sources (08/12/2026)

Suite de `docs/strategie-acquisition-multi-source-2026-12-08.md`. Trois objets, un module (`src/wisp/sources.py`), des
tests hors ligne (`tests/test_sources.py`). Rien n'est encore branché dans la récolte (voir « Points d'intégration »).

## 1. Ce que la brique garantit
- Aucun réseau, aucune lecture de page : elle ne manipule que des **descriptions** de sources, des **compteurs** et des
  **valeurs déjà lues**. Elle est donc testable avec des sources factices et une horloge factice.
- Jamais de valeur inventée : un recoupement qui ne tranche pas rend `valeur = None` et la liste des origines.
- Jamais de volume poussé de force : quand toutes les sources sont à leur seuil, le choix rend « aucune source » (on attend
  ou on s'arrête), il ne choisit pas la moins pleine.

## 2. Source candidate et sélecteur
```
Protection (IntEnum)  OUVERTE=0 (API ouverte, open-data, sitemap) · LEGERE=1 · MODEREE=2 · FORTERESSE=3
SourceCandidate       nom: str (non vide, unique) · hote: str · protection: Protection · cout: float >= 0 (relatif)
                      champs: frozenset[str] (vide = « couvre tout »)
selectionner(sources, champs=None, exclues=()) -> list[SourceCandidate]
```
- Filtre : une source qui ne couvre pas **tous** les champs demandés est écartée ; les noms de `exclues` aussi.
- Ordre : `(protection, cout, nom)` croissant. La moins protégée d'abord, puis la moins chère, puis le nom (ordre stable,
  donc reproductible). La protection prime sur le coût : une forteresse gratuite passe après une API qui coûte plus.
- Pure : ne modifie pas la liste donnée. La protection est **déclarée** (par une recette ou par l’équipe), jamais devinée ici.

## 3. Budget de volume
```
BudgetVolume(plafonds: Mapping[hote, int], fenetre_s: float, marge: float = 0.8,
             plafond_par_ip: int | None = None, horloge = time.monotonic)
  enregistrer(hote, n=1, ip=None)      # note n requêtes à l'instant courant
  restant(hote, ip=None) -> int | None  # plafond - volume dans la fenêtre (le plus serré des niveaux) ; None = sans plafond
  decision(hote, ip=None, demande=1) -> "continuer" | "basculer"
```
- **Fenêtre glissante** : seuls comptent les enregistrements des `fenetre_s` dernières secondes.
- **Seuil d'approche** : on bascule dès que `volume + demande > plafond × marge` (marge 0,8 : on quitte la source avant le
  plafond, pas à lui). Avec `marge = 1` le plafond est exact.
- **Par adresse** : `plafond_par_ip` est un deuxième compteur, par couple (hôte, ip) ; la décision est « basculer » dès que l'un
  des deux niveaux l'est. Sans `ip` donnée, seul le niveau de l'hôte joue.
- Un hôte sans plafond n'est jamais limité. Plafond nul ou négatif, fenêtre nulle, marge hors de ]0 ; 1] : refusés.
- Le plafond est un **réglage de l'opérateur**, pas une valeur mesurée : aucun chiffre n'est donné ici comme « seuil sûr ».

### Le choix : sélecteur + budget
```
choisir_source(ordre, budget, ip=None) -> Choix(source | None, bascule: bool, raison: str)
```
Parcourt `ordre` (sortie de `selectionner`) et prend la première source dont `budget.decision(...)` vaut « continuer ».
`bascule = True` si ce n'est pas la première de l'ordre (la raison nomme les sources laissées). Si aucune ne convient :
`source = None`, `bascule = True`, la raison dit « toutes les sources sont à leur seuil ». Si `ordre` est vide :
`source = None`, `bascule = False`, « aucune source ».

## 4. Recoupement
```
Observation(source: str, valeur: Any)
ChampFusionne  valeur · statut: "accord" | "majorite" | "unique" | "divergence" | "absent"
               origines: tuple[Observation] · dissidents: tuple[Observation]
Fusion         cle · champs: dict[str, ChampFusionne] · divergences: tuple[str]   (noms des champs en divergence)
recouper(cle, observations_par_champ) -> Fusion
recouper_entites(par_source: Mapping[source, list[dict]], cle: str) -> list[Fusion]
```
Règle de résolution, par champ, sur les observations **non vides** (`None` et texte vide ignorés ; `0` n'est pas vide) :
1. aucune → `absent`, valeur `None` ;
2. une seule source → `unique` (rien ne la confirme ; ce n'est pas un accord) ;
3. toutes les sources donnent la même valeur → `accord` ;
4. une valeur tenue par **plus de la moitié des sources distinctes** → `majorite` : on la rend, les autres sont dans `dissidents` ;
5. sinon → `divergence` : `valeur = None`, toutes les origines listées, le champ est reporté dans `Fusion.divergences`.
Précisions : deux textes sont « les mêmes » à la casse et aux espaces près (la valeur rendue garde la forme de la première
source) ; les nombres se comparent comme nombres ; une source qui se contredit elle-même sur un champ ne tranche rien : le champ est
une `divergence`. Une majorité doit être unique (deux valeurs à égalité = divergence). `recouper_entites` regroupe les lignes de chaque source par le champ `cle` (l'ordre est celui de
première apparition), le champ `cle` lui-même n'est pas recoupé ; une ligne sans clé est ignorée (jamais appariée par devinette).
Limite assumée : le recoupement suppose que les sources désignent la même entité par la même clé ; l'appariement d'entités
sans clé commune (adresse, surface…) est fait à part depuis le 19/12 : `docs/appariement-entites.md`,
`wisp.appariement`, `scripts/apparier_sources.py` (`recouper_entites` n'en dépend pas). Depuis le 19/12 (carte
`t_b8067888`), `scripts/fusionner_sources.py --apparier` écrit une clé commune sur chaque paire retenue (puis sa propre
clé sur chaque ligne sans paire) et passe les lignes à `recouper_entites` : le recoupement lui-même ne change pas.

## 5. Points d'intégration (partiellement faits le 09/12 ; complétés le 19/12)
- `plan.dresser_plan` / `recettes` : une recette déclare `sources:` (`recettes.SourceDeclaree` : nom, recette, hôte,
  protection déclarée, coût, champs, plafond ; au moins deux, noms uniques), fait le 19/12 — `boucle.plan_des_sources`
  construit le `PlanSources` depuis la déclaration validée (recettes de source résolues et vérifiées présentes). La
  recette reste une recette : relue (`lire_texte`) et prouvée sur l'échantillon (`extraire`) ; sans `sources:` elle ne
  change pas. Le plan de méthodes (`plan.essayer(multi_source=True)`) n'écrit pas `sources:` : la déclaration est celle
  de l'opérateur. Tests : `tests/test_recettes_sources.py` (33).
- `parcours` / `rythme` : `Options.budget` (le `BudgetVolume` par hôte), `Options.sources_ordre` (les sources depuis
  celle de la passe, dans l'ordre de `selectionner`) et `Options.source_courante` ; `BudgetVolume.enregistrer` à chaque
  page demandée (`parcours/pages.py::_compter_la_page`, `_traiter` et `_relire`), `sources.choisir_source` avant
  d'ouvrir la page suivante (`parcours/pages.py::_budget_permis`, `_boucle_pages`) : la source à son seuil arrête sa
  passe (`statut` « budget », `arret["signe"] == "budget"`, la bascule et la source suivante dites) au lieu d'insister.
  `sources_ordre` vide avec un budget : refusé avant toute page ; sans budget : rien ne change. Tests :
  `tests/test_budget_parcours.py` (7).
- `boucle.lancer_sources` + `cli.recolte.lancer` : la recette qui déclare `sources:` se joue en **une seule commande**
  (`wisp recolte lancer <recette>`) : `multisource.executer` essaie les sources dans l'ordre avec le budget partagé
  (`budget_des_sources`, horloge murale `time.time`, `compter=False` : le budget n'est compté qu'une fois, par le
  parcours — `multisource.executer(..., compter=False)`), bascule sur la suivante à l'échec ou au seuil, puis recoupe
  les sources retenues (`fusion/fusion.jsonl`, `fusion/divergences.md`, aucune valeur inventée). Une ligne par source
  (`multisource.decrire`). Chaque source garde les gardes de sa recette (hôte déclaré hors de sa recette, autorisation,
  robots.txt) ; une source qui déclare elle-même `sources:` est refusée ; `--identites` avec `sources:` est refusé.
  Tests : `tests/test_multisource_recolte.py` (12).
- `etat` : le budget se garde entre deux passes dans un fichier JSON (`sources.sauver_budget` / `charger_budget`,
  `scripts/recolter_sources.py --budget`, fait le 19/12 : les mesures encore dans la fenêtre sont reprises à l'horloge
  d'aujourd'hui, les plafonds restent ceux du plan) ; en mémoire seulement quand aucun fichier n'est donné. Pour la
  commande `wisp recolte lancer <recette>`, `--budget FICHIER.json` fait de même (fait le 19/12 : relu avant la
  première source, écrit à la fin dans un `finally`, même si aucune source ne rend de données ; fichier illisible
  refusé, code 2, avant toute page ; `--budget` sans `sources:` ou avec `--identites` refusé avant toute page ;
  `tests/test_budget_recette.py`, `docs/essais/budget-recette-2026-12-19.md`).
- `qualite` / export : `Fusion.divergences` → colonne ou alerte dans le bilan ; une divergence ne remplit jamais la cellule.
  **Fait le 19/12** : le bilan de qualité de la commande multi-source est écrit dans `<sortie>/resume.json`
  (`boucle._bilan_de_la_commande`, `boucle._derniere_passe_de_source`) : `sources` est une ligne par source dans
  l'ordre de `selectionner` (`nom`, `hote`, `code`, `retenue`, `raison`, `pages` demandées, `enregistrements` et
  `qualite` relus dans le `resume.json` de la dernière passe de la source, `null` s'il n'y en a pas : jamais
  inventés), et `fusion` `{entites, divergences}` (entités recoupées, champs en divergence) ou `null` s'il n'y a
  rien à recouper. Tests : `tests/test_bilan_multi_source.py` (10), rapport `docs/essais/bilan-multi-source-2026-12-19.md`.
- `autorisations` / `robots` : le choix de source ne dispense jamais d'une autorisation ni du `robots.txt` de chaque source.
- Rejeu : la protection d'un hôte pourrait être relevée depuis la mémoire des sites (défis vus) plutôt que déclarée.

## 6. Outil de fusion (09/12)

`scripts/fusionner_sources.py` branche `recouper_entites` sur des fichiers réels : `--source nom=items.jsonl` (ou un
dossier de récolte, il cherche `items.jsonl` puis `passe-*/items.jsonl`), `--cle lien`, `--sortie dossier`. Il écrit
`fusion.jsonl` (valeurs résolues ; `_statuts`, `_sources` en métadonnées) et `divergences.md` (chaque valeur, par
source, pour les champs en divergence). Aucune valeur n'est inventée sur une divergence. `--echec-sur-divergence`
donne le code 1 pour un pipeline qui refuse de publier une fusion douteuse. Tests : `tests/test_fusionner_sources.py`
(7).

**Appariement sans clé commune (19/12, carte `t_b8067888`)** : `--apparier REGLES.yaml` lit le même YAML que
`scripts/apparier_sources.py` par la lecture partagée `wisp.appariement.lire_config` (seuil, avance, blocage, `regles:`)
et exige exactement deux sources (une seule ou plus de deux : `parser.error`). `wisp.appariement.apparier` apparie les
lignes de la 1re source à celles de la 2e (identifiants `<source>:<n>`) : chaque paire retenue reçoit une clé commune
générée (`--prefixe`, défaut `apparie`, puis son rang : `apparie-0001`…) écrite dans le champ `--cle` des deux lignes ;
chaque ligne sans paire (douteuse comprise) reçoit sa propre clé et reste seule (entité à source unique) ; puis toutes
passent à `recouper_entites` / `fusionner` comme aujourd'hui (une divergence de la fusion reste dite, jamais remplie).
Un doute n'est jamais apparié : il est dit dans `divergences.md` (`## Doutes (jamais appariés)`) et dans
`doutes.jsonl` ; les lignes sans paire sont comptées et dites (`## Lignes sans paire (gardées seules)`).
`--echec-sur-doute` donne le code 1 s'il existe un doute ; sans `--apparier`, rien ne change (`doutes.jsonl` n'est pas
écrit). Mesure : `docs/essais/fusion-appariee-2026-12-19.md` ; tests : `tests/test_fusion_appariee.py`,
`tests/test_appariement.py`.

## 7. Orchestration : ordre, budget, repli (09/12)

`src/wisp/multisource.py` décide **quelle source essayer** : `charger` lit un plan YAML (nom, recette, hôte,
protection déclarée, coût, champs, plafond), `executer` prend les sources dans l'ordre de `selectionner`, compte chaque
essai dans `BudgetVolume`, laisse une source à son seuil (« attendre », jamais forcée) et bascule sur la suivante quand
un essai rend un code non nul ou aucune donnée. `toutes=True` essaie toutes les sources utilisables (pour recouper),
`toutes=False` s'arrête à la première réussie. Aucune requête ici : le lanceur est injecté (`lancer(source)`).

`scripts/recolter_sources.py` est le lanceur réel : il exécute `wisp recolte lancer <recette>` par source (sous-processus,
sortie séparée), lit la passe **de ce lancement** (jamais une passe restée d'avant), puis recoupe les sources retenues
avec `fusionner_sources`. `--a-blanc` affiche l'ordre et les commandes sans rien lancer, `--premiere` s'arrête à la
première réussie. Tests : `tests/test_multisource.py` (15), `tests/test_recolter_sources.py` (8).

**Budget gardé entre deux passes (19/12)** : `--budget CHEMIN.json` écrit le budget de volume à la fin de la passe et
le relit au début de la suivante (`sources.BudgetVolume.etat`, `sauver_budget` — écriture atomique par fichier
temporaire puis remplacement — et `charger_budget`, qui remet les mesures encore dans la fenêtre à l'horloge murale
`time.time`, jamais `time.monotonic`). Les plafonds, la fenêtre et la marge restent ceux du plan d'aujourd'hui ; un
fichier illisible est dit (`BudgetIllisible`) et arrête la passe avant toute source, jamais ignoré en silence ;
`--a-blanc` ne lit ni n'écrit le budget. Sans l'option, rien ne change (budget en mémoire pour cette passe seule).
Tests : `tests/test_budget_persistant.py` (10), `tests/test_recolter_sources.py` (4 neufs), rapport
`docs/essais/budget-persistant-2026-12-19.md`.

**Une seule commande multi-source (19/12)** : la recette déclare `sources:` (nom, recette, hôte, protection déclarée,
coût, champs, plafond ; `recettes.SourceDeclaree`), et `wisp recolte lancer <recette>` joue toutes ses sources, dans
l'ordre de `selectionner`, avec un seul budget de volume par hôte dans `parcours` (`Options.budget` : chaque page
demandée y est comptée, `choisir_source` avant la page suivante, la source à son seuil arrête sa passe `statut`
« budget » et la suivante est essayée), puis recoupe les sources retenues (`fusion/fusion.jsonl`,
`fusion/divergences.md`, une ligne par source, la divergence dite, aucune valeur inventée). Mesure avant/après et
tests : `docs/essais/sources-recette-2026-12-19.md`, `tests/test_recettes_sources.py`,
`tests/test_budget_parcours.py`, `tests/test_multisource_recolte.py`. `scripts/recolter_sources.py` reste le lanceur
par sous-processus (un plan YAML hors recette) ; le même fichier de recette se lit aussi comme un plan
(`multisource.charger`). `--budget FICHIER.json` garde le budget de la recette d'une commande à l'autre (fait le
19/12, `tests/test_budget_recette.py`, `docs/essais/budget-recette-2026-12-19.md`). **Le bilan de qualité de la
commande (19/12)** : `boucle.lancer_sources` écrit `<sortie>/resume.json` après le recoupement (ou avant de
rendre 1 sans source retenue, et `sources: []` quand aucune source ne couvre les champs) : une ligne par source
dans l'ordre de `selectionner` (`nom`, `hote`, `code`, `retenue`, `raison` de `multisource.decrire`, `pages`
demandées, `enregistrements` et `qualite` relus dans le `resume.json` de la dernière passe de la source, `None`
s'il n'y en a pas) et `fusion` `{entites, divergences}` (champs en divergence) ou `None` ; sans `sources:`, rien
ne change ; `tests/test_bilan_multi_source.py` (10), `docs/essais/bilan-multi-source-2026-12-19.md`.

**Budget par hôte entre cycles de la veille (19/12)** : `wisp recolte veiller --budget FICHIER.json
--plafond HOTE=N` (répétable) tient le même `sources.BudgetVolume` pour toute la commande, partagé entre
les cycles et les recettes ; la passe reçoit `Options(budget=…)` et `sources_ordre` (un candidat par hôte
plafonné que ses `hotes:` reprennent), donc `parcours/pages.py` compte chaque page demandée. Le fichier est
relu avant toute page (`sources.charger_budget`) et écrit dans un `finally` (`sources.sauver_budget`), même
sur un code non nul ; un fichier illisible est refusé avant toute page (code 2, jamais remplacé) comme
`--budget` sans plafond ou un plafond qui ne laisse aucune page. Avant chaque cycle,
`veille.attente_du_budget` / `BudgetVolume.attente_pour` : un hôte à son seuil n'est pas relu, la veille
**attend** sa fenêtre (ligne `budget` au journal, `hote`, `attente_s`, `reprise`, `SIGTERM` la réveille) —
plus prudent que la commande multi-source, qui essaie la source suivante. Aucun plafond par défaut n'est
deviné. Tests `tests/test_budget_veille.py` (25), rapport `docs/essais/budget-veille-2026-12-19.md`.
