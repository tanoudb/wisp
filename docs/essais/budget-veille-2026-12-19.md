# Le budget de volume par hôte entre deux cycles de `wisp recolte veiller` — `--budget` et `--plafond HOTE=N` (19/12/2026, core, carte `t_c0614a3b`)

Pièce restante de E2 « planificateur de service » écrite dans `docs/architecture-souveraine-2026-12-09.md`
(« budget par hôte entre passes ») et de la ligne « la même cible, indéfiniment » de
`docs/objectif-wisp-2026-12-09.md` (« budget par hôte entre cycles »), après `sources.BudgetVolume`
(`etat`, `sauver_budget`, `charger_budget`), `--budget` sur `scripts/recolter_sources.py` (`t_137ccfab`)
et sur `wisp recolte lancer` d'une recette qui déclare `sources:` (`t_fb679fb4`,
`docs/essais/budget-recette-2026-12-19.md`), et les heures calmes de `wisp recolte veiller`
(`t_093b73a8`, fusion `95d8bbf`, `docs/essais/veiller-heures-calmes-2026-12-19.md`).

Avant : `wisp recolte veiller` n'avait aucun budget de volume par hôte : chaque cycle relisait ses
recettes quelle que soit la charge déjà envoyée à l'hôte (une recette à intervalle court pouvait dépasser
la politesse d'un site). Un cycle envoie N pages à l'hôte (la première passe 10 pages — 2 listes et 8
fiches — puis 2 pages par cycle : une liste, fiches évitées par l'état) et chacune compte dans
`BudgetVolume` quand le budget est posé : `parcours/pages.py` l'enregistre **par page demandée** (la sonde
le mesure : 10 pages, 10 requêtes, 10 événements), pas par requête. Aucun seuil, aucune valeur, aucun
réseau changé.

## Ce qui change (une chose)

`src/wisp/sources.py` :

