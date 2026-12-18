"""Les appels d'API que Chrome observe sont gardés (`--garder-pages`) puis rejoués hors ligne (`--rejouer-pages`).

Sans cela, le rejeu d'un site dont l'adresse de l'API ne vient que du navigateur (une coquille HTML sans carte) ne
retrouvait jamais l'API : « 6 sur 7 rejeux identiques, le septième différent » (essais du 07/12/2026). Les pages de ces
tests sont des extraits réduits et inventés : aucune page de tiers.
"""

from __future__ import annotations

import json
from types import SimpleNamespace

from wisp import pages_gardees
from wisp.moteur import DriverWisp
from wisp.navigateur import DriverRejeu
from wisp.pages_gardees import APPEL, Gardeur, Rejeu

HOTE = "annonces.exemple.test"
API = f"https://{HOTE}/ads.json?filters=%7B%22page%22%3A1%7D&access_token=secret-123"
CORPS = json.dumps(
    {
        "total": 3,
        "realEstateAds": [
            {"id": f"ag-{n}", "title": f"Maison {n}", "price": 100000 + n, "surfaceArea": 50 + n, "city": "Ville"}
            for n in range(3)
        ],
    }
)


def _pilote_avec_un_appel(
    methode: str = "GET",
    corps: str = CORPS,
    post_data: str | None = "{}",
    tampon: bytes | None = None,
) -> DriverWisp:
    """Un pilote sans Chrome qui a reçu un appel JSON pendant le rendu."""
    requete = SimpleNamespace(method=methode, post_data=post_data, post_data_buffer=tampon, headers={})
    reponse = SimpleNamespace(
        url=API, status=200, headers={"content-type": "application/json"}, request=requete, body=lambda: corps.encode()
    )
    pilote = object.__new__(DriverWisp)
    pilote._page = None
    pilote._reponses_donnees = [reponse]
    pilote._donnees_finies = {id(requete)}
    pilote._autres_donnees = 0
    pilote.hotes_navigation = (HOTE,)
    return pilote


def test_un_appel_observe_par_chrome_est_garde_sans_son_secret(tmp_path):
    pages_gardees.activer_garde(tmp_path)
    try:
        _pilote_avec_un_appel().releve_json(HOTE)
    finally:
        pages_gardees.desactiver()
    (ligne,) = [json.loads(x) for x in (tmp_path / "index.jsonl").read_text().splitlines()]
    assert ligne["moteur"] == APPEL and ligne["methode"] == "GET"
    assert "secret-123" not in json.dumps(ligne) and "access_token=***" in ligne["adresse"]
    assert (tmp_path / ligne["fichier"]).read_text() == CORPS


def test_un_appel_post_n_est_pas_garde(tmp_path):
    """Le corps d'un POST peut porter des données de la personne : jamais écrit (l'appel reste décrit en ligne)."""
    pages_gardees.activer_garde(tmp_path)
    try:
        _pilote_avec_un_appel("POST").releve_json(HOTE)
    finally:
        pages_gardees.desactiver()
    assert not (tmp_path / "index.jsonl").exists()


def test_un_post_sans_corps_envoye_est_releve_sans_corps():
    """Le navigateur n'a vu ni texte ni octets envoyés (`post_data` et `post_data_buffer` vides : Viagogo, 18/12) :
    le POST est relevé avec `corps_requete` vide (`""`), à distinguer de `None` (corps illisible ou trop long)."""
    (appel,) = _pilote_avec_un_appel("POST", post_data=None).releve_json(HOTE).reponses
    assert appel.methode == "POST" and appel.corps_requete == ""


def test_un_post_a_corps_binaire_ou_trop_long_n_est_pas_dit_sans_corps():
    """Un corps en octets ou de plus de 20 000 caractères n'est pas rejoué : `corps_requete` reste `None`."""
    (binaire,) = _pilote_avec_un_appel("POST", post_data=None, tampon=b"\x89PNG\r\n").releve_json(HOTE).reponses
    assert binaire.corps_requete is None
    (long,) = _pilote_avec_un_appel("POST", post_data="x" * 20_001).releve_json(HOTE).reponses
    assert long.corps_requete is None


def test_le_rejeu_rend_l_appel_observe_comme_en_ligne(tmp_path):
    Gardeur(tmp_path).noter(API, moteur=APPEL, statut=200, type_contenu="application/json", corps=CORPS)
    pages_gardees.activer_rejeu(tmp_path)
    try:
        pilote = DriverRejeu((HOTE,), {})
        pilote.hotes_navigation = (HOTE,)
        releve = pilote.releve_json(HOTE)
        (api,) = releve.reponses
        assert api.donnees and api.elements == 3 and api.liste == "realEstateAds[*]"
        assert api.adresse.endswith("access_token=***")
        assert pilote.releve_json(HOTE).reponses == ()  # le relevé se vide, comme en ligne
    finally:
        pages_gardees.desactiver()


def test_un_ancien_lot_retrouve_l_appel_dans_les_pages_de_l_etape_essai_m1(tmp_path):
    """Un lot gardé avant ces notes : l'appel est l'adresse que l'essai M1 a lue (le plan ne l'invente pas)."""
    g = Gardeur(tmp_path)
    g.etape = "profil"
    g.noter(f"https://{HOTE}/recherche", moteur="chrome", statut=200, type_contenu="text/html", corps="<p>coquille</p>")
    g.etape = "essai M1"
    g.noter(API, moteur="http", statut=200, type_contenu="application/json", corps=CORPS)
    g.etape = "essai M7"
    g.noter(f"https://{HOTE}/recherche", moteur="chrome", statut=200, type_contenu="text/html", corps="<p>x</p>")
    appels = Rejeu(tmp_path).appels_observes()
    assert [a.adresse.split("?")[0] for a in appels] == [f"https://{HOTE}/ads.json"]
    pages_gardees.activer_rejeu(tmp_path)
    try:
        pilote = DriverRejeu((HOTE,), {})
        pilote.hotes_navigation = (HOTE,)
        assert pilote.releve_json(HOTE).reponses[0].donnees
    finally:
        pages_gardees.desactiver()


def test_l_appel_d_un_autre_site_n_est_pas_decrit_au_rejeu(tmp_path):
    Gardeur(tmp_path).noter(
        "https://autre-site.test/ads.json", moteur=APPEL, statut=200, type_contenu="application/json", corps=CORPS
    )
    pages_gardees.activer_rejeu(tmp_path)
    try:
        pilote = DriverRejeu((HOTE,), {})
        pilote.hotes_navigation = (HOTE,)
        assert pilote.releve_json(HOTE).reponses == ()
    finally:
        pages_gardees.desactiver()
