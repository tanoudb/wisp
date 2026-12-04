"""Le registre de la commande `wisp "<demande>"` est à part de celui des expériences."""

import pytest

from wisp import autorisations
from wisp.ia.exploration import ExperienceRefusee


def test_absent_ou_vide_aucune_autorisation(tmp_path, monkeypatch):
    monkeypatch.setenv(autorisations.VARIABLE, str(tmp_path / "absent.yaml"))
    assert autorisations.charger() == {}
    (tmp_path / "vide.yaml").write_text("sites: []\n", encoding="utf-8")
    assert autorisations.charger(tmp_path / "vide.yaml") == {}


def test_le_depot_n_en_livre_aucune(monkeypatch):
    monkeypatch.delenv(autorisations.VARIABLE, raising=False)
    assert autorisations.charger() == {}


def test_une_ligne_par_hote(tmp_path):
    f = tmp_path / "a.yaml"
    f.write_text("sites:\n  - hote: Exemple.fr\n    autorisation: accord du 12/11\n", encoding="utf-8")
    assert autorisations.charger(f) == {"exemple.fr": "accord du 12/11"}


def test_ligne_sans_texte_refusee(tmp_path):
    f = tmp_path / "a.yaml"
    f.write_text("sites:\n  - hote: exemple.fr\n", encoding="utf-8")
    with pytest.raises(ExperienceRefusee):
        autorisations.charger(f)


def test_le_registre_des_experiences_ne_donne_pas_le_droit_de_recolter(tmp_path, monkeypatch):
    exp = tmp_path / "exp.yaml"
    exp.write_text("sites:\n  - hote: exemple.fr\n    autorisation: accord\n", encoding="utf-8")
    monkeypatch.setenv("WISP_EXPERIENCES", str(exp))
    monkeypatch.setenv(autorisations.VARIABLE, str(tmp_path / "absent.yaml"))
    assert autorisations.charger() == {}
