"""Pages de défi ou de refus des grands fournisseurs : reconnues par leurs marqueurs (`blocage.MARQUEURS_DEFI`), et le
profil s'arrête (recommandation `arret`, plan vide, aucun bloc JSON de défi proposé comme données).

Les pages sont écrites à la main d'après les marqueurs documentés ; aucun réseau extérieur (faux site local)."""

from __future__ import annotations

import pytest
from site_factice import SiteFactice
from test_profil import profil_de

from wisp.blocage import MARQUEURS_DEFI, juger
from wisp.plan import dresser_plan

CDISCOUNT = (
    "<html><head><title>Cdiscount</title></head><body><p>Veuillez patienter pendant la vérification de votre "
    "navigateur. Cette page se rechargera automatiquement.</p>"
    "<script>var __blnChallengeStore = {cookie: 'cf_clearance', unregisterServiceWorker: true, "
    "domain: '.cdiscount.com', checkChallengeParams: function(){}};</script>"
    "<script>window.__CF$cv$params = {r: 'abc', t: 'def'};</script></body></html>"
)
CLOUDFLARE_BALISE = (
    '<html><head><title>x</title></head><body><p>Un instant.</p><script src="/cdn-cgi/challenge-platform/h/g/'
    'scripts/jsd/main.js"></script><script>window._cf_chl_opt = {cvId: "3"};</script></body></html>'
)
DATADOME = (
    "<html><head><title>d</title></head><body><p>Vérification.</p>"
    '<script src="https://ct.captcha-delivery.com/c.js"></script></body></html>'
)
DATADOME_DD = (
    "<html><head><title>d</title></head><body><p>Vérification.</p>"
    '<script src="https://js.datadome.co/dd.js"></script><script>document.cookie="datadome=abc"</script>'
    "</body></html>"
)
PERIMETERX = (
    "<html><head><title>p</title></head><body><p>Appuyez.</p>"
    '<script>window._pxAppId = "PX123";</script><div id="px-captcha"></div></body></html>'
)
IMPERVA = (
    "<html><head><title>i</title></head><body><p>Chargement.</p>"
    '<script src="/_Incapsula_Resource?SWJIYLWA=abc"></script><script>document.cookie="incap_ses_1=x"</script>'
    "</body></html>"
)
AMAZON_ROBOT = (
    "<html><head><title>Robot Check</title></head><body><p>Enter the characters you see below</p>"
    '<form action="/errors/validateCaptcha"><input name="field-keywords"></form></body></html>'
)
AMAZON_404 = (
    "<html><head><title>Sorry! Something went wrong!</title></head><body><p>Désolé, une erreur est survenue.</p>"
    '<script src="/errors/validateCaptcha.js"></script></body></html>'
)
# Une vraie page de 404, sans aucun indice de refus.
VRAI_404 = (
    "<html><head><title>Page introuvable</title></head><body><h1>404</h1><p>Cette page n'existe pas.</p></body></html>"
)
# Une page ordinaire qui porte la balise de mesure Cloudflare (sans défi) : jamais un défi.
PAGE_ORDINAIRE = (
    "<html><head><title>Boutique</title></head><body>"
    + "".join(f"<p>Article {i} : un texte de présentation assez long pour peser dans la page.</p>" for i in range(40))
    + '<script src="/cdn-cgi/challenge-platform/scripts/jsd/main.js"></script></body></html>'
)


@pytest.mark.parametrize(
    ("statut", "html", "fournisseur"),
    [
        (200, CDISCOUNT, "cloudflare"),
        (200, CLOUDFLARE_BALISE, "cloudflare"),
        (200, DATADOME, "datadome"),
        (200, DATADOME_DD, "datadome"),
        (200, PERIMETERX, "perimeterx"),
        (200, IMPERVA, "imperva"),
        (200, AMAZON_ROBOT, "amazon"),
        (404, AMAZON_404, "amazon"),
    ],
)
def test_une_page_de_defi_des_grands_fournisseurs_est_reconnue(statut, html, fournisseur):
    verdict = juger(statut, {}, html)
    assert verdict.etat in ("defi", "bloque"), verdict
    assert verdict.fournisseur == fournisseur, verdict


def test_la_page_cdiscount_est_un_defi_meme_en_200():
    verdict = juger(200, {"cf-ray": "8a1b2c-CDG"}, CDISCOUNT)
    assert verdict.etat == "defi" and verdict.fournisseur == "cloudflare"


def test_un_404_avec_indice_de_refus_est_dit_refus_possible():
    verdict = juger(404, {}, AMAZON_404)
    assert "refus possible" in verdict.motif


