"""Revue de la partie 2, point 2 : le contexte journalisé est celui que le modèle a vu, figé avant son choix."""

from __future__ import annotations

from outils_memoire import episode  # noqa: F401  (fabrique partagée des tests de la mémoire)
from test_decision_branchement import BONNE, HOTE, Cran, DecideurFixe, _episodes, auto
from test_escalade import Cran as CranDeBase  # noqa: F401

from wisp.memoire.ecrivain import Ecrivain
from wisp.memoire.producteur import Producteur


class CranLentAOuvrir(Cran):
    """Un faux navigateur dont l'ouverture dure `secondes` sur l'horloge simulée."""

    def __init__(self, nom, reponses, horloge, secondes):
        super().__init__(nom, reponses)
        self._horloge, self._secondes = horloge, secondes

    def ouvrir(self):
        self._horloge[0] += self._secondes
        super().ouvrir()


class DecideurQuiNote(DecideurFixe):
    """Choisit le cran suivant dans `plan` et garde le contexte qu'il a reçu."""

    def __init__(self, plan):
        super().__init__(plan[0])
        self.plan, self.contextes = list(plan), []

    def decider(self, point, contexte, possibles, faits=None, *, exploration_permise=False):
        if point == "cran":
            self.contextes.append(dict(contexte))
            self.action = self.plan[min(len(self.contextes) - 1, len(self.plan) - 1)]
        return super().decider(point, contexte, possibles, faits, exploration_permise=exploration_permise)


def test_le_contexte_journalise_est_celui_du_choix_et_l_ouverture_reste_dans_le_cout(tmp_path) -> None:
    """Le modèle reçoit `secondes_depuis_derniere = 1`, choisit un navigateur de 10 s à ouvrir : l'épisode journalise 1
    (pas 11), et ses 10 secondes restent dans le coût de l'épisode."""
    horloge = [1000.0]
    ecrivain = Ecrivain(tmp_path / "m.sqlite3")
    producteur = Producteur(ecrivain, "essai", "passe-1", "synthetique", "abc", "sha256:00", horloge=lambda: horloge[0])
    rapide = Cran("rapide", [(200, BONNE)])
    navigateur = CranLentAOuvrir("navigateur", [(200, BONNE)], horloge, 10.0)
    moteur = auto(rapide, navigateur)
    moteur.brancher_memoire(producteur)
    decideur = DecideurQuiNote(["rapide", "navigateur"])
    moteur.brancher_decideur(decideur, None)
    moteur.ouvrir()
    moteur.lire(HOTE)  # page 1, au cran rapide
    horloge[0] += 1.0  # une seconde de pause
    moteur.lire(HOTE + "2")  # page 2 : le modèle choisit le navigateur (10 s à ouvrir)
    assert ecrivain.fermer().perdus == 0
    assert decideur.contextes[1]["secondes_depuis_derniere"] == 1.0
    _, second = _episodes(tmp_path)
    assert second.action == "navigateur"
    assert second.observation_avant.explicite["secondes_depuis_derniere"] == 1.0  # pas 11
    assert second.cout_ms >= 10_000  # l'ouverture est dans le coût de l'épisode
