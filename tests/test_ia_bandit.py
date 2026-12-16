"""Le bandit de référence : il apprend, ses probabilités sont exactes, il tient en 5 ms, ses poids sont du JSON."""

from __future__ import annotations

import json
import random
import time

import pytest

from wisp.ia.bandit import (
    MIN_ECHANTILLONS,
    BanditReference,
    TeteLogistique,
    VersionInconnue,
)
from wisp.ia.contexte import ContexteV1
from wisp.ia.jeux import EchantillonCran, EchantillonDecision
from wisp.memoire.schema import CRANS, ISSUES

CTX = ContexteV1()
POSSIBLES = ("rapide", "navigateur", "navigateur-identite")
DUREE_MS = {"rapide": 500, "navigateur": 20_000, "navigateur-identite": 40_000}  # un navigateur coûte bien plus


def _contexte(fournisseur: str) -> dict:
    return {"fournisseur": fournisseur, "numero_tentative": 1, "pages_hote_passe": 3}


def _jeu(n: int, graine: int = 0) -> list[EchantillonCran]:
    """`rapide` réussit sans protection, sinon `vide` ; les crans suivants réussissent toujours."""
    rng = random.Random(graine)
    sortie = []
    for i in range(n):
        fournisseur = rng.choice(("aucun", "cloudflare"))
        cran = CRANS[i % 3]
        issue = "ok" if cran != "rapide" or fournisseur == "aucun" else "vide"
        ctx = _contexte(fournisseur)
        sortie.append(
            EchantillonCran(
                id_episode=str(i), hote="h", type_page="t", horodatage=0.0, jour=0, contexte=CTX.vectoriser(ctx),
                action=cran, issue=issue, recompense=1.0 if issue == "ok" else 0.0, propension=1 / 3,
                distribution=None, possibles=POSSIBLES, observation_contexte=ctx,
                cout_requetes=1, cout_ms=DUREE_MS[cran],
            )
        )  # fmt: skip
    return sortie


@pytest.fixture(scope="module")
def modele() -> BanditReference:
    pytest.importorskip("numpy")
    m = BanditReference(CTX, graine=1)
    m.entrainer(_jeu(2000))
    return m


def test_le_bandit_apprend_une_regle_simple(modele) -> None:
    sans = modele._cran["rapide"].probas(CTX.vectoriser(_contexte("aucun")))
    avec = modele._cran["rapide"].probas(CTX.vectoriser(_contexte("cloudflare")))
    assert sans["ok"] > 0.9 and avec["ok"] < 0.1


def test_la_decision_exploitee_suit_la_regle(modele) -> None:
    d = modele.decider("cran", _contexte("aucun"), POSSIBLES)
    assert d.action == "rapide" and d.propension == 1.0  # le moins cher qui réussit
    d = modele.decider("cran", _contexte("cloudflare"), POSSIBLES)
    assert d.action == "navigateur"


def test_les_probabilites_somment_a_un_et_sont_bornees(modele) -> None:
    for f in ("aucun", "cloudflare", "inconnu"):
        p = modele._cran["navigateur"].probas(CTX.vectoriser(_contexte(f)))
        assert abs(sum(p.values())) == pytest.approx(1.0) and all(0.0 <= v <= 1.0 for v in p.values())
        assert set(p) == set(ISSUES)


def test_nombre_de_parametres_borne(modele) -> None:
    print("nb_parametres :", modele.nb_parametres)
    assert 0 < modele.nb_parametres < 10_000


def test_parite_numpy_et_python_pur(modele) -> None:
    import numpy as np

    x = CTX.vectoriser(_contexte("cloudflare"))
    tete = modele._cran["rapide"]
    z = np.array(tete.poids) @ np.array(x)
    attendu = np.exp(z - z.max()) / np.exp(z - z.max()).sum()
    recharge = TeteLogistique.de_dict(json.loads(json.dumps(tete.en_dict())))
    pur = recharge.probas(x)
    assert max(abs(pur[i] - float(attendu[k])) for k, i in enumerate(ISSUES)) < 1e-9


def test_entrainement_reproductible_c9() -> None:
    pytest.importorskip("numpy")
    a, b, c = BanditReference(CTX, 7), BanditReference(CTX, 7), BanditReference(CTX, 8)
    for m in (a, b, c):
        m.entrainer(_jeu(600))
    assert a.empreinte_poids() == b.empreinte_poids()
    assert (
        a.empreinte_poids() != c.empreinte_poids()
    )  # la graine fixe les tirages de Thompson : elle est dans l'empreinte


