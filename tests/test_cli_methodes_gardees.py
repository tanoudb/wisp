"""Étape 8 : `wisp "<demande>" <adresse>` repart de la méthode gagnante gardée, après une courte vérification ; si elle
échoue, la réparation puis le plan complet prennent le relais. Vrai moteur, faux site local, aucun réseau extérieur."""

from __future__ import annotations

import json
import socket

import pytest
from banc_methodes import Cas, Serveur, html_ssr, liste_vers_fiches
from banc_perturbations import _renommer_classes

from wisp import cli
from wisp import methodes_gardees as mg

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


def valeurs(lignes):
    return [{k: v for k, v in ligne.items() if not k.startswith("_")} for ligne in lignes]


def lancer(serveur, sortie, *en_plus):
    return cli.main([DEMANDE, f"{serveur.racine}/", "--sortie", str(sortie), *en_plus])


def souvenirs():
    return mg.Memoire(mg.dossier()).lister()


def test_la_deuxieme_commande_repart_de_la_methode_gardee(tmp_path, capsys):
    with Serveur(lambda r: html_ssr(r, 3)) as serveur:
        assert lancer(serveur, tmp_path / "un") == 0
        premiere = capsys.readouterr().out
        requetes_un = len(serveur.requetes)
        assert "Mémoire" in premiere and "rien de gardé" in premiere
        assert [s.methode for s in souvenirs()] == ["M6"]
        avant = valeurs(lignes_de(tmp_path / "un"))

        serveur.requetes.clear()
        assert lancer(serveur, tmp_path / "deux") == 0
        requetes_deux = len(serveur.requetes)
    seconde = capsys.readouterr().out
    assert "vérification passée" in seconde and "profil et essai sautés" in seconde
    assert "[3/6] Profil" not in seconde and "[4/6] Méthodes" not in seconde
    assert requetes_deux < requetes_un
    assert valeurs(lignes_de(tmp_path / "deux")) == avant
    assert souvenirs()[0].passes == 2
    journal = json.loads((tmp_path / "deux" / "essai.json").read_text(encoding="utf-8"))
    assert journal["memoire"]["etat"] == "verification_passee"
    assert journal["memoire"]["gain_requetes"] >= 1 and journal["memoire"]["gain_secondes"] >= 0


def test_une_autre_valeur_de_parametre_garde_la_meme_forme_d_adresse(tmp_path, capsys):
    with Serveur(lambda r: html_ssr(r, 3)) as serveur:
        assert cli.main([DEMANDE, f"{serveur.racine}/?ville=lyon", "--sortie", str(tmp_path / "un")]) == 0
        capsys.readouterr()
        assert cli.main([DEMANDE, f"{serveur.racine}/?ville=paris", "--sortie", str(tmp_path / "deux")]) == 0
    assert "vérification passée" in capsys.readouterr().out
    assert len(souvenirs()) == 1


def test_un_site_qui_change_entre_deux_passes_est_repare_et_les_donnees_restent_justes(tmp_path, capsys):
    with Serveur(lambda r: html_ssr(r, 3)) as serveur:
        assert lancer(serveur, tmp_path / "un") == 0
        avant = valeurs(lignes_de(tmp_path / "un"))
        capsys.readouterr()
        serveur.cas = _renommer_classes(serveur.cas, serveur.racine)
        assert lancer(serveur, tmp_path / "deux") == 0
    sortie = capsys.readouterr().out
    assert "vérification passée" not in sortie
    assert "Mémoire" in sortie and "réparée" in sortie and "réparation :" in sortie
    assert valeurs(lignes_de(tmp_path / "deux")) == avant
    assert souvenirs()[0].passes == 2  # la passe réussie a mis la mémoire à jour (recette réparée)


def test_la_methode_gardee_qui_ne_lit_plus_rien_laisse_la_place_au_plan_complet(tmp_path, capsys):
    with Serveur(lambda r: html_ssr(r, 2)) as serveur:
        assert lancer(serveur, tmp_path / "un") == 0
        capsys.readouterr()
        serveur.cas = liste_vers_fiches(serveur.racine, 6)  # autre structure : liste, puis une fiche par annonce
        code = lancer(serveur, tmp_path / "deux")
    sortie = capsys.readouterr().out
    assert code == 0, sortie
    assert "plan complet" in sortie and "[4/6] Méthodes" in sortie
    assert len(lignes_de(tmp_path / "deux")) == 6
    assert souvenirs()[0].methode == "M9"  # la passe réussie a remplacé la méthode gardée


