"""Étape 6 : `wisp "<demande>" <adresse> --reparer` de bout en bout avec le vrai moteur, sur un faux site qui
change entre deux lancements. Aucun réseau hors de la machine."""

from __future__ import annotations

import json
import socket

import pytest
from banc_methodes import Serveur, html_ssr
from banc_perturbations import _renommer_classes

from wisp import cli

DEMANDE = "titre, prix, ville et lien de chaque annonce"


@pytest.fixture(autouse=True)
def seulement_la_machine():
    connecter = socket.socket.connect

    def local(self, adresse, *reste):
        assert str(adresse[0]) in ("127.0.0.1", "::1"), f"connexion hors de la machine : {adresse}"
        return connecter(self, adresse, *reste)

    socket.socket.connect = local
    yield
    socket.socket.connect = connecter


def lignes_de(sortie):
    fichiers = sorted(sortie.glob("passe-*/annonces.jsonl"))
    assert fichiers, list(sortie.rglob("*"))
    return [json.loads(ligne) for ligne in fichiers[-1].read_text(encoding="utf-8").splitlines() if ligne.strip()]


def valeurs(lignes):
    return [{k: v for k, v in ligne.items() if not k.startswith("_")} for ligne in lignes]


def test_une_recette_qui_casse_se_repare_et_la_recolte_reprend(tmp_path, capsys):
    with Serveur(lambda r: html_ssr(r, 3)) as serveur:
        adresse = f"{serveur.racine}/"
        assert cli.main([DEMANDE, adresse, "--sortie", str(tmp_path)]) == 0
        avant = valeurs(lignes_de(tmp_path))
        assert (tmp_path / "signatures.json").is_file()  # la récolte réussie a gardé ses signatures
        capsys.readouterr()

        # Le site est inchangé : la recette est reprise telle quelle, rien n'est réparé.
        assert cli.main([DEMANDE, adresse, "--sortie", str(tmp_path), "--reparer"]) == 0
        calme = capsys.readouterr().out
        assert "rien à réparer" in calme and not (tmp_path / "recette.v1.yaml").exists()
        assert valeurs(lignes_de(tmp_path)) == avant

        # Le site renomme ses classes : la recette est réparée AVANT la récolte, l'ancienne est gardée.
        serveur.cas = _renommer_classes(serveur.cas, serveur.racine)
        assert cli.main([DEMANDE, adresse, "--sortie", str(tmp_path), "--reparer"]) == 0
    sortie = capsys.readouterr().out
    assert "version 2 écrite" in sortie and "réparation :" in sortie
    assert valeurs(lignes_de(tmp_path)) == avant  # mêmes valeurs qu'avant la casse, aucune devinée
    assert (tmp_path / "recette.v1.yaml").is_file()
    journal = json.loads((tmp_path / "reparations.json").read_text(encoding="utf-8"))
    assert journal[0]["version"] == 2 and journal[0]["changements"]


def test_sans_recette_a_reparer_la_commande_fabrique_comme_d_habitude(tmp_path, capsys):
    with Serveur(lambda r: html_ssr(r, 1)) as serveur:
        code = cli.main([DEMANDE, f"{serveur.racine}/", "--sortie", str(tmp_path), "--reparer"])
    sortie = capsys.readouterr().out
    assert code == 0 and "fabriquée à neuf" in sortie
    assert len(lignes_de(tmp_path)) == 12 and (tmp_path / "signatures.json").is_file()
