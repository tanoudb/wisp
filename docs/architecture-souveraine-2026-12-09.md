# Plan d'architecture — Wisp autonome, résilient, souverain (2026-12-09)

Ce document répond à la vision « Wisp Ultimate » **sauf deux briques**, qui sont hors périmètre et le restent :

- **la résolution de CAPTCHA et de défis** (slider DataDome, Turnstile, Akamai, clients type SurSolver/CapSolver) ;
- **l'évasion d'empreinte** destinée à tromper un WAF (Canvas/WebGL forgés, patchs JS, rotation de proxies pour
  échapper à un bannissement).

Pourquoi, en trois lignes : un CAPTCHA est un contrôle d'accès, le franchir programmatiquement engage l'utilisateur
(CGU, droit) ; un produit qui promet « n'importe quel site » promet ce qu'il ne peut ni tester ni supporter ; et une
chaîne qui dépend d'un solveur tiers ou d'un fork stealth abandonné est l'inverse de la souveraineté recherchée.

Tout le reste de la vision — autonomie, résilience, sessions, multi-source, IA locale, serveur, licences — est
planifié ci-dessous, avec des étapes qui produisent du code testable.

## 1. Les quatre piliers

1. **Souveraineté** : le cœur (récolte, décision, état, recettes) ne dépend d'aucun service externe. Un modèle local,
   un Chrome local, un SQLite local. Les intégrations optionnelles sont des adaptateurs derrière une interface,
   désactivés par défaut, remplaçables.
2. **Autonomie** : une mission (données + cibles + rythme) se poursuit seule : planifier, récolter, réparer, reprendre,
   rendre compte. L'humain fixe l'objectif et les droits.
3. **Résilience** : état durable, reprise après coupure, réparation quand le site change, budget par hôte, arrêt propre.
4. **Preuve** : chaque capacité se mesure sur un lot autorisé, avec des valeurs attendues, avant d'être annoncée.

## 2. Architecture cible

```
Mission (objectif, cibles, champs, rythme, budget, sources)
   │
   ├── Planificateur (cycles, backoff, budget/hôte, santé, arrêt propre)
   │       │
   │       ├── Sources (sélection, budget, recoupement)   ← sources.py, à brancher
   │       │
   │       └── Parcours (état SQLite, reprise, qualité)
   │               │
   │               ├── Transport (nu → empreinte curl_cffi)
   │               ├── StealthPlex (curl_cffi, wreq)      ← déjà là, sous-moteurs HTTP only
   │               └── Navigateur (Patchright Chromium)   ← déjà là, identité réelle
   │
   ├── Identités / sessions (profil Chrome, cookies, usure, un proxy par identité)
   ├── IA locale (une requête par site, sélecteurs seulement, schéma strict) ← recette_llm.py
   ├── Adaptateurs officiels (API marchande, sitemap, RSS, flux partenaire)
   └── Rapport (qualité, causes, routes de repli, bilan d'objectif)
```

Règle de conduite inchangée : à chaque réponse, `blocage.juger` tranche (`ok`, `defi`, `bloque`, `limite`, `vide`) ;
l'escalade ne monte qu'une fois par verdict ; un défi ou un refus qui résiste **arrête** la passe, il ne se résout pas.

## 3. Modules à créer ou modifier

| Module | État | Rôle | Test |
|---|---|---|---|
| `src/wisp/mission.py` | **fait le 09/12** | `Mission` (objectif, cible, champs typés, rythme, sources, repli, autorisation) ; YAML relisible hors dépôt ; états `planifiee/en_cours/bloquee/terminee` ; commande de lancement | modèle + persistance + CLI, hors ligne |
| `src/wisp/planificateur.py` | **à créer** | boucle de service : cycles, backoff, budget par hôte entre passes, heures calmes, santé, arrêt propre | horloge factice, reprises, SIGTERM |
| `src/wisp/sources.py` + `multisource.py` | **branché le 09/12** | sélection, budget, repli, recoupement (`scripts/recolter_sources.py`, `fusionner_sources.py`) | faux sites à 2 sources, divergences |
| `src/wisp/identite.py` | existant, à étendre | session persistante d'un site **autorisé** (profil Chrome, cookies), usure, renouvellement ; un proxy par identité | serveur local, coupure, reprise |
| `src/wisp/recette_llm.py` | existant | interface IA locale : `ClientOpenAI` (LM Studio/Ollama), une requête par site, schéma strict | faux serveur OpenAI, réponse hostile |
| `src/wisp/adaptateurs/` | **à créer** | API officielles (Shopify/Woo déjà détectés), sitemap, RSS, flux partenaire ; jamais un solveur | faux flux, parseurs |
| `scripts/audit_licences.py` | **fait le 09/12** | inventaire des dépendances + SPDX + refus AGPL/GPL dans le cœur ; rapport `docs/licences.md` | table figée, paquet interdit détecté |
| `deploy/` | fait (09/12) | systemd, SIGTERM, cycles, Docker | E2E local + conteneur |
| `docs/` | à tenir | décisions, limites, matrice de test | revue |

