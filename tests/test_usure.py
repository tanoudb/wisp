"""Score d'usure d'une identité et retrait avant bannissement (`usure.py`, `identite.py`, `gestionnaire.py`).

Aucun navigateur, aucun réseau : les compteurs sont écrits par les vraies méthodes de l'identité, la vie d'une identité
est menée avec une visite factice."""

from __future__ import annotations

import json
import random
import time
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from wisp import identite as ident
from wisp import usure
from wisp.gestionnaire import PartageRefuse, Rythme, controler_identites, preparer_identite, vie_d_une_identite
from wisp.parcours import Options, Parcours, Reponse
from wisp.recettes import lire_texte
from wisp.sentinelle import RefusRessource

RECETTE_LOCALE = """
recette: 1
nom: essai-usure
hotes: [127.0.0.1]
depart:
  - url: http://127.0.0.1:8776/lab/vitrine/annonces
    type: liste
pages:
  liste:
    url: '^/lab/vitrine/annonces$'
"""


@pytest.fixture
def racine(tmp_path, monkeypatch):
    dossier = tmp_path / "identites"
    monkeypatch.setenv("WISP_IDENTITES", str(dossier))
    return dossier


def lire(racine, nom):
    return json.loads((racine / nom / "identite.json").read_text(encoding="utf-8"))


# ── Le score ────────────────────────────────────────────────────────────────────────────────────


def test_score_somme_ponderee_des_compteurs_et_de_l_age():
    maintenant = datetime(2026, 12, 2, tzinfo=UTC)
    donnees = {
        "creee_le": (maintenant - timedelta(days=10)).isoformat(),
        "usure": {"defis": 2, "alertes": 1, "refus_ressources": 3, "pages": 50},
    }
    # 2×10 + 1×25 + 3×5 + 50×0,1 + 10 jours × 0,5
    assert usure.score(donnees, maintenant) == 20 + 25 + 15 + 5 + 5
    assert usure.detail(donnees, maintenant) == {
        "defis": 2,
        "alertes": 1,
        "refus_ressources": 3,
        "pages": 50,
        "age_jours": 10,
        "score": 70.0,
    }


def test_identite_neuve_ou_etat_illisible_vaut_zero():
    maintenant = datetime(2026, 12, 2, tzinfo=UTC)
    assert usure.score({}, maintenant) == 0
    assert usure.score({"usure": "n'importe quoi", "creee_le": "pas une date"}, maintenant) == 0
    # une valeur négative, booléenne ou textuelle ne compte pas
    assert usure.compteurs({"usure": {"defis": -4, "alertes": True, "pages": "12", "refus_ressources": 2}}) == {
        "defis": 0,
        "alertes": 0,
        "refus_ressources": 0 + 2,
        "pages": 0,
    }


def test_le_seuil_est_atteint_pas_seulement_depasse():
    maintenant = datetime(2026, 12, 2, tzinfo=UTC)
    donnees = {"usure": {"defis": 4}}  # 40
    assert usure.depasse(donnees, 40, maintenant)
    assert not usure.depasse(donnees, 40.5, maintenant)
    assert not usure.depasse(donnees, None, maintenant)


def test_un_defi_pese_moins_qu_une_alerte_et_plus_qu_une_page():
    assert usure.POIDS["pages"] < usure.POIDS["refus_ressources"] < usure.POIDS["defis"] < usure.POIDS["alertes"]


# ── Les compteurs, écrits par l'identité ─────────────────────────────────────────────────────────


def test_les_compteurs_s_ecrivent_dans_identite_json(racine):
    ouverte = ident.ouvrir("ident-a")
    ouverte.debut_visite()
    ouverte.compter("defis")
    ouverte.compter("refus_ressources", 2)
    ouverte.marquer("alerte", "défi", datetime.now(UTC))
    ouverte.fin_visite(pages=7)
    resume = ouverte.usure()
    ouverte.liberer()
    assert lire(racine, "ident-a")["usure"] == {"defis": 1, "refus_ressources": 2, "alertes": 1, "pages": 7}
    assert resume["score"] == 10 + 10 + 25 + 0.7


def test_un_bannissement_compte_comme_une_alerte(racine):
    ouverte = ident.ouvrir("ident-a")
    ouverte.marquer("banni", "statut 403")
    ouverte.liberer()
    assert lire(racine, "ident-a")["usure"]["alertes"] == 1


