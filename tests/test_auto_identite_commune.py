"""Moteur `auto` : le cran HTTP et le vrai Chrome qui prend le relais sont UN seul visiteur.

Un site qui lie les deux clients par ce que l'adresse porte (jeton de session) compare l'identité annoncée en HTTP à
celle que Chrome annonce ensuite : si le client HTTP se présente comme une autre machine (autre système, autre version,
autre langue), la montée au navigateur est classée incohérente. Le cran HTTP du moteur `auto` reprend donc l'identité
du Chrome local ; le moteur `http` choisi à la main ne change pas.
"""

from __future__ import annotations

import pytest
from site_factice import SiteFactice

import wisp.escalade as escalade
from wisp.entetes_locaux import entetes_du_chrome_local
from wisp.escalade import moteur_auto_de
from wisp.rapide import MoteurRapide
from wisp.recettes import lire_texte
from wisp.reglages import Reglages

REGLAGES = Reglages(hotes_autorises=("*",))
UA_MAC_158 = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/158.0.0.0 Safari/537.36"
)


def test_l_identite_vient_de_la_version_et_du_systeme_du_chrome_local():
    entetes = entetes_du_chrome_local(systeme="Darwin", sortie_version="Google Chrome 158.0.8127.107 ", langue="fr_FR")
    assert entetes is not None
    assert entetes["User-Agent"] == UA_MAC_158
    assert entetes["Sec-CH-UA-Platform"] == '"macOS"'
    assert entetes["Sec-CH-UA"].startswith('"Chromium";v="158", "Google Chrome";v="158"')
    assert entetes["Accept-Language"] == "fr-FR,fr;q=0.9,en-US;q=0.8,en;q=0.7"


def test_windows_et_linux_ont_leur_propre_identite():
    windows = entetes_du_chrome_local(systeme="Windows", sortie_version="Google Chrome 158.0.1.2", langue="en_US")
    assert "Windows NT 10.0; Win64; x64" in windows["User-Agent"]
    assert windows["Sec-CH-UA-Platform"] == '"Windows"'
    assert windows["Accept-Language"] == "en-US,en;q=0.9"
    linux = entetes_du_chrome_local(systeme="Linux", sortie_version="Google Chrome 158.0.1.2", langue=None)
    assert "X11; Linux x86_64" in linux["User-Agent"]
    assert linux["Sec-CH-UA-Platform"] == '"Linux"'
    assert "Accept-Language" not in linux  # langue inconnue : on n'invente rien


def test_la_langue_de_macos_se_lit_dans_ses_preferences():
    from wisp.entetes_locaux import langue_depuis_preferences_macos as lire

    assert lire('(\n    "fr-FR",\n    "en-US"\n)\n') == "fr_FR"
    assert lire('(\n    "en-GB"\n)') == "en_GB"
    assert lire("") is None
    assert lire("(\n    zh-Hans-CN\n)") is None  # forme à script : on n'invente rien


@pytest.mark.parametrize("sortie", ["", "pas de version ici"])
def test_sans_version_lisible_aucune_identite_n_est_inventee(sortie):
    assert entetes_du_chrome_local(systeme="Darwin", sortie_version=sortie, langue="fr_FR") is None


def test_sans_chrome_installe_aucune_identite_n_est_inventee(monkeypatch):
    monkeypatch.setattr("wisp.entetes_locaux._sortie_version_locale", lambda systeme: None)
    assert entetes_du_chrome_local(systeme="Darwin", langue="fr_FR") is None


def test_le_cran_http_de_auto_se_presente_comme_le_chrome_local(monkeypatch):
    persona = entetes_du_chrome_local(systeme="Darwin", sortie_version="Google Chrome 158.0.8127.107", langue="fr_FR")
    monkeypatch.setattr(escalade, "entetes_du_chrome_local", lambda: persona)
    with SiteFactice(annonces=3, par_page=3) as site:
        recette = lire_texte(site.recette())
        cran = moteur_auto_de(recette, REGLAGES).creer("rapide")
        cran.ouvrir()
        try:
            cran.lire(f"{site.racine}/annonces?page=1")
        finally:
            cran.fermer()
        vus = site.entetes_vus[-1]
    assert vus["user-agent"] == UA_MAC_158
    assert vus["sec-ch-ua-platform"] == '"macOS"'
    assert vus["accept-language"] == "fr-FR,fr;q=0.9,en-US;q=0.8,en;q=0.7"


def test_le_moteur_http_choisi_a_la_main_ne_change_pas():
    with SiteFactice(annonces=3, par_page=3) as site:
        moteur = MoteurRapide(("*",), ("127.0.0.1",), verifier_tls=False)
        moteur.ouvrir()
        try:
            moteur.lire(f"{site.racine}/annonces?page=1")
        finally:
            moteur.fermer()
        vus = site.entetes_vus[-1]
    assert vus["user-agent"] != UA_MAC_158  # l'identité propre du client HTTP, comme avant
