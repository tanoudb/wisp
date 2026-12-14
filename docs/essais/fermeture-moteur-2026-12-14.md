# Le moteur ferme aussi ses Chrome : la fermeture nommée, mesurée et annoncée

Mesure du 2026-12-14 (Mac mini, Chrome 158, Patchright), par l'agent `core`, carte `t_876a0710` : la façade
(`wisp.api`) disait déjà où passe une lecture lente (`docs/essais/lecture-lente-2026-12-14.md`, carte
`t_c4449a8c`) : les 30 s sont `nav.close()`. Le moteur (`DriverWisp`), lui, ne mesurait rien : une récolte lente ne
nommait aucune étape. Chaque étape d'une lecture, d'une session et d'une fermeture est maintenant chronométrée.

## Ce qui a été mesuré

### Le test des quinze pages, sous 3 Chrome

`tests/test_renouvellement_navigateur.py::test_quinze_pages_avec_trois_chrome_ne_dorment_pas_30_secondes`
(`--identites nav-1,nav-2,nav-3 --pages-visite 5`, faux site local, un vrai Chrome par identité) :

| Passe | Durée | Fermetures de 30 s | Ce qui reste |
| --- | --- | --- | --- |
| 1 (journal des étapes) | **68,2 s** | aucune | 20 lectures à 3,5–14,3 s, une `contexte` de 9,3 s |
| 2 (journal des étapes) | **68,6 s** | aucune | idem, fermetures 115–258 ms |
| 3 (journal des étapes) | **101,8 s** | aucune | **27 lectures** à 3,8–11,0 s, fermetures 130–197 ms |
| borne du test | **60 s** | — | à expliquer (voir plus bas) |

Le journal du moteur (une identité par processus, `wisp.moteur` en `debug`) donne, pour la passe 2 : **20 lectures**
pour 15 pages (les retours à la liste et les relectures du plan sont de vraies requêtes, comme en production), chaque
lecture à **3,5–14,3 s**, dont **tout** le temps en `interaction` (la lecture elle-même, `goto`, prend 8–25 ms) ;
les sessions `nouvelle session` à 0,9–1,1 s (`contexte` 0,6–0,9 s, `simulateurs` 7–15 ms), dont **une à 9,3 s**
(`contexte` 9 313 ms) ; les fermetures `fermeture_contexte` à **115–258 ms** et `fermeture_pilote` à **5 ms**. Le
processus le plus chargé (une identité renouvelée, 10 lectures) fait 67,1 s à lui seul. La passe 3 le montre encore
plus net : **27 lectures** réparties sur trois visites par identité, **toutes** les fermetures à 130–197 ms, et
**101,8 s** de bout en bout — le nombre de lectures, et non la fermeture, fait la durée.

### La fermeture lente, reproduite à vide

`scripts/sonde_fermeture_moteur.py` (mode `identite`, faux site local, un vrai Chrome, aucun réseau hors du poste) :

| Passe | `contexte.close()` | Annonce du moteur | Cookies du profil |
| --- | --- | --- | --- |
| 1 | **30,07 s** (`fermeture_contexte` 30 073 ms) | à 3 s, avec la pile | présents |
| 2 | **0,17 s** | aucune | présents |

