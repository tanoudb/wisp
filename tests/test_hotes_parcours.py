"""Hôtes par joker dans un parcours (faux moteur, sans réseau) : départ, liens suivis, redirections, sitemap,
`robots.txt` lu par sous-domaine, liens écartés comptés par hôte, option `--hote` gardée à la reprise."""

from __future__ import annotations

import json
import random
from pathlib import Path

import pytest
from faux_robots import lecteur_factice

from wisp import cli
from wisp import parcours as module_parcours
from wisp.cli import moteurs as module_moteurs
from wisp.etat import Etat
from wisp.parcours import Options, Parcours, Reponse
from wisp.recettes import lire_texte

MODELE = """
recette: 1
nom: essai
autorisation: accord écrit de Exemple SA le 01/01/2026
rythme: libre
hotes: {hotes}
depart: [{depart}]
pages:
  liste:
    url: '^/(liste|redirige)$'
    suivre: [{{liens: 'a.f', vers: fiche}}]
  fiche:
    url: '^/f/\\d+$'
    enregistrements:
      - collection: fiches
        cle: [id]
        champs: {{id: {{adresse_page: true}}, titre: h1}}
"""
DEPART_LISTE = "{url: 'http://exemple.fr/liste', type: liste}"
LIENS = (
    "http://www.exemple.fr/f/1",
    "http://livres.exemple.fr/f/2",  # interdite par le robots.txt de livres.exemple.fr
    "http://livres.exemple.fr/f/3",
    "http://autre.fr/f/4",
    "http://autre.fr/f/5",
    "http://malexemple.fr/f/6",
)


def texte_recette(hotes: str, depart: str = DEPART_LISTE) -> str:
    return MODELE.format(hotes=hotes, depart=depart)


class MoteurMultiHotes:
    """Un faux moteur à plusieurs hôtes : une liste qui cite `LIENS`, des fiches, un `robots.txt` par hôte."""

    nom = "factice"

    def __init__(
        self,
        robots: dict[str, str] | None = None,
        redirections: dict[str, str] | None = None,
        liens: tuple[str, ...] = LIENS,
    ) -> None:
        self.liens = liens
        self.robots = robots if robots is not None else {"livres.exemple.fr": "User-agent: *\nDisallow: /f/2\n"}
        self.redirections = redirections or {}
        self.demandees: list[str] = []
        self.sitemaps: dict[str, bytes] = {}
        self.robots_lus: list[str] = []  # lus par le lecteur à part (jamais par ce moteur)
        self.journal: list[str] = []  # l'ordre de tout : « ROBOTS url » (lecteur à part) et les adresses du moteur

    def ouvrir(self) -> None:
        pass

    def fermer(self) -> None:
        pass

    def relire(self):
        return None

    def description(self) -> dict:
        return {"nom": self.nom}

    def lire(self, adresse: str) -> Reponse:
        assert not adresse.endswith("/robots.txt"), "robots.txt ne se lit jamais par le moteur de la récolte"
        self.demandees.append(adresse)
        self.journal.append(adresse)
        if adresse in self.redirections:
            return Reponse(301, adresse, "", 1.0, location=self.redirections[adresse])
        if adresse.endswith("/sitemap.xml"):
            return Reponse(200, adresse, self.sitemaps[adresse].decode(), 1.0, corps=self.sitemaps[adresse])
        if "/f/" in adresse:
            return Reponse(200, adresse, "<html><body><h1>Titre</h1></body></html>", 1.0)
        liens = "".join(f'<a class="f" href="{lien}">x</a>' for lien in self.liens)
        return Reponse(200, adresse, f"<html><body>{liens}</body></html>", 1.0)

    def lire_borne(self, adresse: str, octets: int) -> Reponse:
        return self.lire(adresse)


