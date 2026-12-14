#!/usr/bin/env bash
# Vérifie que Wisp s'embarque depuis son paquet, comme le dit la section « Le paquet (roue et archive source) » du
# README : `uv build` produit la roue et l'archive source, la roue emporte les seuils livrés (`wisp/seuils/`), et un
# Wisp installé hors du dépôt se lit et écrit dans son dossier de travail, jamais dans son paquet.
#
#   bash scripts/verifier_embarquement.sh            # code 0 seulement si tout passe
#   bash scripts/verifier_embarquement.sh --garder   # garde le dossier temporaire (roue, environnement) pour l'examiner
#
# Tout se passe dans un dossier temporaire : la roue et l'archive y sont construites (`--out-dir`), l'environnement
# d'essai y est créé, `WISP_RACINE` et `XDG_STATE_HOME` pointent sur des dossiers du temporaire. Seules visites réseau :
# le téléchargement des paquets de la roue et celui de Python 3.12 par `uv` (le cache d'`uv` du poste est utilisé, jamais
# modifié à la main).
#
# Les lignes `#README: …` sont les commandes de la section « Le paquet (roue et archive source) » du README, mot pour
# mot : un test (tests/test_installation.py) garde les deux d'accord. La ligne qui suit est la commande réellement lancée
# ici.
set -uo pipefail

DEPOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
GARDER=0
[ "${1:-}" = "--garder" ] && GARDER=1

NUMERO=0
etape() { NUMERO=$((NUMERO + 1)); echo; echo "== Étape $NUMERO : $*"; }
echec() { echo "ÉCHEC à l'étape $NUMERO : $*" >&2; GARDER=1; exit 1; }

nettoyer() {
  if [ "$GARDER" -eq 0 ] && [ -n "${TMP:-}" ] && [ -d "$TMP" ]; then
    rm -rf "$TMP"
  elif [ -n "${TMP:-}" ]; then
    echo "Dossier temporaire gardé pour l'examen : $TMP" >&2
  fi
}
trap nettoyer EXIT

etape "prérequis : uv"
command -v uv > /dev/null 2>&1 || echec "uv est absent (voir https://docs.astral.sh/uv/)"
echo "uv : $(uv --version)"

TMP="$(mktemp -d "${TMPDIR:-/tmp}/wisp-embarquement.XXXXXX")" || echec "dossier temporaire impossible à créer"
DIST="$TMP/dist"
VENV="$TMP/venv"
PYTHON="$VENV/bin/python"
ROUE=""
ARCHIVE=""
echo "dossier temporaire : $TMP"
cd "$DEPOT" || echec "le dépôt ($DEPOT) est introuvable"

etape "la roue et l'archive source"
#README: uv build --out-dir /tmp/wisp-dist
uv build --out-dir "$DIST" || echec "uv build a échoué"
ROUE="$(find "$DIST" -maxdepth 1 -name 'wisp-*.whl' | head -n 1)"
ARCHIVE="$(find "$DIST" -maxdepth 1 -name 'wisp-*.tar.gz' | head -n 1)"
[ -n "$ROUE" ] || echec "aucune roue (.whl) dans $DIST"
[ -n "$ARCHIVE" ] || echec "aucune archive source (.tar.gz) dans $DIST : uv build doit produire les deux"
echo "roue : $(basename "$ROUE") ($(wc -c < "$ROUE" | tr -d ' ') octets)"
echo "archive : $(basename "$ARCHIVE") ($(wc -c < "$ARCHIVE" | tr -d ' ') octets)"

etape "l'environnement d'essai, hors du dépôt"
#README: uv venv /tmp/wisp-embarquement --python 3.12
uv venv "$VENV" --python 3.12 || echec "uv venv a échoué"
[ -x "$PYTHON" ] || echec "$PYTHON est absent après uv venv"
echo "python d'essai : $("$PYTHON" --version)"

etape "l'archive source : le code et les seuils, jamais un environnement"
"$PYTHON" - "$ARCHIVE" "$DEPOT" <<'PY' || echec "l'archive source ne contient pas ce qu'elle doit"
import re, sys, tarfile
from pathlib import Path

