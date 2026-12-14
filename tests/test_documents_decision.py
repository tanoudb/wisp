"""Les documents de la partie 2 : le rapport cite commit, graine et empreinte ; une ligne par critère ;
le guide nomme les commandes ; aucun nom interdit dans le dépôt."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

RACINE = Path(__file__).resolve().parent.parent
RAPPORT = RACINE / "docs" / "essais" / "decision-partie2-2026-12-03.md"
GUIDE = RACINE / "docs" / "decision.md"
# Les noms qui ne doivent jamais figurer dans le dépôt (le motif est celui du brief de l'exécutant), écrits en morceaux
# pour que ce fichier ne se contienne pas lui-même.
INTERDITS = re.compile("|".join(["noe" + "zia", "shadow" + "lab", r"D-[0-9]{2,3}\b"]), re.IGNORECASE)


def test_le_rapport_cite_commit_graine_et_empreinte() -> None:
    texte = RAPPORT.read_text(encoding="utf-8")
    assert re.search(r"Commit [0-9a-f]{12}", texte)
    assert re.search(r"graines? (du lot final )?\d+", texte)
    assert re.search(r"sha256:[0-9a-f]{12}", texte)


def test_le_rapport_a_une_ligne_par_critere_c1_a_c9() -> None:
    texte = RAPPORT.read_text(encoding="utf-8")
    # une synthèse par lot (avant, puis après chaque revue) ; les tableaux avant/après des revues ne comptent pas ici
    sections = [s for s in re.split(r"^## ", texte, flags=re.MULTILINE) if s.startswith("Synthèse : critères")]
    assert len(sections) >= 2
    for code in (f"C{i}" for i in range(1, 10)):
        for s in sections:
            lignes = [x for x in s.splitlines() if re.match(rf"\| {code} \| (tenu|non tenu) \|", x)]
            assert len(lignes) == 1, f"{code} : {len(lignes)} ligne(s) dans une synthèse"


def test_le_rapport_dit_en_clair_si_la_partie_est_terminee() -> None:
    texte = RAPPORT.read_text(encoding="utf-8")
    non_tenus = re.findall(r"^\| (C[1-9]) \| non tenu \|", texte, re.MULTILINE)
    if non_tenus:
        assert "n'est pas annoncée terminée" in texte
    else:
        assert "Tous les critères à seuil sont tenus" in texte


def test_le_guide_nomme_chaque_commande_wisp_modele() -> None:
    texte = GUIDE.read_text(encoding="utf-8")
    for commande in ("entrainer", "evaluer", "activer", "lister", "revenir"):
        assert f"wisp modele {commande}" in texte


@pytest.mark.parametrize("dossier", ["docs", "src", "tests", "scripts", "notes", "exemples"])
def test_aucun_nom_interdit_dans_les_documents(dossier: str) -> None:
    fautes = []
    for chemin in (RACINE / dossier).rglob("*"):
        if chemin.suffix not in {".md", ".py", ".yaml", ".yml", ".toml", ".txt"} or "__pycache__" in chemin.parts:
            continue
        if INTERDITS.search(chemin.read_text(encoding="utf-8", errors="replace")):
            fautes.append(str(chemin.relative_to(RACINE)))
    assert not fautes, fautes


def test_aucun_nom_interdit_dans_agents_et_readme() -> None:
    for nom in ("AGENTS.md", "README.md"):
        chemin = RACINE / nom
        if not chemin.exists():  # AGENTS.md (notes internes) n'est pas publié : il reste sur le poste.
            continue
        assert not INTERDITS.search(chemin.read_text(encoding="utf-8")), nom
