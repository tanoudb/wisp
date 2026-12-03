"""`wisp memoire importer` : l'interface du laboratoire (JSON Lines), refus du réel et du sensible, aucun réseau."""

from __future__ import annotations

import json
import socket

import pytest
from outils_memoire import episode

from wisp import cli
from wisp.memoire import NOM_PARTAGEE, base, racine
from wisp.memoire.instantanes import episode_en_dict


def _fichier(tmp_path, episodes, extra=()):
    chemin = tmp_path / "labo.jsonl"
    lignes = [json.dumps(episode_en_dict(e)) for e in episodes] + list(extra)
    chemin.write_text("\n".join(lignes) + "\n", encoding="utf-8")
    return chemin


def _tout() -> list:
    con = base.ouvrir(racine() / NOM_PARTAGEE, lecture_seule=True)
    try:
        return list(base.lire_episodes(con))
    finally:
        con.close()


def test_importer_ecrit_en_partition_banc(tmp_path, capsys) -> None:
    chemin = _fichier(
        tmp_path, [episode(source="labo", hote="labo-1.test"), episode(source="labo", hote="labo-2.test")]
    )
    assert cli.main(["memoire", "importer", str(chemin), "--source", "labo"]) == 0
    assert "2 écrite(s)" in capsys.readouterr().out
    assert {e.source for e in _tout()} == {"labo"}


def test_importer_refuse_un_episode_reel_ou_sensible(tmp_path, capsys) -> None:
    reel = episode(source="reel")
    sensible = episode(source="labo", mission="sensible-20261203-ab12cd34")
    chemin = _fichier(tmp_path, [reel, sensible, episode(source="labo")])
    assert cli.main(["memoire", "importer", str(chemin)]) == 0
    sortie = capsys.readouterr().out
    assert "1 écrite(s)" in sortie and "2 refusée(s)" in sortie
    assert len(_tout()) == 1


def test_importer_refuse_la_source_reel_en_option(tmp_path) -> None:
    chemin = _fichier(tmp_path, [episode(source="labo")])
    with pytest.raises(SystemExit):  # argparse : `reel` n'est pas un choix
        cli.main(["memoire", "importer", str(chemin), "--source", "reel"])


def test_importer_ignore_les_doublons_et_compte_les_refus(tmp_path, capsys) -> None:
    e = episode(source="labo")
    chemin = _fichier(tmp_path, [e, e, episode(source="labo", issue="inconnue")], extra=["pas du json"])
    assert cli.main(["memoire", "importer", str(chemin)]) == 0
    sortie = capsys.readouterr().out
    assert "1 écrite(s)" in sortie and "1 doublon(s)" in sortie and "2 refusée(s)" in sortie
    assert cli.main(["memoire", "importer", str(chemin)]) == 0  # une seconde fois : tout est doublon
    assert "0 écrite(s)" in capsys.readouterr().out


def test_importer_fichier_absent_code_2(tmp_path) -> None:
    assert cli.main(["memoire", "importer", str(tmp_path / "absent.jsonl")]) == 2


def test_importer_n_ouvre_aucune_connexion(tmp_path, monkeypatch) -> None:
    def interdit(*a, **k):
        raise AssertionError("connexion réseau tentée")

    monkeypatch.setattr(socket.socket, "connect", interdit)
    chemin = _fichier(tmp_path, [episode(source="labo")])
    assert cli.main(["memoire", "importer", str(chemin)]) == 0
