"""Le proxy « robots » (sortie réseau de la lecture de robots.txt), la note « même adresse IP » quand il n'y en a pas,
et ce que `recolte etat` et `resume.json` disent de chaque robots.txt (lu, en cache, absent ; par quelle sortie)."""

from __future__ import annotations

import json
import random
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from site_factice import SiteFactice

from wisp import cli
from wisp.etat import Etat
from wisp.parcours import Options, Parcours, RefusParcours
from wisp.recettes import lire_texte


class Proxy:
    """Un proxy HTTP minimal : il répond lui-même à `GET http://hote/robots.txt` et note ce qu'il a reçu."""

    def __init__(self, texte: str = "User-agent: *\nDisallow: /annonces/REF-002\n") -> None:
        vus: list[str] = []
        self.vus = vus
        agents: list[str] = []
        self.agents = agents  # les en-têtes User-Agent reçus

        class Gestionnaire(BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802
                vus.append(self.path)
                agents.append(self.headers.get("User-Agent", ""))
                corps = texte.encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(corps)))
                self.end_headers()
                self.wfile.write(corps)

            def log_message(self, *_):
                pass

        self._serveur = ThreadingHTTPServer(("127.0.0.1", 0), Gestionnaire)

    @property
    def adresse(self) -> str:
        return f"http://127.0.0.1:{self._serveur.server_port}"

    def __enter__(self) -> Proxy:
        threading.Thread(target=self._serveur.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *_):
        self._serveur.shutdown()
        self._serveur.server_close()


def parcours(tmp_path: Path, site: SiteFactice, dossier: str = "r", extra: str = "", **options) -> Parcours:
    from wisp.rapide import MoteurRapide

    texte = site.recette(extra=extra)
    return Parcours(
        lire_texte(texte), texte, "essai.yaml", MoteurRapide(("127.0.0.1",), ("127.0.0.1",), verifier_tls=False),
        tmp_path / dossier, Options(respecter_robots=True, **options),
        ecran=lambda _m: None, dormir=lambda _s: None, alea=random.Random(1),
    )  # fmt: skip


def evenements(tmp_path: Path, dossier: str, genre: str) -> list[dict]:
    etat = Etat(tmp_path / dossier / "etat.sqlite3")
    try:
        return [e["detail"] for e in etat.evenements(1) if e["genre"] == genre]
    finally:
        etat.fermer()


# ── la sortie : proxy robots, ou direct (et noté) ────────────────────────────────────────────────


def test_le_proxy_robots_porte_la_lecture_et_le_site_ne_la_voit_pas(tmp_path):
    with SiteFactice(annonces=4, par_page=4) as site, Proxy() as proxy:
        bilan = parcours(tmp_path, site, proxy_robots=proxy.adresse).lancer()
        assert bilan.code == 0
        assert proxy.vus == [f"{site.racine}/robots.txt"]  # absolue : c'est un proxy
        assert site.requetes.count("/robots.txt") == 0  # le site n'a pas vu cette lecture, ni son adresse IP
        # les règles lues par le proxy sont appliquées : REF-002 est interdite
        assert bilan.resume["pages"]["interdites_robots"] == 1
        assert bilan.resume["robots"]["sortie"] == "proxy robots" and bilan.resume["robots"]["lecture"] == "réseau"
        assert evenements(tmp_path, "r", "robots_sortie") == []  # rien à dire : ce n'est pas la même adresse IP


def test_le_proxy_robots_de_la_recette(tmp_path):
    with SiteFactice(annonces=4, par_page=4) as site, Proxy() as proxy:
        bilan = parcours(tmp_path, site, extra=f"robots: {{proxy: '{proxy.adresse}', cache_h: 2}}").lancer()
        assert bilan.code == 0 and proxy.vus and site.requetes.count("/robots.txt") == 0


def test_la_lecture_de_la_passe_n_envoie_pas_le_nom_du_produit(tmp_path):
    with SiteFactice(annonces=4, par_page=4) as site, Proxy() as proxy:
        assert parcours(tmp_path, site, proxy_robots=proxy.adresse).lancer().code == 0
        [agent] = proxy.agents
        assert "Chrome/" in agent and "python" not in agent.lower() and "wisp" not in agent.lower()  # empreinte Chrome


def test_user_agent_robots_de_la_recette_et_de_la_ligne(tmp_path):
    with SiteFactice(annonces=4, par_page=4) as site, Proxy() as proxy:
        extra = f"robots: {{proxy: '{proxy.adresse}', user_agent: 'de-la-recette/1'}}"
        assert parcours(tmp_path, site, "a", extra=extra).lancer().code == 0
        assert (
            parcours(tmp_path, site, "b", extra=extra, user_agent_robots="de-la-ligne/2", sans_cache=True).lancer().code
            == 0
        )
        assert proxy.agents == ["de-la-recette/1", "de-la-ligne/2"]


def test_l_option_l_emporte_sur_la_recette(tmp_path):
    with SiteFactice(annonces=4, par_page=4) as site, Proxy() as de_la_recette, Proxy() as de_la_ligne:
        extra = f"robots: {{proxy: '{de_la_recette.adresse}'}}"
        assert parcours(tmp_path, site, extra=extra, proxy_robots=de_la_ligne.adresse).lancer().code == 0
        assert de_la_ligne.vus and not de_la_recette.vus


