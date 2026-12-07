"""Banc des sites d'entraînement, étape 8 : « la 2ᵉ passe n'est pas plus lente » ne se juge pas sur le bruit du réseau.
Plus lente = au-delà de 5 % ET d'une marge fixe (un cas d'une requête à 0,3 s : 5 % font 15 ms, moins que le bruit)."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path


def _banc():
    racine = Path(__file__).resolve().parent.parent
    sys.path.insert(0, str(racine / "scripts"))
    try:
        spec = importlib.util.spec_from_file_location(
            "banc_regle_temps_test", racine / "scripts" / "banc_sites_reels.py"
        )
        banc = importlib.util.module_from_spec(spec)
        sys.modules["banc_regle_temps_test"] = banc  # les dataclasses du banc le demandent
        spec.loader.exec_module(banc)
    finally:
        sys.path.remove(str(racine / "scripts"))
    return banc


def test_un_cas_d_une_requete_a_0_3_s_puis_0_4_s_est_tenu():
    assert not _banc().plus_lente(0.4, 0.3)


def test_un_cas_de_2_s_puis_2_5_s_n_est_pas_tenu():
    assert _banc().plus_lente(2.5, 2.0)


def test_plus_rapide_ou_egal_est_tenu():
    banc = _banc()
    assert not banc.plus_lente(1.0, 2.0) and not banc.plus_lente(2.0, 2.0)
