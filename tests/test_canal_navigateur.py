"""Le canal du navigateur : `channel: chrome` manque sous Linux → repli sur le Chromium de Patchright, dit au rapport.

Aucun navigateur réel : « Chrome est-il là ? » est une fonction donnée au test (faux disque, faux PATH)."""

from __future__ import annotations

import pytest

from wisp import moteur
from wisp.moteur import DriverWisp, canal_disponible, chrome_installe

OPTIONS = {"headless": False, "channel": "chrome", "identite_native": True}


def test_chrome_present_sous_linux_est_garde():
    assert canal_disponible("chrome", "linux", chrome_present=lambda: True) == ("chrome", None)


def test_chrome_absent_sous_linux_replie_sur_chromium_avec_avertissement():
    canal, avertissement = canal_disponible("chrome", "linux", chrome_present=lambda: False)
    assert canal is None  # None = le Chromium installé par Patchright
    assert avertissement is not None
    assert "Chromium" in avertissement and "chrome" in avertissement.lower()


@pytest.mark.parametrize("systeme", ["macos", "windows"])
def test_hors_linux_rien_ne_change(systeme):
    # Sur un Mac, un Chrome absent reste une erreur franche de Patchright : on ne la masque pas.
    assert canal_disponible("chrome", systeme, chrome_present=lambda: False) == ("chrome", None)


@pytest.mark.parametrize("canal", [None, "chromium", "msedge"])
def test_un_autre_canal_est_laisse(canal):
    assert canal_disponible(canal, "linux", chrome_present=lambda: False) == (canal, None)


def test_chrome_est_cherche_dans_le_path_puis_sur_le_disque():
    def trouver(nom: str) -> str | None:
        return "/usr/bin/google-chrome" if nom == "google-chrome" else None

    assert chrome_installe(trouver=trouver, existe=lambda p: False)
    assert chrome_installe(trouver=lambda nom: None, existe=lambda p: p == "/opt/google/chrome/chrome")
    assert not chrome_installe(trouver=lambda nom: None, existe=lambda p: False)


def test_le_pilote_replie_et_le_dit_dans_sa_configuration(monkeypatch):
    monkeypatch.setattr(moteur, "_HOTE_OS", "linux")
    monkeypatch.setattr(moteur, "chrome_installe", lambda *a, **k: False)
    pilote = DriverWisp(("127.0.0.1",), dict(OPTIONS))
    assert pilote._config.channel is None
    assert pilote._canal_de_lancement() is None
    conf = pilote.configuration()
    assert "Chromium" in conf["canal_repli"]
    assert conf["channel"] is None


def test_le_pilote_garde_chrome_quand_il_est_la(monkeypatch):
    monkeypatch.setattr(moteur, "_HOTE_OS", "linux")
    monkeypatch.setattr(moteur, "chrome_installe", lambda *a, **k: True)
    pilote = DriverWisp(("127.0.0.1",), dict(OPTIONS))
    assert pilote._config.channel == "chrome"
    assert "canal_repli" not in pilote.configuration()


def test_le_repli_est_un_avertissement_du_journal(monkeypatch, caplog):
    monkeypatch.setattr(moteur, "_HOTE_OS", "linux")
    monkeypatch.setattr(moteur, "chrome_installe", lambda *a, **k: False)
    pilote = DriverWisp(("127.0.0.1",), dict(OPTIONS))
    with caplog.at_level("WARNING", logger=moteur.log.name):
        pilote._avertir_canal_de_repli()
    assert any("Chromium" in r.getMessage() for r in caplog.records)
