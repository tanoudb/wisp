# Wisp

**Moteur de récolte de données pour le web.** Wisp lit une *recette* (un fichier YAML qui décrit un site), parcourt le
site page par page, en extrait des enregistrements et les écrit en JSON Lines et en CSV. Il garde son avancement dans une
base SQLite : une récolte coupée reprend où elle s'est arrêtée.

Ce que Wisp fait aujourd'hui :

- trois moteurs de lecture : un client HTTP (`http`), le vrai Chrome (`navigateur`) et un moteur qui choisit tout seul
  (`auto`), voir plus bas ;
- une commande, `wisp`, pour lancer, reprendre, décrire, essayer et noter une récolte ;
- un détecteur de blocage (refus, défi, page vide) qui alimente le moteur `auto` ;
- un rythme réglable par recette (`rapide` par défaut pour la commande `wisp "<demande>" <adresse>` ; `--rythme normal|prudent` au choix), et un débit qui ralentit quand le site répond 429 ou 503 ;
- une lecture en parallèle sur demande (`concurrence: N`, moteur `http`), bornée par le rythme et ramenée à une page à la fois au premier 429 ou 503 ;
- une lecture humaine des pages par défaut, que la recette peut réduire (`flanerie: reduite`) sur un site sans protection ;
- des identités persistantes (un profil Chrome par visiteur, avec son proxy) qui peuvent se partager une récolte ;
- des garde-fous : `robots.txt` respecté sur option (`--robots`), ralentissement sur 429, 503 et `Retry-After` toujours actif, aucune redirection suivie vers un autre hôte, arrêt au premier signe d'alerte,
  arrêt de l'hôte sur un refus explicite d'accès (401, 451, bannissement) ;
- une **mémoire des sites** : chaque tentative de lecture est notée (nombres, codes et empreintes seulement, jamais le
  contenu), contrôlable, figeable et exportable ; deux règles simples la lisent sur demande (`--cerveau`). Voir
  [`docs/memoire.md`](docs/memoire.md) ;
