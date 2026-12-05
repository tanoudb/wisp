"""`wisp recette proposer` de bout en bout : le faux site local (127.0.0.1) et un faux modèle (`faux_llm.py`)."""

from __future__ import annotations

import json

import pytest
from faux_llm import FauxLLM
from site_factice import SiteFactice

from wisp import cli
from wisp.recettes import lire


@pytest.fixture
def site():
    with SiteFactice(annonces=12, par_page=5) as s:
        yield s


def champ(nom: str, css: str, **plus) -> dict:
    base = {
        "nom": nom,
        "css": css,
        "attribut": "",
        "format": "texte",
        "decimale": "virgule",
        "motif": "",
        "correspondance": "",
        "tous": False,
    }
    return {**base, **plus}


def reponse_du_site() -> str:
    """Ce qu'un bon modèle écrirait pour le faux site : la liste ne sert qu'aux liens, les données sont sur la fiche."""
    return json.dumps(
        {
            "liste": {
                "motif_adresse": r"^/annonces\?page=\d+$",
                "requis": ".fiche",
                "collection": "rien",
                "cle": [],
                "champs": [],
                "bloc": "",
                "liens_fiche": "a.fiche",
                "lien_suivant": "a.suivante",
            },
            "fiche": {
                "motif_adresse": r"^/annonces/REF-\d+$",
                "requis": ".annonce",
                "collection": "annonces",
                "cle": ["reference"],
                "champs": [
                    champ("reference", ".ref"),
                    champ("titre", ".titre"),
                    champ("ville", ".ville"),
                    champ("prix", ".prix", format="entier"),
                    champ("surface_m2", ".surface", format="entier"),
                ],
            },
        }
    )


def lancer(site: SiteFactice, llm: FauxLLM, sortie, *options: str) -> int:
    return cli.main(
        [
            "recette",
            "proposer",
            f"{site.racine}/annonces?page=1",
            "--fiche",
            f"{site.racine}/annonces/REF-001",
            "--sortie",
            str(sortie),
            "--point",
            llm.point,
            "--robots",
            *options,
        ]
    )


def test_proposer_ecrit_un_brouillon_et_montre_ce_que_essayer_en_tire(site, tmp_path, capsys):
    sortie = tmp_path / "brouillon.yaml"
    with FauxLLM([reponse_du_site()]) as llm:
        code = lancer(site, llm, sortie)
    assert code == 0
    recette = lire(sortie)  # le fichier écrit est une recette que Wisp accepte
    assert recette.hotes == ["127.0.0.1"] and list(recette.pages) == ["liste", "fiche"]
    texte = sortie.read_text(encoding="utf-8")
    assert texte.startswith("# BROUILLON") and "À REMPLIR" in texte
    affichage = capsys.readouterr().out
    assert "Brouillon écrit" in affichage and "1 appel(s)" in affichage
    assert "Enregistrements (1)" in affichage and "'REF-001'" in affichage and "prix: 107500" in affichage
    assert "Liens à suivre (6)" in affichage  # 5 fiches et la page suivante
    assert len(llm.requetes) == 1  # un appel par site
    assert site.requetes == ["/robots.txt", "/annonces?page=1", "/annonces/REF-001"]  # 2 pages et robots.txt


def test_proposer_une_liste_seule(site, tmp_path, capsys):
    liste = {
        "liste": {
            "motif_adresse": r"^/annonces\?page=\d+$",
            "requis": ".fiche",
            "collection": "liens",
            "cle": ["titre"],
            "champs": [champ("titre", "a.fiche"), champ("lien", "a.fiche", attribut="href")],
            "bloc": "li",
            "liens_fiche": "",
            "lien_suivant": "a.suivante",
        }
    }
    with FauxLLM([json.dumps(liste)]) as llm:
        code = cli.main(
            [
                "recette",
                "proposer",
                f"{site.racine}/annonces?page=1",
                "--sortie",
                str(tmp_path / "liste.yaml"),
                "--point",
                llm.point,
                "--robots",
            ]
        )
    assert code == 0
    assert "Enregistrements (5)" in capsys.readouterr().out
    assert site.requetes == ["/robots.txt", "/annonces?page=1"]


