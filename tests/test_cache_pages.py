"""Débit : la mémoire des pages (`wisp.requetes`) et son branchement dans le moteur rapide, sur un serveur local qui
compte les requêtes."""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from wisp.parcours import Reponse
from wisp.rapide import MoteurRapide
from wisp.requetes import CachePages, Compteur


def test_le_cache_ne_garde_que_les_200_et_oublie_apres_la_duree():
    t = [0.0]
    cache = CachePages(duree_s=10, horloge=lambda: t[0])
    ok, erreur = Reponse(200, "http://a/", "x", 1.0), Reponse(503, "http://a/e", "", 1.0)
    cache.garder(CachePages.cle("GET", "http://a/"), ok)
    cache.garder(CachePages.cle("GET", "http://a/e"), erreur)
    assert cache.prendre(CachePages.cle("GET", "http://a/")) is ok
    assert cache.prendre(CachePages.cle("GET", "http://a/e")) is None
    t[0] = 10.0
    assert cache.prendre(CachePages.cle("GET", "http://a/")) is None


def test_la_cle_distingue_la_methode_le_corps_et_la_borne():
    cles = {
        CachePages.cle("GET", "http://a/"),
        CachePages.cle("POST", "http://a/", {"page": 1}),
        CachePages.cle("POST", "http://a/", {"page": 2}),
        CachePages.cle("GET", "http://a/", None, 1000),
    }
    assert len(cles) == 4


def test_le_compteur_donne_les_etapes_dans_l_ordre():
    c = Compteur()
    c.envoyee("robots.txt")
    c.passer_a("profil")
    c.envoyee()
    c.passer_a("récolte")
    c.envoyee()
    c.evitee()
    assert c.par_etape() == {"robots.txt": 1, "profil": 1, "essai": 0, "récolte": 1}
    assert (
        c.ligne() == "robots.txt 1 · profil 1 · essai 0 · récolte 1 — 3 au total, 1 évitée(s) par la mémoire des pages"
    )


@pytest.fixture
def serveur():
    vues: list[tuple[str, str, str]] = []

    class H(BaseHTTPRequestHandler):
        def _repondre(self, methode):
            longueur = int(self.headers.get("Content-Length") or 0)
            corps = self.rfile.read(longueur).decode() if longueur else ""
            vues.append((methode, self.path, corps))
            statut = 503 if self.path == "/panne" else 200
            octets = b'{"ok": 1}'
            self.send_response(statut)
            self.send_header("Content-Length", str(len(octets)))
            self.end_headers()
            self.wfile.write(octets)

        def do_GET(self):  # noqa: N802
            self._repondre("GET")

        def do_POST(self):  # noqa: N802
            self._repondre("POST")

        def log_message(self, *_):
            pass

    http = ThreadingHTTPServer(("127.0.0.1", 0), H)
    fil = threading.Thread(target=http.serve_forever, daemon=True)
    fil.start()
    yield f"http://127.0.0.1:{http.server_address[1]}", vues
    http.shutdown()
    http.server_close()


def moteur_de(compteur):
    m = MoteurRapide(("*",), ("127.0.0.1",), verifier_tls=False, cache=CachePages(), compteur=compteur)
    m.ouvrir()
    return m


def test_une_page_lue_deux_fois_n_est_demandee_qu_une_fois(serveur):
    racine, vues = serveur
    compteur = Compteur()
    m = moteur_de(compteur)
    try:
        premiere, seconde = m.lire(f"{racine}/p"), m.lire(f"{racine}/p")
    finally:
        m.fermer()
    assert premiere is seconde and premiere.statut == 200
    assert vues == [("GET", "/p", "")]
    assert (compteur.total, compteur.total_evitees) == (1, 1)


def test_un_post_de_corps_different_est_redemande_un_post_identique_non(serveur):
    racine, vues = serveur
    m = moteur_de(Compteur())
    try:
        m.lire(f"{racine}/api", corps_post={"page": 1})
        m.lire(f"{racine}/api", corps_post={"page": 1})
        m.lire(f"{racine}/api", corps_post={"page": 2})
    finally:
        m.fermer()
    assert [(v[0], json.loads(v[2])) for v in vues] == [("POST", {"page": 1}), ("POST", {"page": 2})]


def test_une_erreur_est_redemandee_et_une_lecture_conditionnelle_passe_toujours(serveur):
    racine, vues = serveur
    m = moteur_de(Compteur())
    try:
        m.lire(f"{racine}/panne")
        m.lire(f"{racine}/panne")
        m.lire(f"{racine}/p")
        m.lire(f"{racine}/p", {"If-None-Match": "x"})
    finally:
        m.fermer()
    assert [v[1] for v in vues] == ["/panne", "/panne", "/p", "/p"]


def test_une_session_ouverte_n_est_pas_rouverte_et_une_seule_connexion_sert_toutes_les_lectures(serveur):
    racine, _ = serveur
    m = moteur_de(Compteur())
    session = m.session
    m.ouvrir()
    try:
        assert m.session is session
    finally:
        m.fermer()


# ── l'identité locale lue une fois sur la machine ──────────────────────────────────────────────────


def test_la_lecture_de_la_machine_est_gardee_sur_disque(monkeypatch, tmp_path):
    from wisp import entetes_locaux

    exe = tmp_path / "chrome"
    exe.write_text("x", encoding="utf-8")
    monkeypatch.setattr(entetes_locaux, "_executable_local", lambda systeme: str(exe))
    appels = []
    monkeypatch.setattr(
        entetes_locaux, "_sortie_version_locale", lambda s: appels.append("version") or "Google Chrome 158.0.1.2"
    )
    monkeypatch.setattr(entetes_locaux, "_langue_de_la_machine", lambda s: appels.append("langue") or "fr_FR")
    premiere = entetes_locaux.entetes_du_chrome_local(systeme="Darwin")
    seconde = entetes_locaux.entetes_du_chrome_local(systeme="Darwin")
    assert premiere == seconde and premiere["User-Agent"].count("Chrome/158") == 1
    assert appels == ["version", "langue"]  # la seconde lecture n'a lancé aucun sous-processus
    exe.write_text("chrome mis à jour", encoding="utf-8")  # le binaire change : la machine est relue
    entetes_locaux.entetes_du_chrome_local(systeme="Darwin")
    assert appels == ["version", "langue", "version", "langue"]


def test_chaque_fil_de_lecture_a_sa_session_et_le_fil_principal_garde_la_sienne(serveur):
    racine, vues = serveur
    m = moteur_de(Compteur())
    principale = m.session
    vues_des_fils: dict[str, object] = {}

    def lire(nom):
        vues_des_fils[nom] = m._session_du_fil()
        assert m.lire(f"{racine}/{nom}").statut == 200

    fils = [threading.Thread(target=lire, args=(f"p{i}",)) for i in range(3)]
    for f in fils:
        f.start()
    for f in fils:
        f.join()
    try:
        assert m._session_du_fil() is principale
        assert len({id(s) for s in vues_des_fils.values()}) == 3 and principale not in vues_des_fils.values()
        assert sorted(v[1] for v in vues) == ["/p0", "/p1", "/p2"]
    finally:
        m.fermer()
    assert m._sessions_des_fils == [] and m._session is None
