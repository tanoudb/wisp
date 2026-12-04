"""Reconnaître la suite d'une API (`pagination.reconnaitre`) : des formes réelles de réponses, sans réseau."""

from __future__ import annotations

import pytest

from wisp.pagination import reconnaitre

LOT = [{"id": 1}, {"id": 2}]


def regle(adresse: str, corps, elements: int = 2):
    suivi = reconnaitre(adresse, corps, elements)
    return None if suivi is None else suivi.regle


def test_quotes_toscrape_page_et_has_next():
    corps = {"has_next": True, "page": 1, "quotes": LOT, "tag": None, "top_ten_tags": [["love", 14]]}
    assert regle("https://quotes.toscrape.com/api/quotes?page=1", corps) == {
        "suite": {"parametre": "page", "tant_que": "has_next"}
    }


def test_adresse_suivante_du_corps():
    assert regle("https://x.test/api/a", {"results": LOT, "next": "https://x.test/api/a?page=2"}) == {"json": "next"}
    assert regle("https://x.test/api/a", {"data": LOT, "links": {"next": "/api/a?page=2"}}) == {"json": "links.next"}
    assert regle("https://x.test/api/a", {"data": LOT, "_links": {"next": {"href": "/p/2"}}}) == {
        "json": "_links.next.href"
    }


def test_un_next_nul_n_est_pas_une_adresse():
    assert regle("https://x.test/api/a", {"results": LOT, "next": None}) is None


def test_curseur_du_corps_avec_le_parametre_de_l_adresse():
    assert regle("https://x.test/api/a?cursor=abc", {"items": LOT, "nextPageToken": "def"}) == {
        "suite": {"parametre": "cursor", "jeton": "nextPageToken"}
    }
    assert regle("https://x.test/api/a", {"items": LOT, "nextPageToken": "def"}) == {
        "suite": {"parametre": "pageToken", "jeton": "nextPageToken"}
    }
    assert regle("https://x.test/api/a", {"data": LOT, "pageInfo": {"endCursor": "Zm9v"}}) == {
        "suite": {"parametre": "after", "jeton": "pageInfo.endCursor"}
    }


def test_decalage_avec_total():
    assert regle("https://x.test/api/a?offset=0&limit=20", {"items": LOT, "total": 95}, 20) == {
        "suite": {"parametre": "offset", "premier": 0, "pas": 20, "total": "total"}
    }
    assert regle(
        "https://x.test/api/a?skip=0&limit=30", {"products": LOT, "total": 194, "skip": 0, "limit": 30}, 30
    ) == {"suite": {"parametre": "skip", "premier": 0, "pas": 30, "total": "total"}}


def test_decalage_sans_total_prend_la_taille_du_lot_et_s_arrete_au_lot_vide():
    assert regle("https://x.test/api/a?start=0", {"items": LOT}, 2) == {
        "suite": {"parametre": "start", "premier": 0, "pas": 2}
    }


def test_numero_de_page_et_total_de_pages():
    assert regle("https://x.test/api/a?p=2", {"items": LOT, "meta": {"total_pages": 9}}) == {
        "suite": {"parametre": "p", "dernier": "meta.total_pages"}
    }


def test_numero_de_page_avec_drapeau_imbrique():
    assert regle("https://x.test/api/a?page=1", {"items": LOT, "pagination": {"hasNext": True}}) == {
        "suite": {"parametre": "page", "tant_que": "pagination.hasNext"}
    }


def test_page_dans_le_corps_seulement():
    assert regle("https://x.test/api/a", {"items": LOT, "page": 1, "has_more": True}) == {
        "suite": {"parametre": "page", "tant_que": "has_more"}
    }


def test_numero_de_page_sans_signe_de_fin_s_arrete_au_lot_vide():
    assert regle("https://x.test/api/a?page=1", {"items": LOT}) == {"suite": {"parametre": "page"}}


@pytest.mark.parametrize(
    ("adresse", "corps"),
    [
        ("https://x.test/api/a", {"items": LOT}),  # aucun signe, aucun paramètre
        ("https://x.test/api/a", [{"id": 1}]),  # un tableau à la racine
        ("https://x.test/api/a?q=chat", {"items": LOT, "total": 2}),  # un total sans page ni décalage
    ],
)
def test_rien_n_est_devine(adresse, corps):
    assert reconnaitre(adresse, corps, 2) is None


def test_une_cle_que_le_chemin_ne_sait_pas_ecrire_n_est_pas_retenue():
    assert reconnaitre("https://x.test/api/a?page=1", {"items": LOT, "has next": True}, 2) == reconnaitre(
        "https://x.test/api/a?page=1", {"items": LOT}, 2
    )
