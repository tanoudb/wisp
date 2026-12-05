"""robots.txt ne passe JAMAIS par le moteur de la récolte : ni le client HTTP, ni le navigateur (avec ses cookies et sa
sortie réseau), ni le cran d'une identité. Un seul lecteur, à part, sans cookie, avec un cache sur disque.

Des moteurs enregistreurs (un faux client, un faux navigateur, un moteur `auto` à deux crans) notent chaque adresse
qu'on leur demande ; le faux site, lui, note chaque requête qu'il reçoit (et de quel visiteur : « (anonyme) » si aucun
cookie). Le compte : robots.txt est vu par le site une fois, jamais demandé à un moteur."""

from __future__ import annotations

import json
import random
from pathlib import Path

import pytest
from site_factice import ANONYME, SiteFactice

from wisp import robots_lecteur
from wisp.escalade import MoteurAuto
from wisp.parcours import Options, Parcours
from wisp.rapide import MoteurRapide
from wisp.recettes import lire_texte


class Enregistreur(MoteurRapide):
    """Le client HTTP du faux site, qui note chaque adresse demandée (et se fait passer pour le moteur de `nom`)."""

    def __init__(self, nom: str = "rapide") -> None:
        super().__init__(("127.0.0.1",), ("127.0.0.1",), verifier_tls=False)
        self.nom_moteur = nom
        self.demandees: list[str] = []

    def lire(self, adresse, conditionnel=None):
        self.demandees.append(adresse)
        return super().lire(adresse, conditionnel)

    def lire_borne(self, adresse, octets):
        self.demandees.append(adresse)
        return super().lire_borne(adresse, octets)

    def description(self):
        return {**super().description(), "nom": self.nom_moteur}


class Faux:
    """Les moteurs d'un essai : celui qu'on passe au parcours, et tous les enregistreurs à interroger après."""

    def __init__(self, nom: str) -> None:
        self.nom = nom
        self.enregistreurs: list[Enregistreur] = []
        if nom == "auto":
            self.moteur = MoteurAuto(
                [("rapide", lambda: self._neuf("rapide")), ("navigateur", lambda: self._neuf("navigateur"))],
                attendu_de=lambda adresse: None,
            )
        else:
            self.moteur = self._neuf(nom)

    def _neuf(self, nom: str) -> Enregistreur:
        e = Enregistreur(nom)
        self.enregistreurs.append(e)
        return e

    @property
    def demandees(self) -> list[str]:
        return [a for e in self.enregistreurs for a in e.demandees]


def parcourir(tmp_path: Path, site: SiteFactice, nom: str, nom_dossier: str, **options):
    faux = Faux(nom)
    texte = site.recette()
    parcours = Parcours(
        lire_texte(texte), texte, "essai.yaml", faux.moteur, tmp_path / nom_dossier,
        Options(pages_max=3, respecter_robots=True, **options),
        ecran=lambda _m: None, dormir=lambda _s: None, alea=random.Random(1),
    )  # fmt: skip
    bilan = parcours.lancer()
    assert bilan.code == 0
    return faux


def lectures_de_robots(site: SiteFactice) -> int:
    return site.requetes.count("/robots.txt")


@pytest.mark.parametrize("moteur", ["http", "navigateur", "auto"])
def test_robots_txt_n_est_jamais_demande_au_moteur_quel_que_soit_le_moteur(tmp_path, moteur):
    with SiteFactice(annonces=6, par_page=3) as site:
        faux = parcourir(tmp_path, site, moteur, "a")
        assert faux.demandees and not any(a.endswith("/robots.txt") for a in faux.demandees)  # des pages, pas robots
        assert lectures_de_robots(site) == 1  # le site l'a vu une fois : le lecteur à part l'a lu
        assert all(visiteur == ANONYME for visiteur, chemin, _ in site.journal_visiteurs if chemin == "/robots.txt")


