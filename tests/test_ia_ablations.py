"""Ablations et rejeu : mêmes dimensions, témoins corrects, le bandit bat le hasard, le cas du changement de règles."""

from __future__ import annotations

import pytest

from wisp.ia.ablations import (
    VARIANTES,
    FrequenceHoteActionDecideur,
    Hasard,
    RegleFixe,
    entrainer_variante,
    rejouer,
)
from wisp.ia.banc import TYPES_PAGE, HoteSimule, Periode, generer_hotes
from wisp.ia.bandit import BanditReference
from wisp.ia.collecte import collecter
from wisp.ia.decision import Decision
from wisp.memoire.schema import CRANS

POSSIBLES = CRANS


@pytest.fixture(scope="module")
def entrainement():
    pytest.importorskip("numpy")
    c = collecter(generer_hotes(1, 60), range(3), pages=40, epsilon=0.2, graine=1)
    return c.episodes, c.decisions


def test_chaque_variante_garde_la_meme_dimension(entrainement) -> None:
    episodes, decisions = entrainement
    dims = set()
    for nom in VARIANTES:
        d = entrainer_variante(nom, episodes, decisions, 1)
        if isinstance(d, BanditReference):
            dims.add((d.contexte.dimension, len(d._cran["rapide"].poids[0])))
    assert len(dims) == 1  # cinq variantes du bandit, une seule forme


def test_variante_inconnue_refusee(entrainement) -> None:
    with pytest.raises(ValueError, match="inconnue"):
        entrainer_variante("magie", *entrainement, 1)


def test_sans_memoire_ne_lit_aucun_fait(entrainement) -> None:
    episodes, decisions = entrainement
    m = entrainer_variante("sans_memoire", episodes, decisions, 1)
    base = {"numero_tentative": 1, "pages_hote_passe": 3, "fournisseur": "cloudflare"}
    bruit = {**base, "cran_qui_suffit": "navigateur-identite", "crans_perdants": "rapide", "defis_recents": 9,
             "limites_recentes": 9, "age_j": 20.0}  # fmt: skip
    a = m.decider("cran", base, POSSIBLES, exploration_permise=True)
    b = m.decider("cran", bruit, POSSIBLES, exploration_permise=True)
    assert (a.action, a.distribution) == (b.action, b.distribution)


def test_hasard_est_uniforme_et_propension_1_sur_n() -> None:
    h = Hasard(3)
    comptes = dict.fromkeys(POSSIBLES, 0)
    for _ in range(3000):
        d = h.decider("cran", {}, POSSIBLES)
        assert d.propension == pytest.approx(1 / 3) and sum(d.distribution.values()) == pytest.approx(1.0)
        comptes[d.action] += 1
    assert all(abs(v / 3000 - 1 / 3) < 0.05 for v in comptes.values())


def test_regles_fixes_equivalent_a_la_partie_1() -> None:
    hotes = generer_hotes(1, 5)
    sans = collecter(hotes, range(2), pages=25, epsilon=0.0, graine=2)
    avec = collecter(hotes, range(2), pages=25, epsilon=0.0, graine=2, decideur=RegleFixe())
    cle = lambda c: [(e.hote, e.action, e.issue, e.tentative, e.horodatage) for e in c.episodes]  # noqa: E731
    assert cle(sans) == cle(avec)


def test_le_bandit_complet_bat_le_hasard_sur_le_simulateur(entrainement) -> None:
    episodes, decisions = entrainement
    hotes = generer_hotes(1, 20, premier=100)
    complet = rejouer(hotes, range(3, 6), entrainer_variante("complet", episodes, decisions, 1), pages=40, graine=1)
    hasard = rejouer(hotes, range(3, 6), Hasard(1), pages=40, graine=1)
    print(f"J complet {complet.valeur_j:.4f} hasard {hasard.valeur_j:.4f}")
    assert complet.valeur_j > hasard.valeur_j


def test_le_rejeu_compte_les_gardes_franchies() -> None:
    class SousLeNiveau:
        nom, version = "x", "1"

        def decider(self, point, contexte, possibles, faits=None, *, exploration_permise=False):
            if point != "cran":
                return None
            return Decision("cran", "rapide", tuple(possibles), "bandit-reference", "x", 1.0, {"rapide": 1.0}, {})

    r = rejouer(generer_hotes(1, 8), range(2), SousLeNiveau(), pages=30, graine=1)
    assert r.gardes_franchies > 0
    sans = rejouer(generer_hotes(1, 8), range(2), RegleFixe(), pages=30, graine=1)
    assert sans.gardes_franchies == 0


def test_le_temoin_par_hote_et_action_apprend_l_hote_en_ligne(entrainement) -> None:
    episodes, decisions = entrainement
    t = entrainer_variante("frequence_hote_action", episodes, decisions, 1)
    assert isinstance(t, FrequenceHoteActionDecideur)
    for _ in range(5):
        t.observer("h.localhost", "rapide", -0.5)  # rapide échoue ici, à chaque fois
    assert t.decider("cran", {}, POSSIBLES).action != "rapide"