def test_les_visites_s_additionnent(racine):
    for pages in (3, 4):
        ouverte = ident.ouvrir("ident-a")
        ouverte.debut_visite()
        ouverte.fin_visite(pages=pages)
        ouverte.liberer()
    assert lire(racine, "ident-a")["usure"]["pages"] == 7


def test_compteur_inconnu_refuse(racine):
    ouverte = ident.ouvrir("ident-a")
    try:
        with pytest.raises(ValueError, match="compteur d'usure inconnu"):
            ouverte.compter("moral")
    finally:
        ouverte.liberer()


def test_la_sortie_d_alerte_garde_les_compteurs(racine):
    ouverte = ident.ouvrir("ident-a")
    ouverte.debut_visite()
    ouverte.marquer("alerte", "429")
    ouverte.fin_visite(pages=1, statut="alerte")
    ouverte.liberer()
    ouverte = ident.ouvrir("ident-a", maintenant=True)
    ouverte.debut_visite()
    ouverte.fin_visite(pages=4)  # visite ok : l'alerte est derrière, l'usure reste
    ouverte.liberer()
    donnees = lire(racine, "ident-a")
    assert donnees["etat"] == "ok" and "alerte_le" not in donnees
    assert donnees["usure"] == {"alertes": 1, "pages": 5}


# ── Le retrait ──────────────────────────────────────────────────────────────────────────────────


def test_une_identite_retiree_ne_sert_plus_jamais_et_n_est_pas_effacee(racine):
    ouverte = ident.ouvrir("ident-a")
    ouverte.liberer()
    assert ident.retirer("ident-a", "usure : essai")
    donnees = lire(racine, "ident-a")
    assert donnees["etat"] == "retiree" and donnees["raison"] == "usure : essai" and "retiree_le" in donnees
    assert (racine / "ident-a" / "chrome").is_dir() and (racine / "ident-a" / "identite.json").is_file()
    with pytest.raises(ident.IdentiteRefusee, match="retirée"):
        ident.ouvrir("ident-a")
    with pytest.raises(ident.IdentiteRefusee, match="retirée"):
        ident.ouvrir("ident-a", maintenant=True)  # `maintenant` ne lève que l'attente d'une alerte
    with pytest.raises(PartageRefuse, match="retirée"):
        preparer_identite("ident-a")


def test_une_identite_bannie_n_est_pas_retiree(racine):
    ouverte = ident.ouvrir("ident-a")
    ouverte.marquer("banni", "statut 403")
    ouverte.liberer()
    assert ident.retirer("ident-a", "usure") is False
    assert lire(racine, "ident-a")["etat"] == "banni"


def test_retirer_une_identite_tenue_par_un_autre_ne_change_rien(racine):
    ouverte = ident.ouvrir("ident-a")
    try:
        assert ident.retirer("ident-a", "usure") is False
        assert lire(racine, "ident-a")["etat"] == "ok"
    finally:
        ouverte.liberer()


def test_une_retiree_est_ecartee_a_la_reprise_et_refusee_au_lancement(racine):
    recette = lire_texte(RECETTE_LOCALE)
    controler_identites(["ident-a", "ident-b"], recette)
    ident.retirer("ident-b", "usure")
    with pytest.raises(PartageRefuse, match="retirée"):
        controler_identites(["ident-a", "ident-b"], recette)
    gardees, ecartees = controler_identites(["ident-a", "ident-b"], recette, ecarter_bannies=True)
    assert [i.nom for i in gardees] == ["ident-a"] and ecartees == ["ident-b"]


# ── La vie d'une identité retire avant le bannissement ───────────────────────────────────────────


def visite_factice(nom, journal):
    """Une visite qui lit `pages` pages : ce que le parcours note dans l'identité (`fin_visite`)."""

    def visiter(pages: int, _alea: random.Random):
        journal.append(pages)
        ouverte = ident.ouvrir(nom)
        ouverte.debut_visite()
        ouverte.fin_visite(pages=pages)
        ouverte.liberer()
        return SimpleNamespace(statut="finie", resume={"lancement": {"pages": pages, "relectures": 0}})

    return visiter


RYTHME_VITE = Rythme(pages=5, ecart_min=0.001, plage=(0, 24))


