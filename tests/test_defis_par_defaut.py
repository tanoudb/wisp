"""Le passage d'un défi par Chrome est le défaut de la commande `wisp "<demande>" <adresse>`.

Sans option, un défi donne un plan M7 puis M8 ; la commande ouvre le Chrome du défi seulement quand le profil a vu un
défi. `--defis non` (ou `--sans-defis`) coupe ce passage : la commande s'arrête et le message nomme l'option. Le Chrome
est celui du banc (la page rendue est écrite dans le cas) ; aucun réseau hors de la machine."""

from __future__ import annotations

import contextlib
import dataclasses

import pytest
from banc_methodes import Reseau, Serveur, html_identite

from wisp import cli
from wisp.boucle import Options, Services, lancer
from wisp.plan import Acces, Methode
from wisp.robots_lecteur import LecteurRobots

DEMANDE = "titre, prix, ville et lien de chaque annonce"


def _jouer(tmp_path, *, resoudre_defis: bool, avec_chrome_de_defi: bool = True):
    appels: list[str] = []
    with Serveur(lambda r: html_identite(r, False)) as serveur:
        reseau = Reseau(serveur)
        sans_chrome = Acces(http=reseau.http)

        def acces_de_defi() -> Acces:
            appels.append("acces_de_defi")
            return dataclasses.replace(reseau.acces(), rendu_identite=reseau.rendu_identite)

        @contextlib.contextmanager
        def ouvrir():
            yield Services(
                http=reseau.http,
                acces=sans_chrome,
                lecteur_robots=LecteurRobots(["127.0.0.1"], verifier_tls=False, sans_cache=True),
                acces_de_defi=acces_de_defi if avec_chrome_de_defi else None,
            )

        options = Options(sortie=tmp_path, nom="defi", essai=True, resoudre_defis=resoudre_defis)
        recoltes: list[str] = []

        def recolter(recette, sortie, pages_max, tout_refaire=False):
            recoltes.append(recette.read_text(encoding="utf-8"))
            return 0

        try:
            code = lancer(
                DEMANDE,
                f"{serveur.racine}/",
                options=options,
                permis=lambda _: True,
                ouvrir=ouvrir,
                recolter=recolter,
            )
        finally:
            reseau.fermer()
    return code, options, appels, recoltes


def test_un_defi_se_passe_par_chrome_sans_aucune_option(tmp_path, capsys):
    _, options, appels, recoltes = _jouer(tmp_path, resoudre_defis=True)  # la récolte du banc ne lit aucune ligne
    sortie = capsys.readouterr().out
    assert appels == ["acces_de_defi"]
    assert options.methode_retenue is Methode.M8, sortie
    assert "M7" in sortie and "M8" in sortie
    assert recoltes and "moteur: navigateur" in recoltes[0]
    assert "resoudre_defis" not in recoltes[0]  # le défaut : rien à écrire


def test_defis_non_arrete_la_commande_et_le_message_nomme_l_option(tmp_path, capsys):
    code, options, appels, recoltes = _jouer(tmp_path, resoudre_defis=False)
    sortie = capsys.readouterr().out + capsys.readouterr().err
    assert code == 3, sortie  # le défi au départ a son code (boucle.DEFI)
    assert appels == [] and recoltes == []
    assert "--defis oui" in sortie and "--defis non" in sortie


def test_sans_chrome_de_defi_branche_le_defi_arrete_la_commande(tmp_path, capsys):
    """Un défi sans le Chrome du défi (banc, hôte qui n'en fournit pas) : M7 et M8 ne sont pas jouables."""
    code, _, _, recoltes = _jouer(tmp_path, resoudre_defis=True, avec_chrome_de_defi=False)
    assert code == 3 and recoltes == []


@pytest.mark.parametrize("ligne", [["--defis", "non"], ["--sans-defis"], ["--defis", "oui"], ["--identite", "mon-nom"]])
def test_le_parser_de_la_demande_connait_les_options_de_defi(ligne):
    args = cli.construire_parser_demande().parse_args(["titre", "http://127.0.0.1:1/", *ligne])
    assert (args.defis, args.sans_defis, args.identite) != (None, False, None)


def test_defis_oui_et_sans_defis_se_contredisent(capsys):
    code = cli.main(["titre", "http://127.0.0.1:1/", "--defis", "oui", "--sans-defis"])
    assert code == 2
    assert "se contredisent" in capsys.readouterr().err


def test_la_commande_defis_non_s_arrete_sur_un_defi_local(tmp_path, capsys):
    with Serveur(lambda r: html_identite(r, False)) as serveur:
        code = cli.main([DEMANDE, f"{serveur.racine}/", "--sortie", str(tmp_path), "--defis", "non", "--essai"])
    sortie = capsys.readouterr()
    assert code == 3, sortie.out
    assert "--defis oui" in sortie.out + sortie.err
