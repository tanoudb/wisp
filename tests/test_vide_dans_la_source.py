"""Tour 5, partie 2 : un vide qui vient de la source se dit, et se compte à part.

Origine : l'essai réel bienici du 07/12/2026 (16 h) : 4 annonces sur 112 (des flux d'un même réseau d'agences) ont
`"title": ""` dans l'API elle-même. Wisp a raison de laisser ce titre vide ; mais « titre 96 % » ne disait pas si le
site ne le donnait pas ou si Wisp ne l'avait pas lu. Une clé **présente avec une valeur vide** est marquée
`_vide_dans_la_source` ; une clé **absente** n'est pas un vide de la source (le chemin peut être faux). Rien ne se
remplit. Les données de ces tests sont inventées.
"""

from __future__ import annotations

import json

import pytest

from wisp.etat import Etat
from wisp.json_embarque import evaluer, vide_dans_la_source
from wisp.qualite import SpecCollection, controler, specs_de_recette
from wisp.recettes import extraire, lire_texte

QUAND = "2026-12-07T10:00:00+00:00"
ADRESSE = "http://127.0.0.1:8765/api.json"

RECETTE = """recette: 1
nom: essai
hotes: [127.0.0.1]
depart: [{url: 'http://127.0.0.1:8765/api.json', type: api}]
pages:
  api:
    url: '^/api\\.json'
    reponse: json
    enregistrements:
      - collection: annonces
        cle: lien
        json: {bloc: reponse, elements: "items[*]"}
        champs:
          lien: {json: "id"}
          titre: {json: "title"}
          prix: {json: "price", format: nombre}
          ville: {json: "lieu.city"}
"""


def _lire(items: list[dict]):
    resultat = extraire(lire_texte(RECETTE), json.dumps({"items": items}), ADRESSE, "api")
    return {e.donnees["lien"]: e for e in resultat.enregistrements}


# ── Les chemins JSON : une clé présente et vide, ou absente ──────────────────────────────────────────────────────────


@pytest.mark.parametrize("valeur", ["", "   ", None, []])
def test_une_cle_presente_avec_une_valeur_vide_est_un_vide_de_la_source(valeur):
    assert vide_dans_la_source({"title": valeur}, "title")


@pytest.mark.parametrize("element", [{}, {"autre": "x"}, {"lieu": None}, {"lieu": ""}])
def test_une_cle_absente_n_est_pas_un_vide_de_la_source(element):
    assert not vide_dans_la_source(element, "lieu.city")


def test_une_valeur_pleine_ou_zero_n_est_pas_un_vide():
    assert not vide_dans_la_source({"title": "A"}, "title")
    assert not vide_dans_la_source({"price": 0}, "price")  # zéro est une valeur, pas un vide
    assert not vide_dans_la_source({"ok": False}, "ok")


def test_evaluer_ne_rend_toujours_pas_les_null():
    assert evaluer({"title": None}, "title") == []  # le comportement d'avant ne change pas


# ── La lecture d'une recette marque le champ ─────────────────────────────────────────────────────────────────────────


def test_le_titre_vide_dans_l_api_est_marque_et_reste_vide():
    lues = _lire(
        [
            {"id": "a", "title": "", "price": 10, "lieu": {"city": "Lyon"}},
            {"id": "b", "title": "B", "price": 20, "lieu": {"city": "Nice"}},
            {"id": "c", "title": None, "price": 30, "lieu": {"city": "Metz"}},
        ]
    )
    assert lues["a"].donnees["titre"] in (None, "") and lues["a"].vides_source == ("titre",)
    assert lues["b"].vides_source == ()
    assert lues["c"].donnees["titre"] in (None, "") and lues["c"].vides_source == ("titre",)
    assert lues["a"].donnees["ville"] == "Lyon"  # rien d'autre ne change


def test_une_cle_absente_n_est_pas_marquee_et_reste_un_champ_non_lu():
    lues = _lire([{"id": "a", "price": 10, "lieu": {"city": "Lyon"}}, {"id": "b", "title": "B", "price": 20}])
    assert lues["a"].donnees["titre"] is None and lues["a"].vides_source == ()  # pas de clé `title` : non lu
    assert lues["b"].donnees["ville"] is None and lues["b"].vides_source == ()  # pas de `lieu` : non lu


def test_un_prix_vide_dans_la_source_est_marque_aussi():
    lues = _lire([{"id": "a", "title": "A", "price": "", "lieu": {"city": "Lyon"}}])
    assert lues["a"].donnees["prix"] is None and lues["a"].vides_source == ("prix",)


# ── L'état garde la marque, la fusion aussi ──────────────────────────────────────────────────────────────────────────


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


def _ecrire(etat, passe, adresse, type_, enregistrement):
    etat.empiler(passe, [(adresse, type_)])
    etat.terminer_page(
        etat.prochaine(passe), etat="faite", statut=200, decision="ok", quand=QUAND, enregistrements=[enregistrement]
    )


def test_la_ligne_ecrite_porte_la_marque(etat, passe):
    from wisp.recettes import Enregistrement

    _ecrire(
        etat, passe, "http://h/a", "api",
        Enregistrement("x", ("k",), {"lien": "k", "titre": ""}, vides_source=("titre",)),
    )  # fmt: skip
    _ecrire(etat, passe, "http://h/b", "api", Enregistrement("x", ("j",), {"lien": "j", "titre": "B"}))
    lignes = {ligne["lien"]: ligne for ligne in etat.enregistrements("x")}
    assert lignes["k"]["_vide_dans_la_source"] == ["titre"]
    assert "_vide_dans_la_source" not in lignes["j"]


