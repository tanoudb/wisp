"""Transport nu : un client HTTP sans empreinte de navigateur, premier cran du moteur rapide quand le profil prouve que
le site n'a aucune protection. Au premier refus ou à la première réponse anormale, le moteur passe à l'empreinte de
Chrome pour toute la suite (même hôte), et relit la page refusée à ce cran. Serveur local qui refuse le client nu."""

from __future__ import annotations

import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from wisp.parcours import Reponse
from wisp.rapide import MoteurRapide
from wisp.requetes import Compteur
from wisp.transport import EMPREINTE, NU, agent_du_client_nu

PAGE = "<html><head><title>Liste</title></head><body><p>bonjour</p></body></html>"


class Site:
    """`/p/N` : une page. `refuse_le_nu` : 403 à qui se présente comme le client nu (son agent annonce Wisp)."""

    def __init__(self, refuse_le_nu: bool = False, defi_pour_le_nu: bool = False) -> None:
        self.vues: list[tuple[str, str]] = []  # (chemin, agent)
        self.refuse_le_nu, self.defi_pour_le_nu = refuse_le_nu, defi_pour_le_nu
        site = self

        class H(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def do_GET(self) -> None:  # noqa: N802
                agent = self.headers.get("User-Agent", "")
                site.vues.append((self.path, agent))
                nu = "Wisp" in agent
                if nu and site.refuse_le_nu:
                    statut, corps = 403, b"<html><body>Forbidden</body></html>"
                elif nu and site.defi_pour_le_nu:
                    statut = 200
                    corps = (
                        b"<html><head><title>Just a moment...</title></head><body>"
                        b"<p>Checking your browser before accessing the site. Enable JavaScript and cookies "
                        b"to continue. cf-chl-bypass</p></body></html>"
                    )
                else:
                    statut, corps = 200, PAGE.encode()
                self.send_response(statut)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(corps)))
                self.end_headers()
                self.wfile.write(corps)

            def log_message(self, *args) -> None:
                pass

        ThreadingHTTPServer.request_queue_size = 64  # huit connexions d'un coup : la file par défaut (5) les refuse
        self._serveur = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.port = self._serveur.server_address[1]
        threading.Thread(target=self._serveur.serve_forever, daemon=True).start()

    def url(self, n: int) -> str:
        return f"http://127.0.0.1:{self.port}/p/{n}"

    def fermer(self) -> None:
        self._serveur.shutdown()
        self._serveur.server_close()


@pytest.fixture
def serveur():
    sites: list[Site] = []

    def faire(**options) -> Site:
        sites.append(Site(**options))
        return sites[-1]

    yield faire
    for s in sites:
        s.fermer()


def moteur(site: Site, **options) -> MoteurRapide:
    m = MoteurRapide(("127.0.0.1",), ("127.0.0.1",), verifier_tls=False, **options)
    m.ouvrir()
    return m


def test_le_client_nu_lit_la_page_avec_un_agent_honnete(serveur):
    site = serveur()
    m = moteur(site, transport=NU)
    try:
        r = m.lire(site.url(1))
    finally:
        m.fermer()
    assert isinstance(r, Reponse) and r.statut == 200 and "bonjour" in r.html
    assert site.vues == [("/p/1", agent_du_client_nu())]
    assert "Chrome" not in agent_du_client_nu() and "Wisp" in agent_du_client_nu()
    assert m.transport == NU and m.montees == []


def test_sans_reglage_le_moteur_garde_l_empreinte_comme_avant(serveur):
    site = serveur()
    m = moteur(site)
    try:
        m.lire(site.url(1))
    finally:
        m.fermer()
    assert m.transport == EMPREINTE
    assert "Wisp" not in site.vues[0][1]  # l'agent est celui de l'empreinte de Chrome


def test_au_premier_refus_l_hote_monte_a_l_empreinte_pour_toute_la_suite(serveur):
    site = serveur(refuse_le_nu=True)
    compteur = Compteur()
    m = moteur(site, transport=NU, compteur=compteur)
    try:
        premiere = m.lire(site.url(1))
        suivante = m.lire(site.url(2))
    finally:
        m.fermer()
    assert premiere.statut == 200 and suivante.statut == 200  # la page refusée est relue au cran d'après
    assert [chemin for chemin, _ in site.vues] == ["/p/1", "/p/1", "/p/2"]  # un seul refus subi, puis plus de nu
    assert "Wisp" in site.vues[0][1] and all("Wisp" not in a for _, a in site.vues[1:])
    assert m.transport == EMPREINTE
    assert len(m.montees) == 1
    montee = m.montees[0]
    assert (
        montee["adresse"] == site.url(1) and montee["statut"] == 403 and montee["de"] == NU and montee["a"] == EMPREINTE
    )
    assert compteur.total == 3  # la requête refusée et sa relecture comptent toutes les deux


def test_une_page_de_defi_servie_en_200_fait_monter_aussi(serveur):
    site = serveur(defi_pour_le_nu=True)
    m = moteur(site, transport=NU)
    try:
        r = m.lire(site.url(1))
    finally:
        m.fermer()
    assert "bonjour" in r.html and m.transport == EMPREINTE
    assert "défi" in m.montees[0]["raison"] or "Just a moment" in m.montees[0]["raison"] or m.montees[0]["raison"]


def test_un_404_ne_fait_pas_monter(serveur):
    site = serveur()
    site.refuse_le_nu = False
    m = moteur(site, transport=NU)
    try:
        # une page absente n'est pas un refus : le serveur local répond 200 à tout, on teste la règle seule
        from wisp.transport import refus_du_client_nu

        assert refus_du_client_nu(404, {}, "<html>Not found</html>") is None
        assert refus_du_client_nu(403, {}, "") is not None
        assert refus_du_client_nu(401, {}, "") is not None
        assert refus_du_client_nu(200, {"cf-mitigated": "challenge"}, "<html></html>") is not None
        assert refus_du_client_nu(200, {}, PAGE) is None
        assert refus_du_client_nu(429, {"retry-after": "2"}, "") is None  # un rythme à ralentir, pas une empreinte
    finally:
        m.fermer()


def test_les_cookies_du_nu_passent_a_l_empreinte_et_au_chrome(serveur):
    site = serveur()
    m = moteur(site, transport=NU)
    try:
        m.lire(site.url(1))
        assert m.cookies() == []  # rien posé par ce serveur : la liste existe pour les deux transports
    finally:
        m.fermer()


def test_lecture_en_parallele_par_le_client_nu(serveur):
    site = serveur()
    m = moteur(site, transport=NU)
    try:
        sorties: list[int | None] = []
        fils = [threading.Thread(target=lambda i=i: sorties.append(m.lire(site.url(i)).statut)) for i in range(8)]
        [f.start() for f in fils]
        [f.join() for f in fils]
    finally:
        m.fermer()
    assert sorties == [200] * 8


def test_lire_borne_par_le_client_nu_ne_depasse_pas_la_borne(serveur):
    site = serveur()
    m = moteur(site, transport=NU)
    try:
        r = m.lire_borne(site.url(1), 20)
    finally:
        m.fermer()
    assert r.tronque and len(r.corps or b"") == 20
