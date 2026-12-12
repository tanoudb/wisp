"""L'ordre de résolution des défis (`solveurs.decision`) : clic natif → solveur → humain → arrêt.

Fonction pure, sans navigateur ni réseau. C'est la source unique de l'ordre de la ligne dure.
"""

from __future__ import annotations

from wisp.solveurs.decision import Action, Decision, prochaine_action


def test_un_solveur_present_passe_avant_la_pause_humaine() -> None:
    assert prochaine_action(solveur_present=True, humain_disponible=True) == Decision(
        Action.SOLVEUR, "un solveur optionnel est fourni (clé de l'utilisateur)"
    )


def test_sans_solveur_mais_une_personne() -> None:
    assert prochaine_action(solveur_present=False, humain_disponible=True).action == Action.HUMAIN


def test_ni_solveur_ni_personne_arrete_proprement() -> None:
    decision = prochaine_action(solveur_present=False, humain_disponible=False)
    assert decision.action == Action.ARRET
    assert decision.motif  # la cause est toujours nommée


def test_chaque_decision_porte_un_motif_lisible() -> None:
    for solveur in (True, False):
        for humain in (True, False):
            assert prochaine_action(solveur_present=solveur, humain_disponible=humain).motif


def test_les_actions_sont_des_chaines_stables() -> None:
    assert Action.SOLVEUR.value == "solveur"
    assert Action.HUMAIN.value == "humain"
    assert Action.ARRET.value == "arret"
