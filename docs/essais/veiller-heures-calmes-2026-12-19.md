# Les heures calmes de `wisp recolte veiller` — `--heures-calmes HH:MM-HH:MM` (19/12/2026, core, carte `t_093b73a8`)

Pièce de E2 « planificateur de service » écrite dans `docs/architecture-souveraine-2026-12-09.md`
(« heures calmes ») et de la ligne « la même cible, indéfiniment » de `docs/objectif-wisp-2026-12-09.md`
(« se relire en boucle »), après la commande multi-source et son bilan (`t_2f164138`, en cours : ses fichiers
ne sont pas touchés ici).

Avant : `wisp recolte veiller` relançait ses cycles à l'intervalle demandé, jour et nuit ; aucune option ne disait
une plage où ne pas lire. Seule façon de l'éviter : arrêter le service à la main (`systemctl stop`), puis le
relancer le matin — la veille oubliait alors où elle en était de ses cycles, et rien ne le disait au journal.

## Ce qui change (une chose)

`src/wisp/veille.py` :

- **`HeuresCalmes(debut, fin)`** (`datetime.time`, heure murale) : plage calme, `debut` **inclus**, `fin`
  **exclue** ; une `fin` plus petite que `debut` traverse minuit (`22:00-07:00`) ; `debut == fin` est refusé
  (« plage vide ou sans fin »). **`analyser_heures_calmes(texte)`** lit `HH:MM-HH:MM` (heures `0` à `23`,
  minutes `0` à `59`, chiffres seulement ; un message dit l'attendu, l'heure hors bornes ou les bornes égales).
  **`est_en_heures_calmes(instant, plage)`** : l'heure murale de l'instant (`instant.time()`, le fuseau de
  l'instant — celle de `datetime.now().astimezone()` en vrai), début inclus, fin exclue.
  **`fin_des_heures_calmes(instant, plage)`** : le prochain instant de `fin` (le jour même si `fin` vient
  après l'instant, sinon le lendemain), secondes et microsecondes à zéro ; aucune autre valeur devinée.
- **`ConfigurationVeille.heures_calmes: HeuresCalmes | None = None`** et **`BilanVeille.calmes: int = 0`** :
  sans plage, rien ne change (mêmes retours, mêmes journaux, même `BilanVeille`).
- **`veiller()`** : avant d'ouvrir un cycle, si l'instant tombe dans la plage (`est_en_heures_calmes`), aucune
  passe n'est lancée : la veille calcule le délai jusqu'à `fin_des_heures_calmes`, écrit une ligne au journal
  (`{"cycle": cycles, "horodatage": …, "calme": true, "attente_s": délai, "reprise": …}`), compte une attente
  (`BilanVeille.calmes`) et **attend** (`attendre_un_peu` : `arret.wait` pour le vrai sommeil, donc `SIGTERM`
  réveille ; `dormir` donné par un test reçoit le délai), puis reprend. Les cycles ne sont pas comptés pendant
  l'attente : `--cycles N` compte les cycles joués. `SIGTERM` reçu pendant l'attente rend `interrompue` avec
  `calmes` = 1 et aucune passe. `attendre_un_peu` sert aussi à l'attente d'intervalle (même geste, sans
  changement de délai). L'intervalle, le backoff, la fenêtre de pic et les arrêts (`trouve`, `alerte_site`,
  `interrompue`) restent ceux d'aujourd'hui.

`src/wisp/cli/recolte/veiller.py` :

- `--heures-calmes HH:MM-HH:MM` (`_ajouter_veiller`) : plage calme à l'heure murale ; une plage invalide est
  refusée avant toute page (`RefusParcours` « Refus : --heures-calmes : … », code 2, aucun dossier de sortie).
- `_veiller` transmet la plage à `ConfigurationVeille(heures_calmes=…)` ; le bilan dit `, N attente(s) en heures
  calmes` seulement s'il y en a eu (`Veille terminée (cycles) : 1 cycle(s), 1 passe(s), 0 alerte(s).` sans
  changement).

`deploy/` : `WISP_HEURES_CALMES` (`deploy/wisp-veille.sh`, vide = aucun répit ; `deploy/wisp.env.example`,
commenté ; `deploy/README.md`).

Aucun seuil changé, aucune valeur devinée, aucun réseau (faux site local `127.0.0.1` et horloge factice).

## Mesure avant / après

Sonde `ecosysteme-hermes/cache/veiller-calmes-2026-12-19/sonde.py` (hors dépôt, SSD ; aucun réseau : un faux
site local `127.0.0.1` et une horloge factice qui avance de `dormir`), sorties `avant.json` et `apres.json` :

