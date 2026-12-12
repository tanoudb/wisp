"""Le bilan d'objectif d'un lot : classes, taux, fournisseur, routes de repli (`scripts/bilan_objectif.py`)."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE / "scripts"))
_SPEC = importlib.util.spec_from_file_location("bilan_objectif", RACINE / "scripts" / "bilan_objectif.py")
bilan_objectif = importlib.util.module_from_spec(_SPEC)
sys.modules["bilan_objectif"] = bilan_objectif
_SPEC.loader.exec_module(bilan_objectif)


def _resume(lignes=5, completude=1.0, verdict="ACCEPTÉ"):
    return {
        "statut": "limitee",
        "godmode": False,
        "arret": None,
        "pages": {"faites": 1},
        "qualite": {
            "verdict": verdict,
            "collections": {"items": {"lignes": lignes, "completude_globale": completude}},
        },
    }


def _ecrire(base: Path, nom: str, resume: dict | None, sous: str = "sortie/passe-001") -> Path:
    dossier = base / nom / sous
    dossier.mkdir(parents=True)
    if resume is not None:
        (dossier / "resume.json").write_text(json.dumps(resume), encoding="utf-8")
    return dossier


def _lot(tmp_path: Path) -> Path:
    lot = tmp_path / "lot"
    _ecrire(lot, "reussi", _resume())
    _ecrire(
        lot,
        "bloque",
        {
            "statut": "arretee",
            "arret": {
                "signe": "statut",
                "detail": "statut 403 : WAF probable, datadome (en-tête x-datadome)",
                "statut": 403,
            },
            "pages": {"faites": 1},
            "escalade": {"dernier_verdict": {"etat": "bloque", "motif": "403", "fournisseur": "datadome"}},
            "qualite": {"verdict": "ACCEPTÉ", "collections": {}},
        },
    )
    _ecrire(lot, "defaut", _resume(lignes=0, completude=0.0, verdict="BLOQUÉ"))
    _ecrire(lot, "absent", None)
    return lot


def test_le_lot_classe_reussi_bloque_defaut_absent(tmp_path):
    cibles = {c.nom: c for c in bilan_objectif.lire_lot(_lot(tmp_path))}
    assert {nom: c.classe for nom, c in cibles.items()} == {
        "reussi": "reussi",
        "bloque": "bloque",
        "defaut": "defaut",
        "absent": "absent",
    }
    assert bilan_objectif.taux(list(cibles.values())) == pytest.approx(0.25)


def test_le_fournisseur_vient_du_verdict_puis_du_detail(tmp_path):
    lot = tmp_path / "lot"
    _ecrire(
        lot,
        "par-verdict",
        {
            "statut": "arretee",
            "arret": {"signe": "statut", "detail": "statut 403", "statut": 403},
            "escalade": {"dernier_verdict": {"fournisseur": "kasada"}},
        },
    )
    _ecrire(
        lot,
        "par-detail",
        {
            "statut": "arretee",
            "arret": {"signe": "defi", "detail": "page de défi [cloudflare]", "statut": 403},
            "escalade": {"dernier_verdict": {"fournisseur": None}, "montees": []},
        },
    )
    cibles = {c.nom: c for c in bilan_objectif.lire_lot(lot)}
    assert cibles["par-verdict"].fournisseur == "kasada"
    assert cibles["par-detail"].fournisseur == "cloudflare"
    assert cibles["par-detail"].nature == "defi"


def test_le_bilan_liste_les_cibles_bloquees_sans_repli(tmp_path):
    lot = _lot(tmp_path)
    texte = bilan_objectif.rapport(bilan_objectif.lire_lot(lot), lot)
    assert "bloque" in texte and "sans route de repli" in texte
    assert "datadome" in texte


def test_une_route_de_repli_declaree_est_lue_et_exigee(tmp_path, capsys):
    lot = _lot(tmp_path)
    replis = tmp_path / "replis.yaml"
    replis.write_text('bloque: "API officielle du site"\n', encoding="utf-8")
    assert bilan_objectif.main([str(lot), "--repli", str(replis), "--exiger-replis"]) == 0
    assert "API officielle du site" in capsys.readouterr().out

    sans_repli = tmp_path / "vides.yaml"
    sans_repli.write_text("{}\n", encoding="utf-8")
    assert bilan_objectif.main([str(lot), "--repli", str(sans_repli), "--exiger-replis"]) == 1
    assert "route de repli" in capsys.readouterr().err


def test_le_seuil_fait_echouer_le_bilan(tmp_path, capsys):
    lot = _lot(tmp_path)
    assert bilan_objectif.main([str(lot), "--seuil", "0.95"]) == 1
    assert "ÉCHEC" in capsys.readouterr().err
    assert bilan_objectif.main([str(lot), "--seuil", "0.2"]) == 0


def test_le_bilan_json_est_serialisable_et_compte_les_classes(tmp_path, capsys):
    lot = _lot(tmp_path)
    assert bilan_objectif.main([str(lot), "--json"]) == 0
    donnees = json.loads(capsys.readouterr().out)
    assert donnees["cibles"] == 4 and donnees["par_classe"]["reussi"] == 1
    assert donnees["taux"] == pytest.approx(0.25)


def test_un_lot_vide_est_refuse(tmp_path, capsys):
    vide = tmp_path / "vide"
    vide.mkdir()
    with pytest.raises(SystemExit) as sortie:
        bilan_objectif.main([str(vide)])
    assert sortie.value.code == 2
