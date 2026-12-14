"""Le Chromium de Patchright sur le SSD : `PLAYWRIGHT_BROWSERS_PATH` posé par `tests/conftest.py`.

Le volume se nomme « /Volumes/ssd 1 to » — **avec une espace finale** : ces tests gardent la découverte par motif
(un dossier temporaire nommé « ssd 1 to » dit la même chose sans toucher au vrai SSD), et un test lance une passe
neuve (sous-processus, `conftest` importé une fois) pour vérifier la variable que la suite a vraiment.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from outils_navigateurs import (
    SOUS_DOSSIER,
    VARIABLE,
    cache_navigateurs_ssd,
    poser_cache_navigateurs,
)

RACINE = Path(__file__).resolve().parent.parent


def _volume(racine: Path, nom: str = "ssd 1 to") -> Path:
    """Un faux volume `ssd*` dans `racine` : le dossier des navigateurs de l'écosystème, s'il est demandé."""
    volume = racine / nom
    volume.mkdir()
    return volume


def test_le_cache_du_ssd_est_trouve_malgre_l_espace_finale_du_volume(tmp_path):
    # L'espace finale du nom du volume ne se perd pas : la découverte passe par un motif, jamais par une chaîne écrite.
    volume = _volume(tmp_path)
    (volume / SOUS_DOSSIER).mkdir(parents=True)
    assert cache_navigateurs_ssd(tmp_path) == volume / SOUS_DOSSIER


def test_un_volume_sans_le_dossier_ne_compte_pas(tmp_path):
    _volume(tmp_path, "ssd 2")
    assert cache_navigateurs_ssd(tmp_path) is None
    assert poser_cache_navigateurs({}, tmp_path) is None


def test_la_variable_n_est_posee_que_si_le_dossier_existe(tmp_path):
    volume = _volume(tmp_path)
    (volume / SOUS_DOSSIER).mkdir(parents=True)
    environ: dict[str, str] = {}
    assert poser_cache_navigateurs(environ, tmp_path) == volume / SOUS_DOSSIER
    assert environ[VARIABLE] == str(volume / SOUS_DOSSIER)


def test_une_variable_deja_posee_n_est_pas_ecrasee(tmp_path):
    # Un appelant qui choisit son cache (image Docker, autre poste) garde le sien.
    volume = _volume(tmp_path)
    (volume / SOUS_DOSSIER).mkdir(parents=True)
    environ = {VARIABLE: "/opt/navigateurs"}
    poser_cache_navigateurs(environ, tmp_path)
    assert environ[VARIABLE] == "/opt/navigateurs"


def test_chaque_volume_ssd_est_regarde_dans_l_ordre(tmp_path):
    # Deux volumes : le premier dans l'ordre des noms gagne, et le dossier du second ne sert que s'il manque au premier.
    sans_cache = _volume(tmp_path, "ssd 1")
    avec_cache = _volume(tmp_path, "ssd 2")
    (avec_cache / SOUS_DOSSIER).mkdir(parents=True)
    assert sans_cache.is_dir()
    assert cache_navigateurs_ssd(tmp_path) == avec_cache / SOUS_DOSSIER


@pytest.mark.skipif(cache_navigateurs_ssd() is None, reason="pas de cache de navigateurs sur le SSD de ce poste")
def test_le_conftest_pose_le_chemin_du_ssd_dans_une_passe_neuve():
    # La suite elle-même : `conftest` importé une fois, sans variable héritée, doit poser le cache du SSD.
    code = (
        "import sys; sys.path.insert(0, 'tests'); import conftest, os; "
        f"print(os.environ.get({VARIABLE!r}))"
    )
    environ = {k: v for k, v in os.environ.items() if k != VARIABLE}
    sortie = subprocess.run(
        [sys.executable, "-c", code], cwd=RACINE, env=environ, capture_output=True, text=True, timeout=60
    )
    assert sortie.returncode == 0, sortie.stderr
    assert sortie.stdout.strip() == str(cache_navigateurs_ssd())
