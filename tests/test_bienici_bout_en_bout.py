"""Essais réels du 06/12, partie 2 (bienici) : sur un faux site fidèle, à partir de la seule demande, les 5 champs
(titre, prix, surface, ville, lien) sont remplis à 100 %, les liens sont ceux du site (jamais le PDF d'un autre hôte),
et les 3 pages de l'API sont lues (pagination dans le paramètre JSON `filters`)."""

from __future__ import annotations

import contextlib
import json
import socket
from urllib.parse import parse_qsl, urlsplit

import pytest
from banc_bienici import DEMANDE, TOTAL, adresse_api, faux_bienici, faux_bienici_page_unique, faux_bienici_sans_liens
from banc_methodes import Reseau, Serveur
from banc_recettes import lignes_du_fichier

from wisp import cli
from wisp.boucle import Options, Services, lancer
from wisp.robots_lecteur import LecteurRobots


@pytest.fixture(autouse=True)
def seulement_local():
    connecter = socket.socket.connect

    def local(self, adresse, *reste):
        assert str(adresse[0]) in ("127.0.0.1", "::1"), f"connexion hors de la machine : {adresse}"
        return connecter(self, adresse, *reste)

    socket.socket.connect = local
    try:
        yield
    finally:
        socket.socket.connect = connecter


def commande(dossier, *, essai=False, site=faux_bienici):
    with Serveur(site) as serveur:
        reseau = Reseau(serveur)

        @contextlib.contextmanager
        def ouvrir():
            yield Services(
                http=reseau.http,
                acces=reseau.acces(),
                rendu=reseau.rendu,
                observateur=reseau.observateur(),
                lecteur_robots=LecteurRobots(["127.0.0.1"], verifier_tls=False, sans_cache=True),
            )

        def recolter(recette, sortie, pages_max):
            ligne = ["recolte", "lancer", str(recette), "--sortie", str(sortie)]
            if pages_max:
                ligne += ["--pages-max", str(pages_max)]
            return cli.executer(cli.construire_parser().parse_args(ligne), cli.charger())

        try:
            code = lancer(
                DEMANDE,
                f"{serveur.racine}/recherche",
                options=Options(sortie=dossier / "commande", nom="commande", essai=essai),
                permis=lambda _: True,
                ouvrir=ouvrir,
                recolter=recolter,
            )
        finally:
            reseau.fermer()
        return code, serveur


def test_les_cinq_champs_a_100_pour_cent_les_liens_du_site_et_trois_pages(tmp_path):
    code, serveur = commande(tmp_path)
    assert code == 0
    sortie = tmp_path / "commande"
    lignes = lignes_du_fichier(sorted(sortie.glob("passe-*/annonces.jsonl"))[-1])
    assert len(lignes) == TOTAL  # les 3 pages de l'API : 24 + 24 + 13
    for champ in ("titre", "prix", "surface", "ville", "lien"):
        assert all(ligne.get(champ) not in (None, "", []) for ligne in lignes), champ
    hotes = {urlsplit(ligne["lien"]).hostname for ligne in lignes}
    assert hotes == {"127.0.0.1"}, hotes
    assert not any(ligne["lien"].lower().endswith(".pdf") for ligne in lignes)
    assert len({ligne["lien"] for ligne in lignes}) == TOTAL  # un lien par annonce
    offsets = {
        json.loads(dict(parse_qsl(urlsplit(a).query))["filters"])["from"]
        for a in serveur.cas.requetes_vues  # type: ignore[attr-defined]
        if urlsplit(a).path == "/realEstateAds.json"
    }
    assert offsets >= {0, 24, 48}


def test_sans_lien_de_fiche_nulle_part_l_essai_le_dit_et_le_plan_continue(tmp_path, capsys):
    """L'API ne donne que le PDF d'un autre hôte et la page de liste n'a aucun lien : le lien reste vide, jamais un faux
    lien. M1 n'est pas retenue sur ce seul champ : le plan continue aux méthodes suivantes (2.f), et l'arrêt dit la
    cause du lien (2.a), pas « reformule la demande »."""
    code, _ = commande(tmp_path, site=faux_bienici_sans_liens)
    sortie = capsys.readouterr()
    assert code != 0
    texte = sortie.out + sortie.err
    assert "M1 API GET du même hôte : rejetée" in texte or "M1 API GET du même hôte : retenue (meilleure" in texte
    assert (
        "M6 HTML servi en HTTP" in texte and "non essayée" not in texte.split("M6 HTML servi en HTTP")[1].split("\n")[0]
    )
    assert "aucun lien de fiche du site" in texte
    assert not list((tmp_path / "commande").glob("passe-*/annonces.jsonl"))


def test_un_site_a_page_unique_ne_prouve_pas_le_modele_raccourci_et_le_lien_reste_vide(tmp_path, capsys):
    """Partie 2 du tour 3 : les fiches répondent 200 avec la même coquille à n'importe quelle adresse. Le modèle
    raccourci n'est pas prouvé : aucune ligne n'a de faux lien (la recette ne relit pas son lien : 0 %)."""
    code, _ = commande(tmp_path, site=faux_bienici_page_unique)
    sortie = capsys.readouterr()
    assert code != 0
    assert "lien 0%" in sortie.out + sortie.err
    assert not list((tmp_path / "commande").glob("passe-*/annonces.jsonl"))


def test_un_essai_a_100_pour_cent_n_est_jamais_suivi_d_une_recolte_vide(tmp_path):
    """2.b : l'essai juge comme la récolte. Quand il retient une méthode, la récolte garde des lignes."""
    code, _ = commande(tmp_path)
    assert code == 0
    essai = json.loads((tmp_path / "commande" / "essai.json").read_text(encoding="utf-8"))
    assert essai["verdict"] != "BLOQUÉ" and essai["lignes"] > 0


def test_une_recette_dont_toutes_les_lignes_sont_ecartees_est_bloquee_avec_un_code_de_sortie(tmp_path):
    """Le cas du 06/12 : la clé est le PDF d'un autre hôte ; des lignes sont lues, aucune n'est gardée. Verdict
    BLOQUÉ (pas ACCEPTÉ), code de sortie non nul, la cause en une ligne."""
    with Serveur(faux_bienici) as serveur:
        recette = tmp_path / "recette.yaml"
        recette.write_text(
            f"""recette: 1
nom: pdf
hotes: [127.0.0.1]
depart: [{{url: '{adresse_api(serveur.racine)}', type: api}}]
rythme: libre
pages:
  api:
    url: '^/realEstateAds'
    reponse: json
    enregistrements:
      - collection: annonces
        cle: [lien]
        json: {{bloc: reponse, elements: 'realEstateAds[*]'}}
        champs:
          titre: {{json: title}}
          prix: {{json: price}}
          lien: {{json: agencyFeeUrl, lien: true}}
""",
            encoding="utf-8",
        )
        sortie = tmp_path / "sortie"
        code = cli.executer(
            cli.construire_parser().parse_args(["recolte", "lancer", str(recette), "--sortie", str(sortie)]),
            cli.charger(),
        )
    assert code != 0
    rapport = sorted(sortie.glob("passe-*/rapport.md"))[-1].read_text(encoding="utf-8")
    assert "BLOQUÉ" in rapport and "aucune gardée" in rapport and "adresse hors périmètre" in rapport
    assert not list(sortie.glob("passe-*/annonces.jsonl"))
