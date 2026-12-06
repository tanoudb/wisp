"""Étape 8 : le rangement des méthodes gagnantes (`wisp.methodes_gardees`) : la clé (site, forme d'adresse, champs),
l'écriture atomique et versionnée, rien de secret, une mémoire abîmée ignorée."""

from __future__ import annotations

import json

import pytest

from wisp import methodes_gardees as mg

CHAMPS = ("titre", "prix:nombre", "lien:lien")


def souvenir(cle, **en_plus):
    base = {
        "hote": cle.hote,
        "forme": cle.forme,
        "champs": list(cle.champs),
        "collection": "annonces",
        "methode": "M6",
        "adresse": "http://exemple.test/annonces?ville=lyon",
        "recette": "recette: 1\nnom: x\nautorisation: accord\nmoteur: auto\n",
        "signatures": {"collection": "annonces", "methode": "M6", "champs": {}},
    }
    return mg.Souvenir(**{**base, **en_plus})


def test_la_forme_d_adresse_ignore_les_valeurs_et_les_numeros():
    a = mg.cle_de("http://exemple.test/annonces/12?ville=lyon&page=2", CHAMPS)
    b = mg.cle_de("http://exemple.test/annonces/987?page=7&ville=paris", CHAMPS)
    assert a.forme == b.forme and a.empreinte == b.empreinte
    assert a.forme == "/annonces/{n}?page&ville"


def test_un_autre_hote_un_autre_chemin_d_autres_parametres_ou_champs_font_une_autre_cle():
    base = mg.cle_de("http://exemple.test/annonces?ville=lyon", CHAMPS)
    for autre in (
        mg.cle_de("http://autre.test/annonces?ville=lyon", CHAMPS),
        mg.cle_de("http://exemple.test/biens?ville=lyon", CHAMPS),
        mg.cle_de("http://exemple.test/annonces?quartier=lyon", CHAMPS),
        mg.cle_de("http://exemple.test/annonces?ville=lyon", ("titre", "lien:lien")),
    ):
        assert autre.empreinte != base.empreinte
    assert mg.cle_de("http://EXEMPLE.test./annonces?ville=1", CHAMPS).hote == base.hote


def test_l_ordre_des_champs_ne_change_pas_la_cle():
    a = mg.cle_de("http://e.test/", ("a", "b:nombre"))
    assert a.empreinte == mg.cle_de("http://e.test/", ("b:nombre", "a")).empreinte


def test_ecrire_puis_lire_rend_le_meme_souvenir(tmp_path):
    memoire = mg.Memoire(tmp_path)
    cle = mg.cle_de("http://exemple.test/annonces?ville=lyon", CHAMPS)
    memoire.ecrire(cle, souvenir(cle, cout={"secondes": 2.5, "requetes": 14}))
    lu, avertissements = memoire.lire(cle)
    assert avertissements == [] and lu is not None
    assert lu.methode == "M6" and lu.cout == {"secondes": 2.5, "requetes": 14} and lu.passes == 1
    memoire.ecrire(cle, souvenir(cle))
    assert memoire.lire(cle)[0].passes == 2


def test_l_ecriture_est_atomique_et_versionnee(tmp_path):
    memoire = mg.Memoire(tmp_path)
    cle = mg.cle_de("http://exemple.test/", CHAMPS)
    chemin = memoire.ecrire(cle, souvenir(cle))
    assert json.loads(chemin.read_text(encoding="utf-8"))["version"] == mg.VERSION
    assert [p.name for p in chemin.parent.iterdir()] == [chemin.name]  # aucun fichier temporaire oublié


def test_l_autorisation_n_est_pas_gardee(tmp_path):
    memoire = mg.Memoire(tmp_path)
    cle = mg.cle_de("http://exemple.test/", CHAMPS)
    chemin = memoire.ecrire(cle, souvenir(cle, recette="recette: 1\nautorisation: accord confidentiel du client\n"))
    assert "confidentiel" not in chemin.read_text(encoding="utf-8")


