"""Outil d'appariement : lecture des sources, règles YAML, sorties paires / doutes / rapport."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE / "scripts"))
_SPEC = importlib.util.spec_from_file_location("apparier_sources", RACINE / "scripts" / "apparier_sources.py")
outil = importlib.util.module_from_spec(_SPEC)
sys.modules["apparier_sources"] = outil
_SPEC.loader.exec_module(outil)

REGLES = """\
seuil: 0.75
avance: 0.1
blocage: code_postal
regles:
  - champ: adresse
    genre: adresse
    poids: 2.0
    obligatoire: true
  - champ: surface
    genre: nombre
    poids: 1.0
    tolerance: 1.0
  - champ: ville
    genre: texte
    poids: 0.5
"""


def _ecrire_jsonl(chemin: Path, lignes: list[dict]) -> Path:
    chemin.parent.mkdir(parents=True, exist_ok=True)
    chemin.write_text("".join(json.dumps(ligne, ensure_ascii=False) + "\n" for ligne in lignes), encoding="utf-8")
    return chemin


def _jeu(tmp_path: Path) -> tuple[Path, Path, Path]:
    a = _ecrire_jsonl(
        tmp_path / "a" / "items.jsonl",
        [
            {"ref": "a-1", "adresse": "12 rue de la Paix", "code_postal": "75002", "surface": 45, "ville": "Paris"},
            {"ref": "a-2", "adresse": "5 avenue Jean Jaures", "code_postal": "69001", "surface": 60, "ville": "Lyon"},
            {"ref": "a-3", "adresse": "9 rue Victor Hugo", "code_postal": "75002", "surface": 30, "ville": "Paris"},
        ],
    )
    b = _ecrire_jsonl(
        tmp_path / "b" / "items.jsonl",
        [
            {"ref": "b-1", "adresse": "12, RUE DE LA PAIX", "code_postal": 75002, "surface": 46, "ville": "Paris"},
            {"ref": "b-2", "adresse": "5 av Jean Jaures", "code_postal": 69001, "surface": 60, "ville": "Lyon"},
            {"ref": "b-3", "adresse": "77 rue des Acacias", "code_postal": 75002, "surface": 10, "ville": "Paris"},
        ],
    )
    regles = tmp_path / "regles.yaml"
    regles.write_text(REGLES, encoding="utf-8")
    return a, b, regles


def test_appariement_bout_en_bout_ecrit_les_paires_le_rapport_et_aucun_doute(tmp_path):
    a, b, regles = _jeu(tmp_path)
    sortie = tmp_path / "sortie"
    code = outil.main(
        [
            "--gauche",
            f"site-a={a}",
            "--droite",
            f"site-b={b}",
            "--regles",
            str(regles),
            "--identifiant",
            "ref",
            "--sortie",
            str(sortie),
        ]
    )
    assert code == 0
    paires = [json.loads(ligne) for ligne in (sortie / "appariement.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [(p["gauche"], p["droite"]) for p in paires] == [("a-1", "b-1"), ("a-2", "b-2")]
    assert paires[0]["score"] == pytest.approx(1.0)
    assert paires[0]["identiques"] == ["adresse", "surface", "ville"]
    # a-2 / b-2 : adresse 3/5, surface et ville identiques -> (2×3/5 + 1 + 0,5) / 3,5
    assert paires[1]["score"] == pytest.approx((2 * 3 / 5 + 1.5) / 3.5)
    assert paires[1]["differents"] == ["adresse"]
    assert (sortie / "doutes.jsonl").read_text(encoding="utf-8") == ""
    texte = (sortie / "rapport.md").read_text(encoding="utf-8")
    assert "| paires retenues | 2 |" in texte
    assert "| doutes | 0 |" in texte
    assert "| gauche sans paire | 1 |" in texte
    assert "| droite sans paire | 1 |" in texte
    assert "| paires évaluées | 5 |" in texte
    assert "gauche : site-a (3 ligne(s))" in texte
    assert "blocage : code_postal" in texte
    assert "seuil : 0,750 · avance : 0,100" in texte
    assert "`a-1` ↔ `b-1`" in texte


def test_un_doute_est_ecrit_et_echec_sur_doute_donne_le_code_1(tmp_path):
    a, _, regles = _jeu(tmp_path)
    # deux fiches de droite, mêmes champs : égalité de score -> doute, jamais un choix au hasard
    b = _ecrire_jsonl(
        tmp_path / "b2" / "items.jsonl",
        [
            {"ref": "b-1", "adresse": "12 rue de la Paix", "code_postal": "75002", "surface": 45, "ville": "Paris"},
            {"ref": "b-2", "adresse": "12 rue de la Paix", "code_postal": "75002", "surface": 45, "ville": "Paris"},
        ],
    )
    sortie = tmp_path / "sans"
    assert (
        outil.main(
            [
                "--gauche",
                f"site-a={a}",
                "--droite",
                f"site-b={b}",
                "--regles",
                str(regles),
                "--identifiant",
                "ref",
                "--sortie",
                str(sortie),
            ]
        )
        == 0
    )
    paires = [json.loads(ligne) for ligne in (sortie / "appariement.jsonl").read_text(encoding="utf-8").splitlines()]
    assert paires == []
    doutes = [json.loads(ligne) for ligne in (sortie / "doutes.jsonl").read_text(encoding="utf-8").splitlines()]
    assert len(doutes) == 1
    assert doutes[0]["gauche"] == "a-1"
    assert "à égalité" in doutes[0]["raison"]
    texte = (sortie / "rapport.md").read_text(encoding="utf-8")
    assert "Doutes (jamais appariés)" in texte
    assert "à égalité" in texte
    sortie2 = tmp_path / "avec"
    assert (
        outil.main(
            [
                "--gauche",
                f"site-a={a}",
                "--droite",
                f"site-b={b}",
                "--regles",
                str(regles),
                "--identifiant",
                "ref",
                "--sortie",
                str(sortie2),
                "--echec-sur-doute",
            ]
        )
        == 1
    )


def test_un_dossier_de_recolte_est_lu(tmp_path):
    a, b, regles = _jeu(tmp_path)
    recolte = tmp_path / "recolte"
    passe = recolte / "passe-001" / "items.jsonl"
    passe.parent.mkdir(parents=True)
    passe.write_text(b.read_text(encoding="utf-8"), encoding="utf-8")
    sortie = tmp_path / "sortie"
    assert (
        outil.main(
            [
                "--gauche",
                f"site-a={a}",
                "--droite",
                f"site-b={recolte}",
                "--regles",
                str(regles),
                "--identifiant",
                "ref",
                "--sortie",
                str(sortie),
            ]
        )
        == 0
    )
    paires = [json.loads(ligne) for ligne in (sortie / "appariement.jsonl").read_text(encoding="utf-8").splitlines()]
    assert len(paires) == 2


def test_une_ligne_sans_identifiant_ou_en_double_est_refusee(tmp_path, capsys):
    _, _, regles = _jeu(tmp_path)
    a = _ecrire_jsonl(
        tmp_path / "sans-id" / "items.jsonl",
        [{"adresse": "12 rue de la Paix"}, {"ref": "a-1", "adresse": "12 rue de la Paix"}],
    )
    b = _ecrire_jsonl(tmp_path / "b" / "items.jsonl", [{"ref": "b-1", "adresse": "12 rue de la Paix"}])
    with pytest.raises(SystemExit) as ex:
        outil.main(
            [
                "--gauche",
                f"site-a={a}",
                "--droite",
                f"site-b={b}",
                "--regles",
                str(regles),
                "--identifiant",
                "ref",
                "--sortie",
                str(tmp_path / "s"),
            ]
        )
    assert ex.value.code == 2
    assert "identifiant 'ref' absent ou vide" in capsys.readouterr().err
    double = _ecrire_jsonl(
        tmp_path / "double" / "items.jsonl",
        [{"ref": "a-1", "adresse": "x"}, {"ref": "a-1", "adresse": "y"}],
    )
    with pytest.raises(SystemExit) as ex:
        outil.main(
            [
                "--gauche",
                f"site-a={double}",
                "--droite",
                f"site-b={b}",
                "--regles",
                str(regles),
                "--identifiant",
                "ref",
                "--sortie",
                str(tmp_path / "s2"),
            ]
        )
    assert ex.value.code == 2
    assert "donné deux fois" in capsys.readouterr().err


def test_une_source_mal_demandee_ou_vide_est_refusee(tmp_path, capsys):
    _, b, regles = _jeu(tmp_path)
    with pytest.raises(SystemExit) as ex:
        outil.main(
            ["--gauche", "site-a", "--droite", f"site-b={b}", "--regles", str(regles), "--sortie", str(tmp_path / "s")]
        )
    assert ex.value.code == 2
    assert "NOM=CHEMIN" in capsys.readouterr().err
    vide = tmp_path / "vide.jsonl"
    vide.write_text("\n\n", encoding="utf-8")
    with pytest.raises(SystemExit) as ex:
        outil.main(
            [
                "--gauche",
                f"site-a={vide}",
                "--droite",
                f"site-b={b}",
                "--regles",
                str(regles),
                "--sortie",
                str(tmp_path / "s"),
            ]
        )
    assert ex.value.code == 2
    assert "aucune ligne" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("texte", "attendu"),
    [
        ("seuil: 0.75\nregles:\n  - champ: ville\n    genre: inconnu\n", "genre"),
        ("seuil: 0.75\nregles:\n  - champ: ville\n    poids: 0\n", "poids"),
        ("seuil: 0.75\nregles:\n  - champ: ville\n    tolérance: 1\n", "inconnue"),
        ("regles:\n  - champ: ville\n", "seuil"),
        ("seuil: 0.75\nregles: []\n", "regles"),
        ("seuil: 0.75\nblocage: ' '\nregles:\n  - champ: ville\n", "blocage"),
        ("- liste\n", "dictionnaire"),
    ],
)
def test_un_fichier_de_regles_mal_ecrit_est_refuse_et_dit(tmp_path, capsys, texte, attendu):
    a, b, _ = _jeu(tmp_path)
    regles = tmp_path / "mauvais.yaml"
    regles.write_text(texte, encoding="utf-8")
    with pytest.raises(SystemExit) as ex:
        outil.main(
            [
                "--gauche",
                f"site-a={a}",
                "--droite",
                f"site-b={b}",
                "--regles",
                str(regles),
                "--identifiant",
                "ref",
                "--sortie",
                str(tmp_path / "s"),
            ]
        )
    assert ex.value.code == 2
    assert attendu in capsys.readouterr().err


def test_une_regle_sans_champ_ou_un_seuil_hors_bornes_sont_refuses(tmp_path, capsys):
    a, b, _ = _jeu(tmp_path)
    for texte, attendu in [
        ("seuil: 0.75\nregles:\n  - genre: texte\n", "champ"),
        ("seuil: 0\nregles:\n  - champ: ville\n", "seuil"),
    ]:
        regles = tmp_path / "mauvais.yaml"
        regles.write_text(texte, encoding="utf-8")
        with pytest.raises(SystemExit):
            outil.main(
                [
                    "--gauche",
                    f"site-a={a}",
                    "--droite",
                    f"site-b={b}",
                    "--regles",
                    str(regles),
                    "--identifiant",
                    "ref",
                    "--sortie",
                    str(tmp_path / "s"),
                ]
            )
        assert attendu in capsys.readouterr().err
