"""Fusion appariée : clé commune écrite sur chaque paire, lignes sans paire seules, doutes dits."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE / "scripts"))
_SPEC = importlib.util.spec_from_file_location(
    "fusionner_sources_appariee", RACINE / "scripts" / "fusionner_sources.py"
)
fusion = importlib.util.module_from_spec(_SPEC)
sys.modules["fusionner_sources_appariee"] = fusion
_SPEC.loader.exec_module(fusion)

_SPEC_APPARIER = importlib.util.spec_from_file_location(
    "apparier_sources_partage", RACINE / "scripts" / "apparier_sources.py"
)
outil_partage = importlib.util.module_from_spec(_SPEC_APPARIER)
sys.modules["apparier_sources_partage"] = outil_partage
_SPEC_APPARIER.loader.exec_module(outil_partage)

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
  - champ: pieces
    genre: nombre
    poids: 0.5
  - champ: titre
    genre: texte
    poids: 1.0
"""


def _ecrire_jsonl(chemin: Path, lignes: list[dict]) -> Path:
    chemin.parent.mkdir(parents=True, exist_ok=True)
    chemin.write_text("".join(json.dumps(ligne, ensure_ascii=False) + "\n" for ligne in lignes), encoding="utf-8")
    return chemin


def _jeu(tmp_path: Path) -> tuple[Path, Path, Path]:
    a = _ecrire_jsonl(
        tmp_path / "a" / "items.jsonl",
        [
            {
                "ref": "a-1",
                "titre": "Paire Alpha",
                "adresse": "12 rue de la Paix",
                "code_postal": "75002",
                "surface": 45,
                "pieces": 2,
            },
            {
                "ref": "a-2",
                "titre": "Paire Beta",
                "adresse": "5 avenue Jean Jaures",
                "code_postal": "69001",
                "surface": 60,
                "pieces": 3,
            },
            {
                "ref": "a-3",
                "titre": "Seule A",
                "adresse": "9 rue Victor Hugo",
                "code_postal": "75002",
                "surface": 30,
                "pieces": 1,
            },
        ],
    )
    b = _ecrire_jsonl(
        tmp_path / "b" / "items.jsonl",
        [
            {
                "ref": "b-1",
                "titre": "paire  alpha",
                "adresse": "12 RUE DE LA PAIX",
                "code_postal": "75002",
                "surface": 45,
                "pieces": 2,
            },
            {
                "ref": "b-2",
                "titre": "Paire Beta",
                "adresse": "5 av Jean Jaures",
                "code_postal": "69001",
                "surface": 60,
                "pieces": 3,
            },
            {
                "ref": "b-3",
                "titre": "Seule B",
                "adresse": "77 rue des Acacias",
                "code_postal": "75002",
                "surface": 10,
                "pieces": 1,
            },
        ],
    )
    regles = tmp_path / "regles.yaml"
    regles.write_text(REGLES, encoding="utf-8")
    return a, b, regles


def _lignes(chemin: Path) -> list[dict]:
    return [json.loads(ligne) for ligne in chemin.read_text(encoding="utf-8").splitlines() if ligne.strip()]


def _arguments(a: Path, b: Path, regles: Path, sortie: Path, *options: str) -> list[str]:
    return ["--source", f"a={a}", "--source", f"b={b}", *options, "--apparier", str(regles), "--sortie", str(sortie)]


