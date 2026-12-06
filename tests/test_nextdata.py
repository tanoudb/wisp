"""Un bloc `__NEXT_DATA__` de petites annonces, lu à la forme du vrai : le bon tableau parmi des leurres, les chemins
imbriqués (`location.city`), le prix en liste (`[149]`), le lexique (`subject`, `body`, dates, `list_id`) et la suite
`page=N` lue dans le même bloc (`max_pages`, `total`). Valeurs inventées, aucun réseau."""

from __future__ import annotations

import json

import pytest

from wisp.json_embarque import lire_bloc
from wisp.lexique import PAR_MOT, concept_du_champ
from wisp.pagination import reconnaitre
from wisp.plan import _cle_json, _lignes_json, _meilleure_liste, chemin_json
from wisp.qualite import SpecChamp
from wisp.recettes import RecetteInvalide, extraire, lire_texte

PRIX = SpecChamp("prix", "nombre", True)
TITRE = SpecChamp("titre", "texte", True)
DESCRIPTION = SpecChamp("description", "texte", True)
VILLE = SpecChamp("ville", "texte", True)
DATE = SpecChamp("date", "texte", True)
LIEN = SpecChamp("lien", "lien", True)
IDENTIFIANT = SpecChamp("reference", "texte", True)
CHAMPS = [TITRE, PRIX, DESCRIPTION, VILLE, DATE, LIEN]

ANNONCE = {
    "list_id": 4100200300,
    "subject": "Mini PC Aquila 16 Go",
    "body": "Machine révisée, remise en main propre.",
    "price": [149],
    "price_cents": 14900,
    "location": {"city": "Lorient", "department_name": "Morbihan", "zipcode": "56100"},
    "first_publication_date": "2026-11-28 14:03:11",
    "index_date": "2026-12-04 08:15:00",
    "url": "https://exemple.test/annonce/4100200300",
    "images": {"nb_images": 1, "urls": ["https://exemple.test/media/1.jpg"]},
}


def _bloc(nb_annonces: int = 5) -> dict:
    annonces = [{**ANNONCE, "list_id": 4100200300 + i, "subject": f"Mini PC {i}"} for i in range(nb_annonces)]
    return {
        "props": {
            "pageProps": {
                "breadcrumb": [{"label": f"Rubrique {i}", "url": f"https://exemple.test/c/{i}"} for i in range(4)],
                "categories": [{"label": f"Cat {i}", "url": f"https://exemple.test/c/{i}"} for i in range(30)],
                "searchData": {"ads": annonces, "total": 13, "max_pages": 3},
            }
        }
    }


# ── le bon tableau parmi les leurres ───────────────────────────────────────────────────────────────────────────


def test_le_tableau_choisi_est_celui_qui_couvre_le_plus_de_champs_pas_le_premier_ni_le_plus_grand():
    liste = _meilleure_liste(_bloc(), CHAMPS)
    assert liste and liste[0]["subject"].startswith("Mini PC"), liste[:1]
    assert len(liste) == 5  # les 30 rubriques sont plus longues, les 4 liens viennent avant : aucune ne gagne


def test_a_egalite_de_champs_le_plus_long_gagne_encore():
    valeur = {"a": [{"url": "x", "label": "a"}] * 2, "b": [{"url": "y", "label": "b"}] * 6}
    assert len(_meilleure_liste(valeur, [TITRE, LIEN])) == 6


def test_un_champ_imbrique_compte_dans_le_choix_du_tableau():
    """Sans `location.city`, ce tableau (titre, prix, ville) ne l'emporterait pas sur celui de quatre champs plats."""
    plat = [{"title": "t", "price": 1, "url": "u", "text": "x"}]
    imbrique = [{"subject": "t", "price": [1], "location": {"city": "Vannes"}, "url": "u", "body": "d"}]
    assert _meilleure_liste({"plat": plat, "annonces": imbrique}, [TITRE, PRIX, VILLE, DESCRIPTION, LIEN]) == imbrique


# ── chemins imbriqués, prix en liste ───────────────────────────────────────────────────────────────────────────


def test_la_ville_se_lit_dans_location_city():
    assert chemin_json(VILLE, ANNONCE) == ("location.city", False)


def test_la_ville_n_est_lue_que_dans_un_objet_qui_porte_un_lieu():
    """Un objet `images` ou `attributes` n'est pas fouillé pour un champ qui n'a rien à y faire."""
    assert chemin_json(VILLE, {"images": {"city": "x"}, "subject": "t"}) is None


