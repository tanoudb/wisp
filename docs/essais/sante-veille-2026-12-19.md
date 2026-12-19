# La santé de la veille — `sante.json` à côté du journal (19/12/2026, core, carte `t_b2c5a79a`)

Pièce restante de E2 « planificateur de service » écrite dans `docs/architecture-souveraine-2026-12-09.md`
(« `santé` (dernier cycle, dernier succès) »), après les heures calmes de `wisp recolte veiller` (`t_093b73a8`,
commit `3f35a0c`, fusion `95d8bbf`, rapport `docs/essais/veiller-heures-calmes-2026-12-19.md`).

Avant : `wisp recolte veiller` laissait `veille.jsonl` (une ligne par passe, une ligne `calme` par attente), un
dossier par recette (`etat.sqlite3`, `passe-NNN/resume.json`, `nouveautes.jsonl`…) et son bilan sur l'écran ; un
service qui redémarre (`Restart=always`, systemd) repartait à zéro (cycles numérotés de nouveau 1, compteurs
remis, aucun dernier succès ni dernier arrêt lisible sans relire tout le journal). Pour dire « dernier cycle,
dernier succès (dernière passe code 0), dernier arrêt, depuis quand », il fallait relire tout `veille.jsonl` (et
`etat.sqlite3` pour l'`arret` d'une passe).

## Ce qui change (une chose)

`src/wisp/veille.py` :

- **`SanteVeille`** (`dataclass` gelée, `.en_dict()`) : les huit clés JSON dans l'ordre — `dernier_cycle`,
  `dernier_succes`, `dernier_arret`, `cycles`, `passes`, `alertes`, `calmes`, `depuis`. `dernier_cycle` /
  `dernier_succes` : `{"cycle", "horodatage", "recette", "code", "statut"}` ou `null` ; `dernier_arret` : les mêmes
  plus `"arret"` (le `arret` de la passe : `signe`, `detail`, `adresse`, `statut`, `quand`) ou `null` ;
  `depuis` : l'horodatage de la première écriture. **Jamais une valeur devinée** : sans passe code 0,
  `dernier_succes` est `null` ; sans passe arrêtée sur alerte, `dernier_arret` est `null`.
- **`charger_sante(chemin)`** : `None` si le fichier est absent ; `SanteIllisible` (dit le chemin et le champ) si le
  JSON est invalide, si un champ manque (les huit clés sont exigées), si un type est faux (booléen refusé comme
  entier, `cycle` < 1, `depuis` vide, `dernier_arret` sans objet `arret`…). **`ecrire_sante(chemin, sante)`** :
  fichier temporaire `sante.json.tmp` à côté puis `replace`, comme `sources.sauver_budget` (dossier créé au besoin).
- **`FICHIER_SANTE = "sante.json"`**, **`ConfigurationVeille.sante: Path | None = None`** : sans `sante`, rien ne
  change (aucun fichier, même journal, même bilan).
- **`veiller()`** : quand `config.sante` est donné, la santé est écrite à chaque passe (`noter_la_sante` après la
  ligne du journal, avant l'arrêt éventuel `alerte_site`) et à chaque attente en heures calmes (après la ligne
  `calme`). Le fichier existant est relu au départ (`charger_sante`, illisible : `SanteIllisible` levée avant
  toute passe) et la veille continue : `cycles` repart de la santé (la numérotation du journal continue, `cycle`
  3 après un arrêt à 2), `passes` / `alertes` / `calmes` s'ajoutent, `depuis` et les derniers cycle, succès et
  arrêt restent ; `doit_alerter = cycles > 1` reste donc vrai après un redémarrage. **`--cycles N` et
  `BilanVeille` comptent les cycles de cette commande** (`cycles_max` borné par `cycles - depart_cycles`), donc
  `--cycles 1` après un redémarrage joue un cycle, numéroté 3.

`src/wisp/cli/recolte/veiller.py` : le chemin de la santé est `journal.parent / "sante.json"` (à côté du journal :
`<sortie>/sante.json`, ou `outputs/recoltes/<nom>/sante.json`, ou `outputs/recoltes/veille/sante.json`) ;
`ConfigurationVeille(sante=…)` ; `SanteIllisible` devient `RefusParcours` (« Refus : santé illisible : … », code 2,
avant toute page, aucun dossier écrit). Aucune option nouvelle.

