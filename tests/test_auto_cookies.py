"""Moteur `auto` : un seul visiteur d'un cran à l'autre, donc les cookies suivent.

Un site qui pose un cookie en refusant la première visite et refuse qui l'ignore : le cran HTTP garde et renvoie ce
cookie (par hôte, le temps de la passe), et la montée au navigateur le lui passe, sans quoi le navigateur arrive comme
un second visiteur sans cookie et le site voit « cookies de session jamais renvoyés ».
Les moteurs `http` et `navigateur` choisis à la main ne changent pas.
"""

from __future__ import annotations

import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from test_escalade import BLOCAGE_CLOUDFLARE, BONNE, Cran, lire

from wisp.escalade import MoteurAuto
from wisp.rapide import MoteurRapide


class SiteACookie:
    """`/a` : sans le cookie `sid` → 403 et `Set-Cookie: sid=…` ; avec → 200 (une annonce). Garde le cookie vu."""

    def __init__(self) -> None:
        self.cookies_vus: list[str | None] = []
        site = self

        class Gestionnaire(BaseHTTPRequestHandler):
            def do_GET(self) -> None:  # noqa: N802 — nom imposé par http.server
                cookie = self.headers.get("Cookie")
                site.cookies_vus.append(cookie)
                accepte = bool(cookie and "sid=abc" in cookie)
                corps = (BONNE if accepte else "<html><body>Refusé</body></html>").encode()
                self.send_response(200 if accepte else 403)
                if not accepte:
                    # Refus signé (signe de protection en en-tête) : la montée reste (plafond 6) — un 403 muet ne
                    # monterait plus, et le navigateur ne serait jamais lancé.
                    self.send_header("Set-Cookie", "sid=abc; Path=/")
                    self.send_header("cf-ray", "abc")
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(corps)))
                self.end_headers()
                self.wfile.write(corps)

            def log_message(self, *_args) -> None:  # aucun bruit dans la sortie des tests
                pass

        self._serveur = ThreadingHTTPServer(("127.0.0.1", 0), Gestionnaire)
        self.port = self._serveur.server_address[1]
        threading.Thread(target=self._serveur.serve_forever, daemon=True).start()

    def adresse(self, hote: str = "127.0.0.1", chemin: str = "/a") -> str:
        return f"http://{hote}:{self.port}{chemin}"

    def arreter(self) -> None:
        self._serveur.shutdown()
        self._serveur.server_close()


@pytest.fixture
def site():
    s = SiteACookie()
    yield s
    s.arreter()


def rapide() -> MoteurRapide:
    return MoteurRapide(("*",), ("127.0.0.1", "localhost"))


def test_le_cran_http_renvoie_le_cookie_que_le_site_a_pose(site):
    moteur = rapide()
    try:
        assert moteur.lire(site.adresse()).statut == 403
        assert moteur.lire(site.adresse()).statut == 200
    finally:
        moteur.fermer()
    assert site.cookies_vus == [None, "sid=abc"]


def test_le_cookie_reste_a_son_hote(site):
    moteur = rapide()
    try:
        moteur.lire(site.adresse("127.0.0.1"))
        assert moteur.lire(site.adresse("localhost")).statut == 403  # un autre hôte : pas le cookie du premier
    finally:
        moteur.fermer()
    assert site.cookies_vus == [None, None]


def test_le_cran_http_donne_ses_cookies_pour_le_navigateur(site):
    moteur = rapide()
    try:
        assert moteur.cookies() == []  # avant toute lecture : rien
        moteur.lire(site.adresse())
        [cookie] = moteur.cookies()
    finally:
        moteur.fermer()
    assert (cookie["name"], cookie["value"], cookie["domain"], cookie["path"]) == ("sid", "abc", "127.0.0.1", "/")


class CranAvecCookies(Cran):
    """Un faux cran HTTP qui a des cookies à donner, ou un faux navigateur qui les reçoit."""

    def __init__(self, nom, reponses, cookies=()):
        super().__init__(nom, reponses)
        self._cookies, self.recus = list(cookies), None

    def cookies(self):
        return list(self._cookies)

    def recevoir_cookies(self, cookies):
        self.recus = list(cookies)


COOKIE = {"name": "sid", "value": "abc", "domain": "exemple.test", "path": "/", "secure": False}


def auto_de(rapide_, navigateur):
    return MoteurAuto([(c.nom, (lambda c=c: c)) for c in (rapide_, navigateur)], attendu_de=lambda a: [".annonce"])


def test_la_montee_passe_les_cookies_du_cran_http_au_navigateur():
    http = CranAvecCookies("rapide", [(403, BLOCAGE_CLOUDFLARE)], [COOKIE])
    nav = CranAvecCookies("navigateur", [(200, BONNE)])
    [reponse] = lire(auto_de(http, nav), "http://exemple.test/a")
    assert reponse.html == BONNE
    assert nav.recus == [COOKIE]
    assert http.ferme  # lus AVANT la fermeture du cran HTTP


def test_sans_cookie_le_navigateur_ne_recoit_rien():
    http = CranAvecCookies("rapide", [(403, BLOCAGE_CLOUDFLARE)])
    nav = CranAvecCookies("navigateur", [(200, BONNE)])
    lire(auto_de(http, nav), "http://exemple.test/a")
    assert nav.recus is None  # rien à verser : le navigateur n'est pas appelé


def test_un_cran_qui_ne_sait_pas_recevoir_de_cookies_ne_casse_rien():
    http = CranAvecCookies("rapide", [(403, BLOCAGE_CLOUDFLARE)], [COOKIE])
    nav = Cran("navigateur", [(200, BONNE)])  # sans `recevoir_cookies`
    [reponse] = lire(auto_de(http, nav), "http://exemple.test/a")
    assert reponse.html == BONNE


def test_le_cran_identite_ne_recoit_pas_les_cookies_du_cran_http():
    """Un profil persistant garde son propre visiteur : on n'y verse pas les cookies d'un client jetable."""
    http = CranAvecCookies("rapide", [(403, BLOCAGE_CLOUDFLARE)], [COOKIE])
    identite = CranAvecCookies("navigateur-identite", [(200, BONNE)])
    lire(auto_de(http, identite), "http://exemple.test/a")
    assert identite.recus is None


@pytest.mark.integration
def test_un_vrai_chrome_arrive_avec_le_cookie_du_cran_http(site):
    """De bout en bout : cran HTTP refusé (403 + cookie), montée, le vrai Chrome présente le cookie dès sa première
    requête et lit la page. Sans le passage des cookies, Chrome reçoit un second 403."""
    from wisp.escalade import moteur_auto_de
    from wisp.recettes import lire_texte
    from wisp.reglages import Reglages

    adresse = site.adresse()
    texte = (
        "recette: 1\nnom: essai\nmoteur: auto\nautorisation: accord écrit de Exemple SA le 01/01/2026\n"
        f"hotes: [127.0.0.1]\ndepart: [{{url: '{adresse}', type: p}}]\n"
        "pages: {p: {url: '^/a$', requis: '.annonce'}}\n"
    )
    moteur = moteur_auto_de(lire_texte(texte), Reglages(hotes_autorises=("*",)))
    try:
        reponse = moteur.lire(adresse)
    finally:
        moteur.fermer()
    assert reponse.statut == 200 and "annonce" in reponse.html
    assert site.cookies_vus[0] is None  # le cran HTTP, premier visiteur
    assert site.cookies_vus[1] == "sid=abc"  # Chrome : le même visiteur, dès sa première requête