## 4. Dépendances et licences

Politique :

1. **Cœur distribuable** : MIT/BSD/Apache-2.0/PSF seulement. Aucune AGPL/GPL liée au cœur (contamination pour un
   produit distribué). Une brique GPL ne s'intègre pas au processus ; au mieux un adaptateur séparé, jamais copié.
2. **Aucune dépendance à un service** dans le chemin critique : solveurs, APIs de recettes, proxies managés sont des
   options explicites, désactivées par défaut, avec leur propre configuration.
3. **Tout ajout passe par `scripts/audit_licences.py`** avant fusion ; le nom, la version, la licence et l'usage
   sont écrits dans `NOTICE` / `docs/licences.md`.
4. **Pas de copie de code** sans vérifier la licence du fichier source et conserver l'attribution.

| Dépendance | Licence (à confirmer au dépôt) | Usage |
|---|---|---|
| Python 3.12 | PSF | runtime |
| `httpx` | BSD-3-Clause | transport nu |
| `parsel` | BSD-3-Clause | sélecteurs |
| `pydantic` | MIT | schémas |
| `PyYAML` | MIT | recettes, missions |
| `patchright` / `playwright` | Apache-2.0 (à confirmer) | navigateur |
| `curl_cffi` | MIT | empreinte TLS |
| `wreq` | MIT/Apache-2.0 (à confirmer) | repli HTTP |
| `StealthPlex` | **à vérifier** | repli multi-moteurs HTTP (déjà un extra) |
| `Scrapling` | BSD-3 (à confirmer) | inspiration seulement, pas de dépendance |
| `Crawl4AI` | Apache-2.0 (à confirmer) | inspiration (escalade, proxies) |
| `Tilion` / Fortress | **à vérifier** | candidat navigateur, **seulement si licence permissive** |
| `TitanScraper-Pro`, `ghostchrome`, `lbc` | **à vérifier** | inspiration, pas de copie |
| `SurSolver`, CapSolver | — | **hors périmètre** : aucun adaptateur prévu |

> « À vérifier » veut dire : lire `LICENSE` du dépôt à la version visée, l'écrire dans `docs/licences.md`, puis
> décider. Aucune de ces briques n'entre dans le cœur avant cette étape.

## 5. Ordre d'implémentation

Chaque étape est indépendante, testable hors ligne, et ne casse pas la précédente.

**E0 — Audit de licences et inventaire (fait le 09/12).**
`scripts/audit_licences.py` lit les métadonnées installées (`importlib.metadata`), prend le cœur dans
`pyproject.toml`, refuse AGPL/GPL, écrit `docs/licences.md` (les six dépendances du cœur sont permissives).
*Acceptation* : un test avec une licence interdite échoue ; l'inventaire réel est écrit (`tests/test_audit_licences.py`).

**E1 — Mission persistante (fait le 09/12).**
`src/wisp/mission.py` : objectif compris par `demande.comprendre` (champs typés), cible, autorisation obligatoire,
rythme, plan de sources, route de repli. YAML atomique hors du dépôt (`$WISP_MISSIONS`, sinon XDG), états
`planifiee/en_cours/bloquee/terminee`, `commande()` qui rend l'appel wisp réel, `lancer --a-blanc`.
CLI : `wisp mission creer|lister|voir|lancer`. Tests : `tests/test_mission.py` (15), `tests/test_cli_mission.py` (5).
*Acceptation* : une mission survit à un redémarrage ; sans autorisation, elle est refusée à la création ; `lancer`
passe par la garde de wisp (aucun droit donné par la mission).

