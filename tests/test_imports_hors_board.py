"""L'import de Wisp ne dépend pas des modules de la session hors board (non suivis par git, 19/12/2026).

`moteur.py` (commit `8116917`) importe `defis.datadome` et `defis.hcaptcha`, `mission.py` importe
`catalogue` : ces modules ne sont pas dans git (fichiers `??` du dossier principal de Wisp). Sans eux,
`import wisp.cli` levait `ImportError` (27 modules sur 191, 119 erreurs de collecte de la suite) et Wisp
ne démarrait plus dans une copie propre. Les imports sont facultatifs : Wisp s'importe, les défis
DataDome / hCaptcha ne sont pas reconnus (rien n'est deviné), la mission dit sa forme sans l'état du
catalogue. Quand les modules existent (faux modules dans un sous-processus), rien ne change : le module
est appelé et le catalogue est lu.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[1] / "src"

DEBUT = r"""
import json, sys, types
from types import ModuleType, SimpleNamespace

sys.path.insert(0, sys.argv[1])
mode = sys.argv[2]
out = {}

if mode == "sans":
    for nom in ("wisp.defis.datadome", "wisp.defis.hcaptcha", "wisp.catalogue"):
        sys.modules[nom] = None
else:
    import wisp, wisp.defis
    faux_dd = ModuleType("wisp.defis.datadome")
    appels = []
    def est_page_defi(page, _appels=appels):
        _appels.append(1)
        return len(_appels) == 1
    faux_dd.est_page_defi = est_page_defi
    faux_dd.resoudre = lambda page, souris: True
    faux_hc = ModuleType("wisp.defis.hcaptcha")
    faux_hc.est_page_defi = lambda page: False
    faux_hc.resoudre = lambda page, souris: False
    faux_cat = ModuleType("wisp.catalogue")
    class _Cle:
        forme = "api-json"
    class _Entree:
        cle = _Cle()
        sites = ["a.localhost", "b.localhost"]
    class Catalogue:
        def lister(self):
            return [_Entree()]
    faux_cat.Catalogue = Catalogue
    for nom, mod in (("wisp.defis.datadome", faux_dd), ("wisp.defis.hcaptcha", faux_hc),
                     ("wisp.catalogue", faux_cat)):
        sys.modules[nom] = mod
    wisp.defis.datadome = faux_dd
    wisp.defis.hcaptcha = faux_hc
    wisp.catalogue = faux_cat

import wisp.cli
import wisp.mission as mission
import wisp.moteur as moteur

out["cli"] = "ok"
out["datadome"] = moteur.defi_datadome is None
out["hcaptcha"] = moteur.defi_hcaptcha is None

objet = SimpleNamespace(
    _onglet=SimpleNamespace(url="https://exemple.local/", evaluate=lambda s: ""),
    _page=SimpleNamespace(),
    _souris=None,
    mesures=SimpleNamespace(details={"defis_resolus": []}),
    _patienter_sur_defi=lambda: None,
)
objet._resoudre_defis = lambda: moteur.DriverWisp._resoudre_defis(objet)
moteur.DriverWisp._resoudre_defis(objet)
out["resolus"] = objet.mesures.details["defis_resolus"]

m = mission.Mission(
    nom="essai",
    objectif="titre et lien",
    adresse="https://exemple.local/",
    autorisation="essai.json",
    champs=(),
    collection="",
)
out["mission"] = mission.resume(m)
print(json.dumps(out, ensure_ascii=False))
"""


def _lancer(mode: str, tmp_path: Path, journal: dict | None = None) -> dict:
    """Lance un scénario dans un interpréteur neuf : aucun état partagé avec la suite."""
    if journal is not None:
        dossier = tmp_path / "missions" / "essai" / "recolte"
        dossier.mkdir(parents=True, exist_ok=True)
        (dossier / "essai.json").write_text(json.dumps(journal), encoding="utf-8")
    env = {**os.environ, "WISP_MISSIONS": str(tmp_path / "missions")}
    r = subprocess.run(
        [sys.executable, "-c", DEBUT, str(SRC), mode],
        capture_output=True,
        text=True,
        timeout=120,
        env=env,
    )
    assert r.returncode == 0, r.stderr[-800:]
    return json.loads(r.stdout.strip().splitlines()[-1])


@pytest.mark.parametrize("mode", ["sans", "avec"])
def test_wisp_s_importe_et_la_mission_s_affiche(mode: str, tmp_path: Path) -> None:
    """Sans les modules hors board comme avec eux, `wisp.cli` s'importe et la mission s'affiche."""
    obtenu = _lancer(mode, tmp_path)
    assert obtenu["cli"] == "ok"
    assert obtenu["datadome"] is (mode == "sans")
    assert obtenu["hcaptcha"] is (mode == "sans")
    assert "Mission     essai" in obtenu["mission"]
    if mode == "sans":
        assert "Forme" not in obtenu["mission"]  # sans journal ni catalogue, aucune forme n'est dite


def test_sans_datadome_ni_hcaptcha_les_defis_ne_levent_pas(tmp_path: Path) -> None:
    """`_resoudre_defis` ne lève rien quand `defi_datadome` / `defi_hcaptcha` sont nuls."""
    obtenu = _lancer("sans", tmp_path)
    assert obtenu["resolus"] == []


def test_la_forme_du_journal_reste_dite_sans_catalogue(tmp_path: Path) -> None:
    """Sans catalogue, la forme lue au journal reste dite ; l'état du catalogue n'est pas deviné."""
    obtenu = _lancer("sans", tmp_path, {"forme": {"cle": "api-json", "lecture": "auto"}})
    assert "Forme      api-json (auto)" in obtenu["mission"]
    assert "catalogue" not in obtenu["mission"].lower()


def test_la_forme_du_journal_ne_dit_pas_aucune_methode_sans_catalogue(tmp_path: Path) -> None:
    """Sans catalogue, une forme lue ne dit jamais « aucune méthode au catalogue » (pas deviné)."""
    obtenu = _lancer("sans", tmp_path, {"forme": {"cle": "api-json", "lecture": "auto"}})
    assert "aucune méthode au catalogue" not in obtenu["mission"]


def test_avec_les_modules_presents_rien_ne_change(tmp_path: Path) -> None:
    """Avec les modules présents, DataDome est résolu et le catalogue est lu (la voie normale)."""
    obtenu = _lancer("avec", tmp_path, {"forme": {"cle": "api-json", "lecture": "auto"}})
    assert obtenu["resolus"] == ["datadome"]
    assert "Forme      api-json (auto) — 1 méthode(s) au catalogue pour 2 site(s)" in obtenu["mission"]
