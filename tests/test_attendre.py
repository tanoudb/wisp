"""Le `attendre` d'un type de page : le sélecteur est attendu dans la page rendue avant de la lire (faux pilote)."""

from __future__ import annotations

from types import SimpleNamespace

from wisp.navigateur import ATTENTE_ELEMENT_S, MoteurNavigateur
from wisp.recettes import lire_texte

RECETTE = """recette: 1
nom: x
hotes: [localhost]
moteur: navigateur
depart: [{url: 'http://localhost/liste', type: liste}]
pages:
  liste:
    url: '^/liste'
    requis: '#liste'
    attendre: '#liste .el'
    enregistrements: [{collection: c, cle: t, similaires: '.el', champs: {t: {css: '.text'}}}]
  fiche:
    url: '^/fiche'
"""


class FauxPilote:
    executes_javascript = True
    name = "faux"
    options: dict = {}
    hotes_autorises = ("*",)

    def __init__(self, *, n: int = 0, arrive: bool = True, statut: int = 200):
        self.n, self.arrive, self.statut = n, arrive, statut
        self.demandes: list[tuple[str, int]] = []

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
        return SimpleNamespace(status=self.statut, url=adresse, duration_ms=1.0)

    def dom(self):
        return f"<html><body>{'<div class=el><span class=text>x</span></div>' * self.n}</body></html>"

    def compter(self, selecteur):
        return self.n

    def defiler_vers_le_bas(self): ...

    def cliquer(self, selecteur):
        return False

    def attendre(self, secondes): ...

    def wait_for_element(self, selecteur, timeout_ms=5000):
        self.demandes.append((selecteur, timeout_ms))
        if not self.arrive:
            return None
        self.n = 1
        return "Élément 1"


def moteur(pilote):
    recette = lire_texte(RECETTE)
    return MoteurNavigateur(pilote, ("localhost",), empecher_veille=False, recette=recette)


def test_le_selecteur_absent_est_attendu_avant_de_lire():
    pilote = FauxPilote()
    m = moteur(pilote)
    reponse = m.lire("http://localhost/liste")
    assert reponse.html.count("class=el") == 1
    assert pilote.demandes == [("#liste .el", int(ATTENTE_ELEMENT_S * 1000))]
    attendue = m.description()["attentes"][0]
    assert attendue["adresse"] == "http://localhost/liste" and attendue["type"] == "liste"
    assert attendue["selecteur"] == "#liste .el" and attendue["present"] is True
    assert attendue["secondes"] >= 0


def test_un_selecteur_deja_la_n_attend_pas_et_n_ecrit_rien():
    pilote = FauxPilote(n=2)
    m = moteur(pilote)
    reponse = m.lire("http://localhost/liste")
    assert reponse.html.count("class=el") == 2
    assert pilote.demandes == []
    assert m.description()["attentes"] == []


def test_un_selecteur_qui_n_arrive_pas_est_dit_sans_arreter_la_lecture():
    pilote = FauxPilote(arrive=False)
    m = moteur(pilote)
    reponse = m.lire("http://localhost/liste")
    assert "class=el" not in reponse.html  # la page est lue quand même : aucune valeur n'est devinée
    attendue = m.description()["attentes"][0]
    assert attendue["present"] is False and attendue["secondes"] >= 0


def test_attendre_sur_un_autre_type_n_est_pas_joue():
    pilote = FauxPilote()
    m = moteur(pilote)
    m.lire("http://localhost/fiche/1")
    assert pilote.demandes == []
    assert m.description()["attentes"] == []


def test_une_page_refusee_n_attend_pas():
    pilote = FauxPilote(statut=404, arrive=False)
    m = moteur(pilote)
    m.lire("http://localhost/liste")
    assert pilote.demandes == []
    assert m.description()["attentes"] == []