def test_une_fiche_qui_remplit_le_champ_efface_la_marque_de_la_liste(etat, passe):
    from wisp.recettes import Enregistrement

    _ecrire(
        etat, passe, "http://h/liste", "liste",
        Enregistrement("x", ("k",), {"lien": "k", "titre": ""}, vides_source=("titre",), fusion=True),
    )  # fmt: skip
    _ecrire(
        etat, passe, "http://h/k", "fiche",
        Enregistrement("x", ("k",), {"lien": "k", "titre": "Rempli"}, fusion=True),
    )  # fmt: skip
    (ligne,) = etat.enregistrements("x")
    assert ligne["titre"] == "Rempli" and "_vide_dans_la_source" not in ligne


def test_une_fiche_qui_ne_remplit_pas_le_champ_garde_la_marque_de_la_liste(etat, passe):
    from wisp.recettes import Enregistrement

    _ecrire(
        etat, passe, "http://h/liste", "liste",
        Enregistrement("x", ("k",), {"lien": "k", "titre": ""}, vides_source=("titre",), fusion=True),
    )  # fmt: skip
    _ecrire(
        etat, passe, "http://h/k", "fiche", Enregistrement("x", ("k",), {"lien": "k", "ville": "Lyon"}, fusion=True)
    )
    (ligne,) = etat.enregistrements("x")
    assert ligne["_vide_dans_la_source"] == ["titre"] and ligne["ville"] == "Lyon"


def test_une_base_d_avant_la_marque_se_lit_toujours(tmp_path):
    import sqlite3

    e = Etat(tmp_path / "e.sqlite3")
    e.fermer()
    cx = sqlite3.connect(tmp_path / "e.sqlite3")
    cx.execute("ALTER TABLE enregistrements DROP COLUMN vides")  # une base écrite avant la colonne
    cx.commit()
    cx.close()
    e = Etat(tmp_path / "e.sqlite3")  # la migration la rajoute
    assert e.enregistrements("x") == []
    e.fermer()


# ── Le contrôle de qualité compte les vides de la source à part ───────────────────────────────────────────────────────


def _controle(lignes: list[dict]):
    recette = lire_texte(RECETTE)
    return controler({"annonces": lignes}, specs_de_recette(recette), hotes=("127.0.0.1",))


def test_le_rapport_dit_titre_96_pour_cent_et_les_vides_dans_la_source():
    lignes = [
        {"lien": f"http://127.0.0.1:8765/a/{i}", "titre": "" if i < 4 else f"T{i}", "prix": 1.0, "ville": "Lyon"}
        | ({"_vide_dans_la_source": ["titre"]} if i < 4 else {})
        for i in range(100)
    ]
    controle = _controle(lignes)
    chiffres = controle.chiffres["annonces"]
    assert chiffres["completude"]["titre"] == pytest.approx(0.96)
    assert chiffres["vides_dans_la_source"] == {"titre": 4}
    from wisp.qualite import texte_du_rapport

    texte = texte_du_rapport(controle, "essai", 1)
    assert "titre" in texte and "4 vides dans la source" in texte
    assert isinstance(specs_de_recette(lire_texte(RECETTE))["annonces"], SpecCollection)


def test_un_vide_sans_marque_n_est_pas_compte_dans_la_source():
    lignes = [
        {"lien": f"http://127.0.0.1:8765/a/{i}", "titre": "" if i < 4 else f"T{i}", "prix": 1.0} for i in range(100)
    ]
    assert "vides_dans_la_source" not in _controle(lignes).chiffres["annonces"]


# ── L'essai du plan le compte aussi ──────────────────────────────────────────────────────────────────────────────────


def test_l_essai_marque_et_compte_le_titre_vide_de_l_api():
    from wisp.plan import Essai, Methode, ResultatMethode, _lignes_json, lire_champs
    from wisp.qualite import vides_dans_la_source as compter

    elements = [
        {"id": "a", "title": "", "price": 10},
        {"id": "b", "title": "B", "price": 20},
        {"id": "c", "price": 30},  # pas de clé `title` : non lue, pas un vide de la source
    ]
    champs = lire_champs("titre, prix, lien")
    lignes = _lignes_json(elements, champs, "http://h/", 20)
    assert lignes[0]["_vide_dans_la_source"] == ["titre"] and lignes[0]["titre"] in (None, "")
    assert "_vide_dans_la_source" not in lignes[1] and "_vide_dans_la_source" not in lignes[2]
    assert compter(lignes, champs) == {"titre": 1}
    resultat = ResultatMethode(1, Methode.M1, "retenue", enregistrements=3, par_champ={"titre": 1 / 3, "prix": 1.0})
    resultat.vides_dans_la_source = compter(lignes, champs)
    texte = "\n".join(Essai([resultat], Methode.M1, None, 1, 0.1, "v").journal())
    assert "titre 33% (1 vide dans la source)" in texte and "prix 100%" in texte
    assert "vides_dans_la_source" in Essai([resultat], Methode.M1, None, 1, 0.1, "v").en_dict()["methodes"][0]


def test_un_essai_sans_vide_de_la_source_ne_change_pas_son_journal():
    from wisp.plan import Essai, Methode, ResultatMethode

    resultat = ResultatMethode(1, Methode.M1, "retenue", enregistrements=3, par_champ={"titre": 1.0})
    essai = Essai([resultat], Methode.M1, None, 1, 0.1, "v")
    assert "vide" not in "\n".join(essai.journal())
    assert "vides_dans_la_source" not in essai.en_dict()["methodes"][0]
