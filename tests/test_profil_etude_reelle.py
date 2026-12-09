"""Défaut 5 de l'étude réelle : `wisp profiler` (1) ne recommande plus HTTP sur la coquille d'une SPA, (2) suit un
301/308 interne (même hôte, borné, `robots.txt` appliqué à chaque saut) et jamais vers un autre hôte, (3) ne demande
plus le sitemap après un refus ou un défi. Pages écrites à la main d'après le mécanisme observé."""

from __future__ import annotations

import pytest
from site_factice import SiteFactice

from wisp.parcours import MoteurDriver  # noqa: F401 — garde l'import du paquet identique aux autres tests de profil
from wisp.profil import Profil, profiler
from wisp.rapide import MoteurRapide
from wisp.robots_lecteur import LecteurRobots

BANDEAU = "Nous utilisons des cookies pour améliorer votre expérience sur le site. " * 5
COQUILLE = (
    "<html><head><title>Annonces</title></head><body><header>Bienvenue</header><div id='app-shell'><p>"
    + BANDEAU
    + "</p></div>"
    + "".join(f'<script src="/bundle-{i}.js"></script>' for i in range(6))
    + "<script>/* "
    + "configuration " * 900
    + " */</script></body></html>"
)


@pytest.fixture
def site():
    with SiteFactice() as s:
        yield s


def profil_de(site: SiteFactice, chemin: str, **options) -> Profil:
    moteur = MoteurRapide(("127.0.0.1",), ("127.0.0.1",), verifier_tls=False)
    moteur.ouvrir()
    try:
        lecteur = LecteurRobots(["127.0.0.1"], verifier_tls=False, sans_cache=True)
        return profiler(f"{site.racine}{chemin}", moteur.lire, lecteur_robots=lecteur, respecter_robots=True, **options)
    finally:
        moteur.fermer()


def test_la_coquille_d_une_spa_avec_un_bandeau_n_est_pas_recommandee_en_http(site, monkeypatch):
    monkeypatch.setattr(SiteFactice, "page_profil", staticmethod(lambda nom: (200, COQUILLE, {})))
    profil = profil_de(site, "/profil/coquille")
    assert profil.js.texte_visible >= 200  # le bandeau dépasse le seuil du texte pauvre : c'est le cas observé
    assert profil.recommandation == "navigateur", profil.raison
    assert "JavaScript" in profil.raison


def test_une_page_lisible_reste_recommandee_en_http(site):
    assert profil_de(site, "/profil/texte").recommandation == "http"


@pytest.mark.parametrize("statut", [301, 308])
def test_un_saut_interne_permanent_est_suivi(site, monkeypatch, statut):
    original = SiteFactice.page_profil

    def page(nom):
        if nom == "deplace":
            return statut, "", {"Location": "/profil/texte"}
        return original(nom)

    monkeypatch.setattr(SiteFactice, "page_profil", staticmethod(page))
    profil = profil_de(site, "/profil/deplace")
    assert profil.recommandation == "http", profil.raison
    assert profil.page.statut == 200 and profil.page.adresse_finale.endswith("/profil/texte")
    assert site.requetes == ["/robots.txt", "/profil/deplace", "/profil/texte"] and profil.requetes == 3


def test_un_saut_interne_que_robots_interdit_n_est_pas_demande(monkeypatch):
    original = SiteFactice.page_profil

    def page(nom):
        return (301, "", {"Location": "/prive/texte"}) if nom == "deplace" else original(nom)

    monkeypatch.setattr(SiteFactice, "page_profil", staticmethod(page))
    with SiteFactice(robots="User-agent: *\nDisallow: /prive\n") as site:
        profil = profil_de(site, "/profil/deplace")
    assert profil.recommandation == "arret" and "robots.txt" in profil.raison
    assert site.requetes == ["/robots.txt", "/profil/deplace"]


def test_un_saut_vers_une_autre_origine_lit_le_robots_de_l_origine_d_arrivee(monkeypatch):
    """Même hôte, autre port (comme http vers https) : le robots.txt de l'arrivée s'applique, pas celui du départ."""
    original = SiteFactice.page_profil
    with SiteFactice(robots="User-agent: *\nDisallow: /prive\n") as arrivee, SiteFactice() as depart:

        def page(nom):
            if nom == "deplace":
                return 301, "", {"Location": f"{arrivee.racine}/prive/texte"}
            return original(nom)

        monkeypatch.setattr(SiteFactice, "page_profil", staticmethod(page))
        profil = profil_de(depart, "/profil/deplace")
    assert depart.requetes == ["/robots.txt", "/profil/deplace"]
    assert arrivee.requetes == ["/robots.txt"]  # le fichier d'arrivée est lu ; /prive/texte n'est jamais demandé
    assert profil.recommandation == "arret" and "robots.txt" in profil.raison


def test_une_redirection_vers_un_autre_hote_n_est_jamais_suivie(site, monkeypatch):
    original = SiteFactice.page_profil

    def page(nom):
        if nom == "deplace":
            return 301, "", {"Location": f"http://autre.localhost:{site.port}/profil/texte"}
        return original(nom)

    monkeypatch.setattr(SiteFactice, "page_profil", staticmethod(page))
    profil = profil_de(site, "/profil/deplace")
    assert profil.recommandation == "arret" and profil.page.statut == 301
    assert site.requetes == ["/robots.txt", "/profil/deplace"]


def test_les_sauts_internes_sont_bornes(site, monkeypatch):
    def page(nom):
        return 301, "", {"Location": "/profil/boucle"}

    monkeypatch.setattr(SiteFactice, "page_profil", staticmethod(page))
    profil = profil_de(site, "/profil/boucle")
    assert profil.recommandation == "arret" and profil.page.statut == 301
    assert len(site.requetes) <= 1 + 4  # robots.txt, la page, puis trois sauts au plus


def test_apres_un_403_de_defi_le_sitemap_n_est_pas_demande(site, monkeypatch):
    site.robots = f"User-agent: *\nAllow: /\nSitemap: {site.racine}/sitemap.xml\n"
    page = "<html><head><title>Vérification</title></head><body><p>Veuillez patienter.</p>"
    page += '<script src="https://x.captcha-delivery.com/c.js"></script></body></html>'
    monkeypatch.setattr(SiteFactice, "page_profil", staticmethod(lambda nom: (403, page, {})))
    profil = profil_de(site, "/profil/defi403")
    assert profil.recommandation == "navigateur" and profil.page.verdict == "defi"  # Chrome par défaut
    assert profil.sitemap is None
    assert "/sitemap.xml" not in site.requetes


def test_un_saut_interne_met_a_jour_l_adresse_du_profil(site, monkeypatch):
    original = SiteFactice.page_profil

    def page(nom):
        if nom == "deplace":
            return 301, "", {"Location": "/profil/texte"}
        return original(nom)

    monkeypatch.setattr(SiteFactice, "page_profil", staticmethod(page))
    profil = profil_de(site, "/profil/deplace")
    assert profil.page is not None and profil.page.statut == 200
    assert profil.adresse == f"{site.racine}/profil/texte"