@pytest.mark.parametrize("moteur", ["http", "navigateur", "auto"])
def test_le_cache_evite_toute_lecture_dans_les_24_h_et_sans_cache_relit(tmp_path, moteur):
    with SiteFactice(annonces=6, par_page=3) as site:
        parcourir(tmp_path, site, moteur, "a")
        assert lectures_de_robots(site) == 1
        faux = parcourir(tmp_path, site, moteur, "b")  # une autre passe, un autre dossier : le cache est partagé
        assert lectures_de_robots(site) == 1
        assert not any(a.endswith("/robots.txt") for a in faux.demandees)
        parcourir(tmp_path, site, moteur, "c", sans_cache=True)  # `--sans-cache` : une nouvelle lecture
        assert lectures_de_robots(site) == 2


def vieillir_le_cache(heures: float) -> None:
    """Recule d'autant la date de lecture gardée dans le cache sur disque (le cache de ce test)."""
    for fichier in robots_lecteur.DOSSIER_CACHE.glob("*.json"):
        donnees = json.loads(fichier.read_text(encoding="utf-8"))
        donnees["lu_le"] -= heures * 3600
        fichier.write_text(json.dumps(donnees), encoding="utf-8")


def test_robots_txt_relu_apres_vingt_quatre_heures(tmp_path):
    """Le cache ne sert plus au-delà de 24 h : 1 lecture, 0 dans les 24 h, 1 après."""
    with SiteFactice(annonces=4, par_page=4) as site:
        parcourir(tmp_path, site, "http", "a")
        vieillir_le_cache(23)
        parcourir(tmp_path, site, "http", "b")
        assert lectures_de_robots(site) == 1  # 23 h : encore en cache
        vieillir_le_cache(2)  # 25 h après la première lecture
        parcourir(tmp_path, site, "http", "c")
        assert lectures_de_robots(site) == 2


def test_sans_robots_lit_quand_meme_les_lignes_sitemap_par_le_lecteur_a_part(tmp_path):
    with SiteFactice(annonces=12, par_page=5) as site:
        site.sitemaps_annonces = ["/sm/tout.xml"]
        texte = site.recette_sitemap(
            f"{{site: '{site.racine}', sitemap: robots, type: fiche, filtre: '^/annonces/REF-\\\\d+$'}}"
        )
        faux = Faux("http")
        parcours = Parcours(
            lire_texte(texte), texte, "essai.yaml", faux.moteur, tmp_path / "s", Options(),
            ecran=lambda _m: None, dormir=lambda _s: None, alea=random.Random(1),
        )  # fmt: skip
        assert parcours.lancer().code == 0
        assert lectures_de_robots(site) == 1 and not any(a.endswith("/robots.txt") for a in faux.demandees)
        assert any(a.endswith("/sm/tout.xml") for a in faux.demandees)  # le sitemap annoncé a bien été lu


def test_aucun_cookie_ni_identite_dans_la_lecture_de_robots_txt(tmp_path):
    """Le moteur garde ses cookies (`Cookie: visiteur=ident-x`) : la lecture de robots.txt, elle, n'en porte aucun."""
    with SiteFactice(annonces=4, par_page=4, bannir_apres=50) as site:
        faux = Faux("navigateur")
        ouvrir = faux.moteur.ouvrir

        def ouvrir_avec_cookie():
            ouvrir()
            faux.moteur._session.headers.update({"Cookie": "visiteur=ident-x"})

        faux.moteur.ouvrir = ouvrir_avec_cookie
        texte = site.recette()
        Parcours(
            lire_texte(texte), texte, "essai.yaml", faux.moteur, tmp_path / "k",
            Options(pages_max=2, respecter_robots=True),
            ecran=lambda _m: None, dormir=lambda _s: None, alea=random.Random(1),
        ).lancer()  # fmt: skip
        visiteurs = {v for v, chemin, _ in site.journal_visiteurs if chemin == "/robots.txt"}
        assert visiteurs == {ANONYME}
        assert "ident-x" in {v for v, chemin, _ in site.journal_visiteurs if chemin != "/robots.txt"}  # le moteur, lui
