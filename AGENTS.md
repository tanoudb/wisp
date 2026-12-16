# Consignes du projet — Wisp

## Ce que c'est
**Wisp** = moteur d'acquisition de données **furtif et adaptatif** : il récolte des données sur le web en
choisissant lui-même la meilleure méthode d'extraction, pour réduire l'intervention humaine, le coût et le temps.
Produit livrable, niveau professionnel. **Nom public-safe** : ce dépôt ne cite aucun autre nom de projet.

## Mémoire vivante — à tenir à jour (obligatoire)
Toute IA qui travaille ici met la mémoire à jour au fil de l'eau :
- **En fin de tâche**, une entrée datée dans `notes/ia/journal.md` (ce qui a été fait, fichiers, décisions, reste).
- Questions pour l’équipe → `notes/ia/questions-ouvertes.md`.
- `notes/ia/ETAT.md` est **généré** chaque soir — ne pas l'éditer. L'état à la main = `notes/ia/contexte.md`.
- **Basic Memory** (MCP `basic-memory`) = lecture/écriture de cette mémoire : relis le contexte avant de commencer.

Outils (partagés, `~/atelier/cerveau/`) : `cerveau` (graphe 3D + spécialiste RAG), consolidation du soir automatique.

## Commandes vérifiées (02/12/2026)
- `uv run pytest -q` : toute la suite, vrai Chrome compris (environ 5 min 30).
- `uv run pytest -q -m "not integration"` : sans navigateur (environ 4 min).
- `uv run ruff check src tests` et `uv run ruff format --check src tests`.
- `uv run pyright` : les types de `src/wisp` (aucune erreur, mode et périmètre dans `pyproject.toml`, environ 6 s ;
  `tests/test_types.py` le garde). Guide : `docs/types.md`.
- `uv run wisp memoire --help`, `uv run wisp memoire qualite`, `uv run wisp memoire voir <hôte>` (lecture seule).
- `uv run python scripts/mesure_memoire.py --repetitions 5 --graine 1 --par-lancement 2` puis la même commande avec
  `--dossier <dossier affiché>` jusqu'à la fin : la mesure du critère de la mémoire (un vrai Chrome s'ouvre ; une
  répétition dure environ 3 min 30, d'où `--par-lancement`).
