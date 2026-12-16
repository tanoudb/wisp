"""Inventaire des blocs JSON d'une page (`json_embarque.inventaire`) : forme, premières clés, types, blocs écartés."""

import time

import pytest

from wisp.json_embarque import inventaire


def test_inventaire_liste_les_blocs_avec_forme_cles_et_types():
    ld = '{"@context": "x", "@graph": [{"@type": "Product", "name": "A"}, {"@type": ["Offer", "Thing"]}]}'
    html = (
        f'<script type="application/ld+json">{ld}</script>'
        '<script id="__NEXT_DATA__" type="application/json">{"props": {}, "page": "/"}</script>'
        '<script>window.__STATE__ = {a: 1, \'b\': [2]}; var liste = [{"x": 1}, {"x": 2}]; var n = 3;'
        " var casse = [undefined];</script>"
    )
    trouve = inventaire(html)
    par_nom = {b.bloc: b for b in trouve.blocs}
    assert set(par_nom) == {"ld+json", "next_data", "etat:__STATE__", "variable:liste"}
    assert par_nom["ld+json"].types == ("Product", "Offer", "Thing")
    assert par_nom["next_data"].cles == ("props", "page")
    assert par_nom["etat:__STATE__"].cles == ("a", "b")
    assert par_nom["variable:liste"].forme == "tableau de 2 éléments" and par_nom["variable:liste"].cles == ("x",)
    assert any("variable:casse" in m and "undefined" in m for m in trouve.ecartes)


def test_inventaire_ecarte_un_ld_json_invalide_et_garde_les_autres():
    html = '<script type="application/ld+json">{oups</script><script type="application/ld+json">{"@type": "A"}</script>'
    trouve = inventaire(html)
    assert [b.bloc for b in trouve.blocs] == ["ld+json"] and trouve.blocs[0].types == ("A",)
    assert len(trouve.ecartes) == 1 and "JSON invalide" in trouve.ecartes[0]


def test_inventaire_d_une_page_sans_bloc_est_vide():
    assert inventaire("<html><body><p>Rien</p></body></html>").blocs == ()


@pytest.mark.budget
def test_inventaire_d_une_page_hostile_reste_borne():
    """200 `var aN = [` jamais fermés devant 4 Mo de jetons : le travail total ne vaut pas 200 fois la page."""
    ouvertures = "".join(f"var a{i} = [1,\n" for i in range(200))
    html = "<script>" + ouvertures + '"abcdefgh",' * 360_000 + "</script>"
    assert len(html) > 3_900_000
    debut = time.perf_counter()
    trouve = inventaire(html)
    assert time.perf_counter() - debut < 0.2
    assert trouve.blocs == ()


@pytest.mark.budget
def test_lire_bloc_d_une_page_hostile_reste_borne_et_le_dit():
    from wisp.json_embarque import MOTIF_BUDGET, lire_bloc

    ouvertures = "".join("var a = [1,\n" for _ in range(20))
    html = "<script>" + ouvertures + '"abcdefgh",' * 360_000 + "</script>"
    debut = time.perf_counter()
    lecture = lire_bloc(html, "variable:a")
    assert time.perf_counter() - debut < 0.2
    assert not lecture.trouve and any(MOTIF_BUDGET in m for m in lecture.ecartes)
