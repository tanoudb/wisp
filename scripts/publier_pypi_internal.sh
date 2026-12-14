#!/usr/bin/env bash
# Publie la roue Wisp sur le registre privé `pypi.internal` et vérifie l'installation depuis là, comme le dit la
# section « Le registre privé `pypi.internal` » de docs/serveur.md : la roue construite par `uv build` est publiée sur
# `http://pypi.internal/`, la page d'index la liste, et un Wisp installé **hors du dépôt** (aucun `src/wisp`, aucun
# `docs/essais` sous la main) se lit et emporte ses seuils.
#
#   bash scripts/publier_pypi_internal.sh            # construit, publie, puis vérifie
#   bash scripts/publier_pypi_internal.sh --verifier # vérifie seulement (roue déjà publiée)
#   bash scripts/publier_pypi_internal.sh --garder   # garde le dossier temporaire pour l'examiner
#
# L'essai d'installation se fait dans un dossier temporaire (`uv run --no-project`) : la roue doit se suffire. Seules
# visites réseau : le registre `pypi.internal` (sa page et ses paquets, il relaie PyPI) et, s'il est absent, le Chromium
# de Patchright. Le mot de passe du registre est celui du homelab (`local`) ; `WISP_PYPI_UTILISATEUR` et
# `WISP_PYPI_MOT_DE_PASSE` le remplacent.
#
# Les lignes `#DOCS: …` sont les commandes de la section « Le registre privé `pypi.internal` » de docs/serveur.md, mot
# pour mot : un test (tests/test_pypi_internal.py) garde les deux d'accord. La ligne qui suit est la commande
# réellement lancée ici.
set -uo pipefail

DEPOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
INDEX="${WISP_PYPI_INDEX:-http://pypi.internal/simple/}"
PUBLICATION="${WISP_PYPI_PUBLICATION:-http://pypi.internal/}"
INDEX="${INDEX%/}"
UTILISATEUR="${WISP_PYPI_UTILISATEUR:-ethan}"
MOT_DE_PASSE="${WISP_PYPI_MOT_DE_PASSE:-local}"
PUBLIER=1
GARDER=0
for argument in "$@"; do
  case "$argument" in
    --verifier) PUBLIER=0 ;;
    --garder) GARDER=1 ;;
    *) echo "argument inconnu : $argument (voir l'en-tête)" >&2; exit 2 ;;
  esac
done

NUMERO=0
etape() { NUMERO=$((NUMERO + 1)); echo; echo "== Étape $NUMERO : $*"; }
echec() { echo "ÉCHEC à l'étape $NUMERO : $*" >&2; [ -n "${TMP:-}" ] && [ "$GARDER" -eq 0 ] && rm -rf "$TMP"; exit 1; }
nettoyer() {
  if [ "$GARDER" -eq 0 ] && [ -n "${TMP:-}" ] && [ -d "$TMP" ]; then
    rm -rf "$TMP"
  elif [ -n "${TMP:-}" ]; then
    echo "Dossier temporaire gardé pour l'examen : $TMP" >&2
  fi
}
trap nettoyer EXIT

etape "prérequis : uv, curl"
command -v uv > /dev/null 2>&1 || echec "uv est absent (voir https://docs.astral.sh/uv/)"
command -v curl > /dev/null 2>&1 || echec "curl est absent"
echo "uv : $(uv --version)"

etape "version SemVer de pyproject.toml"
VERSION="$(sed -n 's/^version = "\(.*\)"$/\1/p' "$DEPOT/pyproject.toml" | head -n 1)"
[ -n "$VERSION" ] || echec "aucune version dans $DEPOT/pyproject.toml"
case "$VERSION" in
  [0-9]*.[0-9]*.[0-9]*) ;;
  *) echec "la version « $VERSION » n'est pas SemVer (attendu : X.Y.Z)" ;;
esac
ROUE="dist/wisp-$VERSION-py3-none-any.whl"
ATTENDUS="$(ls "$DEPOT"/docs/essais/*.json | wc -l | tr -d ' ')"
echo "version : $VERSION (seuils livrés dans le dépôt : $ATTENDUS)"

