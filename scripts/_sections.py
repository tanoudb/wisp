"""Le document d'essai de référence est écrit par plusieurs scripts de mesure, chacun pour sa section.

Une section est encadrée par `<!-- debut:nom -->` et `<!-- fin:nom -->`. Écrire une section remplace celle de même nom
(ou l'ajoute à sa place dans l'ordre fixe `ORDRE`) et laisse les autres telles quelles : les chiffres d'une section ne
sont jamais retouchés par un autre script.
"""

# ruff: noqa: E501 — l'en-tête du document d'essai

from __future__ import annotations

import re
from pathlib import Path

ORDRE = ("elargie", "defaillante", "reprise", "couverture")
ENTETE = """# Essai de référence : mémoire des sites, partie 1 (02/12/2026)

Document **écrit par les scripts de mesure** (`scripts/mesure_memoire.py`, `scripts/mesure_memoire_defaillante.py`,
`scripts/mesure_memoire_reprise.py`, `scripts/mesure_memoire_couverture.py`), une section chacun : les chiffres ne sont
pas retouchés à la main. Protocole et critère : `docs/ia/objectifs-et-metriques.md` § 2 (écrits avant la mesure).
Cet essai ne change aucune décision de Wisp : il mesure ce que Wisp fait aujourd'hui.

**À lire avant les tableaux.**

- Les durées, le processeur et la mémoire de pointe ont été mesurés **pendant un entraînement d'un autre projet** (machine
  chargée) : les comptes (requêtes, montées de cran, enregistrements, épisodes) valent, les temps et les ressources
  sont indicatifs (un autre jour, ils seront autres).
- Aucune unité de la mesure élargie (section A, 90 unités) n'a été coupée par une limite de temps : la limite de 9
  minutes par lancement n'empêche que de **commencer** une unité qui ne tiendrait pas, une unité commencée va
  jusqu'au bout (une unité incomplète est refusée à la reprise, jamais complétée). Contrôle sur les données brutes :
  90 fichiers `mesure.json` pour 90 unités, 279 lancements de récolte (270 passes mesurées et 9 préparations) tous de
  code 0, aucune erreur de mesure. Même contrôle pour la section B (10 unités, aucune erreur) et la section C (5 graines).
- Une première tentative de la mesure défaillante s'était arrêtée sur `catalogue-lourde`, graine 2, scénario « fichier
  illisible » : c'était le disque externe qui ne répondait plus, pas Wisp. Elle est refaite entièrement sur le disque
  interne (section B) ; la mesure d'avant n'est pas utilisée.
- Section C : la ligne « épisodes de mémoire perdus » compare les requêtes vues par le site aux épisodes écrits ; elle
  n'est pas un compte exact de pertes (le moteur `auto` fait des montées qui ajoutent des requêtes et des épisodes, d'où
  des valeurs négatives). Ce qui prouve l'absence de perte est la comparaison des données récoltées (0 perdue, 0 en trop,
  0 différente) et le contrôle d'intégrité SQLite.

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
