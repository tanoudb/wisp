"""Tour 4b : le nom du site n'est la valeur d'aucun champ, et une constante structurée ne l'emporte pas sur un HTML qui
varie d'une fiche à l'autre.

Origine : le banc des sites d'entraînement (web-scraping-dev-produits) : le schema.org `Product.brand` y vaut le nom du
site sur chaque fiche, la vraie marque est une ligne du tableau des caractéristiques. Pages inventées, sans réseau.
"""

from __future__ import annotations

import json

from parsel import Selector

from wisp.fiches_structurees import chercher, lire, noms_du_site
from wisp.plan import lire_champs
from wisp.reperage import Repere, corps_de, lire_bloc, reperer

SITE = "https://web-scraping.dev"
MARQUES = ["ChocoDelight", "GameFuel", "OutdoorGear", "Elevate"]


def _fiche(i: int, brand_structure: str | None, marque_html: str | None) -> str:
    produit: dict = {
        "@context": "https://schema.org",
        "@type": "Product",
        "name": f"Produit {i}",
        "offers": {"@type": "Offer", "price": 10 + i},
    }
    if brand_structure is not None:
        produit["brand"] = {"@type": "Brand", "name": brand_structure}
    tableau = ""
    if marque_html is not None:
        tableau = (
            '<table><tr class="feature"><td class="feature-label">brand</td>'
            f'<td class="feature-value">{marque_html}</td></tr>'
            '<tr class="feature"><td class="feature-label">material</td>'
            '<td class="feature-value">plastique</td></tr></table>'
        )
    return (
        f'<html><head><title>Produit {i}</title><script type="application/ld+json">{json.dumps(produit)}</script>'
        f"</head><body><main><h1>Produit {i}</h1>{tableau}</main></body></html>"
    )


def _adresses(n: int) -> list[str]:
    return [f"{SITE}/product/{i + 1}" for i in range(n)]


def test_le_nom_du_site_est_le_nom_d_hote_le_domaine_sans_suffixe_et_og_site_name():
    html = '<html><head><meta property="og:site_name" content="Foncia Immo"></head></html>'
    noms = noms_du_site(["https://www.fr.foncia.com/annonce/1", "https://web-scraping.dev/p/1"], [html])
    assert {"fr.foncia.com", "foncia", "web-scraping.dev", "foncia immo"} <= noms


def test_une_marque_qui_est_le_nom_du_site_sur_toutes_les_fiches_n_est_pas_lue_par_la_structure():
    htmls = [_fiche(i, "web-scraping.dev", MARQUES[i]) for i in range(4)]
    structure = chercher(htmls, lire_champs("titre, marque"), adresses=_adresses(4))
    assert structure is not None and "marque" not in structure.chemins
    assert any("marque" in r and "web-scraping.dev" in r and "nom du site" in r for r in structure.rejets)


def test_une_valeur_nom_du_site_sur_une_seule_fiche_est_vide_a_la_lecture():
    htmls = [_fiche(i, MARQUES[i], None) for i in range(4)] + [_fiche(4, "Foncia", None)]
    adresses = [f"https://fr.foncia.com/a/{i}" for i in range(5)]
    structure = chercher(htmls, lire_champs("titre, marque"), adresses=adresses)
    assert structure is not None and structure.chemins["marque"] == "brand.name"
    assert lire(htmls[4], structure)["marque"] is None
    assert lire(htmls[0], structure)["marque"] == "ChocoDelight"


def test_une_constante_structuree_contre_un_html_qui_varie_laisse_le_html_lire_le_champ():
    htmls = [_fiche(i, "Maison Commune", MARQUES[i]) for i in range(4)]
    structure = chercher(htmls, lire_champs("titre, marque"), adresses=_adresses(4))
    assert structure is not None and "marque" not in structure.chemins
    assert any("marque" in r and "différentes d'une fiche à l'autre" in r for r in structure.rejets)
    corps = [corps_de(Selector(text=h).root) for h in htmls]
    repere = reperer(corps, lire_champs("marque"), fiche=True)["marque"]
    assert isinstance(repere, Repere)
    assert [lire_bloc(c, repere, SITE) for c in corps] == MARQUES


def test_une_marque_structuree_qui_varie_est_gardee_meme_sans_rien_dans_le_html():
    htmls = [_fiche(i, MARQUES[i], None) for i in range(4)]
    structure = chercher(htmls, lire_champs("titre, marque"), adresses=_adresses(4))
    assert structure is not None and structure.chemins["marque"] == "brand.name"


def test_une_marque_commune_legitime_est_gardee_quand_le_html_est_d_accord():
    htmls = [_fiche(i, "ChocoDelight", "ChocoDelight") for i in range(4)]
    structure = chercher(htmls, lire_champs("titre, marque"), adresses=_adresses(4))
    assert structure is not None and structure.chemins["marque"] == "brand.name"


def test_une_marque_commune_sans_rien_dans_le_html_est_gardee():
    htmls = [_fiche(i, "ChocoDelight", None) for i in range(4)]
    structure = chercher(htmls, lire_champs("titre, marque"), adresses=_adresses(4))
    assert structure is not None and structure.chemins["marque"] == "brand.name"


def test_moins_de_trois_fiches_la_constante_ne_prouve_rien():
    htmls = [_fiche(i, "Maison Commune", MARQUES[i]) for i in range(2)]
    structure = chercher(htmls, lire_champs("titre, marque"), adresses=_adresses(2))
    assert structure is not None and structure.chemins["marque"] == "brand.name"


def test_le_html_non_plus_ne_lit_pas_le_nom_du_site_comme_valeur_d_un_champ():
    htmls = [_fiche(i, None, "web-scraping.dev") for i in range(4)]
    corps = [corps_de(Selector(text=h).root) for h in htmls]
    champs = lire_champs("marque")
    noms = noms_du_site(_adresses(4), htmls)
    assert not isinstance(reperer(corps, champs, fiche=True, noms_du_site=noms)["marque"], Repere)
    assert isinstance(reperer(corps, champs, fiche=True)["marque"], Repere)  # sans le nom du site : lue comme avant
