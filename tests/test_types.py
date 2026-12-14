"""Les types de `src/wisp` : `uv run pyright` ne rend aucune erreur (mode et périmètre dans `pyproject.toml`).

`pyright` lit `[tool.pyright]` (mode `basic`, `src/wisp` seulement) et le venv du projet (`venvPath`). Une erreur
de type rougit ici : une fonction d'un module appelée par un autre avec les mauvais arguments, un attribut qui
n'existe pas (ce que les modules du parcours partagent est dit dans `parcours/socle.py`), un `None` déréférencé.

Le fichier de `src/wisp` qui sortirait du périmètre ferait mentir le compte des fichiers lus : le test le dit.
"""

from __future__ import annotations

import json
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

RACINE = Path(__file__).resolve().parents[1]


def _configuration() -> dict[str, object]:
    """La section `[tool.pyright]` de `pyproject.toml`."""
    with (RACINE / "pyproject.toml").open("rb") as fichier:
        return tomllib.load(fichier)["tool"]["pyright"]


def test_pyright_ne_rend_aucune_erreur() -> None:
    """`pyright` sur `src/wisp` : aucune erreur, et chaque fichier du moteur lu (aucun hors du périmètre)."""
    pyright = Path(sys.executable).with_name("pyright")  # l'outil du venv (extra `dev`)
    if not pyright.is_file():
        pytest.skip("pyright absent du venv (uv sync sans l'extra dev)")
    complet = subprocess.run(  # noqa: S603 — l'outil du venv, arguments d'une liste écrite à la main
        [str(pyright), "--outputjson"],
        cwd=RACINE,
        capture_output=True,
        text=True,
        timeout=600,
        check=False,
    )
    try:
        rapport = json.loads(complet.stdout)
    except ValueError:
        pytest.fail(f"pyright n'a pas rendu de rapport JSON : {complet.stdout[-2000:]}{complet.stderr[-2000:]}")
    erreurs = [
        f"{Path(d['file']).relative_to(RACINE)}:{d['range']['start']['line'] + 1} [{d['rule']}] "
        f"{d['message'].splitlines()[0]}"
        for d in rapport["generalDiagnostics"]
        if d["severity"] == "error"
    ]
    assert not erreurs, f"{len(erreurs)} erreur(s) de type :\n" + "\n".join(erreurs[:20])
    fichiers = sum(1 for _ in (RACINE / "src" / "wisp").rglob("*.py"))
    assert rapport["summary"]["filesAnalyzed"] == fichiers, (
        f"pyright a lu {rapport['summary']['filesAnalyzed']} fichiers de src/wisp sur {fichiers} : "
        "un fichier est hors du périmètre de [tool.pyright]"
    )


def test_la_configuration_des_types_reste_celle_du_contrat() -> None:
    """Le périmètre (`src/wisp`) et le mode (`basic`) sont ceux du contrat : les baisser ou les élargir se voit ici."""
    configuration = _configuration()
    assert configuration["include"] == ["src/wisp"], "pyright doit lire src/wisp (et rien d'autre)"
    assert configuration["typeCheckingMode"] == "basic", "le mode tenu est basic (voir docs/types.md)"
