"""L'écrivain de la mémoire ne casse rien : jamais d'exception, jamais d'attente, pertes comptées et dites."""

from __future__ import annotations

import multiprocessing
import os
import sqlite3
import statistics
import time
import uuid

import outils_memoire
import pytest
from outils_memoire import episode

from wisp.memoire import base, ecrivain
from wisp.memoire.ecrivain import Ecrivain


def test_ecrit_les_episodes_et_les_passes(tmp_path):
    chemin = tmp_path / "m.sqlite3"
    e = Ecrivain(chemin)
    e.debut_passe("p1", "essai", sensible=False)
    for _ in range(3):
        e.noter(episode(passe="p1"))
    e.fin_passe("p1")
    bilan = e.fermer()
    assert (bilan.ecrits, bilan.doublons, bilan.perdus, bilan.alertes) == (3, 0, 0, [])
    con = base.ouvrir(chemin)
    assert con.execute("SELECT mission, fin IS NOT NULL, sensible FROM passes").fetchall() == [("essai", 1, 0)]


@pytest.mark.budget
def test_noter_ne_leve_jamais_sur_base_corrompue(tmp_path):
    chemin = tmp_path / "m.sqlite3"
    chemin.write_bytes(os.urandom(8192))
    e = Ecrivain(chemin)
    debut = time.perf_counter()
    for _ in range(50):
        e.noter(episode())
    assert time.perf_counter() - debut < 0.05
    bilan = e.fermer()
    assert bilan.perdus == 50 and bilan.ecrits == 0
    assert any("illisible" in a for a in bilan.alertes)


def test_disque_plein_simule_compte_les_pertes(tmp_path, monkeypatch):
    def plein(con, episodes):
        raise sqlite3.OperationalError("database or disk is full")

    monkeypatch.setattr(ecrivain.base, "inserer", plein)
    e = Ecrivain(tmp_path / "m.sqlite3")
    for _ in range(7):
        e.noter(episode())
    bilan = e.fermer()
    assert bilan.perdus == 7 and any("disque plein" in a for a in bilan.alertes)


def test_episode_invalide_perdu_et_dit(tmp_path):
    e = Ecrivain(tmp_path / "m.sqlite3")
    e.noter(episode(issue="inconnue"))
    e.noter(episode())
    bilan = e.fermer()
    assert (bilan.ecrits, bilan.perdus) == (1, 1) and any("invalide" in a for a in bilan.alertes)


def test_file_pleine_perd_le_plus_ancien_et_le_dit(tmp_path):
    chemin = tmp_path / "m.sqlite3"
    e = Ecrivain(chemin, capacite=3, demarrer=False)
    lot = [episode(adresse_hachee=f"{rang:016x}") for rang in range(5)]
    for x in lot:
        e.noter(x)
    e.demarrer()
    bilan = e.fermer()
    assert (bilan.ecrits, bilan.perdus) == (3, 2) and any("pleine" in a for a in bilan.alertes)
    gardes = {x.adresse_hachee for x in base.lire_episodes(base.ouvrir(chemin))}
    assert gardes == {x.adresse_hachee for x in lot[2:]}  # les deux plus anciens sont perdus


@pytest.mark.budget
def test_verrou_tenu_par_un_autre_processus_aucun_blocage(tmp_path):
    chemin = tmp_path / "m.sqlite3"
    base.ouvrir(chemin).close()
    contexte = multiprocessing.get_context("spawn")
    pret = contexte.Event()
    tenant = contexte.Process(target=outils_memoire.tenir_la_base, args=(str(chemin), 2.0, pret))
    tenant.start()
    try:
        assert pret.wait(30)
        e = Ecrivain(chemin)
        durees_noter, durees_page = [], []
        for _ in range(100):  # une récolte simulée : une page = un peu de travail + une tentative notée
            debut = time.perf_counter()
            sum(range(2000))
            debut_noter = time.perf_counter()
            e.noter(episode())
            fin = time.perf_counter()
            durees_noter.append(fin - debut_noter)
            durees_page.append(fin - debut)
        # Un appel qui attendrait le verrou durerait des secondes (il est tenu 2 s) : le plus long sous 100 ms prouve
        # qu'aucun n'a attendu, sans qu'un à-coup d'ordonnancement sous charge (quelques ms) fasse échouer le test.
        # Le temps habituel (médiane) reste sous 1 ms : la tentative n'écrit pas, elle se met en file.
        assert max(durees_noter) < 0.1
        assert statistics.median(durees_noter) < 0.001
        temoin = []
        for _ in range(100):
            debut = time.perf_counter()
            sum(range(2000))
            temoin.append(time.perf_counter() - debut)
        assert statistics.median(durees_page) - statistics.median(temoin) < 0.005
    finally:
        tenant.join(30)
    bilan = e.fermer(delai_s=10)  # le verrou est rendu : tout s'écrit, rien n'est perdu
    assert (bilan.ecrits, bilan.perdus) == (100, 0)


def test_deux_processus_ecrivent_sans_perte_ni_doublon(tmp_path):
    chemin = tmp_path / "m.sqlite3"
    base.ouvrir(chemin).close()
    contexte = multiprocessing.get_context("spawn")
    processus = [
        contexte.Process(
            target=outils_memoire.ecrire_depuis_un_processus, args=(str(chemin), 5_000, f"passe-{uuid.uuid4()}")
        )
        for _ in range(2)
    ]
    for p in processus:
        p.start()
    for p in processus:
        p.join(120)
    assert [p.exitcode for p in processus] == [0, 0]
    con = base.ouvrir(chemin)
    assert con.execute("SELECT count(*), count(DISTINCT id) FROM episodes_banc").fetchone() == (10_000, 10_000)
