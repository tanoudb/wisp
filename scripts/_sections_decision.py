"""Le rapport chiffré de la partie 2 (`docs/essais/decision-partie2-<date>.md`) : écrit par les scripts de mesure, une
section chacun (`hors_ligne_validation`, `hors_ligne_final`, `chrome`). Les chiffres d'une section ne sont jamais
retouchés à la main ni par un autre script. Même mécanique que `_sections.py` (la partie 1)."""

# ruff: noqa: E501 — textes de rapport et tableaux

from __future__ import annotations

import re
from pathlib import Path

ORDRE = (
    "hors_ligne_validation", "hors_ligne_final", "chrome", "limites",  # avant la revue de code
    "hors_ligne_final2", "chrome_apres", "limites_apres",  # après la première revue de code (lot neuf)
    "hors_ligne_final3", "chrome_apres2", "limites_apres2",  # après la seconde revue (lot neuf)
    "hors_ligne_final4", "chrome_apres3", "limites_apres3", "revue",  # après la troisième revue (lot neuf)
)  # fmt: skip
ENTETE = """# Essai de référence : décision apprise, partie 2 ({date})

Document **écrit par les scripts de mesure** (`scripts/mesure_decision_hors_ligne.py`, `scripts/mesure_decision.py`),
une section chacun : les chiffres ne sont pas retouchés à la main. Critères et seuils : `docs/ia/objectifs-et-metriques-v2.md`
(écrits avant toute mesure, jamais changés après). Un critère non tenu s'écrit « non tenu » avec son chiffre.

"""
_SECTION = re.compile(r"<!-- debut:(\w+) -->\n(.*?)<!-- fin:\1 -->\n", re.DOTALL)


def lire_sections(chemin: Path) -> dict[str, str]:
    if not chemin.is_file():
        return {}
    return {m.group(1): m.group(2) for m in _SECTION.finditer(chemin.read_text(encoding="utf-8"))}


def ecrire_section(chemin: Path, nom: str, corps: str, date: str) -> None:
    """Remplace (ou ajoute) la section `nom` ; `corps` ne porte pas les balises."""
    sections = lire_sections(chemin)
    sections[nom] = corps.rstrip("\n") + "\n\n"
    chemin.parent.mkdir(parents=True, exist_ok=True)
    morceaux = [ENTETE.format(date=date)]
    for cle in [c for c in ORDRE if c in sections] + sorted(set(sections) - set(ORDRE)):
        morceaux.append(f"<!-- debut:{cle} -->\n{sections[cle]}<!-- fin:{cle} -->\n\n")
    chemin.write_text("".join(morceaux), encoding="utf-8")
