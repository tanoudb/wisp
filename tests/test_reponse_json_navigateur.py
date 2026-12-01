"""`reponse: json` avec le moteur navigateur : un vrai Chromium contre le faux site rend le corps brut de la réponse
(et non `page.content()`, qui enveloppe et échappe le JSON dans du HTML)."""

from __future__ import annotations

import pytest
from site_factice import SiteFactice

from wisp import DriverWisp
from wisp.json_embarque import lire_reponse
from wisp.parcours import MoteurDriver


@pytest.fixture
def site():
    with SiteFactice() as s:
        yield s


@pytest.mark.integration
def test_un_vrai_navigateur_rend_le_json_brut_d_une_reponse_json(site):
    manque = DriverWisp.manque()
    if manque:
        pytest.skip(manque)
    pilote = DriverWisp(("127.0.0.1",), {"headless": True, "interaction_post_page": False, "resoudre_defis": False})
    moteur = MoteurDriver(pilote, "navigateur")
    try:
        moteur.ouvrir()
        reponse = moteur.lire(f"{site.racine}/api/citations?page=1")
    finally:
        moteur.fermer()
    assert reponse.statut == 200
    assert reponse.html.lstrip().startswith("{")
    lecture = lire_reponse(reponse.html)
    assert lecture.trouve
    assert lecture.valeur["results"][0]["texte"]


@pytest.mark.integration
def test_une_page_html_reste_lue_par_son_dom_rendu(site):
    manque = DriverWisp.manque()
    if manque:
        pytest.skip(manque)
    pilote = DriverWisp(("127.0.0.1",), {"headless": True, "interaction_post_page": False, "resoudre_defis": False})
    moteur = MoteurDriver(pilote, "navigateur")
    try:
        moteur.ouvrir()
        reponse = moteur.lire(f"{site.racine}/")
    finally:
        moteur.fermer()
    assert "<html" in reponse.html.lower()
