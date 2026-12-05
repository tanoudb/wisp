"""Audit du 05/12/2026, lot 3.3 : sur un catalogue alimentaire, `marque` restait à 0 % en M4 (puis M9 à 0
enregistrement). Cause : la clé du produit s'écrit au pluriel (`brands`) et elle côtoie `brands_tags`, `brand_owner` :
sans mot direct, trois candidates, donc aucune clé. Le pluriel `brands` est un mot direct du concept `marque`."""

from __future__ import annotations

from wisp.plan import _cle_json, lire_champs

CLES_PRODUIT = ["code", "product_name", "brands", "brands_tags", "brand_owner", "categories", "image_url"]


def _marque():
    return lire_champs("marque")[0]


def test_brands_au_pluriel_est_la_marque_malgre_brands_tags_et_brand_owner():
    exemple = {"brands": "Nutella", "brands_tags": ["nutella"], "brand_owner": "Ferrero", "code": "1"}
    assert _cle_json(_marque(), CLES_PRODUIT, [exemple]) == "brands"


def test_deux_marques_sans_mot_direct_restent_non_departagees():
    assert _cle_json(_marque(), ["brand_owner", "brand_name"], [{"brand_owner": "a", "brand_name": "b"}]) is None