def lecteur_du(moteur: MoteurMultiHotes, hotes: list[str], dossier: Path):
    """Le lecteur de robots.txt (faux réseau) qui sert les `robots` du faux moteur, en notant l'ordre des lectures."""

    class Journal(list):
        def append(self, url):
            super().append(url)
            moteur.robots_lus.append(url)
            moteur.journal.append(f"ROBOTS {url}")

    return lecteur_factice(hotes, moteur.robots, dossier, Journal())


def parcourir(tmp_path: Path, texte: str, moteur: MoteurMultiHotes, options: Options | None = None):
    ecran: list[str] = []
    parcours = Parcours(
        lire_texte(texte),
        texte,
        "essai.yaml",
        moteur,
        tmp_path / "recolte",
        options or Options(respecter_robots=True),
        ecran=ecran.append,
        dormir=lambda _s: None,
        alea=random.Random(1),
        lecteur_robots=lecteur_du(moteur, lire_texte(texte).hotes, tmp_path),
    )
    return parcours.lancer(), ecran


def adresses_lues(moteur: MoteurMultiHotes) -> list[str]:
    return [a for a in moteur.demandees if not a.endswith("/robots.txt")]


def donnees_de_la_recolte(tmp_path: Path, passe: int = 1) -> tuple[dict, dict]:
    etat = Etat(tmp_path / "recolte" / "etat.sqlite3")
    try:
        return etat.compteurs(passe), etat.hors_site_par_hote(passe)
    finally:
        etat.fermer()


# ── Joker : les sous-domaines sont lus, le reste est écarté et compté par hôte ──


def test_un_joker_fait_lire_les_sous_domaines_et_ecarte_les_autres_hotes(tmp_path):
    moteur = MoteurMultiHotes()
    bilan, ecran = parcourir(tmp_path, texte_recette('[exemple.fr, "*.exemple.fr"]'), moteur)
    assert bilan.code == 0
    assert adresses_lues(moteur) == [
        "http://exemple.fr/liste",
        "http://www.exemple.fr/f/1",
        "http://livres.exemple.fr/f/3",  # f/2 : interdite par le robots.txt de livres.exemple.fr
    ]
    compteurs, par_hote = donnees_de_la_recolte(tmp_path)
    assert compteurs["faites"] == 3 and compteurs["interdites_robots"] == 1 and compteurs["hors_site"] == 3
    assert par_hote == {
        "total": 3,
        "hotes": [{"hote": "autre.fr", "nb": 2}, {"hote": "malexemple.fr", "nb": 1}],
        "autres": 0,
    }
    assert bilan.resume["hors_site_hotes"] == par_hote
    assert any("2 vers autre.fr : ajoutez --hote autre.fr" in ligne for ligne in ecran)


def test_chaque_sous_domaine_a_son_robots_txt_lu_avant_sa_premiere_page(tmp_path):
    moteur = MoteurMultiHotes()
    bilan, _ = parcourir(tmp_path, texte_recette('[exemple.fr, "*.exemple.fr"]'), moteur)
    assert list(bilan.resume["robots_origines"]) == [  # le compte rendu garde le robots.txt de chaque hôte lu
        "http://exemple.fr",
        "http://www.exemple.fr",
        "http://livres.exemple.fr",
    ]
    assert moteur.robots_lus == [
        "http://exemple.fr/robots.txt",
        "http://www.exemple.fr/robots.txt",
        "http://livres.exemple.fr/robots.txt",
    ]  # une fois chacun, jamais celui de autre.fr ni de malexemple.fr ; le moteur n'en a demandé aucun
    for hote in ("exemple.fr", "www.exemple.fr", "livres.exemple.fr"):
        premiere_page = next(
            i for i, a in enumerate(moteur.journal) if not a.startswith("ROBOTS ") and a.split("/")[2] == hote
        )
        assert (
            f"ROBOTS http://{hote}/robots.txt" in moteur.journal[:premiere_page]
        )  # lu AVANT la première page de l'hôte


