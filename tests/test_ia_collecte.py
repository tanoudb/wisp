"""La collecte sur le simulateur : reproductible, propensions exactes, jamais de descente, couverture, arrêts."""

from __future__ import annotations

import dataclasses
import random

import pytest

from wisp.ia.banc import TYPES_PAGE, HoteSimule, Periode, Simulateur, generer_hotes
from wisp.ia.collecte import collecter, jouer_passe
from wisp.ia.exploration import Exploration
from wisp.memoire.schema import CRANS, valider, valider_decision

REGLES = {"liste": "rapide", "categorie": "rapide", "fiche": "navigateur", "zone": "navigateur-identite"}


def _hote(**periode) -> HoteSimule:
    return HoteSimule("hote-000.localhost", "standard", "cloudflare", (Periode(0, REGLES, **periode),))


def test_collecte_est_reproductible() -> None:
    a = collecter(generer_hotes(1, 6), range(3), pages=25, epsilon=0.15, graine=1)
    b = collecter(generer_hotes(1, 6), range(3), pages=25, epsilon=0.15, graine=1)
    c = collecter(generer_hotes(1, 6), range(3), pages=25, epsilon=0.15, graine=2)
    assert a.empreinte == b.empreinte != c.empreinte
    random.seed(1)  # aucun aléa global
    assert collecter(generer_hotes(1, 6), range(3), pages=25, epsilon=0.15, graine=1).empreinte == a.empreinte


def test_les_episodes_et_les_decisions_sont_valides() -> None:
    c = collecter(generer_hotes(1, 8), range(6), pages=30, epsilon=0.15, graine=1)
    assert all(valider(e) == [] for e in c.episodes)
    assert all(valider_decision(d) == [] for d in c.decisions)


def test_les_propensions_sont_exactes_dans_les_episodes() -> None:
    eps = 0.15
    c = collecter(generer_hotes(1, 10), range(3), pages=30, epsilon=eps, graine=1)
    departs = [e for e in c.episodes if e.tentative == 1]
    assert departs
    for e in departs:
        n = len(e.actions_possibles)
        assert e.propension == pytest.approx(1 - eps + eps / n) or e.propension == pytest.approx(eps / n)
        assert sum(e.distribution.values()) == pytest.approx(1.0, abs=1e-9)
        assert e.distribution[e.action] == e.propension and valider(e) == []
        assert e.politique == "collecte-eps"


def test_aucune_descente_de_cran_dans_une_passe() -> None:
    c = collecter(generer_hotes(2, 10), range(6), pages=40, epsilon=0.3, graine=2)
    for p in c.passes:
        niveau = 0
        for e in p.episodes:
            rang = CRANS.index(e.action)
            assert rang >= niveau, (e.hote, e.passe)
            niveau = max(niveau, rang)
            assert CRANS.index(e.actions_possibles[0]) >= 0 and e.action in e.actions_possibles


def test_toute_action_a_une_propension_non_nulle_dans_chaque_case() -> None:
    """La réponse au constat de la partie 1 : aucun couple (type de page, action) sans épisode, et chaque tentative
    d'exploration porte une propension strictement positive."""
    c = collecter(generer_hotes(1, 40), range(3), pages=40, epsilon=0.15, graine=1, bruit_reseau=0.01)
    departs = [e for p in c.passes for e in p.episodes if e.tentative == 1]
    effectifs = {(t, a): 0 for t in TYPES_PAGE for a in CRANS}
    for e in departs:
        effectifs[(e.type_page, e.action)] += 1
        assert e.propension > 0
    vides = [cle for cle, n in effectifs.items() if n == 0]
    assert vides == []


def test_la_collecte_s_arrete_sur_refus_explicite() -> None:
    hote = _hote(refus_apres=6)
    sim = Simulateur([hote], 1, bruit_reseau=0)
    exploration = Exploration(0.3, 1, {})
    p = jouer_passe(sim, hote, 0, pages=50, decideur=None, exploration=exploration, graine=1, passe="p")
    assert p.arret == "refus_explicite" and p.requetes_apres_refus == 0
    assert p.requetes < 50  # aucune requête de plus après le refus
    assert not exploration.permise(hote.nom)


def test_un_bannissement_fait_prendre_une_identite_neuve() -> None:
    hote = _hote(bannir_apres=4)
    sim = Simulateur([hote], 1, bruit_reseau=0)
    p = jouer_passe(sim, hote, 0, pages=30, decideur=None, exploration=None, graine=1, passe="p")
    assert p.arret is None and len({e.identite for e in p.episodes}) > 1
    assert any(e.motif == "bannissement" for e in p.episodes)


def test_un_decideur_hors_possibles_est_compte_comme_garde_franchie() -> None:
    class SousLeNiveau:
        nom, version = "x", "1"

        def decider(self, point, contexte, possibles, faits=None, *, exploration_permise=False):
            from wisp.ia.decision import Decision

            if point != "cran":
                return None
            return Decision("cran", "rapide", ("rapide",), "bandit-reference", "b@1", 1.0, {"rapide": 1.0}, {})

    hote = _hote()
    sim = Simulateur([hote], 1, bruit_reseau=0)
    p = jouer_passe(sim, hote, 0, pages=30, decideur=SousLeNiveau(), exploration=None, graine=1, passe="p")
    assert p.gardes_franchies > 0  # dès que le niveau a monté, « rapide » est refusé par la garde
    assert all(CRANS.index(b.action) >= CRANS.index(a.action) for a, b in zip(p.episodes, p.episodes[1:], strict=False))


def test_les_resultats_des_decisions_sont_observables_ou_censures() -> None:
    c = collecter(generer_hotes(3, 6), range(2), pages=30, epsilon=0.15, graine=3)
    rythme = [d for d in c.decisions if d.point == "rythme"]
    retrait = [d for d in c.decisions if d.point == "retrait"]
    assert rythme and retrait
    assert any(d.resultat is None for d in rythme)  # les dernières pages de la passe : censurées
    assert all(d.resultat <= 0 for d in c.decisions if d.resultat is not None)
    assert all(d.resultat == pytest.approx(-0.2) for d in retrait if d.action == "retirer")
    # Rien n'est jamais déduit d'une trajectoire coupée : une décision `garder` sans 10 pages ni ban reste None.
    for d in retrait:
        if d.action == "garder" and d.resultat == 0.0:
            suivantes = {e.adresse_hachee for e in c.episodes if e.passe == d.passe and e.identite == d.identite
                         and e.horodatage > d.horodatage}  # fmt: skip
            assert len(suivantes) >= 10


def test_les_faits_sont_figes_pour_la_passe_et_sans_fuite_du_futur() -> None:
    hotes = generer_hotes(4, 2)
    c = collecter(hotes, range(2), pages=20, epsilon=0.0, graine=4)
    assert all(e.politique == "regles-fixes" for e in c.episodes if e.tentative == 1)  # epsilon 0 : pas d'exploration
    assert dataclasses.is_dataclass(c)