archive, depot = Path(sys.argv[1]), Path(sys.argv[2])
with tarfile.open(archive) as tar:
    noms = [n for n in tar.getnames() if not n.endswith("/")]
racine = noms[0].split("/")[0] + "/"
interdits = [n for n in noms if re.search(r"/(\.venv|outputs|tests|notes|deploy|experiences)/", n)]
assert not interdits, f"l'archive emporte {len(interdits)} fichier(s) interdit(s), dont {interdits[0]}"
for attendu in ("src/wisp/cli/__init__.py", "README.md", "pyproject.toml"):
    assert racine + attendu in noms, f"{attendu} est absent de l'archive source"
seuils = {Path(n).name for n in noms if n.startswith(racine + "docs/essais/") and n.endswith(".json")}
attendus = {p.name for p in (depot / "docs" / "essais").glob("*.json")}
assert seuils == attendus, f"seuils de l'archive {sorted(seuils)} ≠ seuils du dépôt {sorted(attendus)}"
print(f"archive : {len(noms)} fichier(s), {len(seuils)} seuil(s), aucun environnement")
PY

etape "la roue inspectée : les seuils livrés sous wisp/seuils, pas d'environnement"
"$PYTHON" - "$ROUE" "$DEPOT" <<'PY' || echec "la roue ne contient pas ce qu'elle doit"
import re, sys, zipfile
from pathlib import Path

roue, depot = Path(sys.argv[1]), Path(sys.argv[2])
noms = [n for n in zipfile.ZipFile(roue).namelist() if not n.endswith("/")]
interdits = [n for n in noms if re.search(r"/(\.venv|outputs|tests|notes|deploy|experiences)/", n)]
assert not interdits, f"la roue emporte {len(interdits)} fichier(s) interdit(s), dont {interdits[0]}"
seuils = {Path(n).name for n in noms if n.startswith("wisp/seuils/") and n.endswith(".json")}
attendus = {p.name for p in (depot / "docs" / "essais").glob("*.json")}
assert seuils == attendus, f"seuils de la roue {sorted(seuils)} ≠ seuils du dépôt {sorted(attendus)}"
print(f"roue : {len(noms)} fichier(s), seuils livrés : {', '.join(sorted(seuils))}")
PY

etape "la roue installée sans aucune dépendance : wisp.reglages et ses seuils"
uv pip install --no-deps --python "$PYTHON" "$ROUE" --quiet || echec "uv pip install --no-deps a échoué"
"$PYTHON" - "$DEPOT" <<'PY' || echec "un Wisp installé sans dépendance ne lit pas ses seuils"
import sys, sysconfig
from pathlib import Path

from wisp import reglages  # aucune dépendance n'est installée : le paquet se lit seul

paquet = (Path(sysconfig.get_paths()["purelib"]) / "wisp").resolve()
assert reglages.est_installe(), f"wisp n'est pas vu comme installé ({reglages.PAQUET})"
assert reglages.PAQUET == paquet, f"le paquet est {reglages.PAQUET}, site-packages dit {paquet}"
assert reglages.seuils() == paquet / "seuils", f"les seuils ne viennent pas de la roue : {reglages.seuils()}"
assert not (paquet / "outputs").exists(), "un dossier outputs/ existe dans le paquet"
assert not (paquet / "docs").exists(), "un dossier docs/ existe dans le paquet"
documents = (Path(sys.argv[1]) / "docs" / "essais").glob("*.json")
for nom in (p.name for p in documents):
    assert (reglages.seuils() / nom).is_file(), f"{nom} manque aux seuils de la roue"
print(f"paquet : {paquet}")
print(f"seuils de la roue : {reglages.seuils()}, {len(list(reglages.seuils().glob('*.json')))} fichier(s)")
PY

etape "la roue installée avec ses dépendances"
#README: uv pip install --python /tmp/wisp-embarquement/bin/python /tmp/wisp-dist/wisp-*.whl
uv pip install --python "$PYTHON" "$ROUE" --quiet || echec "uv pip install a échoué (dépendances)"
"$PYTHON" - <<'PY' || echec "un Wisp installé ne lit pas les seuils de sa roue avec ses dépendances"
from wisp import plan, qualite, reglages

