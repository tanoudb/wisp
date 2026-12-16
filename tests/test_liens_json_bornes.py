"""Liens d'une réponse JSON hostile : temps linéaire, plafond par page."""

import json
import time

import pytest

from wisp.recettes import LIENS_JSON_MAX, extraire, lire_texte

RECETTE = """
recette: 1
nom: essai
hotes: [localhost]
depart: [{url: 'http://localhost/api?p=1', type: api}]
pages:
  api:
    url: '^/api'
    reponse: json
    suivre:
      - {json: "liens[*]", vers: api}
"""


def lire(adresses):
    corps = json.dumps({"liens": adresses})
    return extraire(lire_texte(RECETTE), corps, "http://localhost/api?p=0", "api")


@pytest.mark.budget
def test_cent_mille_liens_en_moins_d_une_seconde():
    debut = time.perf_counter()
    resultat = lire([f"/api?p={i}" for i in range(100_000)])
    assert time.perf_counter() - debut < 1.0
    assert len(resultat.liens) == LIENS_JSON_MAX


def test_plafond_signale_par_une_alerte():
    resultat = lire([f"/api?p={i}" for i in range(LIENS_JSON_MAX + 5)])
    assert len(resultat.liens) == LIENS_JSON_MAX
    assert any("au-delà" in a for a in resultat.alertes)


def test_doublons_retires():
    resultat = lire(["/api?p=1", "/api?p=1", "/api?p=2"])
    assert [lien.adresse for lien in resultat.liens] == ["http://localhost/api?p=1", "http://localhost/api?p=2"]
