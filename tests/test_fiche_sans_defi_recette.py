"""Essais réels du 07/12, tour 6 : une fiche que Chrome lit derrière le défi d'une liste se déclare dans la recette
(`sans_passer_les_defis`) ; la récolte dit alors à Chrome de ne rien passer pour ce type de page, et la liste reste lue
comme avant. Faux moteur, horloge simulée."""

from __future__ import annotations

import random

import pytest

from wisp.parcours import Options, Parcours, Reponse
from wisp.recettes import RecetteInvalide, lire_texte

TEXTE = """
recette: 1
nom: essai
autorisation: accord écrit de Exemple SA le 01/01/2026
hotes: [exemple.test]
depart: [{url: 'http://exemple.test/liste', type: liste}]
pages:
  liste:
    url: '^/liste$'
    suivre: [{liens: 'a.f', vers: fiche}]
  fiche:
    url: '^/f/'
    sans_passer_les_defis: true
"""


class MoteurFactice:
    nom = "factice"

    def __init__(self) -> None:
        self.reglages: list[tuple[str, bool]] = []
        self.lues: list[str] = []

    def ouvrir(self) -> None:
        pass

    def fermer(self) -> None:
        pass

    def relire(self):
        return None

    def description(self) -> dict:
        return {"nom": self.nom}

    def regler_sans_defi(self, sans: bool) -> None:
        self.reglages.append(("sans_defi", sans))

    def lire(self, adresse: str) -> Reponse:
        self.reglages.append(("lire", self.reglages[-1][1] if self.reglages else False))
        self.lues.append(adresse)
        if adresse.endswith("/robots.txt"):
            return Reponse(404, adresse, "", 0.01)
        if adresse.endswith("/liste"):
            return Reponse(
                200,
                adresse,
                '<html><body><a class="f" href="/f/1">a</a><a class="f" href="/f/2">b</a></body></html>',
                0.01,
            )
        return Reponse(200, adresse, "<html><body><p>fiche</p></body></html>", 0.01)


def lancer(tmp_path, texte: str = TEXTE):
    moteur = MoteurFactice()
    parcours = Parcours(
        lire_texte(texte), texte, "essai.yaml", moteur, tmp_path / "recolte", Options(),
        ecran=lambda _m: None, dormir=lambda _s: None, alea=random.Random(7),
    )  # fmt: skip
    parcours.lancer()
    return moteur


def test_le_type_fiche_est_lu_sans_passer_de_defi_et_la_liste_comme_avant(tmp_path):
    moteur = lancer(tmp_path)
    lectures = [
        (adresse, sans)
        for (nom, sans), adresse in zip([r for r in moteur.reglages if r[0] == "lire"], moteur.lues, strict=True)
    ]
    par_adresse = {adresse.rsplit("/", 1)[-1]: sans for adresse, sans in lectures if "robots" not in adresse}
    assert par_adresse["liste"] is False
    assert par_adresse["1"] is True and par_adresse["2"] is True


def test_la_cle_n_existe_pas_pour_un_type_qui_ne_la_dit_pas(tmp_path):
    texte = TEXTE.replace("    sans_passer_les_defis: true\n", "")
    moteur = lancer(tmp_path, texte)
    assert all(sans is False for nom, sans in moteur.reglages if nom == "lire")


def test_une_valeur_qui_n_est_pas_un_booleen_est_refusee():
    with pytest.raises(RecetteInvalide):
        lire_texte(TEXTE.replace("sans_passer_les_defis: true", "sans_passer_les_defis: parfois"))