def test_appariement_bout_en_bout_ecrit_cle_commune_et_garde_les_lignes_seules(tmp_path):
    a, b, regles = _jeu(tmp_path)
    sortie = tmp_path / "sortie"
    assert fusion.main(_arguments(a, b, regles, sortie, "--prefixe", "apparie")) == 0
    lignes = {ligne["lien"]: ligne for ligne in _lignes(sortie / "fusion.jsonl")}
    assert set(lignes) == {"apparie-0001", "apparie-0002", "apparie-0003", "apparie-0004"}
    # a-1 / b-1 : même adresse, même surface, mêmes pièces, même titre (casse et espaces près) ; seul `ref` diverge
    paire1 = lignes["apparie-0001"]
    assert paire1["_sources"] == ["a", "b"]
    assert paire1["_statuts"]["ref"] == "divergence" and paire1["ref"] is None
    assert paire1["_statuts"]["adresse"] == "accord" and paire1["adresse"] == "12 rue de la Paix"
    assert paire1["_statuts"]["titre"] == "accord" and paire1["titre"] == "Paire Alpha"
    assert paire1["_statuts"]["surface"] == "accord" and paire1["surface"] == 45
    assert paire1["_statuts"]["pieces"] == "accord" and paire1["pieces"] == 2
    # a-2 / b-2 : appariés par les champs, mais la fusion dit la divergence d'adresse (avenue / av.)
    paire2 = lignes["apparie-0002"]
    assert paire2["_sources"] == ["a", "b"]
    assert paire2["_statuts"]["adresse"] == "divergence" and paire2["adresse"] is None
    assert paire2["_statuts"]["ref"] == "divergence"
    assert paire2["_statuts"]["surface"] == "accord" and paire2["surface"] == 60
    assert paire2["_statuts"]["pieces"] == "accord" and paire2["pieces"] == 3
    # a-3 : sans paire, reste seule avec sa propre clé et toutes ses valeurs en « unique »
    seule_a = lignes["apparie-0003"]
    assert seule_a["_sources"] == ["a"]
    assert set(seule_a["_statuts"].values()) == {"unique"}
    assert seule_a["ref"] == "a-3" and seule_a["adresse"] == "9 rue Victor Hugo"
    # b-3 : sans paire, reste seule de son côté
    seule_b = lignes["apparie-0004"]
    assert seule_b["_sources"] == ["b"]
    assert set(seule_b["_statuts"].values()) == {"unique"}
    assert seule_b["ref"] == "b-3" and seule_b["adresse"] == "77 rue des Acacias"
    # aucun doute, fichier vide
    assert (sortie / "doutes.jsonl").read_text(encoding="utf-8") == ""
    texte = (sortie / "divergences.md").read_text(encoding="utf-8")
    assert "2 paire(s) appariée(s) · 0 doute(s) · 1 ligne(s) de a sans paire · 1 ligne(s) de b sans paire" in texte
    assert "4 entité(s) · 2 source(s) : a, b" in texte
    assert "**2 entité(s) avec au moins une divergence.**" in texte
    assert '- `apparie-0001` · **ref** : a = "a-1" · b = "b-1"' in texte
    assert '- `apparie-0002` · **adresse** : a = "5 avenue Jean Jaures" · b = "5 av Jean Jaures"' in texte
    assert "## Doutes" not in texte
    assert "## Lignes sans paire (gardées seules)" in texte
    assert "- a : 1 ligne(s) sans paire — `a:3`" in texte
    assert "- b : 1 ligne(s) sans paire — `b:3`" in texte


def test_le_prefixe_reglable_change_les_cles_generees(tmp_path):
    a, b, regles = _jeu(tmp_path)
    sortie = tmp_path / "sortie"
    assert fusion.main(_arguments(a, b, regles, sortie, "--prefixe", "lot")) == 0
    cles = {ligne["lien"] for ligne in _lignes(sortie / "fusion.jsonl")}
    assert cles == {"lot-0001", "lot-0002", "lot-0003", "lot-0004"}
    texte = (sortie / "divergences.md").read_text(encoding="utf-8")
    assert '- `lot-0001` · **ref** : a = "a-1" · b = "b-1"' in texte
    assert "`apparie-" not in texte


