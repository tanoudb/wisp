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
    """Les adresses demandées plus d'une fois. La page de départ part une seconde fois, voulue : la preuve du profil
    (le client nu relit la même adresse que l'empreinte, pour dire s'il reçoit la même réponse)."""
    plus = {cle: n for cle, n in collections.Counter(requetes).items() if n > 1}
    if plus.get(("GET", "/")) == 2:
        del plus[("GET", "/")]
    return plus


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


def test_concurrence_ecrit_le_moteur_http_et_lit_les_fiches_en_parallele(tmp_path, capsys):
    from banc_methodes import liste_vers_fiches

    from wisp.recettes import lire

    with Serveur(lambda r: liste_vers_fiches(r, 12)) as serveur:
        code = cli.main([DEMANDE, f"{serveur.racine}/", "--sortie", str(tmp_path), "--concurrence", "4"])
        requetes = list(serveur.requetes)
    sortie = capsys.readouterr().out
    assert code == 0, sortie
    recette = lire(tmp_path / "recette.yaml")
    assert recette.moteur == "http" and recette.concurrence == 4
    assert "4 pages lues à la fois" in sortie
    assert doublons(requetes) == {}, requetes
    assert len([c for _, c in requetes if c.startswith("/fiche/")]) == 12


def test_concurrence_hors_bornes_est_refusee_avant_toute_page(tmp_path, capsys):
    with Serveur(lambda r: html_ssr(r, 1)) as serveur:
        code = cli.main([DEMANDE, f"{serveur.racine}/", "--sortie", str(tmp_path), "--concurrence", "9"])
        requetes = list(serveur.requetes)
    assert code == 2 and "--concurrence" in capsys.readouterr().err
    assert requetes == []
