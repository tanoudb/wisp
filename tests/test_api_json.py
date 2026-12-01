"""Décrire une réponse JSON reçue par une page (`api_json.decrire`) : forme, clés, liste principale, données."""

from __future__ import annotations

import json

from wisp.api_json import decrire


def reponse(corps, **kw):
    brut = corps if isinstance(corps, (str, bytes)) else json.dumps(corps)
    return decrire("http://127.0.0.1/api/x?y=1", "GET", kw.pop("statut", 200), "application/json", brut, **kw)


def test_un_objet_avec_une_liste_donne_le_chemin_des_elements():
    r = reponse({"count": 7, "results": [{"id": 1, "texte": "A" * 40}, {"id": 2}], "next": None})
    assert r.lisible and r.forme == "objet" and r.cles == ("count", "results", "next")
    assert r.elements == 2 and r.liste == "results[*]" and r.donnees
    assert r.methode == "GET" and r.statut == 200 and r.type_contenu == "application/json"


def test_un_tableau_a_la_racine():
    r = reponse([{"id": i, "texte": "x" * 20} for i in range(5)])
    assert r.forme == "tableau de 5 éléments" and r.cles == ("id", "texte") and r.elements == 5 and r.liste == "[*]"
    assert r.donnees


def test_un_petit_objet_sans_liste_n_est_pas_un_jeu_de_donnees():
    r = reponse({"debug": False, "version": "1.2"})
    assert r.lisible and r.elements is None and r.liste is None and not r.donnees


def test_une_liste_vide_ou_un_tout_petit_corps_ne_portent_pas_de_donnees():
    assert not reponse({"results": []}).donnees
    assert not reponse({"r": [1]}).donnees  # moins de 100 octets : pas un jeu de données


def test_la_liste_principale_est_la_plus_longue():
    r = reponse({"tags": ["a", "b"], "films": [{"titre": "t" * 30} for _ in range(4)]})
    assert r.elements == 4 and r.liste == "films[*]"


def test_une_cle_qui_n_est_pas_un_chemin_sans_ambiguite_n_a_pas_de_chemin():
    r = reponse({"mes résultats": [{"a": "x" * 50}] * 3})
    assert r.elements == 3 and r.liste is None  # `evaluer` n'accepte ni espace, ni point, ni crochet dans une clé


def test_un_json_illisible_est_decrit_sans_lever():
    for corps in ('{"results": [', "", b"\xff\xfe", "NaN", "<html></html>"):
        r = reponse(corps)
        assert not r.lisible and not r.donnees and r.cles == () and r.forme


def test_un_corps_trop_gros_n_est_pas_lu():
    r = decrire("http://127.0.0.1/a", "GET", 200, "application/json", None, octets=50_000_000)
    assert not r.lisible and r.octets == 50_000_000 and "trop" in r.forme


def test_une_erreur_http_ne_porte_pas_de_donnees():
    assert not reponse({"results": [{"a": "x" * 80}] * 3}, statut=404).donnees


def test_le_nombre_d_octets_est_celui_du_corps_en_octets():
    assert reponse('{"é": [1, 2, 3]}').octets == len('{"é": [1, 2, 3]}'.encode())


def test_les_cles_et_les_adresses_hostiles_sont_decrites_telles_quelles():
    """Rien n'est nettoyé ici : l'écriture (texte du profil, JSON ASCII) s'en charge à la sortie."""
    r = reponse({"cl\x9b‮": [{"a": "x" * 80}] * 3})
    assert r.cles == ("cl\x9b‮",)
