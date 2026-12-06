#!/usr/bin/env bash
# Vérifie que Wisp s'installe depuis zéro, comme le dit la section « Installation » du README.
#
#   bash scripts/verifier_installation.sh            # code 0 seulement si tout passe
#   bash scripts/verifier_installation.sh --garder   # garde le dossier temporaire (clone, outils, sortie) pour l'examiner
#
# Tout se passe dans un dossier temporaire : un clone local du dépôt, des outils uv (UV_TOOL_DIR, UV_TOOL_BIN_DIR) qui
# n'ont rien à voir avec ceux du poste, et la sortie de l'extraction. Seule visite réseau : le site d'entraînement
# books.toscrape.com (une page), et le téléchargement des paquets et du Chromium de Patchright.
#
# Les lignes `#README: …` sont les commandes de la section « Installation » du README, mot pour mot : un test
# (tests/test_installation.py) garde les deux d'accord. La ligne qui suit est la commande réellement lancée ici.
set -uo pipefail

DEPOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
GARDER=0
[ "${1:-}" = "--garder" ] && GARDER=1

AUTORISATION="Vérification d'installation de Wisp : site d'entraînement books.toscrape.com, une page"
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

etape "prérequis : uv et git"
command -v uv > /dev/null 2>&1 || echec "uv est absent (voir https://docs.astral.sh/uv/)"
command -v git > /dev/null 2>&1 || echec "git est absent"
echo "uv : $(uv --version)"

TMP="$(mktemp -d "${TMPDIR:-/tmp}/wisp-installation.XXXXXX")" || echec "dossier temporaire impossible à créer"
# Jamais les outils du poste : ni ses installations, ni son dossier de programmes.
export UV_TOOL_DIR="$TMP/outils"
export UV_TOOL_BIN_DIR="$TMP/bin"
export PATH="$UV_TOOL_BIN_DIR:$PATH"
echo "dossier temporaire : $TMP"

etape "clone local du dépôt"
#README: git clone <adresse du dépôt> wisp && cd wisp
git clone "$DEPOT" "$TMP/wisp" || echec "git clone du dépôt ($DEPOT) a échoué"
cd "$TMP/wisp" || echec "le clone est introuvable"

etape "installation de la commande wisp"
#README: uv tool install --editable .
uv tool install --editable . || echec "uv tool install a échoué"
command -v wisp > /dev/null 2>&1 || echec "la commande wisp n'est pas dans $UV_TOOL_BIN_DIR après l'installation"

etape "le Chromium de Patchright"
#README: uv tool run --from . patchright install chromium
uv tool run --from . patchright install chromium || echec "l'installation du Chromium de Patchright a échoué"

etape "wisp --version"
#README: wisp --version
VERSION="$(wisp --version)" || echec "wisp --version a échoué"
echo "$VERSION"
echo "$VERSION" | grep -Eq '^wisp [0-9]+\.[0-9]+' || echec "wisp --version ne donne pas « wisp <numéro> » : $VERSION"

etape "wisp --help"
#README: wisp --help
AIDE="$(wisp --help)" || echec "wisp --help a échoué"
echo "$AIDE" | grep -q "recolte" || echec "wisp --help ne parle pas de la commande « recolte »"
echo "wisp --help : $(echo "$AIDE" | wc -l | tr -d ' ') lignes"

etape "premier essai : une extraction réelle sur books.toscrape.com"
SORTIE="$TMP/sortie"
#README: wisp "titre et prix de chaque livre" https://books.toscrape.com/ --oui --autorisation "<en vertu de quoi vous lisez ce site>" --pages-max 1
wisp "titre et prix de chaque livre" https://books.toscrape.com/ --oui --autorisation "$AUTORISATION" --pages-max 1 --sortie "$SORTIE"
CODE=$?
[ "$CODE" -eq 0 ] || echec "l'extraction rend le code $CODE (0 attendu)"
FICHIER="$(find "$SORTIE" -path '*/passe-*' -name '*.jsonl' ! -name 'nouveautes*' | head -n 1)"
[ -n "$FICHIER" ] || echec "aucun fichier .jsonl de résultat sous $SORTIE"
LIGNES="$(grep -c . "$FICHIER")"
echo "résultat : $FICHIER, $LIGNES ligne(s)"
[ "$LIGNES" -ge "$LIGNES_MINI" ] || echec "$LIGNES ligne(s) lue(s), $LIGNES_MINI au moins attendues"

echo
echo "Installation vérifiée : $NUMERO étapes passées, $LIGNES livres lus."
exit 0
