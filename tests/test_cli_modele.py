"""`wisp modele` : codes de sortie (0 succès, 2 entrée invalide), candidat jamais actif, aucun réseau."""

from __future__ import annotations

import json
import socket
import sys
from pathlib import Path

import pytest

from wisp import cli
from wisp.ia import commandes
from wisp.ia.banc import generer_hotes
from wisp.ia.collecte import collecter

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
from collecte_exploration import ecrire  # noqa: E402


@pytest.fixture
def instantane(tmp_path, monkeypatch):
    pytest.importorskip("numpy")
    ecrire(collecter(generer_hotes(1, 10), range(3), pages=30, epsilon=0.2, graine=1), tmp_path, "essai")
    monkeypatch.setenv("WISP_MEMOIRE", str(tmp_path / "memoire"))


def test_entrainer_puis_lister(instantane, capsys) -> None:
    assert cli.main(["modele", "entrainer", "--instantane", "essai", "--graine", "3"]) == 0
    sortie = capsys.readouterr().out
    assert "Candidat" in sortie and "pas actif" in sortie
    assert cli.main(["modele", "lister", "--json"]) == 0
    (v,) = json.loads(capsys.readouterr().out)
    assert v["statut"] == "candidat" and v["graine"] == 3 and v["verdict"] is None


def test_lister_sans_version(capsys) -> None:
    assert cli.main(["modele", "lister"]) == 0
    assert "Aucune version" in capsys.readouterr().out


def test_codes_de_sortie_de_wisp_modele(instantane, capsys) -> None:
    assert cli.main(["modele", "entrainer", "--instantane", "absent"]) == 2
    assert "introuvable" in capsys.readouterr().err
    assert cli.main(["modele", "entrainer", "--instantane", "essai"]) == 0
    assert cli.main(["modele", "entrainer", "--instantane", "essai"]) == 2  # même version : jamais écrasée
    assert cli.main(["modele", "revenir"]) == 2  # rien à rétablir
    assert cli.main(["modele", "entrainer", "--instantane", "essai", "--nom", "Mauvais Nom"]) == 2
    with pytest.raises(SystemExit):
        cli.main(["modele", "inconnue"])


def test_entrainer_n_ouvre_aucune_connexion(instantane, monkeypatch) -> None:
    def interdit(*a, **k):
        raise AssertionError("connexion réseau tentée")

    monkeypatch.setattr(socket.socket, "connect", interdit)
    assert cli.main(["modele", "entrainer", "--instantane", "essai"]) == 0


def test_evaluer_et_activer_codes_de_sortie(instantane, capsys) -> None:
    assert cli.main(["modele", "evaluer", "decision-bandit", "v-inconnue", "--instantane-eval", "essai"]) == 2
    assert "jamais enregistré" in capsys.readouterr().err
    assert cli.main(["modele", "activer", "decision-bandit", "v-inconnue"]) == 2
    assert cli.main(["modele", "entrainer", "--instantane", "essai"]) == 0
    (v,) = commandes.lister()
    assert cli.main(["modele", "activer", "decision-bandit", v["version"]]) == 2  # pas de rapport
    assert "aucun rapport" in capsys.readouterr().err
    assert cli.main(["modele", "evaluer", "decision-bandit", v["version"], "--instantane-eval", "essai"]) == 2
    assert "vus à l'entraînement" in capsys.readouterr().err  # le même instantané : refusé
    assert (
        cli.main(["modele", "evaluer", "decision-bandit", v["version"], "--instantane-eval", "essai", "--graines", "x"])
        == 2
    )


def test_les_resultats_des_decisions_sont_rattaches_avant_l_entrainement(tmp_path, monkeypatch) -> None:
    """Constat 8 : une décision réelle de rythme ou de retrait est journalisée sans résultat ; l'entraînement le
    rattache depuis les épisodes qui suivent (les trajectoires trop courtes restent censurées)."""
    import dataclasses

    pytest.importorskip("numpy")
    collecte = collecter(generer_hotes(1, 10), range(3), pages=30, epsilon=0.2, graine=1)
    vierges = [dataclasses.replace(d, resultat=None) for d in collecte.decisions]
    assert any(d.resultat is not None for d in collecte.decisions)
    ecrire(dataclasses.replace(collecte, decisions=vierges), tmp_path, "essai")
    racine = tmp_path / "memoire"
    _, decisions = commandes._jeu_d_entrainement("essai", None, racine)
    rattachees = [d for d in decisions if d.resultat is not None]
    attendues = [d for d in collecte.decisions if d.resultat is not None and d.point == "retrait"]
    assert len(rattachees) == len(attendues) > 0
    assert all(d.point == "retrait" for d in rattachees)  # un rythme réel reste censuré : son délai n'est pas observé


def test_un_oubli_signale_les_modeles_a_reentrainer_et_le_chargeur_les_ecarte(instantane, tmp_path) -> None:
    """Constat 11 : la lignée est enregistrée ; après `memoire oublier`, le modèle n'est ni activable ni chargé."""
    from wisp.encodeurs import registre
    from wisp.ia.chargeur import charger_decideur
    from wisp.memoire import base
    from wisp.memoire.instantanes import oublier

    racine_memoire, racine = tmp_path / "memoire", tmp_path / "modeles"
    manifeste = commandes.entrainer("essai", graine=3, racine_memoire=racine_memoire, racine=racine)
    con = base.ouvrir(racine_memoire / "sites.sqlite3")
    (ligne,) = con.execute("SELECT instantane, type_composant, nom, version_composant, statut FROM lignee").fetchall()
    assert ligne == ("essai", "modele", manifeste["nom"], manifeste["version"], "a_jour")
    hote = commandes._charger_instantane("essai", racine_memoire)[0][0].hote
    bilan = oublier(con, hote=hote, racine=racine_memoire)
    assert f"modele/{manifeste['nom']}/{manifeste['version']}" in bilan.composants_a_reentrainer
    with pytest.raises(commandes.ModeleRefuse, match="réentraîner"):
        commandes.activer(manifeste["nom"], manifeste["version"], racine_memoire=racine_memoire, racine=racine)
    registre.activer(racine, "modele", manifeste["nom"], manifeste["version"])  # contournement : le chargeur résiste
    alertes: list[str] = []
    assert charger_decideur(racine, nom=manifeste["nom"], alerte=alertes.append, racine_memoire=racine_memoire) is None
    assert alertes and "réentraîner" in alertes[0]