def test_un_doute_n_est_jamais_apparie_et_dit_dans_les_deux_sorties(tmp_path):
    a = _ecrire_jsonl(
        tmp_path / "a" / "items.jsonl",
        [
            {"ref": "a-1", "adresse": "12 rue de la Paix", "code_postal": "75002", "surface": 45, "pieces": 2},
            {"ref": "a-2", "adresse": "5 avenue Jean Jaures", "code_postal": "69001", "surface": 60, "pieces": 3},
        ],
    )
    b = _ecrire_jsonl(
        tmp_path / "b" / "items.jsonl",
        [
            {"ref": "b-1", "adresse": "12 rue de la Paix", "code_postal": "75002", "surface": 45, "pieces": 2},
            {"ref": "b-2", "adresse": "12 rue de la Paix", "code_postal": "75002", "surface": 45, "pieces": 2},
        ],
    )
    regles = tmp_path / "regles.yaml"
    regles.write_text(REGLES, encoding="utf-8")
    sortie = tmp_path / "sans"
    assert fusion.main(_arguments(a, b, regles, sortie)) == 0
    fusions = _lignes(sortie / "fusion.jsonl")
    assert {ligne["lien"] for ligne in fusions} == {
        "apparie-0001",
        "apparie-0002",
        "apparie-0003",
        "apparie-0004",
    }
    assert all(ligne["_sources"] and len(ligne["_sources"]) == 1 for ligne in fusions)
    assert all(set(ligne["_statuts"].values()) == {"unique"} for ligne in fusions)
    doutes = _lignes(sortie / "doutes.jsonl")
    assert len(doutes) == 1
    assert doutes[0]["gauche"] == "a:1" and doutes[0]["droite"] == "b:1"
    assert doutes[0]["score"] == pytest.approx(1.0)
    assert "à égalité avec b:2" in doutes[0]["raison"]
    texte = (sortie / "divergences.md").read_text(encoding="utf-8")
    assert "0 paire(s) appariée(s) · 1 doute(s) · 2 ligne(s) de a sans paire · 2 ligne(s) de b sans paire" in texte
    assert "4 entité(s) · 2 source(s) : a, b" in texte
    assert "## Doutes (jamais appariés)" in texte
    assert "`a:1` ↔ `b:1` (score 1,000) : à égalité avec b:2" in texte
    assert "## Lignes sans paire (gardées seules)" in texte
    assert "- a : 2 ligne(s) sans paire — `a:1`, `a:2`" in texte
    assert "- b : 2 ligne(s) sans paire — `b:1`, `b:2`" in texte
    # `--echec-sur-doute` donne le code 1 ; sans lui, 0
    sortie2 = tmp_path / "avec"
    assert fusion.main(_arguments(a, b, regles, sortie2, "--echec-sur-doute")) == 1
    assert (sortie2 / "doutes.jsonl").read_text(encoding="utf-8") == (sortie / "doutes.jsonl").read_text(
        encoding="utf-8"
    )


def test_sans_apparier_rien_ne_change(tmp_path):
    a = _ecrire_jsonl(
        tmp_path / "a" / "items.jsonl",
        [{"lien": "X", "titre": "T"}, {"lien": "Y", "titre": "U"}],
    )
    b = _ecrire_jsonl(tmp_path / "b" / "items.jsonl", [{"lien": "X", "titre": "T"}])
    sortie = tmp_path / "sortie"
    assert fusion.main(["--source", f"a={a}", "--source", f"b={b}", "--sortie", str(sortie)]) == 0
    lignes = _lignes(sortie / "fusion.jsonl")
    assert {ligne["lien"] for ligne in lignes} == {"X", "Y"}
    assert not (sortie / "doutes.jsonl").exists()
    texte = (sortie / "divergences.md").read_text(encoding="utf-8")
    assert "2 entité(s) · 2 source(s) : a, b" in texte
    assert "paire(s) appariée(s)" not in texte


def test_une_seule_source_ou_plus_de_deux_sont_refusees(tmp_path, capsys):
    a, b, regles = _jeu(tmp_path)
    c = _ecrire_jsonl(tmp_path / "c" / "items.jsonl", [{"ref": "c-1", "adresse": "1 rue X"}])
    with pytest.raises(SystemExit) as ex:
        fusion.main(["--source", f"a={a}", "--apparier", str(regles), "--sortie", str(tmp_path / "s1")])
    assert ex.value.code == 2
    err = capsys.readouterr().err
    assert "exactement deux sources" in err and "(reçu 1)" in err
    with pytest.raises(SystemExit) as ex:
        fusion.main(
            [
                "--source",
                f"a={a}",
                "--source",
                f"b={b}",
                "--source",
                f"c={c}",
                "--apparier",
                str(regles),
                "--sortie",
                str(tmp_path / "s2"),
            ]
        )
    assert ex.value.code == 2
    err = capsys.readouterr().err
    assert "exactement deux sources" in err and "(reçu 3)" in err
    yaml_sources = tmp_path / "trois.yaml"
    yaml_sources.write_text(
        "sources:\n"
        + "".join(f"  - nom: {nom}\n    chemin: {chemin}\n" for nom, chemin in (("a", a), ("b", b), ("c", c))),
        encoding="utf-8",
    )
    with pytest.raises(SystemExit) as ex:
        fusion.main(["--sources", str(yaml_sources), "--apparier", str(regles), "--sortie", str(tmp_path / "s3")])
    assert ex.value.code == 2
    assert "exactement deux sources" in capsys.readouterr().err


