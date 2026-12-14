"""La roue construite par `uv build` s'installe hors du dépôt, emporte les seuils livrés et les lit de là.

Ce test construit la vraie roue (et l'archive source), crée un vrai environnement **hors du dépôt** et y installe la
roue : il est marqué `lent` (quelques secondes, un dossier temporaire). Il ne lance aucun navigateur.

Ce qui est vérifié : `uv build` produit les deux fichiers ; la roue emporte `wisp/seuils/*.json` et aucun `.venv` ;
un Wisp installé hors du dépôt lit ses seuils dans son paquet avec `--no-deps` (`wisp.reglages`), puis avec ses
dépendances (le lecteur du plan et celui de la qualité) ; `WISP_RACINE` ne déplace pas ces seuils, mais les écritures.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tarfile
import tomllib
import zipfile
from pathlib import Path

import pytest

RACINE = Path(__file__).resolve().parent.parent
PYPROJECT = RACINE / "pyproject.toml"
DOCS = RACINE / "docs" / "essais"
UV = shutil.which("uv")


def _seuils_livres() -> set[str]:
    """Les seuils livrés dans le dépôt : `docs/essais/*.json`."""
    return {p.name for p in DOCS.glob("*.json")}


def _uv(*arguments: str, timeout: int = 300) -> subprocess.CompletedProcess[str]:
    """`uv` dans le dépôt, sans variable `WISP_*` héritée d'un autre test."""
    env = {cle: valeur for cle, valeur in os.environ.items() if not cle.startswith("WISP_")}
    return subprocess.run(
        [UV or "uv", *arguments], cwd=RACINE, env=env, capture_output=True, text=True, timeout=timeout
    )


@pytest.fixture(scope="module")
def dist(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    """La roue et l'archive source construites hors du dépôt (`uv build --out-dir`)."""
    if UV is None:
        pytest.skip("uv est absent : la roue ne peut pas être construite")
    dossier = tmp_path_factory.mktemp("dist")
    sortie = _uv("build", "--out-dir", str(dossier))
    assert sortie.returncode == 0, sortie.stderr
    roues = sorted(dossier.glob("wisp-*.whl"))
    archives = sorted(dossier.glob("wisp-*.tar.gz"))
    assert roues and archives, f"uv build doit produire la roue et l'archive : {list(dossier.iterdir())}"
    return {"roue": roues[0], "archive": archives[0], "dossier": dossier}


@pytest.fixture(scope="module")
def venv(dist: dict[str, Path], tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Un environnement **hors du dépôt**, la roue installée sans aucune dépendance (`--no-deps`)."""
    dossier = tmp_path_factory.mktemp("venv")
    assert _uv("venv", str(dossier), "--python", "3.12").returncode == 0
    python = dossier / "bin" / "python"
    assert python.is_file(), f"{python} est absent"
    installation = _uv("pip", "install", "--no-deps", "--python", str(python), str(dist["roue"]))
    assert installation.returncode == 0, installation.stderr
    return python


def _dans_la_roue(python: Path, variables: dict[str, str] | None = None) -> dict[str, object]:
    """Ce qu'un Wisp installé dit de ses dossiers, dit par son propre interpréteur (hors du dépôt)."""
    code = """
import json
from wisp import __version__, reglages

print(json.dumps({
    "version": __version__,
    "installe": reglages.est_installe(),
    "paquet": str(reglages.PAQUET),
    "racine": str(reglages.racine()),
    "outputs": str(reglages.outputs()),
    "seuils": str(reglages.seuils()),
    "fichiers": sorted(p.name for p in reglages.seuils().glob("*.json")),
}))
"""
    env = {cle: valeur for cle, valeur in os.environ.items() if not cle.startswith("WISP_")}
    env.pop("XDG_STATE_HOME", None)
    env.update(variables or {})
    sortie = subprocess.run([str(python), "-c", code], env=env, capture_output=True, text=True, timeout=120)
    assert sortie.returncode == 0, sortie.stderr
    resultat = json.loads(sortie.stdout)
    assert isinstance(resultat, dict)
    return resultat


def test_chaque_seuil_livre_de_la_roue_est_liste_dans_pyproject():
    """`force-include` n'accepte pas de motif : chaque `docs/essais/*.json` est listé, sous `wisp/seuils/<nom>`."""
    configuration = tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))
    forces = configuration["tool"]["hatch"]["build"]["targets"]["wheel"]["force-include"]
    assert set(forces) == {f"docs/essais/{nom}" for nom in _seuils_livres()}, "un seuil livré n'est pas listé"
    attendus = {f"wisp/seuils/{nom}" for nom in _seuils_livres()}
    assert set(forces.values()) == attendus, "un seuil ne va pas sous wisp/seuils"


