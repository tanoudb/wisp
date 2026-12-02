"""Métriques écrites avant la mesure : valeurs connues à la main, calibration, dérive, intervalle, oubli."""

from __future__ import annotations

import math
import random

from wisp.ia.metriques import brier, calibration, niveau_psi, oubli, perte_log, psi, wilson


def test_perte_log_uniforme_vaut_ln2():
    probas = [{"ok": 0.5, "bloque": 0.5}] * 4
    assert abs(perte_log(probas, ["ok", "bloque", "ok", "bloque"]) - math.log(2)) < 1e-9


def test_perte_log_bornee_quand_la_proba_est_nulle():
    assert perte_log([{"ok": 0.0}], ["ok"]) == -math.log(1e-6)


def test_brier_parfait_vaut_zero():
    assert brier([{"ok": 1.0}, {"defi": 1.0}], ["ok", "defi"]) == 0.0
    assert brier([{"ok": 0.0, "defi": 1.0}], ["ok"]) == 2.0


def test_ece_predicteur_parfaitement_calibre_proche_de_zero():
    alea = random.Random(7)
    probas, issues = [], []
    for _ in range(10_000):
        p = alea.random()
        probas.append({"ok": p, "bloque": 1 - p})
        issues.append("ok" if alea.random() < p else "bloque")
    assert calibration(probas, issues, "ok").ece < 0.02


def test_ece_predicteur_trop_confiant_detecte():
    alea = random.Random(7)
    probas, issues = [], []
    for _ in range(5_000):
        probas.append({"ok": 0.95, "bloque": 0.05})
        issues.append("ok" if alea.random() < 0.6 else "bloque")
    resultat = calibration(probas, issues, "ok")
    assert resultat.ece > 0.2
    assert len(resultat.points) == 1 and resultat.points[0][2] == 5_000


def test_psi_identique_vaut_zero():
    valeurs = [float(i % 37) for i in range(1000)]
    assert psi(valeurs, valeurs) == 0.0
    assert niveau_psi(0.0) == "stable"


def test_psi_decalage_connu_superieur_a_0_25():
    alea = random.Random(3)
    reference = [alea.gauss(0, 1) for _ in range(5000)]
    decale = [alea.gauss(1, 1) for _ in range(5000)]
    valeur = psi(reference, decale)
    assert valeur > 0.25 and niveau_psi(valeur) == "derive"


def test_wilson_10_sur_10_borne_basse_0_722():
    basse, haute = wilson(10, 10)
    assert abs(basse - 0.7225) < 1e-3 and haute == 1.0
    assert wilson(0, 0) == (0.0, 1.0)


def test_oubli_positif_quand_la_perte_monte():
    assert oubli(0.5, 0.8, plus_haut_est_mieux=False) > 0
    assert oubli(0.8, 0.5, plus_haut_est_mieux=False) == 0
    assert oubli(0.9, 0.7, plus_haut_est_mieux=True) > 0
