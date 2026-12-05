"""Le profil coûte moins : quand la page lue par HTTP ne montre aucun signe de protection, Chrome ne joue aucun geste
d'un visiteur (souris, défilement, pauses : près de 7 s) pour la seule lecture du profil. Une page qui se protège, ou
que le profil ne peut pas juger, garde la lecture complète. Faux navigateur qui note les réglages reçus."""

from __future__ import annotations

import pytest
from site_factice import SiteFactice

from wisp.api_json import Releve
from wisp.parcours import Reponse
from wisp.profil import profiler
from wisp.rapide import MoteurRapide


class Faux:
    def __init__(self) -> None:
        self.reglages: list[tuple[str, bool]] = []
        self.lectures = 0

    def regler_sans_geste(self, sans: bool) -> None:
        self.reglages.append(("sans_geste", sans))

    def lire(self, adresse: str) -> Reponse:
        self.lectures += 1
        return Reponse(200, adresse, "<html><body>ok</body></html>", 10.0, None, {})

    def releve_json(self, hote: str) -> Releve:
        return Releve()

    def cliquer_une_fois(self, selecteur: str) -> None:
        pass


@pytest.fixture
def site():
    with SiteFactice() as s:
        yield s


def profil_de(site: SiteFactice, faux: Faux, chemin: str = "/profil/texte"):
    moteur = MoteurRapide(("127.0.0.1",), ("127.0.0.1",), verifier_tls=False)
    moteur.ouvrir()
    try:
        return profiler(f"{site.racine}{chemin}", moteur.lire, faux.lire, observateur=faux)
    finally:
        moteur.fermer()


def test_une_page_sans_protection_est_lue_par_chrome_sans_geste_puis_les_gestes_sont_remis(site):
    faux = Faux()
    profil_de(site, faux)
    assert faux.lectures == 1
    assert faux.reglages == [("sans_geste", True), ("sans_geste", False)]  # réglé avant la lecture, rendu après


def test_une_page_qui_se_protege_garde_la_lecture_complete(site):
    faux = Faux()
    profil_de(site, faux, "/profil/cdn")
    assert faux.lectures == 1 and faux.reglages == []
