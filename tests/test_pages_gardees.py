"""Pages gardées et rejeu hors ligne (essais réels du 06/12, partie 1) : `--garder-pages` écrit chaque corps lu,
jamais un secret ; `--rejouer-pages` relit le dossier sans aucune requête réseau, et refuse toute adresse absente."""

from __future__ import annotations

import json
import socket

import pytest
from banc_methodes import Serveur, html_ssr, liste_vers_fiches

from wisp import cli, pages_gardees
from wisp.pages_gardees import Gardeur, PageAbsente, Rejeu, masquer_adresse

DEMANDE = "titre, prix, ville et lien de chaque annonce"


@pytest.fixture(autouse=True)
def seulement_la_machine():
    connecter = socket.socket.connect

    def local(self, adresse, *reste):
        assert str(adresse[0]) in ("127.0.0.1", "::1"), f"connexion hors de la machine : {adresse}"
        return connecter(self, adresse, *reste)

    socket.socket.connect = local
    yield
    socket.socket.connect = connecter


@pytest.fixture(autouse=True)
def remettre_a_zero():
    pages_gardees.desactiver()
    yield
    pages_gardees.desactiver()


def index_de(dossier):
    return [
        json.loads(ligne)
        for ligne in (dossier / "index.jsonl").read_text(encoding="utf-8").splitlines()
        if ligne.strip()
    ]


# ── Le masquage des secrets ───────────────────────────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "nom",
    [
        "token",
        "access_token",
        "key",
        "apiKey",
        "api_key",
        "auth",
        "session",
        "sessionid",
        "sig",
        "signature",
        "jwt_token",
    ],
)
def test_un_parametre_au_nom_de_secret_est_masque(nom):
    assert masquer_adresse(f"https://exemple.test/a?{nom}=abc123&page=2") == f"https://exemple.test/a?{nom}=***&page=2"


@pytest.mark.parametrize("nom", ["keyword", "design", "page", "ville", "signes", "authors"])
def test_un_parametre_ordinaire_garde_sa_valeur(nom):
    assert masquer_adresse(f"https://exemple.test/a?{nom}=lyon") == f"https://exemple.test/a?{nom}=lyon"


def test_les_identifiants_et_le_fragment_sont_ostes():
    assert masquer_adresse("https://moi:mdp@exemple.test:8443/a?x=1#haut") == "https://exemple.test:8443/a?x=1"


# ── Garder ────────────────────────────────────────────────────────────────────────────────────────────────────────────


def test_chaque_page_lue_est_gardee_avec_son_etape_et_son_moteur(tmp_path, capsys):
    pages = tmp_path / "pages"
    with Serveur(lambda r: html_ssr(r, 3)) as serveur:
        code = cli.main(
            [DEMANDE, f"{serveur.racine}/", "--sortie", str(tmp_path / "s"), "--essai", "--garder-pages", str(pages)]
        )
    assert code == 0, capsys.readouterr().out
    entrees = index_de(pages)
    assert entrees and all(e["moteur"] in ("http", "robots") for e in entrees)
    etapes = {e["etape"] for e in entrees}
    assert "profil" in etapes and any(e.startswith("essai") for e in etapes) and "récolte" in etapes, etapes
    http = [e for e in entrees if e["moteur"] == "http"]
    for e in http:
        assert set(e) >= {"n", "adresse", "etape", "moteur", "statut", "type", "octets", "fichier", "defi", "tronquee"}
        assert (pages / e["fichier"]).is_file() and e["defi"] is False and e["tronquee"] is False
        assert (
            e["fichier"].startswith(f"{e['n']:03d}-") and "127.0.0.1" in e["fichier"] and e["fichier"].endswith(".html")
        )
    assert http[0]["statut"] == 200 and any("-recolte-" in e["fichier"] for e in http)
    assert "Maison 1" in (pages / http[0]["fichier"]).read_text(encoding="utf-8")


