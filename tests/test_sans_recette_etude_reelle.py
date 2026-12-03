"""Défaut 8 de l'étude réelle : `python -m wisp.sans_recette <url>` marche sur un hôte qui n'est pas `127.0.0.1`
(les hôtes viennent de l'adresse, comme au profil), l'aide ne lance rien, et la confiance est faible quand le prix ou le
lien de l'annonce manque (le repli vers `--llm` se déclenche)."""

from __future__ import annotations

import json

import pytest
from site_factice import SiteFactice

from wisp import sans_recette


def _cartes(avec_prix: bool, avec_lien: bool) -> str:
    return "".join(
        "<article>"
        + (
            f'<h2><a href="/a/{i}">Appartement lumineux {i}</a></h2>'
            if avec_lien
            else f"<h2>Appartement lumineux {i}</h2>"
        )
        + (f"<span>{200000 + i * 5000} €</span>" if avec_prix else "")
        + f"<span>{40 + i} m²</span><span>{2 + i % 3} pièces</span></article>"
        for i in range(6)
    )


def _motif(avec_prix: bool, avec_lien: bool) -> str | None:
    resultat = sans_recette.Extracteur(None).extraire_liste(
        f"<html><body>{_cartes(avec_prix, avec_lien)}</body></html>"
    )
    return sans_recette.confiance_faible(resultat.schema, len(resultat.enregistrements))


def test_prix_et_lien_trouves_la_confiance_est_bonne():
    assert _motif(True, True) is None


def test_sans_prix_la_confiance_est_faible_et_le_dit():
    motif = _motif(False, True)
    assert motif and "prix" in motif


def test_sans_lien_la_confiance_est_faible_et_le_dit():
    motif = _motif(True, False)
    assert motif and "lien" in motif


def test_seuls_surface_et_pieces_trouves_la_confiance_est_faible():
    resultat = sans_recette.Extracteur(None).extraire_liste(
        "<html><body>"
        + "".join(f"<div><span>{40 + i} m²</span><span>{2 + i % 3} pièces</span></div>" for i in range(6))
        + "</body></html>"
    )
    assert sans_recette.confiance_faible(resultat.schema, len(resultat.enregistrements))


def test_l_aide_ne_lance_aucune_requete(capsys):
    assert sans_recette.principal(["--help"]) == 0
    assert "usage" in capsys.readouterr().out.lower()


def test_les_hotes_viennent_de_l_adresse_et_de_l_option():
    assert sans_recette.hotes_de_la_ligne(["https://www.exemple.fr/liste"]) == ("exemple.fr", "*.exemple.fr")
    avec_option = sans_recette.hotes_de_la_ligne(["https://exemple.fr/liste", "--hote", "cdn.exemple.org"])
    assert avec_option == ("exemple.fr", "*.exemple.fr", "cdn.exemple.org")


def test_la_ligne_de_commande_lit_un_hote_qui_n_est_pas_127_0_0_1(capsys):
    with SiteFactice(annonces=6, par_page=6) as site:
        adresse = f"http://site.localhost:{site.port}/annonces?page=1"
        assert sans_recette.principal([adresse, "--liste-seule"]) == 0
        sortie = json.loads(capsys.readouterr().out)
    assert len(sortie["cartes"]) >= 1
    assert "/robots.txt" in site.requetes


@pytest.mark.parametrize("option", ["--hote"])
def test_une_option_hote_sans_valeur_est_refusee(option, capsys):
    assert sans_recette.principal(["http://exemple.fr/x", option]) == 2