def test_le_robots_txt_d_un_sous_domaine_est_respecte(tmp_path):
    moteur = MoteurMultiHotes(robots={"livres.exemple.fr": "User-agent: *\nDisallow: /\n"})
    parcourir(tmp_path, texte_recette('[exemple.fr, "*.exemple.fr"]'), moteur)
    assert "http://www.exemple.fr/f/1" in moteur.demandees
    assert not any(a.startswith("http://livres.exemple.fr/f/") for a in moteur.demandees)
    compteurs, _ = donnees_de_la_recolte(tmp_path)
    assert compteurs["interdites_robots"] == 2


def test_sans_joker_les_sous_domaines_sont_ecartes_et_la_phrase_a_copier_est_donnee(tmp_path):
    moteur = MoteurMultiHotes()
    bilan, ecran = parcourir(tmp_path, texte_recette("[exemple.fr]"), moteur)
    assert bilan.code == 0 and adresses_lues(moteur) == ["http://exemple.fr/liste"]
    compteurs, par_hote = donnees_de_la_recolte(tmp_path)
    assert compteurs["hors_site"] == 6
    assert par_hote["hotes"] == [  # les plus nombreux d'abord, puis par nom
        {"hote": "autre.fr", "nb": 2},
        {"hote": "livres.exemple.fr", "nb": 2},
        {"hote": "malexemple.fr", "nb": 1},
        {"hote": "www.exemple.fr", "nb": 1},
    ]
    assert any("ajoutez --hote www.exemple.fr" in ligne for ligne in ecran)
    assert any("ajoutez --hote livres.exemple.fr" in ligne for ligne in ecran)


def test_seuls_les_cinq_premiers_hotes_ecartes_sont_nommes(tmp_path):
    moteur = MoteurMultiHotes(liens=tuple(f"http://site{i}.fr/f/{i}" for i in range(8)))
    parcourir(tmp_path, texte_recette("[exemple.fr]"), moteur)
    _, par_hote = donnees_de_la_recolte(tmp_path)
    assert par_hote["total"] == 8 and len(par_hote["hotes"]) == 5 and par_hote["autres"] == 3


# ── Redirections ────────────────────────────────────────────────────────


def test_une_redirection_vers_un_sous_domaine_reconnu_est_suivie(tmp_path):
    moteur = MoteurMultiHotes(redirections={"http://exemple.fr/liste": "http://www.exemple.fr/liste"})
    bilan, _ = parcourir(tmp_path, texte_recette('[exemple.fr, "*.exemple.fr"]'), moteur)
    assert bilan.code == 0 and "http://www.exemple.fr/liste" in moteur.demandees


def test_une_redirection_vers_un_hote_non_reconnu_arrete_la_passe(tmp_path):
    for cible in ("http://malexemple.fr/liste", "http://exemple.fr.pirate.com/liste", "http://autre.fr/liste"):
        moteur = MoteurMultiHotes(redirections={"http://exemple.fr/liste": cible})
        bilan, _ = parcourir(tmp_path / cible.split("/")[2], texte_recette('[exemple.fr, "*.exemple.fr"]'), moteur)
        assert bilan.code == 3 and bilan.arret["signe"] == "hors_site"
        assert cible not in moteur.demandees  # jamais demandée


def test_sans_joker_la_redirection_vers_www_est_refusee(tmp_path):
    moteur = MoteurMultiHotes(redirections={"http://exemple.fr/liste": "http://www.exemple.fr/liste"})
    bilan, _ = parcourir(tmp_path, texte_recette("[exemple.fr]"), moteur)
    assert bilan.code == 3 and bilan.arret["signe"] == "hors_site"


# ── Sitemap ─────────────────────────────────────────────────────────────


