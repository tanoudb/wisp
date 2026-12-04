"""Le chargement par lots avec un vrai Chrome : défilement infini et bouton « voir plus » d'un faux site local, lus
en entier par la récolte (45 éléments, 10 par 10, le HTML servi n'en a que 10). Aucun réseau hors de la machine."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from site_factice import SiteFactice

from wisp import cli

pytestmark = pytest.mark.integration

RECETTE = """recette: 1
nom: lots
moteur: navigateur
hotes: [127.0.0.1]
depart: [{{url: '{racine}{chemin}', type: liste}}]
rythme: libre
pages:
  liste:
    url: '^{chemin}$'
    requis: '.el'
    chargement: {chargement}
    enregistrements:
      - {{collection: elements, cle: texte, similaires: '.el', champs: {{texte: {{css: '.text'}}}}}}
"""


@pytest.fixture(scope="module")
def site():
    with SiteFactice() as s:
        yield s


def recolter(tmp_path: Path, site: SiteFactice, chemin: str, chargement: str) -> list[str]:
    fichier = tmp_path / "recette.yaml"
    fichier.write_text(RECETTE.format(racine=site.racine, chemin=chemin, chargement=chargement), encoding="utf-8")
    cli.main(["recolte", "lancer", str(fichier), "--sortie", str(tmp_path / "sortie")])
    chemin_sortie = tmp_path / "sortie" / "passe-001" / "elements.jsonl"
    return [json.loads(ligne)["texte"] for ligne in chemin_sortie.read_text(encoding="utf-8").splitlines()]


def attendus() -> list[str]:
    return [f"Élément {i}" for i in range(1, SiteFactice.TOTAL_PAR_LOTS + 1)]


def test_le_defilement_infini_est_lu_en_entier(tmp_path, site):
    assert recolter(tmp_path, site, "/defil", "{defiler: true}") == attendus()


def test_le_bouton_voir_plus_est_clique_jusqu_au_bout(tmp_path, site):
    assert recolter(tmp_path, site, "/plus", "{cliquer: 'button.plus'}") == attendus()


def test_sans_chargement_seul_le_premier_lot_est_lu(tmp_path, site):
    """La limite d'avant, gardée comme repère : sans l'option, 10 éléments sur 45."""
    texte = RECETTE.replace("    chargement: {chargement}\n", "").format(racine=site.racine, chemin="/plus")
    fichier = tmp_path / "recette.yaml"
    fichier.write_text(texte, encoding="utf-8")
    cli.main(["recolte", "lancer", str(fichier), "--sortie", str(tmp_path / "sortie")])
    lignes = (tmp_path / "sortie" / "passe-001" / "elements.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(lignes) == 10


def test_les_lots_max_bornent_la_lecture(tmp_path, site):
    assert len(recolter(tmp_path, site, "/plus", "{cliquer: 'button.plus', lots_max: 2}")) == 30


def test_le_compte_rendu_dit_ce_que_le_chargement_a_fait(tmp_path, site):
    recolter(tmp_path, site, "/plus", "{cliquer: 'button.plus', lots_max: 1}")
    resume = (tmp_path / "sortie" / "passe-001" / "resume.json").read_text(encoding="utf-8")
    assert '"chargements"' in resume and "lots_max atteint (1)" in resume


@pytest.mark.parametrize("chemin", ["/plus", "/defil"])
def test_la_commande_reconnait_le_chargement_et_lit_tout(tmp_path, site, chemin):
    """De bout en bout : profil, essai du bouton puis du défilement, recette écrite avec `chargement`, récolte."""
    code = cli.main(
        ["texte de chaque élément", f"{site.racine}{chemin}", "--navigateur", "--sortie", str(tmp_path / "sortie")]
    )
    recette = (tmp_path / "sortie" / "recette.yaml").read_text(encoding="utf-8")
    assert code == 0 and "chargement" in recette
    lignes = (tmp_path / "sortie" / "passe-001" / "elements.jsonl").read_text(encoding="utf-8").splitlines()
    assert sorted(json.loads(ligne)["texte"] for ligne in lignes) == sorted(attendus())