@pytest.mark.lent
def test_uv_build_produit_la_roue_et_l_archive_sans_environnement(dist: dict[str, Path]):
    """`uv build` (sans `--wheel`) rend les deux fichiers : ni `.venv`, ni `outputs`, ni `tests` dedans."""
    with zipfile.ZipFile(dist["roue"]) as roue:
        roue_noms = [nom for nom in roue.namelist() if not nom.endswith("/")]
    assert not [nom for nom in roue_noms if ".venv" in nom], "la roue emporte un environnement"
    assert {Path(nom).name for nom in roue_noms if nom.startswith("wisp/seuils/")} == _seuils_livres()
    with tarfile.open(dist["archive"]) as archive:
        archive_noms = [nom for nom in archive.getnames() if not nom.endswith("/")]
    assert not [nom for nom in archive_noms if ".venv" in nom], "l'archive source emporte l'environnement"
    assert not [nom for nom in archive_noms if re.search(r"/(outputs|tests|notes|deploy|experiences)/", nom)]
    racine = archive_noms[0].split("/")[0]
    assert f"{racine}/src/wisp/cli/__init__.py" in archive_noms and f"{racine}/README.md" in archive_noms
    seuils = {Path(nom).name for nom in archive_noms if "/docs/essais/" in nom and nom.endswith(".json")}
    assert seuils == _seuils_livres(), "un seuil livré manque dans l'archive"


@pytest.mark.lent
def test_la_roue_installee_hors_du_depot_lit_ses_seuils_avec_ses_dependances(dist: dict[str, Path], venv: Path):
    """`wisp.reglages` et ses seuils se lisent sans aucune dépendance ; le plan et la qualité avec les dépendances."""
    dossiers = _dans_la_roue(venv)
    assert dossiers["installe"] is True
    assert dossiers["seuils"] == str(Path(str(dossiers["paquet"])) / "seuils"), "les seuils ne viennent pas de la roue"
    assert dossiers["fichiers"] == sorted(_seuils_livres()), "un seuil livré manque dans la roue"
    assert dossiers["seuils"] != str(Path(str(dossiers["racine"])) / "docs" / "essais")
    assert not (Path(str(dossiers["paquet"])) / "outputs").exists(), "un dossier outputs/ vit dans le paquet"
    installation = _uv("pip", "install", "--python", str(venv), str(dist["roue"]))
    assert installation.returncode == 0, installation.stderr
    code = """
import json
from wisp import plan, qualite, reglages

print(json.dumps({
    "plan": plan.charger_seuils()["completude"],
    "qualite": sorted(qualite.charger_seuils()),
    "seuils": str(reglages.seuils()),
}))
"""
    env = {cle: valeur for cle, valeur in os.environ.items() if not cle.startswith("WISP_")}
    sortie = subprocess.run([str(venv), "-c", code], env=env, capture_output=True, text=True, timeout=300)
    assert sortie.returncode == 0, sortie.stderr
    lu = json.loads(sortie.stdout)
    assert lu["plan"] == {"globale_min": 0.9, "obligatoire_min": 0.7, "obligatoire_rejet": 0.5}
    assert "doublons" in lu["qualite"]


@pytest.mark.lent
def test_un_paquet_embarque_ecrit_dans_la_racine_donnee_pas_dans_site_packages(venv: Path, tmp_path: Path):
    """`WISP_RACINE` (autre dossier) reçoit les écritures ; les seuils restent ceux de la roue."""
    projet = tmp_path / "projet"
    dossiers = _dans_la_roue(venv, {"WISP_RACINE": str(projet), "XDG_STATE_HOME": str(tmp_path / "etat")})
    assert Path(str(dossiers["racine"])) == projet.resolve()
    assert Path(str(dossiers["outputs"])) == projet.resolve() / "outputs"
    assert dossiers["seuils"] == str(Path(str(dossiers["paquet"])) / "seuils")
    assert not (projet / "outputs").exists(), "un dossier outputs/ est créé avant la première écriture"
    assert not (Path(str(dossiers["paquet"])) / "outputs").exists(), "un dossier outputs/ vit dans le paquet"
    etat = _dans_la_roue(venv, {"XDG_STATE_HOME": str(tmp_path / "etat")})
    assert Path(str(etat["racine"])) == (tmp_path / "etat" / "wisp").resolve()
    assert Path(str(etat["outputs"])) == (tmp_path / "etat" / "wisp" / "outputs").resolve()
