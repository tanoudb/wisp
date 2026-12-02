"""Base SQLite de la mémoire : partitions séparées, doublons ignorés et comptés, lecture seule vraiment seule."""

from __future__ import annotations

import sqlite3

import pytest
from outils_memoire import episode

from wisp.memoire import base


def test_partition_reel_et_banc_separees(tmp_path):
    con = base.ouvrir(tmp_path / "m.sqlite3")
    ecrits = base.inserer(
        con, [episode(source="reel"), episode(source="synthetique"), episode(source="labo"), episode(source="rejeu")]
    )
    assert ecrits == 4
    assert con.execute("SELECT count(*) FROM episodes_reel").fetchone() == (1,)
    assert con.execute("SELECT count(*) FROM episodes_banc").fetchone() == (3,)
    relus = list(base.lire_episodes(con, tables=("episodes_reel",)))
    assert [e.source for e in relus] == ["reel"]
    assert con.execute("SELECT valeur FROM meta WHERE cle = 'version_schema'").fetchone() == ("1",)


def test_doublon_ignore_et_compte(tmp_path):
    con = base.ouvrir(tmp_path / "m.sqlite3")
    premier = episode(passe="p", adresse_hachee="0" * 16, tentative=1)
    meme_tentative = episode(passe="p", adresse_hachee="0" * 16, tentative=1)  # autre id, même tentative
    autre = episode(passe="p", adresse_hachee="0" * 16, tentative=2)
    lot = [premier, meme_tentative, autre, premier]
    assert len(lot) - base.inserer(con, lot) == 2
    assert con.execute("SELECT count(*) FROM episodes_banc").fetchone() == (2,)


def test_aller_retour_sans_perte(tmp_path):
    con = base.ouvrir(tmp_path / "m.sqlite3")
    e = episode(ecart_s=1.5)
    base.inserer(con, [e])
    assert list(base.lire_episodes(con)) == [e]


def test_journal_de_decision_aller_retour(tmp_path):
    con = base.ouvrir(tmp_path / "m.sqlite3")
    tirage = {"rapide": 0.5, "navigateur": 0.3, "navigateur-identite": 0.2}
    lot = [
        episode(),
        episode(
            politique="regles-memoire", version_politique="2", action="navigateur", actions_possibles=("navigateur",)
        ),
        episode(propension=0.5, distribution=tirage),
    ]
    base.inserer(con, lot)
    relus = sorted(base.lire_episodes(con), key=lambda e: e.id)
    assert relus == sorted(lot, key=lambda e: e.id)
    assert all(isinstance(e.actions_possibles, tuple) for e in relus)


def test_lecture_seule_refuse_toute_ecriture(tmp_path):
    chemin = tmp_path / "m.sqlite3"
    base.ouvrir(chemin).close()
    con = base.ouvrir(chemin, lecture_seule=True)
    assert con.execute("SELECT count(*) FROM episodes_reel").fetchone() == (0,)
    with pytest.raises(sqlite3.OperationalError, match="readonly"):
        base.inserer(con, [episode()])
    with pytest.raises(sqlite3.OperationalError):
        base.ouvrir(tmp_path / "absente.sqlite3", lecture_seule=True)
