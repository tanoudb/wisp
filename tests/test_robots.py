"""Lecteur de robots.txt : groupes par agent, Allow/Disallow avec `*` et `$`, motif le plus long, Crawl-delay."""

import time
from os import environ
from pathlib import Path

import pytest

from wisp.robots import Robots

# La fixture réelle de la Veille : le 403 d'Interenchères, qui porte la page « Just a moment… » (5 004 octets) au lieu
# du fichier. Chemin absolu (autre dépôt), ou `WISP_FIXTURE_CHALLENGE` ; absente, le cas est passé.
FIXTURE_CHALLENGE = Path(
    environ.get("WISP_FIXTURE_CHALLENGE", "/Volumes/ssd 1 to /veille/tests/fixtures/robots-interencheres-challenge.txt")
)


def lire(texte: str, agent: str = "wisp") -> Robots:
    return Robots.depuis_reponse(200, texte, agent)


def test_fichier_absent_tout_est_permis():
    for statut in (404, 410, 403, 401):
        robots = Robots.depuis_reponse(statut, "", "wisp")
        assert robots.permis("/n-importe-quoi?x=1")
        assert robots.etat == "absent"


def test_erreur_serveur_rien_n_est_permis():
    for statut in (500, 502, 503, 429):
        robots = Robots.depuis_reponse(statut, "", "wisp")
        assert not robots.permis("/")
        assert robots.etat == "inaccessible"


# --- Une page n'est pas le fichier : le fichier n'a pas été lu ---------------------------------


def test_la_page_de_defi_reelle_d_interencheres_rien_n_est_permis():
    """Les octets réels du 403 d'Interenchères : le fichier n'est pas lu, donc rien n'est permis.

    Mesure du 13/12/2026 (`rapports/droits-defi-interencheres-2026-12-13.md`) : ce même corps donnait `absent` et
    `permis=True` — l'inverse du sûr."""
    if not FIXTURE_CHALLENGE.is_file():
        pytest.skip(f"fixture absente : {FIXTURE_CHALLENGE} (dépôt de la Veille)")
    corps = FIXTURE_CHALLENGE.read_text(encoding="utf-8")
    robots = Robots.depuis_reponse(403, corps, "veille")
    assert (robots.etat, robots.statut) == ("non lu", 403)
    assert not robots.permis("/annonces")
    assert robots.dire("/annonces") == ("robots.txt non lu (page de vérification, statut 403) : rien n'est permis")


def test_la_page_de_defi_reelle_servie_en_200_rien_n_est_permis():
    """Les mêmes octets réels, servis en 200 (un CDN peut rendre son défi en 200) : le fichier n'est pas lu.

    Mesure du 14/12/2026 : ces octets passés avec `statut=200` donnaient `etat=lu`, `permis=True`, 0 règle.
    """
    if not FIXTURE_CHALLENGE.is_file():
        pytest.skip(f"fixture absente : {FIXTURE_CHALLENGE} (dépôt de la Veille)")
    corps = FIXTURE_CHALLENGE.read_text(encoding="utf-8")
    robots = Robots.depuis_reponse(200, corps, "veille")
    assert (robots.etat, robots.statut) == ("non lu", 200)
    assert not robots.permis("/annonces")
    assert robots.dire("/annonces") == ("robots.txt non lu (page de vérification, statut 200) : rien n'est permis")
    assert robots.resume("x")["etat"] == "non lu"


@pytest.mark.parametrize(
    "corps",
    [
        "<!doctype html><html><body>Just a moment...</body></html>",
        "<!DOCTYPE HTML><HTML lang=fr><BODY>Vérification en cours.</BODY></HTML>",  # casse mêlée, comme un site réel
        '<html><script src="https://challenges.cloudflare.com/turnstile/v0/api.js"></script></html>',
    ],
)
@pytest.mark.parametrize("statut", [400, 403, 404, 410])
def test_une_page_dans_un_4xx_n_est_jamais_un_fichier_absent(statut, corps):
    robots = Robots.depuis_reponse(statut, corps, "wisp")
    assert (robots.etat, robots.statut) == ("non lu", statut)
    assert not robots.permis("/n-importe-quoi?x=1")
    assert "rien n'est permis" in robots.dire("/n-importe-quoi")