def test_une_passe_ratee_ne_touche_pas_a_la_memoire(tmp_path, capsys):
    with Serveur(lambda r: html_ssr(r, 2)) as serveur:
        assert lancer(serveur, tmp_path / "un") == 0
        chemin = next(mg.dossier().rglob("*.json"))
        avant = chemin.read_text(encoding="utf-8")
        serveur.cas = Cas("vide", "M6", {})
        assert lancer(serveur, tmp_path / "deux") != 0
    assert chemin.read_text(encoding="utf-8") == avant


def test_sans_memoire_ni_lue_ni_ecrite(tmp_path, capsys):
    with Serveur(lambda r: html_ssr(r, 2)) as serveur:
        assert lancer(serveur, tmp_path / "un", "--sans-memoire") == 0
        assert souvenirs() == []  # pas écrite
        capsys.readouterr()
        assert lancer(serveur, tmp_path / "deux") == 0
        garde = souvenirs()[0].passes
        capsys.readouterr()
        assert lancer(serveur, tmp_path / "trois", "--sans-memoire") == 0  # pas lue
    sortie = capsys.readouterr().out
    assert "[4/6] Méthodes" in sortie and "vérification passée" not in sortie
    assert souvenirs()[0].passes == garde  # pas mise à jour


def test_l_essai_ne_lit_ni_n_ecrit_la_memoire(tmp_path):
    with Serveur(lambda r: html_ssr(r, 2)) as serveur:
        assert lancer(serveur, tmp_path / "un", "--essai") == 0
    assert souvenirs() == []


def test_oublier_un_site_ramene_au_plan_complet(tmp_path, capsys):
    with Serveur(lambda r: html_ssr(r, 2)) as serveur:
        assert lancer(serveur, tmp_path / "un") == 0
        hote = souvenirs()[0].hote
        capsys.readouterr()
        assert cli.main(["memoire", "oublier-methodes", hote]) == 0
        assert "1 méthode" in capsys.readouterr().out
        assert souvenirs() == []
        assert lancer(serveur, tmp_path / "deux") == 0
    assert "[4/6] Méthodes" in capsys.readouterr().out


def test_lister_les_methodes_gardees(tmp_path, capsys):
    with Serveur(lambda r: html_ssr(r, 2)) as serveur:
        assert lancer(serveur, tmp_path / "un") == 0
        capsys.readouterr()
        assert cli.main(["memoire", "methodes"]) == 0
        texte = capsys.readouterr().out
        assert souvenirs()[0].hote in texte and "M6" in texte
        assert cli.main(["memoire", "methodes", "--json"]) == 0
    brut = json.loads(capsys.readouterr().out)
    assert brut[0]["methode"] == "M6" and "recette" not in brut[0]


def test_une_memoire_abimee_est_ignoree_avec_un_avertissement_et_jamais_d_arret(tmp_path, capsys):
    with Serveur(lambda r: html_ssr(r, 2)) as serveur:
        assert lancer(serveur, tmp_path / "un") == 0
        chemin = next(mg.dossier().rglob("*.json"))
        chemin.write_text("{pas du json", encoding="utf-8")
        capsys.readouterr()
        assert lancer(serveur, tmp_path / "deux") == 0
    sortie = capsys.readouterr().out
    assert "ignorée" in sortie and "[4/6] Méthodes" in sortie
    assert souvenirs()[0].methode == "M6"  # la passe réussie a réécrit un fichier lisible


def test_un_dossier_de_memoire_impossible_a_ecrire_n_arrete_rien(tmp_path, monkeypatch, capsys):
    fichier = tmp_path / "pas-un-dossier"
    fichier.write_text("x", encoding="utf-8")
    monkeypatch.setenv("WISP_METHODES", str(fichier))
    with Serveur(lambda r: html_ssr(r, 2)) as serveur:
        assert lancer(serveur, tmp_path / "un") == 0
    assert "pas gardée" in capsys.readouterr().out


