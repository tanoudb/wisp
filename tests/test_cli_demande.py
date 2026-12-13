"""Étape 3, partie 3 : la commande `wisp "<demande>" <adresse>` de bout en bout, sur des sites factices locaux.

Profil, plan, essai, recette, récolte, contrôle de qualité, exports : le vrai moteur lit un faux site. Les refus (garde,
demande ambiguë) viennent avant toute page. Aucun réseau hors de la machine."""

from __future__ import annotations

import dataclasses
import json
import socket

import pytest
from banc_methodes import Serveur, html_js, html_ssr, liste_vers_fiches, sitemap

from wisp import cli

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


def lignes_de(sortie):
    fichiers = sorted(sortie.glob("passe-*/annonces.jsonl"))
    assert fichiers, list(sortie.rglob("*"))
    return [json.loads(ligne) for ligne in fichiers[-1].read_text(encoding="utf-8").splitlines() if ligne.strip()]


def test_de_la_demande_aux_exports_sur_un_site_html(tmp_path, capsys):
    with Serveur(lambda r: html_ssr(r, 3)) as serveur:
        code = cli.main([DEMANDE, f"{serveur.racine}/", "--sortie", str(tmp_path)])
    sortie = capsys.readouterr().out
    assert code == 0, sortie
    for repere in ("[1/6] Cible", "[2/6] Demande", "[3/6] Profil", "[4/6] Méthodes", "[5/6] Recette", "[6/6] Récolte"):
        assert repere in sortie, sortie
    assert "4 champs : titre (texte), prix (nombre), ville (texte), lien (adresse)" in sortie
    assert "M6" in sortie and "retenue" in sortie
    assert "Qualité" in sortie and "ACCEPTÉ" in sortie
    assert (tmp_path / "recette.yaml").is_file() and (tmp_path / "essai.json").is_file()
    lignes = lignes_de(tmp_path)
    assert len(lignes) == 18
    assert {"titre", "prix", "ville", "lien"} <= set(lignes[0])
    passe = sorted(tmp_path.glob("passe-*"))[-1]
    assert (passe / "annonces.csv").is_file() and (passe / "rapport.md").is_file()
    assert "annonces.csv" in sortie and "rapport.md" in sortie


def test_la_recette_ecrite_est_une_recette_de_recolte_relisible(tmp_path):
    from wisp.recettes import lire

    with Serveur(lambda r: html_ssr(r, 1)) as serveur:
        assert cli.main([DEMANDE, f"{serveur.racine}/", "--sortie", str(tmp_path), "--essai"]) == 0
    recette = lire(tmp_path / "recette.yaml")
    assert recette.nom == "127-0-0-1" and "annonces" in {
        r.collection for p in recette.pages.values() for r in p.enregistrements
    }


def test_le_mode_essai_s_arrete_a_la_recette_et_aux_5_premieres_lignes(tmp_path, capsys):
    with Serveur(sitemap_urlset) as serveur:
        code = cli.main([DEMANDE, f"{serveur.racine}/", "--sortie", str(tmp_path), "--essai"])
        fiches_lues = [c for m, c in serveur.requetes if c.startswith("/fiche/")]
    sortie = capsys.readouterr().out
    assert code == 0, sortie
    assert (tmp_path / "recette.yaml").is_file()
    assert "Essai : 5 premières lignes" in sortie
    assert sum(1 for ligne in sortie.splitlines() if "Maison" in ligne) == 5
    assert not list(tmp_path.glob("passe-*")), "le mode essai n'écrit pas la récolte complète"
    assert len(lignes_de(tmp_path / "essai")) <= 5
    assert "[6/6]" not in sortie
    assert fiches_lues  # des fiches ont bien été lues, mais pas les 10 pour la récolte complète : l'essai s'arrête


def sitemap_urlset(racine):
    return sitemap(racine, False)


def test_une_demande_ambigue_est_refusee_avant_toute_page(tmp_path, capsys):
    with Serveur(lambda r: html_ssr(r, 1)) as serveur:
        code = cli.main(["prix, adresse et ville", f"{serveur.racine}/", "--sortie", str(tmp_path)])
        requetes = list(serveur.requetes)
    erreur = capsys.readouterr().err
    assert code == 2 and "adresse" in erreur and "adresse web" in erreur and "adresse postale" in erreur
    assert requetes == []


def test_une_demande_vide_est_refusee(tmp_path, capsys):
    assert cli.main(["de chaque annonce", "http://127.0.0.1:9/", "--sortie", str(tmp_path)]) == 2
    assert "aucun champ" in capsys.readouterr().err


def test_robots_txt_interdit_arrete_avant_toute_page(tmp_path, capsys):
    def ferme(racine):
        return dataclasses.replace(html_ssr(racine, 1), robots="User-agent: *\nDisallow: /\n")

    with Serveur(ferme) as serveur:
        code = cli.main([DEMANDE, f"{serveur.racine}/", "--sortie", str(tmp_path), "--robots"])
        requetes = list(serveur.requetes)
    assert code == 2 and "robots.txt interdit" in capsys.readouterr().err
    assert {c for _, c in requetes} <= {"/robots.txt"}, requetes
    assert not (tmp_path / "recette.yaml").exists()


