"""Revue de la partie 2, point 5 : le témoin « hasard » du banc est la génération de la ligne de commande.

`wisp recolte lancer --generation hasard` tire le cran et le rythme au hasard ; le retrait d'identité ne s'y
applique pas (il n'existe qu'en récolte partagée, refusée avec l'exploration). Le banc ne doit donc pas tirer de
retrait au hasard."""

from __future__ import annotations

import sys
from pathlib import Path

from wisp.ia.banc import generer_hotes_apres_gel
from wisp.ia.collecte import collecter

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import generations_banc as gb  # noqa: E402

HOTES = generer_hotes_apres_gel("essai-hasard", 6, premier=0)


def test_le_temoin_hasard_du_banc_ne_tire_aucun_retrait() -> None:
    decideur = gb.faire_hasard(701)
    c = collecter(HOTES, range(0, 2), pages=40, epsilon=0.0, graine=701, decideur=decideur)
    points = {d.point for p in c.passes for d in p.decisions}
    assert "retrait" not in points  # le produit refuse le retrait avec l'exploration
    assert "rythme" in points  # le rythme, lui, est tiré au hasard comme dans le produit
    assert any(e.politique == "hasard" for p in c.passes for e in p.episodes)  # le cran aussi


def test_la_table_des_politiques_utilise_ce_temoin() -> None:
    import inspect

    assert "faire_hasard(g)" in inspect.getsource(gb.politiques)