Donc `contexte.close()` prend, lui aussi, la borne interne de **30 s** de Playwright (et non « plus de 120 s »
comme mesuré sur un navigateur **gelé** : la borne se déclenche quand le navigateur ne sort pas, gelé ou non). La
fermeture est **intermittente** : une fois sur deux ici, à vide, sur une page triviale ; 115–258 ms les autres fois
sous trois Chrome. C'est elle que le test paie parfois deux ou trois fois : 68 s + 30 s = ~98 s, la mesure du 05/12
(113,9 s avant l'attente progressive de la file), et les 99,9 s de la carte précédente.

### Ce qui n'a pas été refait

Fermer d'abord l'onglet puis le navigateur (recommandation de Playwright) : mesuré côté façade le 14/12, **sans
gain** (1 lecture lente sur 45), annulé. `close()` n'a aucun paramètre de délai, et la fermeture depuis un autre fil
est refusée par l'API synchrone (« cannot switch to a different thread ») : la fermeture **ne se borne pas** côté
moteur non plus. Aucun contournement n'est ajouté (ni `SIGKILL`, ni fermeture abandonnée) : elle est nommée, mesurée
et annoncée, et le profil garde ses cookies (vérifié : le fichier `Cookies` du profil existe après coup).

## Ce que le moteur fait maintenant

| Étape (`etapes_ms`, `fermetures_ms`) | Ce qu'elle mesure | Mesuré |
| --- | --- | --- |
| `profil` | le profil Chrome généré ou chargé (`open()`) | ~0 ms |
| `lancement` | `sync_playwright().start()` | 119–159 ms |
| `navigateur` | `chromium.launch()` | — (mode `identite` : `contexte`) |
| `identite` | `identite.verifier_etat()` (bannie, en alerte, prise) | 0–26 ms |
| `contexte` | `new_context()` ou `launch_persistent_context()` | 587–9 313 ms |
| `onglet` | `new_page()` / `pages[0]` | 0–1 ms |
| `simulateurs` | souris, clavier, défilement | 7–342 ms |
| `goto` | `_naviguer_avec_essais` (avec les nouveaux essais) | 8–25 ms |
| `interaction` | l'interaction post-chargement (2,8 s légère, 7,2 s complète : elle attend exprès) | 2,8–15 s |
| `défis` | `_resoudre_defis` (attente voulue) | 10–31 ms |
| `statut` | `_statut_apres_defi` (défi qui se franchit seul, 10 s au plus) | 0 ms |
| `fermeture_navigateur` | `nav.close()` | 70–101 ms au repos, **30 026–30 070 ms** sous charge |
| `fermeture_contexte` | `contexte.close()` | 115–258 ms, **30 073 ms** une fois sur deux à vide |
| `fermeture_pilote` | `pilote.stop()` | 5–10 ms |

Trois traces, aucune requête, aucune écriture hors journal :

1. **`ResultatNavigation.etapes_ms`** : chaque navigation du moteur rend ses étapes (`goto`, `interaction`,
   `défis`, `statut`) ; `MoteurDriver.lire` les recopie dans la `Reponse` du parcours (`Reponse.etapes_ms`), et
   `ProfilPage.etapes_ms` les porte pour une page lue par le profil. `Reponse.duree_ms` ne compte toujours que la
   navigation (`goto`), jamais l'interaction ni la fermeture : un projet qui veut la durée de la page lit `duree_ms`.
2. **les mesures de la session (`MesuresSession.details`)** : `etapes_ms` (ouverture et session), `lecture_ms` (les
   étapes de la dernière lecture), `fermetures_ms` (`fermeture_contexte`, `fermeture_pilote`,
   `fermeture_navigateur`) — lues par `collect_metrics`, sans toucher aux compteurs existants.
3. **le journal `wisp.moteur`** : chaque lecture, session et fermeture est dite en `debug` avec son détail ; une étape
   au-delà de **3 s** (`SEUIL_ETAPE_S`) est dite en `warning` avec la pile qui l'a attendue ; une lecture entière
   au-delà de **12 s** (`SEUIL_LECTURE_S`, l'interaction comprise) est dite avec le détail de ses étapes ; une
   fermeture qui dure est annoncée au bout de **3 s** (« fermeture du contexte toujours en cours… », avec la pile du
   fil qui l'a demandée : la `greenlet` de l'API ne donnerait que la boucle d'événements).

Le moteur `stealthplex` (client HTTP de repli) est instrumenté de la même façon : sa lecture porte son étape
(`curl_cffi`, `wreq`) dans `Reponse.etapes_ms`, et sa fermeture nomme chaque sous-moteur (`fermeture_<nom>`).

## Ce qui a été trouvé au passage : le mode `identite` était cassé

Sur `HEAD` (sans aucun changement de la façade), le même test échouait **en 9,5 s** : `RuntimeError` « navigateur
pas lancé ». La passe de typage (`a604ad9`, pyright) a introduit ce garde dans `start_session` : il exige
`self._navigateur`, que le mode `identite` n'a jamais (Chrome y vient de `launch_persistent_context`, donc du
`contexte`). Les deux tests du renouvellement ne pouvaient donc plus tourner du tout : le garde est maintenant
`navigateur is None and self._identite is None`, et une identité ouvre bien sa session.

## La borne du test des quinze pages, expliquée

La borne **60 s** de `test_quinze_pages_avec_trois_chrome_ne_dorment_pas_30_secondes` n'est pas atteignable en
bornant la fermeture : mesuré **68,2 s**, **68,6 s** et **101,8 s** sans **aucune** fermeture de 30 s (toutes à
115–258 ms), le temps étant les lectures elles-mêmes (20 à 27 lectures à 3,5–14,3 s, dont 2,8 s d'interaction légère
au moins par page), la session (0,9–1,1 s, une `contexte` à 9,3 s sous charge) et l'attente progressive de la file
(0,5 à 5 s). Une fermeture de 30 s y ajoute 30 s : c'est la mesure des 98–113,9 s. La borne est donc expliquée et
mesurée ; la raccourcir demanderait de changer le comportement de lecture (l'interaction humaine, et le nombre de
relectures du plan — de vraies requêtes), pas la fermeture, et c'est une décision de produit, pas un correctif
silencieux. Les projets qui s'appuient sur le moteur (Veille, Stok, eWRC) ne paient que des appels à
`time.perf_counter` par étape, et restent sous leurs bornes.

## Sonde rejouable

```
.venv/bin/python scripts/sonde_fermeture_moteur.py            # contexte persistant, Chrome local, à vide
.venv/bin/python scripts/sonde_fermeture_moteur.py --sans-gel  # la même fermeture, au repos (aucun gel)
```

La sonde ouvre un faux site en boucle locale (aucune requête ne sort du poste), lit une page, puis ferme le contexte
du moteur : elle imprime la durée de la fermeture et ses étapes (`fermetures_ms`), et si le fichier `Cookies` du
profil est là. Le journal `wisp.moteur` s'affiche en `debug` : l'annonce à 3 s y apparaît pendant l'attente.
