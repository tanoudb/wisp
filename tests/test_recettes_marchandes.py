"""Deux gestes de recette que les plateformes marchandes demandent : `dans` (un enregistrement par sous-élément, qui
garde son parent : une variante garde son prix propre et lit le titre de son produit) et `diviseur` (un prix en
centimes devient un nombre)."""

import pytest

from wisp.recettes import RecetteInvalide, extraire, lire_texte

ADRESSE = "http://127.0.0.1:8765/products.json"

MODELE = """
recette: 1
nom: essai
hotes: [127.0.0.1]
depart: [{{url: 'http://127.0.0.1:8765/products.json', type: api}}]
pages:
  api:
    url: '^/products'
    reponse: json
    enregistrements:
      - collection: produits
        cle: lien
        json: {{bloc: reponse, elements: "products[*]"{dans}}}
        champs:
{champs}
"""

CHAMPS_VARIANTES = """          lien: {json: "parent.handle"}
          titre: {json: "parent.title"}
          prix: {json: "price", format: nombre, decimale: point}"""

DONNEES = (
    '{"products": [{"handle": "a", "title": "Chemise", "variants": [{"price": "10.50"}, {"price": "12.00"}]},'
    ' {"handle": "b", "title": "Sac", "variants": [{"price": "5.00"}]}, {"handle": "c", "title": "Vide"}]}'
)


def lire(champs=CHAMPS_VARIANTES, dans=', dans: "variants[*]"', corps=DONNEES):
    recette = lire_texte(MODELE.format(champs=champs, dans=dans))
    return extraire(recette, corps, ADRESSE, "api")


def test_chaque_variante_est_un_enregistrement_avec_son_prix_et_le_titre_de_son_produit():
    lignes = [e.donnees for e in lire().enregistrements]
    assert [(ligne["titre"], ligne["prix"]) for ligne in lignes] == [("Chemise", 10.5), ("Chemise", 12.0), ("Sac", 5.0)]


def test_un_produit_sans_variante_ne_donne_aucune_ligne():
    assert len(lire().enregistrements) == 3


def test_le_parent_ne_cache_pas_les_champs_de_la_variante():
    champs = '          lien: {json: "parent.handle"}\n          prix: {json: "price", format: nombre, decimale: point}'
    assert lire(champs).enregistrements[0].donnees["prix"] == 10.5


def test_un_prix_en_centimes_se_divise():
    champs = '          lien: {json: "slug"}\n          prix: {json: "prices.price", format: nombre, diviseur: 100}'
    corps = '{"products": [{"slug": "a", "prices": {"price": "1999"}}, {"slug": "b", "prices": {"price": 500}}]}'
    lignes = [e.donnees["prix"] for e in lire(champs, dans="", corps=corps).enregistrements]
    assert lignes == [19.99, 5.0]


def test_diviseur_ne_va_qu_avec_un_format_numerique():
    champs = '          lien: {json: "slug"}\n          prix: {json: "p", diviseur: 100}'
    with pytest.raises(RecetteInvalide, match="diviseur"):
        lire(champs, dans="")


# --- gabarit : un texte construit avec des valeurs du JSON, ou une constante ----------------------------------------


def test_un_gabarit_construit_le_lien_de_chaque_variante_et_une_constante_donne_la_devise():
    champs = """          lien: {gabarit: "/products/{parent.handle}?variant={id}", lien: true}
          devise: {gabarit: "EUR"}"""
    corps = '{"products": [{"handle": "a", "variants": [{"id": 7}, {"id": 8}]}]}'
    lignes = [e.donnees for e in lire(champs, corps=corps).enregistrements]
    assert [(ligne["lien"], ligne["devise"]) for ligne in lignes] == [
        ("http://127.0.0.1:8765/products/a?variant=7", "EUR"),
        ("http://127.0.0.1:8765/products/a?variant=8", "EUR"),
    ]


def test_un_gabarit_dont_une_valeur_manque_donne_un_champ_vide_jamais_un_texte_a_trous():
    champs = '          lien: {json: "parent.handle"}\n          ref: {gabarit: "X-{sku}"}'
    corps = '{"products": [{"handle": "a", "variants": [{"sku": "s1"}, {"id": 8}]}]}'
    lignes = [e.donnees for e in lire(champs, corps=corps).enregistrements]
    assert [ligne["ref"] for ligne in lignes] == ["X-s1", None]


def test_un_gabarit_ne_se_combine_pas_avec_un_chemin():
    champs = '          lien: {json: "slug", gabarit: "x"}'
    with pytest.raises(RecetteInvalide, match="gabarit"):
        lire(champs, dans="")
