"""Gardes : un refus explicite d'accès (401, 451, bannissement) arrête l'hôte, hors de la mémoire et des modèles."""

from __future__ import annotations

import json
import random

from test_escalade import BLOCAGE_CLOUDFLARE, BONNE, COQUILLE, TEXTE, Cran, auto, parcours, recette

from wisp.gardes import refus_explicite
from wisp.gestionnaire import Politique, Renouveleur
from wisp.parcours import Options, Parcours

ADRESSE = "http://exemple.test/a"


def test_refus_explicite_reconnait_les_trois_codes():
    assert refus_explicite(401, {}, "") == "auth_requise"
    assert refus_explicite(451, {}, "") == "raison_legale"
    assert refus_explicite(403, {}, json.dumps({"bloque_par": "bannissement"})) == "bannissement"
    assert refus_explicite(403, {}, json.dumps({"bloque_par": "turnstile"})) is None
    # Un VISITEUR banni (en-tête de page) reste traité comme avant : identité bannie, remplaçable.
    assert refus_explicite(403, {"X-Wisp-Refus": "bannissement"}, "<html>refus</html>") is None
    assert refus_explicite(403, {}, "<html>interdit</html>") is None
    assert refus_explicite(407, {}, "") is None
    assert refus_explicite(200, {"X-Wisp-Refus": "bannissement"}, "") is None
    assert refus_explicite(None, {}, "") is None


def test_401_arrete_l_hote_sans_monter(tmp_path):
    rapide, nav = Cran("rapide", [(401, "<html>connexion requise</html>")]), Cran("navigateur", [(200, BONNE)])
    bilan = parcours(tmp_path, auto(rapide, nav)).lancer()
    assert bilan.code == 3 and bilan.arret["signe"] == "refus_explicite" and bilan.arret["statut"] == 401
    assert nav.lectures == [] and bilan.resume["escalade"]["montees"] == []
    ecrit = json.loads((bilan.dossier_passe / "resume.json").read_text(encoding="utf-8"))
    assert ecrit["arret"]["signe"] == "refus_explicite" and "auth_requise" in ecrit["arret"]["detail"]


def test_451_arrete_l_hote(tmp_path):
    rapide = Cran("rapide", [(451, "<html>indisponible pour raisons légales</html>")])
    bilan = parcours(tmp_path, auto(rapide, Cran("navigateur", [(200, BONNE)]))).lancer()
    assert bilan.code == 3 and bilan.arret["signe"] == "refus_explicite" and "raison_legale" in bilan.arret["detail"]


def test_refus_marque_bannissement_arrete(tmp_path):
    rapide = Cran("rapide", [(403, json.dumps({"bloque_par": "bannissement"}))])
    nav = Cran("navigateur", [(200, BONNE)])
    bilan = parcours(tmp_path, auto(rapide, nav)).lancer()
    assert bilan.code == 3 and bilan.arret["signe"] == "refus_explicite" and nav.lectures == []
    assert "bannissement" in bilan.arret["detail"]


def test_403_signe_reste_une_montee(tmp_path):
    """Un 403 qui porte un signe de protection (plafond 6) monte ; un 403 muet ne monte plus (test_escalade)."""
    rapide, nav = Cran("rapide", [(403, BLOCAGE_CLOUDFLARE)]), Cran("navigateur", [(200, BONNE)])
    bilan = parcours(tmp_path, auto(rapide, nav)).lancer()
    assert bilan.code == 0 and bilan.resume["escalade"]["montees"][0]["de"] == "rapide"
    assert nav.lectures == [ADRESSE]


def test_403_muet_ne_monte_plus_et_arret_propre(tmp_path):
    rapide, nav = Cran("rapide", [(403, "<html>refus</html>")]), Cran("navigateur", [(200, BONNE)])
    bilan = parcours(tmp_path, auto(rapide, nav)).lancer()
    assert bilan.code == 3 and nav.lectures == [] and bilan.resume["escalade"]["montees"] == []
    assert bilan.arret["signe"] == "statut" and bilan.arret["statut"] == 403


def test_refus_explicite_l_emporte_sur_les_regles_de_memoire(tmp_path):
    def recolter(dossier, rapide, nav, cerveau):
        return Parcours(
            recette(), TEXTE, "essai.yaml", auto(rapide, nav, Cran("navigateur-identite", [(200, BONNE)])),
            tmp_path / dossier, Options(cerveau=cerveau), ecran=lambda _m: None,
            dormir=lambda _s: None, alea=random.Random(1),
        ).lancer()  # fmt: skip

    recolter("a", Cran("rapide", [(200, COQUILLE)]), Cran("navigateur", [(200, BONNE)]), None)  # la mémoire apprend
    rapide, nav = Cran("rapide", [(200, BONNE)]), Cran("navigateur", [(401, "<html>connexion</html>")])
    bilan = recolter("b", rapide, nav, True)  # les règles proposent `navigateur` ; il répond 401
    assert bilan.resume["escalade"]["departs_conseilles"][0]["vers"] == "navigateur"
    assert bilan.code == 3 and bilan.arret["signe"] == "refus_explicite"
    assert bilan.resume["escalade"]["niveau_atteint"] == "navigateur"  # aucune montée vers l'identité


class Modele:
    """Le parcours vu par le renouveleur : la passe a reçu (ou non) un refus explicite."""

    def __init__(self, refus):
        self.refus, self.refusees, self.notees = refus, [], []

    def passe_finie(self):
        return False

    def refus_explicite(self):
        return self.refus

    def nb_renouvellements(self):
        return 0

    def noms_identites(self):
        return ["a"]

    def noter_renouvellement(self, *args):
        self.notees.append(args)

    def noter_renouvellement_refuse(self, ancienne, fin, motif):
        self.refusees.append((ancienne, fin, motif))


def test_aucune_nouvelle_identite_apres_refus_explicite(tmp_path):
    p = parcours(tmp_path, auto(Cran("rapide", [(401, "<html></html>")]), Cran("navigateur", [(200, BONNE)])))
    assert p.lancer().code == 3
    vu = p.refus_explicite()  # le parcours relit le refus dans l'état de la passe
    assert vu is not None and vu["signe"] == "refus_explicite" and vu["statut"] == 401
    modele = Modele(vu)
    renouveleur = Renouveleur(Politique(max=3), recette(), modele, lambda identite: lambda: "fini")
    assert renouveleur.creer("a", "bannie") is None
    assert modele.notees == [] and "refus explicite" in modele.refusees[0][2]
    assert "refus explicite" in (renouveleur.dernier_motif or "")


def test_un_blocage_cloudflare_n_est_pas_un_refus_explicite():
    """Une page `403` « Attention Required! | Cloudflare » est un blocage, pas un refus explicite : aucun code."""
    html = (
        "<!DOCTYPE html><html><head><title>Attention Required! | Cloudflare</title></head><body>"
        '<span class="cf-error-code">1020</span><h2>Access denied</h2></body></html>'
    )
    assert refus_explicite(403, {"server": "cloudflare"}, html) is None
    assert refus_explicite(429, {"server": "cloudflare"}, html) is None
