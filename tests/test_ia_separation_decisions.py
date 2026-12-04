"""Revue de la partie 2, point 1 : la séparation apprentissage / évaluation couvre toutes les données consommées."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from wisp.ia import commandes

MANIFESTE = {"instantane": {"nom": "x"}}


def _faux(hote: str, jour: int, **reste):
    return SimpleNamespace(hote=hote, horodatage=1_000_000 + jour * 86_400.0, **reste)


def _entrainement(monkeypatch, episodes, decisions) -> None:
    monkeypatch.setattr(commandes, "_jeu_d_entrainement", lambda *_: (episodes, decisions))


def test_une_decision_apprise_sur_un_hote_de_l_evaluation_est_refusee(monkeypatch) -> None:
    """Épisodes sur A au jour 0, 60 décisions sur B au jour 4, évaluation sur B au jour 3."""
    _entrainement(
        monkeypatch, [_faux("a.test", 0)], [_faux("b.test", 4, point="rythme", resultat=1.0) for _ in range(60)]
    )
    with pytest.raises(commandes.ModeleRefuse, match="hôte"):
        commandes._verifier_separation(MANIFESTE, [_faux("b.test", 3)], None)


def test_une_decision_apprise_apres_le_debut_de_l_evaluation_chevauche_la_periode(monkeypatch) -> None:
    _entrainement(monkeypatch, [_faux("a.test", 0)], [_faux("b.test", 4, point="retrait", resultat=0.0)])
    with pytest.raises(commandes.ModeleRefuse, match="période"):
        commandes._verifier_separation(MANIFESTE, [_faux("c.test", 3)], None)


def test_une_decision_censuree_n_est_pas_apprise_donc_ne_bloque_pas(monkeypatch) -> None:
    _entrainement(monkeypatch, [_faux("a.test", 0)], [_faux("b.test", 4, point="rythme", resultat=None)])
    commandes._verifier_separation(MANIFESTE, [_faux("b.test", 3)], None)