def test_une_identite_usee_est_retiree_entre_deux_visites(racine):
    ident.ouvrir("ident-a").liberer()
    journal: list[int] = []
    ecran: list[str] = []
    fin = vie_d_une_identite(
        "ident-a", 1, visite_factice("ident-a", journal), RYTHME_VITE, seuil_usure=1.0, ecran=ecran.append,
        dormir=time.sleep, attente_file_s=0.01,
    )  # fmt: skip
    # 5 pages = 0,5 point par visite : la troisième visite porte le score à 1,5 ; la quatrième n'a jamais lieu
    assert fin == "retiree"
    assert journal == [5, 5]
    donnees = lire(racine, "ident-a")
    assert donnees["etat"] == "retiree" and donnees["raison"].startswith("usure : score ")
    assert any("retirée" in message for message in ecran)


def test_sans_seuil_l_identite_n_est_jamais_retiree(racine):
    ident.ouvrir("ident-a").liberer()
    journal: list[int] = []
    arretee = {"oui": False}

    def visiter(pages, alea):
        resultat = visite_factice("ident-a", journal)(pages, alea)
        arretee["oui"] = len(journal) >= 4
        return resultat

    fin = vie_d_une_identite(
        "ident-a", 1, visiter, RYTHME_VITE, seuil_usure=None, arret=lambda: arretee["oui"], attente_file_s=0.01,
    )  # fmt: skip
    assert fin == "interrompue" and len(journal) == 4
    assert lire(racine, "ident-a")["etat"] == "ok"


def test_une_identite_deja_retiree_ne_visite_pas(racine):
    ident.ouvrir("ident-a").liberer()
    ident.retirer("ident-a", "usure")
    journal: list[int] = []
    fin = vie_d_une_identite("ident-a", 1, visite_factice("ident-a", journal), RYTHME_VITE)
    assert fin == "retiree" and journal == []


def test_une_identite_bannie_ne_visite_pas_meme_usee(racine):
    ouverte = ident.ouvrir("ident-a")
    ouverte.marquer("banni", "statut 403")
    ouverte.liberer()
    journal: list[int] = []
    fin = vie_d_une_identite("ident-a", 1, visite_factice("ident-a", journal), RYTHME_VITE, seuil_usure=0.1)
    assert fin == "bannie" and journal == []
    assert lire(racine, "ident-a")["etat"] == "banni"  # jamais « retirée » par-dessus un bannissement


# ── Le parcours compte la nature des incidents ───────────────────────────────────────────────────

TEXTE = """
recette: 1
nom: essai
hotes: [exemple.test]
depart: [{url: 'http://exemple.test/a', type: p}]
pages: {p: {url: '^/a$'}}
"""


class MoteurAvecIdentite:
    nom = "factice"

    def __init__(self, identite, refus):
        self.identite = identite
        self._refus = refus

    def ouvrir(self):
        pass

    def fermer(self):
        pass

    def relire(self):
        return None

    def description(self):
        return {"nom": self.nom}

    def refus_ressources(self):
        return self._refus

    def lire(self, adresse):
        if adresse.endswith("/robots.txt"):
            return Reponse(404, adresse, "", 1.0)
        return Reponse(200, adresse, "<html><body><p>ok</p></body></html>", 1.0)


def passe(tmp_path, identite, refus):
    parcours = Parcours(
        lire_texte(TEXTE), TEXTE, "essai.yaml", MoteurAvecIdentite(identite, refus), tmp_path / "recolte",
        Options(ignorer_robots=True), ecran=lambda _m: None, dormir=lambda _s: None, alea=random.Random(1),
    )  # fmt: skip
    return parcours.lancer()


def test_un_refus_de_ressource_est_compte_a_part(racine, tmp_path):
    ouverte = ident.ouvrir("ident-a")
    bilan = passe(tmp_path, ouverte, [("http://exemple.test/photo.jpg", 403)])
    ouverte.liberer()
    assert bilan.code == 3
    donnees = lire(racine, "ident-a")
    assert donnees["usure"] == {"refus_ressources": 1, "alertes": 1}


def test_un_defi_de_ressource_est_compte_comme_un_defi(racine, tmp_path):
    ouverte = ident.ouvrir("ident-a")
    refus = [RefusRessource("http://exemple.test/p.js", 403, "turnstile")]
    bilan = passe(tmp_path, ouverte, refus)
    ouverte.liberer()
    assert bilan.code == 3
    assert lire(racine, "ident-a")["usure"] == {"alertes": 1, "defis": 1}