- Partie 2 (décision apprise, guide `docs/decision.md`) : `uv run wisp modele entrainer|evaluer|activer|lister|revenir`
  (sans réseau) ; `uv run python scripts/mesure_decision_hors_ligne.py --lot validation` (environ 1 min ; le lot `final`
  ne se lit qu'**une fois**) ; `uv run python scripts/mesure_decision.py --repetitions 5 --graine 1 --par-lancement 3`
  puis `--dossier <dossier affiché>` (vrai Chrome, environ 10 min au total, chaque lancement sous 9 min) ;
  `uv run python scripts/mesure_decision_synthese.py --tests "<N> passés, 0 échoués" --chrome <dossier>/resultats.json`.
  La suite complète fait environ 8 min 30 (1917 tests au 03/12/2026 : `uv run python -m pytest -q`).
- Consolidation C2 (protocole `docs/ia/objectifs-et-metriques-v3.md`) : `scripts/calibrer_simulateur.py` (table de coûts,
  sources en arguments) ; `scripts/mesure_decision_calibre.py geler`, puis `cellule A|B|C|D`, puis `rapport` (chaque appel
  sous 10 min). Le gel se commite **avant** les cellules : les hôtes de test en sont tirés. Chrome sur hôtes du gel :
  `scripts/mesure_decision.py --hotes-apres-gel docs/essais/gel-calibre-<date>.json --document <autre fichier>`.
- Consolidation C3 (protocole `docs/ia/objectifs-et-metriques-v4.md`, graines 601 à 608, hôtes de test au-delà de 300) :
  `uv run python scripts/intelligence_decision.py geler` (écrit `docs/essais/gel-c3-<date>.json`, à commiter **avant** le reste), puis
  `principal|departs|courbes|adaptation|fuites --graine a-b` (un JSON par graine dans `outputs/essais/`, chaque appel sous 10 min ;
  `principal` ≈ 80 s, `fuites` ≈ 130 s, `adaptation` ≈ 80 s par graine), puis `uv run python scripts/intelligence_decision_rapport.py`
  (écrit `docs/essais/intelligence-decision-<date>.md`, jamais retouché à la main). Outils : `scripts/_c3_commun.py`.
- Consolidation C5 (protocole `docs/ia/objectifs-et-metriques-v5.md`, graines 701 à 708, hôtes de test 1000 à 1059) : générations
  de Wisp, un réglage chacune : `wisp recolte lancer --generation http|navigateur|auto-regles|auto-memoire|auto-bandit|hasard`
  (`src/wisp/generations.py`, table dans `docs/decision.md` : un test les garde d'accord). `uv run python scripts/generations_banc.py
  geler` (à commiter avant la suite), puis `mesurer --graine 701-706` et `707-708` (≈ 100 s par graine), puis
  `scripts/generations_rapport.py` (écrit `docs/essais/generations-<date>.md`). Réglages de mesure de la collecte : `montee`,
  `redescente`, `oracle` (`ia/collecte.jouer_passe`). La suite complète fait 1936 tests au 03/12/2026 (environ 9 min).

- Plan de méthodes (04/12/2026) : `uv run python -m pytest tests/test_plan_banc.py -q -s` (le taux du banc s'affiche, environ
  11 s) ; `uv run wisp profiler <url> --navigateur --essayer --champs titre,prix:nombre,lien:lien`.

- Mémoire des méthodes (06/12/2026) : `uv run python -m pytest tests/test_methodes_gardees.py tests/test_cli_methodes_gardees.py -q`
  (environ 10 s) ; `uv run wisp memoire methodes` et `uv run wisp memoire oublier-methodes <hôte>` (sans réseau) ;
  `uv run python scripts/banc_sites_reels.py` joue chaque cas deux fois (la 2ᵉ passe part de la mémoire, rapport avec les gains).
- Commande `wisp "<demande>" <adresse>` (04/12/2026, branche `etape3-demande`) : `uv run python -m pytest tests/test_boucle_banc.py -q -s`
  (le taux du banc s'affiche, environ 7 s) ; `uv run wisp "prix, ville et lien de chaque annonce" <adresse> --essai`
  (s'arrête à la recette et aux 5 premières lignes). Guide : `docs/demande.md`.

- Installation, serveur, essais réels (06/12/2026, branche `installation` ; **écrits et testés sans réseau ni Docker, lancés par
  la coordination**) : `bash scripts/verifier_installation.sh` (clone local, `uv tool install --editable .`, `wisp --version`
  et `--help`, une extraction sur books.toscrape.com, outils uv temporaires ; `--garder` conserve le dossier) ;
  `docker build -t wisp .` puis `bash scripts/banc_conteneur.sh [image]` (cas HTTP du banc et profil Chromium dans le
  conteneur) ; `uv run python scripts/rejouer_essais.py --a-blanc` (jamais sans `--a-blanc` hors de la coordination ou de l’équipe :
  il visite de vrais sites), puis `rejouer_essais.py [nom…]`. Tests : `tests/test_installation.py`, `test_conteneur.py`,
  `test_canal_navigateur.py`, `test_veille_navigateur.py`, `test_rejouer_essais.py`.

## Carte du code : décision apprise (partie 2)
- `src/wisp/ia/` : `contexte` (`ContexteV1`, mêmes champs à l'entraînement et à la décision), `jeux` (échantillons, séparation
  des lots), `bandit` (tête logistique par cran, têtes linéaires rythme et retrait, Thompson, poids en JSON, NumPy seulement
  à l'entraînement), `decision` (interface `Decideur`), `chargeur` (modèle actif, `DecideurProtege` : budget de 5 ms, repli
  sur les règles fixes), `commandes` (`wisp modele`), `criteres` (le juge de candidat, seuils du code = seuils du document v2),
  `evaluation`, `hors_politique` (IPW, SNIPW, doublement robuste), `ablations` (variantes et rejeu), `banc` (simulateur),
  `collecte`. `wisp.ia` n'importe jamais le moteur ; `wisp.gardes` n'importe jamais `wisp.ia`. Le moteur importe `ia`.
- `src/wisp/encodeurs/registre.py` : versions de modèle (actif, candidat, retiré), rapport lié aux poids, retour arrière.
- Simulateur calibré : `ia/calibration.py` (`charger()` lit `ia/calibration_simulateur.json`, écrit par le script de
  calibration ; `ANCIENNE` = constantes d'avant, reproduit l'ancien simulateur à l'identique) ; `Simulateur(calibration=…)`,
  `collecter(…, calibration=…)`, `rejouer(…, calibration=…)`. Jeux neufs : `banc.generer_hotes_apres_gel` (tirage dépendant de
  l'empreinte du modèle gelé, fournisseur indépendant de la famille), test d'indépendance `ia/independance.py` (χ², seuil 13,277).
- Mesures : `scripts/mesure_decision_hors_ligne.py`, `scripts/mesure_decision.py`, `scripts/mesure_decision_synthese.py`
  (sections de `docs/essais/decision-partie2-<date>.md`, jamais retouchées à la main).
- Mesures C3 (`scripts/_c3_commun.py` : entraînements déterministes empreintés par le gel, hybrides par point `Mixte`, valeur
  d'un départ et regret analytiques, `blocs_de` par hôte, bootstrap par hôtes). Ce que la mesure a trouvé et qui sert à la suite :
  96 % des pages n'ont qu'un cran de départ permis (le niveau ne redescend jamais dans une passe) ; la tête de cran compte
  l'échec de la première tentative pour 1, `J` le rend par la montée ; le groupe `page` est constant à 0 dans le simulateur.

- Relecture de la partie 2 (`docs/essais/correctifs-relecture-2026-12-04.md`, à lire avant toute mesure refaite) : le
  simulateur donne au modèle les signaux du produit (défis comptés, temps depuis la **fin** de la requête précédente ;
  `collecte.SIGNAUX_DU_PRODUIT=False` rend les anciens, pour le seul test du gel C3) ; `Passe.secondes` = coût des requêtes,
  `Passe.secondes_ecoulees` = temps écoulé complet (à publier pour comparer des vitesses) ; `escalade` fige le contexte avant le
  choix du modèle (`Producteur.avant(instant=…)`). Refaire une mesure C3 ou C5 : `WISP_DATE_MESURE` et `WISP_SORTIE_MESURE`
  (sinon elle écrase les fichiers du 03/12 et relit des modèles en cache entraînés avec les anciens signaux). Lots finaux lus :
  `docs/essais/lots-lus.json`.

## Carte du code : mémoire des sites (partie 1)
- `src/wisp/memoire/` : `schema` (épisode et observation versionnés), `projection` (liste blanche, empreintes salées),
  `base` (SQLite, partitions réel et banc), `ecrivain` (file bornée, jamais bloquant), `producteur` (appelé par
  `escalade` et `parcours`), `qualite`, `instantanes` (gel, oubli, lignée), `faits` et `regles` (`--cerveau`),
  `commandes` (le groupe `wisp memoire`). Guide : `docs/memoire.md`.
- `src/wisp/ia/` : métriques (perte log, Brier, ECE, PSI, Wilson, oubli), témoins de fréquence, juge. Aucun modèle
  appris. Objectifs écrits avant mesure : `docs/ia/objectifs-et-metriques.md` (ne se modifie que par une version
  nouvelle) ; version 2 (partie 2, critères C1 à C9) : `docs/ia/objectifs-et-metriques-v2.md`.
- `src/wisp/encodeurs/` : contrat `Encodeur`, encodeur `classique`, `registre` versionné. N'importe jamais le moteur.
- `src/wisp/gardes.py` : refus explicite d'accès (401, 451, motif `bannissement`), hors mémoire et hors modèle.
- Banc : `tests/site_factice.py`, chemins `/rc/` et `VERITE_CRANS` ; mesure : `scripts/mesure_memoire.py`, résultat
  `docs/essais/memoire-partie1-2026-12-02.md`.

## Carte du code : la commande `wisp` (un module par groupe, 14/12/2026)
`src/wisp/cli.py` (3 036 lignes) est découpé en `src/wisp/cli/`, un module par groupe de commandes ; la ligne de
commande ne change pas (`wisp.cli:main`, même aide, mêmes codes de sortie, même `essai.json`).
- `cli/__init__.py` : la façade (`main`, `executer`, `construire_parser`, `construire_parser_demande`, `GROUPES`,
  `EPILOGUE`, `MOTEURS`, `NOM_SENSIBLE`, les codes `OK`, `ALERTE`, `USAGE`, `charger`) ; sa docstring dit les codes.
- Un module par groupe, avec ses commandes et son parser (`_ajouter_groupe_*`) : `profiler.py` (`_profiler`,
  `_ecrire_journal_essai`), `recette.py` (`_proposer`, `_lire_pour_proposer`), `recolte/` (un module par action, voir
  plus bas), `memoire.py`, `modele.py`, `mission.py`.
- `demande.py` : la commande sans groupe (`_demande`, `_demande_avec_pages`, `_Chromes`, `_regler_les_pages_gardees`,
  `_memoire_des_methodes`, `construire_parser_demande`) ; `parser.py` : `construire_parser`, `GROUPES` et `main` ;
  `executer.py` : l'aiguillage par groupe (il contrôle `--cafile` avant tout moteur) ; `options.py` : `EPILOGUE`,
  `_formatter` et les options partagées (`_ajouter_sortie`, `_ajouter_defis`, `_ajouter_robots`,
  `_ajouter_proxy_robots`, `_ajouter_magasin_ca`, `_ajouter_lecture_robots`, `_ajouter_memoire`,
  `_ajouter_sensible`, `_ajouter_hote`, `_ajouter_rythme`).
- `moteurs.py` : ce qui touche le réseau d'une commande (`construire_moteur`, `_controler_identite`,
  `identite_de_la_passe`, `_lecteur_de_la_ligne`) ; `commun.py` : la sortie, les codes, la lecture d'une recette,
  le dossier d'une récolte, l'état gardé d'une passe et l'affichage d'un essai.
- `recolte/` : `lancer.py`, `reprendre.py`, `etat.py` (`donnees_etat`, `_etat_partage`), `essayer.py`, `noter.py` et
  `veiller.py` (un module par action, avec son parser), `etat_de_passe.py` (`_passe_de`, `_recette_de_la_passe`,
  `_defis_de_la_passe`) et `partagee.py` (récolte partagée : `_lancer_partage`, `_reprendre_partage`, `_faire_vivre`,
  `_travailleur_identite`, `_retrait_appris`, `EN_FILS`, `ATTENTE_FILE_S`, `PLAFOND_VISITE_S`, `LECTURE_PARTAGEE`).
- Les tests qui remplacent un moteur ou une horloge passent par `wisp.cli.moteurs` (`construire_moteur`,
  `lecteur_de_recette`) et `wisp.cli.recolte.partagee` (`_faire_vivre`, ses constantes) : c'est là que le code les lit.
  `tests/test_frontieres_import.py` compte chaque module de `wisp.cli` comme moteur ; `tests/test_embarquement_paquet.py`
  vérifie que `src/wisp/cli/__init__.py` entre dans l'archive source.

## Carte du code : plan de méthodes (étape 2 de la boucle produit)
- `src/wisp/plan.py` : `dresser_plan(profil)` (M1 à M9 ordonnées, une raison par rang), `essayer(plan, champs, acces)`
  (chaque méthode sur un échantillon, complétude de `qualite`, première qui passe le seuil, sinon la meilleure avec un
  avertissement, coût borné et journalisé), `sous_garde` (robots.txt avant toute adresse), `lire_champs`.
  Seuils et bornes : `docs/essais/seuils-plan-2026-12-04.json` (jamais dans le code). Guide : `docs/plan.md`.
- Branchement : `wisp profiler --plan` / `--essayer --champs prix:nombre,ville,lien:lien` (`cli.profiler`) ; journal
  `outputs/plan/<hôte>/essai.json`. `api_json.ReponseJson.corps_requete` : le corps d'un POST relevé (jamais inventé).
- Banc : `tests/banc_methodes.py` (21 sites factices locaux, navigateur et observateur factices), `tests/test_plan_banc.py`
  (affiche le taux de méthode attendue retenue, seuil 90 %), `tests/test_plan.py`, `tests/test_cli_plan.py`.

## Carte du code : de la demande à la recette (étape 3 de la boucle produit)
- `src/wisp/demande.py` : `comprendre(texte)` → `Demande` (champs typés, `ambigus` jamais devinés, `inconnus` dits, collection) ;
  vocabulaire et règles, aucun modèle de langue.
- `src/wisp/fabrique.py` : `fabriquer(etape, champs, …)` → `Fabrication` (recette YAML relisible, relue sur l'échantillon par
  `recettes.extraire` et les seuils du plan) pour M1, M2, M3 (API en POST, suite par `post.variable`), M4, M5, M6, M7 (page rendue par Chrome, `moteur: navigateur`) et M9 (liste puis fiches, `liste_fiches`) ;
  `Infabricable` pour M8.
- `src/wisp/boucle.py` : `verifier_cible` (garde : adresse, autorisation, robots.txt avec `--robots` seulement, avant toute page) et `lancer` (la commande
  entière, avec `Services`, `permis`, `recolter` donnés : le même code tourne sur le vrai moteur et sur le banc).
- Branchement : `cli.main` envoie à `cli.demande.construire_parser_demande()` tout premier mot qui n'est pas un groupe
  (`cli.parser.GROUPES`, gardé d'accord avec le parser par un test) ; `cli.demande._demande` fournit les vrais moteurs et le
  registre `autorisations.yaml` (`wisp.autorisations`, à part des expériences).
  Une demande ne peut donc pas s'appeler `profiler`, `recette`, `recolte`, `memoire` ni `modele`.
- `src/wisp/lexique.py` : `CONCEPTS` (français et anglais, synonymes par type), partagé par `demande` (mots de la demande) et
  `reperage` (indices de classe). `src/wisp/reperage.py` : `blocs_repetes`, `reperer` → `Repere` (sélecteur, score, raison) ou
  `Vide` (raison dite, jamais de valeur devinée), `lire_bloc`, `lignes_de_pages` (utilisé par l'essai de `plan`) ;
  `SEUIL_CONFIANCE` = 0,60. `plan.chemin_json` : le chemin d'un champ dans du JSON (synonyme d'une autre langue, `author.name`).
  Guide : `docs/demande.md` (« Le repérage des champs »).
- `src/wisp/liste_fiches.py` (M9) : `blocs_et_lien` (les liens des fiches sont ceux des blocs répétés), `repartir` (chaque champ
  pris dans la liste ou dans la fiche, là où le repérage est le plus sûr ; à égalité la fiche), `lignes`, `motif_de_fiches`. La
  recette a deux types de page et `fusion: true` (`recettes.RegleEnregistrement`, `etat._ecrire_enregistrement`) : la fiche complète
  la ligne de la liste, le vide n'efface rien. Le repérage lit aussi un champ de fiche par son **libellé** (`<th>UPC</th><td>…`,
  `reperage._sources_par_libelle`) ; à confiance égale, le titre d'une fiche est celui que son `<title>` reprend.
- M7 : `fabrique._html(navigateur=True)` (moteur `navigateur`, `requis`). Le chargement par lots (bouton « voir plus », défilement
  infini) est écrit dans la recette (`chargement`, `recettes.Chargement`) quand l'essai de 3 lots fait arriver des éléments
  (`fabrique._chargement_prouve`, bouton d'abord) ; il est joué par `src/wisp/chargement.py` (`charger_la_suite`, borné par
  `lots_max` et `secondes_max`) via `navigateur.MoteurNavigateur._apres_navigation` et les gestes de `moteur.DriverWisp`
  (`compter`, `defiler_vers_le_bas`, `cliquer`). Banc : `tests/test_fabrique_rendu.py`, `tests/test_chargement_chrome.py`
  (vrai Chrome, `integration`).
- Pagination d'une API (M1, M2) : `recettes.Suite` (règle `suivre: suite`, numéro de page, décalage, URL suivante ou jeton) ;
  `src/wisp/pagination.py` (`reconnaitre`) la reconnaît sur la réponse et `fabrique._suivre_la_suite` lit la page suivante pour la
  vérifier avant de l'écrire. Plafond `PAGES_SUITE_MAX` ; `--pages-max` borne aussi. Tests : `tests/test_pagination_*.py`,
  `tests/test_fabrique_pagination.py`. Format et limites : `docs/recettes.md`.
- M4 sur une page de recherche Next.js (branche `nextdata`, 05/12) : `plan._meilleure_liste` note chaque tableau par `chemin_json` (champs à
  plat, imbriqués, en liste) : le plus de champs gagne, puis le plus long ; `chemin_json` lit `location.city` (`_chemin_dans_un_lieu` :
  un seul objet que le lexique du champ désigne, une seule sous-clé) et le premier nombre d'une liste (`price[0]`) ; `_cle_json` départage
  `first_publication_date` et `index_date` par le nombre de jetons du concept. La suite : `pagination.reconnaitre(…, bloc=)`
  + `fabrique._suite_du_bloc` (prouvée sur la page 2) ; `recettes.Suite.bloc` et `lot` (une page HTML lit `dernier`, `total`, `tant_que` dans
  son bloc). Banc : `tests/banc_nextdata.py` (faux site, tableaux leurres), `tests/test_nextdata_banc.py` (`-s` affiche les chiffres),
  `tests/test_nextdata.py`.
- **Liste puis fiches en JSON (branche `fiches-json`, 06/12)** : quand la liste M4 n'a pas un champ (`body` vide), `plan.lire_les_fiches` /
  `objet_des_fiches` lit un échantillon de fiches et trouve l'objet de leur bloc qui le porte (celui qui redit le lien ou l'identifiant
  de l'élément ; libellé identique sur toutes les fiches = écarté ; même annonce à deux chemins aux mêmes textes = le chemin sans indice
  de liste). La fabrique écrit deux types (`liste`, `fiche`, `cle: [lien]`, `fusion: true`) et la règle
  `suivre: {json: "<liste>[*].url", bloc: next_data, vers: fiche, hors_motif: true}` (`recettes.RegleSuivre.bloc` : une page HTML lit l'adresse
  dans son JSON embarqué). **`hors_motif`** : l'adresse que la liste donne elle-même (M4 par JSON, M9 par lien CSS) est lue même hors du motif
  `url` du type, si elle est du site ; `etat.marquer_donnees` (colonne `pages.donnee`) → `extraire(…, hors_motif_permis=)` et la sentinelle ;
  avertissement compté dans les alertes de lecture, jamais un arrêt. Le motif (`liste_fiches.motif_de_fiches(…, par_forme=True)`) reste le
  garde-fou de tout autre lien. Prix : `plan._cle_en_centimes` / `en_centimes` (`price_cents` redit le prix arrondi → `diviseur: 100`).
- **Lignes en attente (recette à deux niveaux)** : `recettes.niveaux_par_collection` (collections écrites par ≥ 2 types avec `fusion`),
  `etat.enregistrements.types` (types de page qui ont lu la ligne), `Etat.separer_en_attente` (ligne dont un type manque ET dont la page est
  encore à faire ou en cours). `Parcours._exporter` ne juge ni n'écrit ces lignes (`Controle.en_attente`, `resume.json` clé `en_attente`,
  rapport « N fiches restent à lire ») ; `reprendre` les finit. `qualite.specs_de_recette` réunit les champs des deux types.
  `--essai` lit une page de plus (`boucle._essai`). `--reparer` lit aussi les fiches d'une règle `suivre: json`
  (`reparation._adresses_json`). `plan.est_une_recherche` : M5 jamais proposée pour une recherche ou une liste filtrée.
  Bancs : `tests/banc_nextdata.py` (`nextdata_fiches`, `_rubriques`, `_adresses`, `_centimes`), `tests/test_nextdata_fiches_banc.py`,
  `tests/test_fiches_en_attente.py`, `tests/test_reparation_fiches_json.py`, `tests/test_fiches_adresses_m9.py`, `tests/test_fiches_json.py`.
- Références du banc indépendantes de Wisp : `scripts/references_banc.py` (httpx + parsel → `docs/essais/references/*.jsonl`),
  pour les sites qui exigent des en-têtes ou un POST GraphQL qu'une recette ne sait pas envoyer.
- `src/wisp/autorisations.py` : le registre des cibles de la commande (`autorisations.yaml`, absent du dépôt, `WISP_AUTORISATIONS`).
- Sites réels : `scripts/banc_sites_reels.py` (sites d'entraînement dont M9 et M7, une passe chacun, rapport `docs/essais/sites-reels-<date>.md`),
  pages enregistrées pour les tests dans `tests/pages_reelles/` (`scripts/enregistrer_pages_reelles.py`),
  `tests/test_reperage.py`, `tests/test_reperage_json.py`.
- Banc : `tests/banc_recettes.py` (recettes de référence **écrites à la main**), `tests/test_fabrique_banc.py` (fabrique seule),
  `tests/test_boucle_banc.py` (commande entière), `tests/test_cli_demande.py` (vrai moteur, faux site), `tests/test_boucle.py`
  (garde), `tests/test_demande.py`. Les sorties se comparent sans `_vu_le` (heure de lecture : seule valeur qui change).

## Carte du code : débit du réseau (branche `debit2`, 05/12/2026)
- Transport : `src/wisp/transport.py` (`choisir(page, cookies, lire_nu)` → `Choix` ; `refus_du_client_nu`). `rapide.MoteurRapide`
  lit en `nu` (`httpx.Client` partagé entre fils, agent « Wisp/… (client HTTP nu) ») ou en `empreinte` (`curl_cffi`) ; un refus du
  nu (401, 403, 407, 451, défi) fait monter **toute la passe** à l'empreinte, page relue (`montees`, jamais de retour au nu).
  Recette : `transport:` + commentaire d'en-tête ; rapport : lignes `Transport …` et `monté de nu à empreinte …`. Sonde :
  `scripts/sonde_transport.py`. Arrêts de 2 à 10 s de `curl_cffi` : **cause trouvée** (05/12) = la résolution DNS de libcurl.
  Avec l'empreinte Chrome, libcurl cherche l'enregistrement DNS HTTPS (type 65, pour l'ECH) à chaque nouvelle connexion, et les
  résolutions simultanées des fils (A, AAAA, HTTPS) attendent 2 à 5 s sur le résolveur de la machine (`sonde_curl_journal.py`
  montre « HTTPS-RR » à +7 s). Remède dans `rapide.py` : `options_de_connexion()` (ECH en GREASE : même ClientHello, extension ECH
  comprise, vérifié par `sonde_clienthello.py` et `test_options_connexion.py`, sans recherche DNS) et `_epingler` (hôte résolu une
  fois, `CURLOPT_RESOLVE`, 5 min). Ce n'est ni HTTP/2 (HTTP/1.1 aussi), ni le nombre de clients, ni la réutilisation des poignées.
  Cran à empreinte forcé (`banc_sites_reels.py debit --empreinte`) : 74 % du client nu. Ne jamais mettre l'ECH à `false` : la
  poignée perdrait l'extension ECH de Chrome.
- Concurrence : `--concurrence` absent = automatique (`fabrique.CONCURRENCE_AUTO` = 6 quand le nu est prouvé, moteur `http`).
- Lecture d'avance : `devinette.deviner_la_suite` (un seul numéro qui avance, `suites_max` quand le total est connu),
  `Parcours._deviner_la_suite` / `_lancer_la_lecture_de` (au plus `LECTURE_AVANCE_MAX` = 8, même rythme et Crawl-delay) ; une
  page déjà en mémoire (`MoteurRapide.en_memoire`) n'attend pas le Crawl-delay.
- En-têtes de recette : `recettes.TypePage.entetes` / `ReleveEntete`, `statuts_de_fin` ; `entetes.py` (relever une valeur) ;
  `Parcours._entetes_de` (résolution une fois par passe, avant la première page du type) ; `MoteurRapide.lire(…, entetes=)`
  (dans la clé du cache) ; `escalade.MoteurAuto` les passe au cran rapide seul. Jamais d'en-tête d'identification d'un compte
  (noms refusés, valeurs fixes de jetons refusées, cookies de session refusés comme source).
- Lots htmx : `lots_htmx.py` (`appel_htmx`, `prouver_les_entetes`, `origine_de`) et `fabrique._lots_http` (départ du lot 2, type
  `lot`, `suite` numérique sur HTML, `statuts_de_fin: [403, 404]`) ; `plan` laisse M7 sans Chrome si `Acces.lire_entetes` existe.
  `fetch` et XHR : `moteur.releve_json` lit `request.headers` de la page (`entetes.entetes_de_page` écarte ceux du navigateur et
  tout compte), `ReponseJson.entetes_requete` (`EntetesVus` : valeurs masquées à l'affichage et en `--json`) → `Etape.entetes` →
  `fabrique._entetes_de_l_api` (même preuve que htmx, `ReleveEntete.adresse` = page du jeton). `test_entetes_fetch.py`.
- Bouton « voir plus » : `bouton.py` (texte, rôle) ; `profil.ProfilApi.clic_auto` clique **une fois** sans `--cliquer` quand
  aucun appel de données n'a été vu au chargement. Chrome du profil : un seul par commande, sans geste de visiteur quand la
  page HTTP est propre (`MoteurNavigateur.lecture_sans_geste`). `Compteur` : requêtes et durée par étape dans le rapport.
- Banc : `scripts/banc_sites_reels.py` mesure le rythme par défaut de la commande, `rapide` (`rythme.RYTHME_PAR_DEFAUT`, décision du 05/12 ; `normal` = 0,5 s/page, au choix) ;
  tests `test_transport_*`, `test_lecture_avance.py`, `test_bouton_auto.py`, `test_duree_par_etape.py`,
  `test_profil_sans_geste.py`, `test_cache_cadence.py`, `test_entetes_recette.py`, `test_lots_htmx.py`,
  `test_entetes_fetch.py`, `test_options_connexion.py`. `scripts/trace_requetes.py` : chaque requête envoyée et le minimum du
  Crawl-delay. Repérage : `reperage.blocs_repetes` garde les blocs d'une page (même racine) et relève l'ordre du document en un
  parcours (le tri par recherche coûtait le carré du nombre de blocs : pays 1,9 → 1,2 fois le plancher).

## Carte du code : politesse stricte et plateformes marchandes (branche `marchands`, 05/12/2026)
- **`robots.txt` ignoré par défaut, respecté sur option** (05/12, révise le point 1 de « marchands ») : `Options.respecter_robots`
  (`parcours/options.py` ; la propriété `ignorer_robots` en est le contraire, lue par le code existant), `--robots` (`cli.options._ajouter_robots`,
  sur la commande, `profiler`, `recette proposer`, `recolte lancer|essayer`), `robots: {respecter: true}` (`recettes.Robots`),
  `boucle.Options.respecter_robots` et `robots_dit` (la ligne « Cible » du rapport : `Robots.dire`), `profil.profiler(respecter_robots=)`
  (état « ignoré », seules les lignes `Sitemap:` gardées). Sans l'option : ni `Disallow`, ni `Crawl-delay` (`cli.demande`, `permis`
  rend vrai sans rien lire). **Le ralentissement sur 429, 503 et `Retry-After` (`DebitHote`) ne dépend pas de ce réglage.**
  `parcours.robots_respecte_dans` : une passe d'avant le 05/12 (clé `ignorer_robots`) garde sa conduite à la reprise.
  Test : `tests/test_robots_option.py`.
- **Crawl-delay strict** (avec `--robots` seulement) : `requetes.HorlogeHote` (une horloge par hôte et par commande, départs réservés sous verrou, la fin
  de chaque réponse repousse le suivant) ; `rapide.MoteurRapide` y passe **chaque** envoi (`_selon_le_crawl_delay` sur
  `_lire_nu`, `_lire_empreinte`, `_flux_nu`, `_flux_empreinte`) et `en_cadence` y met aussi Chrome (profil, essai). Le délai est
  réglé par `cli.demande` (`permis`, robots.txt de l'adresse donnée) et `Parcours._robots_de` (autres hôtes). Une page en mémoire
  n'envoie rien et n'attend pas. Premier envoi après robots.txt : immédiat. Test : `tests/test_crawl_delay_strict.py`.
- **Plateformes marchandes** : `src/wisp/marchands.py` (`reconnaitre` : Shopify, WooCommerce, prouvées par leur API sous la
  garde de robots.txt ; `champs_de`, `champs_schema`, `liste_de_produits`, `CHEMINS_PRODUIT`), `src/wisp/microdonnees.py` (bloc
  `microdata`), `Profil.plateforme` et `Profil.microdonnees`, `plan.Etape.plateforme` (M1 en tête), `fabrique._plateforme`.
  Gestes de recette : `dans`, `diviseur`, `gabarit`. Guide et limites : `docs/marchands.md`. Banc : `tests/banc_marchands.py`
  (faux sites Shopify, WooCommerce, JSON-LD, microdonnées, sitemaps de produits), `tests/test_marchands_banc.py` (affiche
  complétude, exactitude, rappel), `tests/test_marchands_sitemap.py`, `tests/test_recettes_marchandes.py`,
  `tests/test_microdonnees.py`, `tests/test_fabrique_motif.py`.
- Qualité : `qualite.CHAMPS_MEDIA` (une image hors périmètre garde sa ligne) et `CHAMPS_CONSTANTS` (une devise identique n'alerte pas).
- **Défis par Chrome, par défaut (audit du 05/12)** : un défi recommande `navigateur` (`profil.recommander(resoudre_defis=True)`) ;
  `plan.dresser_plan` essaie M7 puis M8 (avec `--identite`) ; `fabrique` fabrique M7 et M8 (`rendu_identite`, `resoudre_defis`
  écrit dans la recette si faux) ; `boucle.Services.acces_de_defi` ouvre à la demande les deux Chrome (`cli.demande._Chromes`, un seul à la
  fois). Options : `--defis oui|non`, `--sans-defis`, `--identite NOM`, `resoudre_defis: false`. Un jeton `cf-chl` seul est
  « faible » (`blocage.MARQUEURS_DEFI.faibles`) : pas un défi sur une grande page de contenu. Tests : `test_defis_par_defaut.py`,
  `test_pages_defi.py`, `test_plan_banc.py`.
- **Profil** : `hotes.meme_site` (sous-domaines du même site, jamais un domaine tiers, un suffixe partagé ou une IP) sert à la
  redirection de `robots.txt` (`robots_lecteur`) et aux sauts internes du profil (`profil._suivre_les_sauts_internes`, 301/302/307/308,
  3 au plus). `profil.peu_de_texte` : moins de 500 caractères visibles ET un script de code (les scripts JSON de données ne
  comptent pas) → pas de HTTP recommandé. Tests : `test_profil_audit_0512.py`, `test_hotes.py`.
- **Repérage d'une page lourde** (1 Mo, ~200 s avant, < 1 s après) : `reperage._compter_cellules` (un parcours), `_trouver` /
  `_xpath_de` (XPath brut en cache, pas `Selector.css`), `_budget_de` (recherches permises selon éléments × profondeur du bloc),
  `SANS_INDICE_MAX` (candidats sans indice lus). `plan._cle_json` : le mot direct du concept gagne (`price`, `brands`), puis le repli
  par jetons ; booléens et clés de mauvais type écartés. Tests : `test_reperage_lourd.py` (`pages_lourdes.py`), `test_cle_json_audit.py`,
  `test_cle_json_marque.py`. `marchands.CHEMINS_PRODUIT` lit aussi `surface`, `ville`, `code_postal`, `pieces` d'un bien schema.org.
- **Récolte partagée** : l'attente de la file est progressive (`gestionnaire.ATTENTE_FILE_MIN_S` 0,5 s, doublée à chaque visite à vide,
  `ATTENTE_FILE_S` 5 s au plus) ; le résumé final donne la durée de la passe (`Parcours._cloture_partagee`). Mesure : 15 pages locales,
  3 Chrome, 113,9 s → 47,6 s (`test_renouvellement_navigateur.py`, marqué `integration`).

## Carte du code : auto-réparation (étape 6 de la boucle produit)
- `src/wisp/reparation.py` : `memoriser` / `actualiser` (la **signature** de chaque champ : forme des valeurs, place, balise, voisinage,
  clé JSON, complétude ; `signatures.json` à côté de la recette), `detecter` (complétude qui perd 20 points, forme des valeurs,
  volume de moitié ou moins → `Casse`), `reparer` (relit un échantillon d'aujourd'hui, relocalise chaque champ cassé par sa
  signature, score 0 à 1, accepté à 0,75 et sans rival à 0,05 près ; revoit blocs, page suivante, liens des fiches, motifs
  d'adresses ; refait l'essai du plan par `refaire` quand le départ ne se lit plus ; relit la recette sur l'échantillon ;
  `Irreparable`, `SansCasse`), `ecrire_version` (`recette.vN.yaml` gardée, `reparations.json`). Poids et seuils écrits avant
  la mesure. Un champ non retrouvé est **retiré de la recette et dit**, jamais deviné. Guide : `docs/reparation.md`.
- Branchement : `wisp "<demande>" <adresse> --reparer` (`boucle._reprendre`, `Options.reparer`) : échantillon relu **avant**
  la récolte, récolte `--tout-refaire`, contrôle de qualité comparé aux signatures après (une seule réparation, jamais de
  boucle) ; un arrêt de la sentinelle (`arret` du résumé) n'est pas une casse. `fabrique.Fabrication.modeles` : les pages
  qui ont servi à écrire la recette (la source des signatures). `boucle._produire` : profil, plan, essai, fabrique (partagé
  avec la réparation d'une méthode entière).
- Banc : `tests/banc_perturbations.py` (les faux sites du banc des méthodes, perturbés entre deux récoltes : classes
  renommées, champ déplacé, clé JSON, liste JSON, API, pagination, valeurs neuves, champ supprimé), `tests/test_reparation_banc.py`
  (`uv run python -m pytest tests/test_reparation_banc.py -q -s`, environ 15 s : champs retrouvés et exactitude),
  `tests/test_reparation.py`, `tests/test_cli_reparation.py`. Rapport : `docs/essais/reparation-2026-12-04.md`.

## Carte du code : la boucle se souvient (étape 8 de la boucle produit, branche `memoire-methodes`, 06/12/2026)
- `src/wisp/methodes_gardees.py` : `cle_de(adresse, champs)` → `Cle` (hôte avec port non standard, `forme_de` : chemin à la forme près
  `{n}`/`{id}` + **noms** des paramètres, champs triés, empreinte), `Souvenir` (méthode, recette sans autorisation, signatures, `cout` du
  plan complet), `Memoire` (`lire` → souvenir + avertissements, `ecrire` atomique et versionné, `lister`, `oublier`), `NonGardable`
  (cookie, jeton, en-tête d'identification, paramètre d'adresse qui en porte le nom), `adapter` (recette remise à l'adresse, au nom et à
  l'autorisation d'aujourd'hui ; `None` si un départ n'est pas du site demandé). Dossier : `$WISP_METHODES`, sinon
  `$XDG_STATE_HOME/wisp/methodes`, sinon `~/.local/state/wisp/methodes` (**hors dépôt** ; `tests/conftest.py` le rend temporaire).
- `boucle._repartir_de_la_memoire` (après la garde d'entrée, jamais avant) remet recette et signatures dans la sortie puis appelle
  `_reprendre(…, suivi=)` : vérification sur 2 ou 3 pages (`_acces_de_verification` : cran de transport gardé via
  `Services.regler_transport`, Chrome pour une recette `navigateur`), puis récolte ; `Suivi` dit l'état (`verification_passee`,
  `reparee`, `plan_complet`, `absente`), le gain, et si la récolte finale est propre. Un champ que la réparation ne retrouve pas →
  `_plan_complet` (le plan donne plus). `_garder_la_methode` (dans `_fin`) n'écrit que pour une passe réussie et propre. `--essai` et
  `--reparer` ne lisent ni n'écrivent la mémoire. `Options.memoire` à `None` (`--sans-memoire`, tests de `lancer`) = rien.
- CLI : `wisp "<demande>" <adresse> --sans-memoire` (la mémoire des **méthodes** seulement, pas celle des épisodes) ;
  `wisp memoire methodes [HÔTE] [--json]`, `wisp memoire oublier-methodes HÔTE [--cle EMPREINTE]`. Guide : `docs/memoire.md`.
- Banc : `tests/test_methodes_gardees.py` (clé, rangement, secrets, fichier abîmé, un site n'en sert jamais un autre),
  `tests/test_cli_methodes_gardees.py` (deux passes, site qui change → réparée, site tout autre → plan complet, `--sans-memoire`,
  oubli, mémoire abîmée, garde d'autorisation). `scripts/banc_sites_reels.py` : chaque cas passe **deux fois** (`deuxieme_passe`, dossier
  des méthodes du banc = `<sortie>/methodes`), la section « La mémoire des méthodes » du rapport donne temps, requêtes, gain ; le débit
  se mesure avec `--sans-memoire`.

## Carte du code : installation, serveur Linux, essais réels (branche `installation`, 06/12/2026)
- `scripts/verifier_installation.sh` : les lignes `#README:` sont les commandes de la section « Installation » du README, mot pour mot
  (`tests/test_installation.py` les garde d'accord, dans l'ordre). Installation **éditable** (`uv tool install --editable .`) : `reglages.RACINE`
  (`parents[2]` de `reglages.py`) sert à écrire `outputs/` et `qualite.DOSSIER_SEUILS` à lire `docs/essais/` ; installé non éditable, l'un
  tomberait dans le dossier de l'environnement de l'outil et l'autre ne trouverait rien. Le dossier cloné doit donc rester.
- `Dockerfile` + `.dockerignore` : Python 3.12 slim, `uv sync --frozen --no-dev` (éditable, dans `/opt/wisp`), Chromium de Patchright
  dans `/opt/navigateurs`, Xvfb (`xvfb-run` en tête du point d'entrée), utilisateur `wisp` (1000), `VOLUME /opt/wisp/outputs`.
  `.dockerignore` garde `src`, `scripts`, `exemples`, `experiences`, `docs/essais`. Guide : `docs/serveur.md`. Banc : `scripts/banc_conteneur.sh`
  (lignes `#CAS <nom>` = cas de `banc_sites_reels.py`, un test les garde existants).
- Canal du navigateur : `moteur.canal_disponible(canal, hote_os)` / `chrome_installe()` ; `DriverWisp.__init__` remplace `channel: chrome` par
  `None` (Chromium de Patchright) sous Linux sans Chrome, journalise (`_avertir_canal_de_repli` à `open()`) et écrit `canal_repli` dans
  `configuration()`. Jamais de repli sur macOS ni Windows. `navigateur._garder_le_mac_eveille` ne dit rien hors macOS.
- `scripts/essais_reels.yaml` (sept essais : lot du 05/12 et leboncoin ; attendus = objectifs) et `scripts/rejouer_essais.py`
  (`charger_liste`, `arguments`, `lancer`, `lire_obtenu`, `juger`, `bilan`, `dossier_du_lancement`) : traces sous `outputs/essais-<date>[-N]/<nom>/`
  (`essai.json` de wisp, `journal.txt`, `execution.json`) et `bilan.md`. Guide : `docs/essais/a-rejouer.md`.

## Carte du code : corrections des essais réels du 06/12/2026 (branche `essais-reels`)
- `pages_gardees.py` : garder les pages lues (`--garder-pages`, `Gardeur` : `NNN-<étape>-<hôte>.<ext>` + `index.jsonl`, secrets masqués par
  `masquer_adresse`, bornes 200 pages / 5 Mo / 100 Mo) et les rejouer (`--rejouer-pages`, `Rejeu`, `PageAbsente`). État global
  (`activer_garde`, `activer_rejeu`, `desactiver`, `noter`, `definir_etape`) ; points d'entrée uniques : `rapide.MoteurRapide._envoyer`,
  `lire_nu`, `lire_borne`, `parcours.MoteurDriver.lire`, `robots_lecteur.LecteurRobots._client`. En rejeu : `navigateur.DriverRejeu`
  remplace Chrome (le relevé des appels d'API observés n'est pas rejoué). Branché dans `cli._demande` (`_demande_avec_pages`).
- `plan._Mesure.cause` / `dire` : la cause précise du rejet de chaque méthode, composée dans `essayer` (`« M6 : aucune liste repérée »`).
- Mémoire des méthodes par lot : `WISP_METHODES=<lot>/methodes` (`rejouer_essais.environnement`, `banc_sites_reels.isoler_les_methodes`) ;
  `cli._memoire_des_methodes` ne la lit pas en rejeu ni sur un hôte local sans `WISP_METHODES`.
- Sitemap borné : `parcours.SITEMAP_FACTEUR_PAGES` (10) et `SITEMAP_PLANCHER` (20) ; avec `--essai` ou `--pages-max`, le sitemap n'est pas mis
  en file en entier (`bornee_a`, `restantes` dans l'événement) et `reprendre` continue où il s'est arrêté.
- Pagination dans un paramètre JSON : `recettes.Suite.dans` (clé de l'objet JSON du paramètre, `filters={"from":0}`), appliquée par
  `liens_suite`, reconnue par `pagination.reconnaitre` (`_parametres_json`) ; la fabrique n'écrit alors que le chemin dans le motif `url`.
- Lien d'une ligne d'API (`lien_fiche.py`) : `lien_du_site` (jamais un document ni un autre site ; une IP ou `*.localhost` est un seul site),
  `plan._cle_json` écarte la clé de lien dont les valeurs ne sont pas des pages du site ; sans lien de fiche, `plan.apprendre_le_lien`
  apprend un modèle d'adresse des `<a href>` de la page de liste (`Etape.depart`, ou la page rendue quand la servie est une coquille), écrit
  en `gabarit` sur la clé d'identifiant (`fabrique._lien_depuis_l_identifiant`) ; sinon le lien reste vide et la cause est dite. Trois
  modèles, dans cet ordre : **exact** (seul l'identifiant varie) ; **à correspondances** (`lien_fiche.modele_a_correspondances` : pour chaque
  morceau du chemin et la requête, *une* source qui reproduit tous les exemples : champ brut, `{champ|adresse}`, ou table apprise
  `{champ|table:champ}` si le champ est présent partout, un pour un et à valeurs répétées ; un morceau constant est écrit tel quel et les
  champs constants qui l'expliquent sont **surveillés** (`surveille`) ; deux sources pour un morceau = pas de modèle, jamais de choix
  arbitraire ; aucune requête de preuve) ; **raccourci**, prouvé par requêtes seulement si la fiche répond 2xx, n'est pas un défi et porte
  une valeur de l'annonce absente de l'adresse (`lien_fiche.page_porte_l_annonce` : une coquille de site à page unique ne prouve rien).
  La recette écrit `gabarit` + `tables` + `surveille` (`recettes.Champ`, rendu par `lien_fiche.rendre`, le même code à l'essai et à la
  récolte). **Limite** : une valeur jamais vue (une annonce de 7 pièces, une autre ville que celle de la recherche) donne un lien vide et une
  alerte qui nomme le champ et la valeur, jamais un lien deviné. `lien_fiche.meme_site` suit `hotes.meme_site`/`meme_domaine` (un suffixe
  partagé comme `co.uk` ne fait pas un site ; la machine locale reste un seul site).
- L'essai juge comme la récolte : `plan.comme_la_recolte` (lien hors site ou mal typé = vide). `fabrique._cle_de` ne prend un lien comme clé
  que s'il est rempli partout. `qualite._controler_collection` : des lignes lues et aucune gardée = `BLOQUÉ` (`_pourquoi_aucune`) ;
  `parcours._conclure` rend alors le code 1.
- Défi au départ : `boucle.DEFI` (code 3), `_defi_du_depart` (seulement si la page a répondu : sans statut, code 1 « aucune réponse du site ») ; aucun contournement ajouté. M7 tente aussi M4 sur la page rendue :
  `plan._json_de_la_page_rendue`, `ResultatMethode.bloc_rendu`, `plan.etape_retenue`, `fabrique.fabriquer` (M7 avec bloc : moteur navigateur).
- Tests : `test_pages_gardees.py`, `test_plan_motifs.py`, `test_sitemap_borne_essai.py`, `test_pagination_json_encode.py`, `test_lien_fiche.py`,
  `test_bienici_bout_en_bout.py` (faux site `banc_bienici.py`), `test_verdict_sans_ligne_gardee.py`, `test_defi_depart.py`, `test_m7_json_rendu.py`.

## Carte du code : essais réels du 07/12/2026, tour 2 (branche `essais-reels-2`)
Jugés sur les **valeurs attendues** des pages gardées du lot (`outputs/essais-2026-12-07/<nom>/pages`, lecture seule).
- `scripts/accepter_lot.py` + `scripts/essais_attendus/2026-12-07.yaml` : rejoue un lot hors ligne (sortie temporaire, aucun réseau) et compare
  `code`, `methode`, `lignes` (récolte), `liste` (la `liste_lue` de `essai.json`), `fiche_demandee` (arrêt `PageAbsente` sur une adresse
  attendue), `arret_contient`, `identique_au_lot` (ewrc : `essai`, `arret`, `methode` inchangés). Une espace insécable vaut une espace.
  `uv run python scripts/accepter_lot.py <lot> --attendus <yaml> [nom…]` : code 0 si tous tenus.
- Appels d'API observés par Chrome gardés (`pages_gardees.APPEL`, `Rejeu.appels_observes`) et rejoués par `navigateur.DriverRejeu.releve_json`.
- Données structurées schema.org d'une fiche = source de champs (`fiches_structurees.py`, `plan.lignes_structurees`, `fabrique._page_de_fiche`) ;
  une valeur identique dans toutes les fiches (≥ 3 pages différentes) est rejetée (`reperage._regle_des_constantes`) : foncia.
- Repérage des cartes (laforet, iad) : `reperage.blocs_candidats` (les groupes de blocs répétés, `liste_fiches.blocs_et_lien` prend le premier qui
  porte un lien par bloc) ; budget de recherches **partagé équitablement** entre les champs (`reserve`), un échec de sélecteur n'est pas gardé
  d'un champ à l'autre ; `_selecteur_unique` essaie la descendance puis l'enfant direct (`>`) ; un attribut `data-*` lu n'est pas contaminé par
  les autres `data-*` de l'élément ; un attribut de suivi n'est jamais un titre ; le lien d'un titre se lit avant les liens des photos ;
  deux candidats numériques qui lisent la même valeur (« 420 000 € » et `data-…-price`) ne sont pas ambigus ; la surface sans classe ni
  place fixe se lit par son **contenu** (`reperage._sources_par_unite` : `li:contains("m²"):not(:contains("terrain"))`).
- M9 garde la liste lue avant les fiches (`ResultatMethode.liste_lue`, aussi M1–M3, M4 et M4 sur page rendue) : une fiche absente du rejeu
  (`PageAbsente`, motif jusqu'à 300 signes) n'efface pas les valeurs. `essai.json` n'écrit `liste_lue` que pour une méthode retenue ou en
  échec, et `hotes_admis` que s'il est rempli (un essai sans eux garde le même fichier : ewrc).
- M5 : le sitemap n'est lu que pour les adresses qui ont la **forme des liens de fiche de la page de départ** (`plan._qui_ressemblent_aux_fiches_de_la_liste` :
  au moins 3 liens, chacun avec un identifiant de 4 chiffres ou plus ; des liens de rubrique ne filtrent rien) : iad.
- Périmètre (openfoodfacts) : `comme_la_recolte(…, hotes_en_plus)` juge un lien par `qualite._dans_le_perimetre`, la fonction de la récolte, sur
  `hotes_du_site` des adresses de l'essai ; une fiche sur un autre sous-domaine du même parent (`hotes.meme_domaine`, jamais un suffixe
  partagé) n'est suivie qu'après la lecture de `https://<hôte>/robots.txt` ; l'hôte **exact** est alors dans `ResultatMethode.hotes_admis` et
  dans les hôtes de la recette (`fabrique`). `lire_les_fiches` dit pourquoi un hôte n'est pas admis. La marque n'est jamais tirée du nom.
- bienici : page de liste servie = coquille → `apprendre_le_lien(…, lire_rendu, exacts_d_abord=True)` lit les adresses exactes de la page rendue
  (`lien_fiche.liens_exacts`, ville/type/requête compris) ; `modele_a_correspondances` les explique par `adTypeFR`, `city` (constants,
  surveillés), `propertyType` et `roomsQuantity` (tables apprises) : la recette écrit le lien, code 0 sur le lot du 07/12 (`fabriquer(…, rendu=)`
  passe la page rendue à `_api`). Voir `docs/essais/a-rejouer.md`.
- leboncoin : un défi que Chrome a passé et dont des annonces ont été lues n'est plus un code 3 (`boucle._a_lu_des_annonces`) ; M4 lue sur la page
  rendue est la méthode **retenue** (`plan.essayer` : `retenue` = M4, l'étape jouée reste celle du navigateur, `etape_retenue` par `rang`) ; un champ
  vide dans tous les éléments de la liste en dit la cause (`plan._champs_absents_de_la_liste`). Les fiches d'une liste lue sur la page rendue (M7 puis M4, `bloc_rendu`) dont un champ est vide partout sont lues par **le même Chrome** (`plan._fiches_du_meme_chrome`, `pages_lues.py`) : mêmes cookies, six fiches comme en HTTP, un **plan de lecture humaine** entre deux fiches (`pages_lues.LecteurDeFiches` branche `lecture.PlanDeLecture`, 08/12 : durée de chaque fiche log-normale de 3 à 8 s, médiane 5 s, bornes = les deux premières valeurs de `rythme.PRUDENT.delai_s` même en rythme rapide, graine = l'hôte de la liste ; lue vite sous 5 s, en entier au-dessus, l'attente n'étant que le reste de la durée après l'interaction ; au plus une fiche déjà lue revue par lecture, un refus à la relecture arrête tout ; source de durées injectable `lecture.SourceDeDurees`, rien de réel branché ; aucune attente, relecture ni tirage sur un hôte local ni au rejeu hors ligne) ; un défi sur une fiche se passe comme sur la liste (`MoteurDriver.lire_fiche` appelle le passage existant du pilote, interaction légère) ; **arrêt net à la première fiche qui reste un défi ou un refus** : aucune autre fiche n'est ouverte, les fiches lues avant gardent leurs valeurs, les autres lignes ce que la liste a donné, message « défi sur la fiche <n> (<fournisseur>) non passé : aucune autre fiche ouverte », code 1. `--defis non` coupe la lecture. Jamais la page 2 (la recette dit « pagination non vérifiée »). La récolte `--essai` ne rouvre rien (`MoteurDePagesLues`). La recette écrite : `moteur: navigateur`, `rythme: prudent` (hôte non local) ; la récolte lit les fiches comme l'essai, la sentinelle l'arrête sur une fiche qui reste un défi. Lot composé hors de git : `scripts/composer_lot.py`, attendus `2026-12-07-4-compose.yaml`.
- Tests du tour 3 : `test_lien_correspondances.py`, `test_lien_preuve.py`, `test_recettes_correspondances.py`, `test_lien_fiche.py` (sites).
- Tests : `test_accepter_lot.py`, `test_appels_observes.py`, `test_fiches_structurees.py`, `test_reperage_cartes.py` (extraits inventés),
  `test_hotes_des_fiches.py`, `test_liens_page_rendue.py`.

## Carte du code : essais réels du 07/12/2026, tour 4 (branche `essais-reels-4`)
Lot de l'après-midi (`outputs/essais-2026-12-07-2`, attendus `scripts/essais_attendus/2026-12-07-2.yaml`) : les **deux lots** sont acceptés 7 sur 7.
- `accepter_lot.py` : `aucun_champ_contient: {ville: "à vendre"}` (aucune ligne de l'échantillon) et `{commence_par: "…"}` (début d'un long texte).
- **Données structurées champ par champ** (iad) : `fiches_structurees.prefere(structure)` ne compare plus le nombre de champs ; un champ que la
  structure donne sur `PART_MIN` des fiches est lu par elle, le repérage HTML ne lit que les autres (`plan.lignes_structurees(…, reperes)`,
  `fabrique._page_de_fiche` : deux enregistrements `fusion` par le lien ; M9 : `liste_fiches.repartir(…, htmls=)`, `ou = "structure"`,
  `DeuxNiveaux.structure`, enregistrement `json` en plus sur la page `fiche`). Un texte qui n'est qu'une adresse (microdonnée `brand` d'un lien) n'est
  pas la valeur d'un champ texte (`_scalaire`).
- **Le nom du site n'est la valeur d'aucun champ** (web-scraping.dev : `Product.brand` = « web-scraping.dev » sur toutes les fiches) :
  `fiches_structurees.noms_du_site(adresses, htmls)` = nom d'hôte sans `www.`, domaine sans suffixe (`foncia`), `og:site_name`, comparés sans casse.
  Rejeté, motif dit, quelle que soit la source : structurée (`chercher(…, adresses)`, `Structure.noms`, `lire`) et HTML (`reperer(…, noms_du_site=)`).
- **Constante structurée contre HTML qui varie** : un champ que la structure donne identique sur toutes les fiches (≥ `FICHES_MIN`) alors que le repérage
  HTML en lit des valeurs différentes d'une fiche à l'autre n'est pas lu par la structure (le HTML le lit) ; motif dit dans `Structure.rejets`
  (`_constante_contre_html`). Structuré qui varie, ou commun et d'accord avec le HTML : gardé. Tests : `test_nom_du_site_et_constantes.py`.
- **Garde-fou « liste de liens »** (`reperage._liste_de_liens`) : un champ texte dont l'élément contient ≥ 2 liens vers des adresses différentes est
  refusé, motif dit (« liste de liens »), pour les fiches et les cartes. **Exception** : chaque lien porte lui-même l'indice du champ
  (`itemprop="brand"` sur chaque lien) — la page dit que c'est la valeur ; les liens d'une même facette sans `itemprop` ne passent **pas** (rien n'est deviné).
- **Fiches lues en HTML après une liste JSON** (openfoodfacts, `plan.FichesHtml`, `fiches_en_html`, `lire_les_fiches` → `Fiches.html`) : quand aucun
  objet du bloc JSON des fiches ne porte le champ vide, ses sources sont celles de M9 (structure, puis repérage HTML) sur ≥ 3 fiches qui redisent
  le lien de la liste ; la recette (`fabrique._fiche_en_html`) a un enregistrement `json` et/ou un enregistrement HTML, `fusion` par le lien.
  Une espace avant une virgule n'est que de la mise en page (`reperage._texte`, `recettes._nettoyer`). La marque n'est jamais tirée du nom.
- Tests : `test_champ_par_champ.py`, `test_fiches_html_apres_json.py`, `test_accepter_lot.py`.

## Carte du code : essais réels du 07/12/2026, tour 5 (branche `essais-reels-5`)
Lot de 16 h (`outputs/essais-2026-12-07-3`, attendus `scripts/essais_attendus/2026-12-07-3.yaml`) : les **trois lots** sont acceptés 7 sur 7.
- **Famille de types** (`fiches_structurees.FAMILLES`, `NON_BIENS`, `Structure.famille`) : une règle de données structurées vise `Accommodation` et ses
  sous-types (ou `Product` et les siens), écrite en clair (`[@type=Accommodation|Apartment|…]`), jamais l'agence, l'organisation, la personne, le site,
  le fil d'Ariane ; `lire` compare les types sans casse.
- **Formes d'adresse** (`liste_fiches.formes_des_adresses`, `echantillon_varie`, `motif_de_la_liste`, `FENETRE_DE_FORMES`) : une fiche de chaque forme
  d'abord, parmi les `pages + pages_en_plus` premières adresses (le fichier des seuils : un test les garde d'accord), jamais une requête de plus ni une
  page hors de celles que l'essai lit ; le motif de l'url des fiches (`fabrique`, M9) est appris sur tous les liens de la liste. Branché dans
  `plan._liste_puis_fiches` et `fabrique` (M9).
- **Faux plein** : `reperage` applique `_liste_de_liens` aux valeurs trouvées par un libellé ; `fabrique` M9 n'écrit ni n'affiche le repérage HTML d'un
  champ que la structure lit.
- **Vide dans la source** : `json_embarque.vide_dans_la_source` (clé présente, valeur vide ; `evaluer(…, garder_les_null=True)`), `recettes.Enregistrement.vides_source`,
  colonne `etat.enregistrements.vides` (migration ajoutée), `_vide_dans_la_source` sur la ligne (une fiche qui remplit le champ efface la marque),
  `qualite.vides_dans_la_source` (chiffres et rapport), `plan.ResultatMethode.vides_dans_la_source` (journal de l'essai, `essai.json` quand il y en a).
  `rejouer_essais.Obtenu.vides_source` / `obtenu_de_lignes` / `juger` : un vide marqué ne fait pas manquer `champs_a_100`, un vide sans marque si ;
  `accepter_lot.py` : `rejouer_essais: tenu` et `{contient: …}`.
- Tests : `test_famille_de_types.py`, `test_faux_plein_libelle.py`, `test_m9_formes_bout_en_bout.py`, `test_vide_dans_la_source.py`, `test_accepter_lot.py`,
  `test_rejouer_essais.py`.

## Pièges
- **Modules du parcours** : ce qu'un module de `parcours/` pose et qu'un autre lit ou appelle (attributs, méthodes)
  se déclare aussi dans `parcours/socle.py`, dont chaque module hérite. Sans lui, `uv run pyright` voit une erreur
  (« attribut inconnu de `_Lot*` ») là où le code marche. Guide : `docs/types.md`.
- Sans `--robots` (le défaut depuis le 05/12) le `Crawl-delay` n'est pas appliqué. Avec `--robots`, il fixe un plancher que ni le transport ni la concurrence ne baissent : web-scraping.dev demande 2 s,
  donc ses 5 requêtes de récolte de témoignages valent au moins 10 s. Les pages déjà lues par le profil et l'essai n'attendent pas.
  Minimum d'une commande = (requêtes réellement envoyées − 1) × Crawl-delay : produits M9 de web-scraping.dev (18 requêtes,
  `scripts/trace_requetes.py`) = 34 s pour 35,8 s mesurés ; seules la requête du sitemap (essai M5) et les pages de liste
  que la borne `--pages-max` n'exigerait pas dépasseraient ce plancher, et la lecture dans l'ordre des liens d'abord est celle
  qui donne les 10 lignes attendues sous la borne : le reste (1,8 s) est le temps des requêtes elles-mêmes.
- Chrome ne contourne pas le mandataire bloquant pour `x.localhost` avec la seule règle `*.localhost` : `base.liste_directe`
  ajoute `localhost` (sans quoi `ERR_PROXY_CONNECTION_FAILED`, aucune page lue sur les hôtes simulés).
- Sur le faux site à hôtes simulés, un 403 ou un 429 voulu met l'identité en alerte pour une heure (ou la bannit) :
  `scripts/mesure_decision.py` la remet en service entre les passes ; ne pas le faire hors banc.
- Le lot final de la mesure hors ligne ne se relit pas : ne jamais changer un seuil après avoir vu un résultat.
- Deux Chrome pilotés par Playwright en mode synchrone ne cohabitent pas dans un même fil : fermer un cran navigateur
  avant d'en ouvrir un autre (`escalade._fermer_le_cran`). Les faux crans des tests ne le voient pas.
- `wisp/__init__.py` importe le pilote du navigateur : tout `import wisp.x` le charge à l'exécution.
- Les tests isolent la mémoire par `WISP_MEMOIRE` (fixture automatique de `tests/conftest.py`).
