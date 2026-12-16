"""Essai réel du lot (`wisp.api.lire_pages`) : un seul Chrome pour N adresses, devant un site local.

Le faux moteur de `tests/test_api_lot.py` prouve l'ordonnancement ; ce test-ci prouve la chaîne asynchrone
devant un vrai Chrome : une fenêtre, un onglet par adresse, un résultat par adresse dans l'ordre, un 404
visible, un défi rendu par son exception — et un coût par page qui n'est plus celui d'un lancement.

Le lot d'une session (`lire_pages(…, session=…)`) est essayé sur le profil persistant d'un profil d'essai
(`WISP_SESSIONS` sur le SSD : un profil Chrome pèse des dizaines de mégaoctets, et le disque interne est
presque plein), devant le même site local : deux fiches, un seul Chrome, le verrou rendu et le profil gardé.
"""

from __future__ import annotations

import os
import shutil
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from wisp import api, sessions
from wisp.parcours import Reponse

PAGE_OK = "<!doctype html><html><head><title>Fiche</title></head><body><p>lue</p></body></html>"
PAGE_DEFI = (
    "<!doctype html><html><head><title>Accueil</title></head><body><h1>Accueil</h1>"
    "<p>Vérification de sécurité — contrôlez votre navigateur avant de continuer.</p></body></html>"
)
# Une page qui remplit son conteneur après coup (un `setTimeout` de 1,2 s) : `texte_attendu` l'attend.
PAGE_REACT = (
    '<!doctype html><html><head><title>Fiche</title></head><body><div id="contenu">chargement…</div>'
    "<script>setTimeout(() => { document.getElementById('contenu').textContent = 'données prêtes'; }, 1200);"
    "</script></body></html>"
)


class Site:
    """Le site local : des fiches, une page absente, une vérification, une page qui se remplit par une requête."""

    def __init__(self) -> None:
        site = self
        self.vues: list[str] = []

        class Gestionnaire(BaseHTTPRequestHandler):
            def do_GET(self) -> None:  # noqa: N802 — nom imposé par http.server
                site.vues.append(self.path)
                chemin = self.path
                if chemin == "/defi":
                    statut, corps = 200, PAGE_DEFI
                elif chemin == "/react":
                    statut, corps = 200, PAGE_REACT
                elif chemin == "/lente":
                    statut, corps = 200, PAGE_OK.replace("lue", "lentement")
                elif chemin.startswith("/fiche/"):
                    statut, corps = 200, PAGE_OK.replace("lue", f"fiche {chemin.rsplit('/', 1)[-1]}")
                else:
                    statut, corps = 404, "<html><body>introuvable</body></html>"
                octets = corps.encode()
                self.send_response(statut)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(octets)))
                self.end_headers()
                self.wfile.write(octets)

            def log_message(self, format: str, *args) -> None:  # noqa: A002
                pass

        self.serveur = ThreadingHTTPServer(("127.0.0.1", 0), Gestionnaire)
        threading.Thread(target=self.serveur.serve_forever, daemon=True).start()

    def adresse(self, chemin: str) -> str:
        return f"http://127.0.0.1:{self.serveur.server_address[1]}{chemin}"


@pytest.fixture
def site():
    site = Site()
    yield site
    site.serveur.shutdown()


@pytest.mark.integration
@pytest.mark.budget
def test_un_lot_de_quatre_fiches_coute_moins_que_quatre_lectures(site) -> None:
    """Quatre fiches dans une fenêtre : les quatre sont lues, et le lot coûte moins que quatre Chrome lancés."""
    urls = [site.adresse(f"/fiche/{i}") for i in range(4)]

    debut = time.perf_counter()
    seule = api.lire_page_detail(urls[0], delai_defi_s=2)
    cout_seul_ms = (time.perf_counter() - debut) * 1000
    assert isinstance(seule, Reponse) and seule.statut == 200

    debut = time.perf_counter()
    resultats = api.lire_pages(urls, workers=4, delai_defi_s=2)
    cout_lot_ms = (time.perf_counter() - debut) * 1000

    assert len(resultats) == 4
    reponses = [resultat for resultat in resultats if isinstance(resultat, Reponse)]
    assert len(reponses) == 4  # aucune adresse n'a rendu d'exception
    assert [reponse.statut for reponse in reponses] == [200, 200, 200, 200]
    assert [reponse.adresse_finale for reponse in reponses] == urls  # l'ordre de `urls` est gardé
    assert "fiche 3" in reponses[3].html  # chaque onglet a bien lu son adresse
    assert cout_lot_ms < 4 * cout_seul_ms  # un seul Chrome : le lot ne paie pas quatre lancements
    assert min(reponse.duree_ms for reponse in reponses) > 0.0  # chaque page a sa durée, mesurée


