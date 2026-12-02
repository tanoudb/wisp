"""Repli de `sans_recette` vers la voie LLM : proposé quand la confiance est faible, jamais sans `--llm`."""

from __future__ import annotations

import json

import pytest
from faux_llm import FauxLLM
from site_factice import SiteFactice
from test_cli_recette_llm import reponse_du_site

from wisp import sans_recette
from wisp.recettes import lire_texte

CARTES_FIABLES = "".join(
    f'<article><h2><a href="/a/{i}">Appartement lumineux {i}</a></h2><span>{200000 + i * 5000} €</span>'
    f"<span>{40 + i} m²</span><span>{2 + i % 3} pièces</span></article>"
    for i in range(6)
)
CARTES_FAIBLES = "".join(
    f'<div class="q"><span class="t">Une longue citation numéro {i} qui parle de la vie et du reste du monde</span>'
    f"<small>Auteur {i % 3}</small></div>"
    for i in range(6)
)


def extraction(cartes: str) -> sans_recette.Resultat:
    return sans_recette.Extracteur(None).extraire_liste(f"<html><body>{cartes}</body></html>")


def test_une_extraction_sure_n_appelle_pas_la_voie_llm():
    resultat = extraction(CARTES_FIABLES)
    assert sans_recette.confiance_faible(resultat.schema, len(resultat.enregistrements)) is None


def test_une_extraction_sans_champ_reconnu_est_de_faible_confiance():
    resultat = extraction(CARTES_FAIBLES)
    motif = sans_recette.confiance_faible(resultat.schema, len(resultat.enregistrements))
    assert motif and "champ" in motif


def test_aucun_bloc_trouve_est_de_faible_confiance():
    resultat = sans_recette.Extracteur(None).extraire_liste("<html><body><p>Rien de répété ici.</p></body></html>")
    assert "bloc" in sans_recette.confiance_faible(resultat.schema, 0)


@pytest.fixture
def sans_embeddings(monkeypatch):
    """Pas d'Ollama dans ces tests : `principal` travaille sans embeddings."""

    def refuse(*_a, **_k):
        raise OSError("pas d'embeddings dans ce test")

    monkeypatch.setattr(sans_recette.EmbeddeurOllama, "vecteurs", refuse)


def test_faible_confiance_sans_option_propose_la_voie_llm_et_n_appelle_rien(sans_embeddings, capsys):
    with SiteFactice(annonces=12, par_page=5) as site, FauxLLM([reponse_du_site()]) as llm:
        code = sans_recette.principal([f"{site.racine}/annonces?page=1", "--point", llm.point])
    sortie = capsys.readouterr()
    assert code == 0 and llm.requetes == []  # jamais automatiquement
    assert json.loads(sortie.out)["cartes"]  # la sortie d'avant, inchangée
    assert "Confiance faible" in sortie.err and "--llm" in sortie.err


def test_faible_confiance_avec_llm_ecrit_le_brouillon(sans_embeddings, capsys):
    with SiteFactice(annonces=12, par_page=5) as site, FauxLLM([reponse_du_site()]) as llm:
        code = sans_recette.principal([f"{site.racine}/annonces?page=1", "--llm", "--point", llm.point])
    sortie = capsys.readouterr()
    assert code == 0 and len(llm.requetes) == 1
    recette = lire_texte(sortie.out)  # la sortie est la recette brouillon
    assert recette.hotes == ["127.0.0.1"] and list(recette.pages) == ["liste", "fiche"]
    assert "Confiance faible" in sortie.err and "voie LLM" in sortie.err


def test_confiance_suffisante_avec_llm_n_appelle_rien(sans_embeddings, monkeypatch, capsys):
    schema = extraction(CARTES_FIABLES).schema

    def faux_site(url, extracteur, recuperateur, **_options):
        return {"cartes": [{"titre": "x"}], "liens": [], "schema_liste": schema, "html_liste": "<html></html>"}

    monkeypatch.setattr(sans_recette, "extraire_site", faux_site)
    with FauxLLM([reponse_du_site()]) as llm:
        code = sans_recette.principal(["http://127.0.0.1:1/x", "--llm", "--point", llm.point])
    assert code == 0 and llm.requetes == []
    assert json.loads(capsys.readouterr().out)["cartes"] == [{"titre": "x"}]


def test_un_modele_hors_de_la_machine_est_refuse(sans_embeddings, capsys):
    with SiteFactice(annonces=12, par_page=5) as site:
        adresse = f"{site.racine}/annonces?page=1"
        code = sans_recette.principal([adresse, "--llm", "--point", "https://api.example.com/v1"])
    assert code == 2 and "n'est pas local" in capsys.readouterr().err
