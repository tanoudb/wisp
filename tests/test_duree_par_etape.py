"""La durée de chaque étape de la commande (où part le temps) : le compteur la tient, le rapport la dit."""

from __future__ import annotations

from wisp.requetes import Compteur


def test_les_durees_par_etape_s_additionnent_et_la_derniere_court_jusqu_a_maintenant():
    t = [100.0]
    c = Compteur(horloge=lambda: t[0])
    t[0] = 104.0
    c.passer_a("profil")  # le départ jusqu'ici compte pour le profil
    t[0] = 106.5
    c.passer_a("essai")
    t[0] = 107.0
    c.passer_a("récolte")
    t[0] = 115.0
    assert c.durees() == {"profil": 6.5, "essai": 0.5, "récolte": 8.0}
    assert c.ligne_des_durees() == "profil 6.5 s · essai 0.5 s · récolte 8.0 s"
    assert c.en_dict()["secondes_par_etape"] == {"profil": 6.5, "essai": 0.5, "récolte": 8.0}
