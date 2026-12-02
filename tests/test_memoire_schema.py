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
