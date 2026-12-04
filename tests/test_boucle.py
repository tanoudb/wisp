"""Étape 3, partie 3 : la garde d'entrée de `wisp "<demande>" <adresse>` (§ 2, point 0) et les noms qu'elle fabrique.

La garde passe avant toute page : l'autorisation d'abord (registre des cibles, ou texte donné à la main, ou hôte local),
puis robots.txt. Jamais d'autorisation déduite."""

from __future__ import annotations

import pytest

from wisp.boucle import Refus, nom_de_recette, verifier_cible

REGISTRE = {"exemple.fr": "accord écrit du 12/11/2026, référence A-12"}


def jamais(_: str) -> bool:
    raise AssertionError("robots.txt ne se lit pas avant l'autorisation")


def test_un_hote_local_n_a_pas_besoin_d_autorisation():
    cible = verifier_cible("http://127.0.0.1:8765/annonces", sites={}, autorisation=None, permis=lambda _: True)
    assert cible.hote == "127.0.0.1" and cible.origine == "local"
    assert "local" in cible.autorisation


@pytest.mark.parametrize("hote", ["localhost", "annonces.localhost", "exemple.test"])
def test_les_hotes_locaux_de_la_recette_sont_locaux(hote):
    assert verifier_cible(f"http://{hote}/", sites={}, autorisation=None, permis=lambda _: True).origine == "local"


def test_un_hote_distant_sans_autorisation_est_refuse_avant_robots():
    with pytest.raises(Refus, match="autorisation"):
        verifier_cible("https://exemple.fr/annonces", sites={}, autorisation=None, permis=jamais)


def test_un_hote_du_registre_reprend_son_texte():
    cible = verifier_cible("https://exemple.fr/annonces", sites=REGISTRE, autorisation=None, permis=lambda _: True)
    assert cible.origine == "registre" and cible.autorisation == REGISTRE["exemple.fr"]


def test_www_est_couvert_par_l_hote_du_registre():
    cible = verifier_cible("https://www.exemple.fr/", sites=REGISTRE, autorisation=None, permis=lambda _: True)
    assert cible.origine == "registre"


def test_un_autre_hote_n_est_pas_couvert():
    with pytest.raises(Refus, match="autre.fr"):
        verifier_cible("https://autre.fr/", sites=REGISTRE, autorisation=None, permis=jamais)


def test_le_texte_donne_a_la_main_sert_pour_cette_commande():
    cible = verifier_cible("https://autre.fr/", sites={}, autorisation="  accord oral du 4/12  ", permis=lambda _: True)
    assert cible.origine == "ligne de commande" and cible.autorisation == "accord oral du 4/12"


def test_le_registre_l_emporte_sur_le_texte_de_la_ligne():
    cible = verifier_cible("https://exemple.fr/", sites=REGISTRE, autorisation="autre texte", permis=lambda _: True)
    assert cible.autorisation == REGISTRE["exemple.fr"]


def test_un_texte_vide_n_est_pas_une_autorisation():
    with pytest.raises(Refus, match="autorisation"):
        verifier_cible("https://autre.fr/", sites={}, autorisation="   ", permis=jamais)


def test_robots_txt_qui_interdit_arrete_avec_la_raison():
    with pytest.raises(Refus, match=r"robots\.txt interdit /annonces"):
        verifier_cible("http://127.0.0.1/annonces?page=1", sites={}, autorisation=None, permis=lambda _: False)


@pytest.mark.parametrize("adresse", ["ftp://exemple.fr/", "exemple.fr", "http:///x", "http://a.fr/'x"])
def test_une_adresse_qui_n_est_pas_http_est_refusee(adresse):
    with pytest.raises(Refus, match="adresse"):
        verifier_cible(adresse, sites=REGISTRE, autorisation=None, permis=jamais)


@pytest.mark.parametrize(
    ("adresse", "nom"),
    [
        ("https://www.exemple.fr/annonces", "exemple-fr"),
        ("http://127.0.0.1:8765/", "127-0-0-1"),
        ("https://Api.Exemple.FR/x", "api-exemple-fr"),
    ],
)
def test_le_nom_de_la_recette_vient_de_l_hote(adresse, nom):
    assert nom_de_recette(adresse) == nom
