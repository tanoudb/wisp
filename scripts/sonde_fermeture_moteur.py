#!/usr/bin/env python
"""Sonde de la fermeture du moteur (`wisp.moteur`) : un Chrome gelé, la fermeture nommée et mesurée.

Mesure du 14/12/2026 (carte `t_876a0710`), sur un Chrome local (`127.0.0.1`, aucun réseau hors du poste) :

    uv run python scripts/sonde_fermeture_moteur.py            # mode `identite` (contexte persistant)
    uv run python scripts/sonde_fermeture_moteur.py --sans-gel  # la fermeture au repos, sans gel

Le processus du navigateur est gelé (`SIGSTOP`) après la page lue : `contexte.close()` n'a alors aucune borne
(mesuré plus de 120 s). La sonde écoute le journal `wisp.moteur` : l'annonce de la fermeture qui attend
(3 s), puis elle rend la main en tuant le processus gelé au bout de `--attendre`. Elle dit la durée mesurée, et
si le cookie du visiteur posé avant le gel est encore dans le profil (le tuer ne doit pas perdre l'identité).
"""

from __future__ import annotations

import argparse
import logging
import os
import signal
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

PAGE = b"<html><body><p>sonde</p></body></html>"


class _Serveur(BaseHTTPRequestHandler):
    """Un faux site local : une page, un cookie de visiteur, aucune autre requête."""

    def do_GET(self) -> None:  # noqa: N802 — nom imposé par `BaseHTTPRequestHandler`
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Set-Cookie", "visiteur=sonde-1; Path=/")
        self.send_header("Content-Length", str(len(PAGE)))
        self.end_headers()
        self.wfile.write(PAGE)

    def log_message(self, *_args) -> None:
        pass


def _processus_du_profil(dossier: Path) -> list[int]:
    """Les processus Chrome du profil `dossier` (le drapeau `--user-data-dir` de Chrome, son PID)."""
    try:
        sortie = subprocess.run(
            ["pgrep", "-f", f"--user-data-dir={dossier}"], capture_output=True, text=True, timeout=5
        )
    except (OSError, subprocess.SubprocessError):
        return []
    return [int(pid) for pid in sortie.stdout.split() if pid.isdigit()]


def main() -> int:
    parseur = argparse.ArgumentParser(description=__doc__)
    parseur.add_argument("--attendre", type=float, default=6.0, help="secondes avant de tuer le Chrome gelé")
    parseur.add_argument("--sans-gel", action="store_true")
    args = parseur.parse_args()

    logging.basicConfig(level=logging.DEBUG, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    os.environ.setdefault("WISP_IDENTITES", tempfile.mkdtemp(prefix="wisp-sonde-"))

    from wisp.moteur import DriverWisp

    serveur = ThreadingHTTPServer(("127.0.0.1", 0), _Serveur)
    threading.Thread(target=serveur.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{serveur.server_address[1]}/"
    pilote = DriverWisp(
        ("127.0.0.1",),
        {
            "headless": False,
            "channel": "chrome",
            "identite_native": True,
            "identite": "sonde",
            "interaction_post_page": False,
            "resoudre_defis": False,
            "verifier_tls": False,
        },
    )
    try:
        pilote.open()
        pilote.start_session()
        reponse = pilote.navigate(url)
        print(f"page lue : statut {reponse.status} ({reponse.duration_ms:.0f} ms)")
        identite = pilote.identite_courante
        assert identite is not None  # le mode `identite` l'ouvre dans `open()`
        dossier = identite.dossier_profil
        pids = _processus_du_profil(dossier)
        print(f"processus du profil : {pids or 'aucun trouvé'}")
        if not args.sans_gel and pids:
            for pid in pids:
                os.kill(pid, signal.SIGSTOP)
            print(f"Chrome gelé (SIGSTOP) ; tuer dans {args.attendre:g} s")

            def _tuer() -> None:
                time.sleep(args.attendre)
                for pid in pids:
                    try:
                        os.kill(pid, signal.SIGKILL)  # le gelé ne sort qu'ainsi : la sonde le dit
                    except ProcessLookupError:
                        pass
                print("Chrome gelé tué (SIGKILL)")

            threading.Thread(target=_tuer, daemon=True).start()
        debut = time.perf_counter()
        pilote.close_session()
        duree = time.perf_counter() - debut
        print(f"fermeture du contexte : {duree:.2f} s ({pilote.mesures.details.get('fermetures_ms')})")
        cookies = dossier / "Default" / "Cookies"
        print(f"cookies du profil : {cookies.exists() and cookies.stat().st_size > 0}")
    finally:
        try:
            pilote.close()
        finally:
            serveur.shutdown()
    return 0


if __name__ == "__main__":
    sys.exit(main())