def test_deux_sous_cles_de_ville_ne_sont_pas_devinees():
    assert chemin_json(VILLE, {"location": {"city": "a", "town": "b"}}) is None


def test_le_prix_en_liste_est_le_premier_nombre():
    sans_centimes = {k: v for k, v in ANNONCE.items() if k != "price_cents"}
    assert chemin_json(PRIX, sans_centimes) == ("price[0]", False)
    assert [ligne["prix"] for ligne in _lignes_json([sans_centimes], [PRIX], "https://exemple.test/", 10)] == [149]
    # le même objet porte le prix en centimes : c'est lui, divisé par 100 (le prix exact)
    assert chemin_json(PRIX, ANNONCE) == ("price_cents", False)
    assert [ligne["prix"] for ligne in _lignes_json([ANNONCE], [PRIX], "https://exemple.test/", 10)] == [149]


def test_un_prix_liste_vide_ou_sans_nombre_reste_vide():
    ligne = _lignes_json([{"price": [], "subject": "t"}, {"price": ["sur demande"], "subject": "u"}], [PRIX], "x", 10)
    assert [x["prix"] for x in ligne] == [None, None]


def test_une_liste_de_textes_n_est_pas_un_prix_pour_un_champ_texte():
    assert chemin_json(TITRE, {"title": ["a", "b"]}) is None


def test_les_lignes_de_l_annonce_complete():
    ligne = _lignes_json([ANNONCE], CHAMPS, "https://exemple.test/", 10)[0]
    assert ligne == {
        "titre": "Mini PC Aquila 16 Go",
        "prix": 149,
        "description": "Machine révisée, remise en main propre.",
        "ville": "Lorient",
        "date": "2026-11-28 14:03:11",
        "lien": "https://exemple.test/annonce/4100200300",
    }


# ── lexique ────────────────────────────────────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("champ", "cle"),
    [
        (TITRE, "subject"),
        (DESCRIPTION, "body"),
        (DATE, "first_publication_date"),
        (DATE, "index_date"),
        (IDENTIFIANT, "list_id"),
    ],
)
def test_le_lexique_reconnait_la_cle_seule(champ, cle):
    assert _cle_json(champ, [cle, "autre_chose"], [{cle: "x", "autre_chose": 1}]) == cle


def test_la_date_de_premiere_publication_gagne_sur_la_date_de_remontee():
    cles = ["index_date", "first_publication_date", "list_id"]
    assert _cle_json(DATE, cles, [dict.fromkeys(cles, "2026-11-28")]) == "first_publication_date"


def test_deux_dates_aussi_proches_restent_ambigues():
    cles = ["start_date", "end_date"]
    assert _cle_json(DATE, cles, [dict.fromkeys(cles, "2026-11-28")]) is None


def test_la_demande_reste_comprise_comme_avant():
    for mot in ("titre", "prix", "description", "ville", "date", "lien"):
        assert PAR_MOT[mot].nom == mot
    assert concept_du_champ("reference") is not None


# ── la suite `page=N`, lue dans le même bloc ───────────────────────────────────────────────────────────────────


ADRESSE = "https://exemple.test/recherche?text=mini%20pc"


def test_page_n_avec_max_pages_du_bloc():
    suivi = reconnaitre(ADRESSE, _bloc(), 5, bloc="next_data")
    assert suivi is not None
    assert suivi.regle == {
        "suite": {"parametre": "page", "dernier": "props.pageProps.searchData.max_pages", "bloc": "next_data"}
    }


def test_page_n_avec_le_total_du_bloc_quand_max_pages_manque():
    valeur = _bloc()
    del valeur["props"]["pageProps"]["searchData"]["max_pages"]
    suivi = reconnaitre(ADRESSE, valeur, 5, bloc="next_data")
    assert suivi is not None
    assert suivi.regle == {
        "suite": {"parametre": "page", "total": "props.pageProps.searchData.total", "lot": 5, "bloc": "next_data"}
    }


def test_sans_max_pages_ni_total_rien_n_est_devine():
    valeur = _bloc()
    for cle in ("max_pages", "total"):
        del valeur["props"]["pageProps"]["searchData"][cle]
    assert reconnaitre(ADRESSE, valeur, 5, bloc="next_data") is None