@pytest.mark.parametrize(
    "corps",
    [
        "<!doctype html><html><body>Just a moment...</body></html>",
        "<!DOCTYPE HTML><HTML lang=fr><BODY>Vérification en cours.</BODY></HTML>",
        '<html><script src="https://challenges.cloudflare.com/turnstile/v0/api.js"></script></html>',
    ],
)
@pytest.mark.parametrize("statut", [200, 203, 204])
def test_une_page_dans_un_2xx_n_est_jamais_un_fichier_lu(statut, corps):
    """Le statut ne dit rien : un 2xx qui porte une page n'est pas le fichier (un CDN rend son défi en 200)."""
    robots = Robots.depuis_reponse(statut, corps, "wisp")
    assert (robots.etat, robots.statut) == ("non lu", statut)
    assert not robots.permis("/n-importe-quoi?x=1")
    assert "rien n'est permis" in robots.dire("/n-importe-quoi")


def test_un_2xx_en_texte_reste_un_fichier_lu():
    """Un vrai fichier reste lu : le `Disallow` s'applique, et un fichier vide est un fichier lu."""
    robots = Robots.depuis_reponse(200, "User-agent: *\nDisallow: /prive\n", "wisp")
    assert robots.etat == "lu"
    assert not robots.permis("/prive") and robots.permis("/public")
    vide = Robots.depuis_reponse(200, "", "wisp")
    assert (vide.etat, vide.permis("/a")) == ("lu", True)
    assert vide.dire("/a").startswith("robots.txt respecté : ")


def test_un_4xx_en_texte_reste_un_fichier_absent():
    """Seule une page (balisage HTML) dit que le fichier n'a pas été lu : un 403 en texte reste « absent »."""
    assert Robots.depuis_reponse(403, "Forbidden\n", "wisp").etat == "absent"
    assert Robots.depuis_reponse(404, "Not Found\n", "wisp").permis("/a")


def test_une_erreur_serveur_avec_une_page_reste_inaccessible():
    for statut in (429, 500, 503):
        robots = Robots.depuis_reponse(statut, "<!doctype html><html><body>Erreur</body></html>", "wisp")
        assert (robots.etat, robots.permis("/")) == ("inaccessible", False)


def test_non_lu_se_construit_et_se_dit():
    robots = Robots.non_lu("veille", 403)
    assert (robots.etat, robots.statut, robots.permis("/")) == ("non lu", 403, False)
    assert robots.resume("x")["etat"] == "non lu" and robots.resume("x")["statut"] == 403
    assert robots.dire("/") == "robots.txt non lu (page de vérification, statut 403) : rien n'est permis"
    assert robots.regles_correspondantes("/") == []


def test_fichier_illisible_ou_sans_reponse_rien_n_est_permis():
    assert not Robots.inaccessible().permis("/")


def test_fichier_vide_tout_est_permis():
    assert lire("").permis("/a")


def test_disallow_par_prefixe():
    robots = lire("User-agent: *\nDisallow: /prive\n")
    assert not robots.permis("/prive")
    assert not robots.permis("/prive/fiche?x=1")
    assert not robots.permis("/privee")  # préfixe : « /prive » couvre « /privee »
    assert robots.permis("/public")


def test_disallow_vide_ne_bloque_rien():
    assert lire("User-agent: *\nDisallow:\n").permis("/a")


def test_disallow_racine_bloque_tout():
    robots = lire("User-agent: *\nDisallow: /\n")
    assert not robots.permis("/") and not robots.permis("/a/b")


def test_joker_etoile():
    robots = lire("User-agent: *\nDisallow: /*/brouillon\nDisallow: /*.pdf\n")
    assert not robots.permis("/annonces/brouillon")
    assert not robots.permis("/a/b/brouillon/x")
    assert not robots.permis("/doc/notice.pdf")
    assert not robots.permis("/doc/notice.pdf?v=2")
    assert robots.permis("/doc/notice.html")


def test_fin_de_motif_dollar():
    robots = lire("User-agent: *\nDisallow: /*.pdf$\nDisallow: /fin$\n")
    assert not robots.permis("/a/notice.pdf")
    assert robots.permis("/a/notice.pdf?v=2")  # le motif finit au « .pdf »
    assert not robots.permis("/fin")
    assert robots.permis("/finale")


