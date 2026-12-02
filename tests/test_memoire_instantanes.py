"""Instantanés figés et reproductibles ; `oublier` propagé aux instantanés et à la lignée."""

from __future__ import annotations

import json

import pytest
from outils_memoire import episode

from wisp.memoire import base
from wisp.memoire.instantanes import (
    InstantaneRefuse,
    enregistrer_lignee,
    geler,
    lire_episodes,
    lire_manifeste,
    oublier,
)
from wisp.memoire.qualite import Filtres


@pytest.fixture
def con(tmp_path):
    c = base.ouvrir(tmp_path / "m.sqlite3")
    for passe in ("p1", "p2"):
        base.debut_passe(c, passe, "essai", 0.0, False)
        base.fin_passe(c, passe, 1.0)
    lot = [episode(passe="p1", hote="a.test", sequence=i + 1) for i in range(3)]
    lot += [episode(passe="p2", hote="b.test", sequence=i + 1, mission="autre") for i in range(2)]
    base.inserer(c, lot)
    return c


def test_geler_est_reproductible(con, tmp_path):
    un = geler(con, "un", Filtres(), racine=tmp_path)
    deux = geler(con, "deux", Filtres(), racine=tmp_path)
    assert un.empreinte == deux.empreinte and un.effectifs["total"] == 5
    assert un.effectifs["par_hote"] == {"a.test": 3, "b.test": 2} and un.version == 1
    assert (tmp_path / "instantanes" / "un" / "episodes.jsonl").read_bytes() == (
        tmp_path / "instantanes" / "deux" / "episodes.jsonl"
    ).read_bytes()
    manifeste = json.loads((tmp_path / "instantanes" / "un" / "manifeste.json").read_text())
    assert manifeste["version_schema"] == 1 and manifeste["commit"] and manifeste["filtres"]["sources"] == []
    assert len(lire_episodes("un", tmp_path)) == 5


def test_journal_de_decision_garde_dans_l_instantane(tmp_path):
    c = base.ouvrir(tmp_path / "m.sqlite3")
    base.debut_passe(c, "p", "essai", 0.0, False)
    base.fin_passe(c, "p", 1.0)
    tirage = {"rapide": 0.5, "navigateur": 0.3, "navigateur-identite": 0.2}
    lot = [episode(passe="p", sequence=1), episode(passe="p", sequence=2, propension=0.5, distribution=tirage)]
    base.inserer(c, lot)
    geler(c, "jeu", Filtres(), racine=tmp_path)
    assert sorted(lire_episodes("jeu", tmp_path), key=lambda e: e.id) == sorted(lot, key=lambda e: e.id)
    ligne = json.loads((tmp_path / "instantanes" / "jeu" / "episodes.jsonl").read_text().splitlines()[0])
    assert {"politique", "version_politique", "actions_possibles", "propension", "distribution"} <= set(ligne)


def test_geler_refuse_un_nom_existant(con, tmp_path):
    geler(con, "un", Filtres(), racine=tmp_path)
    with pytest.raises(InstantaneRefuse, match="existe déjà"):
        geler(con, "un", Filtres(hotes=("a.test",)), racine=tmp_path)
    with pytest.raises(InstantaneRefuse, match="nom"):
        geler(con, "../dehors", Filtres(), racine=tmp_path)


def test_incompletes_exclues_par_defaut_et_comptees(con, tmp_path):
    base.debut_passe(con, "ouverte", "essai", 0.0, False)  # jamais finie
    base.inserer(con, [episode(passe="ouverte", hote="c.test", sequence=1)])
    sans = geler(con, "sans", Filtres(), racine=tmp_path)
    avec = geler(con, "avec", Filtres(), avec_incompletes=True, racine=tmp_path)
    assert (sans.effectifs["total"], sans.incompletes_exclues) == (5, 1)
    assert (avec.effectifs["total"], avec.incompletes_exclues) == (6, 0)


