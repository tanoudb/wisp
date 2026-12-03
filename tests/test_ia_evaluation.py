"""Évaluation en flux : le passé de l'hôte seul, perte séquentielle, différence avec intervalle par blocs d'hôtes."""

from __future__ import annotations

import dataclasses
import math

import pytest

from wisp.ia.banc import generer_hotes
from wisp.ia.collecte import collecter
from wisp.ia.contexte import ContexteV1
from wisp.ia.evaluation import (
    FrequenceGlobaleCran,
    FrequenceHoteAction,
    FrequenceHoteEnLigne,
    comparer,
    perte_log_en_ligne,
    predictions_en_ligne,
)
from wisp.ia.jeux import echantillons_cran
from wisp.ia.metriques import perte_log

CTX = ContexteV1()


@pytest.fixture(scope="module")
def ech():
    pytest.importorskip("numpy")
    c = collecter(generer_hotes(1, 20), range(3), pages=30, epsilon=0.2, graine=1)
    return echantillons_cran(c.episodes, CTX)


def _globale(ech):
    g = FrequenceGlobaleCran()
    g.entrainer(ech)
    return g


def test_temoin_en_ligne_n_utilise_que_le_passe_de_l_hote(ech) -> None:
    temoin = FrequenceHoteEnLigne(_globale(ech))
    ordre = sorted(ech, key=lambda x: (x.horodatage, x.id_episode))
    cible = next(e for e in ordre if sum(1 for x in ordre if x.hote == e.hote and x.horodatage < e.horodatage) > 5)
    avant = {e.id_episode: p for e, p in predictions_en_ligne(temoin.predire, ech)}
    ids_futurs = {e.id_episode for e in ordre if e.hote == cible.hote and e.horodatage > cible.horodatage}
    modifie = [dataclasses.replace(e, issue="limite") if e.id_episode in ids_futurs else e for e in ech]
    apres = {e.id_episode: p for e, p in predictions_en_ligne(temoin.predire, modifie)}
    assert ids_futurs and avant[cible.id_episode] == apres[cible.id_episode]


def test_perte_en_ligne_du_temoin_global_egale_la_perte_classique_sans_passe(ech) -> None:
    un_par_hote = list({e.hote: e for e in ech}.values())
    g = _globale(ech)
    pertes = perte_log_en_ligne(FrequenceHoteEnLigne(g).predire, un_par_hote)  # aucun passé : la globale
    classique = perte_log([g.predire(e, []) for e in un_par_hote], [e.issue for e in un_par_hote])
    assert sum(pertes) / len(pertes) == pytest.approx(classique)


def test_le_temoin_par_action_ne_compte_que_les_memes_crans(ech) -> None:
    g = _globale(ech)
    t = FrequenceHoteAction(g)
    e = ech[0]
    rapide = dataclasses.replace(e, action="rapide", issue="ok")
    autre = dataclasses.replace(e, action="navigateur", issue="vide")
    p = t.predire(dataclasses.replace(e, action="rapide"), [rapide, autre])
    assert p["ok"] > p["vide"]


def test_comparaison_donne_une_difference_avec_intervalle_par_hotes(ech) -> None:
    g = _globale(ech)
    predicteurs = {
        "bandit": lambda e, passe: FrequenceHoteAction(g).predire(e, passe),  # un « modèle » = le témoin lui-même
        "globale": g.predire,
    }
    rapport = comparer(predicteurs, ech, tirages=300)
    d = rapport["globale"]["difference_vs_bandit"]
    assert d["ic95"][0] <= d["difference"] <= d["ic95"][1]
    assert set(rapport["bandit"]["ece_par_issue"]) and math.isfinite(rapport["bandit"]["brier"])
    # deux hôtes seulement : l'intervalle est plus large que sur vingt
    deux = [e for e in ech if e.hote in sorted({x.hote for x in ech})[:2]]
    large = comparer(predicteurs, deux, tirages=300)["globale"]["difference_vs_bandit"]["ic95"]
    assert large[1] - large[0] > d["ic95"][1] - d["ic95"][0]


def test_comparer_refuse_une_reference_absente_ou_un_jeu_vide(ech) -> None:
    with pytest.raises(ValueError, match="référence"):
        comparer({"a": _globale(ech).predire}, ech)
    with pytest.raises(ValueError, match="aucun échantillon"):
        comparer({"bandit": _globale(ech).predire}, [])
