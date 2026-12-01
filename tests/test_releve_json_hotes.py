"""Relevé JSON du navigateur : les réponses d'autres hôtes (traceurs, publicités) ne prennent aucune des places de la
liste ; elles sont seulement comptées. Pilote factice : aucune page réelle, les réponses sont des objets simples."""

from __future__ import annotations

import types

from wisp.moteur import RELEVE_MAX, DriverWisp


def pilote(url: str = "http://site.test/page") -> DriverWisp:
    p = DriverWisp(("site.test",), {"headless": True})
    p._page = types.SimpleNamespace(
        url=url, main_frame=object(), evaluate=lambda _js: "", wait_for_timeout=lambda _ms: None
    )
    return p


def reponse(url: str, genre: str = "application/json"):
    requete = types.SimpleNamespace(resource_type="fetch", is_navigation_request=lambda: False, method="GET")
    return types.SimpleNamespace(
        url=url, status=200, request=requete, frame=None, headers={"content-type": genre}, body=lambda: b'{"a": 1}'
    )


def test_les_traceurs_n_occupent_pas_les_places_du_meme_hote():
    p = pilote()
    for i in range(RELEVE_MAX + 50):
        p._noter_reponse(reponse(f"http://traceur.test/collect?i={i}"))
    p._noter_reponse(reponse("http://site.test/api/donnees"))
    releve = p.releve_json("site.test")
    assert [r.adresse for r in releve.reponses] == ["http://site.test/api/donnees"]
    assert releve.autres_hotes == RELEVE_MAX + 50


def test_la_liste_du_meme_hote_reste_plafonnee():
    p = pilote()
    for i in range(RELEVE_MAX + 10):
        p._noter_reponse(reponse(f"http://site.test/api/{i}"))
    assert len(p.releve_json("site.test").reponses) == RELEVE_MAX


def test_un_autre_hote_qui_n_est_pas_du_json_n_est_pas_compte():
    p = pilote()
    p._noter_reponse(reponse("http://traceur.test/pixel", "image/gif"))
    assert p.releve_json("site.test").autres_hotes == 0


def test_le_compte_repart_a_zero_apres_un_releve():
    p = pilote()
    p._noter_reponse(reponse("http://traceur.test/collect"))
    assert p.releve_json("site.test").autres_hotes == 1
    assert p.releve_json("site.test").autres_hotes == 0
