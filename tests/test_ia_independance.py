"""Les jeux de test neufs : fournisseur tiré sans lien avec la famille, tirage après le gel du modèle."""

from __future__ import annotations

import pytest

from wisp.ia.banc import FOURNISSEUR_DE_FAMILLE, generer_hotes, generer_hotes_apres_gel
from wisp.ia.independance import ALPHA, SEUIL_KHI2_PAR_DDL, khi2_independance

GEL = "sha256:gel-de-test"


def _paires(hotes):
    return [(h.famille, h.fournisseur) for h in hotes]


def test_le_seuil_est_celui_du_document_de_version_3() -> None:
    # fixé avant toute mesure : α = 0,01, 4 degrés de liberté pour 3 familles × 3 fournisseurs
    assert ALPHA == 0.01 and SEUIL_KHI2_PAR_DDL[4] == 13.277


def test_les_anciens_jeux_sont_lies_et_le_test_le_voit() -> None:
    r = khi2_independance(_paires(generer_hotes(1, 300)))
    assert not r["independant"] and r["v_cramer"] == pytest.approx(1.0) and r["khi2"] > 500


def test_les_nouveaux_jeux_tirent_le_fournisseur_sans_lien_avec_la_famille() -> None:
    r = khi2_independance(_paires(generer_hotes_apres_gel(GEL, 3000)))
    assert r["independant"], r
    assert r["v_cramer"] < 0.06 and r["effectif_attendu_min"] > 100


def test_le_fournisseur_lie_rend_les_memes_hotes_avec_le_lien_d_avant() -> None:
    libres = generer_hotes_apres_gel(GEL, 40)
    lies = generer_hotes_apres_gel(GEL, 40, fournisseur="lie")
    assert all(h.fournisseur == FOURNISSEUR_DE_FAMILLE[h.famille] for h in lies)
    assert [(h.nom, h.famille, h.periodes) for h in libres] == [(h.nom, h.famille, h.periodes) for h in lies]
    assert any(a.fournisseur != b.fournisseur for a, b in zip(libres, lies, strict=True))


def test_les_hotes_dependent_du_gel_et_ne_changent_pas_avec_leur_nombre() -> None:
    assert generer_hotes_apres_gel(GEL, 8) == generer_hotes_apres_gel(GEL, 8)
    assert generer_hotes_apres_gel(GEL, 5, premier=3) == generer_hotes_apres_gel(GEL, 8)[3:]
    assert generer_hotes_apres_gel(GEL, 8) != generer_hotes_apres_gel("sha256:autre-gel", 8)


def test_sans_empreinte_de_gel_aucun_hote_n_est_tire() -> None:
    with pytest.raises(ValueError, match="gel"):
        generer_hotes_apres_gel("", 3)
    with pytest.raises(ValueError, match="inconnu"):
        generer_hotes_apres_gel(GEL, 3, fournisseur="aleatoire")


def test_le_khi2_refuse_une_table_degeneree() -> None:
    with pytest.raises(ValueError):
        khi2_independance([("a", "x"), ("a", "y")])