def test_le_motif_le_plus_long_l_emporte():
    robots = lire("User-agent: *\nDisallow: /annonces\nAllow: /annonces/AN-0001\n")
    assert robots.permis("/annonces/AN-0001")
    assert robots.permis("/annonces/AN-00012")
    assert not robots.permis("/annonces/AN-0002")
    assert not robots.permis("/annonces")


def test_a_longueur_egale_allow_l_emporte():
    robots = lire("User-agent: *\nDisallow: /a\nAllow: /a\n")
    assert robots.permis("/a/x")
    robots = lire("User-agent: *\nAllow: /a\nDisallow: /a\n")  # l'ordre d'écriture ne change rien
    assert robots.permis("/a/x")


def test_groupe_de_l_agent_prime_sur_l_etoile():
    texte = "User-agent: *\nDisallow: /\n\nUser-agent: wisp\nDisallow: /prive\n"
    robots = lire(texte)
    assert robots.permis("/public")
    assert not robots.permis("/prive")
    assert robots.groupe == "wisp"


def test_la_regle_etoile_s_applique_si_l_agent_n_est_pas_cite():
    texte = "User-agent: gptbot\nDisallow: /\n\nUser-agent: *\nDisallow: /prive\n"
    robots = lire(texte)
    assert robots.permis("/public")
    assert not robots.permis("/prive")
    assert robots.groupe == "*"


def test_agent_compare_sans_casse():
    robots = lire("USER-AGENT: WiSp\nDISALLOW: /x\n")
    assert not robots.permis("/x")
    assert lire("User-agent: wisp\nDisallow: /x\n", agent="WISP").permis("/y")


def test_plusieurs_agents_pour_un_meme_groupe():
    texte = "User-agent: gptbot\nUser-agent: wisp\nDisallow: /x\n"
    assert not lire(texte).permis("/x")


def test_groupes_du_meme_agent_se_cumulent():
    texte = "User-agent: wisp\nDisallow: /a\n\nUser-agent: autre\nDisallow: /\n\nUser-agent: wisp\nDisallow: /b\n"
    robots = lire(texte)
    assert not robots.permis("/a") and not robots.permis("/b")
    assert robots.permis("/c")


def test_aucun_groupe_correspondant_tout_est_permis():
    assert lire("User-agent: gptbot\nDisallow: /\n").permis("/a")


def test_commentaires_espaces_et_lignes_inconnues():
    texte = (
        "# commentaire\n"
        "Sitemap: http://exemple.test/plan.xml\n"
        "User-agent:   *   # tous\n"
        "Disallow:   /prive   # fiches privées\n"
        "Host: exemple.test\n"
    )
    robots = lire(texte)
    assert not robots.permis("/prive")
    assert robots.permis("/public")


def test_marque_d_ordre_des_octets_et_fins_de_ligne_windows():
    robots = lire("﻿User-agent: *\r\nDisallow: /x\r\n")
    assert not robots.permis("/x")


def test_crawl_delay_du_groupe_retenu():
    texte = "User-agent: *\nCrawl-delay: 5\n\nUser-agent: wisp\nCrawl-delay: 2.5\nDisallow: /x\n"
    assert lire(texte).crawl_delay == 2.5
    assert lire("User-agent: *\nCrawl-delay: 5\n").crawl_delay == 5
    assert lire("User-agent: *\nDisallow: /x\n").crawl_delay is None
    assert lire("User-agent: *\nCrawl-delay: beaucoup\n").crawl_delay is None
    assert lire("User-agent: *\nCrawl-delay: -3\n").crawl_delay is None


def test_les_pourcentages_se_comparent_apres_normalisation():
    robots = lire("User-agent: *\nDisallow: /caf%C3%A9\nDisallow: /a%7eb\n")
    assert not robots.permis("/café")
    assert not robots.permis("/caf%c3%a9")
    assert not robots.permis("/a~b")  # %7E est le tilde : même chose écrite autrement


def test_la_requete_compte_dans_la_comparaison():
    robots = lire("User-agent: *\nDisallow: /*?sl=\nDisallow: /liste?page=3\n")
    assert not robots.permis("/x?sl=abc")
    assert not robots.permis("/liste?page=3")
    assert robots.permis("/liste?page=2")