`src/wisp/cli/recolte/etat.py` : **`--sante [FICHIER.json]`** relit la santé **sans la modifier** (sans valeur :
`sante.json` du dossier ; sinon le fichier donné), l'ajoute en clé `sante` avec `--json`, et la dit à l'écran
(`_dire_sante` : dernier cycle, dernier succès, dernier arrêt avec sa cause, compteurs et `depuis`). Fichier absent :
`RefusParcours` « aucune santé de veille dans … (`sante.json` absent) » (code 2) ; illisible : « santé illisible : … »
(code 2), rien n'est imprimé avant le refus. **Sans `--sante`, `wisp recolte etat` ne change pas** (mêmes clés
`--json`, même écran).

`wisp recolte veiller` n'a pas d'option `--essai` (seuls `wisp recolte essayer` et `wisp "<demande>" --essai`
lisent une page) : rien n'écrit de santé par un essai (`tests/test_sante_veille.py` le vérifie sur `recolte essayer`).

Aucun seuil changé, aucune valeur devinée, aucun réseau (faux site local `127.0.0.1` et horloge factice).

## Mesure avant / après

Sonde `ecosysteme-hermes/cache/sante-veille-2026-12-19/sonde.py` (hors dépôt, SSD ; aucun réseau : un faux site
local `127.0.0.1` sert `/liste` — le prix descend de 10 à chaque visite — et `/defi` — 403 + `cf-mitigated: challenge`,
passe arrêtée `arretee`, code 1), sorties `avant.json` (base `95d8bbf`) et `apres.json` (rejouée deux fois, même
résultat sur les 20 vérifications) :

| Mesure | avant (base `95d8bbf`) | après |
|---|---|---|
| `wisp recolte veiller` (2 recettes `catalogue` + `defi`, 2 cycles, `--continuer-sur-alerte`, `--filtre prix<200`, `--sortie`) : journal | 4 lignes : `catalogue` code 0, `defi` code 1 `arretee` (cycles 1 et 2), alerte au cycle 2 (`alertes` 1) ; 28 fichiers dans `--sortie` | **identique** (mêmes 4 lignes, mêmes 8 clés, même bilan `2 cycle(s), 4 passe(s), 1 alerte(s)`) + `sante.json` |
| `--sortie/sante.json` | absent | `dernier_cycle` = cycle 2, `defi`, code 1, `arretee` ; `dernier_succes` = cycle 2, `catalogue`, code 0, `terminee` ; `dernier_arret` = cycle 2, `defi`, `arret` statut 403 cloudflare ; `cycles` 2, `passes` 4, `alertes` 1, `calmes` 0, `depuis` = horodatage de la 1re passe ; aucun `.tmp` laissé |
| `wisp recolte etat catalogue --sortie … --json` (sans `--sante`) | 23 clés (`passe` 2, `statut` `terminee` de la dernière passe seule) | **identique** (mêmes 23 clés, aucune clé `sante`) |
| `wisp recolte etat defi --sortie … --json` (sans `--sante`) | 23 clés ; dernière passe `arretee` et son `arret` (via `etat.sqlite3`), aucun total ni dernier succès | **identique** |
| `wisp recolte etat catalogue --sortie … --sante FICHIER.json` | code 2, `unrecognized arguments: --sante` | code 0 ; écran : `santé : dernier cycle : cycle 2 (…, defi, code 1, arretee)`, `santé : dernier succès : cycle 2 (…, catalogue, code 0, terminee)`, `santé : dernier arrêt : cycle 2 (…) — statut : statut 403 : WAF probable, cloudflare (en-tête cf-mitigated) sur http://127.0.0.1…/defi`, `santé : 2 cycle(s), 4 passe(s), 1 alerte(s), 0 attente(s) en heures calmes depuis 2026-12-19T10:00:00+00:00` ; `--json` ajoute la clé `sante` |
| fichier relu par `--sante` | — | octets identiques avant / après (fichier à mise en forme `indent=4` : jamais réécrit) |
| aucune passe réussie (`defi` seul, 1 cycle) | aucun fichier | `dernier_succes: null`, `dernier_cycle` = cycle 1, `defi`, code 1, `arretee`, `dernier_arret` avec son `arret`, `cycles` 1, `passes` 1 |
| redémarrage (même sortie, `catalogue`, 2 cycles puis 1 cycle avec `--cycles 1`) | journal `[1, 2, 1]` (numérotation remise à 1), bilan `1 cycle(s), 1 passe(s)` | journal `[1, 2, 3]`, bilan `1 cycle(s), 1 passe(s)`, santé : `cycles` 3, `passes` 3, `alertes` 2, `depuis` inchangé, `dernier_cycle` / `dernier_succes` cycle 3 |
| `sante.json` illisible (`{pas du json`) avant `wisp recolte veiller` | code 0, 1 page demandée au site, `veille.jsonl` écrit | code 2 `Refus : santé illisible : … JSON invalide (…)`, **0 requête** au site, `veille.jsonl` absent, fichier inchangé |
| `wisp recolte etat <nom> --sante` sans fichier | code 2, `unrecognized arguments: --sante` | code 2 `Refus : aucune santé de veille dans …/sante.json (`sante.json` absent)`, rien sur la sortie |
| `wisp recolte etat <nom>` sans `--sante` (écran) | `Récolte catalogue` … `passe 2 · terminee` | **identique**, aucune ligne `santé` |

