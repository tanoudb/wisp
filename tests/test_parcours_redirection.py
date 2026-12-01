"""Redirection suivie par le moteur lui-même (un navigateur) : une adresse finale hors des hôtes de la recette est une
alerte `hors_site`, même avec un statut 200 ; un faux moteur, sans réseau ni navigateur."""

from __future__ import annotations

import random

import pytest

from wisp.parcours import Options, Parcours, Reponse
from wisp.recettes import lire_texte

TEXTE = """
recette: 1
nom: essai
autorisation: accord écrit de Exemple SA le 01/01/2026
hotes: [exemple.test]
depart: [{url: 'http://exemple.test/a', type: p}]
pages: {p: {url: '^/a$'}}
"""


class MoteurFactice:
    """Rend toujours 200, avec l'adresse finale que le test a réglée (`atterrit`) ; None = ne donne pas d'adresse."""

    nom = "factice"

    def __init__(self, atterrit):
        self.atterrit = atterrit
        self.demandees: list[str] = []

    def ouvrir(self) -> None:
        pass

    def fermer(self) -> None:
        pass

    def relire(self):
        return None

    def description(self) -> dict:
        return {"nom": self.nom}

    def lire(self, adresse: str) -> Reponse:
        self.demandees.append(adresse)
        if adresse.endswith("/robots.txt"):
            return Reponse(404, adresse, "", 1.0)
        finale = self.atterrit(adresse)
        return Reponse(200, "" if finale is None else finale, "<html><body><p>ok</p></body></html>", 1.0)


def lancer(tmp_path, atterrit, motif="^/a"):
    """`motif` : l'adresse de la page (`^/a` admet une requête ; `^/a$` la refuse)."""
    texte = TEXTE.replace("'^/a$'", f"'{motif}'")
    moteur = MoteurFactice(atterrit)
    parcours = Parcours(
        lire_texte(texte),
        texte,
        "essai.yaml",
        moteur,
        tmp_path / "recolte",
        Options(ignorer_robots=True),
        ecran=lambda _message: None,
        dormir=lambda _s: None,
        alea=random.Random(1),
    )
    return parcours.lancer(), moteur


@pytest.mark.parametrize(
    "finale",
    ["http://autre.example/connexion", "ftp://exemple.test/a", "http://exemple.test.autre.example/a"],
)
def test_une_redirection_suivie_vers_un_autre_hote_alerte(tmp_path, finale):
    bilan, _ = lancer(tmp_path, lambda adresse: finale)
    assert bilan.code == 3 and bilan.arret["signe"] == "hors_site"
    assert "redirection vers un autre hôte" in bilan.arret["detail"]


def test_une_adresse_finale_dans_le_meme_hote_passe(tmp_path):
    bilan, _ = lancer(tmp_path, lambda adresse: adresse + "?v=1#haut")
    assert bilan.code == 0 and bilan.arret is None


def test_une_adresse_finale_du_meme_hote_hors_du_motif_arrete_sur_le_motif_et_non_sur_l_hote(tmp_path):
    bilan, _ = lancer(tmp_path, lambda adresse: adresse + "?v=1#haut", motif="^/a$")
    assert bilan.code == 3 and bilan.arret["signe"] == "hors_motif"


def test_sans_adresse_finale_du_moteur_on_garde_l_adresse_demandee(tmp_path):
    bilan, moteur = lancer(tmp_path, lambda adresse: None)
    assert bilan.code == 0 and bilan.arret is None
    assert moteur.demandees == ["http://exemple.test/a"]


def test_un_moteur_qui_rend_l_adresse_demandee_ne_change_rien(tmp_path):
    bilan, _ = lancer(tmp_path, lambda adresse: adresse)
    assert bilan.code == 0 and bilan.statut == "terminee"
