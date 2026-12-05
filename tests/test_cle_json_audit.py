"""Audit du 05/12/2026, lot 3.1 : `plan._cle_json` sur la ligne de l'API d'un site d'annonces (`/realEstateAds.json`).

La ligne porte `price` et trois clés voisines qui partagent le jeton `price` (`priceHasDecreased`,
`pricePerSquareMeter`, `priceWithoutFees`) : avant, aucune n'était retenue et le prix restait vide à 0 %.
Lignes écrites d'après la trace de l'essai du 05/12/2026, sans réseau."""

from __future__ import annotations

from wisp.plan import _cle_json, _lignes_json, _meilleure_liste, chemin_json
from wisp.qualite import SpecChamp

PRIX = SpecChamp("prix", "nombre", True)
SURFACE = SpecChamp("surface", "nombre", True)
TITRE = SpecChamp("titre", "texte", True)

ANNONCE = {
    "id": "ag440414-123",
    "title": "Maison 5 pièces",
    "price": 769500,
    "priceHasDecreased": False,
    "pricePerSquareMeter": 5230.61,
    "priceWithoutFees": 750000,
    "surfaceArea": 147,
    "city": "Bordeaux",
}


def test_le_mot_direct_du_concept_gagne_sur_les_cles_qui_partagent_le_jeton():
    assert _cle_json(PRIX, ANNONCE.keys(), [ANNONCE]) == "price"
    assert chemin_json(PRIX, ANNONCE) == ("price", False)


def test_l_egalite_exacte_ne_depend_pas_de_la_casse_ni_des_separateurs():
    assert _cle_json(PRIX, ["Price", "price_per_m2"]) == "Price"
    assert _cle_json(PRIX, ["tarif", "tarifHT"]) == "tarif"


def test_sans_mot_direct_un_booleen_n_est_pas_un_prix():
    ligne = {"priceHasDecreased": False, "priceWithoutFees": 750000, "title": "x"}
    assert _cle_json(PRIX, ligne.keys(), [ligne]) == "priceWithoutFees"


def test_sans_mot_direct_une_cle_a_valeur_numerique_est_preferee_a_une_cle_a_texte():
    ligne = {"priceLabel": "769 500 €", "priceValue": 769500}
    assert _cle_json(SpecChamp("prix", "nombre", True), ligne.keys(), [ligne]) == "priceValue"


def test_les_jetons_qui_ecartent_le_champ_sont_exclus():
    ligne = {"oldPrice": 800000, "salePrice": 700000, "priceNet": 750000}
    assert _cle_json(PRIX, ligne.keys(), [ligne]) == "priceNet"


def test_deux_cles_voisines_de_meme_type_ne_sont_pas_departagees():
    ligne = {"pricePerSquareMeter": 5230.61, "priceWithoutFees": 750000}
    assert _cle_json(PRIX, ligne.keys(), [ligne]) is None


def test_un_champ_texte_n_est_pas_un_booleen():
    ligne = {"hasTitle": True, "titleText": "Maison"}
    assert _cle_json(TITRE, ligne.keys(), [ligne]) == "titleText"


def test_la_surface_est_lue_par_sa_cle_surfacearea():
    assert chemin_json(SURFACE, ANNONCE) == ("surfaceArea", False)


def test_la_meilleure_liste_compte_le_prix_d_un_site_d_annonces():
    reponse = {"realEstateAds": [ANNONCE, {**ANNONCE, "id": "x2", "price": 400000}], "total": 2}
    liste = _meilleure_liste(reponse, [PRIX, SURFACE, TITRE])
    assert len(liste) == 2
    lignes = _lignes_json(liste, [PRIX, SURFACE, TITRE], "https://www.exemple.test/", 20)
    assert [ligne.get("prix") for ligne in lignes] == [769500, 400000]