def test_oublier_retire_de_la_base_et_de_l_instantane(con, tmp_path):
    geler(con, "un", Filtres(), racine=tmp_path)
    bilan = oublier(con, hote="A.TEST", racine=tmp_path)
    assert bilan.episodes_retires == 3 and bilan.instantanes_reecrits == ["un"]
    assert {e.hote for e in base.lire_episodes(con)} == {"b.test"}
    assert {e.hote for e in lire_episodes("un", tmp_path)} == {"b.test"}
    assert con.execute("SELECT portee, valeur, nombre FROM suppressions").fetchall() == [("hote", "a.test", 3)]
    par_mission = oublier(con, mission="autre", racine=tmp_path)
    assert par_mission.episodes_retires == 2 and lire_episodes("un", tmp_path) == []
    with pytest.raises(InstantaneRefuse):
        oublier(con, racine=tmp_path)


def test_oublier_marque_l_ancienne_empreinte_obsolete(con, tmp_path):
    avant = geler(con, "un", Filtres(), racine=tmp_path)
    geler(con, "autre-hote", Filtres(hotes=("b.test",)), racine=tmp_path)
    oublier(con, hote="a.test", racine=tmp_path)
    apres = lire_manifeste("un", tmp_path)
    assert apres.version == 2 and apres.empreinte != avant.empreinte
    assert apres.historique[0]["ancienne_empreinte"] == avant.empreinte and apres.historique[0]["retires"] == 3
    assert con.execute(
        "SELECT version, empreinte, statut FROM instantanes WHERE nom = 'un' ORDER BY version"
    ).fetchall() == [
        (1, avant.empreinte, "obsolete"),
        (2, apres.empreinte, "valide"),
    ]
    assert lire_manifeste("autre-hote", tmp_path).version == 1  # non concerné : intact


def test_oublier_marque_encodeurs_et_modeles_de_la_lignee_a_reentrainer(con, tmp_path):
    geler(con, "un", Filtres(), racine=tmp_path)
    geler(con, "deux", Filtres(hotes=("b.test",)), racine=tmp_path)
    enregistrer_lignee(con, "un", 1, "encodeur", "classique", "1")
    enregistrer_lignee(con, "un", 1, "modele", "fictif", "0.1")
    enregistrer_lignee(con, "deux", 1, "modele", "autre", "0.1")
    bilan = oublier(con, hote="a.test", racine=tmp_path)
    assert bilan.composants_a_reentrainer == ["encodeur/classique/1", "modele/fictif/0.1"]
    statuts = dict(con.execute("SELECT nom, statut FROM lignee").fetchall())
    assert statuts == {"classique": "a_reentrainer", "fictif": "a_reentrainer", "autre": "a_jour"}
    with pytest.raises(InstantaneRefuse):
        enregistrer_lignee(con, "un", 1, "bandit", "x", "1")


def test_episode_sensible_jamais_dans_un_instantane_partage(con, tmp_path):
    base.debut_passe(con, "secrete", "essai", 0.0, True)
    base.fin_passe(con, "secrete", 1.0)
    base.inserer(con, [episode(passe="secrete", hote="s.test")])
    with pytest.raises(InstantaneRefuse, match="sensible"):
        geler(con, "tout", Filtres(), racine=tmp_path)
    assert not (tmp_path / "instantanes" / "tout").exists()
    assert geler(con, "propre", Filtres(hotes=("a.test",)), racine=tmp_path).effectifs["total"] == 3


def test_instantane_modifie_a_la_main_refuse(con, tmp_path):
    geler(con, "un", Filtres(), racine=tmp_path)
    fichier = tmp_path / "instantanes" / "un" / "episodes.jsonl"
    fichier.write_bytes(fichier.read_bytes()[:-2] + b"\n")
    with pytest.raises(InstantaneRefuse, match="empreinte"):
        lire_episodes("un", tmp_path)