def test_un_hote_distant_sans_autorisation_est_refuse_sans_reseau(tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("WISP_AUTORISATIONS", str(tmp_path / "vide.yaml"))  # aucun registre
    exp = tmp_path / "exp.yaml"  # le registre des expériences ne donne pas le droit de récolter
    exp.write_text("sites:\n  - hote: exemple.fr\n    autorisation: accord\n", encoding="utf-8")
    monkeypatch.setenv("WISP_EXPERIENCES", str(exp))
    code = cli.main([DEMANDE, "https://exemple.fr/annonces", "--sortie", str(tmp_path / "s"), "--oui"])
    erreur = capsys.readouterr().err
    assert code == 2 and "exemple.fr" in erreur and "autorisation" in erreur and "--autorisation" in erreur


def test_un_hote_du_registre_passe_la_garde(tmp_path, capsys, monkeypatch):
    """L'hôte est au registre : la garde passe, la commande va jusqu'à robots.txt (que la machine coupée refuse)."""
    registre = tmp_path / "registre.yaml"
    registre.write_text(
        "sites:\n  - hote: exemple.fr\n    autorisation: accord écrit du 12/11/2026\n", encoding="utf-8"
    )
    monkeypatch.setenv("WISP_AUTORISATIONS", str(registre))
    code = cli.main([DEMANDE, "https://exemple.fr/annonces", "--sortie", str(tmp_path / "s"), "--oui"])
    erreur = capsys.readouterr().err
    assert "autorisation" not in erreur.lower() or "enregistrée" in erreur.lower()
    assert code != 0  # le réseau est coupé : robots.txt de exemple.fr ne se lit pas


def test_une_page_ecrite_par_javascript_sans_navigateur_arrete_et_dit_comment_faire(tmp_path, capsys):
    with Serveur(lambda r: html_js(r, 1)) as serveur:
        code = cli.main([DEMANDE, f"{serveur.racine}/", "--sortie", str(tmp_path)])
    sortie = capsys.readouterr()
    assert code == 1
    assert "M7" in sortie.out and "--navigateur" in sortie.err + sortie.out
    assert not (tmp_path / "recette.yaml").exists() and not list(tmp_path.glob("passe-*"))


def test_liste_puis_fiches_donne_une_recette_a_deux_niveaux(tmp_path, capsys):
    with Serveur(lambda r: liste_vers_fiches(r, 8)) as serveur:
        code = cli.main([DEMANDE, f"{serveur.racine}/", "--sortie", str(tmp_path)])
    sortie = capsys.readouterr().out
    assert code == 0 and "M9" in sortie
    assert (
        "type: fiche" not in (tmp_path / "recette.yaml").read_text()
        and "fiche:" in (tmp_path / "recette.yaml").read_text()
    )
    assert len((tmp_path / "passe-001" / "annonces.jsonl").read_text().splitlines()) == 8


def test_aucune_methode_ne_donne_les_champs_arrete_sans_recolter(tmp_path, capsys):
    with Serveur(lambda r: html_ssr(r, 1)) as serveur:
        code = cli.main(
            ["orientation, exposition et lien de chaque annonce", f"{serveur.racine}/", "--sortie", str(tmp_path)]
        )
    sortie = capsys.readouterr()
    assert code == 1
    assert "aucune méthode" in (sortie.out + sortie.err).lower() or "seuil" in (sortie.out + sortie.err).lower()
    assert not list(tmp_path.glob("passe-*"))


def test_un_mot_inconnu_est_dit_mais_ne_bloque_pas(tmp_path, capsys):
    with Serveur(lambda r: html_ssr(r, 1)) as serveur:
        cli.main([f"{DEMANDE}, orientation (facultatif)", f"{serveur.racine}/", "--sortie", str(tmp_path), "--essai"])
    sortie = capsys.readouterr().out
    assert "orientation" in sortie and "vocabulaire" in sortie


def test_l_aide_de_la_commande_principale_cite_la_demande(capsys):
    with pytest.raises(SystemExit):
        cli.main(["--help"])
    aide = capsys.readouterr().out
    assert 'wisp "<demande>" <adresse>' in aide


def test_la_liste_des_groupes_est_celle_du_parser():
    """Un premier mot qui n'est pas un groupe est une demande : la liste doit suivre le parser."""
    parser = cli.construire_parser()
    action = next(a for a in parser._actions if getattr(a, "choices", None) and "profiler" in a.choices)
    assert set(cli.GROUPES) == set(action.choices)


def test_le_journal_de_la_commande_dit_la_methode_le_verdict_et_le_temps(tmp_path):
    with Serveur(lambda r: html_ssr(r, 1)) as serveur:
        assert cli.main([DEMANDE, f"{serveur.racine}/", "--sortie", str(tmp_path)]) == 0
    journal = json.loads((tmp_path / "essai.json").read_text(encoding="utf-8"))
    assert journal["methode"] == "M6" and journal["verdict"] == "ACCEPTÉ" and journal["lignes"] == 12
    assert journal["secondes"] >= journal["secondes_recolte"] >= 0
    assert journal["champs"] == "titre,prix:nombre,ville,lien:lien"


def test_le_drapeau_multi_source_active_l_option_de_la_boucle():
    parser = cli.construire_parser_demande()
    assert parser.parse_args([DEMANDE, "http://127.0.0.1/"]).multi_source is False
    assert parser.parse_args([DEMANDE, "http://127.0.0.1/", "--multi-source"]).multi_source is True
