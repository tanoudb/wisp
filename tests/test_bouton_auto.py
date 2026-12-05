"""Le bouton « voir plus » trouvé seul : quand la page rendue ne montre aucun appel de données au chargement, le profil
cherche le bouton (texte, rôle), le clique UNE fois et regarde ce qui arrive. Sans `--cliquer`. Faux navigateur."""

from __future__ import annotations

import json

import pytest
from site_factice import SiteFactice

from wisp.api_json import Releve, decrire
from wisp.bouton import bouton_de_chargement
from wisp.parcours import Reponse
from wisp.profil import profiler
from wisp.rapide import MoteurRapide

PAGE = "<html><body><div id=liste></div><button id='page-load-more' class='btn'>Load More</button></body></html>"


def appel(adresse: str):
    corps = json.dumps({"results": [{"id": i, "texte": "x" * 30} for i in range(3)], "next": None})
    return decrire(adresse, "POST", 200, "application/json", corps)


class Faux:
    def __init__(self, releves: list[Releve], html: str = PAGE, statut: int = 200) -> None:
        self.releves, self.html, self.statut = list(releves), html, statut
        self.clics: list[str] = []

    def lire(self, adresse: str) -> Reponse:
        return Reponse(self.statut, adresse, self.html, 10.0, None, {})

    def releve_json(self, hote: str) -> Releve:
        return self.releves.pop(0) if self.releves else Releve()

    def cliquer_une_fois(self, selecteur: str) -> None:
        self.clics.append(selecteur)


@pytest.fixture
def site():
    with SiteFactice() as s:
        yield s


def profil_de(site: SiteFactice, faux: Faux, **options):
    moteur = MoteurRapide(("127.0.0.1",), ("127.0.0.1",), verifier_tls=False)
    moteur.ouvrir()
    try:
        return profiler(f"{site.racine}/profil/texte", moteur.lire, faux.lire, observateur=faux, **options)
    finally:
        moteur.fermer()


def test_le_bouton_est_clique_une_fois_quand_rien_ne_vient_au_chargement(site):
    faux = Faux([Releve(), Releve((appel("http://127.0.0.1:9/api"),))])
    profil = profil_de(site, faux)
    assert faux.clics == ["button#page-load-more"]
    assert profil.recommandation == "api" and profil.api_adresse == "http://127.0.0.1:9/api"
    assert profil.api is not None and profil.api.clic == "fait" and profil.api.clic_auto is True
    assert profil.api.selecteur == "button#page-load-more"


def test_pas_de_clic_quand_la_page_donne_deja_ses_donnees_au_chargement(site):
    faux = Faux([Releve((appel("http://127.0.0.1:9/api"),))])
    profil = profil_de(site, faux)
    assert faux.clics == [] and profil.recommandation == "api"


def test_pas_de_clic_sans_bouton_de_chargement(site):
    faux = Faux([Releve()], html="<html><body><button>Supprimer mon compte</button></body></html>")
    profil_de(site, faux)
    assert faux.clics == []


def test_cliquer_demande_par_la_personne_garde_la_priorite(site):
    faux = Faux([Releve(), Releve((appel("http://127.0.0.1:9/api"),))])
    profil = profil_de(site, faux, cliquer="#autre")
    assert faux.clics == ["#autre"] and profil.api is not None and profil.api.clic_auto is False


def test_pas_de_clic_sur_une_page_de_defi(site):
    faux = Faux([Releve()], html="<html><title>Just a moment...</title><body>Checking your browser</body></html>")
    profil_de(site, faux)
    assert faux.clics == []


def test_le_lexique_du_bouton_texte_role_et_langue():
    def selecteur(html: str):
        from parsel import Selector

        trouve = bouton_de_chargement(Selector(text=html).root)
        return trouve[0] if trouve else None

    assert selecteur("<button id=m>Voir plus</button>") == "button#m"
    assert selecteur("<a class='plus' href='#'>Afficher plus de résultats</a>") == "a.plus"
    assert selecteur("<div role=button id=z>Load more</div>") == "div#z"
    assert selecteur("<button id=x>Charger plus</button><button id=y>Load More</button>") == "button#x"
    assert selecteur("<button id=m>Plus d'infos sur le produit</button>") is None
    assert selecteur("<button id=m>Supprimer</button>") is None
