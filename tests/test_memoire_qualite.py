"""Rapport de qualité : trajectoires incomplètes (récolte tuée net comprise), effectifs, dérive."""

from __future__ import annotations

import multiprocessing
import os
import random
import signal
import sqlite3
import time

import outils_memoire
from outils_memoire import episode
from site_factice import SiteFactice

from wisp.memoire import base
from wisp.memoire.qualite import Filtres, ids_incomplets, rapport


def base_avec(tmp_path, episodes, passes_finies=("p",), passes_ouvertes=()):
    con = base.ouvrir(tmp_path / "m.sqlite3")
    for p in passes_finies:
        base.debut_passe(con, p, "essai", 0.0, False)
        base.fin_passe(con, p, 1.0)
    for p in passes_ouvertes:
        base.debut_passe(con, p, "essai", 0.0, False)
    base.inserer(con, episodes)
    return con


def test_passe_sans_fin_marquee_incomplete(tmp_path):
    ouverte = [episode(passe="o", sequence=i) for i in (1, 2)]
    finie = [episode(passe="p", sequence=i) for i in (1, 2)]
    con = base_avec(tmp_path, ouverte + finie, passes_ouvertes=("o",))
    r = rapport(con, Filtres())
    assert [(t["passe"], t["raisons"]) for t in r.trajectoires_incompletes] == [("o", ["passe_sans_fin"])]
    assert ids_incomplets(con, Filtres()) == {e.id for e in ouverte}
    assert r.taux_incompletes == 0.5


def test_trou_de_sequence_detecte(tmp_path):
    con = base_avec(tmp_path, [episode(passe="p", sequence=i) for i in (1, 2, 4)])
    [trajectoire] = rapport(con, Filtres()).trajectoires_incompletes
    assert trajectoire["raisons"] == ["trou_de_sequence"]


def test_issue_nulle_detectee(tmp_path):
    adresse = "a" * 16
    lot = [
        episode(passe="p", sequence=1, adresse_hachee=adresse, tentative=1, issue="bloque"),
        episode(passe="p", sequence=2, adresse_hachee=adresse, tentative=2, issue=None, observation_apres=None),
    ]
    con = base_avec(tmp_path, lot)
    [trajectoire] = rapport(con, Filtres()).trajectoires_incompletes
    assert trajectoire["raisons"] == ["issue_nulle", "page_sans_issue_finale"]


def test_rapport_compte_par_source_et_version(tmp_path):
    lot = [episode(source="reel", hote="a.fr"), episode(source="synthetique"), episode(source="labo", sequence=2)]
    con = base_avec(tmp_path, lot)
    r = rapport(con, Filtres())
    assert r.effectifs["par_source"] == {"labo": 1, "reel": 1, "synthetique": 1}
    assert r.effectifs["par_version_schema"] == {"1": 3} and r.total == 3
    assert r.defauts_schema == 0 and r.doublons == 0 and r.valeurs_hors_bornes == 0
    assert rapport(con, Filtres(sources=("reel",))).total == 1
    assert rapport(con, Filtres(hotes=("a.fr",), missions=("essai",))).effectifs["par_hote"] == {"a.fr": 1}


