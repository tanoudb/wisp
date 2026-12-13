"""Le canal du navigateur : `channel: chrome` manque sous Linux → repli sur le Chromium de Patchright, dit au rapport.

Aucun navigateur réel : « Chrome est-il là ? » est une fonction donnée au test (faux disque, faux PATH), et la
façade est lancée contre un faux Playwright qui note les options du lancement (`channel` compris)."""

from __future__ import annotations

import asyncio
import inspect
import types

import pytest

from tests.test_api_lot import FauxDemarreur, Registre
from wisp import api, moteur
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


# --- La façade : le même calcul du canal que le moteur, mesuré au lancement (faux Playwright, aucun navigateur) ---


class PageFixe:
    """Un onglet sans défi : `goto` rend une 200, `title()` est anodin, `content()` rend la page."""

    def goto(self, url: str, timeout: int = 0):
        return types.SimpleNamespace(
            status=200,
            url=url,
            headers={"Content-Type": "text/html; charset=utf-8"},
            body=lambda: b"<html><body><p>lue</p></body></html>",
        )

    def on(self, _evenement: str, _ecouteur) -> None:
        pass

    def title(self) -> str:
        return "Fiche"

    def content(self) -> str:
        return "<html><body><p>lue</p></body></html>"

    def inner_text(self, _selecteur: str) -> str:
        return "lue"

    def wait_for_timeout(self, _ms: int) -> None:
        pass

    def wait_for_load_state(self, *_a, **_k) -> None:
        pass


class FauxPilote:
    """Le faux `sync_playwright` de la façade : `chromium.launch` note ses options, sans navigateur."""

    def __init__(self, lancements: list[dict]) -> None:
        self.lancements = lancements

    def __enter__(self):
        self.chromium = types.SimpleNamespace(launch=self._lancer)
        return self

    def __exit__(self, *_exc) -> bool:
        return False

    def _lancer(self, **options):
        self.lancements.append(options)
        return types.SimpleNamespace(new_page=PageFixe, close=lambda: None)


def _lancements(monkeypatch) -> list[dict]:
    """Les options du lancement de la façade : faux `sync_playwright`, une page fixe, aucun navigateur."""
    lancements: list[dict] = []
    monkeypatch.setattr("patchright.sync_api.sync_playwright", lambda: FauxPilote(lancements))
    return lancements


def _sans_chrome_sous_linux(monkeypatch) -> None:
    monkeypatch.setattr(moteur, "_HOTE_OS", "linux")
    monkeypatch.setattr(moteur, "chrome_installe", lambda *a, **k: False)


def test_la_facade_expose_le_canal() -> None:
    # Le calcul du canal est la façade elle-même : un projet peut le lire sans relancer un Chrome.
    assert "canal_de_lancement" in api.__all__
    assert inspect.signature(api.canal_de_lancement).parameters.keys() == {"channel"}


def test_la_facade_lit_une_page_sans_google_chrome(monkeypatch):
    # Sous Linux sans Chrome (image Docker, serveur arm64) : la page est lue, jamais une erreur de canal.
    _sans_chrome_sous_linux(monkeypatch)
    lancements = _lancements(monkeypatch)
    contenu = api.lire_page("https://exemple.fr/fiche", delai_defi_s=1, delai_pose_s=0)
    assert contenu == "<html><body><p>lue</p></body></html>"
    assert lancements[0]["channel"] is None  # le Chromium de Patchright, comme le moteur


def test_la_facade_garde_chrome_quand_il_est_la(monkeypatch):
    monkeypatch.setattr(moteur, "_HOTE_OS", "linux")
    monkeypatch.setattr(moteur, "chrome_installe", lambda *a, **k: True)
    lancements = _lancements(monkeypatch)
    api.lire_page_detail("https://exemple.fr/fiche", delai_defi_s=1, delai_pose_s=0)
    assert lancements[0]["channel"] == "chrome"


def test_sans_canal_la_facade_lance_le_chromium_embarque(monkeypatch):
    # `channel=None` ne demande aucun Google Chrome : le Chromium embarqué, même sur un Mac où Chrome est là.
    lancements = _lancements(monkeypatch)
    contenu = api.lire_page("https://exemple.fr/fiche", channel=None, delai_defi_s=1, delai_pose_s=0)
    assert contenu == "<html><body><p>lue</p></body></html>"
    assert lancements[0]["channel"] is None


def test_hors_linux_le_canal_ne_change_pas(monkeypatch):
    monkeypatch.setattr(moteur, "_HOTE_OS", "macos")
    monkeypatch.setattr(moteur, "chrome_installe", lambda *a, **k: False)
    assert api.canal_de_lancement("chrome") == "chrome"  # un Chrome absent reste l'erreur franche
    assert api.canal_de_lancement(None) is None


def test_le_repli_de_la_facade_est_ecrit_au_journal(monkeypatch, caplog):
    _sans_chrome_sous_linux(monkeypatch)
    with caplog.at_level("WARNING", logger=moteur.log.name):
        assert api.canal_de_lancement("chrome") is None
    assert any("Chromium" in r.getMessage() for r in caplog.records)


def test_le_lot_calcule_le_canal_aussi(monkeypatch):
    _sans_chrome_sous_linux(monkeypatch)
    registre = Registre()
    resultats = asyncio.run(
        api._lire_en_lot(["https://exemple.fr/fiche"], demarrer=FauxDemarreur(registre), delai_defi_s=1, delai_pose_s=0)
    )
    assert len(resultats) == 1 and not isinstance(resultats[0], Exception)
    assert registre.lancements[0]["channel"] is None  # une fenêtre, le Chromium de Patchright


def test_la_session_calcule_le_canal_aussi(monkeypatch, tmp_path):
    # `ouvrir_session` : le même calcul, une session ne lance pas `channel: chrome` dans le vide sous Linux.
    from wisp import sessions

    _sans_chrome_sous_linux(monkeypatch)
    monkeypatch.setattr(sessions, "dossier_session", lambda nom, creer=False: tmp_path)
    vus: list[dict] = []

    class FauxContextePersistant:
        def close(self) -> None:
            pass

    class FauxChromium:
        def launch_persistent_context(self, _profil, **options):
            vus.append(options)
            return FauxContextePersistant()

    class FauxPilotePersistant:
        chromium = FauxChromium()

        def start(self):
            return self

        def stop(self) -> None:
            pass

    monkeypatch.setattr("patchright.sync_api.sync_playwright", FauxPilotePersistant)
    session = sessions.ouvrir_session("essai")
    try:
        assert vus[0]["channel"] is None  # le Chromium de Patchright, comme la façade et le moteur
        assert vus[0]["headless"] is False  # le headless est détecté : jamais
    finally:
        session.fermer()