if [ "$PUBLIER" -eq 1 ]; then
  etape "construction de la roue et de l'archive"
  cd "$DEPOT" || echec "le dépôt est introuvable"
  #DOCS: uv build
  uv build || echec "uv build a échoué"
  [ -f "$ROUE" ] || echec "$ROUE est absent après uv build"

  etape "publication de la roue sur $PUBLICATION"
  #DOCS: uv publish --publish-url http://pypi.internal/ --username ethan --password local dist/wisp-*.whl
  uv publish --publish-url "$PUBLICATION" --username "$UTILISATEUR" --password "$MOT_DE_PASSE" "$ROUE" \
    || echec "uv publish a échoué (déjà publiée ? alors --verifier)"
fi

etape "la page d'index liste la roue"
#DOCS: curl -fsS http://pypi.internal/simple/wisp/
PAGE=""
for essai in $(seq 1 10); do
  PAGE="$(curl -fsS "$INDEX/wisp/")" && break
  # Un registre peut servir sa page une seconde après la publication.
  sleep 1
done
[ -n "$PAGE" ] || echec "le registre ne liste rien sur $INDEX/wisp/ après 10 essais"
echo "$PAGE" | grep -q "wisp-$VERSION-py3-none-any.whl" \
  || echec "la page ne liste pas wisp-$VERSION-py3-none-any.whl"
echo "publiée : wisp-$VERSION-py3-none-any.whl"

etape "installation hors du dépôt, seuils embarqués lus de là"
TMP="$(mktemp -d "${TMPDIR:-/tmp}/wisp-pypi.XXXXXX")" || echec "dossier temporaire impossible à créer"
echo "dossier temporaire : $TMP"
cd "$TMP" || echec "le dossier temporaire est introuvable"
#DOCS: UV_NO_CACHE=1 uv run --no-project --index http://pypi.internal/simple/ --with wisp python -c "import wisp, wisp.api; print(wisp.__version__)"
SORTIE="$(UV_NO_CACHE=1 uv run --no-project --index "$INDEX" --with wisp python -c '
import wisp
import wisp.api
from wisp import reglages

print(
    "WISP",
    wisp.__version__,
    wisp.api.__name__,
    len(list(reglages.seuils().glob("*.json"))),
    reglages.seuils(),
    reglages.racine(),
    reglages.est_installe(),
    sep="|",
)
' 2>&1)" || echec "l'installation depuis $INDEX a échoué : $SORTIE"
RESUME="$(echo "$SORTIE" | grep '^WISP|' | head -n 1)"
[ -n "$RESUME" ] || echec "l'installation depuis $INDEX n'a rien dit : $SORTIE"
echo "installé : $RESUME"
LUE="$(echo "$RESUME" | cut -d '|' -f 2)"
NOMBRE="$(echo "$RESUME" | cut -d '|' -f 4)"
SEUILS_LUS="$(echo "$RESUME" | cut -d '|' -f 5)"
RACINE_LUE="$(echo "$RESUME" | cut -d '|' -f 6)"
INSTALLE="$(echo "$RESUME" | cut -d '|' -f 7)"
[ "$LUE" = "$VERSION" ] || echec "la roue installée dit $LUE, pas $VERSION"
[ "$NOMBRE" = "$ATTENDUS" ] || echec "la roue installée emporte $NOMBRE seuils, pas $ATTENDUS"
[ "$INSTALLE" = "True" ] || echec "le Wisp installé ne se dit pas installé (paquet) : $RESUME"
echo "$SEUILS_LUS" | grep -q "site-packages" \
  || echec "les seuils ne se lisent pas dans le paquet : $SEUILS_LUS"
case "$RACINE_LUE" in
  "$DEPOT"*) echec "le Wisp installé lit le dossier du dépôt ($RACINE_LUE), pas son état" ;;
esac

etape "commande wisp --version"
#DOCS: UV_NO_CACHE=1 uv run --no-project --index http://pypi.internal/simple/ --with wisp wisp --version
SORTIE_VERSION="$(UV_NO_CACHE=1 uv run --no-project --index "$INDEX" --with wisp wisp --version 2>&1)" \
  || echec "wisp --version a échoué : $SORTIE_VERSION"
# Sans cache, uv télécharge et dit ses progrès sur la sortie d'erreur : la réponse est la ligne `wisp …`.
VERSION_LUE="$(printf '%s\n' "$SORTIE_VERSION" | grep -E '^wisp ' | tail -n 1)"
echo "wisp --version : $VERSION_LUE"
[ "$VERSION_LUE" = "wisp $VERSION" ] || echec "wisp --version dit « $VERSION_LUE », pas « wisp $VERSION »"

echo
echo "Tout passe : wisp $VERSION publié sur $PUBLICATION et installé depuis $INDEX hors du dépôt."
exit 0
