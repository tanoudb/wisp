"""Identité d'un lancement réel, vue d'un petit serveur local : UA, en-têtes, langues et viewport.

Aucun réseau : le moteur ouvre une page du faux site, qui note les en-têtes reçus ; la page relit ensuite
`navigator.userAgent`, `navigator.languages`, `navigator.language` et la géométrie de la fenêtre. Ces tests
disent ce que le moteur annonce vraiment — un profil réécrit comme l'identité native, headless et headful —
là où les tests de `test_furtivite_entetes.py` disent seulement ce que les fonctions composent.
"""

from __future__ import annotations

import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from wisp.furtivite import entetes
from wisp.moteur import DriverWisp
from wisp.profils.generateur import ProfilNavigateur


class _Serveur(BaseHTTPRequestHandler):
    vues: list[dict[str, str]] = []

    def log_message(self, *a, **k):  # silence
        pass

    def do_GET(self):  # noqa: N802
        type(self).vues.append({"chemin": self.path, **{k.lower(): v for k, v in self.headers.items()}})
        corps = b"<html><body><h1>ok</h1></body></html>"
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        self.wfile.write(corps)


# Ce qu'un script de page lirait : la même chose qu'un détecteur.
SONDE = """
(() => ({
  ua: navigator.userAgent,
  languages: navigator.languages,
  language: navigator.language,
  iw: window.innerWidth,
  ih: window.innerHeight,
  ow: window.outerWidth,
  oh: window.outerHeight,
  sw: screen.width,
  sh: screen.height,
  dpr: window.devicePixelRatio,
}))()
"""


def _observer(options: dict) -> tuple[dict, dict[str, str], ProfilNavigateur | None]:
    """Ouvre une page du moteur sur le faux site : (ce que lit la page, les en-têtes vus, le profil)."""
    _Serveur.vues = []
    serveur = ThreadingHTTPServer(("127.0.0.1", 0), _Serveur)
    threading.Thread(target=serveur.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{serveur.server_port}"
    pilote = DriverWisp(("127.0.0.1",), options)
    try:
        pilote.open()
        pilote.start_session()
        pilote._page.goto(f"{base}/page", wait_until="load", timeout=60_000)
        client = pilote._page.evaluate(SONDE)
        profil = pilote._profil
        vues = dict(_Serveur.vues[0]) if _Serveur.vues else {}
    finally:
        pilote.close()
        serveur.shutdown()
    assert vues, "le faux site n'a reçu aucune requête"
    return client, vues, profil


def _sans_headless(donnees: dict[str, str]) -> list[tuple[str, str]]:
    """Les en-têtes dont une valeur porte « HeadlessChrome » (vide : aucun)."""
    return [(cle, valeur) for cle, valeur in donnees.items() if "HeadlessChrome" in (valeur or "")]


@pytest.mark.integration
def test_headless_ne_dit_ni_headlesschrome_ni_langues_avec_qualite():
    client, vues, profil = _observer({"headless": True})

    # 1. Aucun « HeadlessChrome » : ni dans l'UA de la page, ni dans un en-tête envoyé.
    assert "HeadlessChrome" not in client["ua"]
    assert _sans_headless(vues) == []
    assert "Headless" not in vues.get("sec-ch-ua", "")

    # 2. Langues : `navigator.languages` porte les étiquettes seules de l'`Accept-Language` du profil, dans
    #    le même ordre (mesuré : un en-tête posé sans étiquettes donnait `['en-US', 'en;q=0.9']`).
    attendues = entetes.langues(profil.accept_language)
    assert client["languages"] == attendues, (client["languages"], attendues)
    assert not any("q=" in langue for langue in client["languages"])
    assert entetes.langues(vues["accept-language"]) == attendues, vues["accept-language"]
    assert client["language"] == profil.locale

    # 3. Viewport : la zone d'affichage et l'écran sont ceux du profil, la fenêtre tient dans l'écran.
    vp = profil.viewport()
    assert (client["iw"], client["ih"]) == (vp["width"], vp["height"]), (client["iw"], client["ih"], vp)
    assert (client["sw"], client["sh"]) == (profil.screen_width, profil.screen_height)
    assert client["dpr"] == profil.device_pixel_ratio
    assert client["oh"] <= client["sh"], "fenêtre plus haute que l'écran"


@pytest.mark.integration
def test_headful_ne_dit_ni_headlesschrome_et_sa_fenetre_contient_sa_page():
    client, vues, profil = _observer({"headless": False})

    assert "HeadlessChrome" not in client["ua"]
    assert _sans_headless(vues) == []
    assert client["languages"] == entetes.langues(profil.accept_language)
    assert entetes.langues(vues["accept-language"]) == client["languages"]

    # Une fenêtre avec interface montre sa page : `outer` contient `inner`, et la fenêtre tient dans l'écran du
    # profil (une fenêtre ne dépasse pas l'écran de la machine).
    assert client["ow"] >= client["iw"] and client["oh"] >= client["ih"], client
    assert client["oh"] <= max(client["sh"], client["ih"])
    assert (client["sw"], client["sh"]) == (profil.screen_width, profil.screen_height)


@pytest.mark.integration
def test_identite_native_sans_interface_ne_dit_plus_headlesschrome():
    """Identité native : rien n'est imposé au navigateur, sauf la marque « Headless » qu'aucun Chrome n'affiche."""
    client, vues, _profil = _observer({"headless": True, "identite_native": True})

    assert "HeadlessChrome" not in client["ua"]
    assert client["ua"].endswith("Safari/537.36") and "Chrome/" in client["ua"]
    assert _sans_headless(vues) == []
    assert "Headless" not in vues.get("sec-ch-ua", "")
