"""Le groupe `wisp mission` : création, liste, détail, lancement à blanc (aucune requête)."""

from __future__ import annotations

import json

from wisp import cli, mission

DEMANDE = "titre, prix et lien de chaque annonce"


def _creer(capsys, nom="m1", adresse="https://exemple.test/a"):
    code = cli.main(["mission", "creer", DEMANDE, adresse, "--autorisation", "test", "--nom", nom])
    assert code == 0, capsys.readouterr().err
    return mission.charger(nom)


def test_creer_liste_et_voir(capsys):
    m = _creer(capsys)
    assert m.nom == "m1" and m.etat == "planifiee"
    capsys.readouterr()

    assert cli.main(["mission", "lister"]) == 0
    assert "m1" in capsys.readouterr().out

    assert cli.main(["mission", "lister", "--json"]) == 0
    donnees = json.loads(capsys.readouterr().out)
    assert donnees[0]["nom"] == "m1"

    assert cli.main(["mission", "voir", "m1"]) == 0
    assert "titre, prix et lien" in capsys.readouterr().out

    assert cli.main(["mission", "voir", "m1", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["adresse"] == "https://exemple.test/a"


def test_un_nom_deja_pris_est_refuse_sans_ecraser(capsys):
    _creer(capsys)
    assert cli.main(["mission", "creer", DEMANDE, "https://autre.test/a", "--autorisation", "test", "--nom", "m1"]) == 2
    assert "existe déjà" in capsys.readouterr().err
    assert mission.charger("m1").adresse == "https://exemple.test/a"


def test_lancer_a_blanc_affiche_la_commande(capsys):
    _creer(capsys)
    capsys.readouterr()
    assert cli.main(["mission", "lancer", "m1", "--a-blanc"]) == 0
    sortie = capsys.readouterr().out
    assert "wisp.cli" in sortie and DEMANDE in sortie
    assert mission.charger("m1").etat == "planifiee"


def test_une_mission_inconnue_donne_le_code_2(capsys):
    assert cli.main(["mission", "voir", "absente"]) == 2
    assert "aucune mission" in capsys.readouterr().err
