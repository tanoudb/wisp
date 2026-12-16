"""Le verrou des tests à budget (`budget_exclusif`) : un test ordinaire tient le verrou partagé, un test à budget
le verrou exclusif ; plusieurs ordinaires passent ensemble, un budget attend leur fin, deux budgets ne se rejoignent
jamais. Les ouvriers sont de vrais processus, comme les ouvriers de `pytest-xdist`."""

from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path

import budget_exclusif
import pytest

RACINE_TESTS = Path(__file__).parent


def _ouvrier(chemin: Path, *, exclusif: bool, tenue_s: float) -> subprocess.Popen[str]:
    """Un processus qui prend le verrou, l'annonce (« pris »), le tient `tenue_s` secondes, puis le relâche."""
    code = (
        "import sys, time\n"
        "from pathlib import Path\n"
        "import budget_exclusif\n"
        "d = budget_exclusif.ouvrir(Path(sys.argv[1]), exclusif=sys.argv[2] == '1')\n"
        "print('pris', flush=True)\n"
        "time.sleep(float(sys.argv[3]))\n"
        "budget_exclusif.fermer(d)\n"
    )
    return subprocess.Popen(
        [sys.executable, "-c", code, str(chemin), "1" if exclusif else "0", str(tenue_s)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        cwd=RACINE_TESTS,
    )


def test_le_chemin_du_verrou_est_le_meme_pour_une_racine_et_un_autre_pour_une_autre(tmp_path):
    a = budget_exclusif.chemin_du_verrou(tmp_path / "wisp")
    b = budget_exclusif.chemin_du_verrou(tmp_path / "wisp")
    autre = budget_exclusif.chemin_du_verrou(tmp_path / "wisp-autre")
    assert a == b and a != autre
    assert a.parent.name == budget_exclusif.NOM_DOSSIER


def test_deux_tests_ordinaires_partagent_le_verrou(tmp_path):
    chemin = budget_exclusif.chemin_du_verrou(tmp_path / "racine")
    worker = _ouvrier(chemin, exclusif=False, tenue_s=0.6)
    try:
        assert worker.stdout is not None and worker.stdout.readline().strip() == "pris"
        debut = time.monotonic()
        descripteur = budget_exclusif.ouvrir(chemin, exclusif=False)
        assert time.monotonic() - debut < 0.5  # partagé : il n'attend pas l'autre partagé
        budget_exclusif.fermer(descripteur)
    finally:
        worker.wait(timeout=10)


def test_un_budget_attend_la_fin_du_test_ordinaire(tmp_path):
    chemin = budget_exclusif.chemin_du_verrou(tmp_path / "racine")
    worker = _ouvrier(chemin, exclusif=False, tenue_s=0.6)
    try:
        assert worker.stdout is not None and worker.stdout.readline().strip() == "pris"
        debut = time.monotonic()
        descripteur = budget_exclusif.ouvrir(chemin, exclusif=True)
        assert time.monotonic() - debut >= 0.4  # il a attendu la fin du test ordinaire
        budget_exclusif.fermer(descripteur)
    finally:
        worker.wait(timeout=10)


def test_un_second_budget_attend_la_fin_du_premier(tmp_path):
    chemin = budget_exclusif.chemin_du_verrou(tmp_path / "racine")
    premier = _ouvrier(chemin, exclusif=True, tenue_s=0.6)
    second = _ouvrier(chemin, exclusif=True, tenue_s=0.0)
    try:
        assert premier.stdout is not None and premier.stdout.readline().strip() == "pris"
        with pytest.raises(subprocess.TimeoutExpired):
            second.wait(timeout=0.3)  # le second budget n'entre pas pendant le premier
        premier.wait(timeout=10)
        assert second.stdout is not None and second.stdout.readline().strip() == "pris"
        second.wait(timeout=10)
    finally:
        for p in (premier, second):
            if p.poll() is None:
                p.kill()
