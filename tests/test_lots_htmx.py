"""La commande lit en HTTP une page qui charge ses lots par htmx : le profil relève l'appel de lot et les en-têtes
que la page envoie avec (`hx-headers`), vérifie qu'il en faut (le lot est refusé sans), garde les nécessaires,
retrouve d'où vient le jeton dans la page de départ et l'écrit comme un relevé (jamais sa valeur). Faux site qui
imite un site de témoignages : lots 2 à 6 servis avec le jeton et le referer, la page 7 répond 403."""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from wisp import cli

DEMANDE = "texte de chaque témoignage"
LOTS = 6
PAR_LOT = 5


class SiteHtmx:
    def __init__(self, jeton: str = "secret123", referer_requis: bool = True) -> None:
        self.jeton, self.referer_requis = jeton, referer_requis
        self.vues: list[tuple[str, dict[str, str]]] = []
        site = self

        class H(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def do_GET(self) -> None:  # noqa: N802
                chemin, _, requete = self.path.partition("?")
                entetes = {k.lower(): v for k, v in self.headers.items()}
                if chemin != "/robots.txt":
                    site.vues.append((self.path, entetes))
                if chemin == "/robots.txt":
                    return self._rendre(200, "User-agent: *\nAllow: /\n")
                if chemin == "/testimonials":
                    return self._rendre(200, self.page_de_depart())
                if chemin == "/api/testimonials":
                    n = int(dict(p.split("=") for p in requete.split("&"))["page"])
                    bon = entetes.get("x-secret-token") == site.jeton and (
                        not site.referer_requis or entetes.get("referer", "").endswith("/testimonials")
                    )
                    if n > LOTS or not bon:
                        return self._rendre(403, "<html><body>Forbidden</body></html>")
                    return self._rendre(200, self.lot(n))
                self._rendre(404, "<html>absent</html>")

            def lot(self, n: int) -> str:
                blocs = []
                for i in range(PAR_LOT):
                    declencheur = ""
                    if i == PAR_LOT - 1 and n < LOTS:
                        declencheur = (
                            f' hx-get="{site.racine}/api/testimonials?page={n + 1}" hx-trigger="revealed"'
                            f""" hx-headers='{{"x-secret-token": "{site.jeton}"}}'"""
                        )
                    blocs.append(
                        f'<div class="testimonial"{declencheur}><span class="rating">5</span>'
                        f'<p class="text">Témoignage numéro {(n - 1) * PAR_LOT + i + 1} de nos clients</p></div>'
                    )
                return "".join(blocs)

            def page_de_depart(self) -> str:
                return (
                    "<html><head><title>Témoignages</title></head><body><div class='container'>"
                    f'<script type="application/json" id="appData">{{"x-secret-token": "{site.jeton}"}}</script>'
                    f"<h1>Ce que disent nos clients</h1>{self.lot(1)}"
                    "</div></body></html>"
                )

            def _rendre(self, statut: int, texte: str) -> None:
                corps = texte.encode()
                self.send_response(statut)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(corps)))
                self.end_headers()
                self.wfile.write(corps)

            def log_message(self, *args) -> None:
                pass

        ThreadingHTTPServer.request_queue_size = 64
        self._http = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.racine = f"http://127.0.0.1:{self._http.server_address[1]}"
        threading.Thread(target=self._http.serve_forever, daemon=True).start()

    def fermer(self) -> None:
        self._http.shutdown()
        self._http.server_close()


@pytest.fixture
def site():
    ouverts: list[SiteHtmx] = []

    def faire(**options) -> SiteHtmx:
        ouverts.append(SiteHtmx(**options))
        return ouverts[-1]

    yield faire
    for s in ouverts:
        s.fermer()


def textes(sortie):
    fichiers = sorted(sortie.glob("passe-*/temoignages.jsonl"))
    return [
        json.loads(ligne)["texte"] for ligne in fichiers[-1].read_text(encoding="utf-8").splitlines() if ligne.strip()
    ]


def test_les_lots_htmx_se_lisent_en_http_avec_les_en_tetes_que_la_page_envoie(site, tmp_path, capsys):
    s = site()
    assert cli.main([DEMANDE, f"{s.racine}/testimonials", "--sortie", str(tmp_path)]) == 0
    assert len(textes(tmp_path)) == LOTS * PAR_LOT
    recette = (tmp_path / "recette.yaml").read_text(encoding="utf-8")
    assert "x-secret-token" in recette and "script: appData" in recette and "referer" in recette
    assert s.jeton not in recette  # le jeton est relevé à chaque passe, jamais écrit
    assert "statuts_de_fin" in recette and "moteur: http" in recette
    sortie = capsys.readouterr().out
    assert "en-tête « x-secret-token » nécessaire" in sortie
    envoyes = [e for chemin, e in s.vues if chemin.startswith("/api/testimonials") and e.get("x-secret-token")]
    assert envoyes and all(e["x-secret-token"] == s.jeton for e in envoyes)


def test_un_en_tete_dont_le_lot_se_passe_n_est_pas_ecrit(site, tmp_path):
    s = site(referer_requis=False)
    assert cli.main([DEMANDE, f"{s.racine}/testimonials", "--sortie", str(tmp_path)]) == 0
    assert len(textes(tmp_path)) == LOTS * PAR_LOT
    assert "referer" not in (tmp_path / "recette.yaml").read_text(encoding="utf-8")