plan_seuils = plan.charger_seuils()
assert plan_seuils["completude"]["globale_min"] == 0.9, f"seuils du plan lus : {plan_seuils['completude']}"
assert "doublons" in qualite.charger_seuils(), "les seuils de qualité ne se lisent pas"
assert reglages.seuils() == reglages.PAQUET / "seuils", f"seuils lus hors de la roue : {reglages.seuils()}"
print(f"seuils du plan : {plan_seuils['completude']}")
print(f"seuils de qualité : {len(qualite.charger_seuils())} sections")
PY

etape "wisp --version"
#README: /tmp/wisp-embarquement/bin/wisp --version
VERSION="$(WISP_RACINE="$TMP/projet" "$VENV/bin/wisp" --version)" || echec "wisp --version a échoué"
echo "$VERSION"
echo "$VERSION" | grep -Eq '^wisp [0-9]+\.[0-9]+' || echec "wisp --version ne donne pas « wisp <numéro> » : $VERSION"

etape "les dossiers : état de l'utilisateur, WISP_RACINE, WISP_SEUILS"
"$PYTHON" - "$TMP" <<'PY' || echec "un Wisp installé n'écrit pas dans le dossier donné"
import json, os, subprocess, sys
from pathlib import Path

tmp = Path(sys.argv[1]).resolve()
code = """
import json
from wisp import reglages

print(json.dumps({
    "racine": str(reglages.racine()),
    "outputs": str(reglages.outputs()),
    "seuils": str(reglages.seuils()),
    "installe": reglages.est_installe(),
}))
"""


def dossiers(**variables: str) -> dict[str, object]:
    """Les quatre dossiers d'un Wisp installé, sans variable du poste, avec celles qu'on pose."""
    env = {cle: valeur for cle, valeur in os.environ.items() if not cle.startswith("WISP_")}
    env.pop("XDG_STATE_HOME", None)
    env.update(variables)
    sortie = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True)
    assert sortie.returncode == 0, sortie.stderr
    return json.loads(sortie.stdout)


def texte(valeur: object) -> str:
    assert isinstance(valeur, str), valeur
    return valeur


seuils_roue = texte(dossiers()["seuils"])
paquet = Path(seuils_roue).parent  # les seuils de la roue vivent dans le paquet
assert dossiers()["installe"] is True, "le paquet n'est pas vu comme installé"
etat = dossiers(XDG_STATE_HOME=str(tmp / "etat"))
assert texte(etat["racine"]) == str(tmp / "etat" / "wisp"), f"sans variable, la racine est {etat['racine']}"
assert texte(etat["outputs"]) == str(tmp / "etat" / "wisp" / "outputs"), f"sans variable, les écritures vont dans {etat['outputs']}"
assert texte(etat["seuils"]) == seuils_roue, f"sans variable, les seuils sont {etat['seuils']}"
projet = dossiers(WISP_RACINE=str(tmp / "projet"))
assert texte(projet["racine"]) == str(tmp / "projet"), f"avec WISP_RACINE, la racine est {projet['racine']}"
assert texte(projet["outputs"]) == str(tmp / "projet" / "outputs"), f"avec WISP_RACINE, les écritures vont dans {projet['outputs']}"
assert texte(projet["seuils"]) == seuils_roue, f"avec WISP_RACINE, les seuils sont {projet['seuils']}"
donne = dossiers(WISP_SEUILS=str(tmp / "seuils"))
assert texte(donne["seuils"]) == str(tmp / "seuils"), f"avec WISP_SEUILS, les seuils sont {donne['seuils']}"
assert not (tmp / "projet" / "outputs").exists(), "un dossier outputs/ a été créé avant la première écriture"
assert not (paquet / "outputs").exists(), "un dossier outputs/ a été créé dans le paquet"
print(f"sans variable : {etat['racine']} (état de l'utilisateur)")
print(f"avec WISP_RACINE : {projet['outputs']}")
print(f"seuils : ceux de la roue ({seuils_roue}), ou WISP_SEUILS")
PY

echo
echo "Embarquement vérifié : $NUMERO étapes passées, seuils livrés lus depuis la roue."
exit 0