def test_un_vrai_404_reste_un_vrai_404():
    assert juger(404, {}, VRAI_404).etat == "ok"


def test_une_page_ordinaire_avec_la_balise_de_mesure_n_est_pas_un_defi():
    assert juger(200, {}, PAGE_ORDINAIRE).etat == "ok"


# Une grande page de contenu (200, comme fr.indeed.com : 827,9 Ko) qui porte un jeton ou un script `cf-chl` passif.
PAGE_RICHE_AVEC_CF_CHL = (
    "<html><head><title>Offres d'emploi</title>"
    '<script>window.cf_chl_prog = "x"; var jeton = "cf-chl-widget-ab12";</script></head><body>'
    + "".join(
        f"<article><h2>Offre {i}</h2><p>Un descriptif de poste assez long pour peser dans la page ({i}).</p></article>"
        for i in range(400)
    )
    + '<input type="hidden" name="cf-chl-widget-ab12_response"></body></html>'
)


def test_un_jeton_cf_chl_passif_sur_une_grande_page_de_contenu_n_est_pas_un_defi():
    assert len(PAGE_RICHE_AVEC_CF_CHL) > 40_000
    assert juger(200, {}, PAGE_RICHE_AVEC_CF_CHL).etat == "ok"


def test_un_jeton_cf_chl_sur_une_vraie_page_de_defi_reste_un_defi():
    court = (
        "<html><head><title>x</title></head><body><p>Un instant, vérification en cours.</p>"
        '<script>window.cf_chl_prog = "x"; var jeton = "cf-chl-widget-ab12";</script></body></html>'
    )
    assert juger(200, {}, court).etat == "defi"
    assert juger(403, {}, PAGE_RICHE_AVEC_CF_CHL).etat == "defi"  # un refus (403) garde le jeton comme signe


def test_la_table_est_datee_et_chaque_marqueur_a_un_fournisseur():
    assert MARQUEURS_DEFI.date and MARQUEURS_DEFI.fortes and MARQUEURS_DEFI.faibles
    for fournisseur, _motif, _expression in (*MARQUEURS_DEFI.fortes, *MARQUEURS_DEFI.faibles):
        assert fournisseur


@pytest.fixture
def site():
    with SiteFactice() as s:
        yield s


DEFIS = [(200, CDISCOUNT), (200, DATADOME_DD)]


@pytest.mark.parametrize(("statut", "html"), DEFIS)
def test_le_profil_recommande_chrome_sur_un_defi_par_defaut(site, monkeypatch, statut, html):
    """D-137 : le passage par Chrome est le défaut ; le plan essaie M7 puis M8, jamais un bloc JSON du défi."""
    monkeypatch.setattr(SiteFactice, "page_profil", staticmethod(lambda nom: (statut, html, {})))
    profil = profil_de(site, "/profil/defi")
    assert profil.recommandation == "navigateur", profil.raison
    assert profil.bloc is None
    assert [e.methode.value for e in dresser_plan(profil)] == ["M7", "M8"]


@pytest.mark.parametrize(("statut", "html"), [*DEFIS, (404, AMAZON_404)])
def test_le_profil_s_arrete_sur_un_defi_avec_defis_non_et_nomme_l_option(site, monkeypatch, statut, html):
    monkeypatch.setattr(SiteFactice, "page_profil", staticmethod(lambda nom: (statut, html, {})))
    profil = profil_de(site, "/profil/defi", resoudre_defis=False)
    assert profil.recommandation == "arret", profil.raison
    assert profil.bloc is None
    assert dresser_plan(profil) == []


@pytest.mark.parametrize(("statut", "html"), DEFIS)
def test_le_message_d_arret_d_un_defi_nomme_l_option(site, monkeypatch, statut, html):
    monkeypatch.setattr(SiteFactice, "page_profil", staticmethod(lambda nom: (statut, html, {})))
    profil = profil_de(site, "/profil/defi", resoudre_defis=False)
    assert "--defis oui" in profil.raison and "--defis non" in profil.raison


def test_le_profil_ne_propose_pas_le_bloc_json_du_defi(site, monkeypatch):
    monkeypatch.setattr(SiteFactice, "page_profil", staticmethod(lambda nom: (200, CDISCOUNT, {})))
    profil = profil_de(site, "/profil/defi")
    assert profil.bloc is None


def test_le_profil_d_un_vrai_404_dit_pas_une_page_lisible(site, monkeypatch):
    monkeypatch.setattr(SiteFactice, "page_profil", staticmethod(lambda nom: (404, VRAI_404, {})))
    profil = profil_de(site, "/profil/absent")
    assert profil.recommandation == "arret" and "refus" not in profil.raison
