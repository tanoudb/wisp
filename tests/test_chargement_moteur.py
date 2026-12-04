"""Le moteur navigateur joue le `chargement` de la recette après la navigation (faux pilote, sans Chrome)."""

from __future__ import annotations

from wisp.navigateur import MoteurNavigateur
from wisp.recettes import lire_texte

RECETTE = """recette: 1
nom: x
hotes: [localhost]
moteur: navigateur
depart: [{url: 'http://localhost/liste', type: liste}]
pages:
  liste:
    url: '^/liste'
    requis: '.q'
    chargement: {defiler: true, lots_max: 3}
    enregistrements: [{collection: c, cle: t, similaires: '.q', champs: {t: {css: '.t'}}}]
  fiche:
    url: '^/fiche'
"""


class FauxPilote:
    executes_javascript = True
    name = "faux"
    options: dict = {}
    hotes_autorises = ("*",)

    def __init__(self):
        self.n, self.defilements, self.hotes_navigation = 5, 0, ()

    def configuration(self):
        return {}

    def versions(self):
        return {}

    def open(self): ...
    def close(self): ...
    def start_session(self): ...
    def close_session(self): ...
    def verifier(self, adresse): ...

    def navigate(self, adresse):
        from types import SimpleNamespace

        return SimpleNamespace(status=200, url=adresse, duration_ms=1.0)

    def dom(self):
        return f"<html><body>{'<div class=q><span class=t>x</span></div>' * self.n}</body></html>"

    def compter(self, selecteur):
        return self.n

    def defiler_vers_le_bas(self):
        self.defilements += 1
        self.n += 5

    def cliquer(self, selecteur):
        return False

    def attendre(self, secondes): ...


def moteur(pilote):
    recette = lire_texte(RECETTE)
    return MoteurNavigateur(pilote, ("localhost",), empecher_veille=False, recette=recette), recette


def test_la_page_est_lue_apres_le_chargement():
    pilote = FauxPilote()
    m, _ = moteur(pilote)
    reponse = m.lire("http://localhost/liste")
    assert reponse.html.count("class=q") == 20 and pilote.defilements == 3  # 5 + 3 lots de 5, bornés par lots_max
    assert m.description()["chargements"][0]["elements"] == 20


def test_un_autre_type_de_page_n_est_pas_charge():
    pilote = FauxPilote()
    m, _ = moteur(pilote)
    m.lire("http://localhost/fiche/1")
    assert pilote.defilements == 0
    assert m.description()["chargements"] == []
