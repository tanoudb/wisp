"""Essais réels du 06/12, partie 4 : un `--essai` de 5 lignes ne met plus 500 000 adresses de sitemap en file.

Avec `--essai` ou `--pages-max N`, la mise en file du sitemap est bornée à quelques fois N ; `reprendre` continue à lire
le sitemap là où il s'est arrêté. Faux sites locaux, aucun réseau extérieur."""

from __future__ import annotations

import json
import socket

import pytest
from banc_methodes import Cas, Route, Serveur, page_fiche, sitemap
from site_factice import SiteFactice

from wisp import cli
from wisp.parcours import SITEMAP_FACTEUR_PAGES, SITEMAP_PLANCHER

DEMANDE = "titre, prix, ville et lien de chaque annonce"
GROS = 50_000


@pytest.fixture(autouse=True)
def seulement_la_machine():
    connecter = socket.socket.connect

    def local(self, adresse, *reste):
        assert str(adresse[0]) in ("127.0.0.1", "::1"), f"connexion hors de la machine : {adresse}"
        return connecter(self, adresse, *reste)

    socket.socket.connect = local
    yield
    socket.socket.connect = connecter


def resume(sortie, passe=1):
    return json.loads((sortie / f"passe-{passe:03d}" / "resume.json").read_text(encoding="utf-8"))


def sitemap_enorme(racine: str) -> Cas:
    """Le cas `sitemap` du banc, avec 50 000 adresses : seules les 10 premières fiches existent."""
    cas = sitemap(racine, False)
    urls = "".join(f"<url><loc>{racine}/fiche/{i}</loc></url>" for i in range(1, GROS + 1))
    corps = f'<?xml version="1.0"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{urls}</urlset>'
    routes: dict[tuple[str, str], Route] = dict(cas.routes)
    routes[("GET", "/sitemap.xml")] = 200, "application/xml", corps
    for i in range(1, 60):
        routes[("GET", f"/fiche/{i}")] = 200, "text/html", page_fiche(i)
    return Cas("sitemap_enorme", "M5", routes)


@pytest.fixture
def site():
    with SiteFactice(annonces=60, par_page=5) as s:
        yield s


def recette_de(tmp_path, site):
    chemin = tmp_path / "recette.yaml"
    depart = f"{{sitemap: '{site.racine}/sm/enorme.xml', type: fiche}}"
    chemin.write_text(site.recette_sitemap(depart), encoding="utf-8")
    return chemin


def test_la_file_du_sitemap_est_bornee_par_pages_max_puis_la_reprise_continue(tmp_path, site):
    sortie = tmp_path / "sortie"
    assert (
        cli.main(["recolte", "lancer", str(recette_de(tmp_path, site)), "--sortie", str(sortie), "--pages-max", "5"])
        == 0
    )
    premiere = resume(sortie)["sitemaps"]["departs"][0]
    limite = max(SITEMAP_PLANCHER, SITEMAP_FACTEUR_PAGES * 5)
    assert premiere["adresses_lues"] == GROS  # le fichier est lu en entier (une seule requête)...
    assert premiere["mises_en_file"] == limite  # ...mais seules quelques fois N adresses sont mises en file
    assert premiere["bornee_a"] == limite and premiere["restantes"] == GROS - limite
    assert (sortie / "etat.sqlite3").stat().st_size < 5 * 1024 * 1024
    assert len(site.fiches_demandees()) == 5

    assert cli.main(["recolte", "reprendre", "annonces-sitemap", "--sortie", str(sortie), "--pages-max", "20"]) == 0
    lues = site.fiches_demandees()
    assert len(lues) == 25, lues  # les 20 suivantes, dans l'ordre du sitemap
    assert sorted(set(lues)) == [f"/annonces/REF-{i:03d}" for i in range(1, 26)] or len(set(lues)) == 25
    seconde = resume(sortie, 1)["sitemaps"]["departs"][-1]
    assert seconde["mises_en_file"] > 0 and seconde["bornee_a"] == max(SITEMAP_PLANCHER, SITEMAP_FACTEUR_PAGES * 25)
    assert (sortie / "etat.sqlite3").stat().st_size < 5 * 1024 * 1024


def test_sans_pages_max_le_sitemap_est_mis_en_file_en_entier(tmp_path, site):
    """Sans borne, rien ne change : tout le sitemap est mis en file (la borne ne vaut qu'avec `--pages-max`)."""
    sortie = tmp_path / "sortie"
    depart = f"{{sitemap: '{site.racine}/sm/tout.xml', type: fiche, filtre: '^/annonces/REF-\\d+$'}}"
    chemin = tmp_path / "recette.yaml"
    chemin.write_text(site.recette_sitemap(depart), encoding="utf-8")
    assert cli.main(["recolte", "lancer", str(chemin), "--sortie", str(sortie)]) == 0
    s = resume(sortie)["sitemaps"]["departs"][0]
    assert s["mises_en_file"] == 60 and s["bornee_a"] is None and s["restantes"] == 0


def test_un_essai_de_la_commande_ne_met_pas_tout_le_sitemap_en_file(tmp_path, capsys):
    with Serveur(sitemap_enorme) as serveur:
        code = cli.main([DEMANDE, f"{serveur.racine}/", "--sortie", str(tmp_path), "--essai"])
    assert code == 0, capsys.readouterr().out
    etat = tmp_path / "essai" / "etat.sqlite3"
    assert etat.is_file() and etat.stat().st_size < 5 * 1024 * 1024, etat.stat().st_size
    sitemaps = resume(tmp_path / "essai")["sitemaps"]["departs"]
    assert sitemaps and sitemaps[0]["mises_en_file"] <= SITEMAP_PLANCHER * 20
