"""Sonde : où passent les ~31 s d'une lecture de la façade (mesuré le 14/12/2026).

Monte son propre serveur en boucle locale (`127.0.0.1`, port éphémère : aucune requête ne sort du poste) et lit
la page par `wisp.api.lire_page_detail`, dont chaque étape est chronométrée (`Reponse.etapes_ms` : `lancement`,
`onglet`, `goto`, `défi`, `chargement`, `attente`, `pose`, `état`, `lecture`, `fermeture`).

    .venv/bin/python scripts/sonde_lecture_etapes.py lectures 30
    .venv/bin/python scripts/sonde_lecture_etapes.py processus 3 --tours 20

- `lectures N` : N lectures l'une après l'autre, dans ce processus.
- `processus N --tours M` : N processus **en même temps** (N Chrome), M lectures chacun — la charge qui fait
  apparaître la lenteur par séries (mesurée par `produit` le 14/12 : la suite de la Veille passe de 37 s à 67 s
  sous charge, 2 passages sur 6).

La sonde ne corrige rien et n'écrit rien dans un dépôt : elle mesure. Une lecture au-delà de `LENT_S` imprime ses
étapes (la plus longue en premier) et sa pile ; le journal de la façade est réglé en `debug`, donc chaque lecture
y est dite avec son détail, et une étape au-delà de `SEUIL_ETAPE_S` y laisse la pile qui l'a attendue. Résumé :
médiane, max, lectures lentes, et l'étape la plus longue du passage.
"""

from __future__ import annotations

import logging
import statistics
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PAGE = b"<html><body><h1>essai</h1></body></html>"
LENT_S = 5.0  # au-delà, la lecture est dite lente (la mesure de `produit` : ~31 s au lieu de 1,6 s)


class _Handler(BaseHTTPRequestHandler):
    """Une page simple, servie en local : rien à voir avec le site d'un tiers."""

    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(PAGE)))
        self.end_headers()
        self.wfile.write(PAGE)

    def log_message(self, *args):
        pass


def _serveur() -> tuple[ThreadingHTTPServer, str]:
    serveur = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    threading.Thread(target=serveur.serve_forever, daemon=True).start()
    return serveur, f"http://127.0.0.1:{serveur.server_address[1]}"


def _plus_longue(etapes: dict[str, float]) -> tuple[str, float]:
    """L'étape la plus longue d'une lecture : son nom et sa durée (aucune quand rien n'est mesuré)."""
    return max(etapes.items(), key=lambda etape: etape[1]) if etapes else ("", 0.0)


def _detail(etapes: dict[str, float]) -> str:
    """Les étapes, de la plus longue à la plus courte : « pose 1 502 ms, goto 480 ms, … »."""
    return ", ".join(f"{nom} {duree:.0f} ms" for nom, duree in sorted(etapes.items(), key=lambda e: -e[1]))


def lectures(tours: int) -> int:
    """N lectures de la façade sur le serveur local, une après l'autre (aucun autre Chrome)."""
    from wisp.api import lire_page_detail

    serveur, base = _serveur()
    durees: list[float] = []
    lentes = 0
    plus_longue = ("", 0.0)
    try:
        for tour in range(1, tours + 1):
            debut = time.perf_counter()
            reponse = lire_page_detail(f"{base}/page", proxy=None)
            duree = time.perf_counter() - debut
            durees.append(duree)
            nom, mesure = _plus_longue(reponse.etapes_ms)
            plus_longue = (nom, mesure) if mesure > plus_longue[1] else plus_longue
            marque = ""
            if duree > LENT_S:
                lentes += 1
                marque = f"  <-- lent ({nom} {mesure:.0f} ms)\n    étapes : {_detail(reponse.etapes_ms)}"
            print(
                f"tour {tour:2} : {duree:6.2f} s statut={reponse.statut} "
                f"étape la plus longue : {nom} {mesure:.0f} ms{marque}"
            )
    finally:
        serveur.shutdown()
        serveur.server_close()
    _resume("lectures", durees, lentes, plus_longue)
    return 0


def processus(nombre: int, tours: int) -> int:
    """N processus en même temps (N Chrome), M lectures chacun : la charge qui fait la lenteur par séries."""
    enfants = [
        subprocess.Popen([sys.executable, __file__, "lectures", str(tours)])  # noqa: S603 — le même script
        for _ in range(nombre)
    ]
    codes = [enfant.wait() for enfant in enfants]
    return 0 if all(code == 0 for code in codes) else 1


def _resume(nom: str, durees: list[float], lentes: int, plus_longue: tuple[str, float]) -> None:
    if not durees:
        print(f"{nom} : aucun tour")
        return
    print(
        f"{nom} : {len(durees)} tours, médiane {statistics.median(durees):.2f} s, "
        f"max {max(durees):.2f} s, {lentes}/{len(durees)} au-delà de {LENT_S:g} s ; "
        f"étape la plus longue : {plus_longue[0]} {plus_longue[1]:.0f} ms"
    )


def main(argv: list[str]) -> int:
    logging.basicConfig(level=logging.DEBUG, format="%(levelname)s %(name)s : %(message)s")
    if not argv or argv[0] not in {"lectures", "processus"}:
        print(__doc__)
        return 2
    tours = 20
    if "--tours" in argv:
        position = argv.index("--tours")
        tours = int(argv[position + 1])
    if argv[0] == "processus":
        nombre = int(argv[1]) if len(argv) > 1 else 2
        return processus(nombre, tours)
    return lectures(int(argv[1]) if len(argv) > 1 else tours)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