def test_une_page_de_defi_est_marquee(tmp_path):
    g = Gardeur(tmp_path)
    g.noter(
        "https://exemple.test/", moteur="http", statut=403, type_contenu="text/html",
        corps="<html><head><title>Just a moment...</title></head><body><form id='challenge-form'></form></body></html>",
    )  # fmt: skip
    g.noter(
        "https://exemple.test/b",
        moteur="http",
        statut=200,
        type_contenu="text/html",
        corps="<html><body>" + "bonjour " * 200 + "</body></html>",
    )
    a, b = index_de(tmp_path)
    assert a["defi"] is True and b["defi"] is False


def test_ni_cookie_ni_en_tete_ni_jeton_dans_le_dossier(tmp_path):
    g = Gardeur(tmp_path)
    g.noter(
        "https://exemple.test/api?token=SECRETABC&key=CLEXYZ&page=1", moteur="http", statut=200,
        type_contenu="application/json", corps='{"a": 1}', location="https://exemple.test/x?auth=ZZZ",
    )  # fmt: skip
    tout = (tmp_path / "index.jsonl").read_text(encoding="utf-8") + "".join(f.name for f in tmp_path.iterdir())
    for secret in ("SECRETABC", "CLEXYZ", "ZZZ"):
        assert secret not in tout
    assert "token=***" in tout and "key=***" in tout and "auth=***" in tout
    assert not any("cookie" in cle.lower() or "authorization" in cle.lower() for cle in index_de(tmp_path)[0])


def test_extensions_json_xml_html(tmp_path):
    g = Gardeur(tmp_path)
    g.noter("https://e.test/a", moteur="http", statut=200, type_contenu="application/json; charset=utf-8", corps="{}")
    g.noter("https://e.test/s.xml", moteur="http", statut=200, type_contenu="application/xml", corps=b"<urlset/>")
    g.noter("https://e.test/c", moteur="chrome", statut=200, type_contenu="text/html", corps="<html></html>")
    assert [e["fichier"].rsplit(".", 1)[1] for e in index_de(tmp_path)] == ["json", "xml", "html"]


def test_borne_de_200_pages(tmp_path):
    g = Gardeur(tmp_path)
    for i in range(230):
        g.noter(f"https://e.test/{i}", moteur="http", statut=200, type_contenu="text/html", corps="<p>x</p>")
    entrees = index_de(tmp_path)
    assert sum(1 for e in entrees if e["fichier"]) == 200
    refusees = [e for e in entrees if not e["fichier"]]
    assert len(refusees) == 30 and "200 pages" in refusees[0]["ignoree"]
    assert len(list(tmp_path.glob("*.html"))) == 200


def test_borne_de_5_mo_par_page_coupee_et_notee(tmp_path):
    g = Gardeur(tmp_path)
    g.noter(
        "https://e.test/gros",
        moteur="http",
        statut=200,
        type_contenu="text/html",
        corps=b"a" * (pages_gardees.OCTETS_PAR_PAGE_MAX + 10),
    )
    (e,) = index_de(tmp_path)
    assert e["tronquee"] is True and e["octets"] == pages_gardees.OCTETS_PAR_PAGE_MAX + 10
    assert (tmp_path / e["fichier"]).stat().st_size == pages_gardees.OCTETS_PAR_PAGE_MAX


def test_borne_de_100_mo_au_total(tmp_path, monkeypatch):
    monkeypatch.setattr(pages_gardees, "OCTETS_PAR_PAGE_MAX", 1000)
    monkeypatch.setattr(pages_gardees, "OCTETS_TOTAL_MAX", 2500)
    g = Gardeur(tmp_path)
    for i in range(5):
        g.noter(f"https://e.test/{i}", moteur="http", statut=200, type_contenu="text/html", corps=b"a" * 1000)
    entrees = index_de(tmp_path)
    assert [bool(e["fichier"]) for e in entrees] == [True, True, False, False, False]
    assert "Mo" in entrees[2]["ignoree"]


def test_sans_garde_noter_ne_fait_rien(tmp_path):
    pages_gardees.noter("https://e.test/", moteur="http", statut=200, type_contenu="text/html", corps="x")
    assert not list(tmp_path.iterdir())


# ── Rejouer hors ligne ────────────────────────────────────────────────────────────────────────────────────────────────


