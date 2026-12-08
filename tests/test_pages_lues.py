"""Les pages que le Chrome d'une commande a lues : la mémoire (aucune page rouverte), la pause entre deux fiches
ouvertes, et le moteur prêté à la récolte d'un `--essai` (il ne rouvre rien). Aucun navigateur : lectures factices."""

from __future__ import annotations

import pytest

from wisp import rythme
from wisp.pages_lues import LecteurDeFiches, MoteurDePagesLues, PagesLues
from wisp.parcours import Reponse


def reponse(adresse: str, statut: int = 200, corps: str = "<html>x</html>") -> Reponse:
    return Reponse(statut, adresse, corps, 1.0)


class Lecteur:
    """Une lecture factice qui note chaque adresse demandée."""

    def __init__(self) -> None:
        self.demandees: list[str] = []

    def __call__(self, adresse: str) -> Reponse:
        self.demandees.append(adresse)
        return reponse(adresse)


def test_une_page_lue_avec_succes_n_est_pas_rouverte():
    lecteur, pages = Lecteur(), PagesLues()
    lire = pages.garder(lecteur)
    premiere = lire("http://x.test/a")
    deuxieme = lire("http://x.test/a")
    assert lecteur.demandees == ["http://x.test/a"]
    assert deuxieme is premiere
    assert pages.adresses() == ["http://x.test/a"]


def test_une_reponse_d_erreur_n_est_jamais_gardee():
    pages = PagesLues()
    appels: list[str] = []

    def refus(adresse: str) -> Reponse:
        appels.append(adresse)
        return reponse(adresse, 403)

    lire = pages.garder(refus)
    lire("http://x.test/a")
    lire("http://x.test/a")
    assert len(appels) == 2 and pages.adresses() == []


def test_l_attente_entre_deux_fiches_reste_dans_l_echelle_du_rythme_prudent():
    """Les durées du plan des fiches ont pour bornes les deux premières valeurs du délai prudent (3 à 8 s)."""
    minimum, maximum = rythme.PRUDENT.delai_s[:2]
    dormies: list[float] = []
    lecteur, pages = Lecteur(), PagesLues()
    fiche = LecteurDeFiches(lecteur, pages, avec_pause=True, dormir=dormies.append, graine="x.test")
    for numero in range(4):
        fiche(f"http://x.test/f/{numero}")
    # la première fiche s'ouvre sans attendre ; chacune des trois suivantes est précédée d'une attente
    assert len(dormies) == 3 == len(fiche.pauses) and dormies == fiche.pauses
    assert all(0 <= p <= maximum for p in dormies) and minimum == 3
    assert [a for a in lecteur.demandees if a not in fiche.revues] == [f"http://x.test/f/{n}" for n in range(4)]


def test_la_pause_ne_depend_pas_du_rythme_de_la_commande():
    """Même en rythme rapide : la pause vient du rythme prudent, écrit une fois (pas de valeur recopiée)."""
    from wisp import pages_lues

    assert pages_lues.PAUSE_ENTRE_FICHES_S == tuple(rythme.PRUDENT.delai_s[:2])


def test_une_fiche_deja_lue_ne_prend_ni_pause_ni_requete():
    dormies: list[float] = []
    lecteur, pages = Lecteur(), PagesLues()
    fiche = LecteurDeFiches(lecteur, pages, avec_pause=True, dormir=dormies.append)
    fiche("http://x.test/f/1")
    fiche("http://x.test/f/1")
    assert lecteur.demandees == ["http://x.test/f/1"] and dormies == []


def test_sans_pause_voulue_aucune_attente():
    dormies: list[float] = []
    fiche = LecteurDeFiches(Lecteur(), PagesLues(), avec_pause=False, dormir=dormies.append)
    for numero in range(3):
        fiche(f"http://x.test/f/{numero}")
    assert dormies == [] and fiche.pauses == []


def test_une_fiche_sans_reponse_compte_comme_ouverte_pour_la_pause_suivante():
    """Une fiche demandée au site (même sans réponse) a été une requête : la suivante attend."""
    dormies: list[float] = []
    appels: list[str] = []

    def lire(adresse: str) -> Reponse:
        appels.append(adresse)
        if adresse.endswith("/1"):
            raise OSError("pas de réponse")
        return reponse(adresse)

    fiche = LecteurDeFiches(lire, PagesLues(), avec_pause=True, dormir=dormies.append)
    try:
        fiche("http://x.test/f/1")
    except OSError:
        pass
    fiche("http://x.test/f/2")
    assert len(dormies) == 1 and dormies == fiche.pauses  # la fiche sans réponse a compté : la suivante a attendu


def test_le_moteur_prete_rend_les_pages_lues_et_ne_rouvre_rien():
    pages = PagesLues()
    pages.noter("http://x.test/liste", reponse("http://x.test/liste", corps="<html>liste</html>"))
    moteur = MoteurDePagesLues(pages)
    moteur.ouvrir()
    lue = moteur.lire("http://x.test/liste")
    assert lue.statut == 200 and "liste" in lue.html
    absente = moteur.lire("http://x.test/jamais-lue")
    assert absente.statut is None and absente.html == ""  # aucune réponse : jamais un faux contenu
    assert moteur.en_memoire("http://x.test/liste") and not moteur.en_memoire("http://x.test/jamais-lue")
    assert moteur.relire() is None
    assert moteur.description()["nom"] == "navigateur"
    moteur.fermer()  # le Chrome de la commande n'est pas le sien
    assert moteur.demandees == ["http://x.test/jamais-lue"]  # ce que la récolte a demandé sans que l'essai l'ait lu


def test_une_fiche_qui_a_echoue_pendant_la_commande_n_est_pas_rouverte():
    """La fabrique relit les fiches que l'essai a lues : une fiche sans réponse ou refusée rend la même issue, sans
    nouvelle requête vers le site."""
    appels: list[str] = []

    def lire(adresse: str) -> Reponse:
        appels.append(adresse)
        if adresse.endswith("/1"):
            raise OSError("pas de réponse")
        return reponse(adresse, 404)

    fiche = LecteurDeFiches(lire, PagesLues(), avec_pause=False)
    for _ in range(2):
        with pytest.raises(OSError):
            fiche("http://x.test/f/1")
        assert fiche("http://x.test/f/2").statut == 404
    assert appels == ["http://x.test/f/1", "http://x.test/f/2"]
