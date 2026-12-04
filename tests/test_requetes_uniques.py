"""Débit : dans une même commande, aucune adresse n'est demandée deux fois au site (serveur local qui compte), et le
rapport dit combien de requêtes chaque étape a faites."""

from __future__ import annotations

import collections
import socket

import pytest
from banc_methodes import Serveur, html_ssr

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


def doublons(requetes):
    return {cle: n for cle, n in collections.Counter(requetes).items() if n > 1}


def test_aucune_adresse_n_est_demandee_deux_fois(tmp_path, capsys):
    with Serveur(lambda r: html_ssr(r, 3)) as serveur:
        code = cli.main([DEMANDE, f"{serveur.racine}/", "--sortie", str(tmp_path)])
        requetes = list(serveur.requetes)
    sortie = capsys.readouterr().out
    assert code == 0, sortie
    assert doublons(requetes) == {}, requetes


def test_le_rapport_donne_les_requetes_par_etape(tmp_path, capsys):
    with Serveur(lambda r: html_ssr(r, 3)) as serveur:
        code = cli.main([DEMANDE, f"{serveur.racine}/", "--sortie", str(tmp_path)])
        requetes = list(serveur.requetes)
    sortie = capsys.readouterr().out
    assert code == 0, sortie
    ligne = next(ligne for ligne in sortie.splitlines() if ligne.startswith("Requêtes"))
    for etape in ("robots.txt", "profil", "essai", "récolte"):
        assert etape in ligne, ligne
    assert f"{len(requetes)} au total" in ligne, (ligne, requetes)