def test_la_methode_d_un_site_n_est_jamais_servie_a_un_autre(tmp_path, capsys):
    with Serveur(lambda r: html_ssr(r, 2)) as premier, Serveur(lambda r: html_ssr(r, 2)) as second:
        assert lancer(premier, tmp_path / "un") == 0
        capsys.readouterr()
        assert lancer(second, tmp_path / "deux") == 0
    sortie = capsys.readouterr().out
    assert "vérification passée" not in sortie and "[4/6] Méthodes" in sortie
    assert len({s.hote for s in souvenirs()}) == 2


def test_la_memoire_ne_contourne_pas_la_garde_d_autorisation(tmp_path, monkeypatch, capsys):
    """Une méthode gardée pour un hôte non local, sans autorisation donnée cette fois : refus avant toute page."""
    monkeypatch.setenv("WISP_AUTORISATIONS", str(tmp_path / "absent.yaml"))
    memoire = mg.Memoire(mg.dossier())
    cle = mg.cle_de("http://site-prive.example/annonces", ("titre", "prix:nombre", "ville", "lien:lien"))
    memoire.ecrire(
        cle,
        mg.Souvenir(
            hote=cle.hote, forme=cle.forme, champs=list(cle.champs), collection="annonces", methode="M6",
            adresse="http://site-prive.example/annonces", recette="recette: 1\n",
            signatures={"collection": "annonces", "methode": "M6", "champs": {}},
        ),
    )  # fmt: skip
    code = cli.main([DEMANDE, "http://site-prive.example/annonces", "--sortie", str(tmp_path), "--oui"])
    assert code == 2
    assert "aucune autorisation" in capsys.readouterr().err
    assert not list(tmp_path.glob("passe-*"))


def _citations(racine):
    cartes = "".join(
        f'<div class="quote"><span class="text">Citation numéro {i} de la liste</span>'
        f'<small class="author">Auteur {i % 4}</small>'
        f'<div class="tags"><a class="tag" href="/t/{i}">un{i}</a> '
        f'<a class="tag" href="/t/x{i}">deux{i}</a></div></div>'
        for i in range(1, 11)
    )
    return Cas("citations", "M6", {("GET", "/"): (200, "text/html", f"<html><body>{cartes}</body></html>")})


def test_un_champ_en_liste_ne_fait_pas_echouer_la_verification(tmp_path, capsys):
    """Régression du banc réel : « étiquettes » (plusieurs valeurs par bloc) était jugé cassé à tort, puis retiré."""
    demande = "texte, auteur et etiquettes de chaque citation"
    with Serveur(_citations) as serveur:
        adresse = f"{serveur.racine}/"
        assert cli.main([demande, adresse, "--sortie", str(tmp_path / "un")]) == 0
        capsys.readouterr()
        assert cli.main([demande, adresse, "--sortie", str(tmp_path / "deux")]) == 0
    sortie = capsys.readouterr().out
    assert "vérification passée" in sortie, sortie


def test_un_site_local_n_ecrit_jamais_dans_la_memoire_de_l_utilisateur(tmp_path, monkeypatch):
    """Sans `WISP_METHODES` explicite, un hôte local (banc, faux site, essai) ne garde aucune méthode : la mémoire de
    l'utilisateur (`~/.local/state/wisp/methodes`) ne se remplit pas de `127.0.0.1_<port>` (essais réels du 06/12)."""
    monkeypatch.delenv("WISP_METHODES", raising=False)
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "etat"))
    with Serveur(lambda r: html_ssr(r, 3)) as serveur:
        assert lancer(serveur, tmp_path / "un") == 0
    assert not (tmp_path / "etat").exists(), list((tmp_path / "etat").rglob("*"))


def test_avec_wisp_methodes_explicite_un_site_local_garde_sa_methode(tmp_path):
    with Serveur(lambda r: html_ssr(r, 3)) as serveur:
        assert lancer(serveur, tmp_path / "un") == 0
    assert [s.methode for s in souvenirs()] == ["M6"]  # `WISP_METHODES` posé par conftest : un dossier de test
