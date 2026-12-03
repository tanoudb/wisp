"""Estimateurs hors politique : exactitude sur le simulateur, refus sans support, écrêtage compté, ESS."""

from __future__ import annotations

import dataclasses

import pytest

from wisp.ia.banc import Simulateur, generer_hotes
from wisp.ia.collecte import collecter
from wisp.ia.contexte import ContexteV1
from wisp.ia.hors_politique import (
    CLIP,
    SupportInsuffisant,
    doublement_robuste,
    ipw,
    politique_deterministe,
    snipw,
    valeur_immediate_vraie,
)
from wisp.ia.jeux import EchantillonCran, echantillons_cran
from wisp.memoire.schema import CRANS

CTX = ContexteV1()


@pytest.fixture(scope="module")
def monde():
    pytest.importorskip("numpy")
    hotes = generer_hotes(1, 40)
    collecte = collecter(hotes, range(3), pages=40, epsilon=0.3, graine=1)
    return Simulateur(hotes, 1), echantillons_cran(collecte.episodes, CTX)


def _oracle(sim):
    def choisir(e):
        suffisant = CRANS.index(sim.cran_suffisant(e.hote, e.type_page, e.jour))
        return next(a for a in e.possibles if CRANS.index(a) >= suffisant)

    return politique_deterministe(choisir)


def _toujours_le_plus_bas():
    return politique_deterministe(lambda e: e.possibles[0])


def test_ipw_non_biaise_sur_le_simulateur(monde) -> None:
    sim, ech = monde
    for politique in (_oracle(sim), _toujours_le_plus_bas()):
        vraie = valeur_immediate_vraie(sim, ech, politique)
        est = ipw(ech, politique)
        print(f"ipw {est.valeur:.4f} {est.ic95} vraie {vraie:.4f} ess {est.ess:.0f}/{est.n}")
        assert abs(est.valeur - vraie) <= 0.05
        assert est.ic95[0] <= vraie <= est.ic95[1]


def test_snipw_et_dr_plus_proches_que_ipw_ou_egaux(monde) -> None:
    sim, ech = monde
    for politique in (_oracle(sim), _toujours_le_plus_bas()):
        vraie = valeur_immediate_vraie(sim, ech, politique)
        ecart_ipw = abs(ipw(ech, politique).valeur - vraie)
        assert abs(snipw(ech, politique).valeur - vraie) <= ecart_ipw + 0.01
        assert abs(doublement_robuste(ech, politique).valeur - vraie) <= ecart_ipw + 0.01


def test_estimateur_refuse_une_action_sans_support() -> None:
    pytest.importorskip("numpy")
    hotes = generer_hotes(1, 10)
    ech = echantillons_cran(collecter(hotes, range(2), pages=20, epsilon=0.0, graine=1).episodes, CTX)
    politique = politique_deterministe(lambda e: "navigateur-identite")
    with pytest.raises(SupportInsuffisant, match=r"\d+ cas sur \d+"):
        ipw(ech, politique)
    with pytest.raises(SupportInsuffisant):
        snipw(ech, politique)


def _synthetique(n: int, propension: float, hote: str = "h-{i}.localhost") -> list[EchantillonCran]:
    dist = {"rapide": propension, "navigateur": 1.0 - propension}
    return [
        EchantillonCran(
            id_episode=str(i), hote=hote.format(i=i % 10), type_page="t", horodatage=float(i), jour=0,
            contexte=[1.0] + [0.0] * (CTX.dimension - 1), action="rapide", issue="ok", recompense=1.0,
            propension=propension, distribution=dist, possibles=("rapide", "navigateur"), observation_contexte={},
        )
        for i in range(n)
    ]  # fmt: skip


def test_poids_ecretes_et_comptes() -> None:
    ech = _synthetique(100, 0.01)
    politique = politique_deterministe(lambda e: "rapide")
    coupe = ipw(ech, politique)
    libre = ipw(ech, politique, clip=None)
    assert coupe.ecretes == 100 and coupe.poids_max == CLIP and libre.ecretes == 0 and libre.poids_max == 100.0
    # le biais de l'écrêtage est visible : 20 au lieu de 100
    assert libre.valeur == pytest.approx(100.0) and coupe.valeur == pytest.approx(CLIP)


def test_ess_baisse_quand_les_poids_se_concentrent() -> None:
    politique = politique_deterministe(lambda e: "rapide")
    uniforme = ipw(_synthetique(200, 0.5), politique)
    melange = _synthetique(100, 0.5) + [
        dataclasses.replace(e, distribution={"rapide": 0.05, "navigateur": 0.95}, propension=0.05)
        for e in _synthetique(100, 0.5)
    ]
    concentre = ipw(melange, politique, clip=None)
    assert uniforme.ess == pytest.approx(200.0) and concentre.ess < 0.8 * concentre.n


def test_seules_les_decisions_de_depart_comptent() -> None:
    pytest.importorskip("numpy")
    c = collecter(generer_hotes(1, 6), range(2), pages=30, epsilon=0.3, graine=2)
    ech = echantillons_cran(c.episodes, CTX)
    departs = [e for e in c.episodes if e.tentative == 1 and e.issue is not None and e.distribution is not None]
    assert len(c.episodes) > len(departs)  # il y a bien des montées dans la collecte
    est = ipw(ech, politique_deterministe(lambda e: e.possibles[0]))
    assert est.n == len(departs)


def test_le_repli_du_modele_de_recompense_ne_voit_pas_la_moitie_evaluee() -> None:
    """Constat 10 : sans tête pour l'action, la prédiction pour un hôte vient de l'autre moitié seulement."""
    from wisp.ia.hors_politique import modele_recompense_croise

    base = _synthetique(20, 0.5)
    ech = [dataclasses.replace(e, hote="a.localhost", recompense=1.0) for e in base[:10]]
    ech += [dataclasses.replace(e, hote="b.localhost", recompense=9.0) for e in base[10:]]
    q = modele_recompense_croise(ech)
    assert q(ech[0], "navigateur") == pytest.approx(9.0)  # hôte a : repli = moyenne de b
    assert q(ech[-1], "navigateur") == pytest.approx(1.0)  # hôte b : repli = moyenne de a


def test_un_modele_de_recompense_est_croise_par_hotes(monde) -> None:
    from wisp.ia.hors_politique import modele_recompense_croise

    _, ech = monde
    q = modele_recompense_croise(ech)
    e = ech[0]
    assert isinstance(q(e, e.action), float)
