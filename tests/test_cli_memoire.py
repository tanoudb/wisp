"""Commandes `wisp memoire` : voir, qualite, geler, oublier, exporter, juger (codes de sortie, forme du JSON)."""

from __future__ import annotations

import json
import re
import time
from datetime import date, datetime, timedelta

import pytest
from outils_memoire import episode, remplacer

from wisp import cli
from wisp.memoire import NOM_PARTAGEE, base, racine

MAINTENANT = time.time()
JOUR = 86400.0
CONTROLE = re.compile(r"[\x00-\x09\x0b-\x1f\x7f]")  # tout caractère de contrôle sauf le saut de ligne
MARQUEUR = "mission-marqueur-sensible"


def remplir(episodes, passes=None, chemin=None, numeroter=True):
    """Écrit des épisodes dans la mémoire partagée (ou `chemin`) ; chaque passe citée a un début et une fin.
    `numeroter` : les séquences suivent l'ordre donné dans chaque trajectoire (passe, identité, hôte), sans trou."""
    if numeroter:
        rangs: dict = {}
        numerotes = []
        for e in episodes:
            cle = (e.passe, e.identite, e.hote)
            rangs[cle] = rangs.get(cle, 0) + 1
            numerotes.append(remplacer(e, sequence=rangs[cle]))
        episodes = numerotes
    con = base.ouvrir(chemin or racine() / NOM_PARTAGEE)
    for passe, sensible in (passes or {e.passe: False for e in episodes}).items():
        base.debut_passe(con, passe, "essai", MAINTENANT - 10 * JOUR, sensible)
        base.fin_passe(con, passe, MAINTENANT)
    assert base.inserer(con, episodes) == len(episodes)
    con.close()


def lancer(capsys, *argv):
    code = cli.main(list(argv))
    sortie = capsys.readouterr()
    assert not CONTROLE.search(sortie.out), sortie.out  # même règle que les autres commandes
    return code, sortie.out, sortie.err


def test_voir_donne_faits_effectifs_et_derive(capsys):
    remplir([
        episode(hote="exemple.test", action="rapide", issue="vide", tentative=1, adresse_hachee="0" * 16,
                horodatage=MAINTENANT - 60),
        episode(hote="exemple.test", action="navigateur", issue="ok", tentative=2, adresse_hachee="0" * 16,
                horodatage=MAINTENANT - 50),
        episode(hote="autre.test", horodatage=MAINTENANT - 50),
    ])  # fmt: skip
    code, sortie, _ = lancer(capsys, "memoire", "voir", "exemple.test", "--json")
    d = json.loads(sortie)
    assert code == 0 and d["hote"] == "exemple.test" and d["effectifs"]["total"] == 2
    assert d["effectifs"]["par_issue"] == {"ok": 1, "vide": 1}
    assert d["faits"][0]["cran_qui_suffit"] == "navigateur" and d["faits"][0]["crans_perdants"] == ["rapide"]
    assert "derive" in d
    code, texte, _ = lancer(capsys, "memoire", "voir", "exemple.test")
    assert code == 0 and "navigateur" in texte


def test_voir_un_hote_inconnu_rend_zero(capsys):
    code, sortie, _ = lancer(capsys, "memoire", "voir", "inconnu.test", "--json")
    assert code == 0 and json.loads(sortie)["effectifs"]["total"] == 0


def test_qualite_json_et_filtres(capsys):
    remplir([episode(hote="a.test", source="labo"), episode(hote="b.test", source="labo"), episode(hote="b.test")])
    code, sortie, _ = lancer(capsys, "memoire", "qualite", "--json", "--hote", "a.test")
    d = json.loads(sortie)
    assert code == 0 and d["total"] == 1 and set(d) >= {"effectifs", "trajectoires_incompletes", "derive"}
    code, sortie, _ = lancer(capsys, "memoire", "qualite", "--json", "--source", "labo")
    assert json.loads(sortie)["total"] == 2
    assert lancer(capsys, "memoire", "qualite", "--depuis", "pas-une-date")[0] == 2
    with pytest.raises(SystemExit) as sortie_argparse:
        cli.main(["memoire", "qualite", "--source", "inconnue"])
    assert sortie_argparse.value.code == 2


def test_geler_puis_refuser_le_meme_nom(capsys):
    remplir([episode(), episode()])
    code, texte, _ = lancer(capsys, "memoire", "geler", "jeu-1")
    assert code == 0 and "jeu-1" in texte
    manifeste = json.loads((racine() / "instantanes" / "jeu-1" / "manifeste.json").read_text(encoding="utf-8"))
    assert manifeste["effectifs"]["total"] == 2
    assert lancer(capsys, "memoire", "geler", "jeu-1")[0] == 2  # un instantané ne se réécrit jamais
    assert lancer(capsys, "memoire", "geler", "Nom Invalide")[0] == 2


