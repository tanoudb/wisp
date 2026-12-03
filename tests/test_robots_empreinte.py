"""Défaut 4 de l'étude réelle : un `robots.txt` qui refuse un client à empreinte Python doit être lu par le client HTTP
de Wisp (empreinte Chrome). Le faux serveur imite la protection : 403 (ou 503) à tout `User-Agent` de bibliothèque."""

from __future__ import annotations

import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from wisp.robots_lecteur import LecteurRobots

ROBOTS = "User-agent: *\nDisallow: /prive\n"


@pytest.fixture
def serveur_exigeant():
    """Un site qui répond 403 à un client dont le `User-Agent` trahit une bibliothèque, 200 à un navigateur."""
    vus: list[str] = []

    class Gestionnaire(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802 — nom imposé par http.server
            agent = self.headers.get("User-Agent", "")
            vus.append(agent)
            suspect = "python" in agent.lower() or not agent
            statut, corps = (403, b"Forbidden") if suspect else (200, ROBOTS.encode())
            self.send_response(statut)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Content-Length", str(len(corps)))
            self.end_headers()
            self.wfile.write(corps)

        def log_message(self, *_args) -> None:
            pass

    serveur = ThreadingHTTPServer(("127.0.0.1", 0), Gestionnaire)
    threading.Thread(target=serveur.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{serveur.server_address[1]}", vus
    finally:
        serveur.shutdown()
        serveur.server_close()


def test_le_lecteur_se_presente_avec_l_empreinte_du_cran_http_et_lit_le_fichier(serveur_exigeant, tmp_path):
    origine, vus = serveur_exigeant
    lecteur = LecteurRobots(["127.0.0.1"], dossier=tmp_path / "cache")
    lu = lecteur.lire(origine)
    assert lu.statut == 200 and "Disallow: /prive" in lu.texte
    assert lu.robots("wisp").permis("/public") and not lu.robots("wisp").permis("/prive")
    assert len(vus) == 1 and "Chrome/" in vus[0] and "python" not in vus[0].lower() and "wisp" not in vus[0].lower()


def test_un_vrai_5xx_reste_un_fichier_injoignable_rien_n_est_permis_et_rien_n_est_garde(tmp_path):
    class Panne(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            self.send_response(503)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, *_args) -> None:
            pass

    serveur = ThreadingHTTPServer(("127.0.0.1", 0), Panne)
    threading.Thread(target=serveur.serve_forever, daemon=True).start()
    try:
        lecteur = LecteurRobots(["127.0.0.1"], dossier=tmp_path / "cache")
        lu = lecteur.lire(f"http://127.0.0.1:{serveur.server_address[1]}")
    finally:
        serveur.shutdown()
        serveur.server_close()
    assert lu.statut == 503 and not lu.robots("wisp").permis("/public")
    assert not list((tmp_path / "cache").glob("*.json"))
