"""Banc des plateformes marchandes : pour chaque faux site (Shopify, WooCommerce, JSON-LD seul, microdonnées seules),
`wisp "<demande>" <adresse locale>` donne, depuis la demande seule, des lignes comparées à la vérité du faux site :
complétude ≥ 90 %, exactitude ≥ 95 %, rappel ≥ 95 %, par la voie directe (celle que la plateforme documente).
Le résultat chiffré s'affiche : `uv run python -m pytest tests/test_marchands_banc.py -q -s`."""

from __future__ import annotations

import json
import socket

import pytest
from banc_marchands import SITES, ServeurMarchand, mesurer

from wisp import cli

COMPLETUDE_MIN, EXACTITUDE_MIN, RAPPEL_MIN = 0.90, 0.95, 0.95

# La voie directe de chaque plateforme : la méthode retenue et ce que la récolte ne doit pas aller lire.
VOIE = {
    "shopify": ("M1", "/products.json", ("/products/",)),
    "woocommerce": ("M1", "/wp-json/wc/store/v1/products", ("/produit/",)),
    "json_ld": ("M4", "/catalogue", ("/p/",)),
    "microdonnees": ("M4", "/catalogue", ("/p/",)),  # le bloc `microdata` : les itemscope lus comme des objets
}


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
    fichiers = sorted(sortie.glob("passe-*/produits.jsonl"))
    assert fichiers, list(sortie.rglob("*"))
    return [json.loads(ligne) for ligne in fichiers[-1].read_text(encoding="utf-8").splitlines() if ligne.strip()]


def jouer(nom, tmp_path):
    with ServeurMarchand(SITES[nom]) as serveur:
        site = serveur.site
        code = cli.main([site.demande, f"{serveur.racine}{site.depart}", "--sortie", str(tmp_path)])
        return {
            "site": site,
            "code": code,
            "lignes": lignes_de(tmp_path),
            "essai": json.loads((tmp_path / "essai.json").read_text(encoding="utf-8")),
            "requetes": list(site.requetes),
            "mesure": None,
        }


@pytest.fixture(scope="module")
def resultats(tmp_path_factory):
    out = {}
    for nom in SITES:
        r = jouer(nom, tmp_path_factory.mktemp(nom))
        r["mesure"] = mesurer(r["lignes"], r["site"].verite(), r["site"].champs)
        out[nom] = r
    return out


def test_chaque_faux_site_donne_la_qualite_attendue_depuis_la_demande_seule(resultats, capsys):
    with capsys.disabled():
        print("\nBANC DES PLATEFORMES MARCHANDES (faux sites locaux)")
        print(f"  {'site':14s} {'méthode':8s} {'lignes':>6s} {'complétude':>11s} {'exactitude':>11s} {'rappel':>7s}")
        for nom, r in resultats.items():
            m = r["mesure"]
            print(
                f"  {nom:14s} {r['essai']['methode']:8s} {len(r['lignes']):6d} {m['completude']:11.1%} "
                f"{m['exactitude']:11.1%} {m['rappel']:7.1%}"
            )
    for nom, r in resultats.items():
        m = r["mesure"]
        assert r["code"] == 0, (nom, r["code"])
        assert m["completude"] >= COMPLETUDE_MIN, (nom, m)
        assert m["exactitude"] >= EXACTITUDE_MIN, (nom, m)
        assert m["rappel"] >= RAPPEL_MIN, (nom, m)


def test_la_voie_directe_est_celle_de_la_plateforme(resultats):
    for nom, (methode, source, interdits) in VOIE.items():
        r = resultats[nom]
        assert r["essai"]["methode"] == methode, (nom, r["essai"]["methode"])
        assert any(q.startswith(source) for q in r["requetes"]), (nom, r["requetes"])
        lues = [q for q in r["requetes"] if q.startswith(interdits)]
        assert not lues, (nom, "pages de fiches lues alors que la voie directe suffit", lues)


def test_un_prix_est_un_nombre_et_sa_devise_est_dite(resultats):
    for nom, r in resultats.items():
        for ligne in r["lignes"]:
            assert isinstance(ligne["prix"], int | float), (nom, ligne)
            assert ligne["devise"] == "EUR", (nom, ligne)
