# Le bilan de qualité de la commande multi-source (`<sortie>/resume.json`) (19/12/2026, core, carte `t_2f164138`)

Suite du reste écrit de `docs/conception-multi-source-2026-12-08.md` (§ 5 et § 7), de
`docs/architecture-souveraine-2026-12-09.md` (E3), de `docs/objectif-wisp-2026-12-09.md` (J3) et de
`docs/architecture-wisp-ultimate-2026-12-10.md` (P5), après la recette qui déclare `sources:`
(`t_a677a29d`, `docs/essais/sources-recette-2026-12-19.md`) et le budget gardé entre deux commandes
(`t_fb679fb4`, `docs/essais/budget-recette-2026-12-19.md`).

Avant : une commande multi-source écrivait une passe par source dans `<sortie>/<nom>/passe-NNN/`
(`resume.json`, `qualite.csv`, `rapport.md`) et le recoupement dans `<sortie>/fusion/`
(`fusion.jsonl`, `divergences.md`) ; **aucun bilan de qualité ne réunissait les sources à la racine de
`--sortie`** (aucun `resume.json` à la racine). Aucun seuil, aucune valeur, aucun réseau changé.

## Ce qui change (une chose)

`src/wisp/boucle.py` :

- `_derniere_passe_de_source(dossier_source)` : le `resume.json` de la **dernière** passe écrite de la
  source (`<sortie>/<nom>/passe-NNN/resume.json`, numéro lu comme un entier : 10 après 9), ou `None`
  s'il n'y en a pas (aucune passe écrite : source laissée à son seuil dès le début ou refusée avant
  le site ; fichier absent ou illisible ; JSON qui n'est pas un objet). Jamais une valeur devinée.
- `_bilan_de_la_commande(sortie, plan, bilan, resultats, fusion)` : `sources` est une ligne par source
  de `bilan.essais` (l'ordre de `selectionner`) — `nom`, `hote` (l'hôte **déclaré** de la source),
  `code` (le code de sortie de sa passe), `retenue` (vrai/faux), `raison` (celle de
  `multisource.decrire` : `réussi`, `à son seuil, laissée (2 pages)`, `page de défi (cloudflare)`,
  `aucune donnée`, `hôte déclaré … hors des hôtes de sa recette`…), `pages` demandées,
  `enregistrements` et `qualite` **relus dans le `resume.json` de la dernière passe de la source**
  (`None` s'il n'y en a pas : aucune ligne recopiée à la main) —, et `fusion` :
  `{"entites", "divergences"}` (entités recoupées, champs en divergence : la somme des
  `Fusion.divergences`), ou `None` s'il n'y a rien à recouper (moins de deux sources retenues, ou
  moins de deux sources qui ont rendu des données).
  - `pages` : `pages.faites` du `resume.json` de la dernière passe s'il existe (un entier, pas un
    booléen) ; sinon les pages demandées rendues par le lanceur (`ResultatSource.requetes`) ; 0 pour une
    source qui n'a pas été lancée.
  - `enregistrements` : celui du `resume.json` de la dernière passe (`{"annonces": N}`), `None` sans
    passe écrite.
  - `qualite` : le dict `qualite` du `resume.json` de la dernière passe (verdict et chiffres),
    `None` s'il n'y en a pas (ou s'il n'est pas un objet).
- `_ecrire_bilan_de_la_commande(...)` : écrit `<sortie>/resume.json` (JSON lisible, `indent=2`,
    `ensure_ascii=False`), dossier créé au besoin. Appelé par `lancer_sources` à chaque fin : après le
    recoupement (`fusion` rempli), sans source retenue (code 1), avec une seule source retenue
    (`fusion` `None`), avec une seule source qui a rendu des données (`fusion` `None`), et quand aucune
    source ne couvre les champs demandés (`sources: []`, `fusion: None`). Aucun message d'écran
    nouveau : les lignes existantes ne changent pas.
- `cli/recolte/lancer.py` n'est pas modifié : il transmettait déjà `dossier_base` (la racine de
  `--sortie`, ou `outputs/recoltes/<nom>`) comme `sortie` de `lancer_sources`.

