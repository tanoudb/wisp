"""Mission sensible : mémoire à part, mémoire partagée en lecture seule, mode gardé à la reprise et transmis."""

from __future__ import annotations

import argparse
import hashlib
import json
import pickle
import random
import sqlite3

import pytest
from site_factice import SiteFactice
from test_escalade import BONNE, TEXTE, Cran, recette

from wisp import cli, gestionnaire
from wisp.memoire import base, chemins
from wisp.parcours import Options, Parcours, RefusParcours, mode_sensible_de_la_reprise
from wisp.reglages import Reglages


class MoteurIdentite(Cran):
    """Un faux moteur navigateur avec une identité persistante (aucun Chrome)."""

    def __init__(self, identite: str = "alice"):
        super().__init__("navigateur", [(200, BONNE)])
        self.nom_identite = identite

    def description(self):
        return {"nom": "navigateur", "options": {"identite": self.nom_identite}}


@pytest.fixture
def identites(tmp_path, monkeypatch):
    dossier = tmp_path / "identites"
    monkeypatch.setenv("WISP_IDENTITES", str(dossier))
    (dossier / "alice").mkdir(parents=True)
    (dossier / "alice" / "identite.json").write_text(
        json.dumps({"nom": "alice", "creee_le": "2026-12-01T00:00:00+00:00", "etat": "ok", "usure": {"pages": 7}}),
        encoding="utf-8",
    )
    return dossier


def recolter(tmp_path, moteur, dossier="recolte", **options):
    return Parcours(
        recette(), TEXTE, "essai.yaml", moteur, tmp_path / dossier, Options(ignorer_robots=True, **options),
        ecran=lambda _m: None, dormir=lambda _s: None, alea=random.Random(1),
    ).lancer()  # fmt: skip


def empreinte_fichiers(dossier) -> dict[str, str]:
    return {
        f.name: hashlib.sha256(f.read_bytes()).hexdigest()
        for f in sorted(dossier.glob("sites.sqlite3*"))
        if f.is_file() and not f.name.endswith("-shm")  # l'index partagé d'un lecteur WAL n'est pas une donnée
    }


def compter(chemin, table="episodes_reel") -> int:
    con = base.ouvrir(chemin, lecture_seule=True)
    try:
        return con.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
    finally:
        con.close()


def test_sensible_n_ecrit_rien_dans_la_partagee(tmp_path, _memoire_isolee):
    assert recolter(tmp_path, Cran("rapide", [(200, BONNE)]), "a").code == 0  # la partagée existe
    assert compter(_memoire_isolee / "sites.sqlite3") == 1
    avant = empreinte_fichiers(_memoire_isolee)
    assert recolter(tmp_path, Cran("rapide", [(200, BONNE)]), "b", sensible="secret").code == 0
    assert empreinte_fichiers(_memoire_isolee) == avant
    prive = chemins("secret").privee
    assert prive == _memoire_isolee / "sensible" / "secret.sqlite3" and compter(prive) == 1
    con = base.ouvrir(prive, lecture_seule=True)
    assert con.execute("SELECT sensible, fin IS NOT NULL FROM passes").fetchall() == [(1, 1)]


def test_sensible_ouvre_la_partagee_en_lecture_seule(tmp_path, _memoire_isolee, monkeypatch):
    assert recolter(tmp_path, Cran("rapide", [(200, BONNE)]), "a").code == 0
    ouvertures = []
    ouvrir = base.ouvrir

    def espion(chemin, lecture_seule=False):
        ouvertures.append((str(chemin), lecture_seule))
        return ouvrir(chemin, lecture_seule)

    monkeypatch.setattr(base, "ouvrir", espion)
    parcours = Parcours(
        recette(), TEXTE, "essai.yaml", Cran("rapide", [(200, BONNE)]), tmp_path / "b",
        Options(ignorer_robots=True, sensible="secret"), ecran=lambda _m: None, dormir=lambda _s: None,
    )  # fmt: skip
    assert parcours.lancer().code == 0
    partagee, privee = parcours._memoires_lues()
    with pytest.raises(sqlite3.OperationalError, match="readonly"):
        with partagee:
            partagee.execute("DELETE FROM episodes_reel")
    partage = str(_memoire_isolee / "sites.sqlite3")
    assert [lecture for chemin, lecture in ouvertures if chemin == partage] == [True]  # jamais en écriture


