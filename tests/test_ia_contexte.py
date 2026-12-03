"""Le contexte du bandit : vecteur stable, versionné, sans `cran` ni `type_page`, groupes retirables."""

from __future__ import annotations

import pytest

from wisp.ia.contexte import GROUPES, ContexteV1, champs_faits, contexte_de
from wisp.memoire.faits import Faits
from wisp.memoire.schema import Observation


def _observation(**explicite) -> Observation:
    base = {"cran": "rapide", "type_page": "fiche", "numero_tentative": 1, "pages_hote_passe": 4, "json_vu": 1}
    return Observation(version=1, explicite={**base, **explicite})


def _faits() -> Faits:
    return Faits("navigateur", frozenset({"rapide"}), 2, 1, 3.0)


def test_la_dimension_correspond_aux_noms_et_au_biais() -> None:
    c = ContexteV1()
    assert c.dimension == len(c.noms) == 1 + sum(len(v) for v in GROUPES.values())
    assert c.vectoriser({})[0] == 1.0


def test_ni_cran_ni_type_page_dans_le_contexte() -> None:
    ctx = contexte_de(_observation(), None)
    assert "cran" not in ctx and "type_page" not in ctx and ctx["pages_hote_passe"] == 4


def test_les_faits_entrent_dans_le_vecteur() -> None:
    c = ContexteV1()
    avec = c.vectoriser(contexte_de(_observation(), _faits()))
    sans = c.vectoriser(contexte_de(_observation(), None))
    i = c.noms.index("memoire.cran_qui_suffit=navigateur")
    assert avec[i] == 1.0 and sans[i] == 0.0
    assert sans[c.noms.index("memoire.cran_qui_suffit=aucun")] == 1.0


def test_champs_faits_sans_fait() -> None:
    assert champs_faits(None) == {"cran_qui_suffit": "aucun"}


def test_un_groupe_retire_est_mis_a_zero_sans_changer_la_forme() -> None:
    complet = ContexteV1()
    reduit = ContexteV1(groupes=("etat_hote",))
    ctx = contexte_de(_observation(), _faits())
    a, b = complet.vectoriser(ctx), reduit.vectoriser(ctx)
    assert len(a) == len(b)
    assert all(v == 0.0 for n, v in zip(reduit.noms, b, strict=True) if n.startswith("memoire."))
    assert b[reduit.noms.index("explicite.pages_hote_passe")] == a[complet.noms.index("explicite.pages_hote_passe")]


def test_groupe_inconnu_refuse() -> None:
    with pytest.raises(ValueError, match="inconnu"):
        ContexteV1(groupes=("magie",))


def test_valeurs_absurdes_valent_zero() -> None:
    c = ContexteV1()
    v = c.vectoriser({"pages_hote_passe": float("nan"), "defis_hote_passe": "x", "refus_hote_passe": -3})
    assert all(x == x and abs(x) < 50 for x in v)
    assert v[c.noms.index("explicite.pages_hote_passe")] == 0.0
    assert v[c.noms.index("explicite.refus_hote_passe")] == 0.0
