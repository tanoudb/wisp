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


# ── budget gardé entre deux passes (`--budget`) ────────────────────────────────────────────────
def _plan_budget(tmp_path: Path) -> Path:
    """a : un hôte au plafond de 2 (marge 0,8 : une requête permise, puis son seuil) ; b : plafond de 5."""
    for nom in ("a", "b"):
        (tmp_path / f"{nom}.yaml").write_text("recette: 1\n", encoding="utf-8")
    chemin = tmp_path / "sources.yaml"
    chemin.write_text(
        yaml.safe_dump(
            {
                "sources": [
                    {
                        "nom": "a",
                        "recette": "a.yaml",
                        "hote": "a.test",
                        "protection": "ouverte",
                        "cout": 1,
                        "plafond": 2,
                    },
                    {
                        "nom": "b",
                        "recette": "b.yaml",
                        "hote": "b.test",
                        "protection": "ouverte",
                        "cout": 2,
                        "plafond": 5,
                    },
                ],
                "fenetre_s": 3600,
                "marge": 0.8,
            }
        ),
        encoding="utf-8",
    )
    return chemin


def test_le_budget_garde_entre_deux_passes(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("FAUX_CODE_A", "0")
    monkeypatch.setenv("FAUX_CODE_B", "0")
    budget = tmp_path / "budget.json"
    plan = str(_plan_budget(tmp_path))
    commande = _commande(tmp_path)
    # 1re passe : les deux sources sont essayées (1 requête chacune), le fichier est écrit
    args_1 = [plan, "--sortie", str(tmp_path / "out-1"), "--commande", commande, "--budget", str(budget)]
    assert recolter.main(args_1) == 0
    sortie_1 = capsys.readouterr().out
    assert "a : code 0 (réussi)" in sortie_1 and "b : code 0 (réussi)" in sortie_1
    etat = json.loads(budget.read_text(encoding="utf-8"))
    assert etat["version"] == 1 and [e[1] for e in etat["evenements"]] == ["a.test", "b.test"]
    # 2e passe : a.test est à son seuil (une requête sur un plafond de 2, marge 0,8), b.test a encore du budget
    args_2 = [plan, "--sortie", str(tmp_path / "out-2"), "--commande", commande, "--budget", str(budget)]
    assert recolter.main(args_2) == 0
    sortie_2 = capsys.readouterr().out
    assert "Budget relu : 2 événement(s) encore dans la fenêtre." in sortie_2
    assert "a : code 0 (à son seuil, laissée)" in sortie_2
    assert "b : code 0 (réussi)" in sortie_2
    assert "Une seule source retenue (b) : rien à recouper." in sortie_2
    etat = json.loads(budget.read_text(encoding="utf-8"))
    assert [e[1] for e in etat["evenements"]] == ["a.test", "b.test", "b.test"]


def test_sans_budget_la_deuxieme_passe_reessaie_la_source_a_son_seuil(tmp_path, monkeypatch, capsys):
    """Sans `--budget`, le budget est oublié d'une passe à l'autre : a.test est réessayé."""
    monkeypatch.setenv("FAUX_CODE_A", "0")
    monkeypatch.setenv("FAUX_CODE_B", "0")
    plan = str(_plan_budget(tmp_path))
    commande = _commande(tmp_path)
    assert recolter.main([plan, "--sortie", str(tmp_path / "out-1"), "--commande", commande]) == 0
    capsys.readouterr()
    assert recolter.main([plan, "--sortie", str(tmp_path / "out-2"), "--commande", commande]) == 0
    sortie_2 = capsys.readouterr().out
    assert "a : code 0 (réussi)" in sortie_2
    assert "b : code 0 (réussi)" in sortie_2
    assert not any(tmp_path.glob("*.json"))  # aucun fichier de budget écrit sans l'option


def test_a_blanc_ni_ne_lit_ni_n_ecrit_le_budget(tmp_path, capsys):
    budget = tmp_path / "budget.json"
    budget.write_text("{pas du json", encoding="utf-8")  # même illisible, --a-blanc ne le lit pas
    assert (
        recolter.main(
            [str(_plan_budget(tmp_path)), "--sortie", str(tmp_path / "out"), "--a-blanc", "--budget", str(budget)]
        )
        == 0
    )
    assert budget.read_text(encoding="utf-8") == "{pas du json"
    assert len(capsys.readouterr().out.splitlines()) == 2


def test_un_budget_illisible_arrete_avant_toute_source(tmp_path, capsys):
    budget = tmp_path / "budget.json"
    budget.write_text("{pas du json", encoding="utf-8")
    sortie = tmp_path / "out"
    code = recolter.main(
        [
            str(_plan_budget(tmp_path)),
            "--sortie",
            str(sortie),
            "--commande",
            _commande(tmp_path),
            "--budget",
            str(budget),
        ]
    )
    assert code == 1
    assert "Budget illisible" in capsys.readouterr().err
    assert not sortie.exists()  # aucune source n'est essayée
