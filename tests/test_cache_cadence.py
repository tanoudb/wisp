"""Une page déjà en mémoire n'attend pas le Crawl-delay : aucune requête ne part vers le site, donc rien à ménager.
Le délai de robots.txt ne sépare que les requêtes réellement envoyées (profil et essai ont lu les premières pages)."""

from __future__ import annotations

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from wisp import cli
from wisp.rapide import MoteurPrete, MoteurRapide
from wisp.requetes import CachePages, Compteur

PAGES = 5
DELAI_S = 1.0


class Site:
    def __init__(self) -> None:
        self.vues: list[str] = []
        site = self

        class H(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def do_GET(self) -> None:  # noqa: N802
                if self.path == "/robots.txt":
                    corps, statut = f"User-agent: *\nCrawl-delay: {DELAI_S:g}\nAllow: /\n".encode(), 200
                else:
                    site.vues.append(self.path)
                    n = int(self.path.rsplit("/", 1)[1])
                    suivant = f'<a class="suivant" href="/p/{n + 1}">suivant</a>' if n < PAGES else ""
                    lignes = "".join(f'<li class="a"><b>{n}-{i}</b></li>' for i in range(2))
                    corps, statut = f"<html><body><ul>{lignes}</ul>{suivant}</body></html>".encode(), 200
                self.send_response(statut)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(corps)))
                self.end_headers()
                self.wfile.write(corps)

            def log_message(self, *args) -> None:
                pass

        self._http = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.racine = f"http://127.0.0.1:{self._http.server_address[1]}"
        threading.Thread(target=self._http.serve_forever, daemon=True).start()

    def fermer(self) -> None:
        self._http.shutdown()
        self._http.server_close()

    def recette(self) -> str:
        return f"""recette: 1
nom: cadence
moteur: http
hotes: [127.0.0.1]
rythme: libre
depart: [{{url: '{self.racine}/p/1', type: liste}}]
pages:
  liste:
    url: '^/p/\\d+$'
    enregistrements:
      - collection: lignes
        cle: ref
        similaires: li.a
        champs:
          ref: {{css: b}}
    suivre:
      - liens: a.suivant
        vers: liste
"""


@pytest.mark.budget
def test_les_pages_deja_en_memoire_n_attendent_pas_le_crawl_delay(tmp_path: Path):
    site = Site()
    try:
        http = MoteurRapide(("127.0.0.1",), ("127.0.0.1",), cache=CachePages(), compteur=Compteur())
        http.ouvrir()
        for n in (1, 2, 3):  # le profil et l'essai ont lu les trois premières pages
            http.lire(f"{site.racine}/p/{n}")
        recette = tmp_path / "recette.yaml"
        recette.write_text(site.recette(), encoding="utf-8")
        args = cli.construire_parser().parse_args(["recolte", "lancer", str(recette), "--sortie", str(tmp_path / "s")])
        debut = time.monotonic()
        code = cli.executer(args, cli.charger(), moteur_prete=MoteurPrete(http))
        duree = time.monotonic() - debut
        http.fermer()
        assert code == 0
        fichier = next((tmp_path / "s").glob("passe-*/lignes.jsonl"))
        lignes = [json.loads(ligne)["ref"] for ligne in fichier.read_text(encoding="utf-8").splitlines()]
        assert sorted(lignes) == sorted(f"{n}-{i}" for n in range(1, PAGES + 1) for i in range(2))
        assert sorted(site.vues) == [f"/p/{n}" for n in range(1, PAGES + 1)]  # chaque page demandée une seule fois
        # 5 pages dont 3 déjà lues : une seule attente du Crawl-delay (entre les pages 4 et 5), pas quatre
        assert duree < 3 * DELAI_S
    finally:
        site.fermer()
