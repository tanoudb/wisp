"""Défaut 7 de l'étude réelle : une API en POST JSON (recherche) se lit quand la recette la déclare, avec le corps écrit
dans la recette ; jamais devinée. Faux site local : `/api/recherche` n'existe qu'en POST."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from site_factice import SiteFactice

from wisp import cli
from wisp.recettes import RecetteInvalide, lire_texte

RECETTE = """recette: 1
nom: recherche-api
moteur: {moteur}
hotes: [127.0.0.1]
depart: [{{url: '{racine}/api/recherche', type: api}}]
rythme: libre
pages:
  api:
    url: '^/api/recherche$'
    reponse: json
{post}    enregistrements:
      - collection: citations
        cle: id
        json: {{bloc: "reponse", elements: "hits[*]"}}
        champs:
          id: {{json: "id", format: entier}}
          texte: {{json: "texte"}}
"""
POST = '    post: {corps: {query: "Citation", taille: 4}}\n'


@pytest.fixture
def site():
    with SiteFactice() as s:
        yield s


def lancer(tmp_path: Path, site: SiteFactice, moteur: str = "http", post: str = POST) -> int:
    recette = tmp_path / "recette.yaml"
    recette.write_text(RECETTE.format(moteur=moteur, racine=site.racine, post=post), encoding="utf-8")
    return cli.main(["recolte", "lancer", str(recette), "--sortie", str(tmp_path / "sortie")])


def lignes(tmp_path: Path) -> list[dict]:
    chemin = tmp_path / "sortie" / "passe-001" / "citations.jsonl"
    return [json.loads(ligne) for ligne in chemin.read_text(encoding="utf-8").splitlines()]


@pytest.mark.parametrize("moteur", ["http", "auto"])
def test_le_post_declare_envoie_le_corps_de_la_recette_et_rend_les_donnees(tmp_path, site, moteur):
    assert lancer(tmp_path, site, moteur) == 0
    [(chemin, corps, genre)] = site.posts
    assert chemin == "/api/recherche" and json.loads(corps) == {"query": "Citation", "taille": 4}
    assert genre.startswith("application/json")
    assert [(c["id"], c["texte"]) for c in lignes(tmp_path)] == [(i, f"Citation {i}") for i in (1, 2, 3, 4)]


def test_sans_post_declare_rien_n_est_devine_la_recette_lit_en_get(tmp_path, site):
    lancer(tmp_path, site, post="")
    assert site.posts == []  # jamais un POST deviné ; le GET de cette API n'existe pas : rien n'est récolté
    assert not (tmp_path / "sortie" / "passe-001" / "citations.jsonl").exists() or lignes(tmp_path) == []


def test_post_sans_reponse_json_est_refuse():
    texte = RECETTE.format(moteur="http", racine="http://127.0.0.1:1", post=POST).replace("    reponse: json\n", "")
    with pytest.raises(RecetteInvalide, match="post"):
        lire_texte(texte)


def test_post_avec_le_moteur_navigateur_est_refuse():
    texte = RECETTE.format(moteur="navigateur", racine="http://127.0.0.1:1", post=POST)
    with pytest.raises(RecetteInvalide, match="post"):
        lire_texte(texte)


def test_le_corps_du_post_est_borne():
    gros = '    post: {corps: {query: "' + "x" * 25_000 + '"}}\n'
    with pytest.raises(RecetteInvalide, match="corps"):
        lire_texte(RECETTE.format(moteur="http", racine="http://127.0.0.1:1", post=gros))
