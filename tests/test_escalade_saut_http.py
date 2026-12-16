"""Saut du cran HTTP intermédiaire sur défi/vide (détection avant l'escalade, idée ghostchrome).

Quand un verdict `defi` (défi interactif) ou `vide` (blocs écrits par JavaScript) est rendu par un cran HTTP,
la montée saute les crans HTTP intermédiaires (`stealthplex`) et va droit au premier navigateur : un client
HTTP ne résout ni un défi ni un JavaScript. Un `bloque` (refus HTTP non signé) monte, lui, cran par cran.

Aucun réseau, aucun navigateur : faux crans.
"""

from __future__ import annotations

from test_escalade import BLOCAGE_CLOUDFLARE

from wisp.escalade import MoteurAuto
from wisp.parcours import Reponse

BONNE = '<html><body><ul><li class="annonce">T2 Lyon</li></ul><p>Une annonce ordinaire.</p></body></html>'
DEFI = (
    "<html><head><title>Just a moment...</title></head><body>"
    '<form id="challenge-form" action="/a?__cf_chl_f_tk=zz"></form></body></html>'
)
COQUILLE = '<html><head><script src="/app.js"></script></head><body><div id="root"></div></body></html>'


class Cran:
    """Un faux moteur : rend ce que `reponses` (une liste, puis la dernière en boucle) lui fait rendre."""

    def __init__(self, nom, reponses):
        self.nom, self.reponses = nom, list(reponses)
        self.lectures: list[str] = []
        self.ouvert = self.ferme = False

    def ouvrir(self):
        self.ouvert = True

    def fermer(self):
        self.ferme = True

    def relire(self):
        return None

    def description(self):
        return {"nom": self.nom}

    def lire(self, adresse):
        self.lectures.append(adresse)
        statut, html, *reste = self.reponses.pop(0) if len(self.reponses) > 1 else self.reponses[0]
        entetes = reste[0] if reste else {}
        return Reponse(statut, adresse, html, 5.0, None, entetes)


def auto(*crans):
    usines = [(c.nom, (lambda c=c: c)) for c in crans]
    return MoteurAuto(usines, attendu_de=lambda a: [".annonce"])


def lire(moteur, *adresses):
    moteur.ouvrir()
    return [moteur.lire(a) for a in adresses]


def test_un_defi_saute_stealthplex_et_va_droit_au_navigateur():
    rapide = Cran("rapide", [(403, DEFI)])
    stealth = Cran("stealthplex", [(403, DEFI)])
    nav = Cran("navigateur", [(200, BONNE)])
    moteur = auto(rapide, stealth, nav)
    [reponse] = lire(moteur, "http://exemple.test/a")
    assert reponse.html == BONNE
    assert not stealth.ouvert and stealth.lectures == []  # jamais essayé
    montees = moteur.bilan_escalade()["montees"]
    assert [m["vers"] for m in montees] == ["navigateur"]


def test_un_vide_de_blocs_saute_stealthplex_et_va_droit_au_navigateur():
    rapide = Cran("rapide", [(200, COQUILLE)])
    stealth = Cran("stealthplex", [(200, COQUILLE)])
    nav = Cran("navigateur", [(200, BONNE)])
    moteur = auto(rapide, stealth, nav)
    [reponse] = lire(moteur, "http://exemple.test/a")
    assert reponse.html == BONNE
    assert not stealth.ouvert and stealth.lectures == []
    montees = moteur.bilan_escalade()["montees"]
    assert [m["vers"] for m in montees] == ["navigateur"]


def test_un_bloque_monte_encore_cran_par_cran():
    rapide = Cran("rapide", [(403, BLOCAGE_CLOUDFLARE)])
    stealth = Cran("stealthplex", [(200, BONNE)])
    nav = Cran("navigateur", [(200, BONNE)])
    moteur = auto(rapide, stealth, nav)
    [reponse] = lire(moteur, "http://exemple.test/a")
    assert reponse.html == BONNE
    assert stealth.ouvert and stealth.lectures == ["http://exemple.test/a"]
    montees = moteur.bilan_escalade()["montees"]
    assert [m["vers"] for m in montees] == ["stealthplex"]


def test_sans_stealthplex_le_comportement_ne_change_pas():
    # La chaîne d'avant (`rapide` → `navigateur`) : le premier navigateur est aussi le cran d'après.
    rapide = Cran("rapide", [(403, DEFI)])
    nav = Cran("navigateur", [(200, BONNE)])
    moteur = auto(rapide, nav)
    [reponse] = lire(moteur, "http://exemple.test/a")
    assert reponse.html == BONNE
    montees = moteur.bilan_escalade()["montees"]
    assert [m["vers"] for m in montees] == ["navigateur"]