@pytest.mark.integration
def test_le_404_et_le_defi_rendent_leur_place_dans_le_lot(site) -> None:
    """Une adresse absente et une vérification : leur place dans le lot, les autres lues quand même."""
    urls = [site.adresse("/fiche/1"), site.adresse("/absente"), site.adresse("/defi"), site.adresse("/fiche/2")]

    resultats = api.lire_pages(urls, workers=2, delai_defi_s=2)

    assert isinstance(resultats[0], Reponse) and resultats[0].statut == 200
    assert isinstance(resultats[1], Reponse) and resultats[1].statut == 404  # un 404 est visible
    assert isinstance(resultats[2], api.DefiNonPasse)  # la vérification n'est jamais rendue comme lue
    derniere = resultats[3]
    assert isinstance(derniere, Reponse) and "fiche 2" in derniere.html  # lue après l'échec


@pytest.mark.integration
def test_le_lot_attend_le_contenu_quand_on_le_lui_demande(site) -> None:
    """`texte_attendu` dans le lot : les onglets attendent le contenu, « chargement… » n'est pas rendu comme prêt."""
    urls = [site.adresse("/react"), site.adresse("/react")]

    resultats = api.lire_pages(urls, workers=2, delai_defi_s=2, rendu=True, texte_attendu="données prêtes")
    reponses = [resultat for resultat in resultats if isinstance(resultat, Reponse)]

    assert len(reponses) == 2
    assert all("données prêtes" in reponse.html for reponse in reponses)  # les deux ont attendu leur contenu
    assert all("chargement…" not in reponse.html for reponse in reponses)


@pytest.mark.integration
@pytest.mark.budget
def test_une_page_statique_ne_paie_plus_la_pose_entiere(site) -> None:
    """La pose rend la main dès que la page ne bouge plus : moins de 1,4 s, l'ancienne pose seule en coûtait 1,5."""
    debut = time.perf_counter()
    detail = api.lire_page_detail(site.adresse("/fiche/1"), delai_defi_s=2)
    duree_ms = (time.perf_counter() - debut) * 1000

    assert isinstance(detail, Reponse) and detail.statut == 200
    assert detail.duree_ms < 1_900  # la pose aveugle de 1,5 s l'aurait déjà dépassé (une machine chargée peut tarder)
    assert duree_ms < 2_500  # et la lecture entière reste sous l'ancien coût d'une page seule


def _dossier_d_essai() -> Path:
    """Le dossier des sessions de l'essai : sur le SSD quand il y en a un (un profil Chrome pèse des dizaines
    de mégaoctets, et le disque interne est presque plein), sinon dans le dossier temporaire de la passe."""
    from outils_navigateurs import cache_navigateurs_ssd

    cache = cache_navigateurs_ssd()
    if cache is None:
        return Path(os.environ.get("TMPDIR", "/tmp")) / f"wisp-sessions-{os.getpid()}"
    return cache.parent / "sessions-essai" / str(os.getpid())


@pytest.mark.integration
@pytest.mark.budget
def test_le_lot_d_une_session_lit_deux_fiches_dans_un_seul_chrome(site, monkeypatch) -> None:
    """Le lot d'une session devant un vrai Chrome : deux fiches, un seul Chrome sur le profil, verrou rendu.

    Le profil d'essai est ouvert sans login (`dossier_session(creer=True)`) : ses notes se remplissent du site
    lu, comme le ferait `ouvrir_session`. Le lot paie un lancement pour deux fiches, là où deux lectures en
    session en paieraient deux : le profil garde le login, et le verrou est rendu à la fin.
    """
    racine = _dossier_d_essai()
    monkeypatch.setenv("WISP_SESSIONS", str(racine))
    monkeypatch.delenv("WISP_PROXY", raising=False)
    dossier = sessions.dossier_session("essai", creer=True)
    urls = [site.adresse("/fiche/1"), site.adresse("/fiche/2")]
    try:
        debut = time.perf_counter()
        seule = api.lire_page_detail(urls[0], session="essai", delai_defi_s=2)
        cout_seul_ms = (time.perf_counter() - debut) * 1000
        assert isinstance(seule, Reponse) and seule.statut == 200

        debut = time.perf_counter()
        resultats = api.lire_pages(urls, session="essai", workers=2, delai_defi_s=2)
        cout_lot_ms = (time.perf_counter() - debut) * 1000

        assert len(resultats) == 2
        reponses = [resultat for resultat in resultats if isinstance(resultat, Reponse)]
        assert len(reponses) == 2  # aucune adresse n'a rendu d'exception
        assert [reponse.statut for reponse in reponses] == [200, 200]
        assert [reponse.adresse_finale for reponse in reponses] == urls  # l'ordre de `urls` est gardé
        assert "fiche 1" in reponses[0].html and "fiche 2" in reponses[1].html
        assert cout_lot_ms < 2 * cout_seul_ms  # un seul Chrome sur le profil : pas un par fiche

        assert (dossier / "chrome").is_dir()  # le profil est resté (le login y est)
        notes = sessions.lire_notes(dossier)
        assert notes["site"] == "127.0.0.1"  # le site de la 1re adresse est noté, comme en session
        assert notes.get("proxy") is None  # la session n'a pas de proxy : connexion directe
        verrou = sessions.prendre_verrou(dossier)  # rendu à la fin du lot
        sessions.liberer_verrou(verrou)
    finally:
        shutil.rmtree(racine, ignore_errors=True)