@pytest.mark.parametrize("ligne", ["Disallow /sans-deux-points", "Disallow", "n'importe quoi", ""])
def test_lignes_mal_formees_ignorees(ligne):
    assert lire(f"User-agent: *\n{ligne}\n").permis("/a")


def test_une_regle_avant_tout_user_agent_est_ignoree():
    assert lire("Disallow: /x\nUser-agent: *\nDisallow: /y\n").permis("/x")


def test_resume_pour_resume_json():
    robots = Robots.depuis_reponse(404, "", "wisp")
    resume = robots.resume("http://127.0.0.1:8770/robots.txt")
    assert resume == {
        "respecte": True,
        "agent": "wisp",
        "adresse": "http://127.0.0.1:8770/robots.txt",
        "statut": 404,
        "etat": "absent",
        "groupe": None,
        "crawl_delay": None,
        "regles": [],
        "ignore": {"fichier_tronque": False, "lignes_trop_longues": 0, "regles_en_trop": 0},
    }


# --- Entrée hostile : le robots.txt vient du site visé ----------------------------------------


@pytest.mark.budget
def test_motif_a_nombreuses_etoiles_reste_lineaire():
    robots = lire("User-agent: *\nDisallow: /" + "*a" * 30 + "b\n")
    adresse = "/" + "a" * 5000
    debut = time.perf_counter()
    assert robots.permis(adresse)  # pas de « b » : le motif ne correspond pas
    assert time.perf_counter() - debut < 0.05
    assert not robots.permis(adresse + "b")


def test_etoiles_consecutives_valent_une_etoile():
    robots = lire("User-agent: *\nDisallow: /a***b\n")
    assert not robots.permis("/a-b") and not robots.permis("/ab") and robots.permis("/a-c")


def test_cas_normaux_inchanges_par_la_comparaison_lineaire():
    robots = lire("User-agent: *\nDisallow: /*a*b$\nDisallow: /x*\nAllow: /x*y\n")
    assert not robots.permis("/zzazzb")
    assert robots.permis("/zzazzbc")  # $ : le dernier morceau finit l'adresse
    assert not robots.permis("/xq") and robots.permis("/xqy")  # le plus long l'emporte
    assert not lire("User-agent: *\nDisallow: /ab$\n").permis("/ab")
    assert lire("User-agent: *\nDisallow: /ab$\n").permis("/abc")
    # les morceaux se cherchent dans l'ordre, sans recouvrement
    assert lire("User-agent: *\nDisallow: /*ab*ab$\n").permis("/ab")
    assert not lire("User-agent: *\nDisallow: /*ab*ab$\n").permis("/abab")


def test_fichier_de_plus_de_500_kio_tronque_sans_erreur():
    texte = "User-agent: *\nDisallow: /tot\n" + "# bourrage\n" * 60_000 + "Disallow: /tard\n"
    assert len(texte.encode()) > 500 * 1024
    robots = lire(texte)
    assert not robots.permis("/tot")
    assert robots.permis("/tard")  # au-delà des 500 Kio : jamais lu
    assert robots.resume("x")["ignore"]["fichier_tronque"] is True


def test_ligne_trop_longue_ignoree_et_comptee():
    texte = "User-agent: *\nDisallow: /" + "a" * 2500 + "\nDisallow: /court\n"
    robots = lire(texte)
    assert robots.permis("/" + "a" * 2500)
    assert not robots.permis("/court")
    assert robots.resume("x")["ignore"]["lignes_trop_longues"] == 1


def test_regles_en_trop_ignorees_et_comptees():
    texte = "User-agent: *\n" + "".join(f"Disallow: /r{i}/\n" for i in range(1500))
    robots = lire(texte)
    assert not robots.permis("/r0/") and not robots.permis("/r999/")
    assert robots.permis("/r1000/")
    assert robots.resume("x")["ignore"]["regles_en_trop"] == 500


def test_regles_correspondantes_listent_les_regles_qui_touchent_le_chemin():
    robots = Robots.depuis_reponse(
        200, "User-agent: *\nDisallow: /prive\nAllow: /prive/ouvert\nDisallow: /autre\n", "wisp"
    )
    assert robots.regles_correspondantes("/prive/ouvert/x") == ["Disallow: /prive", "Allow: /prive/ouvert"]
    assert robots.regles_correspondantes("/public") == []
    assert Robots.inaccessible().regles_correspondantes("/") == []
