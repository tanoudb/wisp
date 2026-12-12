"""Fusion de sources : accord, majorité, unique, divergence, absent, et écriture des sorties."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE / "scripts"))
_SPEC = importlib.util.spec_from_file_location("fusionner_sources", RACINE / "scripts" / "fusionner_sources.py")
fusion = importlib.util.module_from_spec(_SPEC)
sys.modules["fusionner_sources"] = fusion
_SPEC.loader.exec_module(fusion)


def _ecrire(dossier: Path, nom: str, lignes: list[dict]) -> Path:
    dossier.mkdir(parents=True, exist_ok=True)
    chemin = dossier / nom
    chemin.write_text("".join(json.dumps(ligne, ensure_ascii=False) + "\n" for ligne in lignes), encoding="utf-8")
    return chemin


def _sources(tmp_path: Path) -> list[fusion.Source]:
    a = _ecrire(
        tmp_path / "a",
        "items.jsonl",
        [
            {"lien": "A1", "titre": "Paire Alpha", "prix": 190, "ville": "Paris", "description": "belle"},
            {"lien": "A2", "titre": "Paire Beta", "prix": 110, "ville": "Lyon", "surface": 40},
            {"lien": "A3", "titre": "Seule", "prix": 50},
        ],
    )
    b = _ecrire(
        tmp_path / "b",
        "items.jsonl",
        [
            {"lien": "A1", "titre": "paire  alpha", "prix": 190, "ville": "Paris", "description": "belle"},
            {"lien": "A2", "titre": "Paire Beta", "prix": 120, "ville": "Lyon", "surface": 45},
        ],
    )
    c = _ecrire(
        tmp_path / "c",
        "items.jsonl",
        [
            {"lien": "A1", "titre": "Paire Alpha", "prix": 190, "ville": "Marseille"},
            {"lien": "A2", "titre": "Paire Beta", "prix": 110, "ville": "Lyon"},
        ],
    )
    return fusion.lire_sources([f"a={a}", f"b={b}", f"c={c}"])


def test_accord_majorite_unique_et_divergence(tmp_path):
    fusions = {f.cle: f for f in fusion.fusionner(_sources(tmp_path), "lien")}
    assert set(fusions) == {"A1", "A2", "A3"}
    # A1 : titre accord malgré la casse et les espaces, ville majoritaire (Paris 2 contre Marseille 1)
    assert fusions["A1"].champs["titre"].statut == "accord"
    assert fusions["A1"].champs["ville"].statut == "majorite"
    assert fusions["A1"].champs["ville"].valeur == "Paris"
    assert [o.source for o in fusions["A1"].champs["ville"].dissidents] == ["c"]
    # A2 : prix majoritaire 110, surface 40 contre 45 sans majorité → divergence, aucune valeur
    assert fusions["A2"].champs["prix"].statut == "majorite"
    assert fusions["A2"].champs["prix"].valeur == 110
    assert fusions["A2"].champs["surface"].statut == "divergence"
    assert fusions["A2"].champs["surface"].valeur is None
    # A3 : une seule source
    assert fusions["A3"].champs["titre"].statut == "unique"


def test_la_ligne_fusionnee_ne_remplit_jamais_une_divergence(tmp_path):
    sources = _sources(tmp_path)
    fusions = {f.cle: f for f in fusion.fusionner(sources, "lien")}
    ligne = fusion.ligne_de(fusions["A2"], sources, "lien")
    assert ligne["lien"] == "A2" and ligne["prix"] == 110
    assert ligne["surface"] is None
    assert ligne["_statuts"]["surface"] == "divergence"
    assert ligne["_sources"] == ["a", "b", "c"]


def test_le_rapport_nomme_les_valeurs_de_chaque_source(tmp_path):
    sources = _sources(tmp_path)
    texte = fusion.rapport(fusion.fusionner(sources, "lien"), sources)
    assert "3 entité(s)" in texte and "3 source(s)" in texte
    assert "`A2` · **surface**" in texte and "a = 40" in texte and "b = 45" in texte


def test_les_sources_se_lisent_dans_un_dossier_de_recolte(tmp_path):
    dossier = tmp_path / "run"
    _ecrire(dossier / "sortie" / "passe-001", "items.jsonl", [{"lien": "X", "titre": "T"}])
    source = fusion.lire_source("site", dossier)
    assert source.lignes == ({"lien": "X", "titre": "T"},)


def test_une_source_en_double_ou_une_seule_sont_refusees(tmp_path):
    chemin = _ecrire(tmp_path, "items.jsonl", [{"lien": "A"}])
    with pytest.raises(fusion.SourceIllisible):
        fusion.lire_sources([f"a={chemin}"])
    with pytest.raises(fusion.SourceIllisible):
        fusion.lire_sources([f"a={chemin}", f"a={chemin}"])


def test_le_cli_ecrit_la_fusion_et_echoue_sur_divergence_si_demande(tmp_path, capsys):
    sources = _sources(tmp_path)
    sortie = tmp_path / "fusion"
    arguments: list[str] = []
    for source in sources:
        arguments += ["--source", f"{source.nom}={source.chemin}"]
    assert fusion.main([*arguments, "--sortie", str(sortie)]) == 0
    assert (sortie / "fusion.jsonl").is_file() and (sortie / "divergences.md").is_file()
    lignes = [json.loads(ligne) for ligne in (sortie / "fusion.jsonl").read_text(encoding="utf-8").splitlines()]
    assert {ligne["lien"] for ligne in lignes} == {"A1", "A2", "A3"}
    assert fusion.main([*arguments, "--sortie", str(sortie), "--echec-sur-divergence"]) == 1
    capsys.readouterr()


def test_un_yaml_de_sources_est_accepte(tmp_path):
    sources = _sources(tmp_path)
    yaml = tmp_path / "sources.yaml"
    yaml.write_text(
        "sources:\n" + "".join(f"  - nom: {s.nom}\n    chemin: {s.chemin}\n" for s in sources), encoding="utf-8"
    )
    assert len(fusion.depuis_yaml(yaml)) == 3