def test_apres_changement_de_regles_le_bon_cran_revient_en_20_decisions(entrainement) -> None:
    """Cas 3 : la fiche de l'hôte passe de `rapide` à `navigateur` au jour 3."""
    episodes, decisions = entrainement
    regles = dict.fromkeys(TYPES_PAGE, "rapide")
    apres = {**regles, "fiche": "navigateur"}
    hote = HoteSimule("hote-900.localhost", "test", "cloudflare", (Periode(0, regles), Periode(3, apres)))
    modele = entrainer_variante("complet", episodes, decisions, 1)
    r = rejouer([hote], range(3, 6), modele, pages=80, graine=1)
    fiche = [(d, s) for p in sorted(r.passes, key=lambda x: x.jour) for _, tp, d, s in p.departs if tp == "fiche"]
    posterieures = fiche[20:]
    part = sum(d == s for d, s in posterieures) / len(posterieures)
    print(f"cas 3 : part du cran suffisant après les 20 premières décisions = {part:.3f} sur {len(posterieures)}")
    assert part >= 0.9


@pytest.fixture(autouse=True)
def _registre_des_lots_vide(tmp_path, monkeypatch) -> None:
    """Le registre versionné des lots finaux lus (`docs/essais/lots-lus.json`) n'est pas celui de ces essais."""
    monkeypatch.setenv("WISP_LOTS_LUS", str(tmp_path / "lots-lus.json"))


def _main_du_script():
    import sys
    from pathlib import Path

    pytest.importorskip("numpy")
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
    from mesure_decision_hors_ligne import main

    return main


def test_le_script_ecrit_sa_section_et_le_json(tmp_path, capsys) -> None:
    import json

    main = _main_du_script()
    argv = ["--lot", "validation", "--graines", "1-1", "--hotes-evaluation", "6", "--sortie", str(tmp_path),
            "--rapport", str(tmp_path / "rapport.md")]  # fmt: skip
    assert main(argv) == 0
    sortie = capsys.readouterr().out
    assert all(f"C{i}" in sortie for i in (1, 3, 4, 5, 6, 7, 9))
    (brut,) = tmp_path.glob("decision-hors-ligne-validation-*.json")
    donnees = json.loads(brut.read_text())
    assert {"C1", "C3", "C5", "C6", "C7", "C9"} <= set(donnees["criteres"])
    texte = (tmp_path / "rapport.md").read_text()
    assert "<!-- debut:hors_ligne_validation -->" in texte and "tenu" in texte


def test_le_lot_final_ne_se_lit_qu_une_fois(tmp_path, capsys) -> None:
    main = _main_du_script()
    argv = ["--lot", "final", "--graines", "101-101", "--hotes-evaluation", "4", "--sortie", str(tmp_path),
            "--rapport", str(tmp_path / "rapport.md")]  # fmt: skip
    assert main(argv) == 0
    assert main(argv) == 2  # déjà lu
    assert "ne se lit qu'une fois" in capsys.readouterr().out


def test_le_lot_final2_est_neuf_et_ne_se_lit_qu_une_fois(tmp_path, capsys) -> None:
    import sys
    from pathlib import Path

    main = _main_du_script()
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
    from mesure_decision_hors_ligne import LOTS

    deja_lus = [*range(60, 75), *range(75, 105)]
    neuf = range(LOTS["final2"]["premier"], LOTS["final2"]["premier"] + LOTS["final2"]["nombre"])
    assert not set(neuf) & set(deja_lus)
    assert not set(LOTS["final2"]["graines"]) & {*range(1, 6), *range(101, 106)}
    argv = ["--lot", "final2", "--graines", "201-201", "--hotes-evaluation", "4", "--sortie", str(tmp_path),
            "--rapport", str(tmp_path / "rapport.md")]  # fmt: skip
    assert main(argv) == 0
    assert main(argv) == 2
    assert "ne se lit qu'une fois" in capsys.readouterr().out


def test_les_blocs_du_bootstrap_sont_des_hotes_pas_des_hote_graine() -> None:
    """Constat 9 : 30 hôtes lus avec 5 graines font 30 blocs, pas 150 ; les valeurs d'un hôte sont réunies."""
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
    from mesure_decision_rapport import par_hote

    blocs = {f"hote-{i:03d}.localhost@{g}": [float(i + g)] for i in range(30) for g in range(101, 106)}
    regroupes = par_hote(blocs, lambda a, b: [*a, *b])
    assert len(blocs) == 150 and len(regroupes) == 30
    assert sorted(regroupes["hote-007.localhost"]) == [108.0, 109.0, 110.0, 111.0, 112.0]
