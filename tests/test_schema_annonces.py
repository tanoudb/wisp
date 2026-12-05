"""Audit du 05/12/2026, lot 3.3 : sur une page d'annonces dont le `ld+json` porte des biens (`floorSize.value`,
`address.addressLocality`), M5 laissait `surface` et `ville` à 0 % : `CHEMINS_PRODUIT` ne connaissait que les champs
d'un produit de boutique."""

from __future__ import annotations

from wisp.marchands import champs_schema
from wisp.plan import lire_champs

BIENS = [
    {
        "@type": "Product",
        "name": f"Appartement {i}",
        "url": f"https://exemple.test/annonce/{i}",
        "floorSize": {"@type": "QuantitativeValue", "value": 40 + i, "unitCode": "MTK"},
        "address": {"@type": "PostalAddress", "addressLocality": f"Ville{i}", "postalCode": f"3300{i}"},
        "offers": {"@type": "Offer", "price": 200000 + i, "priceCurrency": "EUR"},
    }
    for i in range(6)
]


def test_surface_et_ville_se_lisent_dans_le_ld_json_d_un_bien():
    alertes: list[str] = []
    ecrits = champs_schema(BIENS, lire_champs("titre,surface:nombre,ville,prix:nombre"), alertes)
    assert ecrits["surface"]["json"] == "floorSize.value"
    assert ecrits["ville"]["json"] == "address.addressLocality"
    assert alertes == []