@pytest.mark.parametrize(
    "recette",
    [
        "recette: 1\npages:\n  p:\n    entetes:\n      Cookie: a=b\n",
        "recette: 1\npages:\n  p:\n    entetes:\n      Authorization: Bearer x\n",
        "recette: 1\npages:\n  p:\n    entetes:\n      X-Api-Key: abc\n",
        "recette: 1\npages:\n  p:\n    entetes:\n      csrf-token: abc\n",
    ],
)
def test_une_methode_avec_un_en_tete_d_identification_n_est_jamais_gardee(tmp_path, recette):
    memoire = mg.Memoire(tmp_path)
    cle = mg.cle_de("http://exemple.test/", CHAMPS)
    with pytest.raises(mg.NonGardable):
        memoire.ecrire(cle, souvenir(cle, recette=recette))
    assert memoire.lister() == []


def test_le_nom_du_champ_de_curseur_d_une_pagination_n_est_pas_un_jeton(tmp_path):
    recette = (
        "recette: 1\npages:\n  api:\n    suivre:\n    - suite:\n        jeton: next_cursor\n        parametre: page\n"
    )
    memoire = mg.Memoire(tmp_path)
    cle = mg.cle_de("http://exemple.test/api", CHAMPS)
    memoire.ecrire(cle, souvenir(cle, recette=recette))
    assert memoire.lire(cle)[0] is not None


def test_un_fichier_illisible_est_ignore_avec_un_avertissement(tmp_path):
    memoire = mg.Memoire(tmp_path)
    cle = mg.cle_de("http://exemple.test/", CHAMPS)
    chemin = memoire.ecrire(cle, souvenir(cle))
    for abime in ("{pas du json", "[]", json.dumps({"version": 99}), json.dumps({"version": mg.VERSION})):
        chemin.write_text(abime, encoding="utf-8")
        lu, avertissements = memoire.lire(cle)
        assert lu is None and len(avertissements) == 1 and "ignorée" in avertissements[0]


def test_un_souvenir_d_un_autre_site_n_est_jamais_rendu(tmp_path):
    memoire = mg.Memoire(tmp_path)
    cle = mg.cle_de("http://exemple.test/annonces", CHAMPS)
    autre = mg.cle_de("http://autre.test/annonces", CHAMPS)
    chemin = memoire.ecrire(cle, souvenir(cle))
    destination = memoire.chemin(autre)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(chemin.read_text(encoding="utf-8"), encoding="utf-8")  # copié à la main chez l'autre
    lu, avertissements = memoire.lire(autre)
    assert lu is None and avertissements


def test_lister_et_oublier_par_site(tmp_path):
    memoire = mg.Memoire(tmp_path)
    a, b, c = (mg.cle_de(u, CHAMPS) for u in ("http://a.test/x", "http://a.test/y", "http://b.test/x"))
    for cle in (a, b, c):
        memoire.ecrire(cle, souvenir(cle))
    assert {(s.hote, s.forme) for s in memoire.lister()} == {("a.test", "/x"), ("a.test", "/y"), ("b.test", "/x")}
    assert memoire.oublier("a.test", empreinte=a.empreinte) == 1
    assert memoire.lire(a)[0] is None and memoire.lire(b)[0] is not None
    assert memoire.oublier("A.test") == 1
    assert [s.hote for s in memoire.lister()] == ["b.test"]
    assert memoire.oublier("inconnu.test") == 0


def test_un_fichier_abime_n_empeche_pas_de_lister(tmp_path):
    memoire = mg.Memoire(tmp_path)
    cle = mg.cle_de("http://a.test/x", CHAMPS)
    memoire.ecrire(cle, souvenir(cle))
    (tmp_path / "a.test" / "abime.json").write_text("{", encoding="utf-8")
    assert [s.hote for s in memoire.lister()] == ["a.test"]
    assert memoire.avertissements_de_liste and "abime.json" in memoire.avertissements_de_liste[0]


def test_le_dossier_vient_de_la_variable_et_sinon_de_l_etat_de_l_utilisateur(monkeypatch, tmp_path):
    monkeypatch.setenv("WISP_METHODES", str(tmp_path / "ici"))
    assert mg.dossier() == tmp_path / "ici"
    monkeypatch.delenv("WISP_METHODES")
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "etat"))
    assert mg.dossier() == tmp_path / "etat" / "wisp" / "methodes"