Sans `sources:` (récolte d'une seule recette), rien ne change : aucun `resume.json` à la racine de
`--sortie` ; `resume.json` de chaque passe par source, `--essai`, `--budget`, les plafonds, seuils et
messages restent tels quels. Le bilan de la commande n'est lu par aucun lecteur existant (`wisp recolte
etat` lit `<dossier>/etat.sqlite3` et `passe-NNN/resume.json` ; `qualite.volumes_precedents` lit
`<racine>/passe-NNN/resume.json` sous le dossier de la source) : ces lecteurs lisent toujours pareil.

## Mesure avant / après

Sonde `ecosysteme-hermes/cache/bilan-multi-source-2026-12-19/sonde.py` (hors dépôt, SSD ; aucun
réseau : deux faux sites locaux `a.localhost` et `b.localhost` de `tests/site_factice.py`, la boucle
locale), sorties `avant.json` et `apres.json` dans le même dossier (≈ 6 s par sonde) :

| Mesure | avant (HEAD, `401ba89`) | après |
|---|---|---|
| deux sources ouvertes : contenu de `<sortie>` | `a`, `b`, `fusion` — aucun `resume.json` à la racine | `a`, `b`, `fusion`, **`resume.json`** |
| deux sources ouvertes (prix de `REF-001` diffère sur `b`) : `sources` du bilan | — (aucun fichier) | `a` puis `b` (ordre de `selectionner`) : `hote` `a.localhost` / `b.localhost`, `code` 0, `retenue` vrai, `raison` `réussi`, `pages` 6, `enregistrements` `{"annonces": 4}`, `qualite.verdict` `ACCEPTÉ` (relus dans `passe-001/resume.json`, mêmes dicts) |
| idem : `fusion` du bilan | — | `{"entites": 4, "divergences": 5}` = relu dans `fusion.jsonl` (4 entités, 5 champs en divergence : `_vu_le` des 4 + `prix` de `REF-001` ; l'écran dit `4 avec divergence(s)`) |
| source `a` arrêtée sur son seuil (`plafond` 3, 2 pages) : ligne `a` | — | `code` 1, `retenue` faux, `raison` `à son seuil, laissée (2 pages)`, `pages` 2, `enregistrements` `{"annonces": 1}`, `qualite` lue dans `passe-001/resume.json` (`statut` `budget`, `ACCEPTÉ`) ; `b` retenue (6 pages), `fusion` `null` ; `<sortie>` : `a`, `b`, `resume.json` |
| aucune source retenue (défi sur les fiches) : code 1 | code 1 ; racine `a`, `b` — aucun bilan | code 1 ; racine `a`, `b`, **`resume.json`** : `a` et `b` `code` 1, `retenue` faux, `raison` `page de défi (cloudflare)`, `pages` 1, `enregistrements` `{}`, `qualite` lue dans leurs passes (`ACCEPTÉ`) ; `fusion` `null` |
| `a` au seuil **dès le début** (2e commande avec `--budget`) : ligne `a` | — | `<sortie-2>` : `b`, `resume.json` (aucune passe de `a`) ; ligne `a` : `code` 0, `retenue` faux, `raison` `à son seuil, laissée`, `pages` 0, `enregistrements` `null`, `qualite` `null` ; `b` retenue (6 pages, `{"annonces": 4}`, `ACCEPTÉ`) |
| source refusée avant le site (`hôte déclaré autre.localhost hors des hôtes de sa recette`) | racine `b` | racine `b`, `resume.json` ; ligne `a` : `hote` `autre.localhost`, `code` 1, `retenue` faux, `raison` `hôte déclaré autre.localhost hors des hôtes de sa recette`, `pages` 0, `enregistrements` `null`, `qualite` `null` ; `b` retenue ; `fusion` `null` |
| recette sans `sources:` | racine `etat.sqlite3`, `passe-001`, `verrou` ; aucun `resume.json` | **idem** (aucun `resume.json` à la racine) |
| `wisp recolte etat b --sortie <sortie>/b --json` après la commande multi-source | code 0, `passe` 1, `statut` `terminee`, 6 pages, `{"annonces": 4}` | **idem** |
| `qualite.volumes_precedents(<sortie>/b, 2)` | `{"annonces": 4}` | **idem** (`<sortie>/a` aussi) |
| `wisp recolte lancer` multi-source : lignes et code | identiques (`a : code 0 (réussi)`, `b : code 0 (réussi)`, `Fusion : 4 entité(s), 4 avec divergence(s)`, code 0) | **identiques** (seul `resume.json` s'ajoute à la racine) |

## Tests et vérification

- `tests/test_bilan_multi_source.py` (neuf, **10 tests**) : deux sources retenues → une ligne par
  source dans l'ordre de `selectionner`, clés exactes (`nom`, `hote`, `code`, `retenue`, `raison`,
  `pages`, `enregistrements`, `qualite`), `pages` = `pages.faites` = pages demandées sur le site,
  `enregistrements` = `{"annonces": 4}`, `qualite` égal au dict du `passe-001/resume.json`,
  `fusion` = `{entites, divergences}` relu dans `fusion.jsonl` (4 entités, 5 champs, `REF-001` `prix`
  en divergence) ; source `a` arrêtée sur son seuil → `code` 1, `retenue` faux, raison `à son seuil,
  laissée (2 pages)`, `pages` 2, `enregistrements` `{"annonces": 1}`, `qualite` relue, `fusion`
  `null` et aucun dossier `fusion` ; aucune source retenue → code 1, bilan écrit, deux lignes
  `page de défi (cloudflare)`, `pages` 1, `enregistrements` `{}`, `qualite` relue, `fusion` `null` ;
  `a` au seuil dès le début (2e commande `--budget`) → aucune passe de `a`, ligne `à son seuil,
  laissée`, `pages` 0, `enregistrements` `null`, `qualite` `null` ; source refusée avant le site →
  ligne `hôte déclaré autre.localhost hors des hôtes de sa recette`, `pages` 0, `null`, `null` ;
  recette sans `sources:` → racine inchangée, aucun `resume.json` à la racine ; lecteurs existants
  (`recolte etat`, `volumes_precedents`) toujours verts ; `lancer_sources` avec un faux lanceur sans
  passe → `pages` = pages demandées rendues par le lanceur (3 et 2), `enregistrements` et `qualite`
  `null`, `fusion` `{"entites": 1, "divergences": 1}` ; aucune source qui couvre les champs →
  `{"sources": [], "fusion": null}` ; `_derniere_passe_de_source` → la dernière par son numéro (10
  après 9 et 2), `None` sur un JSON illisible ou une dernière passe sans `resume.json`.
- **Onze mutations** rétablies une à une (`ecosysteme-hermes/cache/bilan-multi-source-2026-12-19/mutations.py`,
  SHA-256 de `src/wisp/boucle.py` identique avant / après : `27b50711…` ; 11 / 11 tuées) : ordre des
  sources inversé (1 échec), `retenue` toujours vrai (1), `pages` toujours 0 (1), `qualite` jamais
  relue (1), `enregistrements` `{}` au lieu de `null` sans passe (1), `raison` du message du lanceur
  au lieu de `réussi` (1), `fusion.divergences` = entités avec divergence (4) au lieu des champs (5)
  (1), bilan non écrit sans source retenue (1), bilan non écrit quand aucune source ne couvre les
  champs (1), `pages` 0 au lieu des pages du lanceur sans passe (1), première passe au lieu de la
  dernière (1) : **11 / 11 tuées**, 0 survivante.
- Tests touchés (`-n 6`, 7,5 s) : `test_bilan_multi_source.py`, `test_multisource_recolte.py`,
  `test_budget_recette.py`, `test_multisource.py`, `test_recettes_sources.py`,
  `test_budget_parcours.py`, `test_budget_persistant.py`, `test_recolter_sources.py`,
  `test_boucle.py`, `test_qualite.py`, `test_qualite_recolte.py`, `test_documents_decision.py` :
  **177 verts** (0 échec).
- `ruff check`, `ruff format --check` (516 fichiers), `pyright` : 0 erreur.
- Suite complète `-n 12` (temporaires sur le SSD, `PYTEST_DEBUG_TEMPROOT="/Volumes/ssd 1 to /caches/tmp-tests"`,
  16 min 07) : **4 186 passés, 0 échec**.

## Limites

- Une source au seuil **dès le début** ou refusée **avant le site** n'a aucune passe écrite dans
  cette sortie : sa ligne du bilan a `pages` 0, `enregistrements` `null` et `qualite` `null` (aucune
  valeur reprise d'une passe d'une autre commande, même dans le même dossier de sortie : la passe
  lue est celle de ce dossier de source, pas plus).
- `fusion.divergences` compte les **champs** en divergence (la somme des `Fusion.divergences`, comme
  « champs en divergence » du rapport de fusion) ; la ligne d'écran `Fusion : N entité(s), M avec
  divergence(s)` compte les entités qui en ont au moins une : deux nombres différents (5 et 4 dans la
  sonde), chacun dit à sa place.
- La ligne d'une source retenue porte `enregistrements` et `qualite` relus dans le `resume.json` de la
  dernière passe, pas ceux des exports relus par `lancer` (pour un verdict `BLOQUÉ`, la passe n'a pas
  écrit de données mais `enregistrements` et `qualite` restent ceux de sa passe, dits par son verdict).
- Le bilan de la commande n'est pas lu par `wisp recolte etat` (il lit la dernière passe d'une seule
  récolte, sous `<dossier>/passe-NNN/`) : hors périmètre de cette carte, aucune sortie de `etat` ne
  change.
- Aucun essai réel sur un site : la sonde et les tests utilisent deux faux sites locaux
  (`tests/site_factice.py`), aucun réseau.
