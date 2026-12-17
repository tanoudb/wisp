"""Le `attendre` d'un type de page avec un vrai Chrome : la liste du faux site `/retard` arrive 2,5 s après le
chargement de la page. Sans `attendre`, la page est lue avant et ne porte aucun élément ; avec, le navigateur
l'attend et la récolte lit la liste. Aucun réseau hors de la machine."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from site_factice import DELAI_ATTENTE_MS, SiteFactice

from wisp import cli

pytestmark = pytest.mark.integration

RECETTE = """recette: 1
nom: attente
moteur: navigateur
hotes: [127.0.0.1]
depart: [{{url: '{racine}/retard', type: liste}}]
rythme: libre
pages:
  liste:
    url: '^/retard$'
    requis: '#liste'
    {attendre}
    enregistrements:
      - {{collection: elements, cle: texte, similaires: '.el', champs: {{texte: {{css: '.text'}}}}}}
"""


@pytest.fixture(scope="module")
def site():
    with SiteFactice() as s:
        yield s


def recolter(tmp_path: Path, site: SiteFactice, attendre: str) -> tuple[list[str], dict]:
    fichier = tmp_path / "recette.yaml"
    fichier.write_text(RECETTE.format(racine=site.racine, attendre=attendre), encoding="utf-8")
    sortie = tmp_path / "sortie"
    cli.main(["recolte", "lancer", str(fichier), "--sortie", str(sortie)])
    fichier_lignes = sortie / "passe-001" / "elements.jsonl"
    lignes = (
        [json.loads(ligne)["texte"] for ligne in fichier_lignes.read_text(encoding="utf-8").splitlines()]
        if fichier_lignes.exists()
        else []
    )
    resume = json.loads((sortie / "passe-001" / "resume.json").read_text(encoding="utf-8"))
    return lignes, resume


def test_la_recolte_attend_la_liste_tardive(tmp_path, site):
    lignes, resume = recolter(tmp_path, site, "attendre: '#liste .el'")
    assert lignes == ["Élément 1"]
    attendue = resume["attentes"][0]
    assert attendue["selecteur"] == "#liste .el" and attendue["present"] is True
    assert attendue["secondes"] * 1000 >= DELAI_ATTENTE_MS * 0.5  # elle a bien attendu le lot


def test_sans_attendre_la_liste_tardive_n_est_pas_lue(tmp_path, site):
    """La limite d'avant, gardée comme repère : sans `attendre`, la page est lue avant que la liste n'arrive."""
    lignes, resume = recolter(tmp_path, site, "")
    assert lignes == []
    assert "attentes" not in resume