def test_un_sitemap_garde_les_sous_domaines_reconnus_et_compte_les_autres_par_hote(tmp_path):
    corps = (
        b'<?xml version="1.0"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
        b"<url><loc>http://www.exemple.fr/f/1</loc></url>"
        b"<url><loc>http://autre.fr/f/9</loc></url>"
        b"<url><loc>http://autre.fr/f/8</loc></url></urlset>"
    )
    moteur = MoteurMultiHotes()
    moteur.sitemaps["http://exemple.fr/sitemap.xml"] = corps
    texte = texte_recette('[exemple.fr, "*.exemple.fr"]', "{sitemap: 'http://exemple.fr/sitemap.xml', type: fiche}")
    bilan, _ = parcourir(tmp_path, texte, moteur)
    assert bilan.code == 0 and "http://www.exemple.fr/f/1" in moteur.demandees
    assert not any("autre.fr/f" in a for a in moteur.demandees)
    _, par_hote = donnees_de_la_recolte(tmp_path)
    assert par_hote["hotes"] == [{"hote": "autre.fr", "nb": 2}]


# ── Départ ──────────────────────────────────────────────────────────────


def test_un_depart_sur_un_sous_domaine_est_dans_le_perimetre_du_joker(tmp_path):
    texte = texte_recette('["*.exemple.fr"]', "{url: 'http://www.exemple.fr/liste', type: liste}")
    moteur = MoteurMultiHotes()
    bilan, _ = parcourir(tmp_path, texte, moteur)
    assert bilan.code == 0 and adresses_lues(moteur)[0] == "http://www.exemple.fr/liste"


# ── `--hote` : ligne de commande, état, reprise ─────────────────────────


@pytest.fixture
def commande(tmp_path, monkeypatch):
    """`wisp recolte …` avec un faux moteur : rend (lancer, moteurs construits, recette)."""
    moteurs: list[MoteurMultiHotes] = []
    recettes_vues: list[list[str]] = []

    def faux_moteur(nom, recette, reglages, identite=None, defis=None, rapide_prete=None):
        recettes_vues.append(list(recette.hotes))
        moteur = MoteurMultiHotes()
        moteurs.append(moteur)
        return moteur

    monkeypatch.setattr(module_moteurs, "construire_moteur", faux_moteur)

    # le lecteur de robots.txt de la commande : faux réseau, mêmes règles que `MoteurMultiHotes()`
    def faux_lecteur(recette, **_):
        return lecteur_factice(recette.hotes, MoteurMultiHotes().robots, tmp_path)

    # le lecteur de robots.txt de la commande (`cli.moteurs`), de l'essai d'une page (`parcours.essai`) et du
    # parcours lui-même (`parcours.gardes`, `_lecteur_robots`) : chaque module lit le nom de son propre global
    monkeypatch.setattr(module_moteurs, "lecteur_de_recette", faux_lecteur)
    monkeypatch.setattr(module_parcours.essai, "lecteur_de_recette", faux_lecteur)
    monkeypatch.setattr(module_parcours.gardes, "lecteur_de_recette", faux_lecteur)
    chemin = tmp_path / "recette.yaml"
    chemin.write_text(texte_recette("[exemple.fr]"), encoding="utf-8")

    def lancer(*args: str) -> int:
        return cli.main(["recolte", *args, *(["--robots"] if args[0] in ("lancer", "essayer") else [])])

    return lancer, moteurs, recettes_vues, chemin, str(tmp_path / "sortie")


def test_hote_ajoute_des_hotes_sans_toucher_au_fichier(commande, capsys):
    lancer, moteurs, vues, chemin, sortie = commande
    avant = chemin.read_text(encoding="utf-8")
    code = lancer("lancer", str(chemin), "--sortie", sortie, "--hote", "www.exemple.fr", "--hote", "*.exemple.fr")
    assert code == 0
    assert vues == [["exemple.fr", "www.exemple.fr", "*.exemple.fr"]]
    assert chemin.read_text(encoding="utf-8") == avant  # le fichier de la recette n'a pas changé
    lues = moteurs[0].demandees
    assert "http://www.exemple.fr/f/1" in lues and "http://livres.exemple.fr/f/3" in lues
    assert "autre.fr" in capsys.readouterr().out  # écartés : nommés, avec la phrase à copier


