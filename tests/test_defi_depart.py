"""Essais réels du 06/12, partie 3.a : quand la page de départ répond par un défi ou un refus (403, DataDome) et
qu'aucune méthode n'atteint le seuil, l'arrêt le dit (défi, lequel) au lieu de « reformule la demande », avec un
code de sortie distinct et documenté (3). Rien n'est contourné : Wisp ne franchit pas le défi plus qu'avant."""

from __future__ import annotations

import contextlib
import socket

import pytest
from banc_methodes import CHAMPS, Cas, Reseau, Serveur

from wisp.boucle import DEFI, Options, Services, lancer
from wisp.robots_lecteur import LecteurRobots

DATADOME = (
    "<html><head><title>leboncoin</title></head><body><p>Vérification.</p>"
    '<script src="https://ct.captcha-delivery.com/c.js"></script></body></html>'
)
DEMANDE = "titre, prix, ville et lien de chaque annonce"


@pytest.fixture(autouse=True)
def seulement_local():
    connecter = socket.socket.connect

    def local(self, adresse, *reste):
        assert str(adresse[0]) in ("127.0.0.1", "::1"), f"connexion hors de la machine : {adresse}"
        return connecter(self, adresse, *reste)

    socket.socket.connect = local
    try:
        yield
    finally:
        socket.socket.connect = connecter


def faux_site_a_defi(_racine: str) -> Cas:
    return Cas("defi_depart", "aucune", {("GET", "/"): (403, "text/html", DATADOME)}, depart="/")


def commande(dossier, **options):
    with Serveur(faux_site_a_defi) as serveur:
        reseau = Reseau(serveur)

        @contextlib.contextmanager
        def ouvrir():
            yield Services(
                http=reseau.http,
                acces=reseau.acces(),
                rendu=reseau.rendu,
                observateur=reseau.observateur(),
                lecteur_robots=LecteurRobots(["127.0.0.1"], verifier_tls=False, sans_cache=True),
            )

        try:
            return lancer(
                DEMANDE,
                f"{serveur.racine}/",
                options=Options(sortie=dossier / "commande", nom="commande", **options),
                permis=lambda _: True,
                ouvrir=ouvrir,
                recolter=lambda *_a, **_k: 0,
            )
        finally:
            reseau.fermer()


def test_le_code_du_defi_est_distinct_de_l_alerte_et_de_l_usage():
    assert DEFI == 3


def test_un_defi_au_depart_est_dit_avec_son_nom_et_le_code_3(tmp_path, capsys):
    assert [c.nom for c in CHAMPS]  # le banc est bien chargé
    code = commande(tmp_path)
    sortie = capsys.readouterr()
    assert code == DEFI
    assert "défi" in sortie.err and "DataDome" in sortie.err or "datadome" in sortie.err.lower()
    assert "403" in sortie.err
    assert "reformule la demande" not in sortie.out + sortie.err


def test_un_defi_au_depart_avec_le_passage_par_chrome_coupe_est_aussi_dit(tmp_path, capsys):
    code = commande(tmp_path, resoudre_defis=False)
    sortie = capsys.readouterr()
    assert code == DEFI
    assert "datadome" in sortie.err.lower() and "reformule la demande" not in sortie.out + sortie.err


def commande_sans_reponse(dossier, erreur: Exception):
    """La page de départ ne répond pas : le transport lève, aucun site n'a rien dit."""
    with Serveur(faux_site_a_defi) as serveur:
        reseau = Reseau(serveur)

        def http(_adresse):
            raise erreur

        @contextlib.contextmanager
        def ouvrir():
            yield Services(
                http=http,
                acces=reseau.acces(),
                rendu=reseau.rendu,
                observateur=reseau.observateur(),
                lecteur_robots=LecteurRobots(["127.0.0.1"], verifier_tls=False, sans_cache=True),
            )

        try:
            return lancer(
                DEMANDE,
                f"{serveur.racine}/",
                options=Options(sortie=dossier / "commande", nom="commande", respecter_robots=False),
                permis=lambda _: True,
                ouvrir=ouvrir,
                recolter=lambda *_a, **_k: 0,
            )
        finally:
            reseau.fermer()


@pytest.mark.parametrize(
    "erreur",
    [
        ConnectionError("réseau coupé"),
        TimeoutError("délai dépassé"),
        OSError("nom de domaine introuvable"),
    ],
)
def test_une_page_sans_reponse_n_est_pas_un_defi(tmp_path, capsys, erreur):
    code = commande_sans_reponse(tmp_path, erreur)
    sortie = capsys.readouterr()
    assert code == 1
    assert "aucune réponse du site" in sortie.err
    assert "défi" not in sortie.err and "refus" not in sortie.err


def test_une_adresse_absente_du_rejeu_hors_ligne_rend_le_code_1_et_la_nomme(tmp_path, capsys):
    from wisp.pages_gardees import PageAbsente

    erreur = PageAbsente("rejeu hors ligne : « http://absente.test/ » (GET) n'est pas dans le dossier")
    code = commande_sans_reponse(tmp_path, erreur)
    sortie = capsys.readouterr()
    assert code == 1
    assert "rejeu hors ligne" in sortie.err and "http://absente.test/" in sortie.err
    assert "défi" not in sortie.err
