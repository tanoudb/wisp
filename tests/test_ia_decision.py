"""Le journal de décision : propension, distribution, version du modèle, décisions écrites sans jamais bloquer."""

from __future__ import annotations

import dataclasses
import uuid

import pytest
from outils_memoire import episode

from wisp.ia.decision import Decision, decision_deterministe
from wisp.memoire import base
from wisp.memoire.ecrivain import Ecrivain
from wisp.memoire.producteur import Producteur
from wisp.memoire.schema import LigneDecision, valider, valider_decision


def _decision(**champs) -> Decision:
    base_ = {
        "point": "rythme",
        "action": 2.0,
        "possibles": (1.0, 1.5, 2.0, 4.0),
        "politique": "bandit-reference",
        "version_politique": "bandit-reference@3",
        "propension": 0.5,
        "distribution": {"1.0": 0.1, "1.5": 0.2, "2.0": 0.5, "4.0": 0.2},
        "contexte": {"limites_hote_passe": 2, "fournisseur": "cloudflare"},
    }
    base_.update(champs)
    return Decision(**base_)


def test_avant_porte_propension_distribution_et_version() -> None:
    e = episode(
        politique="collecte-eps",
        version_politique="1",
        propension=0.8,
        action="rapide",
        actions_possibles=("rapide", "navigateur"),
        distribution={"rapide": 0.8, "navigateur": 0.2},
    )
    assert valider(e) == []


def test_distribution_incoherente_refusee_par_valider() -> None:
    e = episode(
        propension=0.8,
        actions_possibles=("rapide", "navigateur"),
        distribution={"rapide": 0.8, "navigateur": 0.1},
    )
    assert any("somme" in d for d in valider(e))


def test_version_politique_du_modele_est_ecrite(tmp_path) -> None:
    chemin = tmp_path / "m.sqlite3"
    ecrivain = Ecrivain(chemin)
    p = Producteur(ecrivain, "essai", "passe-1", "synthetique", "abc", "sha256:00")
    avant = p.avant(
        "http://hote-001.localhost/rc/liste?page=1",
        "navigateur",
        politique="bandit-reference",
        possibles=("rapide", "navigateur"),
        propension=0.7,
        distribution={"rapide": 0.3, "navigateur": 0.7},
        version_politique="bandit-reference@3",
    )
    p.apres(avant, None, None)
    assert ecrivain.fermer().perdus == 0
    (e,) = list(base.lire_episodes(base.ouvrir(chemin)))
    assert (e.politique, e.version_politique, e.propension) == ("bandit-reference", "bandit-reference@3", 0.7)
    assert e.distribution == {"rapide": 0.3, "navigateur": 0.7} and valider(e) == []


def test_politique_inconnue_retombe_sur_regles_fixes(tmp_path) -> None:
    chemin = tmp_path / "m.sqlite3"
    ecrivain = Ecrivain(chemin)
    p = Producteur(ecrivain, "essai", "passe-1", "synthetique", "abc", "sha256:00")
    p.apres(p.avant("http://hote-001.localhost/a", "rapide", politique="inconnue"), None, None)
    ecrivain.fermer()
    (e,) = list(base.lire_episodes(base.ouvrir(chemin)))
    assert (e.politique, e.propension) == ("regles-fixes", 1.0)


def test_decision_se_serialise_sans_vecteur() -> None:
    assert _decision().contexte["fournisseur"] == "cloudflare"
    with pytest.raises(ValueError):
        _decision(contexte={"vecteur": 1.0})
    with pytest.raises(ValueError):
        _decision(point="inconnu")


def test_decision_deterministe_a_la_probabilite_un() -> None:
    d = decision_deterministe(
        "retrait", "garder", ("garder", "retirer"), {}, politique="regles-fixes", version_politique="1"
    )
    assert d.propension == 1.0 and d.distribution == {"garder": 1.0, "retirer": 0.0}


def test_decision_ecrite_dans_la_bonne_partition(tmp_path) -> None:
    chemin = tmp_path / "m.sqlite3"
    ecrivain = Ecrivain(chemin)
    p = Producteur(ecrivain, "essai", "passe-1", None, "abc", "sha256:00")
    p.decision(_decision(), "hote-001.localhost", jour=2)
    p.decision(_decision(), "exemple.fr", identite="alice")
    assert ecrivain.fermer().ecrits == 2
    con = base.ouvrir(chemin)
    banc = list(base.lire_decisions(con, tables=("decisions_banc",)))
    reel = list(base.lire_decisions(con, tables=("decisions_reel",)))
    assert [(d.hote, d.jour) for d in banc] == [("hote-001.localhost", 2)]
    assert [d.hote for d in reel] == ["exemple.fr"] and len(reel[0].identite) == 16
    assert banc[0].distribution["2.0"] == banc[0].propension == 0.5 and valider_decision(banc[0]) == []


def test_une_decision_invalide_est_refusee_et_comptee(tmp_path) -> None:
    ecrivain = Ecrivain(tmp_path / "m.sqlite3")
    p = Producteur(ecrivain, "essai", "passe-1", "synthetique", "abc", "sha256:00")
    p.decision(_decision(propension=0.9), "hote-001.localhost")  # la distribution dit 0,5
    bilan = ecrivain.fermer()
    assert (bilan.ecrits, bilan.perdus) == (0, 1)


def test_decision_jamais_bloquante_file_pleine_ou_base_illisible(tmp_path) -> None:
    chemin = tmp_path / "m.sqlite3"
    chemin.write_bytes(b"pas une base" * 500)
    ecrivain = Ecrivain(chemin, capacite=2)
    p = Producteur(ecrivain, "essai", "passe-1", "synthetique", "abc", "sha256:00")
    for _ in range(20):
        p.decision(_decision(), "hote-001.localhost")  # aucune exception
    bilan = ecrivain.fermer()
    assert bilan.ecrits == 0 and bilan.perdus >= 1


def test_la_mission_sensible_ecrit_ses_decisions_en_prive(tmp_path) -> None:
    privee = tmp_path / "privee.sqlite3"
    partagee = tmp_path / "partagee.sqlite3"
    ecrivain = Ecrivain(privee)
    p = Producteur(ecrivain, "sensible-1", "passe-1", "synthetique", "abc", "sha256:00")
    p.decision(_decision(), "hote-001.localhost")
    ecrivain.fermer()
    assert len(list(base.lire_decisions(base.ouvrir(privee)))) == 1
    assert not partagee.exists()


def test_une_ligne_de_decision_se_relit_a_l_identique() -> None:
    ligne = LigneDecision(
        id=str(uuid.uuid4()), passe="p", mission="m", source="synthetique", hote="h.localhost", point="retrait",
        horodatage=1.0, action="garder", actions_possibles=("garder", "retirer"), propension=0.75,
        distribution={"garder": 0.75, "retirer": 0.25}, politique="collecte-eps", version_politique="1",
        contexte={"pages_hote_passe": 3}, identite="a" * 16, id_episode="", jour=1, resultat=-0.2,
    )  # fmt: skip
    assert base.decision_de(base.ligne_de_decision(ligne)) == ligne
    assert dataclasses.replace(ligne, point="x") != ligne