def test_thompson_explore_puis_se_concentre() -> None:
    pytest.importorskip("numpy")
    ctx = _contexte("cloudflare")
    peu = BanditReference(CTX, 3)
    peu.entrainer(_jeu(3 * MIN_ECHANTILLONS))
    vus = {
        peu.decider("cran", {**ctx, "pages_hote_passe": k}, POSSIBLES, exploration_permise=True).action
        for k in range(60)
    }
    assert len(vus) >= 2
    beaucoup = BanditReference(CTX, 3)
    beaucoup.entrainer(_jeu(20_000))
    d = beaucoup.decider("cran", ctx, POSSIBLES, exploration_permise=True)
    assert max(d.distribution.values()) > 0.95


def test_propension_et_distribution_coherentes(modele) -> None:
    for k in range(40):
        d = modele.decider(
            "cran", {**_contexte("cloudflare"), "pages_hote_passe": k}, POSSIBLES, exploration_permise=True
        )
        assert sum(d.distribution.values()) == pytest.approx(1.0, abs=1e-9)
        assert d.distribution[str(d.action)] == d.propension > 0.0


def test_decision_jamais_hors_possibles(modele) -> None:
    deux = ("navigateur", "navigateur-identite")
    for k in range(500):
        d = modele.decider(
            "cran", {**_contexte("aucun"), "pages_hote_passe": k % 7}, deux, exploration_permise=k % 2 == 0
        )
        assert d.action in deux and set(d.distribution) == set(deux)


def test_un_cran_sans_tete_n_est_jamais_propose() -> None:
    pytest.importorskip("numpy")
    m = BanditReference(CTX, 0)
    m.entrainer([e for e in _jeu(900) if e.action != "navigateur-identite"])
    assert m.decider("cran", _contexte("aucun"), ("navigateur-identite",)) is None
    assert m.decider("cran", _contexte("aucun"), POSSIBLES).action != "navigateur-identite"
    assert BanditReference(CTX).decider("cran", _contexte("aucun"), POSSIBLES) is None  # jamais entraîné


def test_rythme_et_retrait_apprennent_la_recompense() -> None:
    pytest.importorskip("numpy")
    rng = random.Random(0)
    rythme = []
    for _ in range(600):
        limites = rng.choice((0, 5))
        ctx = {"limites_hote_passe": limites}
        for a in (1.0, 2.0):
            r = -0.1 * (a - 1.0) - (1.0 if limites and a == 1.0 else 0.0)
            rythme.append(EchantillonDecision("rythme", str(a), CTX.vectoriser(ctx), r, "h", 0))
    m = BanditReference(CTX)
    m.entrainer([], rythme=rythme)
    assert m.decider("rythme", {"limites_hote_passe": 5}, (1.0, 2.0)).action == 2.0
    assert m.decider("rythme", {"limites_hote_passe": 0}, (1.0, 2.0)).action == 1.0


def test_roundtrip_json_sans_pickle(modele) -> None:
    brut = json.dumps(modele.en_dict())
    recharge = BanditReference.de_dict(json.loads(brut))
    assert recharge.empreinte_poids() == modele.empreinte_poids()
    a = modele.decider("cran", _contexte("cloudflare"), POSSIBLES, exploration_permise=True)
    b = recharge.decider("cran", _contexte("cloudflare"), POSSIBLES, exploration_permise=True)
    assert (a.action, a.propension, a.distribution) == (b.action, b.propension, b.distribution)


def test_version_inconnue_refusee(modele) -> None:
    d = modele.en_dict()
    with pytest.raises(VersionInconnue):
        BanditReference.de_dict({**d, "architecture": "autre-9"})
    with pytest.raises(VersionInconnue):
        BanditReference.de_dict({**d, "version_contexte": 99})


@pytest.mark.budget
def test_decision_sous_5_ms(modele) -> None:
    ctx = _contexte("cloudflare")
    durees = []
    for k in range(2000):
        t = time.perf_counter()
        modele.decider("cran", {**ctx, "pages_hote_passe": k % 11}, POSSIBLES, exploration_permise=k % 2 == 0)
        durees.append(time.perf_counter() - t)
    durees.sort()
    p99 = durees[int(0.99 * len(durees))] * 1000
    print(f"décision : p99 = {p99:.3f} ms")
    assert p99 < 5.0


def test_un_point_a_une_seule_action_apprise_ne_decide_pas() -> None:
    """Un retrait appris seulement sur `retirer` (les `garder` réels sont censurés) répondrait toujours « retirer » :
    sans toutes les actions apprises, le point rend None (règles fixes)."""
    pytest.importorskip("numpy")
    from wisp.ia.decision import ACTIONS_RETRAIT
    from wisp.ia.jeux import EchantillonDecision

    ctx = CTX.vectoriser(_contexte("aucun"))
    retirer = [EchantillonDecision("retrait", "retirer", ctx, -1.0, "h", 0) for _ in range(60)]
    m = BanditReference(CTX, graine=1)
    m.entrainer(_jeu(300), retrait=retirer)
    assert m.decider("retrait", _contexte("aucun"), ACTIONS_RETRAIT) is None
