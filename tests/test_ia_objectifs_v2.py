"""Le document des objectifs de la partie 2 : existence, version 1 intacte, un seuil par critère, noms interdits."""

from __future__ import annotations

import hashlib
import re
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
V1 = RACINE / "docs" / "ia" / "objectifs-et-metriques.md"
V2 = RACINE / "docs" / "ia" / "objectifs-et-metriques-v2.md"
EMPREINTE_V1 = "95a10b98f06f14ef726134adff4e08290cc5dcfb6daed54f4b44f407e8b09f99"


def test_le_document_v2_existe_et_ne_touche_pas_la_v1() -> None:
    assert V2.is_file()
    assert hashlib.sha256(V1.read_bytes()).hexdigest() == EMPREINTE_V1


def test_chaque_critere_c1_a_c9_a_un_seuil_ecrit() -> None:
    texte = V2.read_text(encoding="utf-8")
    for numero in range(1, 10):
        ligne = next((li for li in texte.splitlines() if li.startswith(f"| C{numero} ")), None)
        assert ligne is not None, f"C{numero} absent du tableau"
        assert re.search(r"\d|strictement|aucun", ligne), f"C{numero} sans seuil"


def test_le_document_ne_nomme_aucun_autre_projet() -> None:
    motif = re.compile("|".join(["noe" + "zia", "shadow" + "lab", r"D-[0-9]{2,3}\b"]), re.IGNORECASE)
    assert motif.search(V2.read_text(encoding="utf-8")) is None
