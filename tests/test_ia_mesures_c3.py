"""Les outils de mesure de la consolidation C3 (`scripts/_c3_commun.py`) : valeur d'un départ, classes d'enjeu,
décomposition d'une page, hybrides par point, bootstrap, et le gel (mêmes poids à chaque entraînement)."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import _c3_commun as c  # noqa: E402

from wisp.ia.banc import PAR_REQUETE, PAR_SECONDE, generer_hotes  # noqa: E402
from wisp.ia.bandit import BanditReference  # noqa: E402
from wisp.ia.calibration import ANCIENNE  # noqa: E402
from wisp.ia.collecte import collecter  # noqa: E402
from wisp.ia.contexte import ContexteV1  # noqa: E402
from wisp.ia.jeux import echantillons_cran  # noqa: E402


def _cout(cran: str) -> float:
    return PAR_REQUETE * ANCIENNE.requetes[cran] + PAR_SECONDE * int(ANCIENNE.secondes[cran] * 1000) / 1000


def test_valeur_d_un_depart_suffisant_ou_trop_haut():
    # le cran suffit (ou le dépasse) : une seule tentative, qui coûte son prix
    assert c.valeur_depart(0, 0, ANCIENNE, "complete") == pytest.approx(1 - _cout("rapide"))
    assert c.valeur_depart(2, 0, ANCIENNE, "complete") == pytest.approx(1 - _cout("navigateur-identite"))


def test_valeur_d_un_depart_trop_bas_additionne_les_montees():
    attendu = 1 - _cout("rapide") - _cout("navigateur") - _cout("navigateur-identite")
    assert c.valeur_depart(0, 2, ANCIENNE, "complete") == pytest.approx(attendu)


def test_definitions_de_la_recompense():
    assert all(c.valeur_depart(k, 2, ANCIENNE, "succes") == 1.0 for k in range(3))  # la montée rattrape toujours
    assert [c.valeur_depart(k, 1, ANCIENNE, "premiere") for k in range(3)] == [0.0, 1.0, 1.0]
    assert c.valeur_depart(0, 0, ANCIENNE, "requetes") == pytest.approx(1 - PAR_REQUETE)
    assert c.valeur_depart(1, 1, ANCIENNE, "temps") == pytest.approx(1 - PAR_SECONDE * 1.2)


def test_classes_d_enjeu_aux_seuils_fixes_d_avance():
    assert c.classe_enjeu(0.5, 1) == "unique"
    assert c.classe_enjeu(0.0009, 2) == "se_valent"
    assert c.classe_enjeu(0.001, 2) == "compte_peu"
    assert c.classe_enjeu(0.0049, 2) == "compte_peu"
    assert c.classe_enjeu(0.005, 2) == "compte"


def test_decomposition_d_une_page_est_coherente():
    hotes = generer_hotes(1, 4, premier=0)
    res = collecter(hotes, range(0, 2), pages=20, epsilon=0.0, graine=601, decideur=None, calibration=ANCIENNE)
    blocs = c.blocs_de(res.passes, hotes, ANCIENNE)
    assert sum(b["pages"] for b in blocs.values()) == sum(p.pages for p in res.passes)
    for b in blocs.values():
        assert sum(b.get(f"n_{cl}", 0) for cl in c.CLASSES) == b["pages"]  # chaque page est dans une classe
        assert b["depart_suffisant"] <= b["pages"]
        assert all(
            b[f"regret_{d}"] >= -1e-12 for d in c.TOUTES_DEFINITIONS
        )  # le regret d'un départ n'est jamais négatif
        assert b["requetes"] >= b["pages"]  # au moins une requête par page
        # 1 − J se décompose en départ, montée, reprise et pages perdues
        total = sum(b.get(k, 0.0) for k in ("cout_depart", "cout_montee", "cout_reprise", "perte_non_recoltee"))
        assert b["pages"] - b["rec_complete"] == pytest.approx(total)


def test_hybride_par_point_rend_la_main_aux_regles_fixes():
    class Fixe:
        nom, version = "x", "1"

        def decider(self, point, *a, **k):
            return f"decision-{point}"

    m = c.Mixte("essai", cran=Fixe())
    assert m.decider("cran", {}, ()) == "decision-cran"
    assert m.decider("rythme", {}, ()) is None and m.decider("retrait", {}, ()) is None


def test_tete_sans_signal_ne_remplace_que_ce_qui_est_demande():
    d = c.Donnees.faire(601)
    complet = c._entrainer_sur(d.train60.episodes, d.train60.decisions, tuple(c.GROUPES), 601)
    nu = c._entrainer_sur(d.train60.episodes, d.train60.decisions, (), 601)
    a, b, n = complet.en_dict(), c.sans_contexte(complet, nu, cran=("navigateur",)).en_dict(), nu.en_dict()
    assert b["cran"]["navigateur"] == n["cran"]["navigateur"] != a["cran"]["navigateur"]
    assert b["cran"]["navigateur-identite"] == a["cran"]["navigateur-identite"]
    assert b["rythme"] == a["rythme"] and b["retrait"] == a["retrait"]
    assert c.sans_contexte(complet, nu).en_dict() == a  # rien demandé : le même modèle
    assert BanditReference.de_dict(b).empreinte_poids() != complet.empreinte_poids()


def test_bootstrap_par_hotes_est_deterministe_et_encadre_la_valeur():
    a = {f"h{i}": {"pages": 10.0, "x": float(i % 3)} for i in range(20)}
    b = {f"h{i}": {"pages": 10.0, "x": float(i % 3) + 0.5} for i in range(20)}
    v, lo, hi = c.rapport_somme(a, "x")
    assert lo <= v <= hi and (v, lo, hi) == c.rapport_somme(a, "x")
    e, elo, ehi = c.ecart_somme(b, a, "x")
    assert (
        e == pytest.approx(0.05) and elo == pytest.approx(0.05) and ehi == pytest.approx(0.05)
    )  # écart constant : intervalle réduit
    assert c.ecart_somme(a, a, "x") == (0.0, 0.0, 0.0)


def test_les_poids_du_gel_se_reproduisent(monkeypatch):
    """Le gel est commité avant la mesure : réentraîner une graine donne exactement les empreintes écrites. Le gel
    date d'avant la revue de la partie 2 (point 3, signaux du simulateur alignés sur le produit) : il se reproduit avec
    les signaux d'alors ; une mesure refaite écrira son propre gel."""
    monkeypatch.setattr("wisp.ia.collecte.SIGNAUX_DU_PRODUIT", False)
    gel = c.lire_gel()
    modeles = c.entrainer_tous(c.Donnees.faire(601))
    assert c.empreintes(modeles) == gel["poids"]["601"]
    assert len(modeles) == 22


def test_graines_et_hotes_de_test_hors_de_ce_que_les_mesures_ont_lu():
    assert min(c.GRAINES) > 600
    assert min(c.HOTES_TEST[0], c.HOTES_Q5[0], c.HOTES_Q7[0]) > 300


def test_echantillons_de_l_evaluation_ne_voient_que_des_hotes_neufs():
    gel = c.lire_gel()
    hotes = c.hotes_de(gel, (305, 6))
    ech = echantillons_cran(
        collecter(hotes, c.JOURS_EVALUATION, pages=5, epsilon=0.15, graine=601).episodes, ContexteV1()
    )
    assert {e.hote for e in ech} <= {h.nom for h in hotes}
    train = {h.nom for h in generer_hotes(1, 150, premier=0)}
    assert not {h.nom for h in hotes} & train