def test_un_prefixe_vide_ou_un_echec_sur_doute_sans_apparier_sont_refuses(tmp_path, capsys):
    a, b, regles = _jeu(tmp_path)
    with pytest.raises(SystemExit) as ex:
        fusion.main(_arguments(a, b, regles, tmp_path / "s1", "--prefixe", "   "))
    assert ex.value.code == 2
    assert "--prefixe ne peut pas être vide" in capsys.readouterr().err
    with pytest.raises(SystemExit) as ex:
        fusion.main(["--source", f"a={a}", "--source", f"b={b}", "--echec-sur-doute", "--sortie", str(tmp_path / "s2")])
    assert ex.value.code == 2
    assert "--echec-sur-doute demande --apparier" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("texte", "attendu"),
    [
        ("seuil: 0.75\nregles:\n  - champ: ville\n    genre: inconnu\n", "genre"),
        ("seuil: 0.75\nregles:\n  - champ: ville\n    poids: 0\n", "poids"),
        ("seuil: 0.75\nregles: []\n", "regles"),
        ("- liste\n", "dictionnaire"),
    ],
)
def test_un_yaml_mal_ecrit_est_refuse_et_dit(tmp_path, capsys, texte, attendu):
    a, b, _ = _jeu(tmp_path)
    regles = tmp_path / "mauvais.yaml"
    regles.write_text(texte, encoding="utf-8")
    with pytest.raises(SystemExit) as ex:
        fusion.main(
            ["--source", f"a={a}", "--source", f"b={b}", "--apparier", str(regles), "--sortie", str(tmp_path / "s")]
        )
    assert ex.value.code == 2
    assert attendu in capsys.readouterr().err


def test_un_fichier_de_regles_absent_est_refuse_et_dit(tmp_path, capsys):
    a, b, _ = _jeu(tmp_path)
    with pytest.raises(SystemExit) as ex:
        fusion.main(
            [
                "--source",
                f"a={a}",
                "--source",
                f"b={b}",
                "--apparier",
                str(tmp_path / "absent.yaml"),
                "--sortie",
                str(tmp_path / "s"),
            ]
        )
    assert ex.value.code == 2
    assert "illisible" in capsys.readouterr().err


def test_une_valeur_non_numerique_est_refusee_avec_son_lieu(tmp_path, capsys):
    a = _ecrire_jsonl(
        tmp_path / "a" / "items.jsonl",
        [{"ref": "a-1", "adresse": "12 rue de la Paix", "code_postal": "75002", "surface": "NC", "pieces": 2}],
    )
    b = _ecrire_jsonl(
        tmp_path / "b" / "items.jsonl",
        [{"ref": "b-1", "adresse": "12 rue de la Paix", "code_postal": "75002", "surface": 45, "pieces": 2}],
    )
    regles = tmp_path / "regles.yaml"
    regles.write_text(REGLES, encoding="utf-8")
    with pytest.raises(SystemExit) as ex:
        fusion.main(
            ["--source", f"a={a}", "--source", f"b={b}", "--apparier", str(regles), "--sortie", str(tmp_path / "s")]
        )
    assert ex.value.code == 2
    assert "a:1 ↔ b:1 · surface : nombre attendu, reçu 'NC'" in capsys.readouterr().err


def test_la_lecture_du_yaml_est_partagee():
    from wisp import appariement

    assert fusion.lire_config is appariement.lire_config
    assert outil_partage.lire_config is appariement.lire_config
