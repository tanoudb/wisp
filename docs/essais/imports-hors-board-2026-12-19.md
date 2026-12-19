# L'import de Wisp ne dépend plus des modules hors board (19/12/2026, core, carte `t_d7a969b2`)

Constat mesuré dans une copie propre de `hermes-dev` (`bf181ce`, fusion du budget de la veille `t_c0614a3b`) :
`wisp` ne s'importait plus. Le commit `8116917` (« moteur anti-WAF renforcé », Co-Authored-By Claude) et
`dd8bf01` (« scraper_pages() ») sont dans `hermes-dev`, mais les modules neufs qu'ils importent
(`src/wisp/defis/datadome.py`, `datadome_crypto.py`, `datadome_headless.py`, `datadome_signaux.py`,
`hcaptcha.py`, `puzzle.js`, `src/wisp/catalogue.py`…) restent **non suivis** (`??`) du dossier principal
(`/Users/ethan/dev/wisp`, session hors board). La fusion de la santé (`t_b2c5a79a`) l'avait déjà noté pour
`catalogue` ; il manquait `datadome` et `hcaptcha`.

## Mesure avant

Copie propre `wt/t_d7a969b2` (aucun fichier non suivi), `.venv` frais (`uv sync --extra dev`), sonde
`outputs/essais/imports-hors-board/sonde.py` (répertoire `outputs/` non versionné) :

- `import wisp.cli` → `ImportError: cannot import name 'datadome' from 'wisp.defis'` (`moteur.py` l. 52).
- Import des 191 modules de `src/wisp` un par un : **27 échecs**, une seule erreur distincte (`datadome`) —
  `wisp.__main__`, `wisp.cli` et ses 20 sous-modules (`demande`, `executer`, `memoire`, `mission`, `modele`,
  `moteurs`, `options`, `parser`, `profiler`, `recette`, `recolte` et ses 10 modules), `wisp.entetes_locaux`,
  `wisp.escalade`, `wisp.moteur`, `wisp.moteur_stealthplex`, `wisp.navigateur`.
- `pytest --collect-only -q tests` : **2 665 tests collectés, 119 erreurs** (collecte interrompue).
- Simulation de l'absence des trois modules hors board (sous-processus neuf, `sys.modules[nom] = None`) :
  `import wisp.cli` → `ModuleNotFoundError: import of wisp.defis.datadome halted` ;
  `import wisp.mission` + `mission.resume(...)` → `ModuleNotFoundError: import of wisp.catalogue halted`.

## Ce qui change (une chose)

Les imports de ces modules hors board deviennent **facultatifs** — les fichiers de la session hors board ne sont
ni commités, ni copiés, ni modifiés ; quand ils existent (dossier principal), rien ne change : le module est
utilisé comme avant.

`src/wisp/moteur.py` :

- `try: from .defis import datadome as defi_datadome / except ImportError: defi_datadome = None` (idem
  `hcaptcha`), chacun avec son commentaire (module de la session hors board, pas encore suivi par git).
- `_resoudre_defis` : `if defi_datadome is not None and defi_datadome.est_page_defi(self._page)` et
  `if defi_hcaptcha is not None and defi_hcaptcha.est_page_defi(self._page)`. Sans le module, le défi n'est pas
  reconnu (aucune valeur devinée, aucune exception) ; les autres défis (PoW, Turnstile, reCAPTCHA, Google,
  OneTrust, bandeau de cookies, Cloudflare) restent.

`src/wisp/mission.py` :

