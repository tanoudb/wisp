"""Essais réels du 06/12, partie 2.a : le lien d'une ligne d'API est une vraie page du site (jamais un PDF, une image ou
un autre hôte), ou un modèle appris de la page de liste et vérifié, ou vide. Logique pure."""

from __future__ import annotations

import pytest

from wisp.lien_fiche import cle_identifiant, lien_du_site, modele_de_lien

BASE = "https://www.exemple.fr/recherche/achat/paris"


@pytest.mark.parametrize(
    "valeur",
    [
        "https://www.exemple.fr/annonce/vente/paris/appartement/2pieces/a1",
        "/annonce/a1",
        "https://api.exemple.fr/fiche/a1",
    ],
)
def test_une_page_du_site_est_un_lien(valeur):
    assert lien_du_site(valeur, BASE)


@pytest.mark.parametrize(
    "valeur",
    [
        "https://autre-hote.net/frais-agence/a1.pdf",  # un autre site ET un document
        "https://www.exemple.fr/docs/frais.PDF",  # un document du site
        "https://www.exemple.fr/photos/a1.jpg?w=300",
        "https://cdn.autre.net/fiche/a1",  # un autre hôte
        "mailto:contact@exemple.fr",
        "",
        None,
        12,
    ],
)
def test_un_document_un_autre_site_ou_un_non_lien_n_est_pas_un_lien(valeur):
    assert not lien_du_site(valeur, BASE)


def test_la_cle_d_identifiant_doit_etre_remplie_et_differente_partout():
    assert cle_identifiant([{"id": "a1"}, {"id": "a2"}]) == "id"
    assert cle_identifiant([{"id": "a1"}, {"id": None}]) is None
    assert cle_identifiant([{"id": "a1"}, {"id": "a1"}]) is None
    assert cle_identifiant([{"titre": "x"}]) is None


def test_un_champ_image_garde_son_fichier_et_le_champ_lien_perd_le_pdf():
    from wisp.plan import comme_la_recolte
    from wisp.qualite import SpecChamp

    champs = [SpecChamp("image", "lien"), SpecChamp("lien", "lien")]
    ligne = {"image": "https://cdn.autre.net/a.jpg", "lien": "https://exemple.fr/frais.pdf"}
    (rendue,) = comme_la_recolte([ligne], champs, [BASE])
    assert rendue == {"image": "https://cdn.autre.net/a.jpg", "lien": None}


def page(*hrefs: str) -> str:
    return "<html><body>" + "".join(f'<a class="x" href="{h}">fiche</a>' for h in hrefs) + "</body></html>"


def jamais(_adresse: str, _identifiant: str = "") -> bool:
    raise AssertionError("aucune requête pour un modèle exact")


def test_un_modele_exact_quand_seul_l_identifiant_varie():
    html = page("/annonce/vente/a1", "/annonce/vente/a2", "/annonce/vente/a3")
    modele, raison = modele_de_lien(html, BASE, ["a1", "a2", "a3"], jamais)
    assert modele is not None and raison == ""
    assert modele.gabarit == "https://www.exemple.fr/annonce/vente/{id}"


def test_un_modele_raccourci_est_prouve_par_des_requetes():
    html = page(
        "/annonce/vente/paris/appartement/2pieces/a1",
        "/annonce/vente/lyon/maison/5pieces/a2",
        "/annonce/vente/nice/appartement/1pieces/a3",
    )
    demandees: list[str] = []

    def verifier(adresse: str, _identifiant: str) -> bool:
        demandees.append(adresse)
        return True

    modele, _ = modele_de_lien(html, BASE, ["a1", "a2", "a3"], verifier)
    assert modele is not None and modele.gabarit == "https://www.exemple.fr/annonce/vente/{id}"
    assert demandees == [f"https://www.exemple.fr/annonce/vente/{i}" for i in ("a1", "a2", "a3")]


def test_un_modele_raccourci_non_prouve_n_est_pas_ecrit():
    html = page("/annonce/vente/paris/2pieces/a1", "/annonce/vente/lyon/5pieces/a2")
    modele, raison = modele_de_lien(html, BASE, ["a1", "a2"], lambda _a, _i: False)
    assert modele is None and "pas été prouvé" in raison


def test_une_page_sans_les_liens_ne_donne_aucun_modele():
    modele, raison = modele_de_lien(page("/contact", "/a-propos"), BASE, ["a1", "a2"], jamais)
    assert modele is None and "aucun modèle" in raison


def test_un_seul_lien_trouve_ne_fait_pas_un_modele():
    modele, _ = modele_de_lien(page("/annonce/a1"), BASE, ["a1", "a2", "a3"], jamais)
    assert modele is None


def test_les_liens_d_un_autre_site_et_les_documents_sont_ignores():
    html = page("https://pub.autre.net/annonce/a1", "/docs/a1.pdf", "/docs/a2.pdf")
    modele, _ = modele_de_lien(html, BASE, ["a1", "a2"], jamais)
    assert modele is None


def test_un_identifiant_qui_n_est_pas_un_mot_entier_ne_correspond_pas():
    html = page("/annonce/vente/xa1y", "/annonce/vente/xa2y")
    modele, _ = modele_de_lien(html, BASE, ["a1", "a2"], jamais)
    assert modele is None
