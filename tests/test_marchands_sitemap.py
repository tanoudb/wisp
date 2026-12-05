"""Un sitemap de produits sert de source d'adresses quand il existe (M5) : une boutique sans liste ni API, dont le seul
chemin est le sitemap (un fichier d'adresses, ou un index dont le fichier des produits vient en premier). Les fiches
sont lues une à une ; les valeurs sont comparées à la vérité du faux site."""

from __future__ import annotations

import json
import socket

import pytest
from banc_marchands import ServeurMarchand, mesurer, sitemap_produits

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


@pytest.mark.parametrize("avec_index", [False, True], ids=["urlset", "index"])
def test_le_sitemap_de_produits_donne_les_adresses_des_fiches(tmp_path, avec_index):
    with ServeurMarchand(lambda r: sitemap_produits(r, avec_index)) as serveur:
        site = serveur.site
        code = cli.main([site.demande, f"{serveur.racine}{site.depart}", "--sortie", str(tmp_path)])
        requetes = list(site.requetes)
        verite = site.verite()
    assert code == 0
    essai = json.loads((tmp_path / "essai.json").read_text(encoding="utf-8"))
    assert essai["methode"] == "M5", essai["methode"]
    lignes = [
        json.loads(ligne)
        for ligne in sorted(tmp_path.glob("passe-*/produits.jsonl"))[-1].read_text(encoding="utf-8").splitlines()
    ]
    m = mesurer(lignes, verite, site.champs)
    assert m["completude"] >= 0.90 and m["exactitude"] >= 0.95 and m["rappel"] >= 0.95, m
    assert not any(q in ("/a-propos", "/contact") for q in requetes), "une page du fichier des pages a été lue"