def test_couverture_par_hote_type_de_page_et_action(tmp_path):
    tirage = {"rapide": 0.5, "navigateur": 0.3, "navigateur-identite": 0.2}
    lot = [
        episode(hote="a.fr", type_page="fiche", sequence=1),
        episode(hote="a.fr", type_page="fiche", sequence=2),
        episode(hote="a.fr", type_page="fiche", sequence=3, action="navigateur", propension=0.5, distribution=tirage),
        episode(hote="a.fr", type_page="liste", sequence=4, action="navigateur", actions_possibles=("navigateur",)),
        episode(hote="b.fr", type_page="fiche", sequence=1, propension=0.25),
    ]
    c = rapport(base_avec(tmp_path, lot), Filtres()).couverture
    assert c["cases"] == [
        {
            "hote": "a.fr", "type_page": "fiche", "effectifs": {"navigateur": 1, "rapide": 2},
            "jamais_essayees": ["navigateur-identite"], "propension_min": 0.5,
        },
        {
            "hote": "a.fr", "type_page": "liste", "effectifs": {"navigateur": 1},
            "jamais_essayees": [], "propension_min": 1.0,
        },
        {
            "hote": "b.fr", "type_page": "fiche", "effectifs": {"rapide": 1},
            "jamais_essayees": ["navigateur", "navigateur-identite"], "propension_min": 0.25,
        },
    ]  # fmt: skip
    assert c["propension_min"] == 0.25
    assert rapport(base_avec(tmp_path / "vide", []), Filtres()).couverture == {"cases": [], "propension_min": None}


def test_derive_detectee_quand_un_hote_change_de_comportement(tmp_path):
    alea = random.Random(5)
    lot = []
    for rang in range(400):
        taux_defi = 0.05 if rang < 200 else 0.40
        issue = "defi" if alea.random() < taux_defi else "ok"
        lot.append(episode(passe="p", sequence=rang + 1, issue=issue, horodatage=1_800_000_000.0 + rang))
    con = base_avec(tmp_path, lot)
    derive = rapport(con, Filtres()).derive
    assert derive["calculee"]
    [defi] = [i for i in derive["issues"] if i["issue"] == "defi"]
    assert defi["signale"] and defi["taux_courant"] > defi["intervalle_reference"][1]
    assert "issue:exemple.test:defi" in derive["signales"]


def test_aucune_derive_sur_un_hote_stable(tmp_path):
    alea = random.Random(6)
    lot = [
        episode(passe="p", sequence=r + 1, issue="defi" if alea.random() < 0.1 else "ok", horodatage=1e9 + r)
        for r in range(400)
    ]
    derive = rapport(base_avec(tmp_path, lot), Filtres()).derive
    assert not [i for i in derive["issues"] if i["signale"]]


def test_recolte_tuee_net_donne_trajectoire_incomplete(tmp_path, _memoire_isolee):
    with SiteFactice(annonces=12, par_page=5, delai_fiche=0.3) as site:
        recette = tmp_path / "r.yaml"
        recette.write_text(site.recette(), encoding="utf-8")
        argv = ["recolte", "lancer", str(recette), "--moteur", "http", "--sortie", str(tmp_path / "s")]
        contexte = multiprocessing.get_context("spawn")
        processus = contexte.Process(target=outils_memoire.recolter_en_processus, args=(argv,))
        processus.start()
        chemin = _memoire_isolee / "sites.sqlite3"
        limite = time.monotonic() + 60
        ecrits = 0
        while time.monotonic() < limite and ecrits < 3:
            time.sleep(0.1)
            if chemin.exists():
                try:
                    con = base.ouvrir(chemin, lecture_seule=True)
                    ecrits = con.execute("SELECT count(*) FROM episodes_banc").fetchone()[0]
                    con.close()
                except sqlite3.Error:
                    ecrits = 0
        os.kill(processus.pid, signal.SIGKILL)  # en pleine passe : ni fin de passe, ni fermeture
        processus.join(10)
    assert ecrits >= 3 and processus.exitcode == -signal.SIGKILL
    con = base.ouvrir(chemin)  # la base reste lisible
    assert con.execute("PRAGMA integrity_check").fetchone() == ("ok",)
    assert con.execute("SELECT count(*) FROM passes WHERE fin IS NULL").fetchone() == (1,)
    r = rapport(con, Filtres())
    assert r.total >= 3 and r.trajectoires_incompletes
    assert "passe_sans_fin" in r.trajectoires_incompletes[0]["raisons"]
    assert ids_incomplets(con, Filtres()) == {e.id for e in base.lire_episodes(con)}  # aucun compté comme réussi
