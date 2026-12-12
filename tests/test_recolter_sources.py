"""Le lanceur multi-source de bout en bout : plan, ordre, repli, fusion (`scripts/recolter_sources.py`)."""

from __future__ import annotations

import importlib.util
import json
import shlex
import sys
from pathlib import Path

import yaml

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE / "scripts"))
_SPEC = importlib.util.spec_from_file_location("recolter_sources", RACINE / "scripts" / "recolter_sources.py")
recolter = importlib.util.module_from_spec(_SPEC)
sys.modules["recolter_sources"] = recolter
_SPEC.loader.exec_module(recolter)

FAUX = """
import json, os, sys
from pathlib import Path
args = sys.argv[1:]
sortie = Path(args[args.index("--sortie") + 1])
nom = args[args.index("--nom") + 1]
code = int(os.environ.get("FAUX_CODE_" + nom.upper(), "0"))
passe = sortie / "passe-001"
passe.mkdir(parents=True, exist_ok=True)
if code == 0:
    ligne = json.dumps({"lien": "A1", "titre": "T", "prix": 1}, ensure_ascii=False)
    (passe / "items.jsonl").write_text(ligne + chr(10), encoding="utf-8")
    (passe / "resume.json").write_text(json.dumps({"pages": {"faites": 1}}), encoding="utf-8")
raise SystemExit(code)
"""


def _plan(tmp_path: Path) -> Path:
    for nom in ("a", "b"):
        (tmp_path / f"{nom}.yaml").write_text("recette: 1\n", encoding="utf-8")
    chemin = tmp_path / "sources.yaml"
    chemin.write_text(
        yaml.safe_dump(
            {
                "sources": [
                    {"nom": "a", "recette": "a.yaml", "hote": "a.test", "protection": "ouverte", "cout": 1},
                    {"nom": "b", "recette": "b.yaml", "hote": "b.test", "protection": "ouverte", "cout": 2},
                ]
            }
        ),
        encoding="utf-8",
    )
    return chemin


def _commande(tmp_path: Path) -> str:
    faux = tmp_path / "faux_wisp.py"
    faux.write_text(FAUX, encoding="utf-8")
    return f"{shlex.quote(sys.executable)} {shlex.quote(str(faux))}"


def test_deux_sources_reussies_sont_fusionnees(tmp_path, monkeypatch):
    monkeypatch.setenv("FAUX_CODE_A", "0")
    monkeypatch.setenv("FAUX_CODE_B", "0")
    sortie = tmp_path / "out"
    code = recolter.main([str(_plan(tmp_path)), "--sortie", str(sortie), "--commande", _commande(tmp_path)])
    assert code == 0
    fusion = [
        json.loads(ligne) for ligne in (sortie / "fusion" / "fusion.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    assert fusion[0]["lien"] == "A1"
    assert fusion[0]["_statuts"]["titre"] == "accord"
    assert fusion[0]["_sources"] == ["a", "b"]


def test_une_source_en_echec_laisse_l_autre_et_pas_de_fusion(tmp_path, monkeypatch):
    monkeypatch.setenv("FAUX_CODE_A", "0")
    monkeypatch.setenv("FAUX_CODE_B", "3")
    sortie = tmp_path / "out"
    code = recolter.main([str(_plan(tmp_path)), "--sortie", str(sortie), "--commande", _commande(tmp_path)])
    assert code == 0
    assert not (sortie / "fusion").exists()


def test_toutes_les_sources_en_echec_donnent_le_code_1(tmp_path, monkeypatch):
    monkeypatch.setenv("FAUX_CODE_A", "3")
    monkeypatch.setenv("FAUX_CODE_B", "1")
    sortie = tmp_path / "out"
    assert recolter.main([str(_plan(tmp_path)), "--sortie", str(sortie), "--commande", _commande(tmp_path)]) == 1


def test_a_blanc_affiche_l_ordre_sans_rien_lancer(tmp_path, capsys):
    sortie = tmp_path / "out"
    assert recolter.main([str(_plan(tmp_path)), "--sortie", str(sortie), "--a-blanc"]) == 0
    lignes = capsys.readouterr().out.splitlines()
    assert len(lignes) == 2 and all("recolte lancer" in ligne for ligne in lignes)
    assert "a.yaml" in lignes[0]  # la source la moins chère d'abord
    assert not sortie.exists()
