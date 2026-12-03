"""Les instantanés portent aussi les décisions : gel, lecture contrôlée, export, oubli, empreinte commune."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from wisp.ia.banc import generer_hotes
from wisp.ia.collecte import collecter
from wisp.memoire import base
from wisp.memoire.instantanes import InstantaneRefuse, geler, lire_decisions, lire_episodes, lire_manifeste, oublier
from wisp.memoire.qualite import Filtres

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
from collecte_exploration import ecrire  # noqa: E402


@pytest.fixture
def collecte():
    return collecter(generer_hotes(1, 4), range(2), pages=20, epsilon=0.15, graine=1)


def test_le_gel_porte_les_decisions_et_leur_empreinte(tmp_path, collecte) -> None:
    manifeste = ecrire(collecte, tmp_path, "essai")
    racine = tmp_path / "memoire"
    assert manifeste.effectif_decisions == len(collecte.decisions) > 0
    assert manifeste.empreinte_decisions.startswith("sha256:") and manifeste.empreinte != manifeste.empreinte_decisions
    relues = lire_decisions("essai", racine)
    assert sorted(d.id for d in relues) == sorted(d.id for d in collecte.decisions)
    assert len(lire_episodes("essai", racine)) == len(collecte.episodes)


def test_une_decision_modifiee_a_la_main_est_refusee(tmp_path, collecte) -> None:
    ecrire(collecte, tmp_path, "essai")
    fichier = tmp_path / "memoire" / "instantanes" / "essai" / "decisions.jsonl"
    fichier.write_bytes(fichier.read_bytes().replace(b'"jour":1', b'"jour":9', 1))
    with pytest.raises(InstantaneRefuse):
        lire_decisions("essai", tmp_path / "memoire")


def test_oublier_un_hote_retire_ses_decisions_de_la_base_et_de_l_instantane(tmp_path, collecte) -> None:
    ecrire(collecte, tmp_path, "essai")
    racine = tmp_path / "memoire"
    hote = collecte.episodes[0].hote
    con = base.ouvrir(racine / "sites.sqlite3")
    avant = lire_manifeste("essai", racine)
    bilan = oublier(con, hote=hote, racine=racine)
    assert bilan.instantanes_reecrits == ["essai"]
    apres = lire_manifeste("essai", racine)
    assert apres.version == avant.version + 1 and apres.empreinte_decisions != avant.empreinte_decisions
    assert all(d.hote != hote for d in lire_decisions("essai", racine))
    assert list(base.lire_decisions(con, "hote = ?", (hote,))) == []
    assert apres.historique[-1]["decisions_retirees"] > 0


def test_un_gel_sans_decision_garde_l_empreinte_des_episodes_inchangee(tmp_path) -> None:
    from outils_memoire import episode

    con = base.ouvrir(tmp_path / "m.sqlite3")
    base.inserer(con, [episode()])
    manifeste = geler(con, "sans", Filtres(), racine=tmp_path)
    assert manifeste.empreinte_decisions == "" and lire_decisions("sans", tmp_path) == []
    assert json.loads((tmp_path / "instantanes" / "sans" / "manifeste.json").read_text())["effectif_decisions"] == 0