| Mesure | avant (HEAD, `401ba89`) | après |
|---|---|---|
| `analyser_heures_calmes("22:00-07:00")` | absent de `wisp.veille` | `HeuresCalmes(debut=22:00, fin=07:00)` ; `"09:00-17:30"` lu ; `"22:00-7:00"` = `07:00` |
| plages refusées (`25:00-07:00`, `07:00-07:00`, `22:00`, `22:00-`, `-07:00`, `22h-07h`, `22:00-07:60`, `""`, trois morceaux) | fonction absente | **9 / 9** refusées (`ValueError`, message dit) |
| `est_en_heures_calmes` (nuit 22:00-07:00) | absent | 22:00 vrai (début inclus), 23:59 vrai, 00:00 vrai, 03:30 vrai, 06:59 vrai, 07:00 **faux** (fin exclue), 12:00 faux, 21:59 faux |
| `fin_des_heures_calmes` | absent | 23:30 → lendemain 07:00 ; 03:00 → même jour 07:00 ; plage du jour 09:00-17:00 : 12:00 vrai, 23:00 faux |
| `ConfigurationVeille(heures_calmes=…)` | `TypeError` : argument inattendu `heures_calmes` | accepté |
| `veiller` à 22:30 (plage 22:00-07:00, intervalle 60 s, 2 cycles) | pas d'argument : 2 passes à 22:30 et 22:30, aucune attente | `BilanVeille(cycles=2, passes=2, alertes=0, arret="cycles", calmes=1)` ; passes à **07:00** et **07:01** le lendemain ; attentes `[30600.0, 60.0]` ; journal : ligne `calme` (`reprise` `2026-12-20T07:00:00+00:00`, `attente_s` 30600.0) puis cycles 1 et 2 |
| `veiller` sans heures calmes à 22:30 | 1 passe à 22:30, aucune attente | **idem** (`calmes` 0, aucune attente) |
| `--heures-calmes 25:00-07:00` (ou `07:00-07:00`, `nuit`) | code 2, `unrecognized arguments: --heures-calmes …` | code 2, « Refus : --heures-calmes : … », aucune page, aucun dossier écrit |
| `--heures-calmes` hors plage (1 cycle, 1 passe, faux site local) | code 2, option inconnue | code 0, `1 cycle(s), 1 passe(s)`, une ligne au journal, aucune mention d'heures calmes |
| lanceur `WISP_HEURES_CALMES=22:00-07:00` (`--a-blanc`) | commande sans `--heures-calmes` | `--heures-calmes 22:00-07:00` ; vide : aucun `--heures-calmes` |

Total de la sonde : **avant 10 vérifications, 8 manquements** (code 1) → **après 35 vérifications, 0 manquement**
(code 0, rejoué deux fois de suite : le même résultat).

## Tests et vérification

- `tests/test_heures_calmes.py` (neuf, **31 tests**) : analyse et refus des plages (10), appartenance (nuit, bornes,
  jour), `fin_des_heures_calmes` (trois cas), `veiller` avec plage de nuit (aucune passe pendant la plage, passes à
  07:00 et 07:01, `calmes` 1, journal), plage du jour (attente jusqu'à 17:00 le même jour), hors plage (inchangé),
  sans plage (passe immédiate à 23:00, `BilanVeille` sans `calmes`), `SIGTERM` qui réveille l'attente de la plage
  (moins de 10 s, `calmes` 1, aucune passe, geste rendu), CLI : 5 plages invalides refusées (code 2, aucun
  dossier), bout en bout avec horloge factice (ligne `calme`, 2 cycles, `1 attente(s) en heures calmes`), hors
  plage (aucune mention, 1 ligne).
- `tests/test_deploiement_linux.py` : `test_le_lanceur_transmet_les_heures_calmes` (1 neuf ; vide : rien).
- Tests touchés : `test_heures_calmes.py`, `test_deploiement_linux.py` ; voisins `test_veille.py`,
  `test_veille_navigateur.py`, `test_cli.py`, `test_cli_demande.py` : **117 verts** (34,18 s).
- **Douze mutations** rétablies une à une (`ecosysteme-hermes/cache/veiller-calmes-2026-12-19/mutations.py`,
  SHA-256 du fichier identique avant / après, 60 s au plus par essai) : début exclu (1 échec), fin incluse (1),
  pas de lendemain (1), minutes hors bornes acceptées (1), chiffres non vérifiés (1), début == fin accepté (1),
  plage jamais consultée (1), attente non comptée (1), journal sans marque calme (1), CLI sans plage transmise
  (1), CLI plage invalide ignorée (1), lanceur à valeur fixe (1) : **12 / 12 tuées**, 0 survivante.
  Une mutation sans `fin += timedelta(days=1)` bouclait sans fin sur l'horloge factice (délai 0) : la sonde et les
  tests le voient (échec au délai), et le script borne chaque essai.
- `ruff check`, `ruff format --check` (516 fichiers), `pyright` : 0 erreur.
- Suite complète `-n 12` (temporaires sur le SSD, 16 min 23) : **4 207 passés, 1 échec** de budget de temps sous charge
  (`tests/test_moteur_etapes.py::test_le_moteur_sans_navigateur_ne_cache_plus_la_fermeture` : `SEUIL_ETAPE_S` 0,005 contre
  `time.sleep(0.02)`, vert seul en 0,27 s) ; `src/wisp/moteur.py` non touché. `test_documents_decision.py` : 11 verts.

## Limites

- Une seule plage par commande (`--heures-calmes` non répétable) : deux plages (midi et nuit) demandent deux
  services ou une évolution. L'heure est celle de l'instant lu (`datetime.now().astimezone()`, heure locale du
  poste) ; un instant d'un autre fuseau (essai) garde son propre fuseau.
- Le journal ne porte qu'une ligne `calme` par attente, avec le délai total ; l'attente d'intervalle qui tomberait
  dans la plage est suivie de l'attente jusqu'à la fin (une ligne de plus, jamais une passe).
- `--strict` et `--continuer-sur-alerte` ne changent pas : une plage ne masque aucun échec de site.
- Aucun essai réel : faux site local et horloge factice seulement. `WISP_HEURES_CALMES` n'est transmis que par le
  lanceur du service (`deploy/wisp-veille.sh`) ; le budget par hôte entre passes et la santé (dernier cycle,
  dernier succès) restent de E2.
