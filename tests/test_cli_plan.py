"""`wisp profiler --plan` et `--essayer` : le branchement du plan de méthodes sur la commande existante, contre un site
du banc local (HTTP seulement : sans `--navigateur`, M7 et M8 ne sont pas jouables, et la commande le dit)."""

from __future__ import annotations

import json

import pytest
from banc_methodes import FABRIQUES, Serveur

from wisp import cli

CHAMPS = "titre,prix:nombre,ville,lien:lien"


@pytest.fixture
def journal(tmp_path, monkeypatch):
    monkeypatch.setenv("WISP_OUTPUTS", str(tmp_path / "outputs"))
    return tmp_path / "outputs" / "plan"


def cas(nom: str):
    return next(f for f in FABRIQUES if f("http://x").nom == nom)


def test_plan_sans_essai_n_ajoute_aucune_requete(capsys, journal):
    with Serveur(cas("html_ssr_1p")) as site:
        assert cli.main(["profiler", f"{site.racine}/", "--plan", "--champs", CHAMPS]) == cli.OK
        sortie = capsys.readouterr().out
        assert "Plan de méthodes" in sortie and "1. M6" in sortie and "2. M9" in sortie
        assert [c for _, c in site.requetes if c != "/robots.txt"] == ["/"]  # la page du profil, rien de plus
    assert not journal.exists()


def test_essayer_retient_la_methode_et_ecrit_le_journal(capsys, journal):
    with Serveur(cas("liste_vers_fiches_8")) as site:
        code = cli.main(["profiler", f"{site.racine}/", "--essayer", "--champs", CHAMPS, "--json"])
    assert code == cli.OK
    sortie = json.loads(capsys.readouterr().out)
    assert [e["methode"] for e in sortie["plan"]] == ["M6", "M9"]
    assert sortie["essai"]["retenue"] == "M9"
    assert sortie["essai"]["pages"] == 7 and all("secondes" in m for m in sortie["essai"]["methodes"])
    ecrit = json.loads((journal / "127.0.0.1" / "essai.json").read_text(encoding="utf-8"))
    assert ecrit["retenue"] == "M9" and ecrit["methodes"][0]["completude"] == pytest.approx(0.5)


def test_essayer_respecte_robots_txt(capsys, journal):
    """Une fiche que robots.txt interdit n'est jamais demandée : la méthode échoue, avec le motif."""
    fabrique = cas("liste_vers_fiches_8")

    def interdit(racine):
        c = fabrique(racine)
        c.robots = "User-agent: *\nAllow: /\nDisallow: /fiche/\n"
        return c

    with Serveur(interdit) as site:
        cli.main(["profiler", f"{site.racine}/", "--essayer", "--champs", CHAMPS, "--robots"])
        assert not [c for _, c in site.requetes if c.startswith("/fiche/")]
    assert "robots.txt interdit" in capsys.readouterr().out


def test_essayer_sans_champs_est_refuse(capsys):
    assert cli.main(["profiler", "http://127.0.0.1:1/", "--essayer"]) == cli.USAGE
    assert "--champs" in capsys.readouterr().err


def test_champs_mal_formes_sont_refuses(capsys):
    assert cli.main(["profiler", "http://127.0.0.1:1/", "--plan", "--champs", "prix:couleur"]) == cli.USAGE
    assert "type de champ inconnu" in capsys.readouterr().err
