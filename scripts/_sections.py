"""Le document d'essai de référence est écrit par plusieurs scripts de mesure, chacun pour sa section.

Une section est encadrée par `<!-- debut:nom -->` et `<!-- fin:nom -->`. Écrire une section remplace celle de même nom
(ou l'ajoute à sa place dans l'ordre fixe `ORDRE`) et laisse les autres telles quelles : les chiffres d'une section ne
sont jamais retouchés par un autre script.
"""

from __future__ import annotations

import re
from pathlib import Path

ORDRE = ("elargie", "defaillante", "reprise", "couverture")
ENTETE = """# Essai de référence : mémoire des sites, partie 1 (02/12/2026)

Document **écrit par les scripts de mesure** (`scripts/mesure_memoire.py`, `scripts/mesure_memoire_defaillante.py`,
`scripts/mesure_memoire_reprise.py`, `scripts/mesure_memoire_couverture.py`), une section chacun : les chiffres ne sont
pas retouchés à la main. Protocole et critère : `docs/ia/objectifs-et-metriques.md` § 2 (écrits avant la mesure).
Cet essai ne change aucune décision de Wisp : il mesure ce que Wisp fait aujourd'hui.

"""
_SECTION = re.compile(r"<!-- debut:(\w+) -->\n(.*?)<!-- fin:\1 -->\n", re.DOTALL)


def lire_sections(chemin: Path) -> dict[str, str]:
    if not chemin.is_file():
        return {}
    return {m.group(1): m.group(2) for m in _SECTION.finditer(chemin.read_text(encoding="utf-8"))}


def ecrire_section(chemin: Path, nom: str, corps: str) -> None:
    """Remplace (ou ajoute) la section `nom` ; `corps` ne porte pas les balises."""
    sections = lire_sections(chemin)
    sections[nom] = corps.rstrip("\n") + "\n\n"
    chemin.parent.mkdir(parents=True, exist_ok=True)
    morceaux = [ENTETE]
    for cle in [c for c in ORDRE if c in sections] + sorted(set(sections) - set(ORDRE)):
        morceaux.append(f"<!-- debut:{cle} -->\n{sections[cle]}<!-- fin:{cle} -->\n\n")
    chemin.write_text("".join(morceaux), encoding="utf-8")
