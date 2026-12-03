"""Défaut 6 de l'étude réelle : le profil relève aussi les API d'un sous-domaine du site (`api.<hôte>`), à condition que
la recette (ou `--hote`) le déclare, jamais en silence ; et il propose l'API la plus pertinente (champs attendus, puis
richesse des éléments), pas la plus volumineuse."""

from __future__ import annotations

import json

import pytest
from site_factice import SiteFactice

from wisp.api_json import Releve, decrire, meme_site
from wisp.moteur import DriverWisp
from wisp.navigateur import MoteurNavigateur
from wisp.parcours import Reponse
from wisp.profil import Profil, profiler, texte
from wisp.rapide import MoteurRapide


@pytest.mark.parametrize(
    ("page", "hote", "attendu"),
    [
        ("site.localhost", "api.site.localhost", True),
        ("www.sec.gov", "efts.sec.gov", True),
        ("ted.europa.eu", "api.ted.europa.eu", True),
        ("openalex.org", "api.openalex.org", True),
        ("site.localhost", "malsite.localhost", False),
        ("site.localhost", "api.autre.localhost", False),
        ("site.localhost", "site.localhost.evil.test", False),
        ("exemple.fr", "fr", False),
        ("127.0.0.1", "api.127.0.0.1", False),
    ],
)
def test_un_sous_domaine_du_meme_site(page, hote, attendu):
    assert meme_site(page, hote) is attendu


# --- classement par pertinence, avec un faux navigateur ------------------------------------------------------------


def _reponse(adresse: str, elements: list[dict]) -> object:
    return decrire(adresse, "GET", 200, "application/json", json.dumps(elements))


CARTES = [{"id": i, "lat": 45.0, "lon": 4.8} for i in range(100)]
ANNONCES = [
    {"id": i, "titre": f"T3 {i}", "prix": 200_000, "surface": 60, "ville": "Lyon", "pieces": 3, "description": "x" * 40}
    for i in range(26)
]


class Faux:
    def __init__(self, releve: Releve):
        self.releve = releve

    def lire(self, adresse: str) -> Reponse:
        return Reponse(200, adresse, "<html><body>ok</body></html>", 10.0, None, {})

    def releve_json(self, hote: str) -> Releve:
        return self.releve

    def cliquer_une_fois(self, selecteur: str) -> None:
        raise AssertionError("aucun clic")


def _profil(site: SiteFactice, releve: Releve, **options) -> Profil:
    moteur = MoteurRapide(("127.0.0.1",), ("127.0.0.1",), verifier_tls=False)
    moteur.ouvrir()
    faux = Faux(releve)
    try:
        return profiler(f"{site.racine}/profil/texte", moteur.lire, faux.lire, observateur=faux, **options)
    finally:
        moteur.fermer()


@pytest.fixture
def site():
    with SiteFactice() as s:
        yield s


def test_l_api_aux_champs_riches_l_emporte_sur_l_api_la_plus_volumineuse(site):
    cartes = _reponse("http://127.0.0.1/api/cartes", CARTES)
    annonces = _reponse("http://127.0.0.1/api/annonces", ANNONCES)
    profil = _profil(site, Releve((cartes, annonces)))
    assert profil.recommandation == "api" and profil.api_adresse == annonces.adresse


def test_les_champs_attendus_decident_d_abord(site):
    cartes = _reponse("http://127.0.0.1/api/cartes", CARTES)
    annonces = _reponse("http://127.0.0.1/api/annonces", ANNONCES)
    assert _profil(site, Releve((cartes, annonces)), champs=("prix", "surface")).api_adresse == annonces.adresse
    assert _profil(site, Releve((annonces, cartes)), champs=("lat", "lon")).api_adresse == cartes.adresse


# --- un vrai Chrome contre le faux site : l'API est sur `api.<hôte>.localhost` ---------------------------------------


def _chrome(hotes_recette: tuple[str, ...]) -> MoteurNavigateur:
    manque = DriverWisp.manque()
    if manque:
        pytest.skip(manque)
    pilote = DriverWisp(("*",), {"headless": True, "interaction_post_page": False, "resoudre_defis": False})
    return MoteurNavigateur(pilote, hotes_recette, empecher_veille=False)


def _profil_reel(site: SiteFactice, chemin: str, hotes_recette: tuple[str, ...]) -> Profil:
    moteur = MoteurRapide(("*",), hotes_recette, verifier_tls=False)
    nav = _chrome(hotes_recette)
    moteur.ouvrir()
    nav.ouvrir()
    try:
        return profiler(f"http://site.localhost:{site.port}{chemin}", moteur.lire, nav.lire, observateur=nav)
    finally:
        nav.fermer()
        moteur.fermer()


@pytest.mark.integration
def test_reel_l_api_d_un_sous_domaine_declare_est_relevee_et_proposee(site):
    profil = _profil_reel(site, "/spa/sous_domaine", ("site.localhost", "*.site.localhost"))
    [r] = profil.api.au_chargement
    assert r.adresse.startswith("http://api.site.localhost:") and r.sous_domaine and r.elements == 26
    assert profil.recommandation == "api" and profil.api_adresse == r.adresse
    assert "sous-domaine" in texte(profil) and "*.site.localhost" in texte(profil)


@pytest.mark.integration
def test_reel_un_sous_domaine_non_declare_est_compte_jamais_propose_en_silence(site):
    profil = _profil_reel(site, "/spa/sous_domaine", ("site.localhost",))
    assert profil.api.au_chargement == () and profil.api.autres_hotes == 1
    assert profil.recommandation != "api"
    assert "api.site.localhost" not in texte(profil)


@pytest.mark.integration
def test_reel_les_annonces_riches_sont_proposees_avant_les_cartes_legeres(site):
    profil = _profil_reel(site, "/spa/cartes_et_annonces", ("site.localhost", "*.site.localhost"))
    assert {r.elements for r in profil.api.au_chargement} == {100, 26}
    assert profil.recommandation == "api" and profil.api_adresse.endswith("/api/annonces")
