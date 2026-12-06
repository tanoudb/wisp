"""`caffeinate` n'existe que sur macOS : sous Linux (serveur, conteneur), le moteur `navigateur` n'en parle pas."""

from __future__ import annotations

from wisp import navigateur
from wisp.moteur import DriverWisp
from wisp.navigateur import MoteurNavigateur


def _moteur() -> MoteurNavigateur:
    pilote = DriverWisp(("127.0.0.1",), {"headless": False, "identite_native": True})
    return MoteurNavigateur(pilote, ("127.0.0.1",), empecher_veille=True)


def test_sous_linux_aucun_avertissement_ni_processus(monkeypatch, capsys):
    monkeypatch.setattr(navigateur.sys, "platform", "linux")
    monkeypatch.setattr(navigateur.shutil, "which", lambda _nom: None)
    lancements = []
    monkeypatch.setattr(navigateur.subprocess, "Popen", lambda *a, **k: lancements.append(a))
    moteur = _moteur()
    moteur._garder_le_mac_eveille()
    assert capsys.readouterr().out == ""
    assert lancements == []


def test_sous_macos_sans_caffeinate_l_avertissement_reste(monkeypatch, capsys):
    monkeypatch.setattr(navigateur.sys, "platform", "darwin")
    monkeypatch.setattr(navigateur.shutil, "which", lambda _nom: None)
    _moteur()._garder_le_mac_eveille()
    assert "caffeinate" in capsys.readouterr().out
