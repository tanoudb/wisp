# Wisp sur un serveur Linux

Wisp tourne dans un conteneur Docker (Linux x86-64 ou arm64) : `Dockerfile` à la racine du dépôt. État au 06/12/2026 : le
fichier est écrit et ses tests de cohérence passent ; la construction et le banc du conteneur sont lancés par la
coordination (voir « Ce qui est vérifié »).

## Construire

```bash
docker build -t wisp .
docker image ls wisp        # la taille : à noter ici (visée : moins de 1,5 Go)
```

L'image contient : Python 3.12 (image `slim`), `uv`, Wisp installé depuis le dépôt (`uv sync --frozen --no-dev`, en mode
éditable : Wisp lit ses seuils de qualité dans `docs/essais/` et écrit `outputs/` à côté de `src/`), le **Chromium de
Patchright** avec ses bibliothèques système, et **Xvfb** (un écran virtuel). Elle tourne sous l'utilisateur `wisp`
(numéro 1000), jamais en root. `.dockerignore` écarte `.git`, `outputs`, `tests`, `notes` et les environnements.

**Pourquoi le Chromium de Patchright et pas Google Chrome.** Google ne publie pas de Chrome pour Linux arm64 (les serveurs
Ampere, Graviton, un Mac qui fait tourner Docker en arm64). Le moteur `navigateur` demande `channel: chrome` ; si Chrome
est absent d'une machine **Linux**, Wisp lance à la place le Chromium de Patchright (`wisp.moteur.canal_disponible`) et le
dit : un avertissement dans le journal à l'ouverture et la clé `canal_repli` dans la configuration enregistrée avec la
récolte. La façade de bibliothèque (`wisp.api`) et les sessions calculent le canal de la même façon
(`moteur.canal_pour_la_machine`) : `lire_page(url)` retombe sur le Chromium lui aussi, et `channel=None` lance le
Chromium embarqué, sans Google Chrome. Sur macOS et Windows rien ne change : un Chrome absent reste une erreur franche.
Un Chromium n'a pas l'empreinte d'un Chrome de bureau : sur un site qui s'oppose aux navigateurs automatisés, la lecture
peut échouer là où un Chrome de bureau aurait passé. Le moteur `http` n'a besoin d'aucun navigateur.

## Lancer une extraction

```bash
mkdir -p sortie
docker run --rm --shm-size=1g --user "$(id -u):$(id -g)" -e HOME=/tmp \
  -v "$PWD/sortie:/opt/wisp/outputs" \
  wisp "titre et prix de chaque livre" https://books.toscrape.com/ \
  --oui --autorisation "Lecture d'essai d'un site d'entraînement" --pages-max 1
```

