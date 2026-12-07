"""Tour 3 des essais réels, partie 1 : le lien à correspondances s'écrit dans la recette (`gabarit` avec `|adresse` et
`|table:`, `tables`, `surveille`) et se lit de la même façon à la récolte : une valeur jamais vue ou un champ
surveillé qui change donnent un lien vide et une alerte. Extraits inventés."""

import pytest

from wisp.recettes import RecetteInvalide, extraire, lire_texte

ADRESSE = "http://127.0.0.1:8765/api.json"

MODELE = """
recette: 1
nom: essai
hotes: [127.0.0.1]
depart: [{url: 'http://127.0.0.1:8765/api.json', type: api}]
pages:
  api:
    url: '^/api'
    reponse: json
    enregistrements:
      - collection: annonces
        cle: id
        json: {bloc: reponse, elements: "ads[*]"}
        champs:
          id: {json: id}
          lien:
            gabarit: "/annonce/vente/{city|adresse}/{kind|table:genre}/{rooms|table:pieces}/{id}"
            lien: true
            tables:
              genre: {flat: appartement, house: maison}
              pieces: {1: 1piece, 2: 2pieces}
            surveille: {sale: vente}
"""
CORPS = """{"ads": [
  {"id": "a1", "city": "Saint-Étienne", "kind": "flat", "rooms": 1, "sale": "vente"},
  {"id": "a2", "city": "Lyon", "kind": "house", "rooms": 2, "sale": "vente"},
  {"id": "a3", "city": "Lyon", "kind": "flat", "rooms": 7, "sale": "vente"},
  {"id": "a4", "city": "Lyon", "kind": "flat", "rooms": 2, "sale": "location"},
  {"id": "a5", "city": "Lyon", "rooms": 2, "sale": "vente"}
]}"""


def lire(modele=MODELE):
    return extraire(lire_texte(modele), CORPS, ADRESSE, "api")


def test_le_lien_est_construit_avec_les_correspondances():
    liens = [e.donnees["lien"] for e in lire().enregistrements]
    assert liens[0] == "http://127.0.0.1:8765/annonce/vente/saint-etienne/appartement/1piece/a1"
    assert liens[1] == "http://127.0.0.1:8765/annonce/vente/lyon/maison/2pieces/a2"


def test_une_valeur_absente_de_la_table_donne_un_lien_vide_et_une_alerte():
    resultat = lire()
    assert resultat.enregistrements[2].donnees["lien"] is None
    assert any("rooms" in a and "7" in a for a in resultat.alertes)


def test_un_champ_surveille_qui_change_donne_un_lien_vide_et_une_alerte():
    resultat = lire()
    assert resultat.enregistrements[3].donnees["lien"] is None
    assert any("sale" in a and "location" in a for a in resultat.alertes)


def test_un_champ_absent_donne_un_lien_vide_et_une_alerte():
    resultat = lire()
    assert resultat.enregistrements[4].donnees["lien"] is None
    assert any("kind" in a and "absent" in a for a in resultat.alertes)


def test_une_table_non_ecrite_ou_un_filtre_inconnu_est_refuse():
    with pytest.raises(RecetteInvalide, match="table"):
        lire(MODELE.replace("genre: {flat: appartement, house: maison}", "autre: {flat: appartement}"))
    with pytest.raises(RecetteInvalide, match="filtre"):
        lire(MODELE.replace("{city|adresse}", "{city|majuscules}"))
    with pytest.raises(RecetteInvalide, match="gabarit"):
        lire(
            MODELE.replace(
                'gabarit: "/annonce/vente/{city|adresse}/{kind|table:genre}/{rooms|table:pieces}/{id}"', 'json: "id"'
            )
        )