Total de la sonde : **avant 14 vérifications (le fichier absent en saute 6), 8 manquements** (code 1) → **après
20 vérifications, 0 manquement** (code 0, rejoué deux fois de suite : même résultat).

## Tests et vérification

- `tests/test_sante_veille.py` (**23 tests**) : écriture atomique (remplacement refusé : l'ancien reste entier, aucun
  `.tmp`), relecture, absent → `None`, huit cas illisibles (JSON invalide, liste, `{}` champ manquant, `cycles` texte,
  `cycles` booléen, `cycle` 0, `dernier_arret` sans `arret`, `depuis` vide) ; `veiller` : 2 cycles sur 2 recettes dont
  une passe arrêtée sur alerte — santé lue au début de chaque passe (absente à la 1re, puis la précédente), dernier
  cycle, dernier succès, dernier arrêt, compteurs, `depuis` ; aucune passe réussie → `dernier_succes` `null` ;
  redémarrage (numérotation continue, `depuis` inchangé, compteurs cumulés, `--cycles 1` = 1 cycle) ; santé illisible
  → `SanteIllisible` avant toute passe (fichier inchangé, aucune passe) ; sans `sante` aucun fichier ; attente en heures
  calmes : santé écrite dès l'attente (`calmes` 1, `depuis` = heure de la plage) ; CLI : `veiller` bout en bout (écran,
  journal et bilan inchangés, `sante.json`), `etat` avec et sans `--sante` (écran, `--json`, `--sante FICHIER.json`
  jamais réécrit), santé illisible (code 2, 0 requête), fichier absent (code 2), fichier illisible (code 2), `recolte
  essayer` sans santé.
- **Dix-sept mutations** rétablies une à une (`ecosysteme-hermes/cache/sante-veille-2026-12-19/mutations.py`,
  SHA-256 identique avant / après, 60 s au plus par essai : écriture sans temporaire, `dernier_succes` mis à jour même
  sur échec / jamais mis à jour, `dernier_arret` jamais mis, `depuis` réécrit, numérotation du journal repart à 1,
  compteurs non cumulés, `cycles_max` en cumulé, santé non relue au départ, champs manquants acceptés, booléen
  accepté, `dernier_arret` sans `arret`, attente calme sans santé, santé non écrite à chaque passe, CLI sans refus
  code 2, `etat --sante` absent ignoré, dernier succès non dit) : **17 / 17 tuées**, 0 survivante.
- `ruff check`, `ruff format --check` (183 fichiers), `pyright` : 0 erreur.
- Tests voisins (`test_heures_calmes.py`, `test_veille.py`, `test_veille_navigateur.py`, `test_cli.py`,
  `test_cli_demande.py`, `test_deploiement_linux.py`, `test_parcours_etat.py`, `test_robots_proxy_et_etat.py`) : **162
  verts** (12,3 s, `-n 8`).
- Suite complète `-n 12` (temporaires sur le SSD, 13 min 52) : **4 241 passés, 0 échec**.

## Limites

- `dernier_arret` est la dernière passe dont le `arret` n'est pas nul (passe `arretee` d'un moteur HTTP ou navigateur) :
  un arrêt de la **commande** (`BilanVeille.arret` : `trouve`, `interrompue`, `alerte_site`) n'est pas dans le
  fichier ; `dernier_cycle` (`statut`) et le journal le disent quand même.