def test_un_total_plus_petit_que_le_lot_n_est_pas_un_total():
    valeur = _bloc()
    del valeur["props"]["pageProps"]["searchData"]["max_pages"]
    valeur["props"]["pageProps"]["searchData"]["total"] = 2
    assert reconnaitre(ADRESSE, valeur, 5, bloc="next_data") is None


def test_une_api_sans_parametre_de_page_garde_son_comportement():
    """Hors d'un bloc de page, un `total_pages` sans paramètre `page` dans l'adresse ne fait rien deviner."""
    assert reconnaitre("https://exemple.test/api/lots", {"items": [{"id": 1}], "total_pages": 4}, 1) is None


RECETTE = """recette: 1
nom: essai
hotes: [localhost]
depart: [{{url: 'http://localhost/recherche?text=a', type: liste}}]
rythme: libre
pages:
  liste:
    url: '^/recherche'
    enregistrements:
      - {{collection: annonces, cle: id, json: {{bloc: next_data, elements: "props.pageProps.searchData.ads[*]"}},
         champs: {{id: {{json: list_id}}}}}}
    suivre:
      - {{suite: {suite}, vers: liste}}
"""


def _html(valeur: dict) -> str:
    return f'<html><head><script id="__NEXT_DATA__" type="application/json">{json.dumps(valeur)}</script></head></html>'


def _liens(suite: str, valeur: dict, adresse: str = "http://localhost/recherche?text=a") -> list[str]:
    resultat = extraire(lire_texte(RECETTE.format(suite=suite)), _html(valeur), adresse, "liste")
    return [lien.adresse for lien in resultat.liens]


DERNIER = "{parametre: page, dernier: props.pageProps.searchData.max_pages, bloc: next_data}"
TOTAL = "{parametre: page, total: props.pageProps.searchData.total, lot: 5, bloc: next_data}"


def test_la_recette_suit_les_pages_jusqu_a_max_pages():
    assert _liens(DERNIER, _bloc()) == ["http://localhost/recherche?text=a&page=2"]
    assert _liens(DERNIER, _bloc(), "http://localhost/recherche?text=a&page=2") == [
        "http://localhost/recherche?text=a&page=3"
    ]
    assert _liens(DERNIER, _bloc(), "http://localhost/recherche?text=a&page=3") == []


def test_la_recette_suit_les_pages_jusqu_au_total_divise_par_le_lot():
    assert _liens(TOTAL, _bloc()) == ["http://localhost/recherche?text=a&page=2"]
    assert _liens(TOTAL, _bloc(), "http://localhost/recherche?text=a&page=2") == [
        "http://localhost/recherche?text=a&page=3"
    ]
    assert _liens(TOTAL, _bloc(), "http://localhost/recherche?text=a&page=3") == []  # 13 annonces, 5 par page : 3 pages


def test_une_page_sans_annonce_n_ouvre_pas_de_suite():
    valeur = _bloc(0)
    assert _liens(DERNIER, valeur) == []


def test_une_page_sans_le_bloc_n_ouvre_pas_de_suite():
    resultat = extraire(
        lire_texte(RECETTE.format(suite=DERNIER)), "<html></html>", "http://localhost/recherche", "liste"
    )
    assert resultat.liens == []


def test_bloc_sans_signe_de_fin_est_refuse_a_la_lecture_de_la_recette():
    with pytest.raises(RecetteInvalide):
        lire_texte(RECETTE.format(suite="{parametre: page, bloc: next_data}"))


def test_bloc_mal_nomme_est_refuse():
    with pytest.raises(RecetteInvalide):
        lire_texte(RECETTE.format(suite="{parametre: page, dernier: a.b, bloc: n'importe quoi}"))


def test_dernier_sans_bloc_reste_refuse_sur_une_page_html():
    with pytest.raises(RecetteInvalide):
        lire_texte(RECETTE.format(suite="{parametre: page, dernier: props.pageProps.searchData.max_pages}"))


def test_lot_sans_total_est_refuse():
    with pytest.raises(RecetteInvalide):
        lire_texte(RECETTE.format(suite="{parametre: page, dernier: a.b, lot: 5, bloc: next_data}"))


def test_le_bloc_de_la_page_est_bien_lu_comme_le_bloc_de_la_suite():
    assert lire_bloc(_html(_bloc()), "next_data").trouve