**E2 — Planificateur de service (2 jours).**
Boucle au-dessus de `veille` : intervalle, backoff, budget par hôte entre passes, heures calmes, `--cycles`,
`santé` (dernier cycle, dernier succès), SIGTERM.
**Fait le 19/12** : les heures calmes (`--heures-calmes HH:MM-HH:MM` sur `wisp recolte veiller`,
`veille.HeuresCalmes` / `analyser_heures_calmes` / `est_en_heures_calmes` / `fin_des_heures_calmes`,
`ConfigurationVeille.heures_calmes`, `BilanVeille.calmes`, ligne `calme` au journal, `WISP_HEURES_CALMES` au
lanceur du service) : aucune passe dans la plage, la veille attend la fin de la plage, SIGTERM la réveille.
`tests/test_heures_calmes.py` (31), `tests/test_deploiement_linux.py`, rapport
`docs/essais/veiller-heures-calmes-2026-12-19.md`. **Fait le 19/12** : la santé (`sante.json` à côté de
`veille.jsonl` : `dernier_cycle`, `dernier_succes` dernier passe code 0 ou null, `dernier_arret`, `cycles`, `passes`,
`alertes`, `calmes`, `depuis` la première écriture) — `veille.SanteVeille` / `charger_sante` / `ecrire_sante`
(atomique) / `SanteIllisible`, `ConfigurationVeille.sante`, relue au départ et continuée après un redémarrage,
`wisp recolte etat <nom> --sante [FICHIER.json]` la relit sans la modifier (`--json` : clé `sante`), fichier absent
ou illisible refusé (code 2) ; `tests/test_sante_veille.py` (23), rapport
`docs/essais/sante-veille-2026-12-19.md`. **Fait le 19/12 aussi** : le budget de volume par hôte
entre cycles (`--budget FICHIER.json` + `--plafond HOTE=N` sur `wisp recolte veiller` : un seul
`sources.BudgetVolume` par commande, relu avant toute page et écrit dans un `finally` ; avant chaque cycle,
un hôte à son seuil n'est pas relu, la veille attend sa fenêtre — `veille.attente_du_budget`,
`BudgetVolume.attente_pour`, ligne `budget` au journal, `BilanVeille.attentes_budget`, `SIGTERM` réveille —,
aucun plafond par défaut) ; `tests/test_budget_veille.py` (25), rapport
`docs/essais/budget-veille-2026-12-19.md`. Reste : la validation sur une vraie machine (E7).
*Acceptation* : horloge factice, 3 cycles dont un blocage simulé, reprise, arrêt propre ; tests sans réseau.

**E3 — Multi-source (fait le 09/12, en deux pièces).**
Fait : `src/wisp/multisource.py` (ordre `selectionner`, budget `BudgetVolume`, repli sur échec, `toutes`/`premiere`) ;
`scripts/recolter_sources.py` (lance `wisp recolte lancer` par source, passe séparée, puis recoupe) ;
`scripts/fusionner_sources.py` (`fusion.jsonl`, `divergences.md`, aucune valeur inventée). Tests : 15 + 4 + 7.
**Fait le 19/12** : `sources:` **dans la recette** (`recettes.SourceDeclaree`, au moins deux sources, noms uniques ;
la recette reste relue et prouvée sur l'échantillon), le budget par hôte dans `parcours` (`Options.budget`,
`parcours/pages.py::_compter_la_page` à chaque page demandée, `_budget_permis` = `sources.choisir_source` avant la
page suivante, la source à son seuil arrête sa passe en `statut` « budget ») et la **commande multi-source unique**
(`wisp recolte lancer <recette>` : `boucle.lancer_sources`, `multisource.executer(..., compter=False)`, recoupement
`fusion/fusion.jsonl` + `fusion/divergences.md`, une ligne par source) ; `tests/test_recettes_sources.py`,
`tests/test_budget_parcours.py`, `tests/test_multisource_recolte.py` (12), rapport
`docs/essais/sources-recette-2026-12-19.md`. **Fait le 19/12** : le budget des sources se garde entre deux passes par
`scripts/recolter_sources.py --budget` (`tests/test_budget_persistant.py`, rapport
`docs/essais/budget-persistant-2026-12-19.md`), et le budget de la recette par `--budget FICHIER.json` sur
`wisp recolte lancer <recette>` (`tests/test_budget_recette.py`, rapport `docs/essais/budget-recette-2026-12-19.md`).
**Fait le 19/12** : le bilan de qualité de la commande multi-source (`<sortie>/resume.json` : `sources` une ligne
par source dans l'ordre de `selectionner` — `nom`, `hote`, `code`, `retenue`, `raison`, `pages` demandées,
`enregistrements`, `qualite` relus dans le `resume.json` de la dernière passe, `null` sans passe —, `fusion`
`{entites, divergences}` ou `null` ; `tests/test_bilan_multi_source.py`, rapport
`docs/essais/bilan-multi-source-2026-12-19.md`), et l'appariement des entités sans clé commune
(`docs/appariement-entites.md`).
*Acceptation* : deux faux sites, l'un bloqué, l'autre ouvert ; la récolte bascule, le rapport nomme la source et la
divergence ; aucune valeur inventée (tenu par les tests du lanceur et de la commande unique).

