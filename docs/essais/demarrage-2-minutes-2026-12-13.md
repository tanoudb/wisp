# Démarrer en 2 minutes : le paquet du registre privé, sans clone (13/12/2026)

Ce que la section « Démarrer en 2 minutes » du README promet, mesuré sur ce poste (Mac Apple Silicon, `uv` 0.13.1) ;
`bash scripts/verifier_demarrage.sh` refait ces commandes dans un dossier temporaire (sur le SSD) et ne rend 0 que si
tout passe. Le registre privé (`http://pypi.internal/simple/`) sert `wisp-0.1.0-py3-none-any.whl` ; les dépendances
viennent de PyPI.

## Mesure

- `uv init mon-projet` puis `uv add wisp --index http://pypi.internal/simple/` : **1,4 s** avec le cache d'uv chaud
  (26 paquets résolus, `wisp 0.1.0` et ses dépendances installées, `.venv` créé avec Python 3.14.7) ; **1 min 16 s** à
  cache froid, où la résolution des 26 paquets domine. Deux essais à cache froid ont dépassé 120 s puis échoué sur un
  délai réseau (`typing-extensions` et `frostwork` lus sur PyPI) : le premier `uv add` demande donc un lien correct vers
  PyPI, et peut dépasser deux minutes s'il est lent.
- `uv run python -c "import wisp; print(wisp.__version__)"` : `wisp : 0.1.0`.
- `lire_page_detail("https://books.toscrape.com/")` : **3,8 s**, statut 200, 51 004 octets.
- `lire_pages([books.toscrape.com, quotes.toscrape.com], workers=2)` : **5,5 s**, deux `Reponse` à 200 (un seul Chrome,
  deux onglets).
- `uv run wisp "<demande>" https://books.toscrape.com/ --pages-max 1` : **1,6 s** quand la mémoire des méthodes a la
  méthode (3 requêtes de vérification), **4,4 à 5,4 s** au plan complet (profil, essai, récolte ; 4 à 5 requêtes) ;
  20 livres, verdict ACCEPTÉ, code 0.
- `bash scripts/verifier_demarrage.sh` : **18,7 s** à **24,3 s** (mémoire des méthodes neuve, plan complet) ; 6 étapes,
  code 0.

Donc « 2 minutes » vaut avec le cache d'uv chaud (~25 s pour les trois exemples et la commande) ; à froid, c'est la
résolution et le téléchargement des dépendances qui prennent l'essentiel du temps.

## Ce que l'essai a montré

- **Aucun clone du dépôt** : la roue du registre porte le code et les seuils livrés (`wisp/seuils/`), et
  `uv add` résout bien `wisp 0.1.0` depuis `pypi.internal` (la roue est dans `uv.lock`, `registry =
  "http://pypi.internal/simple/"`).
- **Le moteur `navigateur` a lancé le Google Chrome du poste** (canal `chrome`, sans Chromium de Patchright installé) :
  les trois exemples ont lu leurs pages ; sans Chrome, la section dit la commande (`patchright install chromium`).
- **Où vont les fichiers** : la commande a écrit sous `--sortie` (état SQLite, recette, pages) ; la mémoire des méthodes
  a suivi `WISP_METHODES` (le dossier temporaire) au lieu de `~/.local/state/wisp/methodes` — un Wisp installé sans
  variable écrit dans l'état de l'utilisateur.
- **Un lot tient dans un seul Chrome** : deux adresses en 5,5 s, contre 2 × 3,8 s une par une.
