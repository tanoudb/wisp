"""Un site local n'a personne pour le défendre : le moteur n'y joue aucun geste de visiteur.

Mesuré le 16/12/2026 (carte `t_ce2651ab`) : le test des 15 pages / 3 Chrome prenait 68–102 s (14/12) et 75,4 s
(16/12) pour une borne de 60 s, tout le temps en interaction du moteur (3,5–15,6 s par lecture, 26 lectures pour
15 pages). Sur un hôte local (`127.0.0.1`, `localhost`, `*.localhost`, `*.test`), comme `verifier_tls` faux et le
rythme `libre` par défaut, le parcours règle le moteur sans geste (`regler_sans_geste(True)`) : il n'attend que le
calme du réseau (`_attendre_le_calme`). Sur un hôte qui n'est pas local, l'interaction reste entière. Faux moteur,
horloge simulée : aucun vrai sommeil.
"""

from __future__ import annotations

import random

import pytest

from wisp.escalade import MoteurAuto
from wisp.lecture import LectureHumaine
from wisp.parcours import Options, Parcours, Reponse
from wisp.recettes import lire_texte


def texte(hote: str) -> str:
    return f"""
recette: 1
nom: essai
autorisation: accord écrit de Exemple SA le 01/01/2026
hotes: [{hote}]
depart: [{{url: 'http://{hote}/a/1', type: p}}, {{url: 'http://{hote}/a/2', type: p}},
         {{url: 'http://{hote}/a/3', type: p}}, {{url: 'http://{hote}/a/4', type: p}}]
pages: {{p: {{url: '^/a/'}}}}
"""


class MoteurFactice:
    """Un moteur qui note son réglage de gestes (`regler_sans_geste`) ; aucun geste, aucun sommeil."""

    nom = "factice"

    def __init__(self) -> None:
        self.gestes: list[bool] = []

    def ouvrir(self) -> None:
        pass

    def fermer(self) -> None:
        pass

    def relire(self):
        return None

    def description(self) -> dict:
        return {"nom": self.nom}

    def regler_lecture(self, legere: bool) -> None:
        pass

    def regler_sans_geste(self, sans: bool) -> None:
        self.gestes.append(sans)

    def lire(self, adresse: str) -> Reponse:
        statut = 404 if adresse.endswith("/robots.txt") else 200
        return Reponse(statut, adresse, "<html><body><p>ok</p></body></html>", 0.01)


class MoteurSansReglage(MoteurFactice):
    """Un moteur qui ne connaît pas `regler_sans_geste` (comme le client HTTP) : rien ne change pour lui."""

    regler_sans_geste = None  # type: ignore[assignment]


def lancer(tmp_path, hote: str, moteur: MoteurFactice | None = None) -> MoteurFactice:
    contenu = texte(hote)
    moteur = moteur if moteur is not None else MoteurFactice()
    parcours = Parcours(
        lire_texte(contenu),
        contenu,
        "essai.yaml",
        moteur,
        tmp_path / "recolte",
        Options(lecture=LectureHumaine(p_retour=0.0, p_revoir=0.0)),
        ecran=lambda _message: None,
        dormir=lambda _s: None,
        alea=random.Random(7),
    )
    parcours.lancer()
    return moteur


@pytest.mark.parametrize("hote", ["exemple.test", "localhost", "x.localhost", "127.0.0.1"])
def test_un_site_local_lit_sans_geste_de_visiteur(tmp_path, hote: str) -> None:
    """Un hôte local (`*.test`, `localhost`, `*.localhost`, `127.0.0.1`) : le moteur ne joue aucun geste."""
    moteur = lancer(tmp_path, hote)
    assert moteur.gestes and all(moteur.gestes)  # réglé sans geste avant la première page


def test_un_site_qui_n_est_pas_local_garde_l_interaction_entiere(tmp_path) -> None:
    """Un site qui n'est pas local : rien n'est réglé, l'interaction du moteur reste entière."""
    moteur = lancer(tmp_path, "exemple.org")
    assert moteur.gestes == []


def test_un_moteur_sans_reglage_de_geste_ne_change_rien(tmp_path) -> None:
    """Un moteur sans `regler_sans_geste` (le client HTTP) : la récolte se fait comme avant, sans erreur."""
    moteur = lancer(tmp_path, "exemple.test", MoteurSansReglage())
    assert moteur.gestes == []


BONNE = '<html><body><ul><li class="annonce">T2 Lyon</li></ul><p>Une annonce ordinaire.</p></body></html>'
DEFI_CLOUDFLARE = (
    '<html><head><title>Just a moment...</title></head><body><form id="challenge-form" '
    'action="/a?__cf_chl_f_tk=zz"></form></body></html>'
)


def test_le_reglage_de_gestes_suit_les_crans_du_moteur_auto() -> None:
    """Le moteur `auto` transmet le réglage au cran déjà ouvert (rapide) et à celui monté après lui (navigateur)."""

    class Cran:
        """Un faux cran : rend ses réponses dans l'ordre et note son réglage de gestes."""

        def __init__(self, nom: str, reponses: list[tuple[int, str]]) -> None:
            self.nom, self.reponses, self.gestes, self.ouvert = nom, list(reponses), [], False

        def ouvrir(self) -> None:
            self.ouvert = True

        def fermer(self) -> None:
            pass

        def relire(self):
            return None

        def regler_sans_geste(self, sans: bool) -> None:
            self.gestes.append(sans)

        def description(self) -> dict:
            return {"nom": self.nom}

        def lire(self, adresse: str) -> Reponse:
            statut, html = self.reponses[0] if len(self.reponses) == 1 else self.reponses.pop(0)
            return Reponse(statut, adresse, html, 5.0)

    rapide, nav = Cran("rapide", [(403, DEFI_CLOUDFLARE)]), Cran("navigateur", [(200, BONNE)])
    moteur = MoteurAuto(
        [("rapide", lambda: rapide), ("navigateur", lambda: nav)],
        attendu_de=lambda _adresse: [".annonce"],
    )
    moteur.ouvrir()
    moteur.regler_sans_geste(True)
    assert rapide.gestes == [True]  # le cran déjà ouvert l'a reçu
    moteur.lire("http://exemple.test/a")
    assert nav.ouvert and nav.gestes == [True]  # le cran monté après l'a reçu aussi