def test_oublier_un_hote(capsys):
    remplir([episode(hote="a.test"), episode(hote="b.test")])
    lancer(capsys, "memoire", "geler", "jeu-1")
    code, sortie, _ = lancer(capsys, "memoire", "oublier", "--hote", "a.test", "--json")
    d = json.loads(sortie)
    assert code == 0 and d["episodes_retires"] == 1 and d["instantanes_reecrits"] == ["jeu-1"]
    with pytest.raises(SystemExit) as sortie_argparse:
        cli.main(["memoire", "oublier"])
    assert sortie_argparse.value.code == 2


def test_exporter_des_episodes_en_json_lines(capsys, tmp_path):
    remplir([episode(), episode()])
    code, sortie, _ = lancer(capsys, "memoire", "exporter")
    lignes = [json.loads(ligne) for ligne in sortie.splitlines()]
    assert code == 0 and len(lignes) == 2 and {"id", "issue", "observation_avant"} <= set(lignes[0])
    fichier = tmp_path / "export.jsonl"
    assert lancer(capsys, "memoire", "exporter", "--sortie", str(fichier))[0] == 0
    assert len(fichier.read_text(encoding="ascii").splitlines()) == 2
    lancer(capsys, "memoire", "geler", "jeu-1")
    code, sortie, _ = lancer(capsys, "memoire", "exporter", "--instantane", "jeu-1")
    assert code == 0 and len(sortie.splitlines()) == 2
    assert lancer(capsys, "memoire", "exporter", "--instantane", "absent")[0] == 2


def test_export_garde_le_journal_de_decision_dans_les_deux_formats(capsys):
    tirage = {"rapide": 0.5, "navigateur": 0.3, "navigateur-identite": 0.2}
    remplir([episode(propension=0.5, distribution=tirage, politique="regles-memoire", version_politique="3")])
    champs = {"politique": "regles-memoire", "version_politique": "3", "propension": 0.5, "distribution": tirage}
    _, sortie, _ = lancer(capsys, "memoire", "exporter")
    [un] = map(json.loads, sortie.splitlines())
    assert {k: un[k] for k in champs} == champs
    assert un["actions_possibles"] == ["rapide", "navigateur", "navigateur-identite"]
    _, sortie, _ = lancer(capsys, "memoire", "exporter", "--format", "sequences")
    [trajectoire] = map(json.loads, sortie.splitlines())
    [dans_trajectoire] = trajectoire["episodes"]
    assert {k: dans_trajectoire[k] for k in champs} == champs
    assert dans_trajectoire["actions_possibles"] == ["rapide", "navigateur", "navigateur-identite"]


def test_export_sequences_ordonne_et_marque_l_incompletude(capsys):
    remplir([
        episode(identite="v1", sequence=2, horodatage=MAINTENANT - 10),
        episode(identite="v1", sequence=1, horodatage=MAINTENANT - 20),
        episode(identite="v2", sequence=1, horodatage=MAINTENANT - 20),
        episode(identite="v2", sequence=3, horodatage=MAINTENANT - 10),  # la 2 manque : un trou
    ], numeroter=False)  # fmt: skip
    code, sortie, _ = lancer(capsys, "memoire", "exporter", "--format", "sequences")
    trajectoires = {t["identite"]: t for t in map(json.loads, sortie.splitlines())}
    assert code == 0 and set(trajectoires) == {"v1", "v2"}
    v1, v2 = trajectoires["v1"], trajectoires["v2"]
    assert [e["sequence"] for e in v1["episodes"]] == [1, 2] and v1["incomplete"] is False
    assert v1["debut"] == MAINTENANT - 20 and v1["fin"] == MAINTENANT - 10
    assert v1["version_schema"] == 1 and v1["version_observation"] == 1 and v1["hote"] == "exemple.test"
    assert v2["incomplete"] is True and "trou_de_sequence" in v2["raisons"]