Le point d'entrée est `wisp` (derrière `xvfb-run`, qui lui donne un écran virtuel) : tout ce qui suit le nom de l'image
est une commande `wisp` (`wisp --help` par défaut). Une récolte par recette : `wisp recolte lancer exemples/annonces.yaml`
(les `exemples/` sont dans l'image ; pour une recette à vous, montez-la avec `-v "$PWD/ma-recette.yaml:/opt/wisp/ma-recette.yaml:ro"`).

**Le dossier de sortie.** Tout ce que Wisp écrit (récoltes, identités, mémoire des sites, cache de `robots.txt`) va sous
`/opt/wisp/outputs`, déclaré `VOLUME` : montez-y un dossier de la machine pour le garder, et pour reprendre une récolte
coupée (`wisp recolte reprendre <nom>`). Les résultats d'une commande sont sous `outputs/boucle/<nom>/passe-001/` (ou
`--sortie /opt/wisp/outputs/<dossier>`). Le dossier monté doit être écrivable par l'utilisateur du conteneur : d'où
`--user "$(id -u):$(id -g)"` (sinon, le numéro 1000 de l'image). `-e HOME=/tmp` donne un dossier personnel à ce numéro
quand il n'existe pas dans l'image.

**Embarquer Wisp ailleurs.** L'image l'installe dans `/opt/wisp` (dossier de travail = dossier du code). Une application qui
embarque le moteur ailleurs (sous-module, subtree, paquet installé) pose `WISP_RACINE` (dossier de travail : ses `outputs/`,
ses listes d'expérience et ses seuils), ou `WISP_OUTPUTS` et `WISP_SEUILS` pour les séparer (`WISP_RACINE=/srv/projet
WISP_OUTPUTS=/srv/projet/outputs`). Wisp n'écrit jamais dans son propre paquet (`site-packages`) : un paquet installé sans
variable écrit dans l'état de l'utilisateur (`$XDG_STATE_HOME/wisp`, sinon `~/.local/state/wisp`) ; sans variable et depuis le
dépôt, il écrit à la racine du dépôt, comme ci-dessus.

**Le profil Chrome d'une session.** Les sessions persistantes (`wisp.sessions`, un login fait à la main puis relu) suivent le
même dossier de travail : `racine_sessions()` lit `WISP_SESSIONS`, sinon `<outputs()>/sessions` — donc
`<projet>/var/wisp/outputs/sessions` pour un projet qui pose `WISP_RACINE`, et `~/.local/state/wisp/outputs/sessions` pour
un paquet installé sans variable. Un projet embarqué n'écrit donc **jamais** dans `~/.wisp/sessions` : le profil de session
reste dans le projet (et sous son `WISP_OUTPUTS` s'il l'a séparé).

**Un lot sur le profil d'une session.** `lire_pages(urls, session="nom", workers=N)` lit N adresses dans le **seul
Chrome du profil persistant** de la session — un onglet par adresse, `workers` lectures de front, verrou du profil
pris une fois pour tout le lot et rendu à la fin — et rend un résultat par adresse, dans l'ordre. Les refus sont ceux
de `lire_page_detail(session=…)`, dits avant tout Chrome (session inconnue, proxy différent, autre site, profil tenu
par un autre processus). Une session **ouverte dans le processus** (`ouvrir_session`, le login à la main) est refusée
avec sa porte de sortie (`fermer_session`) : son Chrome relève de l'API synchrone de Playwright, qu'un lot asynchrone
ne peut pas tenir, et le profil garde le login au lot suivant. En conteneur, le profil d'une session vit donc sous
`WISP_SESSIONS` (le volume monté), comme ses récoltes.

**Les seuils d'un moteur embarqué.** Les seuils livrés suivent le **code**, pas le dossier de travail :
`reglages.seuils()` lit `WISP_SEUILS`, sinon `<paquet>/seuils` (la roue les emporte), sinon `docs/essais` **à côté du
code** (le dépôt, ou le sous-module `vendor/wisp` d'un projet), sinon `<racine()>/docs/essais` (le dossier de travail).
Un projet qui embarque le moteur donne donc `WISP_RACINE` **seul** : ses récoltes lisent
`<projet>/vendor/wisp/docs/essais` sans `WISP_SEUILS`, et l'en-tête de la passe dit lequel a été lu
(`Seuils : <dossier> (<origine>)`). Sans aucun seuil, le message dit le dossier lu et les trois dossiers cherchés
(présent ou absent) : le moteur ne devine aucun seuil. `bash scripts/verifier_embarquement.sh` vérifie la roue
(construite hors du dépôt, installée dans un environnement temporaire, ses seuils lus de là, `wisp --version` et les
dossiers — `WISP_RACINE`, `XDG_STATE_HOME`, `WISP_SEUILS` —, rien dans `site-packages`) ; dans le dépôt de
l'écosystème, `outils/sondes-wisp/sonde_embarquement.py` refait le cas du projet embarqué (`vendor/wisp`, `WISP_RACINE`
seul) et la mesure est notée dans `ecosysteme-hermes` (`rapports/seuils-embarques-2026-12-14.md`).

**`--shm-size=1g`.** Chromium partage sa mémoire par `/dev/shm` ; les 64 Mo de Docker par défaut le font planter sur une
page lourde. `--ipc=host` convient aussi.

## Le registre privé `pypi.internal`

Le homelab publie la roue sur un registre **privé** (`pypi.internal`, un pypiserver derrière NPM) : c'est de là que
s'installent les projets qui embarquent Wisp. La version (`pyproject.toml`, `wisp.__version__`) est **`0.2.4`** : la
première version publiée (`0.1.0`) est celle que les trois projets demandent encore ; la roue `0.1.1` a ajouté au contrat
public (`wisp.api`) la lecture des `robots.txt` (`LecteurRobots`, `LectureRobots`) et les dossiers du moteur (`racine()`,
`outputs()`, `seuils()`, `racine_d_etat()`, `est_installe()`), que la migration des projets posera (`wisp>=0.1.1`). La
roue `0.2.0` ajoute les correctifs des essais réels : la page de vérification d'un `robots.txt` (200 comme 4xx/5xx) se lit
« non lu, rien n'est permis » au lieu de « absent : tout est permis » ; le client HTTP emploie le magasin de CA du venv
(`certifi`) au lieu de couper la vérification (racine Certum) ; un proxy injoignable lève `ProxyInjoignable` en le nommant ;
`lire_pages(…, session=…)` lit le lot sur le seul Chrome d'une session ; les seuils livrés se lisent dans la roue
(`WISP_SEUILS`, `racine_sessions()` sous `WISP_RACINE`) ; le Chromium de Patchright se lit sur le SSD ; l'agent sans
interface ne dit plus `HeadlessChrome`. La roue `0.2.1` ajoute au contrat public la lecture des sitemaps
(`lire_sitemap`, `Resultat`, `Entree`, `Fichier`, `decompresser`) : la Veille la lisait par `wisp.sitemap`, hors
contrat de la façade, et les trois projets n'importent plus que `wisp.api`. La roue `0.2.2` ajoute les correctifs
mesurés du 15–16/12 : un HTTP 429 sur une adresse d'un lot (`lire_pages`) attend (`Retry-After`, sinon 2 s puis 4 s ;
deux essais au plus) et relit l'adresse dans un onglet neuf, la porte du lot resserrée à une lecture pour le reste du
lot au premier 429 ; `TRAVAUX_DEFAUT` passe de 4 à 8 et la lecture d'avance de 4 à 8 (`LECTURE_AVANCE_MAX`) ; la pose
après-chargement ne se fait plus sans indice de suite (`POSE_SEULEMENT_SANS_SUITE`) ; un blocage Cloudflare (`403`/`429`
« Attention Required! », « You have been blocked », erreur 1020/1015) est dit « blocage » tout de suite au lieu d'attendre
le délai de défi (30 s), et un 403 sans signe de WAF ne monte plus au navigateur (`SANS_MONTEE_403_MUET`) ; un site
local se lit sans geste de visiteur ; Chrome chaud (`wisp recolte veiller --cycles N`) garde une seule fenêtre entre les
passes d'une même commande ; le sélecteur du bloc porte ses conditions d'attribut (`[data-testid^="product-item-id-"]`) :
le carrousel « closet » de Vinted n'est plus pris ; lecture et fermeture sont chronométrées et dites au journal
`wisp.moteur` (étape au-delà de 3 s, lecture au-delà de 12 s, fermeture annoncée à 3 s). Le registre rend le paquet
local dès qu'il existe et ne relaie PyPI que sinon
(mesuré : sa page ne liste plus que la roue locale une fois publiée) ; le paquet homonyme `wisp` de PyPI est en `0.0.8b0`,
une pré-version plus basse, donc `0.2.4` passe devant même si un client lit les deux. La roue `0.2.3` ajoute les correctifs
mesurés du 17–18/12 : le plafond de travaux du lot revient de 8 à 4 (`TRAVAUX_DEFAUT` ; mesures v8 et v9 sur Vinted :
aucun gain ni perte démontrés) ; un défi Cloudflare qui passe est lu (`cf-mitigated: challenge`), et la `Reponse` est celle de
la page relue après la vérification ; les champs imbriqués d'une API JSON se lisent dans un objet que le lexique désigne comme
le lieu (`venue.city`, `tickets[0].priceFrom`) et un `id` n'est pas un texte (`primary_venue_id` n'est plus le lieu,
`primary_venue.name` l'est) ; une liste de sections (`buckets[*].events[*]`) est réunie en une seule (les 68 événements
d'Eventbrite) ; un vide n'est pas une valeur, un fuseau n'est pas une date et la cause d'un champ JSON non lu est dite ;
l'échantillon du sitemap (M5) lit d'abord les adresses qui changent (`lastmod`), les références numériques du `<loc>` sont
décodées et la charge Nuxt `_payload.json` d'une autre page n'est plus une API de la page ; un widget reCAPTCHA sur une page
pleine n'est plus un défi ; un sélecteur `attendre: <sélecteur>` est attendu dans la page rendue avant la lecture
(`MoteurNavigateur`, 8 s) et la fabrique M7 l'écrit quand la page servie ne porte pas les éléments de la page rendue et que
l'essai le prouve ; le groupe des cartes d'une page est essayé au-delà des six premiers (`GROUPES_ESSAYES` 12), un bloc sans
contenu (squelette sous `aria-hidden`) n'est plus un élément, `date` lit les dates de billetterie (`time @datetime`, anglais,
jour de semaine, plage) et `sans_recette.typer` les type `date_publication` ; le prix n'est plus lu dans une constante de
configuration (`MAX_BID_AMOUNT` : `max` dans `_NEGATIFS_PRIX`). La roue `0.2.4` ajoute les correctifs mesurés du 18–19/12 :
un `ld+json` à plusieurs objets n'est plus une liste d'enregistrements (`_meilleure_liste` ne garde qu'un même `@type` par
liste : un `MusicEvent` avec `WebSite` et `Organization` donne 1 ligne, pas 3) et la page de profil (`ProfilePage`) n'en est
pas une (`NON_BIENS`, comme `WebPage`) ; `ville` se lit à deux niveaux sous le lieu (`location.address.addressLocality`,
jamais au-delà) ; le plan M3 (API en POST) écrit et rejoue les en-têtes du script (`entetes` : `Acces.post_entetes`,
`post_avec_entetes`, fabrique `_entetes_de_l_api_post`, recette M3 avec `entetes` à côté de `post`), et les en-têtes de
recette partent aussi avec un POST, avec ou sans corps ; la réparation (étape 6) d'une recette M3 avec `entetes` rejoue le
POST avec ses en-têtes (`reparer(…, post_entetes=)`) ; un POST gardé se retrouve par son corps seul, l'empreinte des
en-têtes de recette (`entetes_requete`) entre dans l'index et la recherche (`Rejeu.trouver(…, entetes=)`), et le rejeu d'un
POST rend la page de sa demande ; une adresse (`cityUrl`, `venueUrl`) n'est pas la valeur d'un champ texte, et à égalité de
jetons un lieu lit `venueName` plutôt qu'une clé qui porte un mot proche (`formattedVenueLocation`) ; un POST sans corps
(`post: {}`) est un relevé d'API (M3, recette à 20 événements) ; le sélecteur d'un bloc et sa signature laissent tomber les
jetons de classe hachés quand la partie parlante désigne les mêmes blocs ; le titre de la page ne prend plus les `<title>`
d'icônes SVG ; une classe écrite deux fois ne compte plus chaque carte deux fois et le prix d'une page de billets se lit dans
le HTML rendu ; la clé `identifiant` (`data-listing-id`) se lit par `css` + `attribut`, et le rejeu d'une recette dit sa
description ; `lecture lente` : les attentes dont le délai est réglé par l'appelant (`défi`, `attente`, `pose`) sortent des
seuils, et l'étape `indice` sort de la pose (seuils 3 s / 5 s inchangés) ; `ATTENTES_REGLEES` entre dans le contrat
public (`wisp.api`, 31 noms).

```bash
uv build                                                              # la roue et l'archive dans dist/
uv publish --publish-url http://pypi.internal/ --username ethan --password local dist/wisp-*.whl
curl -fsS http://pypi.internal/simple/wisp/                            # la page d'index : la roue publiée y est
UV_NO_CACHE=1 uv run --no-project --index http://pypi.internal/simple/ --with wisp python -c "import wisp, wisp.api; print(wisp.__version__)"
UV_NO_CACHE=1 uv run --no-project --index http://pypi.internal/simple/ --with wisp wisp --version
```

`UV_NO_CACHE=1` désactive le cache d'`uv` : sans lui, une roue **republiée** sous le même numéro (un correctif de
dernière minute) n'est jamais vue — `uv` sert l'archive de la première résolution, la page d'index mise en cache avec
elle. Mesuré le 14/12 : sans lui, 9 seuils lus quand la roue en porte 10 ; avec, 10. `--refresh-package wisp` n'y suffit
pas (10 une fois, puis 9 : le cache de la page d'index reprend la main), d'où le cache entier désactivé pour ces deux
commandes seulement.

L'identifiant du registre est `ethan`, son mot de passe `local` (le homelab, jamais un compte public ; le script les lit
dans `WISP_PYPI_UTILISATEUR` et `WISP_PYPI_MOT_DE_PASSE`, sinon ces valeurs). `--index` est indispensable : sans lui,
`uv` ne lit que PyPI. Ses dépendances (Patchright compris) viennent du même registre, qui les relaie. `bash
scripts/publier_pypi_internal.sh` fait ces commandes (construit, publie, relit la page, installe **hors du dépôt**) et
vérifie en plus les seuils embarqués : la version lue est celle du `pyproject.toml`, chaque `docs/essais/*.json` du dépôt
est dans la roue installée, et rien n'est lu dans le dossier du dépôt ; `--verifier` ne fait que relire et installer,
`--garder` garde le dossier temporaire.

Mesuré le 13/12/2026 : roue `wisp-0.1.0-py3-none-any.whl` (746 Ko) publiée ; la page d'index ne liste qu'elle (le
registre ne relaie plus PyPI une fois le paquet local publié) ; installation hors du dépôt : version `0.1.0`, `wisp.api`
importé, les 6 seuils lus sous `site-packages/wisp/seuils`, `wisp --version` = `wisp 0.1.0`.

Mesuré le 14/12/2026 : roue `wisp-0.1.1-py3-none-any.whl` (772 Ko, 9 seuils livrés) publiée ; la page d'index ne
liste qu'elle ; installation hors du dépôt : version `0.1.1`, `wisp.api` porte `LecteurRobots`, `LectureRobots`,
`racine`, `outputs`, `seuils`, `racine_d_etat` et `est_installe` (le `robots.txt` de fixture s'y lit, `200` puis
`/prive` refusé), les 9 seuils lus sous `site-packages/wisp/seuils`, `wisp --version` = `wisp 0.1.1`.

Mesuré le 14/12/2026, roue `0.2.0` : `wisp-0.2.0-py3-none-any.whl` (776,1 Kio, 10 seuils livrés) publiée ; la page
d'index la liste ; installation dans un **venv vierge** (`uv pip install --index-url http://pypi.internal/simple/`) :
version `0.2.0`, `wisp.api` porte `LecteurRobots`, `LectureRobots`, `racine`, `outputs`, `seuils`, `racine_d_etat` et
`est_installe`, les 10 seuils lus sous `site-packages/wisp/seuils` (jamais dans le dossier du dépôt), `wisp --version` =
`wisp 0.2.0` ; une page de vérification servie en **200 comme en 403** est dite « non lue, rien n'est permis »
(`permis=False`), un vrai `robots.txt` reste lu, un 404 au corps vide reste « absent » ; `lire_pages(…, session=…)` est
là, et le magasin de CA lu est celui du venv (`…/site-packages/certifi/cacert.pem`).

Mesuré le 14/12/2026, roue `0.2.1` : `wisp-0.2.1-py3-none-any.whl` (828,7 Kio, 10 seuils livrés) publiée
(`sha256=80b61a61…`) ; la page d'index la liste, après `0.1.0`, `0.1.1` et `0.2.0` ; installation **hors du dépôt**
(`uv run --no-project --index http://pypi.internal/simple/ --with wisp`) : version `0.2.1`, `wisp.api` porte les noms
des sitemaps (`lire_sitemap`, `Resultat`, `Entree`, `Fichier`, `decompresser`, les mêmes objets que
`wisp.sitemap`), les 10 seuils lus sous `site-packages/wisp/seuils`, `est_installe()` vrai (la racine lue est
`~/.local/state/wisp`), `wisp --version` = `wisp 0.2.1` ; sonde hors du dépôt : `lire_sitemap` lit un index de trois
sitemaps (4 adresses, 2 adresses d'un autre hôte écartées, les `lastmod` lus), un fichier gzip se lit, et
`decompresser` rend les octets du fichier. Le script `bash scripts/publier_pypi_internal.sh --verifier` dit tout cela.

Mesuré le 17/12/2026, roue `0.2.2` : `wisp-0.2.2-py3-none-any.whl` (840,8 Kio, 10 seuils livrés) publiée
(`sha256=17df4431…`) ; la page d'index la liste, après `0.1.0`, `0.1.1`, `0.2.0` et `0.2.1` ; installation **hors du
dépôt** (`uv run --no-project --index http://pypi.internal/simple/ --with wisp`) : version `0.2.2`, `wisp.api` porte ses
30 noms, les 10 seuils lus sous `site-packages/wisp/seuils`, `est_installe()` vrai (la racine lue est
`~/.local/state/wisp`), `wisp --version` = `wisp 0.2.2` ; sonde hors du dépôt (14 vérifications, code 0) :
`TRAVAUX_DEFAUT` 8, `ESSAIS_LIMITE` 2, `POSE_SEULEMENT_SANS_SUITE` vrai, `SANS_MONTEE_403_MUET` vrai,
`LECTURE_AVANCE_MAX` 8, `SEUIL_ETAPE_S` 3 s (moteur et façade), `SEUIL_LECTURE_S` 12 s au moteur et 5 s à la façade,
`detecter_blocage` dit « statut 403, titre « Attention Required! | Cloudflare » » et `None` sur « Just a moment… »,
les indices de suite (`rel=next` vrai, page seule faux) et les attributs du sélecteur
(`[data-testid^="product-item-id-"]` lu, vide sans attribut). Le script `bash scripts/publier_pypi_internal.sh --verifier`
dit tout cela.

Mesuré le 18/12/2026, roue `0.2.3` : `wisp-0.2.3-py3-none-any.whl` (850,1 Kio, 10 seuils livrés) publiée
(`sha256=4072ebfc…`) ; la page d'index la liste, après `0.1.0`, `0.1.1`, `0.2.0`, `0.2.1` et `0.2.2` ; installation
**hors du dépôt** (`uv run --no-project --index http://pypi.internal/simple/ --with wisp`) : version `0.2.3`, `wisp.api`
porte ses 30 noms, les 10 seuils lus sous `site-packages/wisp/seuils`, `est_installe()` vrai (la racine lue est
`~/.local/state/wisp`), `wisp --version` = `wisp 0.2.3` ; sonde hors du dépôt (14 vérifications, code 0) :
`TRAVAUX_DEFAUT` 4, `ESSAIS_LIMITE` 2, `POSE_SEULEMENT_SANS_SUITE` vrai, `SANS_MONTEE_403_MUET` vrai,
`LECTURE_AVANCE_MAX` 8, `SEUIL_ETAPE_S` 3 s (moteur et façade), `SEUIL_LECTURE_S` 12 s au moteur et 5 s à la façade,
`detecter_blocage` dit « statut 403, titre « Attention Required! | Cloudflare » » et `None` sur « Just a moment… »,
les indices de suite (`rel=next` vrai, page seule faux) et le sélecteur par attribut
(`div.c[data-testid^="product-item-id-"]`). Le script `bash scripts/publier_pypi_internal.sh --garder` (7 étapes, code 0)
et `--verifier` (code 0) disent ces chiffres.

Mesuré le 19/12/2026, roue `0.2.4` : `wisp-0.2.4-py3-none-any.whl` (858,2 Kio, 10 seuils livrés) publiée
(`sha256=25e4b77d…`) ; la page d'index la liste, après `0.1.0`, `0.1.1`, `0.2.0`, `0.2.1`, `0.2.2` et `0.2.3` ;
installation **hors du dépôt** (`uv run --no-project --index http://pypi.internal/simple/ --with wisp`) : version
`0.2.4`, `wisp.api` porte ses 31 noms (dont `ATTENTES_REGLEES`), les 10 seuils lus sous `site-packages/wisp/seuils`,
`est_installe()` vrai (la racine lue est `~/.local/state/wisp`), `wisp --version` = `wisp 0.2.4` ; sonde hors du dépôt
(17 vérifications, code 0) : `ATTENTES_REGLEES` (`défi`, `attente`, `pose`), `TRAVAUX_DEFAUT` 4, `ESSAIS_LIMITE` 2,
`ProfilePage` dans `NON_BIENS`, `_meilleure_liste` sur un `ld+json` de 12 objets (fil, profil, 10 `MusicEvent`) rend
10 lignes au lieu de 12, `chemin_json(VILLE, MusicEvent)` rend `location.address.addressLocality`, `Acces.post_entetes`,
`_Mesure.peut_envoyer_des_entetes_en_post`, `_Mesure.post_avec_entetes`, `reparer(…, post_entetes=)`,
`empreinte_des_entetes` (16 signes), `Rejeu.trouver(…, entetes=)` et `fabrique._entetes_de_l_api_post`. La **même sonde**
lancée avec la roue `0.2.3` : **13 échecs sur 17** (code 1). Le script `bash scripts/publier_pypi_internal.sh --garder`
(7 étapes, code 0) et `--verifier` (code 0) disent ces chiffres.

## Limites

- **Chromium sous Linux.** Il pèse plusieurs centaines de Mo sur le disque et de 300 à 500 Mo de mémoire par instance en
  marche (plus avec des identités qui tournent ensemble : un navigateur par identité). Mesures de mémoire dans le
  conteneur : non faites.
- **Pas de carte graphique.** Sans nœud `/dev/dri` ni pilote NVIDIA, un navigateur à interface n'a pas de WebGL de
  lui-même : Wisp lui passe déjà des arguments pour un WebGL logiciel (SwiftShader), voir
  `wisp.moteur.ARGUMENTS_WEBGL_SANS_GPU` et `webgl_sans_carte_graphique_arguments` dans la configuration enregistrée. Un
  site qui compare le rendu à celui d'une vraie carte verra un rendu logiciel.
- **Écran virtuel.** Le navigateur à interface (méthode M8, identités) tourne sur Xvfb : aucune personne ne peut intervenir
  sur un défi (`--humain` n'a pas de sens ici ; un défi arrête la récolte avec une alerte).
- **Sandbox de Chromium.** Dans un conteneur sans droits supplémentaires, Chromium tourne sans son bac à sable interne
  (c'est le conteneur qui isole). Ne lisez dans ce conteneur que des sites que vous avez le droit de lire.
- **Architectures.** L'image se construit sur la machine qui l'exécute (`docker build`) ; pour une autre architecture,
  `docker buildx build --platform linux/arm64 …` (non essayé).

## Blocage au démarrage (corrigé le 06/12)

Premier essai : `docker run wisp --version` restait bloqué (le banc 18 minutes) : `xvfb-run`, processus 1 du conteneur,
attend un signal d'`Xvfb` qu'il ne reçoit pas. Correction : `tini` en tête du point d'entrée (`ENTRYPOINT ["tini", "--",
"xvfb-run", …]`) ; le banc ajoute `--init` à ses `docker run`, car il remplace le point d'entrée.

## Taille

Mesurée le 06/12 avant correction : **2,32 Go** (cible écrite : moins de 1,5 Go). Causes : le Chromium complet **et** son
« headless shell » en double (Wisp ne lance que le Chromium complet), les bibliothèques système et polices du navigateur,
le cache de `uv`. Réduit : `patchright install --no-shell`, `UV_NO_CACHE=1`. Taille visée après correction : environ
1,7 à 1,9 Go. Moins de 1,5 Go n'est sans doute pas atteignable avec un navigateur complet (le moteur `http` seul tiendrait
en moins de 0,5 Go). **Mesurée le 06/12 après correction : 1,62 Go** (`docker image ls wisp`), construite en moins de 2 minutes ; `docker run --rm wisp --version` répond sans `--init`, et `bash scripts/banc_conteneur.sh` rend le code 0 (5 cas HTTP du banc et le profil Chromium des témoignages).

## Ce qui est vérifié

- Écrit et testé sans Docker : le repli de canal (`tests/test_canal_navigateur.py`, faux Playwright, aucun navigateur) ;
  la cohérence du `Dockerfile`, de `.dockerignore`, du banc et de ce guide (`tests/test_conteneur.py`) ; le paquet
  (`bash scripts/verifier_embarquement.sh`, ou `tests/test_embarquement_paquet.py`, marqué `lent` : roue construite et
  installée hors du dépôt, seuils lus de là, dossiers de travail).
- **À lancer par la coordination** : `docker build -t wisp .` (taille à noter ci-dessus), puis `bash scripts/banc_conteneur.sh`.
- **Le registre privé** (demande le homelab joignable) : `bash scripts/publier_pypi_internal.sh` (construit, publie, relit
  la page, installe hors du dépôt) ou `--verifier` (relit et installe seulement). Lancé le 13/12/2026 : code 0 sur le
  homelab (1 s en `--verifier`, cache d'`uv` chaud) ; `tests/test_pypi_internal.py` garde la section, le script et la
  version d'accord sans réseau.

## Rejouer le banc dans le conteneur

```bash
bash scripts/banc_conteneur.sh          # l'image « wisp » ; un autre nom : bash scripts/banc_conteneur.sh mon-image
```

Deux passes, code 0 seulement si les deux le sont :

1. les cas HTTP du banc des sites d'entraînement (`scripts/banc_sites_reels.py` : livres avec fiches, pays, API des citations,
   Oscars, témoignages de `web-scraping.dev`), une passe chacun, dans le conteneur ;
2. un cas Chromium : le profil de la page des témoignages de `web-scraping.dev` lue **aussi par le navigateur** (`wisp profiler
   <adresse> --navigateur`). Les témoignages eux-mêmes se lisent aujourd'hui en HTTP (lots htmx) : seul ce profil ouvre
   Chromium, et c'est lui qui prouve que le navigateur démarre dans l'image.

Les sorties sont sous `outputs/banc-conteneur/` (le rapport du banc et `profil-temoignages.json`).

## Service systemd (veille continue)

Pour relire une ou plusieurs recettes en boucle, redémarrer seul et journaliser sous systemd (sans Docker), l'unité est
dans `deploy/` : `deploy/wisp-veille.service`, `deploy/wisp-veille.sh`, `deploy/wisp.env.example`. Installation,
surveillance (`journalctl -u wisp-veille`), mise à jour et sauvegarde : `deploy/README.md`. C'est le mode « même cible
indéfiniment » ; il respecte `robots.txt` et le `Crawl-delay`, et un blocage met la veille en repli, sans franchissement.

L'arrêt est propre : `systemctl stop` envoie `SIGTERM`, Wisp finit la passe en cours, écrit son journal, puis sort
(`interrompue`) ; `TimeoutStopSec=900` laisse le temps à une passe lente. Un cycle suivant d'une veille ne bloque plus sur
une passe d'avant `limitee` (plafond de pages atteint).

**Heures calmes (19/12)** : `--heures-calmes HH:MM-HH:MM` (ou `WISP_HEURES_CALMES` au lanceur du service) donne la
plage, à l'heure murale de l'instant (`datetime.now().astimezone()` en vrai), où **aucune passe n'est lancée** :
début inclus, fin exclue ; une fin plus petite que le début traverse minuit (`22:00-07:00`). Pendant la plage, la
veille calcule le délai jusqu'à la fin (`veille.fin_des_heures_calmes`), écrit au journal une ligne `calme`
(`attente_s`, `reprise`), la compte (`BilanVeille.calmes`, ligne `, N attente(s) en heures calmes` du bilan) et
attend ; `SIGTERM` la réveille (elle sort `interrompue`, sans passe). Les cycles ne se comptent pas pendant
l'attente (`--cycles N` compte les cycles joués). Une plage invalide est refusée avant toute page (code 2) ; sans
l'option, rien ne change. Détail et limites : `docs/essais/veiller-heures-calmes-2026-12-19.md`.

**Santé (19/12)** : `wisp recolte veiller` écrit `<sortie>/sante.json` (à côté de `veille.jsonl`), à chaque passe et
à chaque attente en heures calmes, par fichier temporaire puis remplacement (jamais à moitié écrit). Le fichier dit
`dernier_cycle` (`cycle`, `horodatage`, `recette`, `code`, `statut`), `dernier_succes` (dernière passe `code` 0, ou
`null`), `dernier_arret` (dernière passe arrêtée sur alerte, avec son `arret`, ou `null`), `cycles`, `passes`,
`alertes`, `calmes` et `depuis` (première écriture). Un service qui redémarre (`Restart=always`) relit le fichier au
départ : numérotation des cycles, compteurs et derniers cycle, succès et arrêt continuent (`--cycles N` compte les
cycles de cette commande ; `BilanVeille` aussi) ; un fichier illisible est refusé avant toute page (code 2).
`wisp recolte etat <nom> --sante [FICHIER.json]` le relit sans le modifier (`--json` : clé `sante`) ; fichier absent
ou illisible : refus (code 2). Sans `--sante`, `wisp recolte etat` ne change pas. Détail et limites :
`docs/essais/sante-veille-2026-12-19.md`.
**Budget de volume par hôte entre cycles (19/12)** : `--budget FICHIER.json` avec `--plafond HOTE=N`
(répétable ; l'hôte exact, `127.0.0.1=50`, N pages par fenêtre de 3600 s, marge 0,8 : au moins 2) tiennent
un seul `sources.BudgetVolume` pour toute la commande, partagé entre les cycles et les recettes. Le fichier est
relu avant toute page (les mesures encore dans la fenêtre), écrit à la fin dans un `finally` (même sur un code
non nul) ; un fichier illisible est refusé avant toute page (code 2, jamais remplacé), comme `--budget`
sans plafond ou un plafond qui ne laisse aucune page. Avant chaque cycle, un hôte plafonné à son seuil n'est pas
relu : la veille **attend** que sa fenêtre le laisse lire, ligne `budget` au journal (`hote`, `attente_s`,
`reprise`), réveillée par `SIGTERM` (comme les heures calmes) ; le bilan dit `, N attente(s) au budget`.
Aucun plafond par défaut : un chiffre est un choix de l'opérateur (`--plafond`). Le lanceur du service passe ses
arguments tels quels : `ExecStart=/opt/wisp/deploy/wisp-veille.sh /opt/wisp/recettes/veille.yaml --budget
/var/lib/wisp/budget.json --plafond exemple.fr=50` (un fichier de réglages hors du dépôt, lisible par
l'utilisateur `wisp`, `/var/lib/wisp` est déjà inscriptible) ; sans `--budget`, rien ne change. Détail et limites :
`docs/essais/budget-veille-2026-12-19.md`.