def test_un_serveur_de_modele_hors_de_la_machine_est_refuse_avant_toute_requete(site, tmp_path, capsys):
    code = cli.main(
        [
            "recette",
            "proposer",
            f"{site.racine}/annonces?page=1",
            "--sortie",
            str(tmp_path / "x.yaml"),
            "--point",
            "https://api.example.com/v1",
        ]
    )
    assert code == 2 and "n'est pas local" in capsys.readouterr().err
    assert site.requetes == [] and not (tmp_path / "x.yaml").exists()


def test_robots_txt_interdit_aucun_appel_au_modele(tmp_path, capsys):
    with SiteFactice(robots="User-agent: *\nDisallow: /annonces\n") as site, FauxLLM([reponse_du_site()]) as llm:
        code = lancer(site, llm, tmp_path / "x.yaml")
    assert code == 2 and "robots.txt" in capsys.readouterr().err
    assert llm.requetes == []


def test_un_fichier_existant_n_est_pas_ecrase_sans_demande(site, tmp_path, capsys):
    sortie = tmp_path / "deja.yaml"
    sortie.write_text("# mon brouillon relu à la main\n", encoding="utf-8")
    with FauxLLM([reponse_du_site(), reponse_du_site()]) as llm:
        assert lancer(site, llm, sortie) == 2
        assert sortie.read_text(encoding="utf-8").startswith("# mon brouillon")
        assert llm.requetes == [] and "--ecraser" in capsys.readouterr().err
        assert lancer(site, llm, sortie, "--ecraser") == 0
    assert sortie.read_text(encoding="utf-8").startswith("# BROUILLON")


def test_deux_reponses_refusees_aucun_fichier_code_1(site, tmp_path, capsys):
    with FauxLLM(["", "{}"]) as llm:
        code = lancer(site, llm, tmp_path / "x.yaml")
    assert code == 1 and "Aucun brouillon" in capsys.readouterr().err
    assert not (tmp_path / "x.yaml").exists() and len(llm.requetes) == 2


def test_modele_arrete_message_clair_code_1(site, tmp_path, capsys):
    code = cli.main(
        [
            "recette",
            "proposer",
            f"{site.racine}/annonces?page=1",
            "--sortie",
            str(tmp_path / "x.yaml"),
            "--point",
            "http://127.0.0.1:9/v1",
        ]
    )
    assert code == 1 and "injoignable" in capsys.readouterr().err


def test_une_fiche_d_un_autre_hote_est_refusee(site, tmp_path, capsys):
    code = cli.main(
        [
            "recette",
            "proposer",
            f"{site.racine}/annonces?page=1",
            "--fiche",
            "https://autre.example/annonces/REF-001",
            "--sortie",
            str(tmp_path / "x.yaml"),
        ]
    )
    assert code == 2 and "même hôte" in capsys.readouterr().err
    assert site.requetes == []


def test_hote_permet_une_fiche_sur_un_autre_hote_sans_changer_les_hotes_du_brouillon(site, tmp_path, capsys):
    """`localhost` joint le même faux site que `127.0.0.1` : c'est « un autre hôte » pour Wisp. Le brouillon garde ses
    hôtes calculés ; chaque hôte lu a son propre robots.txt lu."""
    sortie = tmp_path / "brouillon.yaml"
    fiche = site.racine.replace("127.0.0.1", "localhost") + "/annonces/REF-001"
    with FauxLLM([reponse_du_site()]) as llm:
        code = cli.main(
            [
                "recette", "proposer", f"{site.racine}/annonces?page=1", "--fiche", fiche,
                "--hote", "localhost", "--sortie", str(sortie), "--point", llm.point, "--robots",
            ]
        )  # fmt: skip
    assert code == 0
    assert lire(sortie).hotes == ["127.0.0.1"]  # `--hote` ne touche pas au fichier
    # les deux robots.txt (un par hôte) d'abord, par le lecteur à part ; puis les pages, par le moteur
    assert site.requetes == ["/robots.txt", "/robots.txt", "/annonces?page=1", "/annonces/REF-001"]


def test_hote_trop_large_est_refuse_par_proposer(site, tmp_path, capsys):
    with FauxLLM([reponse_du_site()]) as llm:
        code = lancer(site, llm, tmp_path / "x.yaml", "--hote", "*.co.uk")
    assert code == 2 and "--hote" in capsys.readouterr().err
    assert site.requetes == [] and llm.requetes == []