def resume(sortie):
    """Ce qu'un rejeu doit retrouver : les méthodes essayées, leurs statuts et leurs taux."""
    journal = json.loads((sortie / "essai.json").read_text(encoding="utf-8"))
    return {
        "methode": journal["methode"],
        "retenue": journal["essai"]["retenue"],
        "methodes": [
            (m["methode"], m["statut"], m["enregistrements"], m["completude"], m["par_champ"])
            for m in journal["essai"]["methodes"]
        ],
    }


def lignes(sortie):
    f = sorted(sortie.glob("essai/passe-*/annonces.jsonl"))[-1]
    return [
        {k: v for k, v in json.loads(ligne).items() if not k.startswith("_")}
        for ligne in f.read_text(encoding="utf-8").splitlines()
        if ligne.strip()
    ]


@pytest.mark.parametrize(
    "cas", [lambda r: html_ssr(r, 3), lambda r: liste_vers_fiches(r, 10)], ids=["liste", "liste-fiches"]
)
def test_rejeu_hors_ligne_meme_essai_sans_le_faux_site(tmp_path, capsys, cas):
    pages = tmp_path / "pages"
    with Serveur(cas) as serveur:
        adresse = f"{serveur.racine}/"
        assert (
            cli.main([DEMANDE, adresse, "--sortie", str(tmp_path / "avant"), "--essai", "--garder-pages", str(pages)])
            == 0
        )
    capsys.readouterr()
    # Le faux site est arrêté : le moindre envoi réseau échouerait. Et on le rend impossible, même vers la machine.
    connecter = socket.socket.connect

    def interdit(self, adresse, *reste):
        raise AssertionError(f"requête réseau pendant un rejeu hors ligne : {adresse}")

    socket.socket.connect = interdit
    try:
        code = cli.main(
            [DEMANDE, adresse, "--sortie", str(tmp_path / "apres"), "--essai", "--rejouer-pages", str(pages)]
        )
    finally:
        socket.socket.connect = connecter
    assert code == 0, capsys.readouterr().out
    assert resume(tmp_path / "apres") == resume(tmp_path / "avant")
    assert lignes(tmp_path / "apres") == lignes(tmp_path / "avant")


def test_rejeu_d_une_adresse_absente_est_refuse_clairement(tmp_path):
    g = Gardeur(tmp_path)
    g.noter("https://e.test/a", moteur="http", statut=200, type_contenu="text/html", corps="<p>a</p>")
    r = Rejeu(tmp_path)
    assert r.trouver("https://e.test/a", moteur="http").corps == b"<p>a</p>"
    with pytest.raises(PageAbsente) as erreur:
        r.trouver("https://e.test/autre", moteur="http")
    assert "https://e.test/autre" in str(erreur.value) and "aucune requête n'est envoyée" in str(erreur.value)


def test_un_post_sans_corps_se_retrouve_au_rejeu_sans_empreinte(tmp_path):
    """Un POST sans corps (`""`) n'a aucune empreinte de corps : il se retrouve par sa méthode seule, jamais par un
    autre corps."""
    g = Gardeur(tmp_path)
    g.noter(
        "https://e.test/api?method=x", moteur="http", statut=200, type_contenu="application/json", corps='{"a": 1}',
        methode="POST", corps_post="",
    )  # fmt: skip
    (e,) = index_de(tmp_path)
    assert e["methode"] == "POST" and "corps_requete" not in e
    r = Rejeu(tmp_path)
    assert r.trouver("https://e.test/api?method=x", moteur="http", methode="POST", corps_post="").corps == b'{"a": 1}'
    with pytest.raises(PageAbsente):
        r.trouver("https://e.test/api?method=x", moteur="http", methode="POST", corps_post={"q": 1})


