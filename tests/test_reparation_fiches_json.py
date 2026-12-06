"""`--reparer` lit aussi les fiches d'une règle `suivre: json` : une casse côté fiche (la clé de la description change
d'une passe à l'autre) est réparée au lieu de bloquer la passe. Faux site Next.js local, aucun réseau."""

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


def _lignes(sortie):
    fichiers = sorted(sortie.glob("passe-*/annonces.jsonl"))
    if not fichiers:
        return []
    return [json.loads(x) for x in fichiers[-1].read_text(encoding="utf-8").splitlines() if x.strip()]


def _renommer_la_cle(site, ancienne: str, nouvelle: str) -> None:
    """Le site renomme une clé dans le bloc de chaque fiche (la liste ne change pas)."""

    def renomme(route):
        def lire(chemin):
            statut, genre, corps, entetes = route(chemin)
            return statut, genre, corps.replace(f'"{ancienne}":', f'"{nouvelle}":'), entetes

        return lire

    for chemin in [c for c in site.routes if c.startswith("/annonce/")]:
        site.routes[chemin] = renomme(site.routes[chemin])


def test_une_cle_de_la_fiche_renommee_est_reparee_et_les_descriptions_restent_justes(tmp_path):
    with ServeurMarchand(nextdata_fiches) as serveur:
        depart = f"{serveur.racine}{serveur.site.depart}"
        assert cli.main([DEMANDE, depart, "--sortie", str(tmp_path)]) == 0
        verite = {a["lien"]: a["description"] for a in serveur.site.verite()}
        assert len(_lignes(tmp_path)) == TOTAL

        _renommer_la_cle(serveur.site, "body", "texte_annonce")
        code = cli.main([DEMANDE, depart, "--sortie", str(tmp_path), "--reparer"])
    lignes = _lignes(tmp_path)
    assert code == 0
    assert len(lignes) == TOTAL
    assert {ligne["lien"]: ligne["description"] for ligne in lignes} == verite
    recette = yaml.safe_load((tmp_path / "recette.yaml").read_text(encoding="utf-8"))
    assert recette["pages"]["fiche"]["enregistrements"][0]["champs"]["description"]["json"] == "texte_annonce"
    assert (tmp_path / "recette.v1.yaml").exists()  # l'ancienne recette est gardée
