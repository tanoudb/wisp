"""M9 (liste CSS puis fiches) : une fiche que la liste donne par son lien est lue même si son adresse n'entre pas
dans le motif (autre rubrique, autre profondeur, paramètres). Elle n'arrête pas la passe ; depuis le tour 5 le motif
couvre tous les liens de la liste, donc aucun avertissement. Faux site local, aucun réseau hors de la machine."""

from __future__ import annotations

import json
import socket

import pytest
from banc_methodes import Cas, Serveur, fiche, page_fiche
from banc_recettes import DEMANDE

from wisp import cli

NOMBRE = 12


@pytest.fixture(autouse=True)
def seulement_la_machine():
    connecter = socket.socket.connect

    def local(self, adresse, *reste):
        assert str(adresse[0]) in ("127.0.0.1", "::1"), f"connexion hors de la machine : {adresse}"
        return connecter(self, adresse, *reste)

    socket.socket.connect = local
    yield
    socket.socket.connect = connecter


def _chemin(i: int) -> str:
    """Les huit premières fiches sont `/fiche/<i>` ; les autres, d'une autre profondeur ou avec des paramètres."""
    if i <= 8:
        return f"/fiche/{i}"
    return {
        9: f"/rubrique/sous-rubrique/{i}",
        10: f"/fiche/{i}?origine=liste&rang=10",
        11: f"/pro/{i}",
        12: f"/rubrique/{i}",
    }[i]


def _site(racine: str) -> Cas:
    cartes = "".join(
        f'<article class="annonce"><a class="lien" href="{_chemin(i)}"><h2 class="titre">{fiche(i)["titre"]}</h2></a>'
        f'<span class="ref">Réf. {i:04d}</span><p class="resume">Belle maison, voir la fiche.</p></article>'
        for i in range(1, NOMBRE + 1)
    )
    accueil = f"<html><head><title>Annonces</title></head><body><h1>Annonces</h1><main>{cartes}</main></body></html>"
    routes = {("GET", "/"): (200, "text/html", accueil)}
    for i in range(1, NOMBRE + 1):
        routes[("GET", _chemin(i).split("?")[0])] = 200, "text/html", page_fiche(i)
    return Cas("liste_fiches_adresses", "M9", routes)


def test_des_fiches_d_autres_formes_sont_lues_et_couvertes_par_le_motif(tmp_path):
    with Serveur(_site) as serveur:
        code = cli.main([DEMANDE, f"{serveur.racine}/", "--sortie", str(tmp_path)])
    fichiers = sorted(tmp_path.glob("passe-*/annonces.jsonl"))
    lignes = [json.loads(x) for x in fichiers[-1].read_text(encoding="utf-8").splitlines() if x.strip()]
    assert code == 0
    assert len(lignes) == NOMBRE, lignes
    assert all(ligne.get("prix") and ligne.get("ville") for ligne in lignes), lignes
    resume = json.loads(sorted(tmp_path.glob("passe-*/resume.json"))[-1].read_text(encoding="utf-8"))
    # Tour 5 : le motif est appris sur tous les liens de la liste, donc ces formes entrent dans le motif
    # (avant : lues « hors du motif », avec un avertissement compté).
    hors = [g for g in resume["alertes_lecture"]["groupes"] if "hors du motif" in g["message"]]
    assert not hors, resume["alertes_lecture"]