def test_deux_posts_du_meme_corps_avec_des_entetes_differents_ne_se_confondent_pas(tmp_path):
    """Deux lectures du même POST avec des `entetes` différents (mesuré sur Viagogo le 18/12 : `accept-language: fr-FR`
    rend `23/02/2027`, le défaut `02/23/2027`) portent chacune leur empreinte dans l'index (jamais la valeur de
    l'en-tête) ; le rejeu rend la page de sa demande, jamais la première gardée, et refuse celle qu'il n'a pas."""
    g = Gardeur(tmp_path)
    g.noter(
        "https://e.test/api", moteur="http", statut=200, type_contenu="application/json",
        corps='{"date": "23/02/2027"}', methode="POST", corps_post="", entetes={"accept-language": "fr-FR"},
    )  # fmt: skip
    g.noter(
        "https://e.test/api", moteur="http", statut=200, type_contenu="application/json",
        corps='{"date": "02/23/2027"}', methode="POST", corps_post="", entetes={"accept-language": "en-US"},
    )  # fmt: skip
    fr, en = index_de(tmp_path)
    assert fr["entetes_requete"] != en["entetes_requete"]
    assert "fr-FR" not in (tmp_path / "index.jsonl").read_text(encoding="utf-8")
    r = Rejeu(tmp_path)
    assert (
        r.trouver(
            "https://e.test/api", moteur="http", methode="POST", corps_post="", entetes={"accept-language": "en-US"}
        ).corps
        == b'{"date": "02/23/2027"}'
    )
    assert (
        r.trouver(
            "https://e.test/api", moteur="http", methode="POST", corps_post="", entetes={"accept-language": "fr-FR"}
        ).corps
        == b'{"date": "23/02/2027"}'
    )
    with pytest.raises(PageAbsente):  # d'autres en-têtes : aucune page gardée
        r.trouver(
            "https://e.test/api", moteur="http", methode="POST", corps_post="", entetes={"accept-language": "de-DE"}
        )
    with pytest.raises(PageAbsente):  # sans en-tête : la page gardée avec en-tête ne se rend pas
        r.trouver("https://e.test/api", moteur="http", methode="POST", corps_post="")


def test_une_page_gardee_sans_entetes_ne_se_rend_pas_pour_des_entetes(tmp_path):
    """Une page gardée sans en-tête de recette (ancien dossier) se retrouve sans en-tête, jamais pour un type qui en
    envoie : l'empreinte absente ne vaut pas celle d'en-têtes."""
    g = Gardeur(tmp_path)
    g.noter("https://e.test/api", moteur="http", statut=200, type_contenu="application/json", corps="{}")
    (e,) = index_de(tmp_path)
    assert "entetes_requete" not in e
    r = Rejeu(tmp_path)
    assert r.trouver("https://e.test/api", moteur="http").corps == b"{}"
    with pytest.raises(PageAbsente):
        r.trouver("https://e.test/api", moteur="http", entetes={"accept-language": "fr-FR"})


def test_l_empreinte_des_entetes_ne_depend_ni_de_l_ordre_ni_de_la_casse():
    """Comme `CachePages.cle` : noms d'en-tête en minuscules et triés, valeurs telles quelles ; aucun en-tête
    (`None` ou vide) : aucune empreinte."""
    from wisp.pages_gardees import empreinte_des_entetes

    entetes = {"Accept-Language": "fr-FR", "x-jeton": "abc"}
    assert empreinte_des_entetes(entetes) == empreinte_des_entetes({"x-jeton": "abc", "accept-language": "fr-FR"})
    assert empreinte_des_entetes(entetes) != empreinte_des_entetes({"x-jeton": "abc", "accept-language": "en-US"})
    assert empreinte_des_entetes(entetes) != empreinte_des_entetes({"accept-language": "fr-FR", "x-jeton": "abd"})
    assert empreinte_des_entetes(None) is None and empreinte_des_entetes({}) is None


def test_rejeu_d_un_dossier_sans_index_est_refuse(tmp_path):
    with pytest.raises(PageAbsente, match="pas un dossier de pages gardées"):
        Rejeu(tmp_path)


def test_la_commande_refuse_un_dossier_de_rejeu_vide(tmp_path, capsys):
    code = cli.main([DEMANDE, "http://127.0.0.1:9/", "--sortie", str(tmp_path / "s"), "--rejouer-pages", str(tmp_path)])
    assert code == cli.USAGE
    assert "pages gardées" in capsys.readouterr().err