- **`BudgetVolume.plafonds`** : les plafonds par hôte (réglages de l'opérateur), en copie.
- **`BudgetVolume.attente_pour(hote, ip=None, demande=1)`** : secondes avant que le budget laisse
  `demande` page(s) de plus à cet hôte (et à cette adresse) — 0 s s'il les laisse maintenant, sinon le
  temps jusqu'à ce que les plus vieilles mesures de la fenêtre expirent assez pour que
  `volume + demande <= plafond × marge` (l'horloge du budget, la même comparaison que `decision` ; le plus
  long des niveaux qui refusent) ; `ValueError` si attendre n'y suffit pas (`plafond × marge < demande`,
  un plafond trop bas n'a jamais de place) ou `demande <= 0`.

`src/wisp/veille.py` :

- **`FENETRE_BUDGET_S = 3600.0` et `MARGE_BUDGET = 0.8`** : la fenêtre et la marge de la commande
  multi-source (`multisource.PlanSources`), un test les garde d'accord.
- **`attente_du_budget(budget)`** : pour chaque hôte plafonné (`budget.plafonds`),
  `attente_pour` donne les secondes avant une page de plus ; rend `(hôte, délai)` de l'hôte qui fait
  attendre le plus longtemps (à égalité, l'ordre des plafonds) ; `None` si aucun hôte plafonné n'est à son
  seuil.
- **`ConfigurationVeille.budget: BudgetVolume | None = None`** et **`BilanVeille.attentes_budget: int = 0`** :
  sans budget, rien ne change (mêmes retours, mêmes journaux, même `BilanVeille`).
- **`veiller()`** : avant d'ouvrir un cycle, si un hôte plafonné est à son seuil (`attente_du_budget`),
  aucune passe n'est lancée : la veille calcule le délai jusqu'à ce que la fenêtre le laisse lire
  (`attente_pour`), écrit une ligne au journal
  (`{"cycle": cycles, "horodatage": …, "budget": true, "hote": …, "attente_s": délai, "reprise": …}`),
  compte une attente (`BilanVeille.attentes_budget`) et **attend** (`attendre_un_peu` : `arret.wait` pour
  le vrai sommeil, donc `SIGTERM` réveille comme les heures calmes ; `dormir` donné par un test reçoit le
  délai), puis reprend. Les cycles ne sont pas comptés pendant l'attente. Les heures calmes restent
  consultées d'abord ; l'intervalle, le backoff, la fenêtre de pic et les arrêts (`trouve`,
  `alerte_site`, `interrompue`) restent ceux d'aujourd'hui.

`src/wisp/cli/recolte/veiller.py` :

- `--budget FICHIER.json` et `--plafond HOTE=N` (répétable) sur `recolte veiller` (`_ajouter_veiller`) :
  un seul `BudgetVolume` par commande (horloge murale `time.time`), partagé entre les cycles et les
  recettes. Le budget est **relu** avant toute page par `sources.charger_budget` (les mesures encore dans
  la fenêtre, les plus vieilles écartées ; fichier absent = un budget neuf) et **écrit** à la fin par
  `sources.sauver_budget` (fichier temporaire à côté puis remplacement, dossier créé au besoin), dans un
  `finally` : même sur un code non nul (alerte de site) ou un `KeyboardInterrupt`. Un `OSError` d'écriture
  est dit (`Budget non écrit : …`) et rend le code non nul s'il était 0. Un fichier illisible
  (`sources.BudgetIllisible`) est refusé avant toute page : `RefusParcours`, code 2, fichier jamais
  remplacé. Les mesures reprises sont dites : `Budget relu : N événement(s) encore dans la fenêtre.`
- La passe reçoit `Options(budget=…)` et `sources_ordre` (un candidat par hôte plafonné que ses
  `hotes:` reprennent, dans l'ordre des plafonds ; `Protection.OUVERTE`) : `parcours/pages.py` compte
  chaque page demandée, `sources.choisir_source` avant la page suivante et la passe s'arrête à son seuil
  (`statut` « budget »).
- `--plafond` sans `--budget` → `RefusParcours` (code 2, avant toute page) ; `--budget` sans aucun
  plafond → code 2 (« au moins un plafond par hôte attendu (`--plafond HOTE=N`) : aucune valeur n'est
  devinée ») ; un `--plafond HOTE=N` mal formé (sans `=`, hôte vide, joker ou nom à schéma, N non entier
  ou < 1, plafond qui ne laisse aucune page — `plafond × marge < 1`, donc 1 —, hôte donné deux fois), ou un
  hôte plafonné que les `hotes:` d'une recette ne reprennent pas (« aucun plafond applicable ») : code 2,
  avant toute page, aucun dossier écrit.
- Le bilan dit `, N attente(s) au budget` seulement s'il y en a eu. **Aucun plafond par défaut n'est
  deviné** : le plafond par hôte est un réglage de l'opérateur (`--plafond HOTE=N`). Sans `--budget`, rien
  ne change (aucun fichier, aucun budget : les recettes sont relues à chaque cycle).

## Mesure avant / après

Sonde `ecosysteme-hermes/cache/budget-veille-2026-12-19/sonde.py` (hors dépôt, SSD ; aucun réseau : un faux
site local `127.0.0.1` et des horloges factices qui avancent de `dormir`), sorties `avant.json` et
`apres.json` dans le même dossier :

| Mesure | avant (HEAD, `95d8bbf`) | après |
|---|---|---|
| `BudgetVolume.plafonds` / `attente_pour` | absents (`AttributeError`) | copie des plafonds ; 2 pages sur plafond 3 (`marge 0,8` : 2 permises) → `decision` « basculer », `attente_pour` 3600 s, 3500 s à +100 s, 0 s et « continuer » à +3600 s ; plafond 1 → `ValueError` « attendre n'y suffit pas » ; hôte sans plafond → 0 s |
| `veille.FENETRE_BUDGET_S` / `MARGE_BUDGET` | absents | 3600.0 / 0.8, égaux à `PlanSources` |
| `ConfigurationVeille(budget=…)` / `BilanVeille.attentes_budget` | `TypeError` / absents | acceptés |
| `veiller` avec budget (3 cycles, intervalle 0, plafond 2) | budget absent | passes à t0, +3600 s, +7200 s (`[3600.0, 3600.0]` dormis) ; `BilanVeille(cycles=3, passes=3, alertes=0, arret="cycles", calmes=0, attentes_budget=2)` ; journal 5 lignes `(cycle 1, attente, cycle 2, attente, cycle 3)`, attente : `budget` vrai, `hote` `127.0.0.1`, `attente_s` 3600.0, `reprise` `2026-12-19T13:00:00+00:00` puis `14:00:00+00:00` |
| `veiller` sans budget | 3 cycles, 3 passes, 14 requêtes (10, 2, 2 pages), aucun dossier budget | **idem** (inchangé) |
| `wisp recolte veiller r.yaml --budget b.json --plafond 127.0.0.1=2 --cycles 3 --intervalle 0` | code **2**, `unrecognized arguments: --budget …`, 0 requête | code **0**, 3 cycles, 3 passes, **3 requêtes** (1 page par cycle), `2 attente(s) au budget` ; journal 2 lignes `budget` (`hote`, `attente_s` 3600.0, `reprise`) ; fichier : version 1, fenêtre 3600, marge 0,8, plafonds `{127.0.0.1: 2}`, 1 événement à 14:00 |
| 2e commande, même fichier (1 cycle) | code 2 (`--budget` inconnu) | code 0, `Budget relu : 1 événement(s) encore dans la fenêtre.`, 1 attente, **1 requête** de plus (page uniquement après la fenêtre), fichier 1 événement à 15:00 |
| deux recettes, même budget (plafond 3, 2 pages par cycle) | code 2 (`--budget` inconnu) | code 0, 2 cycles, 4 passes, **4 requêtes**, 1 attente ; journal : les 4 passes en `statut` « budget », 2 pages par cycle prises par la 1re recette (`catalogue-a`, `catalogue-b`, `catalogue-a`, `catalogue-b`), la 2e s'arrête à son seuil sans page ; fichier 2 événements |
| sauvegarde sur un code non nul | code 2 (`--budget` inconnu) | code 1 (`alerte_site`), fichier écrit : 2 événements (la liste puis la fiche d'une page de défi, comptée avant la lecture), aucun `.tmp` laissé |
| budget illisible (`{pas du json`) | code **2**, `unrecognized arguments: --budget …`, fichier intact | code **2**, « Refus : budget illisible : … JSON invalide (…) », 0 requête, aucun dossier de sortie, fichier **jamais remplacé** |
| `--budget` sans `--plafond` | code 2 (`--budget` inconnu) | code 2, « Refus : --budget : au moins un plafond par hôte attendu (`--plafond HOTE=N`) : aucune valeur n'est devinée », 0 requête |
| `--plafond` sans `--budget` | code 2 (`--plafond` inconnu) | code 2, « Refus : --plafond ne va qu'avec --budget : … », 0 requête |
| `--plafond` invalide (`127.0.0.1=1`, `127.0.0.1`, `127.0.0.1=abc`, `*.localhost=10`, `127.0.0.1=2` deux fois) | code 2 (`--plafond` inconnu) | code 2, message dit (« aucune page », « HOTE=N attendu », « entier positif », « hôte exact », « déjà donné »), 0 requête, aucun dossier |
| plafond inapplicable (`--plafond autre.localhost=3` sur une recette `127.0.0.1`) | code 2 (`--budget` inconnu) | code 2, « Refus : --budget : annonces : aucun plafond applicable (ses hôtes : 127.0.0.1) », 0 requête |
| `SIGTERM` pendant l'attente du budget (plafond 2 déjà atteint) | budget absent | `BilanVeille(cycles=0, passes=0, alertes=0, arret="interrompue", calmes=0, attentes_budget=1)` en **0,3 s**, aucune passe, une ligne `budget` au journal (`attente_s` 3600), geste `SIGTERM` rendu |
| `--essai` sur `recolte veiller` | inconnu, code 2, aucun fichier | inconnu, code 2, aucun fichier de budget (l'option n'existe pas sur `veiller`) |

Total de la sonde : **avant 28 vérifications, 22 manquements** (code 1) → **après 42 vérifications,
0 manquement** (code 0).

## Tests et vérification

- `tests/test_budget_veille.py` (neuf, **25 tests**) : `attente_pour` (fenêtre, plafond trop bas,
  adresse, hôte sans plafond), `attente_du_budget` (hôte le plus serré, aucun hôte à son seuil),
  `veiller` avec budget (3 cycles, passes à t0/+3600/+7200, `attentes_budget` 2, journal 5 lignes, ligne
  `budget` exacte), `veiller` sans budget (inchangé), `SIGTERM` réveille l'attente du budget (< 10 s,
  `interrompue`, une ligne), CLI : sans `--budget` 3 cycles 14 requêtes et aucun fichier ; deux commandes
  avec le même fichier (3 requêtes puis 1 de plus, `Budget relu : 1 …`, un événement à 15:00) ; deux
  recettes partagent le budget ; budget écrit sur `alerte_site` (code 1, 2 événements, aucun `.tmp`) ;
  fichier illisible (code 2, aucune page, fichier intact) ; `--budget` sans `--plafond`, `--plafond` sans
  `--budget`, plafond inapplicable, plafond invalide (5 textes), plafond en double (code 2, avant toute
  page) ; `--essai` inconnu (code 2, aucun fichier de budget).
- Tests touchés avec `test_veille.py`, `test_heures_calmes.py`, `test_sources.py`,
  `test_budget_parcours.py`, `test_budget_recette.py`, `test_budget_persistant.py`, `test_cli.py`,
  `test_cli_demande.py`, `test_veille_navigateur.py` : **178 verts** (12,92 s, `-n 6`).
- **23 mutations** rétablies une à une (`ecosysteme-hermes/cache/budget-veille-2026-12-19/mutations.py`,
  SHA-256 du fichier identique avant / après) : **23 / 23 tuées**, 0 survivante (attente jamais rendue,
  niveau de l'hôte ignoré, fenêtre ignorée, copie des plafonds, plafond trop bas accepté, `demande` nulle,
  attente nulle comptée, budget jamais consulté, attente non comptée, ligne sans marque `budget`, `reprise`
  = instant de l'attente, `attentes_budget` par défaut à 1, bilan sans attentes, `--plafond` sans
  `--budget`, `--budget` sans `--plafond`, plafond inapplicable, budget illisible, plafond 1, plafond en
  double, budget jamais écrit, `Options.budget` None, `ConfigurationVeille.budget` None, bilan à l'écran
  sans attente).
- `ruff check`, `ruff format --check` (518 fichiers), `pyright` : 0 erreur.
- Suite complète `-n 12` (temporaires sur le SSD, 12 min 37) : **4 241 passés, 1 échec** de navigateur
  sous charge (`tests/test_blocage_etude_reelle.py::test_un_defi_dont_le_rechargement_passe_par_une_redirection_rend_le_statut_et_le_dom_de_la_page_finale`,
  `Page.content: Unable to retrieve content because the page is navigating and changing the content` ; vert seul
  en 5,48 s), `src/wisp/navigateur.py` et `moteur.py` non touchés.

## Limites et question de conduite

- **Aucun plafond par défaut n'est deviné** : `--budget` exige au moins un `--plafond HOTE=N` (code 2
  sinon). Un plafond par défaut par hôte pour la veille (sans `sources:` déclarée) est une décision de
  conduite de l'opérateur — la question est écrite dans `notes/ia/questions-ouvertes.md`.
- `BudgetVolume.attente_pour` regarde l'horloge du budget (`time.time`) : une horloge qui recule (rare)
  n'expire pas les mesures plus tôt ; aucune valeur n'est ajustée.
- L'attente est par cycle (avant la passe) et non par page : une passe qui démarre avec de la marge peut
  dépasser le seuil de moins d'une page, comme la commande multi-source (un parcours en série : chaque page
  demandée est comptée avant la lecture, `sources.choisir_source` avant la page suivante) ; les plafonds sont
  la politesse déclarée de l'opérateur, pas un débit mesuré (`docs/objectif-wisp-2026-12-09.md`).
- Un hôte plafonné que la recette du cycle ne reprend pas (`hotes:` d'une autre recette de la même
  commande) fait aussi attendre : la veille attend qu'il soit sous son seuil avant chaque cycle. Plus
  prudent que nécessaire, jamais forcé.
- La passe d'un cycle est lancée par la commande (`wisp recolte lancer` ou le moteur donné) : avec
  `Options.budget` et `sources_ordre`, elle compte ses pages ; `veiller` compte aussi les événements que le
  budget reçoit du parcours. Les événements du fichier sont ceux de l'hôte seulement
  (`evenements`, `evenements_par_ip` tels que `BudgetVolume.etat` les écrit, `plafond_par_ip` conservé tel
  quel) ; les plafonds, la fenêtre et la marge relus restent ceux donnés à la commande.
- Aucun essai réel sur un site : la sonde et les tests utilisent un faux site local
  (`tests/site_factice.py`), aucun réseau.
