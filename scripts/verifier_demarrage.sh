#!/usr/bin/env bash
# Vérifie la section « Démarrer en 2 minutes » du README : le paquet publié sur le registre privé s'installe dans un
# projet, sans clone du dépôt, puis les trois exemples lisent chacun leur page (une page, un lot d'adresses, la commande).
#
#   bash scripts/verifier_demarrage.sh            # code 0 seulement si tout passe
#   bash scripts/verifier_demarrage.sh --garder   # garde le dossier temporaire (projet, sortie) pour l'examiner
#
# Tout se passe dans un dossier temporaire : le projet d'essai, son environnement et le cache d'uv n'ont rien à voir
# avec ceux du poste. Seules visites réseau : le registre privé (le paquet), PyPI (ses dépendances) et les sites
# d'entraînement books.toscrape.com et quotes.toscrape.com (une page chacun).
#
# Les lignes `#README: …` sont les commandes de la section « Démarrer en 2 minutes » du README, mot pour mot : un test
# (tests/test_installation.py) garde les deux d'accord. La ligne qui suit est la commande réellement lancée ici.
set -uo pipefail

GARDER=0
[ "${1:-}" = "--garder" ] && GARDER=1

REGISTRE="http://pypi.internal/simple/"
AUTORISATION="Vérification du démarrage en 2 minutes : sites d'entraînement books.toscrape.com et quotes.toscrape.com, une page chacun"
LIGNES_MINI=20 # une page de books.toscrape.com = 20 livres

NUMERO=0
etape() { NUMERO=$((NUMERO + 1)); echo; echo "== Étape $NUMERO : $*"; }
echec() { echo "ÉCHEC à l'étape $NUMERO : $*" >&2; echo "Dossier temporaire gardé pour l'examen : ${TMP:-aucun}" >&2; GARDER=1; exit 1; }

nettoyer() {
  if [ "$GARDER" -eq 0 ] && [ -n "${TMP:-}" ] && [ -d "$TMP" ]; then
    rm -rf "$TMP"
  fi
}
trap nettoyer EXIT

etape "prérequis : uv et le registre privé"
command -v uv > /dev/null 2>&1 || echec "uv est absent (voir https://docs.astral.sh/uv/)"
echo "uv : $(uv --version)"
curl -fsS --max-time 10 "${REGISTRE}wisp/" > /dev/null 2>&1 || echec "le registre ${REGISTRE} ne répond pas"

TMP="$(mktemp -d "${TMPDIR:-/tmp}/wisp-demarrage.XXXXXX")" || echec "dossier temporaire impossible à créer"
# Jamais les outils du poste : le projet et son environnement sont à part. Le cache d'uv est celui de la machine
# (ou WISP_CACHE_UV) : à froid, la résolution et le téléchargement des dépendances prennent le plus clair du temps.
export UV_CACHE_DIR="${WISP_CACHE_UV:-$(uv cache dir 2> /dev/null)}"
export TMPDIR="$TMP"
export WISP_METHODES="$TMP/methodes"  # la mémoire des méthodes reste ici, pas dans celle du poste
cd "$TMP" || echec "le dossier temporaire est introuvable"
echo "dossier temporaire : $TMP"
echo "cache d'uv : $UV_CACHE_DIR"

etape "un projet neuf, sans clone du dépôt"
#README: uv init mon-projet && cd mon-projet
uv init mon-projet -q || echec "uv init a échoué"
cd mon-projet || echec "le projet n'est pas créé"

etape "le paquet depuis le registre privé"
#README: uv add wisp --index http://pypi.internal/simple/
uv add wisp --index "$REGISTRE" || echec "uv add wisp a échoué"
grep -q "registry = \"$REGISTRE\"" uv.lock || echec "la résolution ne vient pas du registre privé (uv.lock)"
WHEEL="$(grep -o 'wisp-[0-9][^"#]*\.whl' uv.lock | head -n 1)"
[ -n "$WHEEL" ] || echec "aucune roue de Wisp dans uv.lock"
echo "roue résolue : $WHEEL"

etape "la version installée"
#README: uv run python -c "import wisp; print(wisp.__version__)"
VERSION="$(uv run python -c "import wisp; print(wisp.__version__)")" || echec "import wisp a échoué"
echo "wisp : $VERSION"
echo "$VERSION" | grep -Eq '^[0-9]+\.[0-9]+\.[0-9]+' || echec "wisp.__version__ ne donne pas un numéro : $VERSION"

etape "deux exemples de l'API : une page et un lot d'adresses"
uv run python - <<'PY' || echec "les exemples de l'API ont échoué"
from wisp.api import Reponse, lire_page_detail, lire_pages

page = lire_page_detail("https://books.toscrape.com/")
assert page.statut == 200, page.statut
assert len(page.html) > 1000, len(page.html)
print("une page :", page.statut, page.adresse_finale, len(page.html), "octets")

lot = lire_pages(["https://books.toscrape.com/", "https://quotes.toscrape.com/"], workers=2)
assert len(lot) == 2, len(lot)
for resultat in lot:
    assert isinstance(resultat, Reponse), resultat
    assert resultat.statut == 200, resultat.statut
print("le lot    :", ", ".join(f"{type(r).__name__} {r.statut}" for r in lot))
PY

etape "la commande entière : une page récoltée sur books.toscrape.com"
SORTIE="$TMP/sortie"
#README: uv run wisp "titre et prix de chaque livre" https://books.toscrape.com/ --oui --autorisation "<en vertu de quoi vous lisez ce site>" --pages-max 1
uv run wisp "titre et prix de chaque livre" https://books.toscrape.com/ --oui --autorisation "$AUTORISATION" --pages-max 1 --sortie "$SORTIE"
CODE=$?
[ "$CODE" -eq 0 ] || echec "la récolte rend le code $CODE (0 attendu)"
FICHIER="$(find "$SORTIE" -path '*/passe-*' -name '*.jsonl' ! -name 'nouveautes*' | head -n 1)"
[ -n "$FICHIER" ] || echec "aucun fichier .jsonl de résultat sous $SORTIE"
LIGNES="$(grep -c . "$FICHIER")"
echo "résultat : $FICHIER, $LIGNES ligne(s)"
[ "$LIGNES" -ge "$LIGNES_MINI" ] || echec "$LIGNES ligne(s) lue(s), $LIGNES_MINI au moins attendues"

echo
echo "Démarrage vérifié : $NUMERO étapes passées, wisp $VERSION, $LIGNES livres lus."
exit 0
