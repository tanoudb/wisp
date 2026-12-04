"""Revue de la partie 2, point 4 : le temps publié est le temps écoulé complet, à part du coût des requêtes."""

from __future__ import annotations

import pytest

from wisp.ia.ablations import rejouer
from wisp.ia.banc import HoteSimule, Periode, Simulateur
from wisp.ia.calibration import ANCIENNE
from wisp.ia.collecte import jouer_passe
from wisp.ia.decision import Decision

REGLES = {"liste": "rapide", "categorie": "rapide", "fiche": "rapide", "zone": "rapide"}


class Rythme:
    """Un décideur qui ne décide que du rythme : toujours le multiplicateur `facteur`."""

    def __init__(self, facteur: float) -> None:
        self.facteur = facteur

    def decider(self, point, contexte, possibles, faits=None, *, exploration_permise=False):
        if point != "rythme":
            return None
        return Decision(
            "rythme", self.facteur, tuple(possibles), "bandit-reference", "1", 1.0,
            {str(a): float(a == self.facteur) for a in possibles}, dict(contexte),
        )  # fmt: skip


def _hote(**periode) -> HoteSimule:
    return HoteSimule("hote-000.localhost", "standard", "aucun", (Periode(0, REGLES, **periode),))


def _jouer(facteur: float, **periode):
    hote = _hote(**periode)
    sim = Simulateur([hote], 1, bruit_reseau=0, calibration=ANCIENNE)
    return jouer_passe(sim, hote, 0, pages=10, decideur=Rythme(facteur), exploration=None, graine=1, passe="p")


def test_le_temps_ecoule_compte_les_attentes_de_rythme_a_part_du_cout_des_requetes() -> None:
    """Dix pages : 9,5 s avec un multiplicateur 1, 36,5 s avec 4 ; le coût des requêtes reste 0,05 s par page."""
    un, quatre = _jouer(1.0), _jouer(4.0)
    assert un.secondes == pytest.approx(0.5) and quatre.secondes == pytest.approx(0.5)  # coût des requêtes
    assert un.secondes_ecoulees == pytest.approx(9.5) and quatre.secondes_ecoulees == pytest.approx(36.5)


def test_le_retry_after_est_dans_le_temps_ecoule() -> None:
    sans = _jouer(1.0)
    avec = _jouer(1.0, limite_par_fenetre=3)
    assert avec.secondes_ecoulees > sans.secondes_ecoulees + 2.0  # au moins un Retry-After attendu


def test_le_rejeu_publie_les_deux_temps() -> None:
    hote = _hote()
    r = rejouer([hote], range(1), Rythme(4.0), pages=10, graine=1, bruit_reseau=0, calibration=ANCIENNE)
    assert r.secondes_par_page == pytest.approx(0.05)
    assert r.secondes_ecoulees_par_page == pytest.approx(3.65)
