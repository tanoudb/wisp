"""La calibration du simulateur : une table versionnée, tirée de mesures, lue par le simulateur."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from wisp.ia.banc import HoteSimule, Periode, Simulateur, generer_hotes
from wisp.ia.calibration import ANCIENNE, CHEMIN_TABLE, Calibration, charger, lire_table
from wisp.ia.collecte import collecter
from wisp.memoire.schema import CRANS

DOC = Path(__file__).resolve().parent.parent / "docs" / "essais" / "calibration-simulateur-2026-12-03.md"
# Empreinte de la collecte (6 hôtes, 3 jours, 25 pages, ε 0,15, graine 1) avec les constantes d'AVANT la calibration :
# l'ancien simulateur doit rester reproductible. Revue de la partie 2 (point 3) : le temps depuis la dernière requête
# se mesure depuis sa FIN et `defis_hote_passe` compte les défis, comme le produit ; seuls ces signaux du contexte
# changent (l'empreinte d'avant, `b254b395…`, correspondait aux anciens signaux ; mêmes issues, mêmes coûts).
EMPREINTE_ANCIEN_SIMULATEUR = "sha256:249f3970cbb53ac0d2c1838d26b23e1ab5758eb5b3af0e103597ca984e217eba"


def _hote(regle: str) -> HoteSimule:
    regles = {"liste": regle, "categorie": regle, "fiche": regle, "zone": regle}
    return HoteSimule("hote-000.localhost", "standard", "aucun", (Periode(0, regles),))


def test_l_ancien_simulateur_reste_reproductible(monkeypatch: pytest.MonkeyPatch) -> None:
    # L'empreinte couvre le commit du code : on impose celui où elle a été mesurée (56b32f18b146).
    monkeypatch.setattr("wisp.ia.collecte.commit_de_wisp", lambda: "56b32f18b146")
    c = collecter(generer_hotes(1, 6), range(3), pages=25, epsilon=0.15, graine=1, calibration=ANCIENNE)
    assert c.empreinte == EMPREINTE_ANCIEN_SIMULATEUR


def test_la_table_est_complete_et_chaque_chiffre_a_sa_source() -> None:
    brut = json.loads(CHEMIN_TABLE.read_text(encoding="utf-8"))
    assert set(brut["crans"]) == set(CRANS)
    for cran, v in brut["crans"].items():
        assert v["source"].strip(), cran
        assert v["secondes"] > 0 and v["octets"] > 0 and v["requetes"] >= 1
    assert "NON MESURÉ" in brut["crans"]["navigateur-identite"]["source"]
    assert brut["mesures"]["defi_si_rapide_insuffisant"]["n"] > 0  # la part vient d'un effectif, pas d'un réglage


def test_les_crans_coutent_de_plus_en_plus_cher() -> None:
    s = charger().secondes
    assert s["rapide"] < s["navigateur"] <= s["navigateur-identite"]


def test_le_simulateur_lit_la_table_par_defaut() -> None:
    cal = charger()
    sim = Simulateur([_hote("rapide")], 1, bruit_reseau=0)
    assert sim.calibration == cal
    for cran in CRANS:
        t = sim.tenter("hote-000.localhost", "liste", cran, 0, t=100.0 * (CRANS.index(cran) + 1))
        assert (t.cout_requetes, t.cout_ms, t.cout_octets) == (
            cal.requetes[cran], int(cal.secondes[cran] * 1000), cal.octets[cran],
        )  # fmt: skip


def test_le_cout_de_l_ancien_simulateur_est_celui_des_objectifs_v2() -> None:
    sim = Simulateur([_hote("rapide")], 1, bruit_reseau=0, calibration=ANCIENNE)
    t = sim.tenter("hote-000.localhost", "liste", "navigateur", 0)
    assert (t.cout_ms, t.cout_octets) == (1200, 60_000)


def test_un_cran_rapide_insuffisant_obtient_un_defi_selon_la_table() -> None:
    mesure = Simulateur([_hote("navigateur")], 1, bruit_reseau=0)
    ancien = Simulateur([_hote("navigateur")], 1, bruit_reseau=0, calibration=ANCIENNE)
    assert mesure.tenter("hote-000.localhost", "fiche", "rapide", 0).issue == "defi"
    assert ancien.tenter("hote-000.localhost", "fiche", "rapide", 0).issue == "vide"
    # un cran qui suffit n'obtient jamais de défi, et un navigateur insuffisant garde son issue
    assert mesure.tenter("hote-000.localhost", "fiche", "navigateur", 0, t=50.0).issue == "ok"
    assert (
        Simulateur([_hote("navigateur-identite")], 1, bruit_reseau=0)
        .tenter("hote-000.localhost", "fiche", "navigateur", 0)
        .issue
        == "bloque"
    )


def test_une_part_de_defi_entre_0_et_1_est_tiree_sans_toucher_au_reste() -> None:
    moitie = Calibration("moitie", ANCIENNE.secondes, ANCIENNE.octets, ANCIENNE.requetes, 0.5)
    sim = Simulateur([_hote("navigateur-identite")], 3, bruit_reseau=0, calibration=moitie)
    issues = [sim.tenter("hote-000.localhost", "fiche", "rapide", 0, t=20.0 * i).issue for i in range(200)]
    assert set(issues) == {"defi", "bloque"}
    assert 70 < issues.count("defi") < 130


def test_une_table_incomplete_ou_une_part_hors_bornes_est_refusee(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="couvrir"):
        Calibration("x", {"rapide": 1.0}, ANCIENNE.octets, ANCIENNE.requetes)
    with pytest.raises(ValueError, match="entre 0 et 1"):
        Calibration("x", ANCIENNE.secondes, ANCIENNE.octets, ANCIENNE.requetes, 1.5)
    brut = json.loads(CHEMIN_TABLE.read_text(encoding="utf-8"))
    del brut["crans"]["navigateur"]
    fichier = tmp_path / "table.json"
    fichier.write_text(json.dumps(brut), encoding="utf-8")
    with pytest.raises(KeyError):
        lire_table(fichier)


def test_le_document_de_calibration_dit_les_valeurs_de_la_table() -> None:
    texte = DOC.read_text(encoding="utf-8")
    for cran, v in json.loads(CHEMIN_TABLE.read_text(encoding="utf-8"))["crans"].items():
        ligne = next(x for x in texte.splitlines() if x.startswith(f"| {cran} | ") and v["source"] in x)
        assert f"{v['secondes']:.3f}".replace(".", ",") in ligne