def test_un_rejeu_dont_la_page_manque_s_arrete_avec_le_message(tmp_path, capsys):
    pages = tmp_path / "pages"
    with Serveur(lambda r: html_ssr(r, 1)) as serveur:
        adresse = f"{serveur.racine}/"
    g = Gardeur(pages)  # un dossier qui ne contient pas la page de départ
    g.noter("http://127.0.0.1:1/autre", moteur="http", statut=200, type_contenu="text/html", corps="x")
    code = cli.main([DEMANDE, adresse, "--sortie", str(tmp_path / "s"), "--essai", "--rejouer-pages", str(pages)])
    sortie = capsys.readouterr()
    assert code != 0
    assert "rejeu hors ligne" in sortie.out + sortie.err


def test_le_html_rendu_par_chrome_est_garde_puis_rejoue(tmp_path):
    """Le moteur navigateur garde le HTML rendu (`moteur: chrome`) ; au rejeu, un faux pilote le rend sans Chrome."""
    from wisp.navigateur import DriverRejeu
    from wisp.parcours import MoteurDriver

    class Pilote:
        options: dict = {}
        executes_javascript = True

        def verifier(self, adresse): ...
        def navigate(self, adresse):
            from wisp.base import ResultatNavigation

            return ResultatNavigation(200, adresse, 1.0)

        def etat_page(self):
            return 200, "http://127.0.0.1:1/p", {"content-type": "text/html"}

        def dom(self):
            return "<html><body><li>rendu par Chrome</li></body></html>"

    pages_gardees.activer_garde(tmp_path)
    MoteurDriver(Pilote(), "navigateur").lire("http://127.0.0.1:1/p")
    pages_gardees.desactiver()
    (e,) = index_de(tmp_path)
    assert e["moteur"] == "chrome" and e["fichier"].endswith(".html")
    pages_gardees.activer_rejeu(tmp_path)
    moteur = MoteurDriver(DriverRejeu(("*",), {}), "navigateur")
    assert "rendu par Chrome" in moteur.lire("http://127.0.0.1:1/p").html
    with pytest.raises(PageAbsente):
        moteur.lire("http://127.0.0.1:1/inconnue")


def test_le_pilote_de_rejeu_dit_sa_description_sans_chrome():
    """`resume.json` écrit `description()` du moteur : le rejeu dit son nom, sa configuration et ses versions,
    sans aucun attribut que seul Chrome porte (`name`, `configuration()`, `versions()`)."""
    from typing import cast

    from wisp.moteur import DriverWisp
    from wisp.navigateur import DriverRejeu, MoteurNavigateur

    moteur = MoteurNavigateur(
        cast("DriverWisp", DriverRejeu(("127.0.0.1",), {"headless": False, "channel": "chrome"})),
        ("127.0.0.1",),
        empecher_veille=False,
    )
    description = moteur.description()
    assert description["nom"] == "navigateur"
    assert description["pilote"] == "rejeu"
    assert description["configuration"] == {
        "rejeu": True,
        "options": {"headless": False, "channel": "chrome"},
    }
    assert description["versions"] == {}
    assert description["perimetre"] == ["127.0.0.1"]


# ── Le banc et la mémoire de l'utilisateur ────────────────────────────────────────────────────────────────────────────


def test_le_banc_des_sites_d_entrainement_a_sa_propre_memoire_de_methodes(tmp_path, monkeypatch):
    import importlib.util
    import sys
    from pathlib import Path

    racine = Path(__file__).resolve().parent.parent
    sys.path.insert(0, str(racine / "scripts"))
    try:
        spec = importlib.util.spec_from_file_location(
            "banc_sites_reels_test", racine / "scripts" / "banc_sites_reels.py"
        )
        banc = importlib.util.module_from_spec(spec)
        sys.modules["banc_sites_reels_test"] = banc  # les dataclasses du banc le demandent
        spec.loader.exec_module(banc)
    finally:
        sys.path.remove(str(racine / "scripts"))
    monkeypatch.setenv("WISP_METHODES", str(tmp_path / "celle-de-l-utilisateur"))
    banc.isoler_les_methodes(tmp_path / "sortie" / "un-site")
    import os

    assert os.environ["WISP_METHODES"] == str(tmp_path / "sortie" / "methodes")
    for script in ("trace_requetes.py", "profil_vitesse.py"):  # les autres scripts qui lancent la commande
        assert "--sans-memoire" in (racine / "scripts" / script).read_text(encoding="utf-8")