def test_sans_proxy_robots_la_lecture_est_directe_et_la_passe_le_note_une_fois(tmp_path):
    with SiteFactice(annonces=4, par_page=4) as site:
        bilan = parcours(tmp_path, site).lancer()
        assert bilan.resume["robots"]["sortie"] == "direct" and site.requetes.count("/robots.txt") == 1
        [note] = evenements(tmp_path, "r", "robots_sortie")
        assert note["note"] == "même adresse IP que la récolte"


def test_depuis_le_cache_la_passe_ne_dit_rien_de_l_adresse_ip(tmp_path):
    with SiteFactice(annonces=4, par_page=4) as site:
        parcours(tmp_path, site, "a").lancer()
        bilan = parcours(tmp_path, site, "b").lancer()
        assert bilan.resume["robots"]["lecture"] == "cache" and site.requetes.count("/robots.txt") == 1
        assert evenements(tmp_path, "b", "robots_sortie") == []  # cette passe n'a rien lu sur le réseau


# ── refus : jamais le proxy d'une identité ───────────────────────────────────────────────────────


def test_proxy_robots_refuse_s_il_est_celui_de_wisp_proxy(tmp_path, monkeypatch):
    monkeypatch.setenv("WISP_PROXY", "http://127.0.0.1:3128")
    with SiteFactice(annonces=4, par_page=4) as site:
        with pytest.raises(RefusParcours, match="déjà le proxy d'une identité"):
            parcours(tmp_path, site, proxy_robots="http://127.0.0.1:3128").lancer()
        with pytest.raises(RefusParcours, match="déjà le proxy"):  # réglé dans la recette : même refus
            parcours(tmp_path, site, extra="robots: {proxy: 'http://127.0.0.1:3128'}").lancer()
        assert site.requetes == []  # refus avant toute requête


def test_proxy_robots_invalide_refuse_a_la_lecture_de_la_recette():
    with pytest.raises(Exception, match="proxy robots"):
        lire_texte(
            "recette: 1\nnom: x\nhotes: [127.0.0.1]\ndepart: [{url: 'http://127.0.0.1/', type: p}]\n"
            "robots: {proxy: 'socks5://127.0.0.1:1080'}\npages: {p: {url: '^/$'}}\n"
        )


# ── ce que `etat` et `resume.json` disent ────────────────────────────────────────────────────────


def lancer_cli(tmp_path: Path, site: SiteFactice, *options: str) -> int:
    (tmp_path / "recette.yaml").write_text(site.recette(), encoding="utf-8")
    recette, sortie = str(tmp_path / "recette.yaml"), str(tmp_path / "s")
    return cli.main(["recolte", "lancer", recette, "--sortie", sortie, "--robots", *options])


def test_etat_dit_lu_puis_cache_et_la_sortie(tmp_path, capsys):
    with SiteFactice(annonces=4, par_page=4) as site:
        assert lancer_cli(tmp_path, site) == 0
        capsys.readouterr()
        assert cli.main(["recolte", "etat", "annonces", "--sortie", str(tmp_path / "s")]) == 0
        texte = capsys.readouterr().out
        assert f"robots.txt {site.racine} : lu le " in texte and "sortie : direct" in texte
        # une seconde passe : robots.txt vient du cache, l'âge est dit
        assert lancer_cli(tmp_path, site, "--tout-refaire") == 0
        capsys.readouterr()
        assert cli.main(["recolte", "etat", "annonces", "--sortie", str(tmp_path / "s"), "--json"]) == 0
        [robots] = json.loads(capsys.readouterr().out)["robots"]
        assert robots["lecture"] == "cache" and robots["sortie"] == "direct" and robots["age_s"] >= 0
        assert robots["etat"] == "lu" and robots["origine"] == site.racine
        cli.main(["recolte", "etat", "annonces", "--sortie", str(tmp_path / "s")])
        assert "cache de 0 min · sortie : direct" in capsys.readouterr().out
        assert site.requetes.count("/robots.txt") == 1


def test_etat_dit_absent_quand_le_site_n_a_pas_de_robots_txt(tmp_path, capsys):
    with SiteFactice(annonces=4, par_page=4) as site:
        site.robots_absent = True
        site_robots = site._repondre_page

        def repondre(chemin, entetes=None):  # le faux site répond 404 pour robots.txt
            if chemin.startswith("/robots.txt"):
                site.requetes.append("/robots.txt")
                return 404, "text/plain", ""
            return site_robots(chemin, entetes)

        site._repondre_page = repondre
        assert lancer_cli(tmp_path, site) == 0
        capsys.readouterr()
        cli.main(["recolte", "etat", "annonces", "--sortie", str(tmp_path / "s")])
        assert "absent (tout est permis), lu le" in capsys.readouterr().out


def test_sans_cache_en_ligne_de_commande_relit_robots_txt(tmp_path):
    with SiteFactice(annonces=4, par_page=4) as site:
        assert lancer_cli(tmp_path, site) == 0
        assert lancer_cli(tmp_path, site, "--tout-refaire") == 0
        assert site.requetes.count("/robots.txt") == 1
        assert lancer_cli(tmp_path, site, "--tout-refaire", "--sans-cache") == 0
        assert site.requetes.count("/robots.txt") == 2


def test_proxy_robots_en_ligne_de_commande(tmp_path):
    with SiteFactice(annonces=4, par_page=4) as site, Proxy() as proxy:
        assert lancer_cli(tmp_path, site, "--proxy-robots", proxy.adresse) == 0
        assert proxy.vus and site.requetes.count("/robots.txt") == 0
        assert lancer_cli(tmp_path, site, "--proxy-robots", "socks5://127.0.0.1:1") == 2  # refusé avant toute requête