def test_reprise_retrouve_le_mode_sensible_et_le_dit(tmp_path, _memoire_isolee, capsys):
    with SiteFactice(annonces=6, par_page=3) as site:
        r = tmp_path / "r.yaml"
        r.write_text(site.recette(), encoding="utf-8")
        sortie = ["--sortie", str(tmp_path / "s")]
        lancer = ["recolte", "lancer", str(r), "--moteur", "http", "--pages-max", "2", "--sensible", "secret"]
        assert cli.main([*lancer, *sortie]) == 0
        assert cli.main(["recolte", "reprendre", "annonces", *sortie]) == 0  # sans l'option
    sortie_ecran = capsys.readouterr().out
    assert "Mission sensible « secret » (mode gardé dans l'état de la passe)" in sortie_ecran
    assert compter(_memoire_isolee / "sensible" / "secret.sqlite3", "episodes_banc") == site.nombre_de_pages_a_lire
    assert not (_memoire_isolee / "sites.sqlite3").exists()


def test_une_passe_ne_change_pas_de_memoire_en_route():
    assert mode_sensible_de_la_reprise({"sensible": "secret"}, None) == "secret"
    assert mode_sensible_de_la_reprise({"sensible": "secret"}, "") == "secret"
    assert mode_sensible_de_la_reprise({}, None) is None
    with pytest.raises(RefusParcours, match="sans --sensible"):
        mode_sensible_de_la_reprise({}, "secret")
    with pytest.raises(RefusParcours, match="ne la reprend pas"):
        mode_sensible_de_la_reprise({"sensible": "secret"}, "autre")


def test_gestionnaire_transmet_le_mode_aux_processus(tmp_path):
    modele = Parcours(
        recette(), TEXTE, "essai.yaml", Cran("rapide", [(200, BONNE)]), tmp_path / "r",
        Options(ignorer_robots=True, sensible="secret"),
    )  # fmt: skip
    args = argparse.Namespace(sortie=None)
    tache = cli._tache_de(
        modele, gestionnaire.IdentiteDeRecolte("alice", 1), gestionnaire.Rythme(), Reglages(("*",)), args,
        gestionnaire.Politique(),
    )  # fmt: skip
    relue = pickle.loads(pickle.dumps(tache))  # ce que reçoit le processus de l'identité (`spawn`)
    options = next(a for a in relue.args if isinstance(a, Options))
    assert options.sensible == "secret" and options.memoire is True


def test_identite_marquee_sensible(tmp_path, identites, _memoire_isolee):
    assert recolter(tmp_path, MoteurIdentite(), sensible="secret").code == 0
    donnees = json.loads((identites / "alice" / "identite.json").read_text(encoding="utf-8"))
    assert donnees["sensible"] == ["secret"] and donnees["usure"] == {"pages": 7}
    con = base.ouvrir(chemins("secret").privee, lecture_seule=True)
    [(action, identite)] = con.execute("SELECT action, identite FROM episodes_reel").fetchall()
    assert action == "navigateur-identite" and len(identite) == 16


def test_compteurs_d_usure_jamais_verses_a_la_partagee(tmp_path, identites, _memoire_isolee):
    assert recolter(tmp_path, MoteurIdentite(), "a", sensible="secret").code == 0
    assert not (_memoire_isolee / "sites.sqlite3").exists()
    # Plus tard, la même identité hors mission sensible : rien d'elle n'entre dans la mémoire partagée.
    assert recolter(tmp_path, MoteurIdentite(), "b").code == 0
    partagee = _memoire_isolee / "sites.sqlite3"
    assert not partagee.exists() or compter(partagee) == 0
    for fichier in _memoire_isolee.glob("sites.sqlite3*"):
        assert b"usure" not in fichier.read_bytes() and b"alice" not in fichier.read_bytes()


def test_deux_missions_sensibles_ne_partagent_pas_de_fichier(tmp_path, _memoire_isolee, capsys):
    with SiteFactice(annonces=3, par_page=3) as site:
        r = tmp_path / "r.yaml"
        r.write_text(site.recette(), encoding="utf-8")
        for dossier in ("s1", "s2"):
            argv = ["recolte", "lancer", str(r), "--moteur", "http", "--sensible", "--sortie", str(tmp_path / dossier)]
            assert cli.main(argv) == 0
    fichiers = sorted((_memoire_isolee / "sensible").glob("*.sqlite3"))
    assert len(fichiers) == 2 and fichiers[0] != fichiers[1]
    assert all(f.name.startswith("sensible-") for f in fichiers)
    assert [compter(f, "episodes_banc") for f in fichiers] == [site.nombre_de_pages_a_lire] * 2
    assert not (_memoire_isolee / "sites.sqlite3").exists()
    assert capsys.readouterr().out.count("Mission sensible") == 2