- une **décision apprise** (cran de départ, rythme, retrait d'identité), inactive tant qu'on ne l'active pas, avec repli
  sur les règles fixes : `wisp modele entrainer|evaluer|activer|lister|revenir`. Voir [`docs/decision.md`](docs/decision.md).

Ce que Wisp ne fait pas : il n'a aucun solveur de CAPTCHA tiers et ne fabrique aucun jeton de validation ; il n'a jamais
été essayé sur un site tiers dans ce dépôt (les tests visent un faux site local). Voir « Ce qui n'est pas vérifié ».

## Démarrer en 2 minutes

Le paquet est publié sur le registre privé (`http://pypi.internal/simple/`) : `uv add wisp` suffit, sans clone du dépôt
(le clone reste la voie pour travailler sur Wisp lui-même, section « Installation »).

```bash
uv init mon-projet && cd mon-projet
uv add wisp --index http://pypi.internal/simple/
uv run python -c "import wisp; print(wisp.__version__)"
uv run wisp "titre et prix de chaque livre" https://books.toscrape.com/ --oui --autorisation "<en vertu de quoi vous lisez ce site>" --pages-max 1
```

Comptez environ une minute de plus la **première** fois : `uv add` résout les dépendances et les télécharge de PyPI
(1,4 s ensuite, avec le cache d'uv chaud ; mesuré le 13/12).

`pip install --index-url http://pypi.internal/simple/ wisp` fait la même chose, et le registre se dit une fois pour
toutes dans le `pyproject.toml` du projet :

```toml
[[tool.uv.index]]
url = "http://pypi.internal/simple/"
```

Le moteur `navigateur` lance le Google Chrome installé sur la machine ; sans Chrome (serveur, conteneur), il lance le
Chromium de Patchright : `uv run patchright install chromium`. Le disque interne est presque plein : sur ce poste, le
Chromium vit sur le SSD, et `PLAYWRIGHT_BROWSERS_PATH` dit où (`<volume>` : `/Volumes/ssd 1 to`, le motif `ssd*` évite
l'espace finale du nom) :

```bash
B=$(ls -d /Volumes/ssd*/)
PLAYWRIGHT_BROWSERS_PATH="${B}ecosysteme-hermes/cache/ms-playwright" uv run patchright install chromium
```

La suite de tests pose cette variable elle-même (`tests/conftest.py`, dossier du SSD seulement) : `uv run pytest` trouve
le Chromium du SSD sans variable à poser à la main.

Trois gestes, sans recette :

```python
from wisp.api import lire_page_detail, lire_pages

# une page, avec son statut : un 404 ne passe plus pour une page lue
page = lire_page_detail("https://books.toscrape.com/")
print(page.statut, page.adresse_finale, len(page.html))   # 200 https://books.toscrape.com/ 51004

# un lot d'adresses dans UN Chrome : un onglet par adresse, `workers` lectures de front
for page in lire_pages(["https://books.toscrape.com/", "https://quotes.toscrape.com/"], workers=2):
    print(type(page).__name__, page.statut)               # Reponse 200 (deux fois)
```

Un **HTTP 429** sur une adresse du lot n'est plus perdu : l'adresse attend (`Retry-After` du site, sinon 2 s
puis 4 s avec gigue) puis est relue, deux fois au plus ; au premier 429, le lot se resserre à une seule lecture
de front pour le reste du lot (jamais rouvert). Mesuré le 16/12/2026 sur Vinted (96 adresses, `workers=4`) :
96/96 fiches en 227,07 s, 0 erreur, contre 67–69 HTTP 429 et 27–29 fiches lues sans ce geste
(`docs/essais/limite-429-2026-12-16.md`).

Le **même lot sur une session** (`lire_pages(urls, session="compte")`) lit N adresses dans le seul Chrome du profil
persistant de la session (`ouvrir_session`, où le login se fait à la main) : un onglet par adresse, `workers` lectures de
front, verrou du profil pris une fois pour tout le lot et rendu à la fin, mêmes refus que `lire_page_detail(session=…)`
(session inconnue, proxy différent, autre site, profil pris par un autre processus). Une session encore ouverte dans le
processus est refusée : `fermer_session` d'abord, son profil garde le login et le lot ouvre son Chrome dessus — une page de
compte se lit alors à la vitesse d'une page ordinaire, sans rouvrir Chrome par adresse.

Trois gestes de plus, hors du moteur, par la même façade :

```python
from wisp.api import Entree, Fichier, LecteurRobots, Resultat, decompresser, lire_sitemap, outputs, racine, seuils

# le robots.txt d'une origine, lu comme le moteur le lit : jamais le Chrome d'une identité
lecture = LecteurRobots(["web-scraping.dev"]).lire("https://web-scraping.dev/products")
print(lecture.statut, lecture.source)                        # 200 réseau
print(lecture.robots("wisp").permis("/products"))            # True (rien ne l'interdit)
print(lecture.robots("wisp").permis("/robots-disallowed"))   # False (« Disallow: /robots-disallowed »)

# les dossiers du moteur : les seuils livrés (la roue les emporte), le dossier de travail et ses écritures
print(seuils(), racine(), outputs())

# le moisson d'un sitemap, réseau injecté : le même que `wisp.sitemap`, le même que la CLI
resultat: Resultat = lire_sitemap("https://exemple.test/sitemap.xml", lire, {"exemple.test"})
print([entree.adresse for entree in resultat.entrees], resultat.motifs)
print(decompresser(b"\x1f\x8b..."))                          # (octets, motif) : gzip ou non, borné à 50 Mo
```

`LecteurRobots` et `LectureRobots` sont la lecture des `robots.txt` (le seul chemin par lequel Wisp lit un
`robots.txt`, sans navigateur ni cookies d'identité) ; `racine()`, `racine_d_etat()`, `outputs()`, `seuils()` et
`est_installe()` sont les dossiers du moteur (les mêmes que `wisp.reglages`, lus à chaque appel : `WISP_RACINE` ou
`WISP_SEUILS` posé entre deux appels se voit) ; `lire_sitemap`, `Resultat`, `Entree`, `Fichier` et `decompresser`
sont la lecture des sitemaps (le même moisson que la CLI et que `wisp.sitemap`, le réseau restant celui de
l'appelant : `lire(adresse)` rend la `Lecture` du fichier, `decompresser` les octets d'un gzip lu par le projet
lui-même). C'est ce dont un projet qui construit sa propre collecte a besoin sans importer l'interne : ces noms
faisaient déjà partie de la roue, ils sont désormais du contrat public (`__all__` de `wisp.api`).

Une lecture prend ~1,6 s, mais elle prend parfois ~31 s et réussit : la fermeture du navigateur attend alors
30 s un Chrome qui ne sort pas (mesuré le 14/12/2026, voir
[`docs/essais/lecture-lente-2026-12-14.md`](docs/essais/lecture-lente-2026-12-14.md)). Chaque étape est donc
chronométrée : `page.duree_ms` dit **la lecture seule** (il s'arrête avant la fermeture) et
`page.etapes_ms` dit chaque étape (`lancement`, `onglet`, `goto`, `défi`, `chargement`, `attente`, `pose`,
`état`, `lecture`, `fermeture`), en millisecondes. Une étape au-delà de 3 s est dite au journal (`wisp.api`)
avec la pile qui l'a attendue, et la fermeture qui n'en finit pas est annoncée au bout de 3 s. Pour suivre ces
traces, régler le journal : `logging.basicConfig(level=logging.DEBUG)` (ou `WARNING` seul pour les lenteurs).

Le moteur ferme ses Chrome de la même façon, et le dit de même : `DriverWisp` chronomètre ses étapes (lecture,
session, fermeture), une étape au-delà de 3 s est dite au journal (`wisp.moteur`) avec la pile, une fermeture qui
n'en finit pas y est annoncée au bout de 3 s, et les durées sont rendues avec la navigation
(`ResultatNavigation.etapes_ms`, donc `Reponse.etapes_ms` du parcours) et avec les mesures de la session
(`fermetures_ms`). Mesures du 14/12/2026 (fermeture du contexte à 30,07 s une fois sur deux à vide, 115–258 ms le
reste) : [`docs/essais/fermeture-moteur-2026-12-14.md`](docs/essais/fermeture-moteur-2026-12-14.md).

Le délai du défi (`delai_defi_s`) reste **30 s** (`DELAI_DEFI_S_DEFAUT`) : mesuré le 14/12/2026, une page de
blocage `403` « Attention Required! » ne cesse pas de l'être à 45 s (47,3 s) ni à 60 s (62,2 s), et le ~31 s
d'une lecture est la fermeture, pas le défi — relever le délai n'y lit aucune page et coûte 15 s de plus par
page bloquée (voir [`docs/essais/defi-par-defaut-2026-12-14.md`](docs/essais/defi-par-defaut-2026-12-14.md)).

Un **blocage** n'attend pas ce délai : un `403`/`429` « Attention Required! | Cloudflare », « You have been
blocked » ou une page 1020/1015 (`sentinelle.detecter_blocage`) lève `DefiNonPasse` tout de suite, le message
dit « blocage » (statut, titre), et la façade ne consomme pas le budget (35,2 s → 0–1 s, mesuré le 15/12/2026).
Une **vérification** qui passe (« Just a moment… », formulaire, Turnstile, `challenges.cloudflare.com`) garde
son budget : elle cesse en quelques secondes (faux site du banc, `tests/banc_methodes.py`). Un refus explicite
(401, 451, 403 `bannissement`) reste celui de `gardes.refus_explicite` : un blocage Cloudflare n'en est pas un.

Les fichiers écrits suivent `WISP_RACINE` (ou `--sortie`) ; un Wisp installé sans variable écrit dans l'état de
l'utilisateur (`$XDG_STATE_HOME/wisp`, sinon `~/.local/state/wisp`), jamais dans `site-packages`. Mesures de ces
commandes (installation, une page, un lot, la commande entière) dans
[`docs/essais/demarrage-2-minutes-2026-12-13.md`](docs/essais/demarrage-2-minutes-2026-12-13.md) ;
`bash scripts/verifier_demarrage.sh` les refait dans un dossier temporaire et ne rend 0 que si tout passe.

## Installation

Prérequis : `git` et [`uv`](https://docs.astral.sh/uv/) (uv trouve ou télécharge Python 3.12 lui-même).

```bash
git clone <adresse du dépôt> wisp && cd wisp
uv tool install --editable .                       # la commande wisp, dans les outils d'uv
uv tool run --from . patchright install chromium   # le Chromium de Patchright
wisp --version
wisp --help
wisp "titre et prix de chaque livre" https://books.toscrape.com/ --oui --autorisation "<en vertu de quoi vous lisez ce site>" --pages-max 1
```

Le **dossier cloné doit rester en place** : Wisp y lit ses seuils de qualité (`docs/essais/`) et y écrit ses fichiers
(`outputs/`), d'où `--editable`. Le premier essai lit une page de `books.toscrape.com` (site publié pour s'entraîner) et
doit rendre 20 livres, code de sortie 0.

Sur ce poste, le Chromium de Patchright va sur le SSD (le disque interne est presque plein) : remplacez la ligne
`patchright install` par la commande ci-dessus, avec `PLAYWRIGHT_BROWSERS_PATH`. La suite de tests pose la variable
elle-même : `.venv/bin/python -m pytest -q` (ou `uv run pytest`) trouve le Chromium du SSD sans rien exporter.

`bash scripts/verifier_installation.sh` fait exactement ces commandes dans un dossier temporaire (clone local, outils uv à
part, rien du poste touché) et ne rend 0 que si tout passe : `wisp --version` donne un numéro, `wisp --help` parle de
`recolte`, l'extraction rend au moins 20 lignes. Il ne fait rien d'autre. `--garder` conserve le dossier temporaire.

Le moteur `navigateur` lance le **Google Chrome installé sur la machine** (`channel: chrome`) : le script ne l'installe
pas, et l'essai ci-dessus n'en a pas besoin (moteur `http`). Sous Linux sans Chrome (serveur, conteneur arm64), Wisp lance
le Chromium de Patchright à la place et le dit : voir [`docs/serveur.md`](docs/serveur.md). Pour travailler sur Wisp
lui-même : `uv sync --extra dev` (pytest, ruff), puis `uv run pytest -q`.

Les fichiers écrits (récoltes, identités, mémoire des sites) vont sous `outputs/` à la racine du dépôt, dossier ignoré par git.

Une application qui **embarque** Wisp (sous-module git, subtree, paquet installé) ne le laisse pas écrire dans son propre
paquet : elle pose `WISP_RACINE` (son dossier de travail : `outputs/`, `experiences/`, `autorisations.yaml`), ou
`WISP_OUTPUTS` pour séparer les écritures. Les deux se lisent à chaque commande, jamais à l'import : Wisp seul n'en a
besoin d'aucune, et sans elles rien ne change (racine du dépôt). Un Wisp **installé** (paquet dans site-packages) sans
variable écrit dans l'état de l'utilisateur (`$XDG_STATE_HOME/wisp`, sinon `~/.local/state/wisp`), jamais dans
l'environnement Python. Les autres dossiers ont leur variable
(`WISP_MEMOIRE`, `WISP_MODELES`, `WISP_IDENTITES`, `WISP_CACHE_ROBOTS`, `WISP_AUTORISATIONS`, `WISP_EXPERIENCES`,
`WISP_SESSIONS` pour le profil Chrome d'une session, `WISP_CAFILE` pour le magasin de CA de la vérification TLS).
Les seuils livrés, eux, suivent le **code** : `docs/essais/` du dépôt (ou du sous-module `vendor/wisp`) et la roue les
emporte sous `wisp/seuils/` ; un projet embarqué les lit donc **sans** `WISP_SEUILS` (section suivante), et un projet
qui écrit ses propres seuils (calibrage) les donne par `WISP_SEUILS`.

## Le paquet (roue et archive source)

`uv build` produit les deux fichiers dans `dist/` : la roue (`wisp-0.2.4-py3-none-any.whl`, le paquet installable) et
l'archive source (`wisp-0.2.4.tar.gz`, le code de quoi reconstruire la roue). La roue emporte le code **et** les seuils
livrés de `docs/essais/*.json`, rangés sous `wisp/seuils/` : un Wisp installé lit ses seuils dans son propre paquet,
jamais dans ceux de l'application qui l'embarque, et `--no-deps` suffit pour les lire (`wisp.reglages` n'a besoin
d'aucun paquet tiers ; seul le moteur, à son premier usage, demande Patchright). Un projet qui embarque le moteur par un
sous-module ou une dépendance de chemin (`vendor/wisp`) lit `vendor/wisp/docs/essais` **sans variable** : les seuils
livrés suivent le code, pas le dossier de travail.

```bash
uv build --out-dir /tmp/wisp-dist                                    # la roue et l'archive source, hors du dépôt
uv venv /tmp/wisp-embarquement --python 3.12                          # l'environnement d'essai, hors du dépôt
uv pip install --python /tmp/wisp-embarquement/bin/python /tmp/wisp-dist/wisp-*.whl
/tmp/wisp-embarquement/bin/wisp --version                            # wisp 0.2.4
```

Un Wisp installé écrit dans l'état de l'utilisateur (`$XDG_STATE_HOME/wisp`) ; `WISP_RACINE` (son dossier de travail)
et `WISP_SEUILS` (un autre dossier de seuils) le déplacent, et un paquet embarqué ne reçoit **rien** dans son
`site-packages`. `bash scripts/verifier_embarquement.sh` fait ces commandes dans un dossier temporaire (roue construite,
environnement hors du dépôt, rien du poste touché) et vérifie en plus la roue (ses seuils dessous, aucun `.venv`) et
l'archive, les seuils lus sans aucune dépendance, et les dossiers : il ne rend 0 que si tout passe, et `--garder`
conserve le dossier.

## Démarrage en 5 minutes

Le dépôt fournit un faux site d'annonces (12 annonces, 3 pages de liste) et une recette qui le lit.

```bash
# terminal 1 : le site de démonstration, sur http://127.0.0.1:8765
uv run python tests/site_factice.py

# terminal 2 : lancer la récolte, regarder, lire le résultat
uv run wisp recolte lancer exemples/annonces.yaml
uv run wisp recolte etat annonces
head -n 2 outputs/recoltes/annonces/passe-001/annonces.jsonl
```

Résultat attendu : `Terminée : 15 pages (12 fiche, 3 liste), 12 annonces`, et dans
`outputs/recoltes/annonces/passe-001/` : `annonces.jsonl`, `annonces.csv` (UTF-8 avec BOM, séparateur `;`, pour Excel
en France), `nouveautes.*` et `resume.json` (le compte rendu complet de la passe).

Pour comparer à une vérité connue, écrire un fichier JSON Lines (une ligne par enregistrement attendu, par exemple
`{"collection": "annonces", "reference": "REF-001", "prix": 107500}`) et lancer
`wisp recolte noter annonces --verite verite.jsonl`.

Pour récolter votre propre site : copier `exemples/annonces.yaml`, l'adapter (format dans
[`docs/recettes.md`](docs/recettes.md)), l'essayer page par page avec
`wisp recolte essayer ma-recette.yaml <adresse d'une page>`, puis lancer. Un site qui n'est pas local exige une ligne
`autorisation` dans la recette.

## La commande `wisp`

```text
wisp "<demande>" <adresse> [--essai]   de la demande à la recette et à la récolte, en une commande (docs/demande.md)
wisp "<demande>" <adresse> --reparer   reprendre la recette écrite ; si le site a changé, la réparer seule (docs/reparation.md)
wisp "<demande>" <adresse> --sans-memoire   ne pas repartir de la méthode gardée, ne pas la garder (docs/memoire.md)
wisp recolte lancer <recette.yaml>     lancer une passe neuve
wisp recolte reprendre <nom>           continuer la dernière passe (coupée, arrêtée ou limitée)
wisp recolte etat <nom> [--json] [--sante [FICHIER.json]]   décrire la récolte : pages, enregistrements, alertes, arrêt,
wisp recolte essayer <recette> <url>   lire une page et montrer ce que la recette y trouve (n'écrit rien)
wisp recolte noter <nom> --verite F    comparer la récolte à un fichier de vérité (JSON Lines)
wisp recolte veiller <recette.yaml> [...] surveiller une ou plusieurs recettes, filtrer et alerter sur nouveauté
wisp profiler <url> [--json] [--navigateur [--cliquer SÉLECTEUR] [--champs a,b]] le profil d'un site avant de le récolter
wisp recette proposer <url> [--fiche <url>] [--sortie f.yaml]   un modèle LOCAL écrit un brouillon de recette (un appel par site)
wisp memoire voir|qualite|geler|oublier|exporter|juger            la mémoire des sites (docs/memoire.md), sans réseau
wisp memoire methodes [HÔTE] | oublier-methodes HÔTE              les méthodes gagnantes gardées (docs/memoire.md), sans réseau
wisp modele entrainer|evaluer|activer|lister|revenir             la décision apprise (docs/decision.md), sans réseau
```

`wisp --help` et `wisp recolte lancer --help` donnent toutes les options. Les principales pour `lancer` :
`--moteur http|navigateur|auto`, `--identite NOM` ou `--identites a,b,c`, `--defis oui|non` (ou `--sans-defis`),
`--renouveler N`, `--seuil-usure S` (avec `--identites`), `--humain`, `--attente-humain S`, `--pages-max N`, `--tranche NOM=VALEUR`, `--sans TYPE`, `--tout-refaire`,
`--robots` (respecter robots.txt), `--sans-cache`, `--proxy-robots http://HOTE:PORT`, `--user-agent-robots TEXTE`, `--sortie DOSSIER`, `--hote NOM`, `--strict`.
(`--proxy-robots`, `--user-agent-robots` et `--sans-cache` existent aussi sur `wisp profiler`, `wisp recette proposer` et `wisp recolte essayer`.)
Mémoire des sites (sur `lancer` et `reprendre`) : `--sans-memoire`, `--cerveau` ou `--sans-cerveau`, `--sensible [NOM]`,
et `--source reel|synthetique|labo|rejeu` (sur `lancer`).

**La commande se souvient** (étape 8) : après une commande réussie, Wisp garde la méthode gagnante (méthode, recette,
cran de transport, signatures de champs) par site, forme d'adresse et champs demandés, dans `~/.local/state/wisp/methodes`
(ou `$WISP_METHODES`), hors du dépôt, sans cookie ni jeton. La commande suivante, sur le même site, la même forme
d'adresse et les mêmes champs, relit quelques pages avec la recette gardée : si elles passent, le profil et l'essai sont
sautés ; sinon la réparation, puis le plan complet. Le rapport dit ce qui s'est passé (ligne `Mémoire`).
`--sans-memoire` l'ignore ; `wisp memoire methodes` la liste ; `wisp memoire oublier-methodes HÔTE` l'efface pour un site.
Détail et limites : `docs/memoire.md`, « La mémoire des méthodes ».

**`--hote NOM`** (répétable ; sur `recolte lancer`, `reprendre`, `essayer` et `recette proposer`) ajoute un hôte pour cette
commande, **sans modifier le fichier de la recette** : `--hote livres.exemple.fr`, ou `--hote '*.exemple.fr'` pour tous les
sous-domaines d'`exemple.fr`. Il est gardé dans l'état de la récolte : une reprise garde le même périmètre (et le dit).

**Codes de sortie** : `0` tout s'est bien passé ; `1` alerte ou arrêt (récolte arrêtée sur un signe d'alerte,
interrompue, notation sous le seuil, contrôle de qualité `BLOQUÉ`, échec de lecture avec `--strict`, page non lue, erreur
inattendue) ; `2` erreur d'usage,
refusée avant toute requête (option, recette invalide, autorisation absente, `robots.txt`, verrou pris, récolte inconnue) ;
`3` pour `wisp "<demande>"` : la page de départ a **répondu** par un défi ou un refus (403, DataDome…) que Wisp ne franchit pas.
Une page qui n'a pas répondu (réseau coupé, délai, nom introuvable, certificat, adresse absente d'un rejeu hors ligne)
n'est pas un défi : code `1`, avec la cause (« aucune réponse du site : … »).

**Garder et rejouer les pages lues.** `wisp "<demande>" <adresse> --garder-pages <dossier>` range chaque page lue
(`NNN-<étape>-<hôte>.<ext>` et `index.jsonl`, secrets masqués, 200 pages au plus) ; `--rejouer-pages <dossier>` refait la commande
**sans aucun accès au réseau**, depuis ces fichiers (une adresse absente est dite, jamais lue). Guide : `docs/essais/a-rejouer.md`.

## Faire écrire la recette par un modèle local

`wisp recette proposer <url> [--fiche <url-d-une-fiche>] [--sortie brouillon.yaml] [--modele NOM] [--point URL]` lit la
page de liste (et une fiche), envoie un **échantillon compact** à un modèle servi **sur cette machine** (LM Studio,
`http://127.0.0.1:1234/v1` par défaut ; tout autre hôte est refusé) et écrit un **brouillon** de recette. **Un appel par
site, zéro par page** : le modèle ne propose que des sélecteurs, des formats et des motifs ; Wisp pose les hôtes (celui de
l'adresse sans `www.`, et ses sous-domaines : `[exemple.fr, "*.exemple.fr"]`), le départ, le rythme, le moteur et une `autorisation` « À REMPLIR », contrôle chaque champ sur l'échantillon (champ vide retiré avec
alerte, une seule relance) et récolte ensuite sans modèle. Trois réparations sont faites par Wisp, jamais par le modèle,
et dites dans les alertes : un conteneur répété en tête d'un champ de bloc (`section article h2` pour un bloc
`article`) est retiré tant qu'il enveloppe bien le bloc ; un identifiant dynamique (`#live-9f8a3c1d`, `#cart-40213`)
n'est jamais gardé dans `requis` ; un `motif_adresse` refusé par le contrôle anti-ReDoS est remplacé par le chemin de la
page d'échantillon. Le brouillon se **relit** avant de récolter ; il est écrit par
défaut dans `outputs/recettes-proposees/<nom>.yaml`. `python -m wisp.sans_recette <url> --llm` y mène quand l'extraction
sans recette est peu sûre ; sans `--llm`, rien n'est jamais envoyé à un modèle. Mesures : `docs/essais/recette-llm-2026-12-02.md`.

## Profiler un site avant d'écrire la recette

`wisp profiler <url>` dit à quoi on a affaire, en lecture seule et **en trois requêtes au plus** : `robots.txt`, la page
(moteur HTTP ; un 301 ou 308 qui reste sur le même hôte est suivi, trois sauts au plus, chacun sous `robots.txt` avec
`--robots` ;
jamais une redirection vers un autre hôte, ni un 302), puis le premier sitemap annoncé s'il y en a un, **sauf après un
refus ou une page de défi** (le premier fichier seulement :
combien de `<loc>`, et la part qui porte un `lastmod` ; un index : le nombre de fichiers qu'il annonce, plus la lecture
de son premier enfant pour cette part, soit **quatre requêtes** dans ce seul cas). Il rend :

- `robots.txt` : sans `--robots`, « ignoré » et ses lignes `Sitemap:` seules ; avec `--robots` : présent ou non, règles du
  groupe de l'agent `wisp` qui touchent l'adresse, `Crawl-delay`, `Sitemap:` ;
- la page : statut, taille, durée, fournisseurs reconnus par leurs en-têtes (Cloudflare, Akamai, DataDome…), verdict du
  détecteur de blocage (`ok`, `bloque`, `defi`, `limite`, `vide`) et son motif ;
- le JSON embarqué : chaque bloc trouvé (`ld+json` avec ses `@type`, `next_data`, `etat:NOM`, `variable:NOM`), sa taille
  et ses premières clés, et les blocs écartés avec leur motif ;
- les signes d'une page écrite par JavaScript (texte presque absent, `#root` ou `#app` vide, nombre de scripts, ou une
  coquille : moins de 1 000 caractères de texte, au moins 5 scripts, texte sous un vingtième de la page) ; une page
  probablement écrite par JavaScript, sans bloc JSON, recommande `navigateur` ;
- une **recommandation** et sa raison : `api` (la page lit ses données par un appel JSON : l'adresse est donnée, voir
  plus bas), `http` (contenu lisible en HTTP), `json` (données dans un bloc : le bloc est nommé, prêt à copier dans la
  recette), `navigateur` (page vide sans bloc JSON, ou page de défi), `arret` (refus, limite de débit, redirection,
  page absente, `robots.txt` interdit ou inaccessible).

`--navigateur` ajoute une lecture : la même page rendue par Chrome, comparée à la lecture HTTP (taille, texte visible,
liens, le contenu apparaît-il ?), et le **relevé des réponses JSON** que la page reçoit pendant son rendu (voir
« Trouver l'API JSON d'une page »). `--json` écrit le profil pour un programme, en ASCII échappé : un texte hostile venu
de la page (caractère de contrôle C1, de direction) n'arrive jamais brut dans le terminal. Jamais de contournement :
aucune résolution de défi, aucun nouvel essai après un refus ; le seul clic possible est celui que la personne demande
(`--cliquer`, un seul) ; avec `--robots`, si `robots.txt` interdit l'adresse, la page n'est pas demandée ; après un refus, ni sitemap ni
navigateur. La commande rend `0` dès que le profil est établi (c'est la recommandation qui décide) et `2` pour une
adresse qui n'en est pas une, ou pour `--cliquer` sans `--navigateur`. Limite : sans `--cliquer`, un contenu chargé après
un clic ou un défilement n'apparaît ni dans le HTML ni dans un bloc JSON, et la recommandation reste `http`. Exemples
réels : `docs/essais/profiler-2026-12-01.md`, `docs/essais/api-json-2026-12-01.md`.

### Trouver l'API JSON d'une page

Beaucoup de pages remplissent leurs données par un appel `fetch` ou XHR qui rend du JSON : le lire directement est le
plus rapide et le plus exact.

```bash
wisp profiler https://www.scrapethissite.com/pages/ajax-javascript/ --navigateur --cliquer "a.year-link"
```

Avec `--navigateur`, le profil liste les réponses JSON que la page a reçues au chargement : adresse, méthode, statut,
`Content-Type`, taille, premières clés, et le nombre d'éléments de la liste principale avec son chemin (`[*]`,
`results[*]`). Sont listées les réponses **du même hôte que la page** et celles d'un **sous-domaine du site** que les hôtes
du profil déclarent (`api.<domaine>`, `efts.<domaine>` : repérées « sous-domaine du site », avec le joker `*.domaine` à
écrire dans `hotes:` de la recette : jamais suivies sans cette déclaration) ; celles de tout autre hôte sont comptées, jamais
listées ni lues. Si la page n'en fait aucune au chargement, le profil le dit. `--cliquer <sélecteur>` ajoute **un seul clic**
sur un élément de la page elle-même (lien, bouton), puis relève les réponses JSON qui suivent. Il n'a jamais lieu sur une
page qui est un défi, un refus ou une limite ; l'élément doit exister, être visible et ne pas être un cadre
(`iframe`) : un cadre d'un autre site n'est jamais cliqué. Quand une réponse porte des données (succès, au moins
100 octets, une liste non vide), la recommandation devient `api`, avec l'adresse et le chemin des éléments. Quand la
page en fait plusieurs, c'est la plus **pertinente** qui est proposée, pas la plus volumineuse : d'abord celle qui porte le
plus des champs attendus (`--champs prix,surface,ville`, une clé qui les contient compte), puis celle dont les éléments
ont le plus de champs, puis le plus d'éléments (des punaises de carte, cent éléments de trois champs, cèdent devant vingt
annonces complètes).

### Partir du sitemap d'un site

Quand le profil annonce un sitemap, une recette peut partir de lui : toutes les adresses du site d'un coup, sans parcourir
de liste, et une passe suivante ne relit que ce dont le `lastmod` a changé.

```yaml
depart:
  - {sitemap: "https://exemple.test/sitemap.xml", type: fiche, filtre: '^/produit/\d+$', depuis_lastmod: true}
```

`sitemap: robots` (avec `site: https://exemple.test`) lit les lignes `Sitemap:` du `robots.txt`. Un sitemap, un index de
sitemaps imbriqués, compressé ou non : lu **sans analyseur XML** (aucune entité externe), borné (50 000 adresses et 50 Mo
décompressés par fichier, 3 niveaux d'index, 50 fichiers au plus par défaut) ; une adresse d'un autre hôte est écartée et
comptée. Chaque fichier est une requête comptée comme une page pour le rythme, le débit et `robots.txt`, mais ce n'est pas
une page de récolte. Moteurs `http` et `auto` (les fichiers sont lus par le cran HTTP, sans jamais monter au navigateur) ;
le moteur `navigateur` est refusé. Le même moisson se lit par la façade de bibliothèque, réseau injecté
(`lire_sitemap`, voir plus haut) : une recette et un projet qui construit sa collecte lisent les mêmes fichiers, avec
les mêmes bornes. Exemple réel,
[`exemples/web-scraping-dev-sitemap.yaml`](exemples/web-scraping-dev-sitemap.yaml) : 25 fiches de `web-scraping.dev` (28 au
sitemap) en 52 s, puis une seconde passe sans relire aucune fiche (25 « inchangées »). Voir
[`docs/recettes.md`](docs/recettes.md) et [`docs/essais/sitemap-2026-12-01.md`](docs/essais/sitemap-2026-12-01.md).

## Les trois moteurs

| Moteur | Ce que c'est | Quand le choisir |
|---|---|---|
| `http` (défaut) | Client HTTP qui imite la pile TLS d'un navigateur (`curl_cffi`), sans JavaScript, sans navigateur. | Le site sert son contenu dans le HTML et ne s'oppose pas à un client HTTP. C'est le plus rapide et le moins cher. |
| `navigateur` | Le vrai Chrome, avec fenêtre, sans réglage d'empreinte, avec des gestes humains (souris, défilement, pauses). | Le contenu dépend de JavaScript, ou le site refuse un client HTTP. Plus lent (plusieurs secondes par page). |
| `auto` | Commence en `http`, **monte d'un cran** quand une page est un refus, un défi ou une coquille vide : `http`, puis `navigateur`, puis `navigateur` avec une identité si `--identite` est donné. | Quand on ne sait pas d'avance. Il garde le cran atteint pour la suite de la passe et ne monte jamais sur un 429 (un moteur plus lourd ne change pas le débit toléré). |

Le choix se fait par la clé `moteur:` de la recette ou par `--moteur` (qui l'emporte). Avec `auto`, `resume.json` porte
une clé `escalade` : cran atteint, chaque montée (adresse, verdict, motif, fournisseur reconnu) et deux comptes par
cran, sur le dernier lancement ; `wisp recolte etat` les affiche aussi. Sur un site sans protection, `auto` reste au
cran `http` (nommé `rapide` dans les comptes rendus). Avec `auto`, le cran `http` se présente comme le Chrome installé
(même système, même version, même langue, lus sans lancer Chrome ; Chrome introuvable : il garde sa propre identité) pour
que la montée reste le même visiteur. Il garde les cookies que le site pose et les renvoie (par hôte, le temps de la
passe) ; à la montée, le Chrome (profil neuf) reçoit ces cookies, et lit les adresses sans les paramètres que
la recette déclare dans `parametres_ignores` (le jeton de session d'une adresse de départ n'est pas rejoué). Le
moteur `http` choisi à la main ne change pas.

- `pages_par_niveau` : les pages **rendues** par chaque cran. Une page qui fait monter est comptée au cran qui a fini
  par la rendre.
- `lectures_par_niveau` : **chaque lecture** faite par chaque cran, y compris celle qui a déclenché une montée. Sur
  `quotes.toscrape.com/js/` (10 pages) : `pages_par_niveau` rapide 0, navigateur 10 ; `lectures_par_niveau` rapide 1,
  navigateur 10.

`robots.txt` n'entre dans aucun des deux.

### Lire le JSON que la page contient déjà

Beaucoup de pages livrent leurs données en JSON dans le HTML (`<script type="application/ld+json">`,
`__NEXT_DATA__`, `window.__INITIAL_STATE__ = {…}`, `var data = […]`). Un enregistrement de recette peut les lire
(`json:` dans la recette, voir [`docs/recettes.md`](docs/recettes.md)) : **sans navigateur et sans jamais exécuter de
JavaScript**. Pour un type de page lu ainsi, le contenu attendu est la présence du bloc JSON : s'il est là, la page HTTP
n'est pas « vide » et `auto` ne monte pas ; s'il manque ou ne se décode pas, le verdict est `vide` et `auto` monte comme
avant. Exemple réel, [`exemples/quotes-toscrape-json.yaml`](exemples/quotes-toscrape-json.yaml) : les 100 citations de
`quotes.toscrape.com/js/` en 10 pages, `lectures_par_niveau` navigateur 0, en 9,8 s (la version qui lit le DOM monte au
navigateur : 70 s). Chaque enregistrement exporté porte `_source` : `json` ou `dom`.

### Lire directement une API JSON

Un type de page peut déclarer `reponse: json` : le corps de la réponse est du JSON et non une page. Ses enregistrements se
lisent par `json: {bloc: "reponse", elements: "…"}` et les liens à suivre par `suivre: [{json: "next", vers: …}]`
(adresse relative ou absolue, mêmes règles d'hôte que les liens HTML : un autre hôte est compté et jamais suivi). Le
moteur `http` suffit ; le contenu attendu est un JSON valide qui donne au moins un élément, sinon le verdict est `vide` et
le moteur `auto` ne monte **pas** au navigateur (il ne rendrait pas plus de JSON), contrairement à un refus ou un défi.
Exemple réel, [`exemples/oscars-scrapethissite.yaml`](exemples/oscars-scrapethissite.yaml) : les 87 films primés de
`scrapethissite.com/pages/ajax-javascript/` (six années) en 6 requêtes et 7,4 s, sans navigateur. Voir
[`docs/recettes.md`](docs/recettes.md).

## Les défis

Un *défi* est une page de vérification (case Turnstile, contrôle JavaScript…) servie à la place de la page demandée.
L'option `resoudre_defis` règle ce que fait Wisp :

- **`true` (par défaut, sur toute cible)** : le moteur à navigateur clique la case du défi quand elle se présente,
  comme le font les outils du marché. Il n'y a aucun solveur tiers et aucun jeton fabriqué ; ce que vaut le clic dépend
  du navigateur. Le moteur `auto` suit la même option pour ses crans navigateur.
- **`false`** : le moteur ne clique **jamais**. Un défi détecté a alors l'un de deux effets :
  - fenêtre visible et `intervention_humaine` actif (`--humain` ou la recette) : **pause**. Wisp écrit une alerte
    claire dans le terminal et dans l'état (événement `defi_attente_humaine`), regarde la page sans rien cliquer, et
    reprend dès que la page n'est plus un défi. L'attente est bornée par `--attente-humain` (300 s par défaut) ; au-delà,
    arrêt propre avec alerte ;
  - sinon : arrêt propre, alerte `defi`, motif « défi non résolu (option désactivée) ».

Où la régler : dans la recette (`resoudre_defis`, `intervention_humaine`, `attente_humain_s`), ou en ligne de commande
(`--defis oui|non`, `--sans-defis`, `--humain`, `--attente-humain S`), qui l'emporte. La valeur est enregistrée dans
l'état de la passe, dans `resume.json` (clé `defis`, avec chaque pause humaine) et dans la configuration du pilote ; une
reprise garde la valeur de la passe (la changer demande de relancer avec `lancer`).

Limites : la pause humaine ne marche qu'avec un moteur à fenêtre (`navigateur`, ou `auto` une fois monté au navigateur) ;
avec `http` ou une fenêtre cachée, un défi arrête la récolte. Seuls les défis servis à la place d'une *page* sont traités
ainsi.

## Identités et proxy par identité

Une **identité** est un visiteur persistant : un dossier avec son propre profil Chrome (cookies, stockage), son état
(`ok`, `alerte`, `banni`, `retiree`) et le journal de ses visites, sous `outputs/identites/<nom>/` (ou `WISP_IDENTITES`).
`--identite NOM` donne le même visiteur d'une passe à l'autre (moteurs `navigateur` et `auto`) ; une reprise garde
l'identité de la passe. Après un signe d'alerte, l'identité est refusée pendant une heure ; bannie, elle ne resservira
jamais.

`--identites a,b,c` (moteur `navigateur`) fait partager une récolte à plusieurs identités : une file commune, une page à
une seule identité à la fois, chaque identité dans son processus à son rythme (`--pages-visite`, `--ecart`, `--plage`
pour le fixer). Une identité tombée s'arrête net et sa page retourne en file ; deux identités ne peuvent partager ni
profil, ni graine, ni proxy. Une identité qui n'a rien à prendre (les autres tiennent les dernières pages) n'attend plus
une durée fixe : elle regarde l'état partagé toutes les 0,5 s et repart dès qu'une page revient en file ou que plus
personne n'en tient une ; 30 s au plus (le plafond).

**Usure et renouvellement.** Chaque identité garde ses compteurs (défis, alertes, refus de ressource, pages lues) dans son
`identite.json` ; leur somme pondérée avec son âge est son **score d'usure** (`src/wisp/usure.py`). Au seuil
(`--seuil-usure`, 100 par défaut), elle est **retirée** avant d'être bannie (état `retiree`, refusée pour toujours,
jamais effacée). `--renouveler N` (ou la clé `renouvellement` de la recette) remplace chaque identité bannie ou retirée
par une identité **neuve** (nom dérivé d'un préfixe, profil Chrome neuf, graine neuve, rien copié), N fois au plus par
récolte ; au-delà, la récolte s'arrête proprement avec le motif. Une réserve de proxys (`renouvellement.proxys`) donne un
proxy à chaque neuve, jamais le même à deux identités. `wisp recolte etat` et `resume.json` listent les identités
créées, retirées, bannies et le score de chacune. Détail : [`docs/recettes.md`](docs/recettes.md), « Renouveler les
identités ».

Le **proxy d'une identité** se déclare dans son dossier, jamais en option de commande :

```python
from wisp.identite import declarer_proxy

declarer_proxy("ident-a", "http://proxy.exemple:3128", "utilisateur", "mot-de-passe")  # ou socks5://…
```

Le fichier `proxy.json` est écrit en droits 0600. Chrome ne parle qu'à un relais local qui tient les identifiants, exige
un jeton aléatoire par lancement et sert de verrou réseau : il n'y a aucun repli sur une connexion directe.

## Recettes, reprise et état

Le format d'une recette est décrit dans [`docs/recettes.md`](docs/recettes.md).

Chaque récolte a son dossier (`outputs/recoltes/<nom>/`) avec `etat.sqlite3` (l'avancement : pages à faire, lues,
enregistrements, événements) et un dossier `passe-NNN/` par passe (exports et `resume.json`). L'état fait foi ; les
exports sont réécrits en entier à chaque arrêt.

**Un échec de lecture ne se cache pas.** Une page attendue (mise en file par le départ ou par un lien) qui n'a rien
rendu est un **échec de lecture** : statut >= 400 hors fin déclarée par la recette (`statuts_de_fin`), sélecteur `requis`
absent, page vide après l'attente, ou extraction cassée. Elle est comptée (`echecs` dans `resume.json` et dans
`wisp recolte etat`, `pages.echecs` du résumé de fin), tracée dans `passe-NNN/echecs.jsonl` (une ligne JSON par page :
`adresse`, `type`, `statut`, `decision`), et `rapport.md` la liste sous « Échecs de lecture » — la complétude du rapport
ne porte que sur les lignes écrites, et le verdict ne dit jamais `ACCEPTÉ` seul quand une page manque (il est `ACCEPTÉ
avec avertissements`). `--strict` rend en plus le code de sortie non nul (`1`) : sans, une passe terminée avec un 404
reste en `0` (Stok décide de relancer sur le code, et un 404 n'est pas à réessayer).

- **Une coupure** (Ctrl-C, plantage, extinction) laisse l'état intact : `wisp recolte reprendre <nom>` va jusqu'au
  bout, avec le moteur, l'identité et les options de départ. Les pages qui étaient en cours reviennent en file.
- **Une alerte** arrête la passe (aucun nouvel essai). La reprise est conseillée après une heure
  (`--maintenant` pour passer outre) ; la commande à taper est écrite dans le message d'arrêt.
- **Une limite** (`--pages-max N`) arrête sans alerte (code 0) ; `reprendre` continue sans limite, ou `--pages-max N`
  lit N pages de plus.
- **Les passes suivantes** sont incrémentales : une page déjà lue n'est relue que si son type l'exige (`revisiter`) ;
  `--tout-refaire` repart de zéro.
- **Une page relue est d'abord demandée « inchangée ? »** : Wisp renvoie l'`ETag` et le `Last-Modified` reçus la fois
  d'avant (`If-None-Match`, `If-Modified-Since`) ; un `304` évite le téléchargement, les enregistrements restent et les
  liens de la dernière lecture sont suivis. Option de recette `conditionnel: false` ou `--sans-cache` pour couper.
  `resume.json` et `wisp recolte etat` donnent le nombre de 304 et les octets évités.
- `wisp recolte etat <nom>` décrit tout cela ; `--json` en donne la forme lisible par un programme, `--pages` ajoute le
  journal page par page.

## Garde-fous

- **`robots.txt` est ignoré par défaut** (comme Scrapling et Crawl4AI, décision du 05/12) : ni `Disallow`, ni
  `Crawl-delay`. Seules les lignes `Sitemap:` en sont lues quand le profil ou `sitemap: robots` en ont besoin. **`--robots`
  le fait respecter** (ou `robots: {respecter: true}` dans la recette) : une page qu'il interdit n'est pas demandée, un
  `robots.txt` illisible ou en erreur serveur interdit tout, et le `Crawl-delay` est strict (chaque requête vers l'hôte,
  dès la première, depuis la fin de la réponse précédente). Le rapport de la commande dit ce qui s'applique (« robots.txt
  ignoré » ou le groupe, les règles qui touchent le chemin, le `Crawl-delay`), `resume.json` garde les règles.
  **Dans les deux cas** le ralentissement sur 429, 503 et `Retry-After` reste actif : aucune option ne le coupe.
- **`robots.txt`, quand il est lu, l'est à part, jamais par le navigateur ni par une identité.** Aucun visiteur humain n'ouvre ce
  fichier : le lire avec Chrome, ses cookies et la sortie réseau d'une identité aurait dit « robot » et permis au site
  de lier la lecture à l'identité. Un lecteur unique (`src/wisp/robots_lecteur.py`) le lit pour toute la récolte, le
  sitemap annoncé (même sans `--robots`), `wisp profiler`, `wisp recette proposer`, `wisp recolte essayer` et
  le repli `sans_recette` : le client HTTP de Wisp (empreinte Chrome, jamais une empreinte Python), **sans cookie ni profil d'identité** (`User-Agent` de
  Chrome, jamais le nom du produit ; réglable :
  `robots: {user_agent: …}` ou `--user-agent-robots`), avant
  qu'une identité ou un navigateur ne s'ouvre. Il sort par le **proxy « robots »** s'il est réglé
  (`robots: {proxy: http://hote:port}` dans la recette, ou `--proxy-robots` ; jamais le proxy d'une identité, refusé
  avant toute requête), sinon directement : la passe le note alors une fois (« même adresse IP que la récolte »).
  Il est gardé **24 h sur disque** (`robots: {cache_h: 24}`, de 1 à 168), par origine, pour toutes les commandes et
  tous les processus des identités (une seule lecture pour N identités) : `outputs/robots/`, ignoré par git, dossier
  changé par `WISP_CACHE_ROBOTS`. `--sans-cache` force une nouvelle lecture. `resume.json` et `wisp recolte etat`
  disent, par origine, « lu le … » ou « cache de N min », et la sortie (« direct » ou « proxy robots »). Les règles de
  `robots.txt` sont appliquées comme avant, avec `--robots`. Mesures : `docs/essais/robots-discret-2026-12-02.md`.
- **Aucune redirection n'est suivie vers un autre hôte.** Chaque saut est contrôlé avant d'être demandé (moteur
  `http`) ; avec Chrome, l'adresse d'arrivée est contrôlée ensuite et la passe s'arrête sur une alerte `hors_site`.
- **Les sites autorisés ne s'écrivent pas en dur, mais ne s'ouvrent pas tout seuls.** `hotes` d'une recette reconnaît un
  hôte exact (`exemple.fr`) ou un joker de sous-domaines (`*.exemple.fr` : `www.`, `livres.`… mais pas `exemple.fr`
  lui-même, à lister à part, ni `malexemple.fr`). Un joker trop large est refusé à la lecture de la recette (`*`, `*.fr`,
  `*.co.uk`, `*.github.io`…, liste dans `src/wisp/hotes.py`). Une seule fonction décide, pour la page de départ, les liens,
  le sitemap, les redirections, le verrou réseau du navigateur et le relais des identités. Chaque hôte a son propre
  `robots.txt`, lu avant sa première page. Un lien hors périmètre est écarté et **compté par hôte** (fin de récolte,
  `wisp recolte etat`, `--json`) avec la phrase à copier : `ajoutez --hote <nom>`. Mesures :
  `docs/essais/hotes-auto-2026-12-02.md`.
- **Un site qui n'est pas local exige une `autorisation`** dans la recette.
- **Arrêt au premier signe d'alerte** : statut de refus, défi, page hors motif, échecs en série. Aucun nouvel essai.
- **Un refus explicite d'accès arrête l'hôte** (`401`, `451`, `403` au motif `bannissement`) : aucune montée de cran,
  aucune identité neuve dans la passe, quelles que soient les règles de mémoire (`src/wisp/gardes.py`).
- **Périmètre** : `WISP_HOTES_AUTORISES` (liste d'hôtes séparés par des virgules) restreint les destinations
  joignables ; par défaut `*` (illimité), à durcir pour la production. En périmètre strict, un hôte est résolu ici
  avant sa première requête : un hôte que seul le proxy de sortie résout y est refusé (voir ci-dessous).
- **Le transport rapide passe par le proxy de l'environnement** (`moteur: http`, ses deux transports `nu` et
  `empreinte`, décision du 14/12) : `WISP_PROXY` (la variable de Wisp, la même que le Chrome du moteur) d'abord,
  sinon `HTTP_PROXY`/`http_proxy` pour http et `HTTPS_PROXY`/`https_proxy` pour https (les deux casses), sinon
  `ALL_PROXY`/`all_proxy` ; `NO_PROXY`/`no_proxy` dit ce qui reste direct (`*`, un nom et ses sous-domaines,
  `.exemple.fr`, `*.exemple.fr`, `hôte:port`, une IP). Un `socks5://…` n'est pas lu : l'avis le dit
  (`moteur.proxy.avis`, dans `resume.json`), jamais un proxy ignoré en silence. Le rapport garde la sortie,
  **masquée** (`moteur.proxy`, `http://***@hote:port`). Ne passent pas par là : `robots.txt` (son proxy est
  `robots: {proxy}` ou `--proxy-robots`, jamais `WISP_PROXY`), `wisp.api.lire_page_detail(..., proxy=…)` et le Chrome
  du moteur (`WISP_PROXY`). Détail et limites : `docs/recettes.md` (« Proxy de sortie »).
- **Position de la fenêtre** : `WISP_FENETRE_POSITION="x,y"` (entiers, négatifs permis, ex. `-1680,0` pour un écran
  à gauche) ajoute `--window-position=x,y`, en dernier, à chaque Chrome à fenêtre ; absent : rien ; invalide : erreur ;
  sans interface : ignoré.
- **Rien n'est cliqué sur un défi si `resoudre_defis` est `false`**, et Wisp n'a aucun solveur de CAPTCHA.

## Tests

```bash
uv run pytest -q                       # toute la suite (3 578 tests, environ 13 minutes sans le navigateur)
uv run pytest -q -m "not integration"  # sans les tests qui lancent un vrai navigateur
uv run ruff check src tests && uv run ruff format --check src tests
uv run pyright                         # les types de src/wisp (aucune erreur, environ 6 s)
```

`pyright` (extra `dev`) tient les types de `src/wisp` : le mode est `basic`, le périmètre `src/wisp` seulement, et
`tests/test_types.py` refuse toute erreur comme tout fichier du moteur laissé hors du périmètre. Ce que les modules
du parcours partagent (attributs et méthodes d'un module appelés par un autre) est déclaré une fois dans
`parcours/socle.py` ; une signature qui change d'un côté sans l'autre y est signalée. Guide : `docs/types.md`.

Les tests marqués `lent` construisent la roue (`uv build`) et l'installent hors du dépôt
(`tests/test_embarquement_paquet.py`, environ 5 s, rien du poste touché) : `-m "not integration and not lent"` les
écarte. Les tests de durée ne comparent plus à une latence **nominale** en secondes absolues : ils mesurent un
**aller simple** (une page lue seule sur le même faux site, médiane de 3 lectures, `tests/outils_duree.py`) et les
**mêmes pages deux fois au même instant** — avec `concurrence: 4`, puis une page à la fois (`concurrence: 1`,
recette construite dans le test) : la récolte à quatre de front doit coûter moins de 55 % de la série, et l'aller
simple doit valoir la page de la série à 2 près (`tests/test_lecture_avance.py`, qui prouve aussi que cette borne
rougit sous un moteur qui relit une page à la fois ; `tests/test_plafond_hote.py` compare de même la passe au
plafond retenu à sa récolte en série). Une borne en secondes absolues tombait sous charge sans aucun changement de
code (`time.sleep(0.12)` dure 0,13 à 0,27 s sur ce poste, mesuré le 13/12) ; la borne mesurée suit le poste au lieu
de le supposer.

Le test de bout en bout de la commande (`tests/test_cli.py`) lit un faux site local, `tests/site_factice.py` (un serveur
sur 127.0.0.1, une liste paginée puis des fiches, contenu connu d'avance) : il compare l'export à ce contenu, décrit la
récolte, la coupe en pleine route (`SIGKILL`) puis la reprend jusqu'au bout. Aucun test ne visite un site tiers.

## Ce qui n'est pas vérifié

- Aucune récolte d'un site réel, aucune mesure contre un vrai système de protection : le détecteur de blocage est testé
  sur un corpus écrit à la main d'après les signatures documentées des fournisseurs.
- Le clic automatique sur un défi et la pause humaine sont testés avec de faux moteurs (et le détecteur de défis sur des
  pages écrites à la main), pas avec un vrai Chrome devant un vrai défi.
- La pause humaine sur un vrai Chrome n'est pas vérifiée : elle suppose que l'état de la page (`etat_page`) reflète la
  navigation qui suit la résolution du défi.
- La récolte partagée entre identités (`--identites`) et son renouvellement sont essayés de bout en bout contre le faux
  site local seulement (qui bannit un visiteur au bout de K pages) : avec un client HTTP qui joue le rôle du navigateur
  pour les cas chiffrés, et un seul test avec un vrai Chrome. Aucune vraie protection ; et toutes les identités sortent
  de la même machine, donc avec la même empreinte matérielle (écran, GPU, polices) : un site qui relie les visiteurs
  par cette empreinte les verrait comme un seul. Les poids du score d'usure sont des estimations, pas des mesures.
- `--seuil-usure` et `--renouveler` : une identité n'est retirée qu'entre deux visites (une visite de 40 pages peut
  dépasser le seuil avant d'être jugée).
- `wisp recette proposer` n'est essayé en réel que sur trois sites de démonstration (`books.toscrape.com`,
  `quotes.toscrape.com`, `scrapethissite.com`), avec un seul modèle (`qwen3.6-35b-a3b-mlx`) : 100 % de champs justes sur
  quotes et pays, 50 % (75 % en lecture souple) sur books, où la note en classe CSS est perdue et le stock lu en texte ;
  le résultat varie d'une exécution à l'autre. Le contrôle ne voit que l'échantillon ; le repli `--llm` de
  `sans_recette` n'est essayé que contre un faux serveur.
- La clé `attendre` d'un type de page est lue mais ne fait rien pour l'instant.
- Le JSON embarqué n'est lu que dans les `<script>` du HTML reçu : ni `JSON.parse('…')`, ni données réparties sur
  plusieurs affectations, ni bloc rempli par une requête ultérieure de la page. Essayé sur un seul site réel
  (`quotes.toscrape.com/js/`, forme `var`). La lecture d'une page est bornée : un budget de caractères commun à tous les
  découpages d'une même page (pas plus de lecture qu'il n'y a de page).
- Un type `reponse: json` se lit avec le moteur `http`, ou avec le navigateur (le corps brut de la réponse est lu,
  vérifié avec un vrai Chromium contre le faux site, pas sur un site réel ; seul un refus ou un défi fait monter `auto`). Essayé sur un seul site réel (`scrapethissite.com`, appel `GET` sans en-tête ni
  authentification) ; une API qui demande un jeton, un `POST` ou des en-têtes propres n'est pas couverte.
- Un départ par sitemap n'est essayé en réel que sur `web-scraping.dev` (un `urlset` de 37 adresses, toutes avec
  `lastmod`) : jamais sur un index réel, un fichier compressé réel, un sitemap qui dépasse les bornes ni un site qui
  protège ses sitemaps. Ces cas ne sont couverts que par le faux site local (une bombe gzip de 2 Go est servie et bornée).
  La borne mémoire se mesure sur la décompression ; un client HTTP qui décompresse seul un `Content-Encoding` trompeur
  est borné à la lecture (50 Mo lus au plus), pas à sa propre mémoire interne. Le moteur `navigateur` et `auto` ne lisent
  pas de sitemap.
- La mémoire des sites et ses règles (`--cerveau`) ne sont mesurées que sur le faux site local à règles cachées
  (`docs/essais/memoire-partie1-2026-12-02.md`) : aucun site réel. Aucun modèle appris ni encodeur neuronal n'existe.
- La découverte d'API ne relève que les appels `fetch` et XHR de la page (même hôte) : pas les WebSocket, pas les
  requêtes d'un autre hôte, pas une réponse de plus de 20 Mo. Un seul clic par profil.

## Provenance

Wisp réimplémente des **mécanismes** étudiés chez de grands projets open source, sans reprendre leur code ; les projets
sous licence AGPL ou GPL sont étudiés, jamais repris. Ce qui a été lu, ce qui a été réécrit et ce qui ne l'a pas été :
[`PROVENANCE.md`](PROVENANCE.md).
