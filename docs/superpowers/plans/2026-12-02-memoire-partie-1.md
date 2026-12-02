# Partie 1 — La mémoire, jeu de données évolutif : plan d'implémentation

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** donner à Wisp une mémoire des sites fiable, isolable et exploitable scientifiquement (épisodes versionnés,
qualité contrôlée, instantanés, suppressions propagées, métriques et juge), plus deux règles simples qui s'en servent
(cran de départ, ralentissement) et un arrêt sur refus explicite d'accès hors de toute décision apprise.

**Ordre d'exécution :** tâches 2, 1, 3 à 10, 13, 11, 12.

**Architecture:** un paquet `wisp.memoire` (schéma, projection, base SQLite, écrivain non bloquant, qualité,
instantanés, faits dérivés, règles) , un paquet `wisp.ia` (objectifs, métriques, prédicteurs témoins, juge) et un paquet
`wisp.encodeurs` (contrat d'encodeur, encodeur classique de référence, registre), sans aucun modèle appris ni
encodeur neuronal. Les producteurs (moteur `auto`, parcours) écrivent des épisodes par une interface qui ne lève jamais
d'exception. Les gardes (`wisp.gardes`) restent hors de la mémoire et de tout modèle.

**Tech Stack:** Python 3.12, `uv`, SQLite (module standard), pytest ; aucune dépendance nouvelle (NumPy interdit ici :
les métriques tiennent en code pur).

**Spec:** `docs/superpowers/specs/2026-12-02-ia-wisp-design.md` (version 3), § 5, § 6, § 7, § 8, § 8 bis et § 12. Les § 9 à
§ 11 (bandit, modèle du monde, langage) sont **hors de ce plan**.

## Global Constraints
- Aucun bandit, aucun modèle du monde, aucun modèle appris, aucun encodeur neuronal : seulement les prédicteurs
  témoins de la tâche 1 (fréquences) et l'encodeur classique de la tâche 13.
- `wisp.encodeurs` et `wisp.ia` n'importent aucun module du moteur ; `wisp.gardes` n'importe ni `wisp.encodeurs` ni
  `wisp.ia` (tâche 13).
- Aucun nom d'autre projet ni numéro de décision extérieur dans le dépôt (contrôle des noms interdits vide : la commande est dans le brief de l’exécutant).
- La mémoire ne contient **aucun** texte de page, valeur de requête d'URL, en-tête brut ni donnée personnelle.
- La mémoire ne peut ni bloquer, ni ralentir de plus de 5 ms par page, ni arrêter une récolte.
- Les règles de mémoire ne font que choisir le cran de départ et **ralentir** (multiplicateur ≥ 1) ; elles ne touchent
  à aucune garde (spec § 6).
- Enregistrement actif par défaut ; règles actives seulement avec `--cerveau` ou `cerveau: true` ; priorité ligne de
  commande > recette > défaut ; `--sans-cerveau` et `--sans-memoire`.
- Tests sans réseau ; essais réels limités au faux site, aux sites d'entraînement déjà utilisés (toscrape,
  scrapethissite) et au laboratoire local.
- Aucun chiffre théorique présenté comme une performance : tout résultat cite l'instantané, le commit, la graine et le
  nombre de répétitions.
- Commits petits, en français.

