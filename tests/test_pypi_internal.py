"""Le registre privé `pypi.internal` : la procédure de publication et d'installation est tenue d'accord.

Ce que la carte demande : la roue `wisp` construite par `uv build` se publie sur le registre **privé** du homelab
(`http://pypi.internal/`), sa page d'index la liste, et un Wisp installé **hors du dépôt** la lit avec ses seuils
embarqués. Le script `scripts/publier_pypi_internal.sh` fait ces commandes ; la section « Le registre privé
`pypi.internal` » de `docs/serveur.md` les dit.

Ce qui est vérifié ici, sans réseau : le script existe et se lance avec `bash`, ses lignes `#DOCS: …` disent les
commandes de la section, dans l'ordre ; la version de `pyproject.toml` et celle de `wisp.__version__` sont la même
(version simple `X.Y.Z`, au moins `0.1.0`, celle que les projets demandent : `wisp>=0.1.0`) et le README la cite.

Ce qui touche le réseau : `test_la_page_du_registre_liste_la_roue`, marqué `lent` : il lit la page d'index du registre
(quelques secondes) et passe sans rien dire quand `pypi.internal` ne répond pas (hors du homelab).
"""

from __future__ import annotations

import re
import tomllib
import urllib.request
from pathlib import Path

import pytest

import wisp

RACINE = Path(__file__).resolve().parent.parent
SCRIPT = RACINE / "scripts" / "publier_pypi_internal.sh"
SERVEUR = RACINE / "docs" / "serveur.md"
README = RACINE / "README.md"
PYPROJECT = RACINE / "pyproject.toml"

SECTION = "\n## Le registre privé `pypi.internal`"
INDEX = "http://pypi.internal/simple/wisp/"


def _section(nom: str = SECTION) -> str:
    texte = SERVEUR.read_text(encoding="utf-8")
    debut = texte.index(nom)
    suite = texte.find("\n## ", debut + 1)
    return texte[debut:suite]


def _commandes_du_serveur() -> list[str]:
    """Les lignes du premier bloc `bash` de la section, sans commentaire de fin de ligne ni ligne vide."""
    bloc = re.search(r"```bash\n(.*?)```", _section(), re.S)
    assert bloc, "la section « Le registre privé » de docs/serveur.md n'a pas de bloc bash"
    lignes = []
    for ligne in bloc.group(1).splitlines():
        ligne = re.sub(r"\s+#\s.*$", "", ligne).strip()
        if ligne and not ligne.startswith("#"):
            lignes.append(ligne)
    return lignes


def _commandes_du_script() -> list[str]:
    return [m.group(1).strip() for m in re.finditer(r"^\s*#DOCS: (.+)$", SCRIPT.read_text(encoding="utf-8"), re.M)]


def _version_du_depot() -> str:
    return tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))["project"]["version"]


def test_le_script_existe_et_se_lance_avec_bash():
    # Lancé par `bash scripts/publier_pypi_internal.sh` : le bit exécutable n'est pas exigé.
    assert SCRIPT.is_file()
    assert SCRIPT.read_text(encoding="utf-8").startswith("#!/usr/bin/env bash\n")


def test_docs_et_script_disent_les_memes_commandes_dans_le_meme_ordre():
    assert _commandes_du_serveur() == _commandes_du_script()


def test_les_commandes_de_la_publication_y_sont():
    commandes = _commandes_du_serveur()
    assert "uv build" in commandes
    publication = next(c for c in commandes if c.startswith("uv publish "))
    assert "--publish-url http://pypi.internal/" in publication
    assert publication.endswith("dist/wisp-*.whl")
    assert any(c.startswith("curl -fsS http://pypi.internal/simple/wisp/") for c in commandes)
    assert any(
        c.startswith("UV_NO_CACHE=1 uv run --no-project --index http://pypi.internal/simple/ --with wisp")
        for c in commandes
    )
    assert any(c.endswith("wisp --version") for c in commandes)


def test_le_script_publie_la_roue_puis_l_installe_hors_du_depot():
    script = SCRIPT.read_text(encoding="utf-8")
    assert 'PUBLICATION="${WISP_PYPI_PUBLICATION:-http://pypi.internal/}"' in script
    assert 'INDEX="${WISP_PYPI_INDEX:-http://pypi.internal/simple/}"' in script
    assert 'uv publish --publish-url "$PUBLICATION"' in script
    assert 'uv run --no-project --index "$INDEX" --with wisp' in script
    # Une roue republiée sous le même numéro n'est vue qu'en désactivant le cache d'uv : deux commandes, chacune dite
    # deux fois (la ligne `#DOCS:` et la commande lancée).
    assert script.count("UV_NO_CACHE=1") == 4
    # Jamais le compte public de PyPI, jamais une publication depuis une autre adresse.
    assert "pypi.org" not in script
    assert "git push" not in script
    assert "sudo" not in script


def test_le_script_ne_rend_zero_qu_a_la_fin_et_dit_chaque_etape_ratee():
    script = SCRIPT.read_text(encoding="utf-8")
    assert "set -e" not in script.replace("set -euo", "").replace("set -eu", "")  # chaque étape a son message
    assert re.search(r"^echec\(\)", script, re.M)
    assert script.count("etape ") >= 5  # prérequis, version, construction, publication, page, installation, commande
    assert script.rstrip().endswith("exit 0")


def test_la_version_du_paquet_est_simple_et_les_projets_la_demandent():
    version = _version_du_depot()
    assert re.fullmatch(r"\d+\.\d+\.\d+", version), f"« {version} » n'est pas une version simple X.Y.Z"
    assert tuple(int(n) for n in version.split(".")) >= (0, 1, 0), (
        f"« {version} » passe derrière wisp>=0.1.0 (la dépendance des projets) et derrière le wisp 0.0.8b0 de PyPI"
    )
    assert wisp.__version__ == version, f"wisp.__version__ dit {wisp.__version__}, pyproject.toml dit {version}"
    assert f"wisp-{version}-py3-none-any.whl" in README.read_text(encoding="utf-8")
    assert f"# wisp {version}" in README.read_text(encoding="utf-8")


@pytest.mark.lent
def test_la_page_du_registre_liste_la_roue():
    try:
        with urllib.request.urlopen(INDEX, timeout=5) as reponse:
            page = reponse.read().decode("utf-8", "replace")
    except Exception as erreur:  # DNS du homelab absent, registre arrêté : rien à vérifier hors du homelab
        pytest.skip(f"le registre pypi.internal ne répond pas : {erreur}")
    version = _version_du_depot()
    assert f"wisp-{version}-py3-none-any.whl" in page, f"la page ne liste pas wisp-{version} : {page[:400]}"
