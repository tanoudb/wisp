"""Revue de la partie 2, point 6 : le lot final ne se relit pas, quels que soient le jour et le dossier de sortie."""

from __future__ import annotations

import datetime
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import mesure_decision_hors_ligne as mesure  # noqa: E402


@pytest.fixture
def faux_banc(tmp_path, monkeypatch):
    """Aucun calcul : seules la protection et ses fichiers sont exercés (fichiers simulés)."""
    monkeypatch.setenv("WISP_LOTS_LUS", str(tmp_path / "registre" / "lots-lus.json"))
    monkeypatch.setattr(mesure, "mesurer_graine", lambda g, lot, epsilon, pages: {"graine": g})
    monkeypatch.setattr(mesure, "construire", lambda *a, **k: {"criteres": {}, "lignes": []})
    monkeypatch.setattr(mesure, "ecrire_section", lambda *a, **k: None)

    def jouer_le(jour: str, sortie: Path, lot: str = "final", *plus: str) -> int:
        class FauxJour(datetime.date):
            @classmethod
            def today(cls):
                return datetime.date.fromisoformat(jour)

        monkeypatch.setattr(mesure, "date", FauxJour)
        return mesure.main(["--lot", lot, "--sortie", str(sortie), "--rapport", str(sortie / "r.md"), *plus])

    return jouer_le


def test_le_lot_final_lu_le_3_decembre_est_refuse_le_4_dans_un_autre_dossier(faux_banc, tmp_path, capsys) -> None:
    assert faux_banc("2026-12-03", tmp_path / "a") == 0
    assert faux_banc("2026-12-04", tmp_path / "b") == 2  # autre jour, autre dossier : le même lot
    assert "ne se lit qu'une fois" in capsys.readouterr().out
    assert not list((tmp_path / "b").glob("decision-hors-ligne-*.json"))  # rien n'a été relancé


def test_refaire_le_dit_explicitement_et_le_lot_reste_note_une_fois(faux_banc, tmp_path) -> None:
    assert faux_banc("2026-12-03", tmp_path / "a") == 0
    assert faux_banc("2026-12-04", tmp_path / "b", "final", "--refaire") == 0
    registre = json.loads(Path(__import__("os").environ["WISP_LOTS_LUS"]).read_text(encoding="utf-8"))
    assert [e["nom"] for e in registre["lots"]] == ["final"]


def test_un_autre_lot_n_est_pas_bloque_et_la_validation_se_relit(faux_banc, tmp_path) -> None:
    assert faux_banc("2026-12-03", tmp_path / "a") == 0
    assert faux_banc("2026-12-03", tmp_path / "b", "final2") == 0
    assert faux_banc("2026-12-03", tmp_path / "c", "validation") == 0
    assert faux_banc("2026-12-04", tmp_path / "d", "validation") == 0


def test_les_lots_deja_lus_avant_le_registre_y_sont_inscrits() -> None:
    brut = json.loads((mesure.RACINE / "docs" / "essais" / "lots-lus.json").read_text(encoding="utf-8"))
    assert {e["nom"] for e in brut["lots"]} >= {"final", "final2", "final3", "final4"}
