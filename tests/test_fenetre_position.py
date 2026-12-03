"""`WISP_FENETRE_POSITION` : où s'ouvre la fenêtre de Chrome (écran secondaire). Faux Playwright, sans navigateur."""

from __future__ import annotations

import types

import pytest

from wisp import moteur, reglages
from wisp.moteur import DriverWisp

OPTIONS_NATIVES = {"headless": False, "channel": "chrome", "identite_native": True}


@pytest.fixture(autouse=True)
def _environnement(tmp_path, monkeypatch):
    monkeypatch.setenv("WISP_IDENTITES", str(tmp_path / "identites"))
    monkeypatch.delenv("WISP_PROXY", raising=False)
    monkeypatch.delenv("WISP_FENETRE_POSITION", raising=False)
    monkeypatch.setattr(moteur, "_HOTE_OS", "macos")
    monkeypatch.setattr(moteur, "sans_carte_graphique", lambda *_: False)


class _FauxChromium:
    def __init__(self) -> None:
        self.appels: list[dict] = []

    def launch(self, **kwargs):
        self.appels.append(kwargs)
        return types.SimpleNamespace(version="faux", close=lambda: None)

    def launch_persistent_context(self, **kwargs):
        self.appels.append(kwargs)
        return types.SimpleNamespace(browser=None)


def _faux_playwright(monkeypatch) -> _FauxChromium:
    chromium = _FauxChromium()
    pw = types.SimpleNamespace(chromium=chromium, stop=lambda: None)
    monkeypatch.setattr("patchright.sync_api.sync_playwright", lambda: types.SimpleNamespace(start=lambda: pw))
    return chromium


def _pilote(options: dict) -> DriverWisp:
    return DriverWisp(("*",), {"interaction_post_page": False, "resoudre_defis": False, **options})


def test_absent_rien_ne_change(monkeypatch):
    assert reglages.argument_position_fenetre() == []
    chromium = _faux_playwright(monkeypatch)
    _pilote(OPTIONS_NATIVES).open()
    (appel,) = chromium.appels
    assert not any(a.startswith("--window-position") for a in appel["args"])


@pytest.mark.parametrize(("brut", "attendu"), [("-1680,0", "-1680,0"), (" 10 , -20 ", "10,-20"), ("0,0", "0,0")])
def test_valeurs_valides(monkeypatch, brut, attendu):
    monkeypatch.setenv("WISP_FENETRE_POSITION", brut)
    assert reglages.argument_position_fenetre() == [f"--window-position={attendu}"]


@pytest.mark.parametrize("brut", ["abc", "1", "1,2,3", "1;2", "1.5,2", "1,", ",2"])
def test_valeur_invalide_erreur_claire(monkeypatch, brut):
    monkeypatch.setenv("WISP_FENETRE_POSITION", brut)
    with pytest.raises(ValueError, match="WISP_FENETRE_POSITION invalide"):
        reglages.argument_position_fenetre()


def test_l_argument_est_pose_apres_toutes_les_autres_options(monkeypatch):
    monkeypatch.setenv("WISP_FENETRE_POSITION", "-1680,0")
    chromium = _faux_playwright(monkeypatch)
    _pilote(OPTIONS_NATIVES).open()
    (appel,) = chromium.appels
    assert appel["args"][-1] == "--window-position=-1680,0"
    assert appel["args"][:-1] == [moteur.ARGUMENT_STOCKAGE_TIERS_PARTITIONNE]


def test_identite_reecrite_a_fenetre_le_recoit_en_dernier(monkeypatch):
    monkeypatch.setenv("WISP_FENETRE_POSITION", "5,6")
    chromium = _faux_playwright(monkeypatch)
    _pilote({"headless": False}).open()
    (appel,) = chromium.appels
    assert appel["args"][-1] == "--window-position=5,6"
    assert appel["args"].count("--window-position=5,6") == 1


def test_identite_persistante_le_recoit_en_dernier(monkeypatch):
    monkeypatch.setenv("WISP_FENETRE_POSITION", "-1680,0")
    chromium = _faux_playwright(monkeypatch)
    pilote = _pilote({**OPTIONS_NATIVES, "identite": "fenetre-position"})
    pilote.open()
    try:
        pilote._lancer_identite()
        (appel,) = chromium.appels
        assert appel["args"][-1] == "--window-position=-1680,0"
    finally:
        pilote.close()


def test_sans_interface_rien(monkeypatch):
    monkeypatch.setenv("WISP_FENETRE_POSITION", "-1680,0")
    chromium = _faux_playwright(monkeypatch)
    _pilote({"headless": True, "identite_native": True}).open()
    (appel,) = chromium.appels
    assert not any(a.startswith("--window-position") for a in appel["args"])