def test_hote_est_garde_dans_l_etat_et_la_reprise_garde_le_meme_perimetre(commande, capsys):
    lancer, moteurs, vues, chemin, sortie = commande
    assert lancer("lancer", str(chemin), "--sortie", sortie, "--hote", "*.exemple.fr", "--pages-max", "1") == 0
    capsys.readouterr()
    assert lancer("reprendre", "essai", "--sortie", sortie) == 0
    sortie_texte = capsys.readouterr().out
    assert vues[1] == ["exemple.fr", "*.exemple.fr"]  # la reprise reconstruit le même périmètre
    assert "ajoutés par --hote" in sortie_texte or "plus ceux de --hote" in sortie_texte
    assert "*.exemple.fr" in sortie_texte
    assert "http://www.exemple.fr/f/1" in moteurs[1].demandees  # lu par la reprise, sans que `--hote` soit répété


def test_hote_a_la_reprise_ajoute_un_hote_et_garde_les_precedents(commande):
    lancer, moteurs, vues, chemin, sortie = commande
    assert lancer("lancer", str(chemin), "--sortie", sortie, "--hote", "www.exemple.fr", "--pages-max", "1") == 0
    assert lancer("reprendre", "essai", "--sortie", sortie, "--hote", "livres.exemple.fr") == 0
    assert vues[1] == ["exemple.fr", "www.exemple.fr", "livres.exemple.fr"]
    # une troisième reprise (rien à reprendre) n'y change rien ; l'état garde les deux ajouts
    etat = Etat(Path(sortie) / "etat.sqlite3")
    try:
        assert etat.derniere_passe()["options"]["hotes_en_plus"] == ["www.exemple.fr", "livres.exemple.fr"]
    finally:
        etat.fermer()


def test_etat_montre_les_hotes_en_plus_et_les_liens_ecartes_par_hote(commande, capsys):
    lancer, _, _, chemin, sortie = commande
    assert lancer("lancer", str(chemin), "--sortie", sortie, "--hote", "www.exemple.fr") == 0
    capsys.readouterr()
    assert lancer("etat", "essai", "--sortie", sortie) == 0
    texte = capsys.readouterr().out
    assert "hôtes ajoutés par --hote : www.exemple.fr" in texte
    assert "ajoutez --hote livres.exemple.fr" in texte and "ajoutez --hote autre.fr" in texte
    assert lancer("etat", "essai", "--sortie", sortie, "--json") == 0
    donnees = json.loads(capsys.readouterr().out)
    assert donnees["hotes_en_plus"] == ["www.exemple.fr"]
    assert donnees["hors_site_hotes"]["total"] == 5  # livres x2, autre x2, malexemple x1
    assert {"hote": "autre.fr", "nb": 2} in donnees["hors_site_hotes"]["hotes"]


def test_hote_refuse_un_joker_trop_large_avant_toute_requete(commande, capsys):
    lancer, moteurs, _, chemin, sortie = commande
    for mauvais in ("*", "*.fr", "*.co.uk", "*.github.io"):
        assert lancer("lancer", str(chemin), "--sortie", sortie, "--hote", mauvais) == 2
        assert "--hote" in capsys.readouterr().err
    assert lancer("essayer", str(chemin), "http://exemple.fr/liste", "--hote", "*.fr") == 2
    assert moteurs == []  # aucun moteur construit : refus avant toute requête


def test_hote_sur_essayer_elargit_le_perimetre_de_la_commande(commande, capsys):
    lancer, moteurs, vues, chemin, _ = commande
    assert lancer("essayer", str(chemin), "http://exemple.fr/liste", "--hote", "*.exemple.fr") == 0
    assert vues == [["exemple.fr", "*.exemple.fr"]]
    sortie = capsys.readouterr().out
    assert "http://www.exemple.fr/f/1" in sortie and "http://autre.fr/f/4" not in sortie
