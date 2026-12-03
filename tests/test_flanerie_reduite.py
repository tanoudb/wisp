"""Défaut 11 de l'étude réelle : la flânerie humaine (environ 6 à 7 s par page) était imposée même sur un site sans
protection. Par défaut rien ne change ; la clé de recette `flanerie: reduite`, écrite par le client, la réduit. Jamais
automatique. Faux moteur, horloge simulée : aucun vrai sommeil."""

from __future__ import annotations

import random

import pytest

from wisp.lecture import LECTURE_REDUITE, LectureHumaine
from wisp.parcours import Options, Parcours, Reponse
from wisp.recettes import RecetteInvalide, lire_texte

TEXTE = """
recette: 1
nom: essai
autorisation: accord écrit de Exemple SA le 01/01/2026
hotes: [exemple.test]
depart: [{url: 'http://exemple.test/a/1', type: p}, {url: 'http://exemple.test/a/2', type: p},
         {url: 'http://exemple.test/a/3', type: p}, {url: 'http://exemple.test/a/4', type: p}]
pages: {p: {url: '^/a/'}}
"""


class MoteurFactice:
    nom = "factice"

    def __init__(self) -> None:
        self.legeres: list[bool] = []

    def ouvrir(self) -> None:
        pass

    def fermer(self) -> None:
        pass

    def relire(self):
        return None

    def description(self) -> dict:
        return {"nom": self.nom}

    def regler_lecture(self, legere: bool) -> None:
        self.legeres.append(legere)

    def lire(self, adresse: str) -> Reponse:
        statut = 404 if adresse.endswith("/robots.txt") else 200
        return Reponse(statut, adresse, "<html><body><p>ok</p></body></html>", 0.01)


def lancer(tmp_path, extra: str = "", lecture: LectureHumaine | None = None):
    texte = TEXTE + extra
    moteur = MoteurFactice()
    parcours = Parcours(
        lire_texte(texte),
        texte,
        "essai.yaml",
        moteur,
        tmp_path / "recolte",
        Options(ignorer_robots=True, lecture=lecture or LectureHumaine(p_retour=0.0, p_revoir=0.0)),
        ecran=lambda _message: None,
        dormir=lambda _s: None,
        alea=random.Random(7),
    )
    parcours.lancer()
    return parcours, moteur


def test_par_defaut_la_flanerie_humaine_est_gardee(tmp_path):
    parcours, moteur = lancer(tmp_path)
    assert parcours.recette.flanerie == "humaine"
    assert parcours._plan.lecture == LectureHumaine(p_retour=0.0, p_revoir=0.0)
    assert any(not legere for legere in moteur.legeres) or parcours._pause_totale > 1.5 * len(moteur.legeres)


def test_flanerie_reduite_raccourcit_les_pages_et_garde_l_interaction_legere(tmp_path):
    long, _ = lancer(tmp_path / "a")
    court, moteur = lancer(tmp_path / "b", "flanerie: reduite\n")
    assert court._plan.lecture.duree_s == LECTURE_REDUITE.duree_s
    assert court._pause_totale < long._pause_totale / 3
    assert moteur.legeres and all(moteur.legeres)  # toujours l'interaction légère


def test_flanerie_reduite_ne_s_applique_pas_sans_lecture_humaine_demandee(tmp_path):
    texte = TEXTE + "flanerie: reduite\n"
    parcours = Parcours(
        lire_texte(texte), texte, "essai.yaml", MoteurFactice(), tmp_path / "r", Options(ignorer_robots=True),
        ecran=lambda _m: None, dormir=lambda _s: None,
    )  # fmt: skip
    assert parcours._plan is None


def test_valeur_inconnue_refusee():
    with pytest.raises(RecetteInvalide):
        lire_texte(TEXTE + "flanerie: aucune\n")
