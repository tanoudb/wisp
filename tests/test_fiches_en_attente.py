"""Une borne (`--pages-max`, `--essai`) ne laisse jamais une ligne à moitié : une ligne à deux niveaux (liste puis
fiche) n'est écrite que si ses deux niveaux sont lus. Les autres restent dans l'état, en attente, pour `reprendre`."""

from __future__ import annotations

import json
import socket

import pytest
import yaml
from banc_nextdata import DEMANDE, TOTAL, ServeurMarchand, nextdata_fiches

from wisp import cli


@pytest.fixture(autouse=True)
def seulement_la_machine():
    connecter = socket.socket.connect

    def local(self, adresse, *reste):
        assert str(adresse[0]) in ("127.0.0.1", "::1"), f"connexion hors de la machine : {adresse}"
        return connecter(self, adresse, *reste)

    socket.socket.connect = local
    yield
    socket.socket.connect = connecter


def _lignes(sortie, nom="annonces.jsonl"):
    fichiers = sorted(sortie.glob(f"passe-*/{nom}"))
    if not fichiers:
        return []
    return [json.loads(x) for x in fichiers[-1].read_text(encoding="utf-8").splitlines() if x.strip()]


def _resume(sortie):
    return json.loads(sorted(sortie.glob("passe-*/resume.json"))[-1].read_text(encoding="utf-8"))


@pytest.fixture
def borne(tmp_path):
    with ServeurMarchand(nextdata_fiches) as serveur:
        depart = f"{serveur.racine}{serveur.site.depart}"
        code = cli.main([DEMANDE, depart, "--sortie", str(tmp_path), "--pages-max", "3"])
        nom = yaml.safe_load((tmp_path / "recette.yaml").read_text(encoding="utf-8"))["nom"]
        yield {"code": code, "sortie": tmp_path, "nom": nom}


def test_une_borne_n_ecrit_que_des_lignes_completes(borne):
    lignes = _lignes(borne["sortie"])
    assert lignes, "aucune ligne écrite : le contrôle de qualité a tout bloqué"
    assert all(ligne.get("description") for ligne in lignes), lignes
    assert len(lignes) < TOTAL


def test_le_controle_de_qualite_ne_compte_pas_les_lignes_en_attente_comme_un_defaut(borne):
    qualite = _resume(borne["sortie"])["qualite"]
    assert qualite["verdict"] != "BLOQUÉ", qualite
    assert not qualite["bloquants"], qualite


def test_le_rapport_compte_les_fiches_qui_restent_a_lire(borne):
    attente = _resume(borne["sortie"])["en_attente"]["annonces"]
    assert attente >= 1
    rapport = sorted(borne["sortie"].glob("passe-*/rapport.md"))[-1].read_text(encoding="utf-8")
    assert f"{attente} fiches restent à lire" in rapport, rapport


def test_reprendre_finit_tout(borne):
    code = cli.main(["recolte", "reprendre", borne["nom"], "--sortie", str(borne["sortie"])])
    assert code == 0
    lignes = _lignes(borne["sortie"])
    assert len(lignes) == TOTAL
    assert all(ligne.get("description") for ligne in lignes)
    assert not _resume(borne["sortie"]).get("en_attente")


def test_essai_montre_cinq_lignes_completes(tmp_path, capsys):
    with ServeurMarchand(nextdata_fiches) as serveur:
        depart = f"{serveur.racine}{serveur.site.depart}"
        code = cli.main([DEMANDE, depart, "--sortie", str(tmp_path), "--essai"])
    montrees = [x for x in capsys.readouterr().out.splitlines() if x.startswith("  titre = ")]
    assert code == 0
    assert len(montrees) == 5, montrees
    assert all("description = Machine" in x for x in montrees), montrees
