"""Le transport rapide passe par le proxy de son environnement (décision du 14/12/2026, carte `t_b716dff0`).

Mesuré le 14/12, côté produit : `HTTP_PROXY` et `WISP_PROXY` posés sur un proxy d'essai, la recette locale passait
en direct (le proxy ne servait rien) et la recette vers un hôte d'Internet échouait à la résolution (le proxy n'était
pas même contacté). Ces tests lisent ce que le proxy d'essai a **vraiment** vu, pour les deux transports du cran
(`empreinte`, le défaut, et `nu`) :

- `HTTP_PROXY` posé en majuscules : la page locale est servie **par** le proxy (il la recopie), et un hôte
  d'Internet est refusé par lui (`403`), jamais résolu ici ;
- `WISP_PROXY` (la variable de Wisp) fait la même chose, et `NO_PROXY` laisse la boucle locale directe ;
- un proxy que les deux transports ne savent pas lire (`socks5://…`) n'est jamais pris pour un proxy : la lecture
  reste directe, et l'avis le dit (`description()["proxy"]`).

Le proxy d'essai refuse tout hôte hors boucle locale : c'est la preuve qu'une sortie a été tentée, et par où.
"""

from __future__ import annotations

import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import outils_proxy_sortie
import pytest

from wisp.rapide import MoteurRapide, recuperer
from wisp.transport import EMPREINTE, NU

PAGE = "<html><head><title>Liste</title></head><body><p>bonjour</p></body></html>"
HOTE_INTERNET = "exemple.invalid"
CHEMIN_INTERNET = "/liste"


class Site:
    """Un site local d'essai (`/liste`) : il note chaque chemin servi, dans l'ordre."""

    def __init__(self) -> None:
        self.vus: list[str] = []
        site = self

        class H(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def do_GET(self) -> None:  # noqa: N802
                site.vus.append(self.path)
                corps = PAGE.encode()
                self.send_response(200 if self.path == "/liste" else 404)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(corps)))
                self.end_headers()
                self.wfile.write(corps)

            def log_message(self, *_args: Any) -> None:
                pass

        ThreadingHTTPServer.request_queue_size = 16
        self._serveur = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.port = self._serveur.server_address[1]
        threading.Thread(target=self._serveur.serve_forever, daemon=True).start()

    def url(self, chemin: str = "/liste") -> str:
        return f"http://127.0.0.1:{self.port}{chemin}"

    def fermer(self) -> None:
        self._serveur.shutdown()
        self._serveur.server_close()


@pytest.fixture
def proxy():
    with outils_proxy_sortie.ProxyDEssai() as proxy:
        yield proxy


@pytest.fixture
def site():
    site = Site()
    try:
        yield site
    finally:
        site.fermer()


@pytest.fixture
def moteurs():
    """Les moteurs créés par un test : tous fermés à la fin (sessions `curl_cffi` et clients `httpx`)."""
    faits: list[MoteurRapide] = []

    def moteur(transport: str = EMPREINTE) -> MoteurRapide:
        fait = MoteurRapide(("*",), (), transport=transport)
        faits.append(fait)
        return fait

    try:
        yield moteur
    finally:
        for fait in faits:
            fait.fermer()


@pytest.mark.parametrize("transport", [EMPREINTE, NU])
def test_http_proxy_est_vu_par_le_proxy(proxy, site, moteurs, monkeypatch, transport):
    """`HTTP_PROXY` en majuscules, sans `NO_PROXY` : la page locale est servie **par** le proxy (il la recopie).

    C'est le cas mesuré le 14/12 : le proxy ne servait rien (2 pages vues directement par le site), le transport
    par défaut (`empreinte`, `curl_cffi`) ne lisant que `http_proxy` en minuscules.
    """
    monkeypatch.setenv("HTTP_PROXY", proxy.url)
    reponse = moteurs(transport).lire(site.url())
    assert reponse.statut == 200 and "bonjour" in reponse.html
    assert proxy.servies == ["/liste"]  # le proxy a vraiment servi la page
    assert site.vus == ["/liste"]  # et le site l'a reçue de lui


