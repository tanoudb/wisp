"""Étape 3, partie 1 : la demande en langage simple devient une liste de champs typés, sans modèle de langue."""

from __future__ import annotations

import pytest

from wisp.demande import Demande, comprendre


def noms(d: Demande) -> list[tuple[str, str, bool]]:
    return [(c.nom, c.type, c.obligatoire) for c in d.champs]


def test_la_demande_type_du_parcours():
    d = comprendre("prix, ville, surface et lien de chaque annonce")
    assert noms(d) == [
        ("prix", "nombre", True),
        ("ville", "texte", True),
        ("surface", "nombre", True),
        ("lien", "lien", True),
    ]
    assert d.entite == "annonce" and d.collection == "annonces"
    assert d.ambigus == () and d.inconnus == ()


def test_les_articles_les_verbes_d_entree_et_les_accents_sont_absorbes():
    d = comprendre("Donne-moi le prix, la surface, l'adresse web et le nombre de pièces de toutes les annonces")
    assert noms(d) == [
        ("prix", "nombre", True),
        ("surface", "nombre", True),
        ("lien", "lien", True),
        ("pieces", "entier", True),
    ]


def test_un_mot_inconnu_devient_un_champ_texte_et_le_dit():
    d = comprendre("prix, orientation, exposition")
    assert noms(d) == [("prix", "nombre", True), ("orientation", "texte", True), ("exposition", "texte", True)]
    assert d.inconnus == ("orientation", "exposition")


def test_le_vocabulaire_comprend_le_francais_et_l_anglais():
    d = comprendre("title, price, link, author, tags, code postal, capitale et superficie")
    assert [(c.nom, c.type) for c in d.champs] == [
        ("titre", "texte"),
        ("prix", "nombre"),
        ("lien", "lien"),
        ("auteur", "texte"),
        ("etiquettes", "texte"),
        ("code_postal", "texte"),
        ("capitale", "texte"),
        ("surface", "nombre"),
    ]
    assert d.inconnus == ()


def test_un_mot_ambigu_n_est_jamais_devine():
    d = comprendre("prix, adresse et ville")
    assert [c.nom for c in d.champs] == ["prix", "ville"]
    assert len(d.ambigus) == 1
    assert d.ambigus[0].mot == "adresse"
    lectures = " ".join(d.ambigus[0].lectures)
    assert "adresse web" in lectures and "adresse postale" in lectures


def test_les_deux_lectures_de_l_adresse_se_distinguent_par_les_mots():
    d = comprendre("adresse postale et adresse web")
    assert noms(d) == [("adresse_postale", "texte", True), ("lien", "lien", True)]
    assert d.ambigus == ()


def test_facultatif():
    d = comprendre("prix, ville (facultatif), surface si possible, lien")
    assert noms(d) == [
        ("prix", "nombre", True),
        ("ville", "texte", False),
        ("surface", "nombre", False),
        ("lien", "lien", True),
    ]


def test_deux_mots_pour_le_meme_champ_n_en_font_qu_un():
    d = comprendre("prix, tarif, url, lien")
    assert [c.nom for c in d.champs] == ["prix", "lien"]


def test_les_champs_sont_acceptes_par_le_plan():
    from wisp.plan import lire_champs

    d = comprendre("prix, ville, lien")
    assert [c.nom for c in lire_champs(d.en_texte_de_champs())] == ["prix", "ville", "lien"]


@pytest.mark.parametrize("texte", ["", "   ", "de chaque annonce", ",,,"])
def test_une_demande_vide_est_refusee(texte):
    with pytest.raises(ValueError, match="aucun champ"):
        comprendre(texte)


def test_une_demande_trop_longue_est_refusee():
    with pytest.raises(ValueError, match="trop longue"):
        comprendre("prix, " * 400)


def test_pas_de_collection_sans_entite():
    d = comprendre("prix, ville")
    assert d.entite is None and d.collection == "enregistrements"


def test_l_affichage_dit_les_types():
    d = comprendre("prix, ville, lien")
    texte = d.texte()
    assert "prix (nombre)" in texte and "lien (adresse)" in texte and "tous obligatoires" in texte


@pytest.mark.parametrize(
    ("mot", "nom"),
    [("description", "description"), ("marque", "marque"), ("durée", "duree"), ("montant", "prix"), ("unité", "unite")],
)
def test_un_mot_qui_commence_comme_un_article_n_est_pas_coupe(mot, nom):
    """« description » commence par « des », « marque » par « ma », « durée » par « du » : seul un article suivi d'un
    espace (ou d'une apostrophe : « l'adresse ») est absorbé, jamais le début d'un mot."""
    assert [c.nom for c in comprendre(f"titre, {mot}").champs][1] == nom


def test_les_articles_collés_par_une_apostrophe_sont_encore_absorbes():
    assert [c.nom for c in comprendre("l'adresse web, le prix, des notes").champs] == ["lien", "prix", "notes"]
