"""Détection auto-adaptative des clés JSON : par la forme des valeurs et par les objets imbriqués, pas un `if` par clé.

Règles génériques testées : (1) un champ dont la clé tient un objet est cherché dans cet objet par son concept
(`prices.currentPrice`) ; (2) un champ cherche une sous-clé dans n'importe quel objet de l'élément (`copy.title`) ;
(3) un champ texte dont le nom ne dit rien est trouvé par la forme de ses valeurs ; (4) les prix « non courants »
(`employee`, `initial`, `list`, `full`) sont écartés.
"""

from __future__ import annotations

from wisp.plan import _cle_json, chemin_json
from wisp.qualite import SpecChamp

PRIX = SpecChamp("prix", "nombre", True)
TITRE = SpecChamp("titre", "texte", True)


def test_chemin_json_descend_dans_un_objet_par_le_concept() -> None:
    assert chemin_json(PRIX, {"prices": {"currentPrice": 179.99}}) == ("prices.currentPrice", False)


def test_chemin_json_prix_nike_ecarte_employee_et_initial() -> None:
    # La structure réelle de Nike : trois clés de prix, deux « non courantes » écartées.
    element = {
        "prices": {
            "currency": "EUR",
            "currentPrice": 179.99,
            "employeePrice": 179.99,
            "initialPrice": 179.99,
        }
    }
    assert chemin_json(PRIX, element) == ("prices.currentPrice", False)


def test_chemin_json_titre_dans_un_objet_quelconque() -> None:
    # `copy` ne désigne pas le titre, mais sa sous-clé `title` oui.
    element = {"copy": {"title": "ACG Zegama Hike", "subTitle": "Chaussure de randonnée"}}
    assert chemin_json(TITRE, element) == ("copy.title", False)


def test_chemin_json_ambigu_dans_l_objet_reste_vide() -> None:
    # Deux sous-clés de prix valides : rien n'est deviné.
    assert chemin_json(PRIX, {"prices": {"price": 1.0, "amount": 2.0}}) is None


def test_cle_json_par_la_forme_quand_le_nom_ne_dit_rien() -> None:
    produits = [
        {"copy": "ACG Lowcate", "productCode": "DV1234-001", "pdpUrl": "/fr/t/1"},
        {"copy": "ACG Rufus", "productCode": "DV5678-002", "pdpUrl": "/fr/t/2"},
        {"copy": "ACG Mountain Fly", "productCode": "DV9012-003", "pdpUrl": "/fr/t/3"},
    ]
    assert _cle_json(TITRE, produits[0].keys(), produits) == "copy"


def test_cle_json_par_la_forme_ambigu_reste_vide() -> None:
    produits = [
        {"copy": "ACG Lowcate", "name": "ACG Lowcate"},
        {"copy": "ACG Rufus", "name": "ACG Rufus"},
    ]
    assert _cle_json(TITRE, produits[0].keys(), produits) is None