def test_exporter_exclut_le_sensible(capsys, tmp_path):
    remplir(
        [episode(passe="propre"), episode(passe="secrete", mission=MARQUEUR)],
        passes={"propre": False, "secrete": True},
    )
    code, sortie, _ = lancer(capsys, "memoire", "exporter")
    assert code == 0 and len(sortie.splitlines()) == 1 and MARQUEUR not in sortie
    code, sortie, _ = lancer(capsys, "memoire", "exporter", "--format", "sequences")
    assert code == 0 and MARQUEUR not in sortie
    assert lancer(capsys, "memoire", "geler", "tout")[0] == 2  # un épisode sensible n'entre dans aucun instantané
    assert lancer(capsys, "memoire", "geler", "propre", "--mission", "essai")[0] == 0
    for fichier in (racine() / "instantanes").rglob("*"):
        if fichier.is_file():
            assert MARQUEUR not in fichier.read_text(encoding="utf-8")
    # La mémoire privée d'une mission sensible ne sort qu'avec son identifiant.
    identifiant = "sensible-20261202-0badcafe"
    remplir([episode(passe="privee", mission=MARQUEUR)], chemin=racine() / "sensible" / f"{identifiant}.sqlite3")
    code, sortie, _ = lancer(capsys, "memoire", "exporter")
    assert MARQUEUR not in sortie
    code, sortie, _ = lancer(capsys, "memoire", "exporter", "--sensible", identifiant)
    assert code == 0 and MARQUEUR in sortie and len(sortie.splitlines()) == 1
    assert lancer(capsys, "memoire", "exporter", "--sensible", "sensible-20261202-00000000")[0] == 2
    assert lancer(capsys, "memoire", "exporter", "--sensible", "../hors")[0] == 2
    assert lancer(capsys, "memoire", "exporter", "--sensible", identifiant, "--instantane", "propre")[0] == 2


def test_juger_les_temoins(capsys):
    remplir([episode(hote="a.test", horodatage=MAINTENANT - 5 * JOUR, issue=i) for i in ("ok", "ok", "vide")])
    remplir([episode(hote="b.test", horodatage=MAINTENANT - JOUR, issue=i) for i in ("ok", "bloque")])
    lancer(capsys, "memoire", "geler", "entr", "--hote", "a.test")
    lancer(capsys, "memoire", "geler", "eval", "--hote", "b.test")
    code, sortie, _ = lancer(capsys, "memoire", "juger", "entr", "eval", "--json")
    d = json.loads(sortie)
    assert code == 0 and set(d["temoins"]) == {"frequence_globale", "frequence_hote"}
    assert d["temoins"]["frequence_globale"]["effectif"] == 2 and d["evaluation"]["hotes"] == ["b.test"]
    assert d["entrainement"]["empreinte"].startswith("sha256:")
    code, texte, _ = lancer(capsys, "memoire", "juger", "entr", "eval")
    assert code == 0 and "frequence_hote" in texte


def test_juger_refuse_hotes_communs(capsys):
    remplir([
        episode(hote="a.test", passe="p1", horodatage=MAINTENANT - 5 * JOUR),
        episode(hote="a.test", passe="p2", horodatage=MAINTENANT),
    ])  # fmt: skip
    jour = lambda decalage: time.strftime("%Y-%m-%d", time.localtime(MAINTENANT - decalage * JOUR))  # noqa: E731
    assert lancer(capsys, "memoire", "geler", "entr", "--jusqu-a", jour(3))[0] == 0
    assert lancer(capsys, "memoire", "geler", "eval", "--depuis", jour(2))[0] == 0
    code, _, erreur = lancer(capsys, "memoire", "juger", "entr", "eval")
    assert code == 2 and "a.test" in erreur


def test_juger_refuse_periodes_communes(capsys):
    remplir([episode(hote="a.test", horodatage=MAINTENANT - 5 * JOUR), episode(hote="a.test", horodatage=MAINTENANT)])
    remplir([episode(hote="b.test", horodatage=MAINTENANT - 2 * JOUR)])
    lancer(capsys, "memoire", "geler", "entr", "--hote", "a.test")
    lancer(capsys, "memoire", "geler", "eval", "--hote", "b.test")
    code, _, erreur = lancer(capsys, "memoire", "juger", "entr", "eval")
    assert code == 2 and "période" in erreur
    assert lancer(capsys, "memoire", "juger", "entr", "absent")[0] == 2


def test_juger_refuse_une_journee_commune(capsys):
    midi = datetime.combine(date.today() - timedelta(days=3), datetime.min.time()).timestamp() + 12 * 3600
    remplir([episode(hote="a.test", horodatage=midi - 3600)])  # 11 h
    remplir([episode(hote="b.test", horodatage=midi + 3600)])  # 13 h, le même jour : les périodes ne se croisent pas
    lancer(capsys, "memoire", "geler", "entr", "--hote", "a.test")
    lancer(capsys, "memoire", "geler", "eval", "--hote", "b.test")
    code, _, erreur = lancer(capsys, "memoire", "juger", "entr", "eval")
    assert code == 2 and "journée commune" in erreur
