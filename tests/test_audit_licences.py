"""L'audit des licences du cœur : classement, inventaire, refus (`scripts/audit_licences.py`)."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE / "scripts"))
_SPEC = importlib.util.spec_from_file_location("audit_licences", RACINE / "scripts" / "audit_licences.py")
audit = importlib.util.module_from_spec(_SPEC)
sys.modules["audit_licences"] = audit
_SPEC.loader.exec_module(audit)


def _ligne(paquet: str, statut: str) -> audit.Ligne:
    return audit.Ligne(paquet, "1.0", "x", statut, "test")


def test_les_licences_permissives_passent():
    for texte in ("MIT", "MIT License", "BSD-3-Clause", "Apache-2.0", "PSF-2.0", "ISC", "Unlicense"):
        assert audit.classifier(texte) == audit.OK, texte


def test_agpl_et_gpl_sont_refusees():
    for texte in ("AGPL-3.0-or-later", "GNU Affero General Public License v3", "GPL-2.0", "GNU General Public License"):
        assert audit.classifier(texte) == audit.INTERDITE, texte


def test_lgpl_mpl_et_inconnue_sont_a_verifier():
    for texte in (
        "LGPL-2.1",
        "GNU Lesser General Public License",
        "MPL-2.0",
        "Mozilla Public License 2.0",
        "",
        "custom",
    ):
        assert audit.classifier(texte) == audit.A_VERIFIER, texte


def test_le_cœur_est_lu_dans_pyproject_sans_les_extras():
    paquets = audit.depuis_pyproject()
    assert {"patchright", "httpx", "parsel", "pyyaml", "pydantic", "curl-cffi"} <= set(paquets)
    assert "numpy" not in paquets  # extra `ia`, pas le cœur


def test_l_inventaire_lit_les_metadonnees_installees():
    lignes = {ligne.paquet: ligne for ligne in audit.inventorier(["httpx", "paquet-absent-de-ce-venv"])}
    assert lignes["httpx"].statut == audit.OK
    assert lignes["httpx"].version
    assert lignes["paquet-absent-de-ce-venv"].statut == audit.A_VERIFIER
    assert lignes["paquet-absent-de-ce-venv"].source == "non installé"


def test_une_dependance_interdite_fait_echouer_le_bilan_et_pas_une_inconnue():
    assert audit.code_de_sortie([_ligne("a", audit.OK), _ligne("b", audit.INTERDITE)]) == 1
    assert audit.code_de_sortie([_ligne("a", audit.OK), _ligne("b", audit.A_VERIFIER)]) == 0
    assert audit.code_de_sortie([_ligne("a", audit.A_VERIFIER)], strict=True) == 1


def test_le_rapport_nomme_les_interdites_et_les_inconnues():
    texte = audit.rapport(
        [_ligne("bon", audit.OK), _ligne("mauvais", audit.INTERDITE), _ligne("douteux", audit.A_VERIFIER)]
    )
    assert "mauvais" in texte and "Interdites (AGPL/GPL) : mauvais" in texte
    assert "À vérifier : douteux" in texte


def test_le_cli_json_sort_l_inventaire_du_cœur(capsys):
    assert audit.main(["--json"]) == 0
    donnees = json.loads(capsys.readouterr().out)
    assert isinstance(donnees, list) and any(ligne["paquet"] == "httpx" for ligne in donnees)