**E4 — Sessions et identités (2 jours).**
Persister le profil Chrome/cookies d'un site **autorisé** ; usure et renouvellement ; un proxy par identité, jamais
une rotation pour échapper à un blocage (un 403 arrête et alerte).
*Acceptation* : serveur local qui pose un cookie, coupure, reprise sans relire l'entrée ; un blocage n'ouvre aucune
autre identité.

**E5 — Interface IA locale (2 jours).**
`wisp "<demande>" <adresse> --ia` : `recette proposer` (déjà là) branché sur Ollama/LM Studio, une requête par site,
schéma strict, aucune option de défi dans le schéma.
*Acceptation* : faux serveur OpenAI, réponse hostile/refusée, une seule relance ; le brouillon reste relu.

**E6 — Adaptateurs officiels (2 jours).**
Ajouter sitemap/RSS/flux partenaire comme méthodes de première classe ; Shopify/Woo déjà présents. Aucun adaptateur
solveur.
*Acceptation* : flux de test, pagination, champs, arrêt propre sur format inconnu.

**E7 — Service (fait à 80 %).**
Reste : validation sur une vraie machine (Chromium sous systemd), cycle de 24 h, rotation des journaux.
*Acceptation* : `systemctl start/stop`, journal, `resume.json` lisible après coupure.

**E8 — Matrice de test autorisée (1 jour, à refaire à chaque étape).**
DataDome Bot Bounty (site d'entraînement prévu pour), ScrapingCourse, books.toscrape, sites personnels, faux sites
locaux. Chaque run écrit `bilan_objectif` : taux, causes, routes de repli.
*Acceptation* : rapport chiffré, aucune cible non autorisée.

## 6. Ce que ça donne sur un site protégé

- **Autorisé et prévu pour** (DataDome bounty, ScrapingCourse) : on teste la détection, l'escalade et l'arrêt ; c'est
  là que se mesure la robustesse.
- **Autorisé par le propriétaire** (ton site, un partenaire) : session persistante, rythme, budget, reprise.
- **Non autorisé / protégé** : Wisp s'arrête, nomme le fournisseur et la nature, garde les données déjà lues, et
  propose la route de repli (API officielle, flux, dataset, intervention humaine). C'est déjà le comportement
  depuis le 09/12 ; il ne changera pas.

## 7. Risques et décisions ouvertes

1. **Licence de Tilion/Fortress** : à vérifier avant tout travail ; si AGPL/GPL, aucun recyclage dans le cœur.
2. **StealthPlex** : extra déjà intégré ; vérifier la licence et garder la liste blanche HTTP (pas de solveur).
3. **Sessions** : jusqu'où persister sans retenir un jeton de contournement ? Règle proposée : cookies de session
   d'un site autorisé, jamais un `cf_clearance`/`datadome` repris après un blocage.
4. **Proxies** : infrastructure et répartition de charge, jamais évasion d'un bannissement.
5. **IA locale** : une requête par site, jamais par page ; le modèle ne choisit ni moteur, ni défi, ni autorisation.
