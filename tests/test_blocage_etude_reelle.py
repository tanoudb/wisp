"""Défauts 2 et 3 de l'étude réelle : un 429 Kasada est un défi, un script de protection passif sur une page pleine n'en
est pas un. Pages écrites à la main d'après le mécanisme observé (aucun contenu de site réel)."""

from __future__ import annotations

import time

import pytest
from site_factice import SiteFactice

from wisp import DriverWisp
from wisp.blocage import juger
from wisp.parcours import MoteurDriver
from wisp.sentinelle import detecter_defi


@pytest.fixture
def site():
    with SiteFactice() as s:
        yield s


PAGE_PLEINE = (
    "<html><body><main>"
    + "".join(f"<article><h2>Fiche {i}</h2><p>Texte {i}</p></article>" for i in range(80))
    + "</main>"
)


def test_un_429_avec_l_entete_kasada_est_un_defi_qui_fait_monter():
    verdict = juger(429, {"x-kpsdk-ct": "0abc"}, "")
    assert verdict.etat == "defi" and verdict.fournisseur == "kasada"
    assert verdict.escalade


def test_un_429_ordinaire_reste_une_limite_qui_ne_monte_pas():
    verdict = juger(429, {"retry-after": "5"}, "")
    assert verdict.etat == "limite" and not verdict.escalade


def test_script_aws_waf_passif_sur_une_page_pleine_n_est_pas_un_defi():
    html = (
        PAGE_PLEINE
        + '<script src="https://x.edge.sdk.awswaf.com/x/challenge.js"></script><script>AwsWafIntegration.saveReferrer();</script></body></html>'
    )
    assert juger(200, {}, html).etat == "ok"


def test_script_aws_waf_sur_une_page_courte_reste_un_defi():
    html = '<html><body><script>window.gokuProps={"key":"k"};</script><script src="https://x.awswaf.com/x/challenge.js"></script></body></html>'
    assert juger(202, {}, html).etat == "defi"


def test_script_turnstile_passif_sur_une_coquille_de_spa_pleine_n_est_pas_un_defi_cloudflare():
    html = (
        PAGE_PLEINE
        + '<script src="https://challenges.cloudflare.com/turnstile/v0/api.js" async></script></body></html>'
    )
    assert juger(200, {}, html, attendu="article").etat == "ok"


def test_script_turnstile_sans_widget_n_est_pas_un_defi_meme_sans_contenu_attendu():
    """Sans `attendu` (profil, recette sans `requis`) : le script seul, sans widget, ne fait ni montée ni arrêt."""
    html = (
        PAGE_PLEINE
        + '<script src="https://challenges.cloudflare.com/turnstile/v0/api.js" async></script></body></html>'
    )
    assert juger(200, {}, html).etat == "ok"
    assert detecter_defi(html) is None


@pytest.mark.parametrize(
    "widget",
    [
        '<div class="cf-turnstile" data-sitekey="x"></div>',
        '<script>turnstile.render("#zone", {sitekey: "x"});</script>',
        '<iframe src="https://challenges.cloudflare.com/turnstile/v0/g/x/api.js"></iframe>',
    ],
    ids=["classe", "rendu-explicite", "cadre"],
)
def test_un_widget_turnstile_reste_un_defi_sans_contenu_attendu(widget):
    html = (
        '<html><body><script src="https://challenges.cloudflare.com/turnstile/v0/api.js"></script>'
        + widget
        + "</body></html>"
    )
    assert detecter_defi(html) == "turnstile"
    assert juger(200, {}, html).etat == "defi"


def test_le_moteur_auto_monte_au_navigateur_sur_un_429_kasada():
    from tests.test_escalade import BONNE, Cran, auto, lire

    rapide = Cran("rapide", [(429, "", {"x-kpsdk-ct": "0abc"})])
    nav = Cran("navigateur", [(200, BONNE)])
    moteur = auto(rapide, nav)
    [reponse] = lire(moteur, "http://exemple.test/a")
    assert reponse.html == BONNE and nav.ouvert
    montee = moteur.bilan_escalade()["montees"][0]
    assert montee["verdict"] == "defi" and montee["fournisseur"] == "kasada"


def test_le_vrai_cadre_de_defi_cloudflare_reste_un_defi():
    html = '<html><body><script src="https://challenges.cloudflare.com/cdn-cgi/challenge-platform/h/b/orchestrate/x"></script></body></html>'
    assert juger(200, {}, html).etat == "defi"


@pytest.mark.integration
@pytest.mark.parametrize("interaction", [False, True])
def test_un_defi_franchi_seul_rend_le_statut_de_la_page_finale_et_non_le_403_du_depart(site, interaction):
    manque = DriverWisp.manque()
    if manque:
        pytest.skip(manque)
    pilote = DriverWisp(
        ("127.0.0.1",), {"headless": True, "interaction_post_page": interaction, "resoudre_defis": False}
    )
    moteur = MoteurDriver(pilote, "navigateur")
    try:
        moteur.ouvrir()
        reponse = moteur.lire(f"{site.racine}/defi-passe")
    finally:
        moteur.fermer()
    assert reponse.statut == 200
    assert "arrivée après le défi" in reponse.html


@pytest.mark.integration
def test_un_defi_dont_le_rechargement_passe_par_une_redirection_rend_le_statut_et_le_dom_de_la_page_finale(site):
    """Défi 403, rechargement automatique, 302, puis 200 lent : ni le 403 ni le 302, le 200 et son DOM."""
    manque = DriverWisp.manque()
    if manque:
        pytest.skip(manque)
    pilote = DriverWisp(("127.0.0.1",), {"headless": True, "interaction_post_page": False, "resoudre_defis": False})
    moteur = MoteurDriver(pilote, "navigateur")
    try:
        moteur.ouvrir()
        reponse = moteur.lire(f"{site.racine}/defi-redirige")
    finally:
        moteur.fermer()
    assert reponse.statut == 200
    assert "arrivée après le défi" in reponse.html


@pytest.mark.integration
@pytest.mark.budget
def test_un_vrai_refus_ne_fait_rien_attendre(site):
    manque = DriverWisp.manque()
    if manque:
        pytest.skip(manque)
    pilote = DriverWisp(("127.0.0.1",), {"headless": True, "interaction_post_page": False, "resoudre_defis": False})
    moteur = MoteurDriver(pilote, "navigateur")
    try:
        moteur.ouvrir()
        debut = time.monotonic()
        reponse = moteur.lire(f"{site.racine}/profil/refus")
        duree = time.monotonic() - debut
    finally:
        moteur.fermer()
    assert reponse.statut == 403 and duree < 5