- Un arrêt de la commande (SIGTERM, `--arreter-au-trouve`) après la dernière passe laisse la santé de cette dernière
  passe : elle est écrite à chaque passe, jamais au moment de la sortie.
- `--cycles N` compte les cycles de cette commande ; les compteurs de la santé sont cumulés depuis la première
  écriture. Un `--cycles N` plus petit que les cycles déjà comptés ne joue aucun cycle.
- `sante.json` est un seul fichier par journal : avec plusieurs recettes, `wisp recolte etat <recette> --sante` sans
  valeur cherche `<dossier de la recette>/sante.json` et ne le trouve pas (les dossiers sont `<sortie>/<recette>`) :
  donner `--sante <sortie>/sante.json` (multi-recettes seulement ; une seule recette l'a dans son dossier).
- Un fichier `sante.json` illisible fait refuser la commande (code 2) et `etat --sante` : le dire, jamais l'ignorer ;
  il n'est jamais réécrit par une lecture ni par un refus. Le retirer ou le corriger, puis relancer.
- La santé n'est pas un tableau de bord : pas de durée par cycle, pas d'historique (le journal `veille.jsonl` reste
  l'historique). Aucun essai réel : faux site local et horloge factice seulement.

## Intégration dans `hermes-dev`

Fusion `--no-ff` de `wt/t_b2c5a79a` sur `hermes-dev` (`dd8bf01`, après le moteur anti-WAF `8116917` et les
corrections SSRF) : **un seul conflit**, `src/wisp/veille.py` — `8116917` avait retiré `HeuresCalmes`,
`analyser_heures_calmes`, `est_en_heures_calmes`, `fin_des_heures_calmes` et `BilanVeille.calmes` de
`veille.py`. **Résolution = union** : les heures calmes et la santé de cette carte (`SanteVeille`,
`charger_sante`, `ecrire_sante`, `ConfigurationVeille.sante`, `--sante` sur `recolte etat`) restent, et les
ajouts anti-WAF (`diff_structures`, `precheck_conditionnel`, `hacher_contenu`, `ConfigurationVeille.cle_diff`,
`url_precheck`) sont gardés. Le **court-circuit par hash** n'agit que si `cle_diff` est donné : sans lui, la
liste des nouveautés lue par `lire_nouveautes` n'est pas remplacée par un diff (les alertes restent celles de
la recette : `test_veiller_sante_deux_cycles_dont_une_passe_en_alerte` attend 1 alerte, le hash seul en donnait 0) ;
`url_precheck` nul par défaut : sans option, rien ne change. Aucun test de cette carte modifié.
`ruff check`, `ruff format --check`, `pyright` (fichier) : 0 erreur ; les 9 fichiers voisins ci-dessus :
**185 verts** (9,9 s, `-n 8`) ; suite complète `-n 12` (temporaires sur le SSD, 12 min 51, copie détachée sans
les fichiers non suivis du dossier principal) : **4 226 passés, 17 échecs, 1 erreur, 1 sauté** — **aucun échec de
cette carte** : `8116917` (anti-WAF) casse `test_entetes_post.py` (5 : en-têtes de recette `x-langue` perdus
par `_envoyer`), `test_entetes_post_plan.py` (1), `test_options_connexion.py` (1 : `impersonate`), 
`test_furtivite_entetes.py` (1 : WebGPU), `test_appels_observes.py` (1 : POST sans corps) et `test_types.py`
(1 : 21 erreurs pyright dans `masse.py` et `defis/datadome_*`) ; `dd8bf01` casse `test_reel_vinted.py`
(3 échecs + 1 erreur : `async def` sans greffon pytest-asyncio) ; `test_cli_mission.py` (3) et `test_mission.py`
(1) venaient de `wisp.catalogue`, non suivi dans le dossier principal (copié dans la copie : ils passent, 77
verts avec les 3 autres fichiers) ; sur `95d8bbf` les 5 fichiers en cause (`test_options_connexion.py`,
`test_entetes_post.py`, `test_entetes_post_plan.py`, `test_furtivite_entetes.py`, `test_appels_observes.py`) :
**66 verts** ; sur `8116917` les 3 qui n'importent pas `cli` : **3 échecs** ; sur `dd8bf01` seul :
`ImportError: cannot import name 'HeuresCalmes'` (que cette fusion répare).