@pytest.mark.parametrize("transport", [EMPREINTE, NU])
def test_un_hote_d_internet_passe_par_le_proxy_et_est_refuse(proxy, moteurs, monkeypatch, transport):
    """`HTTP_PROXY` posé, un hôte qui ne se résout pas : le proxy le refuse (`403`), il n'est pas résolu ici."""
    monkeypatch.setenv("HTTP_PROXY", proxy.url)
    reponse = moteurs(transport).lire(f"http://{HOTE_INTERNET}{CHEMIN_INTERNET}")
    assert reponse.statut == 403
    assert outils_proxy_sortie.Refus(HOTE_INTERNET, CHEMIN_INTERNET) in proxy.refuses


@pytest.mark.parametrize("transport", [EMPREINTE, NU])
def test_wisp_proxy_est_vu_par_le_proxy(proxy, site, moteurs, monkeypatch, transport):
    """`WISP_PROXY` (la variable de Wisp, celle du Chrome du moteur) : le transport rapide la lit aussi."""
    monkeypatch.setenv("WISP_PROXY", proxy.url)
    reponse = moteurs(transport).lire(site.url())
    assert reponse.statut == 200
    assert proxy.servies == ["/liste"]


@pytest.mark.parametrize("transport", [EMPREINTE, NU])
def test_no_proxy_laisse_la_boucle_locale_directe(proxy, site, moteurs, monkeypatch, transport):
    """`NO_PROXY` dit ce qui reste direct : la page locale est lue directement, et le proxy ne voit rien."""
    monkeypatch.setenv("HTTP_PROXY", proxy.url)
    monkeypatch.setenv("NO_PROXY", "127.0.0.1,localhost,::1")
    reponse = moteurs(transport).lire(site.url())
    assert reponse.statut == 200
    assert site.vus == ["/liste"]
    assert proxy.servies == [] and proxy.vus == []  # rien n'a été demandé au proxy


@pytest.mark.parametrize("transport", [EMPREINTE, NU])
def test_une_lecture_bornee_passe_aussi_par_le_proxy(proxy, site, moteurs, monkeypatch, transport):
    """La lecture en flux (`lire_borne`, un sitemap) prend le même chemin : le proxy sert la page."""
    monkeypatch.setenv("HTTP_PROXY", proxy.url)
    reponse = moteurs(transport).lire_borne(site.url(), 10_000)
    assert reponse.statut == 200 and "bonjour" in reponse.html
    assert proxy.servies == ["/liste"]


@pytest.mark.parametrize("transport", [EMPREINTE, NU])
def test_un_proxy_socks_n_est_pas_pris_pour_un_proxy_http(proxy, site, moteurs, monkeypatch, transport):
    """Un `socks5` que les deux transports ne savent pas lire : la lecture reste directe, et l'avis le dit."""
    monkeypatch.setenv("HTTP_PROXY", "socks5://proxy.exemple:1080")
    moteur = moteurs(transport)
    reponse = moteur.lire(site.url())
    assert reponse.statut == 200
    assert proxy.servies == [] and proxy.vus == []
    assert moteur.description()["proxy"]["avis"]  # jamais deviné : dit


def test_recuperer_passe_par_le_proxy(proxy, site, monkeypatch):
    """`wisp.rapide.recuperer` (le client furtif sans navigateur) prend le même chemin que le moteur."""
    monkeypatch.setenv("HTTP_PROXY", proxy.url)
    analyseur = recuperer(site.url(), hotes=("*",))
    assert analyseur.css_un("p") == "bonjour"
    assert proxy.servies == ["/liste"]


def test_le_rapport_dit_le_proxy_masque(site, moteurs, monkeypatch):
    """Le rapport garde le proxy de sortie, masqué : jamais un identifiant dans `resume.json`."""
    monkeypatch.setenv("HTTP_PROXY", "http://utilisateur:motdepasse@127.0.0.1:3128")
    moteur = moteurs(EMPREINTE)
    description = moteur.description()
    assert description["proxy"]["http"] == "http://***@127.0.0.1:3128"
    assert "motdepasse" not in str(description)


def test_sans_proxy_le_rapport_n_en_dit_rien(site, moteurs):
    """Sans proxy dans l'environnement, la description ne change pas (aucune clé de plus)."""
    moteur = moteurs(EMPREINTE)
    assert "proxy" not in moteur.description()
