"""Témoins de fréquence et juge : jamais d'évaluation sur un épisode vu, oubli mesuré et dit."""

from __future__ import annotations

import pytest
from outils_memoire import episode

from wisp.ia.juge import evaluer
from wisp.ia.temoins import FrequenceGlobale, FrequenceHote


def lot(hote, issues):
    return [episode(hote=hote, issue=i) for i in issues]


def test_frequence_hote_inconnu_retombe_sur_globale():
    entrainement = lot("a.test", ["ok"] * 8 + ["bloque"] * 2) + lot("b.test", ["defi"] * 10)
    hote, globale = FrequenceHote(), FrequenceGlobale()
    hote.entrainer(entrainement)
    globale.entrainer(entrainement)
    inconnu = episode(hote="c.test")
    assert hote.predire(inconnu) == globale.predire(inconnu)
    assert hote.predire(episode(hote="b.test"))["defi"] > 0.5
    assert abs(sum(hote.predire(inconnu).values()) - 1) < 1e-12


def test_juge_refuse_un_episode_vu_a_l_entrainement():
    entrainement = lot("a.test", ["ok"] * 5)
    temoin = FrequenceGlobale()
    temoin.entrainer(entrainement)
    with pytest.raises(ValueError, match="vus à l'entraînement"):
        evaluer(temoin, [entrainement[0], *lot("b.test", ["ok"])])


def test_juge_rend_ses_metriques():
    temoin = FrequenceHote()
    temoin.entrainer(lot("a.test", ["ok"] * 9 + ["bloque"]))
    rapport = evaluer(temoin, lot("a.test", ["ok"] * 9 + ["bloque"]) + [episode(hote="a.test", issue=None)])
    assert rapport.effectif == 10 and rapport.hotes == ["a.test"]
    assert set(rapport.ece_par_issue) >= {"ok", "bloque"} and rapport.perte_log > 0 and rapport.brier > 0


def test_oubli_catastrophique_detecte_sur_temoin_fenetre():
    # Période A : l'hôte répond « ok » ; période B : il s'est mis à servir des défis.
    a_entr, a_eval = lot("a.test", ["ok"] * 40), lot("a.test", ["ok"] * 20)
    b_entr = lot("a.test", ["defi"] * 40)
    temoin = FrequenceHote()
    temoin.entrainer(a_entr)
    avant = evaluer(temoin, a_eval)
    temoin.entrainer(b_entr)  # nouvel entraînement sur la seule période B (fenêtre)
    apres = evaluer(temoin, a_eval, reference=avant)
    assert apres.oubli is not None and apres.oubli > 0 and apres.oubli_detecte
    assert any("oubli" in note for note in apres.notes)
