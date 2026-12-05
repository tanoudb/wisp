"""Un site à chaîne de certificats TLS incomplète : le profil le dit clairement (jamais de vérification coupée)."""

from __future__ import annotations

import ssl

import httpx
from site_factice import SiteFactice

from wisp.parcours import Reponse
from wisp.profil import profiler, texte
from wisp.rapide import MoteurRapide
from wisp.robots_lecteur import LecteurRobots


class CertificateVerifyError(Exception):
    """Le nom de l'erreur de curl_cffi quand la chaîne du site est incomplète (code curl 60)."""


MESSAGE_CURL = "Failed to perform, curl: (60) SSL certificate problem: unable to get local issuer certificate."


def test_page_a_chaine_incomplete_recommande_l_arret_avec_l_explication():
    with SiteFactice() as site:
        lecteur = LecteurRobots(["127.0.0.1"], verifier_tls=False, sans_cache=True)

        def lire(adresse: str) -> Reponse:
            raise CertificateVerifyError(MESSAGE_CURL)

        profil = profiler(f"{site.racine}/profil/texte", lire, lecteur_robots=lecteur, respecter_robots=True)
    assert profil.recommandation == "arret"
    assert "certificat" in profil.raison and "intermédiaire" in profil.raison
    assert "CertificateVerifyError" in profil.raison  # l'erreur d'origine reste visible
    assert "intermédiaire" in texte(profil)


def test_robots_a_chaine_incomplete_recommande_l_arret_avec_l_explication(tmp_path):
    def coupe(requete):
        raise httpx.ConnectError("[SSL: CERTIFICATE_VERIFY_FAILED] unable to get local issuer certificate") from (
            ssl.SSLCertVerificationError("unable to get local issuer certificate")
        )

    def lire(adresse: str) -> Reponse:
        raise AssertionError("la page ne doit pas être demandée")

    lecteur = LecteurRobots(["exemple.test"], dossier=tmp_path / "c", transport=httpx.MockTransport(coupe))
    profil = profiler("https://exemple.test/page", lire, lecteur_robots=lecteur, respecter_robots=True)
    assert profil.recommandation == "arret"
    assert "certificat" in profil.raison and "intermédiaire" in profil.raison
    assert "SSLCertVerificationError" in profil.robots.erreur
    assert "intermédiaire" in texte(profil)


def test_une_autre_panne_n_a_pas_l_explication_du_certificat(tmp_path):
    def coupe(requete):
        raise httpx.ConnectError("réseau coupé")

    def lire(adresse: str) -> Reponse:
        raise AssertionError("la page ne doit pas être demandée")

    lecteur = LecteurRobots(["exemple.test"], dossier=tmp_path / "c", transport=httpx.MockTransport(coupe))
    profil = profiler("https://exemple.test/page", lire, lecteur_robots=lecteur, respecter_robots=True)
    assert "certificat" not in profil.raison


def test_la_verification_des_certificats_reste_active_hors_site_local():
    # la vérification n'est coupée que pour un site local de la recette ; le moteur par défaut la garde
    assert MoteurRapide(("exemple.test",), ("exemple.test",))._verifier_tls is True
    assert LecteurRobots(["exemple.test"]).verifier_tls is True
