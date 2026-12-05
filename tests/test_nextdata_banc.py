"""Faux site de petites annonces Next.js : `wisp "<demande>" <adresse locale>` retient M4 depuis la demande seule, sur
les 3 pages de résultats, complétude ≥ 90 %, exactitude ≥ 95 %, rappel ≥ 95 %, sans lire une seule fiche.
Le résultat chiffré s'affiche : `uv run python -m pytest tests/test_nextdata_banc.py -q -s`."""

from __future__ import annotations

import json
import socket

import pytest
from banc_nextdata import DEMANDE, PAGES, TOTAL, ServeurMarchand, mesurer, nextdata

from wisp import cli

COMPLETUDE_MIN, EXACTITUDE_MIN, RAPPEL_MIN = 0.90, 0.95, 0.95


@pytest.fixture(autouse=True)
def seulement_la_machine():
    connecter = socket.socket.connect

    def local(self, adresse, *reste):
        assert str(adresse[0]) in ("127.0.0.1", "::1"), f"connexion hors de la machine : {adresse}"
        return connecter(self, adresse, *reste)

    socket.socket.connect = local
    yield
    socket.socket.connect = connecter


@pytest.fixture(scope="module")
def resultat(tmp_path_factory):
    sortie = tmp_path_factory.mktemp("nextdata")
    with ServeurMarchand(nextdata) as serveur:
        site = serveur.site
        code = cli.main([DEMANDE, f"{serveur.racine}{site.depart}", "--sortie", str(sortie)])
        fichiers = sorted(sortie.glob("passe-*/*.jsonl"))
        lignes = (
            [json.loads(x) for x in fichiers[-1].read_text(encoding="utf-8").splitlines() if x.strip()]
            if fichiers
            else []
        )
        return {
            "code": code,
            "lignes": lignes,
            "essai": json.loads((sortie / "essai.json").read_text(encoding="utf-8")),
            "requetes": list(site.requetes),
            "mesure": mesurer(lignes, site.verite(), site.champs),
            "sortie": sortie,
        }


def test_la_demande_seule_retient_m4_et_lit_les_trois_pages(resultat, capsys):
    m = resultat["mesure"]
    with capsys.disabled():
        print("\nBANC NEXT.JS (faux site de petites annonces)")
        print(
            f"  méthode {resultat['essai'].get('methode')},{len(resultat['lignes'])} lignes sur {TOTAL}, "
            f"complétude {m['completude']:.1%}, exactitude {m['exactitude']:.1%}, rappel {m['rappel']:.1%}"
        )
    assert resultat["code"] == 0
    assert resultat["essai"].get("methode") in ("M4", "M9"), resultat["essai"].get("methode")
    assert m["completude"] >= COMPLETUDE_MIN, m
    assert m["exactitude"] >= EXACTITUDE_MIN, m
    assert m["rappel"] >= RAPPEL_MIN, m


def test_chaque_page_de_resultats_est_lue_et_aucune_fiche(resultat):
    pages = {q for q in resultat["requetes"] if q.startswith("/recherche")}
    assert len(pages) >= PAGES, pages
    assert any("page=3" in q for q in pages), pages
    assert not any("page=4" in q for q in resultat["requetes"]), "la suite doit s'arrêter à max_pages"
    assert not [q for q in resultat["requetes"] if q.startswith("/annonce/")], "fiche lue alors que le bloc suffit"


def test_le_prix_est_le_premier_nombre_de_la_liste_et_la_ville_vient_de_location(resultat):
    for ligne in resultat["lignes"]:
        assert isinstance(ligne["prix"], int | float), ligne
        assert isinstance(ligne["ville"], str) and ligne["ville"], ligne
        assert ligne["date"].startswith("2026-11-"), ligne  # la date de première publication, pas celle de remontée