- `_forme_de_la_mission` : `try: from .catalogue import Catalogue / except ImportError: Catalogue = None`.
- Sans `Catalogue` (`if Catalogue is None: return forme`) : la forme lue au journal (`essai.json`, ``cle
  (lecture)``) reste dite ; l'état du catalogue n'est ni lu ni deviné — la ligne ne dit jamais « aucune méthode
  au catalogue » (qui serait un mensonge). Les 3 lignes d'avant (`forme = ""`, lecture du journal, `Catalogue()
  .lister()`) ne changent pas avec le catalogue.

Aucun seuil changé, aucune valeur devinée, aucun réseau (`test_imports_hors_board.py` : sous-processus neufs
seulement, aucun Chrome).

## Mesure après

- Import des 191 modules : **0 échec**.
- `pytest --collect-only -q tests` : **4 270 tests collectés, 0 erreur**.
- Simulation des trois modules absents : `wisp.cli` s'importe ; `moteur.defi_datadome is None`,
  `moteur.defi_hcaptcha is None` ; `DriverWisp._resoudre_defis` sur un objet factice (page sans méthodes,
  url `https://exemple.local/`) ne lève pas, `defis_resolus == []` ; `mission.resume` d'une mission sans
  journal → aucune ligne « Forme » ; avec le journal `{"forme": {"cle": "api-json", "lecture": "auto"}}` →
  `Forme      api-json (auto)`, aucune mention du catalogue.
- Avec les modules présents (faux modules dans un sous-processus) : `DataDome` est résolu
  (`defis_resolus == ["datadome"]`) et le catalogue est lu (`Forme      api-json (auto) — 1 méthode(s) au
  catalogue pour 2 site(s)`) : la voie normale n'a pas changé.

## Tests

- `tests/test_imports_hors_board.py` : **6 verts** (1,16 s) ; sur `HEAD` : **4 échouent, 2 passent** (ceux du
  mode « avec modules présents »). Vrai code d'abord (le test échoue sans le changement).
- Fichiers voisins (`test_cli.py`, `test_cli_mission.py`, `test_mission.py`, `test_moteur_etapes.py`,
  `test_chargement_moteur.py`, `test_defis.py`, `test_defis_par_defaut.py`, `test_interaction_defis.py`,
  `test_duree_defis.py`, `test_sante_veille.py`, `test_heures_calmes.py`, `test_budget_veille.py`,
  `test_cli_demande.py`) : **244 verts** (14,26 s, `-n 8`).
- `ruff check src/wisp/moteur.py src/wisp/mission.py tests/test_imports_hors_board.py` : « All checks passed! » ;
  `ruff format --check` sur ces trois fichiers : propres.
- `pyright` : **22 erreurs avant, 22 erreurs après** (aucune nouvelle ; dans nos fichiers : `datadome` /
  `hcaptcha` / `catalogue` introuvables dans une copie propre — préexistantes). Les 22 erreurs viennent des
  commits de la session hors board (`navigateur_stealth.py` : `CookieFarme` non défini, `camoufox`/`cloakbrowser`
  absents ; `sessions.py` : `CookieFarme` non défini ; `rapide.py` : `statut` `int | None`) et des modules
  absents.
- Suite complète `-n 12` (temporaires sur le SSD) : voir le journal du 19/12 (les échecs restants sont ceux
  des commits `8116917` et `dd8bf01`, plus ceux qui demandent les modules hors board).

## Limites

- La tolérance **masque** un module hors board manquant sans le dire : `moteur.defi_datadome is None` et
  `mission.Catalogue is None` le disent au code ; aucune alerte au journal. Un module commité (ou dans le
  dossier principal) reprend la main sans changement.
- Les défis DataDome et hCaptcha ne sont pas reconnus dans une copie propre (normal : leur code n'est pas dans
  git) ; `list` et la CLI s'importent, les autres défis restent.
- La vraie réparation du dépôt reste de **commiter** les fichiers de la session hors board (carte de décision
  humaine) ; tant qu'ils ne sont pas dans git, une copie propre ne connaît ni DataDome, ni hCaptcha, ni le
  catalogue, ni `drop`, ni `formes` (`wisp mission voir` ne dit pas l'état du catalogue).
- `pyright` et la suite complète restent rouges pour les raisons des commits `8116917` / `dd8bf01` (hors de
  cette carte) : `CookieFarme` non défini, `camoufox`/`cloakbrowser` absents, `async def` sans greffon.

## Intégration dans `hermes-dev`

Fusion `--no-ff` de `wt/t_d7a969b2` sur `hermes-dev` (worktree détaché : le dossier principal porte des
fichiers non commités de la session hors board, laissé tel quel), copies retirées, aucun `git push`.
