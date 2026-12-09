"""Lecture des en-têtes d'infrastructure : qui est devant un site, et qui protège vraiment contre les robots."""

from __future__ import annotations

from wisp.infrastructure import FOURNISSEURS_PROTECTION, dire_waf, fournisseurs_des_entetes, waf_probable


def test_les_fournisseurs_se_lisent_sans_casse_et_avec_l_en_tete_qui_les_dit():
    assert fournisseurs_des_entetes({"CF-RAY": "8f2a", "Server": "cloudflare"}) == ("cloudflare (en-tête cf-ray)",)
    assert fournisseurs_des_entetes({"X-DataDome": "protected"}) == ("datadome (en-tête x-datadome)",)


def test_un_cdn_de_diffusion_n_est_pas_une_protection_anti_robot():
    assert waf_probable({"x-amz-cf-id": "abc", "via": "1.1 cloudfront"}) is None
    assert "cloudfront" not in FOURNISSEURS_PROTECTION


def test_un_cookie_de_defi_compte_comme_signe_de_protection():
    assert waf_probable({"set-cookie": "datadome=xyz; Path=/; Secure"}) == ("datadome", "set-cookie")
    assert dire_waf({"set-cookie": "datadome=xyz; Path=/; Secure"}) == "datadome (en-tête set-cookie)"
    assert waf_probable({"set-cookie": "_px3=abc; Path=/"}) == ("perimeterx", "set-cookie")


def test_sans_en_tete_connu_aucun_fournisseur_n_est_invente():
    assert waf_probable({}) is None
    assert waf_probable(None) is None
    assert dire_waf(None) is None
    assert fournisseurs_des_entetes(None) == ()
