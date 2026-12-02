"""Schéma des épisodes (version 1) : un épisode valide passe, tout ce qui sort du vocabulaire est refusé."""

from __future__ import annotations

from outils_memoire import episode, observation, structurel

from wisp.memoire.schema import (
    EXPLICITES_V1,
    ISSUES,
    PARTITION,
    SOURCES,
    STRUCTURELS_V1,
    VERSION_OBSERVATION,
    Observation,
    valider,
)


def test_episode_valide_sans_defaut():
    assert valider(episode()) == []
    assert valider(episode(issue=None, observation_apres=None)) == []  # tentative interrompue
    assert set(PARTITION) == set(SOURCES) and "304" in ISSUES


def test_issue_inconnue_refusee():
    defauts = valider(episode(issue="peut-etre"))
    assert any("issue" in d for d in defauts)


def test_signal_hors_liste_refuse():
    defauts = valider(episode(observation_avant=observation(titre_de_la_page=3)))
    assert any("hors liste" in d for d in defauts)
    assert "cran" in EXPLICITES_V1 and "statut" in STRUCTURELS_V1


def test_structurel_refuse_toute_chaine_hors_vocabulaire():
    texte = Observation(VERSION_OBSERVATION, {"cran": "rapide"}, structurel(type_contenu="Bienvenue chez nous"))
    assert any("vocabulaire" in d for d in valider(episode(observation_apres=texte)))
    chaine = Observation(VERSION_OBSERVATION, {"cran": "rapide"}, structurel(statut="200 OK"))
    assert any("statut" in d for d in valider(episode(observation_apres=chaine)))
    fournisseur = observation(fournisseur="un texte libre")
    assert any("vocabulaire" in d for d in valider(episode(observation_avant=fournisseur)))


def test_version_observation_inconnue_refusee():
    future = Observation(VERSION_OBSERVATION + 1, {"cran": "rapide"}, None)
    assert any("version d'observation" in d for d in valider(episode(observation_avant=future)))


def test_valeurs_hors_bornes_refusees():
    assert valider(episode(cout_ms=-1))
    assert valider(episode(observation_avant=observation(pages_hote_passe=float("nan"))))
    assert valider(episode(identite="Alice"))
    assert valider(episode(hote="exemple.test/annonce?x=1"))


TOUS = ("rapide", "navigateur", "navigateur-identite")


def test_journal_de_decision_valide():
    assert valider(episode(distribution=None)) == []
    assert (
        valider(episode(propension=0.5, distribution={"rapide": 0.5, "navigateur": 0.3, "navigateur-identite": 0.2}))
        == []
    )
    assert valider(episode(distribution={"rapide": 1.0, "navigateur": 0.0, "navigateur-identite": 0.0})) == []
    assert valider(episode(politique="regles-memoire", action="navigateur", actions_possibles=("navigateur",))) == []


def test_action_hors_des_actions_possibles_refusee():
    assert any("actions_possibles" in d for d in valider(episode(action="navigateur", actions_possibles=("rapide",))))
    assert any("actions_possibles" in d for d in valider(episode(actions_possibles=())))
    assert any("actions_possibles" in d for d in valider(episode(actions_possibles=("rapide", "rapide"))))
    assert any("actions_possibles" in d for d in valider(episode(actions_possibles=("rapide", "inconnu"))))


def test_propension_hors_bornes_refusee():
    for valeur in (0.0, -0.1, 1.01, float("nan"), float("inf"), True, "1"):
        assert any("propension" in d for d in valider(episode(propension=valeur))), valeur


def test_distribution_incoherente_refusee():
    assert any("distribution" in d for d in valider(episode(distribution={"rapide": 1.0})))  # clés manquantes
    assert any("distribution" in d for d in valider(episode(distribution={**dict.fromkeys(TOUS, 0.0), "x": 1.0})))
    somme = {"rapide": 0.5, "navigateur": 0.3, "navigateur-identite": 0.3}
    assert any("distribution" in d for d in valider(episode(propension=0.5, distribution=somme)))  # somme 1,1
    presque = {"rapide": 0.5, "navigateur": 0.3, "navigateur-identite": 0.2 + 1e-12}
    assert valider(episode(propension=0.5, distribution=presque)) == []  # somme à 1e-9 près
    autre = {"rapide": 0.4, "navigateur": 0.4, "navigateur-identite": 0.2}
    assert any("distribution" in d for d in valider(episode(propension=0.5, distribution=autre)))  # ≠ propension
    negative = {"rapide": 1.5, "navigateur": -0.5, "navigateur-identite": 0.0}
    assert any("distribution" in d for d in valider(episode(propension=1.0, distribution=negative)))
    assert any("distribution" in d for d in valider(episode(distribution=["rapide"])))  # pas un dictionnaire


def test_politique_et_version_refusees_hors_vocabulaire():
    assert any("politique" in d for d in valider(episode(politique="au-hasard")))
    assert any("version_politique" in d for d in valider(episode(version_politique="")))
    assert any("version_politique" in d for d in valider(episode(version_politique="x" * 200)))
