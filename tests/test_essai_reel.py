"""Essai réel : Wisp, sans interface, ouvre une page locale et en lit le texte."""

from __future__ import annotations

import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from wisp import DriverWisp

PAGE = (
    b"<!doctype html><html><head><title>Essai</title></head>"
    b"<body><h1>Bonjour Wisp</h1><p id='x'>texte lu</p></body></html>"
)


class _Page(BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(PAGE)))
        self.end_headers()
        self.wfile.write(PAGE)

    def log_message(self, *args):
        pass


@pytest.mark.integration
def test_wisp_sans_interface_lit_une_page_locale():
    manque = DriverWisp.manque()
    if manque:
        pytest.skip(manque)
    serveur = ThreadingHTTPServer(("127.0.0.1", 0), _Page)
    threading.Thread(target=serveur.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{serveur.server_address[1]}/"
    moteur = DriverWisp(("127.0.0.1",), {"headless": True, "interaction_post_page": False, "resoudre_defis": False})
    try:
        moteur.open()
        moteur.start_session()
        resultat = moteur.navigate(url)
        assert resultat.status == 200
        assert moteur.texts("h1") == ["Bonjour Wisp"]
        assert moteur.texts("#x") == ["texte lu"]
        assert "texte lu" in moteur.content()
        moteur.close_session()
    finally:
        moteur.close()
        serveur.shutdown()
