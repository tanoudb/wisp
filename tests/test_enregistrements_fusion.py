"""`fusion: true` : un enregistrement lu à deux niveaux (la liste puis la fiche) complète celui qui a la même clé au
lieu de le remplacer. Sans `fusion`, le comportement d'avant (le dernier lu remplace) ne change pas."""

import pytest

from wisp.etat import Etat
from wisp.recettes import Enregistrement, RecetteInvalide, extraire, lire_texte

QUAND = "2026-12-04T10:00:00+00:00"


@pytest.fixture
def etat(tmp_path):
    e = Etat(tmp_path / "etat.sqlite3")
    yield e
    e.fermer()


@pytest.fixture
def passe(etat):
    return etat.ouvrir_passe(
        recette="essai",
        empreinte="sha256:abc",
        texte_recette="recette: 1\n",
        chemin_recette="x.yaml",
        moteur={"nom": "http"},
        options={},
        quand=QUAND,
    )


def lire(etat, passe, adresse, type_, enregistrement):
    etat.empiler(passe, [(adresse, type_)])
    etat.terminer_page(
        etat.prochaine(passe), etat="faite", statut=200, decision="ok", quand=QUAND, enregistrements=[enregistrement]
    )


def donnees(cle, **reste):
    return {"lien": cle, **reste}


def test_la_fiche_complete_la_ligne_de_la_liste_sans_l_effacer(etat, passe):
    cle = "http://h/f1"
    lire(etat, passe, "http://h/liste", "liste", Enregistrement("x", (cle,), donnees(cle, titre="A"), fusion=True))
    lire(etat, passe, "http://h/f1", "fiche", Enregistrement("x", (cle,), donnees(cle, upc="u1"), fusion=True))
    (ligne,) = etat.enregistrements("x")
    assert ligne["titre"] == "A" and ligne["upc"] == "u1"


def test_une_valeur_vide_ne_remplace_pas_une_valeur_lue(etat, passe):
    cle = "http://h/f1"
    lire(etat, passe, "http://h/f1", "fiche", Enregistrement("x", (cle,), donnees(cle, upc="u1"), fusion=True))
    lire(etat, passe, "http://h/liste", "liste", Enregistrement("x", (cle,), donnees(cle, upc=None), fusion=True))
    assert etat.enregistrements("x")[0]["upc"] == "u1"


def test_sans_fusion_le_dernier_lu_remplace_comme_avant(etat, passe):
    cle = "http://h/f1"
    lire(etat, passe, "http://h/liste", "liste", Enregistrement("x", (cle,), donnees(cle, titre="A")))
    lire(etat, passe, "http://h/f1", "fiche", Enregistrement("x", (cle,), donnees(cle, upc="u1")))
    (ligne,) = etat.enregistrements("x")
    assert "titre" not in ligne and ligne["upc"] == "u1"


RECETTE = """recette: 1
nom: t
autorisation: banc
hotes: [127.0.0.1]
depart: [{url: 'http://127.0.0.1/', type: liste}]
pages:
  liste:
    url: '^/$'
    enregistrements:
      - collection: x
        cle: lien
        fusion: true
        similaires: "li"
        champs:
          lien: {css: "a", attribut: href, lien: true}
          titre: "a"
"""


def test_la_recette_accepte_fusion_et_l_enregistrement_la_porte():
    recette = lire_texte(RECETTE, "t")
    assert recette.pages["liste"].enregistrements[0].fusion is True
    page = '<html><body><ul><li><a href="/f1">A</a></li><li><a href="/f2">B</a></li></ul></body></html>'
    resultat = extraire(recette, page, "http://127.0.0.1/", "liste")
    assert [e.fusion for e in resultat.enregistrements] == [True, True]


def test_fusion_doit_etre_un_booleen():
    with pytest.raises(RecetteInvalide):
        lire_texte(RECETTE.replace("fusion: true", "fusion: souvent"), "t")
