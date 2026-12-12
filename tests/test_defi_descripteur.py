"""Le descripteur de défi (`defis.descripteur`) : la description structurée qu'un solveur optionnel consomme.

Aucun réseau, aucun solveur : pur objet de données.
"""

from __future__ import annotations

from wisp.defis.descripteur import DeFi, TypeDeFi


def test_type_et_fournisseur_minimum() -> None:
    defi = DeFi(TypeDeFi.TURNSTILE, "cloudflare")
    assert defi.type == TypeDeFi.TURNSTILE
    assert defi.fournisseur == "cloudflare"
    assert defi.url == "" and defi.sitekey == "" and defi.iframes == ()


def test_en_dict_ne_porte_aucun_secret() -> None:
    defi = DeFi(
        TypeDeFi.DATADOME_SLIDER,
        "datadome",
        url="https://exemple.test/a",
        sitekey="pk-publique",
        action="acheter",
        captcha_url="https://captcha-datadome.test/slide",
        iframes=("https://exemple.test/widget",),
    )
    d = defi.en_dict()
    assert d["type"] == "datadome_slider"
    assert d["fournisseur"] == "datadome"
    assert d["iframes"] == ["https://exemple.test/widget"]
    # Le descripteur est un objet gelé et ses champs de widget sont des clés publiques, pas des jetons.
    assert all(isinstance(v, (str, list)) for v in d.values())


def test_types_sont_des_chaines_stables() -> None:
    assert TypeDeFi.DATADOME_SLIDER.value == "datadome_slider"
    assert TypeDeFi.TURNSTILE.value == "turnstile"
    assert TypeDeFi.RECAPTCHA_V2.value == "recaptcha_v2"
    assert TypeDeFi.INCONNU.value == "inconnu"
