"""Essais réels du 07/12, tour 6 : la recette fabriquée pour une liste lue par Chrome derrière un défi lit les fiches de
la même façon que l'essai : moteur navigateur, bloc de la page rendue, objet de la fiche, fiche déclarée sans passage de
défi, rythme prudent, et jamais la page 2 de la recherche (« pagination non vérifiée »). Lectures factices."""

from __future__ import annotations

import pytest
from test_fiches_par_chrome import CHAMPS, LISTE, Chrome, adresses

from wisp.fabrique import fabriquer
from wisp.plan import Etape, Methode, charger_seuils
from wisp.recettes import lire_texte


def fabriquer_avec(chrome: Chrome, **en_plus):
    etape = Etape(1, Methode.M7, "page rendue", adresse=LISTE, depart=LISTE, bloc="next_data")

    def http(adresse: str):
        raise AssertionError(f"lecture HTTP inattendue : {adresse}")

    return fabriquer(
        etape,
        CHAMPS,
        adresse=LISTE,
        nom="faux-leboncoin",
        collection="annonces",
        autorisation="essai local",
        lire=http,
        rendu=chrome.lire_liste,
        seuils=charger_seuils(),
        **en_plus,
    )


def test_la_recette_lit_la_liste_et_les_fiches_par_chrome_sans_passer_de_defi():
    chrome = Chrome()
    fabrication = fabriquer_avec(chrome, rendu_fiche=chrome.lire_fiche)
    recette = lire_texte(fabrication.texte)
    assert recette.moteur == "navigateur" and recette.rythme == "prudent"
    assert recette.pages["fiche"].sans_passer_les_defis is True
    assert recette.pages["liste"].sans_passer_les_defis is False
    assert fabrication.completude == 1.0 and fabrication.par_champ["description"] == 1.0
    assert chrome.fiches == adresses(0, 3)  # PAGES_MODELES fiches, dans l'ordre de la liste
    assert "next_data" in fabrication.texte


def test_la_page_2_n_est_pas_ouverte_et_la_recette_dit_pagination_non_verifiee():
    chrome = Chrome()
    fabrication = fabriquer_avec(chrome, rendu_fiche=chrome.lire_fiche)
    assert chrome.liste == [LISTE]
    assert any("pagination non vérifiée" in a for a in fabrication.avertissements), fabrication.avertissements
    # la suite reconnue (max_pages) reste écrite, d'après la liste ; elle n'a pas été prouvée sur la page 2
    suites = [r.suite for r in lire_texte(fabrication.texte).pages["liste"].suivre if r.suite is not None]
    assert suites and suites[0].parametre == "page"


def test_un_defi_sur_une_fiche_pendant_la_fabrique_arrete_la_lecture_des_fiches():
    chrome = Chrome(defi_a=2)
    with pytest.raises(Exception) as erreur:
        fabriquer_avec(chrome, rendu_fiche=chrome.lire_fiche)
    assert chrome.fiches == adresses(0, 2), "aucune fiche après le défi"
    assert "défi sur la fiche 2" in str(erreur.value)


def test_sans_chrome_pour_les_fiches_rien_ne_change():
    chrome = Chrome()

    def lire(adresse: str):
        return chrome.lire_liste(adresse) if adresse == LISTE else chrome.lire_fiche(adresse)

    etape = Etape(1, Methode.M7, "page rendue", adresse=LISTE, depart=LISTE, bloc="next_data")
    fabrication = fabriquer(
        etape, CHAMPS, adresse=LISTE, nom="x", collection="annonces", autorisation="essai local",
        lire=lire, rendu=lire, seuils=charger_seuils(),
    )  # fmt: skip
    recette = lire_texte(fabrication.texte)
    assert recette.pages["fiche"].sans_passer_les_defis is False
    assert not any("pagination non vérifiée" in a for a in fabrication.avertissements)
