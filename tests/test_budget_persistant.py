"""Budget de volume gardé entre deux passes (`wisp.sources`) : fichier JSON, horloge factice, aucun réseau."""

from __future__ import annotations

import json

import pytest

from wisp.sources import (
    BUDGET_VERSION,
    BudgetIllisible,
    BudgetVolume,
    charger_budget,
    sauver_budget,
)


class Horloge:
    def __init__(self, t: float = 1000.0) -> None:
        self.t = t

    def __call__(self) -> float:
        return self.t


def test_un_budget_garde_se_relit_avec_les_memes_compteurs(tmp_path):
    h = Horloge()
    b = BudgetVolume({"s.test": 10}, fenetre_s=60, marge=0.8, horloge=h)
    for _ in range(8):
        b.enregistrer("s.test")
    sauver_budget(tmp_path / "budget.json", b)
    h.t += 10
    b2 = BudgetVolume({"s.test": 10}, fenetre_s=60, marge=0.8, horloge=h)
    assert charger_budget(tmp_path / "budget.json", b2) == 8
    assert b2.restant("s.test") == 2
    assert b2.decision("s.test") == "basculer"


def test_les_evenements_sortis_de_la_fenetre_ne_sont_pas_repris(tmp_path):
    h = Horloge()
    b = BudgetVolume({"s.test": 10}, fenetre_s=60, marge=0.8, horloge=h)
    b.enregistrer("s.test", 8)
    sauver_budget(tmp_path / "b.json", b)
    h.t += 60  # sorti de la fenêtre : l'instant est au bord (instant <= limite)
    b2 = BudgetVolume({"s.test": 10}, fenetre_s=60, marge=0.8, horloge=h)
    assert charger_budget(tmp_path / "b.json", b2) == 0
    assert b2.restant("s.test") == 10


def test_un_evenement_garde_d_avant_la_fenetre_ne_compte_pas(tmp_path):
    chemin = tmp_path / "b.json"
    chemin.write_text(json.dumps({"version": BUDGET_VERSION, "evenements": [[500.0, "s.test", 4]]}), encoding="utf-8")
    b = BudgetVolume({"s.test": 10}, fenetre_s=60, marge=0.8, horloge=Horloge(1000.0))
    assert charger_budget(chemin, b) == 0
    assert b.restant("s.test") == 10


def test_les_evenements_par_adresse_sont_repris_a_part(tmp_path):
    h = Horloge()
    b = BudgetVolume({"s.test": 100}, fenetre_s=60, marge=1.0, plafond_par_ip=3, horloge=h)
    for _ in range(3):
        b.enregistrer("s.test", ip="10.0.0.1")
    sauver_budget(tmp_path / "b.json", b)
    b2 = BudgetVolume({"s.test": 100}, fenetre_s=60, marge=1.0, plafond_par_ip=3, horloge=h)
    assert charger_budget(tmp_path / "b.json", b2) == 3  # les mesures par adresse ne comptent pas deux fois
    assert b2.restant("s.test") == 97
    assert b2.decision("s.test", ip="10.0.0.1") == "basculer"
    assert b2.decision("s.test", ip="10.0.0.2") == "continuer"


def test_les_plafonds_restent_ceux_d_aujourd_hui(tmp_path):
    h = Horloge()
    b = BudgetVolume({"s.test": 10}, fenetre_s=60, marge=1.0, horloge=h)
    b.enregistrer("s.test", 5)
    sauver_budget(tmp_path / "b.json", b)
    etat = json.loads((tmp_path / "b.json").read_text(encoding="utf-8"))
    assert etat["plafonds"] == {"s.test": 10} and etat["fenetre_s"] == 60 and etat["marge"] == 1.0
    # plafond plus serré dans le plan d'aujourd'hui : les 5 requêtes gardées comptent pour lui
    b2 = BudgetVolume({"s.test": 5}, fenetre_s=60, marge=1.0, horloge=h)
    assert charger_budget(tmp_path / "b.json", b2) == 1
    assert b2.restant("s.test") == 0
    assert b2.decision("s.test") == "basculer"


def test_un_fichier_absent_est_un_premier_passage_sans_rien_reprendre(tmp_path):
    b = BudgetVolume({"s.test": 10}, fenetre_s=60, horloge=Horloge())
    assert charger_budget(tmp_path / "jamais.json", b) == 0
    assert b.restant("s.test") == 10
    assert not (tmp_path / "jamais.json").exists()  # la lecture ne crée rien


def test_un_budget_illisible_est_dit_avec_sa_raison(tmp_path):
    chemin = tmp_path / "b.json"
    b = BudgetVolume({"s.test": 10}, fenetre_s=60, horloge=Horloge())
    for contenu in (
        "{pas du json",
        "[]",
        '{"version": 2}',
        '{"version": true}',
        '{"version": 1}',
        '{"version": 1, "evenements": {}}',
    ):
        chemin.write_text(contenu, encoding="utf-8")
        with pytest.raises(BudgetIllisible) as err:
            charger_budget(chemin, b)
        assert str(err.value).startswith(str(chemin))
    cas = [
        {"evenements": [[1000.0, "s.test"]]},
        {"evenements": [[True, "s.test", 1]]},
        {"evenements": [["1000", "s.test", 1]]},
        {"evenements": [[1000.0, "", 1]]},
        {"evenements": [[1000.0, "s.test", 0]]},
        {"evenements": [[1000.0, "s.test", 1.5]]},
        {"evenements": [], "evenements_par_ip": [[1000.0, "s.test", 1]]},
        {"evenements": [], "evenements_par_ip": [[1000.0, "s.test", "", 1]]},
    ]
    for donnees in cas:
        chemin.write_text(json.dumps({"version": BUDGET_VERSION, **donnees}), encoding="utf-8")
        with pytest.raises(BudgetIllisible):
            charger_budget(chemin, b)


def test_sauver_cree_le_dossier_et_ne_laisse_pas_de_fichier_temporaire(tmp_path):
    b = BudgetVolume({"s.test": 10}, fenetre_s=60, horloge=Horloge())
    b.enregistrer("s.test")
    chemin = tmp_path / "dossier" / "sous" / "budget.json"
    sauver_budget(chemin, b)
    assert chemin.is_file()
    assert not chemin.with_name(chemin.name + ".tmp").exists()
    etat = json.loads(chemin.read_text(encoding="utf-8"))
    assert etat["version"] == BUDGET_VERSION and len(etat["evenements"]) == 1


def test_sauver_remplace_l_etat_d_avant(tmp_path):
    h = Horloge()
    b = BudgetVolume({"s.test": 10}, fenetre_s=60, horloge=h)
    chemin = tmp_path / "b.json"
    b.enregistrer("s.test")
    sauver_budget(chemin, b)
    b.enregistrer("s.test")
    sauver_budget(chemin, b)
    etat = json.loads(chemin.read_text(encoding="utf-8"))
    assert len(etat["evenements"]) == 2


def test_l_etat_ecarte_les_evenements_sortis_de_la_fenetre():
    h = Horloge(100.0)
    b = BudgetVolume({"s.test": 10}, fenetre_s=60, horloge=h)
    b.enregistrer("s.test", 3)
    h.t = 180.0  # sorti (100 <= 180 - 60 = 120)
    b.enregistrer("s.test", 2)
    etat = b.etat()
    assert etat["evenements"] == [[180.0, "s.test", 2]]
