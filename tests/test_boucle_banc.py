"""Étape 3, banc de la commande entière : pour chacun des 10 sites factices de M1, M2, M4, M5 et M6, `boucle.lancer`
(garde, demande, profil, plan, essai, recette, récolte, qualité, exports) donne en sortie les mêmes lignes que la
recette écrite à la main. Le « navigateur » et l'« observateur » sont ceux du banc de l'étape 2 (pas de vrai Chrome).
Le résultat chiffré s'affiche : `uv run python -m pytest tests/test_boucle_banc.py -q -s`."""

from __future__ import annotations

import contextlib
import json
import socket
import statistics

import pytest
from banc_methodes import CHAMPS, Reseau, Serveur
from banc_recettes import DEMANDE, cas_fabriques, lignes_du_fichier, recette_de_reference, recolter

from wisp import cli
from wisp.boucle import Options, Services, lancer
from wisp.robots_lecteur import LecteurRobots

SEUIL_DU_BANC = 1.0  # les 10 sur 10 : la recette fabriquée donne les mêmes valeurs que la recette humaine


def jouer(fabrique, dossier):
    with Serveur(fabrique) as serveur:
        cas = serveur.cas
        reseau = Reseau(serveur)

        @contextlib.contextmanager
        def ouvrir():
            yield Services(
                http=reseau.http,
                acces=reseau.acces(),
                rendu=reseau.rendu if cas.avec_navigateur else None,
                observateur=reseau.observateur() if cas.avec_navigateur else None,
                lecteur_robots=LecteurRobots(["127.0.0.1"], verifier_tls=False, sans_cache=True),
            )

        def recolter_vraiment(recette, sortie, pages_max):
            ligne = ["recolte", "lancer", str(recette), "--sortie", str(sortie)]
            if pages_max:
                ligne += ["--pages-max", str(pages_max)]
            return cli.executer(cli.construire_parser().parse_args(ligne), cli.charger())

        try:
            code = lancer(
                DEMANDE,
                f"{serveur.racine}{cas.depart}",
                options=Options(sortie=dossier / "commande", nom="commande"),
                permis=lambda _: True,
                ouvrir=ouvrir,
                recolter=recolter_vraiment,
            )
            reference = dossier / "reference.yaml"
            reference.write_text(recette_de_reference(cas, serveur.racine), encoding="utf-8")
            return {
                "cas": cas,
                "code": code,
                "secondes": json.loads((dossier / "commande" / "essai.json").read_text(encoding="utf-8"))["secondes"],
                "commande": _lignes(dossier / "commande"),
                "reference": recolter(reference, dossier / "sortie-reference"),
            }
        finally:
            reseau.fermer()


def _lignes(sortie):
    return lignes_du_fichier(sorted(sortie.glob("passe-*/annonces.jsonl"))[-1])


@pytest.fixture(scope="module")
def banc(tmp_path_factory):
    connecter = socket.socket.connect

    def seulement_local(self, adresse, *reste):
        assert str(adresse[0]) in ("127.0.0.1", "::1"), f"connexion hors de la machine : {adresse}"
        return connecter(self, adresse, *reste)

    socket.socket.connect = seulement_local
    try:
        return {r["cas"].nom: r for r in (jouer(f, tmp_path_factory.mktemp("cmd")) for f in cas_fabriques())}
    finally:
        socket.socket.connect = connecter


def test_la_commande_donne_la_sortie_de_la_recette_humaine(banc, capsys):
    bons = [nom for nom, r in banc.items() if r["code"] == 0 and r["commande"] and r["commande"] == r["reference"]]
    taux = len(bons) / len(banc)
    with capsys.disabled():
        print(f"\nBANC DE LA COMMANDE : sortie identique à la recette humaine {len(bons)}/{len(banc)} = {taux:.0%}")
        for nom, r in banc.items():
            print(
                f"  {nom:30s} {r['cas'].attendue}  {len(r['commande']):3d} lignes  code {r['code']}"
                f"  commande {r['secondes']:.2f} s"
            )
        print(f"  temps de commande : médiane {statistics.median(r['secondes'] for r in banc.values()):.2f} s")
    ecarts = {
        nom: f"code {banc[nom]['code']}, {len(banc[nom]['commande'])} lignes contre {len(banc[nom]['reference'])}"
        for nom in set(banc) - set(bons)
    }
    assert taux >= SEUIL_DU_BANC, ecarts


def test_les_quatre_champs_demandes_sont_dans_chaque_ligne(banc):
    for nom, r in banc.items():
        assert all(set(ligne) >= {c.nom for c in CHAMPS} for ligne in r["commande"]), nom
