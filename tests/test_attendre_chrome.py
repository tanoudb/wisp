"""Le `attendre` d'un type de page avec un vrai Chrome : la liste du faux site `/retard` arrive 2,5 s après le
chargement de la page. Sans `attendre`, la page est lue avant et ne porte aucun élément ; avec, le navigateur
l'attend et la récolte lit la liste. Aucun réseau hors de la machine."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from site_factice import DELAI_ATTENTE_MS, SiteFactice

from wisp import cli
from wisp.recettes import lire_texte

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


def test_la_commande_ecrit_attendre_et_recolte_la_liste_tardive(tmp_path, site):
    """La fabrique du M7 écrit `attendre` : la page servie ne porte pas le champ, la page rendue le porte, et
    l'essai de la fabrique (`lire_charge`, lecture rapide, sélecteur attendu) le retrouve. La récolte de `--essai`
    lit alors l'élément (« Élément 1 ») ; sans `attendre`, elle n'aurait rien lu (le repère d'avant)."""
    sortie = tmp_path / "commande"
    code = cli.main(
        ["texte de chaque élément", f"{site.racine}/retard", "--navigateur", "--essai", "--sortie", str(sortie)]
    )
    assert code == 0
    recette = lire_texte((sortie / "recette.yaml").read_text(encoding="utf-8"))
    liste = recette.pages["liste"]
    champ = liste.enregistrements[0].champs["texte"]
    assert liste.attendre is not None and liste.attendre == champ.css  # le sélecteur du champ (« span »)
    essai = json.loads((sortie / "essai.json").read_text(encoding="utf-8"))
    assert any("attendre écrit" in a and liste.attendre in a for a in essai["avertissements"])
    passe = sortie / "essai" / "passe-001"
    lignes = [
        json.loads(ligne) for ligne in (passe / "elements.jsonl").read_text(encoding="utf-8").splitlines() if ligne
    ]
    assert [ligne["texte"] for ligne in lignes] == ["Élément 1"]
    resume = json.loads((passe / "resume.json").read_text(encoding="utf-8"))
    attendue = resume["attentes"][0]
    assert attendue["selecteur"] == liste.attendre and attendue["present"] is True
    assert attendue["secondes"] * 1000 >= DELAI_ATTENTE_MS * 0.5  # elle a bien attendu la liste