## Review Focus
1. **Deux processus écrivent la même mémoire** (gestionnaire d'identités, deux récoltes en parallèle) : aucune perte
   silencieuse, aucun doublon, aucun blocage de plus de 50 ms → test dans la tâche 3.
2. **Récolte tuée net** (Ctrl-C, panne de courant) : la trajectoire est signalée incomplète, jamais comptée comme
   réussie, et la base reste lisible → test dans la tâche 5.
3. **Mission sensible reprise sans `--sensible`** : la reprise retrouve le mode depuis l'état et le dit ; rien n'est
   écrit dans la mémoire partagée → test dans la tâche 6.
4. **`oublier` sur un hôte présent dans un instantané déjà utilisé** : l'instantané est réécrit, son ancienne empreinte
   marquée obsolète, chaque modèle de la lignée marqué `a_reentrainer` → test dans la tâche 7.
5. **Le faux site se met à refuser en 401 au milieu d'une passe avec règles de mémoire actives qui proposent un cran
   plus haut** : arrêt de l'hôte, aucune montée → test dans la tâche 9.

---

### Task 1: Objectifs, métriques, prédicteurs témoins, juge

**Files:**
- Create: `docs/ia/objectifs-et-metriques.md`, `src/wisp/ia/__init__.py`, `src/wisp/ia/metriques.py`,
  `src/wisp/ia/temoins.py`, `src/wisp/ia/juge.py`
- Test: `tests/test_ia_metriques.py`, `tests/test_ia_juge.py`

**Interfaces:**
- Produces:
  - `metriques.perte_log(probas: Sequence[Mapping[str, float]], issues: Sequence[str]) -> float` (probabilité bornée à
    `[1e-6, 1 − 1e-6]`, moyenne de −ln p(issue)) ;
  - `metriques.brier(probas, issues) -> float` (multiclasse, somme sur les issues de `ISSUES`) ;
  - `metriques.calibration(probas, issues, issue: str, tranches: int = 10) -> Calibration` (`Calibration` =
    dataclass `ece: float`, `points: list[tuple[float, float, int]]` (proba moyenne, fréquence observée, effectif)) ;
  - `metriques.psi(reference: Sequence[float], courant: Sequence[float], tranches: int = 10) -> float` (tranches par
    quantiles de la référence, epsilon 1e-4 dans les cases vides) ;
  - `metriques.wilson(succes: int, total: int, z: float = 1.96) -> tuple[float, float]` ;
  - `metriques.oubli(avant: float, apres: float, plus_haut_est_mieux: bool) -> float` (dégradation ≥ 0, 0 sinon) ;
  - `temoins.FrequenceGlobale` et `temoins.FrequenceHote` : `entrainer(episodes: Iterable[Episode]) -> None`,
    `predire(episode: Episode) -> dict[str, float]` (lissage de Laplace α = 1 ; `FrequenceHote` retombe sur la
    fréquence globale pour un hôte inconnu) ;
  - `juge.evaluer(predicteur, episodes_eval: Sequence[Episode]) -> RapportJuge` (`perte_log`, `brier`,
    `ece_par_issue`, `effectif`, `hotes`) ; le juge ne reçoit jamais les épisodes d'entraînement.
- Consumes: `Episode`, `ISSUES` (tâche 2 : **faire la tâche 2 avant la tâche 1**).

`docs/ia/objectifs-et-metriques.md` fixe, **avant toute mesure** :
- la fonction objectif d'une décision future : maximiser `J = enregistrements_valides − 0,01 × requêtes − 0,001 ×
  secondes`, sous gardes dures (aucun terme ne compense une garde) ; ces poids sont des choix initiaux, révisables
  seulement par une nouvelle version du document ;
- les métriques de la partie 1 : M1 montées de cran inutiles (montée depuis un cran que la vérité du banc donne
  perdant), M2 requêtes avant le premier enregistrement (médiane, 5 répétitions), M3 taux de pages réussies avec
  intervalle de Wilson, M4 coût (requêtes, secondes, octets), M5 enregistrements identiques avec et sans mémoire ;
- les métriques de prédiction (perte logarithmique, Brier, ECE à 10 tranches), de dérive (PSI : < 0,1 stable,
  0,1 à 0,25 à surveiller, > 0,25 dérive ; taux d'issue par hôte hors de l'intervalle de Wilson de la période de
  référence) et d'oubli (dégradation sur l'instantané d'évaluation ancien après un nouvel entraînement) ;
- le protocole : séparation entraînement et évaluation par hôte **et** par période, comparaison obligatoire aux règles
  fixes et aux témoins, critères écrits avant la mesure.

- [x] **Step 1: Write the failing tests** — `test_perte_log_uniforme_vaut_ln2` (deux issues à 0,5 : `ln 2` à 1e-9),
  `test_brier_parfait_vaut_zero`, `test_ece_predicteur_parfaitement_calibre_proche_de_zero` (10 000 tirages graine 7,
  ECE < 0,02), `test_ece_predicteur_trop_confiant_detecte` (ECE > 0,2), `test_psi_identique_vaut_zero`,
  `test_psi_decalage_connu_superieur_a_0_25`, `test_wilson_10_sur_10_borne_basse_0_722` (à 1e-3),
  `test_oubli_positif_quand_la_perte_monte`, `test_frequence_hote_inconnu_retombe_sur_globale`,
  `test_juge_refuse_un_episode_vu_a_l_entrainement` (ValueError si un `id` d'évaluation est dans l'entraînement),
  `test_oubli_catastrophique_detecte_sur_temoin_fenetre` (un `FrequenceHote` entraîné sur la période A puis seulement
  sur la période B, où l'hôte a changé de comportement, se dégrade sur A : `oubli > 0`, et le rapport le dit).
- [x] **Step 2: Run** `uv run pytest tests/test_ia_metriques.py tests/test_ia_juge.py -q` → FAIL (modules absents).
- [x] **Step 3: Implement** the functions and classes above; the document `docs/ia/objectifs-et-metriques.md`.
- [x] **Step 4: Run** the same command → PASS.
- [x] **Step 5: Commit** — `git commit -m "IA : objectifs et métriques écrits avant la mesure, témoins de fréquence, juge"`.

### Task 2: Schéma des épisodes et projection en liste blanche

**Files:**
- Create: `src/wisp/memoire/__init__.py`, `src/wisp/memoire/schema.py`, `src/wisp/memoire/projection.py`
- Test: `tests/test_memoire_schema.py`, `tests/test_memoire_projection.py`

**Interfaces:**
- Produces:
  - `schema.VERSION_SCHEMA = 1` ; `ISSUES = ("ok", "bloque", "defi", "limite", "vide", "304", "erreur_reseau")` ;
    `SOURCES = ("reel", "synthetique", "labo", "rejeu")` ; `PARTITION = {"reel": "reel", "synthetique": "banc",
    "labo": "banc", "rejeu": "banc"}` ;
  - `schema.VERSION_OBSERVATION = 1` ; `schema.EXPLICITES_V1: tuple[str, ...]` (bloc explicite, numérique ou énuméré :
    `cran`, `numero_tentative`, `pages_hote_passe`, `defis_hote_passe`, `refus_hote_passe`, `limites_hote_passe`,
    `secondes_depuis_derniere`, `debit_recent_par_min`, `type_page`, `fournisseur` (énuméré, `aucun` par défaut),
    `json_vu`, `api_vue`) ; `schema.STRUCTURELS_V1: tuple[str, ...]` (bloc structurel de la réponse : `statut`,
    `octets_corps`, `ms_total`, `redirections`, `type_contenu` (`html|json|xml|texte|autre|aucun`), `cookies_poses`,
    `ressources_demandees`, `ressources_refusees`, puis `entete_<nom>` (0 ou 1) pour chaque nom de
    `schema.ENTETES_SUIVIS_V1` = (`set-cookie`, `cf-ray`, `server-timing`, `x-cache`, `retry-after`, `etag`,
    `last-modified`, `content-security-policy`, `strict-transport-security`, `vary`, `x-robots-tag`), et
    `balises_<nom>` (compte) pour chaque nom de `schema.BALISES_SUIVIES_V1` = (`script`, `form`, `iframe`, `a`,
    `img`, `noscript`)) ;
  - `schema.Observation` (dataclass figée) : `version: int`, `explicite: dict[str, float | str]`,
    `structurel: dict[str, float | str] | None` (`None` avant toute réponse) ;
  - `schema.Episode` (dataclass figée) : `id: str` (uuid4), `version_schema: int`, `mission: str`, `passe: str`,
    `source: str`, `commit: str`, `empreinte_recette: str`, `hote: str`, `type_page: str`, `identite: str` (alias
    haché, `""` sans identité), `sequence: int`, `adresse_hachee: str`, `tentative: int`,
    `observation_avant: Observation`, `action: str`, `issue: str | None` (`None` = tentative interrompue), `motif: str`
    (code fermé), `cout_ms: int`, `cout_octets: int`, `cout_requetes: int`, `observation_apres: Observation | None`,
    `ecart_s: float | None`, `horodatage: float` ; aucun vecteur encodé n'y figure ;
  - `schema.valider(e: Episode) -> list[str]` (défauts lisibles ; vide si valide) ;
  - `projection.modele_de_chemin(adresse: str) -> str` (hôte normalisé par `hotes.normaliser` + chemin dont chaque
    segment numérique ou de plus de 24 caractères devient `{n}` ou `{x}` ; aucune requête, aucun fragment) ;
  - `projection.hacher(texte: str) -> str` (SHA-256 tronqué à 16 hexadécimaux, sel fixe par installation lu dans
    `outputs/memoire/sel`, créé au premier usage, mode 0600) ;
  - `projection.MOTIFS: frozenset[str]` (codes fermés : `statut_4xx`, `statut_5xx`, `defi_js`, `captcha`,
    `retry_after`, `vide`, `contenu_absent`, `refus_explicite`, `bannissement`, `reseau`, `aucun`) et
    `projection.motif_code(verdict: Verdict) -> str` (jamais le texte du verdict).
- Consumes: `wisp.hotes.normaliser`, `wisp.blocage.Verdict`.

- [x] **Step 1: Write the failing tests** — `test_episode_valide_sans_defaut`, `test_issue_inconnue_refusee`,
  `test_signal_hors_liste_refuse`, `test_structurel_refuse_toute_chaine_hors_vocabulaire`,
  `test_version_observation_inconnue_refusee`, `test_modele_de_chemin_retire_requete_et_chiffres`
  (`https://Ex.fr/annonce/12345?prix=300000#a` → `ex.fr/annonce/{n}`), `test_motif_code_ne_rend_jamais_le_texte`
  (un verdict dont le motif contient `MARQUEUR-7f3a` rend un code de `MOTIFS`), `test_hacher_stable_et_sale`.
- [x] **Step 2: Run** `uv run pytest tests/test_memoire_schema.py tests/test_memoire_projection.py -q` → FAIL.
- [x] **Step 3: Implement** `schema.py` and `projection.py` as above.
- [x] **Step 4: Run** → PASS.
- [x] **Step 5: Commit** — `"Mémoire : schéma des épisodes (version 1) et projection en liste blanche"`.

### Task 3: Base SQLite et écrivain qui ne casse rien

**Files:**
- Create: `src/wisp/memoire/base.py`, `src/wisp/memoire/ecrivain.py`
- Test: `tests/test_memoire_base.py`, `tests/test_memoire_ecrivain.py`

**Interfaces:**
- Produces:
  - `base.ouvrir(chemin: Path, lecture_seule: bool = False) -> sqlite3.Connection` (WAL, `busy_timeout` 50 ms ;
    lecture seule par l'URI `mode=ro`) ; tables `episodes_reel`, `episodes_banc` (même colonnes, `id` clé primaire,
    unicité `(passe, adresse_hachee, tentative)`), `passes` (`passe`, `mission`, `debut`, `fin` nullable, `sensible`),
    `suppressions` (portée, valeur, date, nombre), `instantanes` (nom, version, empreinte, statut `valide|obsolete`),
    `lignee` (instantané, version, type de composant `encodeur|modele`, nom, version du composant, statut
    `a_jour|a_reentrainer`) ; `meta(version_schema)` ;
  - `base.inserer(con, episodes: Sequence[Episode]) -> int` (partition par `PARTITION[source]`, doublons ignorés et
    comptés) ;
  - `ecrivain.Ecrivain(chemin: Path, capacite: int = 10_000)` : `noter(e: Episode) -> None` (jamais d'exception, jamais
    plus de 1 ms), `debut_passe(passe, mission, sensible) / fin_passe(passe)`, `fermer(delai_s: float = 2.0) -> Bilan`
    (`Bilan` : `ecrits`, `doublons`, `perdus`, `alertes: list[str]`) ; file pleine → le plus ancien épisode est perdu et
    compté ; base illisible ou disque plein → épisodes perdus, comptés, une alerte, aucune exception.
- Consumes: `Episode`, `valider`, `PARTITION`.

- [x] **Step 1: Write the failing tests** — `test_partition_reel_et_banc_separees`, `test_doublon_ignore_et_compte`,
  `test_lecture_seule_refuse_toute_ecriture`, `test_noter_ne_leve_jamais_sur_base_corrompue` (fichier rempli d'octets
  aléatoires), `test_disque_plein_simule_compte_les_pertes` (`sqlite3.OperationalError("database or disk is full")`
  injectée), `test_verrou_tenu_par_un_autre_processus_aucun_blocage` (un processus `spawn` tient une transaction 2 s ;
  `noter` rend la main en moins de 1 ms, la récolte simulée ne ralentit pas de plus de 5 ms par page),
  `test_deux_processus_ecrivent_sans_perte_ni_doublon` (2 × 5 000 épisodes → 10 000 en base),
  `test_file_pleine_perd_le_plus_ancien_et_le_dit`.
- [x] **Step 2: Run** `uv run pytest tests/test_memoire_base.py tests/test_memoire_ecrivain.py -q` → FAIL.
- [x] **Step 3: Implement** `base.py` (DDL above) and `ecrivain.py` (file `queue.Queue` bornée + fil d'écriture
  démon, insertion par lots de 200 ou toutes les 0,5 s).
- [x] **Step 4: Run** → PASS.
- [x] **Step 5: Commit** — `"Mémoire : base SQLite partitionnée (réel, banc) et écrivain non bloquant"`.

### Task 4: Les producteurs écrivent des tentatives

**Files:**
- Create: `src/wisp/memoire/producteur.py`
- Modify: `src/wisp/escalade.py` (`MoteurAuto.lire` : une tentative par cran essayé), `src/wisp/parcours.py`
  (`_lire_une` pour les moteurs autres qu'`auto` ; début et fin de passe), `src/wisp/cli.py` (options
  `--sans-memoire`, `--source {reel,synthetique,labo,rejeu}`)
- Test: `tests/test_memoire_producteur.py`

**Interfaces:**
- Produces: `producteur.Producteur(ecrivain: Ecrivain | None, mission: str, passe: str, source: str, commit: str,
  empreinte_recette: str)` : `observation(hote: str, type_page: str, cran: str, tentative: int) -> Observation`
  (bloc explicite), `tentative(adresse, type_page, cran, tentative, observation_avant, verdict, reponse, debut, fin) ->
  None` (calcule `observation_apres` avec le bloc structurel, `ecart_s`, `sequence` par couple identité-hôte) ; `Producteur(None, …)` ne fait rien
  (`--sans-memoire`). `producteur.structurel(reponse: Reponse, ressources: Sequence | None) -> dict` calcule le bloc
  structurel (comptes de balises par une recherche bornée aux 512 premiers kilo-octets, sans arbre DOM). Source par défaut : `synthetique` si l'hôte est local (`127.0.0.1`, `localhost`, `::1`), sinon
  `reel` ; `--source` l'impose.
- Consumes: `Ecrivain`, `Episode`, `projection.*`.

- [x] **Step 1: Write the failing tests** — `test_auto_ecrit_une_tentative_par_cran` (faux moteur : `rapide` bloqué
  puis `navigateur` ok → 2 épisodes, tentatives 1 et 2, même `adresse_hachee`), `test_observation_avant_figee_avant_l_action`,
  `test_observation_apres_et_ecart_renseignes`, `test_bloc_structurel_sans_texte` (page du faux site : seulement des
  nombres et des énumérations du vocabulaire), `test_bloc_structurel_moins_de_2_ms` (page HTML de 200 ko, médiane de
  50 calculs < 2 ms), `test_sequence_croissante_par_identite_et_hote`,
  `test_sans_memoire_aucun_fichier_cree`, `test_source_locale_synthetique_par_defaut`,
  `test_marqueurs_absents_de_la_base` (le faux site place `MARQUEUR-7f3a` dans le corps, une valeur de requête, une clé
  JSON, un en-tête et le titre ; après une récolte, aucun octet de la base ne le contient),
  `test_panne_memoire_ne_change_pas_la_recolte` (écrivain qui lève à chaque appel : mêmes enregistrements, mêmes
  requêtes).
- [x] **Step 2: Run** `uv run pytest tests/test_memoire_producteur.py -q` → FAIL.
- [x] **Step 3: Implement** `producteur.py` and the two call sites; the call is wrapped so that no exception reaches
  the engine, and it sits **outside** the network-retry `try` of `_lire_une`.
- [x] **Step 4: Run** the file, then `uv run pytest -q -m "not integration"` → PASS.
- [x] **Step 5: Commit** — `"Mémoire : le moteur auto et le parcours notent chaque tentative"`.

### Task 5: Qualité du jeu de données et trajectoires incomplètes

**Files:**
- Create: `src/wisp/memoire/qualite.py`
- Test: `tests/test_memoire_qualite.py`

**Interfaces:**
- Produces: `qualite.rapport(con, filtres: Filtres) -> RapportQualite` (`Filtres` : dataclass `sources`, `hotes`,
  `depuis`, `jusqu_a`, `missions`) ; `RapportQualite` : `effectifs` (par source, hôte, version de schéma),
  `defauts_schema`, `doublons`, `valeurs_hors_bornes`, `trajectoires_incompletes` (passe sans `fin`, trou de
  `sequence`, tentative à `issue` nulle, chaîne d'une page sans issue finale), `taux_incompletes`, `derive` (PSI par
  signal numérique et taux d'issue par hôte entre la première et la seconde moitié de la période, signalés au-delà des
  seuils de la tâche 1) ; `qualite.ids_incomplets(con, filtres) -> set[str]`.
- Consumes: `metriques.psi`, `metriques.wilson`, `base`.

- [x] **Step 1: Write the failing tests** — `test_passe_sans_fin_marquee_incomplete`, `test_trou_de_sequence_detecte`,
  `test_issue_nulle_detectee`, `test_rapport_compte_par_source_et_version`,
  `test_derive_detectee_quand_un_hote_change_de_comportement` (taux de `defi` 5 % puis 40 % → signalé),
  `test_recolte_tuee_net_donne_trajectoire_incomplete` (processus `spawn` tué par `SIGKILL` en pleine passe : base
  lisible, passe sans `fin`, épisodes de la page en cours marqués incomplets).
- [x] **Step 2: Run** `uv run pytest tests/test_memoire_qualite.py -q` → FAIL.
- [x] **Step 3: Implement** `qualite.py`.
- [x] **Step 4: Run** → PASS.
- [x] **Step 5: Commit** — `"Mémoire : rapport de qualité, trajectoires incomplètes et dérive"`.

### Task 6: Mission sensible

**Files:**
- Modify: `src/wisp/memoire/__init__.py` (`chemins`), `src/wisp/memoire/producteur.py`, `src/wisp/cli.py` (`--sensible [NOM]` sur `recolte lancer | reprendre |
  essayer`, `recette proposer`, `profil`), `src/wisp/etat.py` (mode gardé dans l'état de la passe),
  `src/wisp/gestionnaire.py` (transmis aux processus), `src/wisp/identite.py` (marque `sensible` dans le dossier de
  l'identité)
- Test: `tests/test_memoire_sensible.py`

**Interfaces:**
- Produces: `memoire.chemins(sensible: str | None) -> Chemins` (`partagee: Path` =
  `outputs/memoire/sites.sqlite3` ; `privee: Path | None` = `outputs/memoire/sensible/<identifiant>.sqlite3`) ;
  identifiant = `NOM` ou `sensible-<AAAAMMJJ>-<8 hexadécimaux aléatoires>`.
- Consumes: `Ecrivain`, `base.ouvrir(lecture_seule=True)`.

- [x] **Step 1: Write the failing tests** — `test_sensible_n_ecrit_rien_dans_la_partagee` (empreinte du fichier
  partagé identique avant et après), `test_sensible_ouvre_la_partagee_en_lecture_seule`,
  `test_reprise_retrouve_le_mode_sensible_et_le_dit` (reprise sans l'option),
  `test_gestionnaire_transmet_le_mode_aux_processus`, `test_identite_marquee_sensible`,
  `test_compteurs_d_usure_jamais_verses_a_la_partagee`, `test_deux_missions_sensibles_ne_partagent_pas_de_fichier`.
- [x] **Step 2: Run** `uv run pytest tests/test_memoire_sensible.py -q` → FAIL.
- [x] **Step 3: Implement** the routing above.
- [x] **Step 4: Run** → PASS.
- [x] **Step 5: Commit** — `"Mémoire : mode sensible isolé, gardé à la reprise et transmis aux processus"`.

### Task 7: Instantanés, suppressions propagées, lignée

**Files:**
- Create: `src/wisp/memoire/instantanes.py`
- Test: `tests/test_memoire_instantanes.py`

**Interfaces:**
- Produces:
  - `instantanes.geler(con, nom: str, filtres: Filtres, avec_incompletes: bool = False, racine: Path) -> Manifeste` :
    écrit `outputs/memoire/instantanes/<nom>/episodes.jsonl` (tri par `id`) et `manifeste.json` (`nom`, `version`,
    `filtres`, `effectifs`, `empreinte` SHA-256 du fichier, `version_schema`, `commit`, `rapport_qualite`,
    `incompletes_exclues`, `historique` des suppressions) ; refuse un nom existant ; refuse toute épisode de mission
    sensible dans un instantané de la mémoire partagée ;
  - `instantanes.oublier(con, hote: str | None = None, mission: str | None = None, racine: Path) -> BilanOubli` :
    retire épisodes de la base, note la suppression, **réécrit chaque instantané concerné** (nouvelle version,
    ancienne empreinte marquée `obsolete`, entrée dans `historique`), marque `a_reentrainer` chaque encodeur et chaque modèle de
    `lignee` qui citait l'instantané ; `BilanOubli` : `episodes_retires`, `instantanes_reecrits`,
    `composants_a_reentrainer` ;
  - `instantanes.enregistrer_lignee(con, instantane: str, version: int, type_composant: str, nom: str,
    version_composant: str) -> None` (aucun modèle appris n'existe encore ; ici, testée avec un composant fictif).
- Consumes: `qualite.ids_incomplets`, `base`.

- [x] **Step 1: Write the failing tests** — `test_geler_est_reproductible` (deux gels des mêmes filtres → même
  empreinte), `test_geler_refuse_un_nom_existant`, `test_incompletes_exclues_par_defaut_et_comptees`,
  `test_oublier_retire_de_la_base_et_de_l_instantane`, `test_oublier_marque_l_ancienne_empreinte_obsolete`,
  `test_oublier_marque_encodeurs_et_modeles_de_la_lignee_a_reentrainer`, `test_episode_sensible_jamais_dans_un_instantane_partage`.
- [x] **Step 2: Run** `uv run pytest tests/test_memoire_instantanes.py -q` → FAIL.
- [x] **Step 3: Implement** `instantanes.py`.
- [x] **Step 4: Run** → PASS.
- [x] **Step 5: Commit** — `"Mémoire : instantanés figés, suppressions propagées aux instantanés et à la lignée"`.

### Task 8: Faits dérivés et règles de mémoire

**Files:**
- Create: `src/wisp/memoire/faits.py`, `src/wisp/memoire/regles.py`
- Modify: `src/wisp/escalade.py` (cran de départ), `src/wisp/rythme.py` (multiplicateur), `src/wisp/recettes.py`
  (clé `cerveau: bool`), `src/wisp/cli.py` (`--cerveau`, `--sans-cerveau`)
- Test: `tests/test_memoire_regles.py`

**Interfaces:**
- Produces:
  - `faits.faits(con_partagee, con_privee, hote, type_page, empreinte_recette, maintenant, expiration_j: int = 30) ->
    Faits | None` (`Faits` : `cran_qui_suffit: str | None`, `crans_perdants: frozenset[str]`, `limites_recentes: int`,
    `defis_recents: int`, `age_j: float`) ; la mémoire privée prime sur la partagée ; rien de plus vieux que
    l'expiration ;
  - `regles.cran_de_depart(faits: Faits | None, crans_disponibles: Sequence[str]) -> str | None` (le cran qui a suffi
    s'il est disponible ; sinon le plus haut cran disponible qui n'est pas plus haut que lui ; `None` = règles fixes) ;
  - `regles.multiplicateur_rythme(faits: Faits | None) -> float` (≥ 1 ; 1 sans faits ; borné à 4).
- Consumes: `base`, `Episode`.

- [x] **Step 1: Write the failing tests** — `test_cran_qui_a_suffi_choisi_au_depart`,
  `test_cran_avec_identite_sans_identite_retombe_sur_navigateur`, `test_fait_expire_ignore`,
  `test_recette_changee_ignore_les_faits`, `test_multiplicateur_jamais_sous_1`,
  `test_regles_inactives_sans_cerveau` (même conduite qu'aujourd'hui, octet pour octet sur le journal des requêtes),
  `test_sans_cerveau_l_emporte_sur_la_recette`, `test_privee_prime_sur_partagee`.
- [x] **Step 2: Run** `uv run pytest tests/test_memoire_regles.py -q` → FAIL.
- [x] **Step 3: Implement** `faits.py`, `regles.py` and the two call sites (only when the rules are active).
- [x] **Step 4: Run** → PASS.
- [x] **Step 5: Commit** — `"Mémoire : faits dérivés et règles (cran de départ, ralentissement), actives sur demande"`.

### Task 9: Arrêt sur refus explicite d'accès, hors de toute décision apprise

**Files:**
- Create: `src/wisp/gardes.py`
- Modify: `src/wisp/escalade.py` (aucune montée sur un refus explicite), `src/wisp/parcours.py` (arrêt de l'hôte)
- Test: `tests/test_gardes.py`

**Interfaces:**
- Produces: `gardes.refus_explicite(statut: int | None, entetes: Mapping[str, str], corps: str) -> str | None` : rend
  un code (`auth_requise` pour 401, `raison_legale` pour 451, `bannissement` quand `sentinelle.motif_de_refus` le
  reconnaît) ou `None`. Un 403 ou 407 sans marque de bannissement reste un blocage, traité par l'escalade comme
  aujourd'hui (lecture de la coordination, révisable par l’équipe). Effet : l'hôte est arrêté pour la passe (alerte
  `refus_explicite`, écrite dans `resume.json`), aucune montée de cran, aucune nouvelle identité pour cet hôte dans la
  passe ; `robots.txt` interdit reste traité comme aujourd'hui.
- Consumes: `sentinelle.motif_de_refus`.

- [x] **Step 1: Write the failing tests** — `test_401_arrete_l_hote_sans_monter`, `test_451_arrete_l_hote`,
  `test_refus_marque_bannissement_arrete`, `test_403_simple_reste_une_montee` (comportement actuel inchangé),
  `test_refus_explicite_l_emporte_sur_les_regles_de_memoire` (règles actives qui proposent `navigateur` : arrêt quand
  même), `test_aucune_nouvelle_identite_apres_refus_explicite` (gestionnaire).
- [x] **Step 2: Run** `uv run pytest tests/test_gardes.py -q` → FAIL.
- [x] **Step 3: Implement** `gardes.py` and the two call sites.
- [x] **Step 4: Run** → PASS, then `uv run pytest -q -m "not integration"` → PASS.
- [x] **Step 5: Commit** — `"Gardes : arrêt sur refus explicite d'accès (401, 451, bannissement), hors mémoire et modèle"`.

### Task 10: Commandes `wisp memoire`

**Files:**
- Modify: `src/wisp/cli.py` (groupe `memoire`)
- Test: `tests/test_cli_memoire.py`

**Interfaces:**
- Produces: `wisp memoire voir <hote> [--json]` (faits, effectifs, dernière dérive), `qualite [--json] [filtres]`,
  `geler <nom> [filtres] [--avec-incompletes]`, `oublier (--hote H | --mission M)`, `exporter [--instantane N]
  [--format episodes|sequences] [--sortie F]` (JSON Lines ; `sequences` = une trajectoire par identité, hôte et passe,
  pas ordonnés par `sequence`, avec `debut`, `fin`, `incomplete`, `version_schema`, `version_observation` ; jamais
  d'épisode sensible sans `--sensible <identifiant>`), `juger <instantane_entr>
  <instantane_eval> [--json]` (témoins de la tâche 1 contre le juge ; refuse deux instantanés qui partagent un hôte ou
  une période). Filtres : `--source`, `--hote`, `--depuis`, `--jusqu-a`, `--mission`. Codes de sortie : 0 succès,
  2 entrée invalide. Sortie `--json` sans caractères de contrôle (même règle que les autres commandes).
- Consumes: tâches 1, 5, 6, 7, 8.

- [x] **Step 1: Write the failing tests** — one per command (exit code, JSON shape), `test_juger_refuse_hotes_communs`,
  `test_exporter_exclut_le_sensible`, `test_export_sequences_ordonne_et_marque_l_incompletude`.
- [x] **Step 2: Run** `uv run pytest tests/test_cli_memoire.py -q` → FAIL.
- [x] **Step 3: Implement** the group.
- [x] **Step 4: Run** → PASS.
- [x] **Step 5: Commit** — `"Mémoire : commandes voir, qualite, geler, oublier, exporter, juger"`.

### Task 13: Encodeurs — contrat, encodeur classique de référence, registre, frontières

**Files:**
- Create: `src/wisp/encodeurs/__init__.py`, `src/wisp/encodeurs/classique.py`, `src/wisp/encodeurs/registre.py`
- Test: `tests/test_encodeurs.py`, `tests/test_frontieres_import.py`

**Interfaces:**
- Produces:
  - `encodeurs.Encodeur` (Protocol) : `nom: str`, `version: str`, `type: str` (`classique|neuronal|hybride`),
    `version_observation: int`, `dimension: int`, `noms: tuple[str, ...] | None`, `encoder(o: Observation) ->
    list[float]`, `encoder_lot(os: Sequence[Observation]) -> list[list[float]]` ; `encodeurs.VersionInconnue`
    (exception levée pour une version d'observation non prise en charge) ;
  - `classique.EncodeurClassique` (nom `classique`, version `1`, type `classique`) : énumérations en un parmi n sur le
    vocabulaire fixe de la tâche 2 (plus une case `inconnu`), nombres par `log1p` (bornés à 0 en dessous), drapeaux 0 ou
    1, bloc structurel absent = zéros plus un drapeau `structurel_absent` ; `noms` aligné sur chaque dimension ;
  - `registre.enregistrer(racine: Path, type_composant: str, manifeste: dict) -> Path`
    (`outputs/modeles/<type>/<nom>/<version>/manifeste.json`, refuse d'écraser), `registre.activer(racine,
    type_composant, nom, version) -> None` (une seule version active), `registre.revenir(racine, type_composant, nom) ->
    str` (rétablit la précédente), `registre.lister(racine, type_composant, nom) -> list[dict]`.
- Consumes: `Observation`, `VERSION_OBSERVATION`, `EXPLICITES_V1`, `STRUCTURELS_V1`.

- [ ] **Step 1: Write the failing tests** — `test_classique_deterministe`, `test_noms_alignes_sur_la_dimension`,
  `test_refuse_une_version_d_observation_inconnue`, `test_structurel_absent_marque`,
  `test_registre_une_seule_version_active`, `test_registre_revenir_retablit_la_precedente`,
  `test_registre_refuse_d_ecraser`, et dans `test_frontieres_import.py` (analyse statique des `import` des fichiers de
  `src/wisp`, transitive à l'intérieur de `wisp`) : `test_encodeurs_n_importent_pas_le_moteur` et
  `test_ia_n_importe_pas_le_moteur` (aucun de `wisp.escalade`, `wisp.parcours`, `wisp.navigateur`, `wisp.moteur`,
  `wisp.rapide`, `wisp.gestionnaire`, `wisp.cli`), `test_gardes_n_importent_ni_encodeurs_ni_ia`.
- [ ] **Step 2: Run** `uv run pytest tests/test_encodeurs.py tests/test_frontieres_import.py -q` → FAIL.
- [ ] **Step 3: Implement** the three modules.
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** — `"Encodeurs : contrat, encodeur classique de référence, registre versionné, frontières d'import"`.

### Task 11: Banc à règles cachées et mesure du critère de fin

**Files:**
- Modify: `tests/site_factice.py` (mode « règles cachées »)
- Create: `scripts/mesure_memoire.py`, `docs/essais/memoire-partie1-2026-12-02.md`
- Test: `tests/test_banc_regles_cachees.py`

**Interfaces:**
- Produces: dans le faux site, trois types de page dont la vérité est connue : `liste` (suffit au cran `rapide`),
  `fiche` (demande `navigateur` : contenu chargé en JavaScript), `zone` (demande `navigateur-identite` : cookie de
  visiteur exigé) ; `site_factice.VERITE_CRANS: dict[str, str]`. `scripts/mesure_memoire.py --repetitions 5 --graine
  N` : pour chaque répétition, état de récolte neuf, `--sans-cache`, sans incrémental ; une passe **sans** mémoire,
  puis une passe d'apprentissage et une passe **avec** `--cerveau` ; mesure M1 à M5 (tâche 1) ; écrit le tableau, le
  commit, la graine, l'empreinte de l'instantané et les intervalles dans le document d'essai.

**Critère de fin** (spec § 7, écrit avant la mesure) : avec mémoire, M1 = 0 sur les 5 répétitions (contre au moins 1
sans) ; M2 au moins 30 % plus bas (médiane) ; M5 enregistrements identiques ; tous les tests verts. Si le critère n'est
pas tenu, le document le dit tel quel, avec la cause ; rien n'est arrondi en sa faveur.

- [ ] **Step 1: Write the failing test** — `test_verite_du_banc` (chaque type de page échoue sous son cran et réussit
  à son cran).
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement** the hidden-rule mode. **Step 4: Run** → PASS.
- [ ] **Step 5: Run** `uv run python scripts/mesure_memoire.py --repetitions 5 --graine 1` and write the document with
  the real numbers.
- [ ] **Step 6: Commit** — `"Mémoire : banc à règles cachées et mesure du critère de la partie 1"`.

### Task 12: Documentation et contrôle final

**Files:**
- Create: `docs/memoire.md` (guide : ce qui est gardé, ce qui ne l'est jamais, mode sensible, instantanés, suppressions,
  commandes, limites)
- Modify: `README.md`, `docs/recettes.md` (clé `cerveau`), `AGENTS.md` (carte du code : `wisp.memoire`, `wisp.ia`,
  `wisp.encodeurs`, `wisp.gardes` ; commandes vérifiées), `notes/ia/journal.md` (entrée en ajout)

- [ ] **Step 1:** write the documents (no number in them that the tests or `docs/essais/` do not show).
- [ ] **Step 2: Run** `uv run pytest -q` (vrai navigateur compris), `uv run ruff check src tests`,
  `uv run ruff format --check src tests`, le contrôle des noms interdits (commande du brief) sur `src tests docs notes exemples
  README.md AGENTS.md` → tout vert, grep vide.
- [ ] **Step 3: Commit** — `"Mémoire : documentation de la partie 1"`.
