"""Le JSON embarqué, de bout en bout : faux site local, moteur `auto`, sans navigateur (aucun réseau hors machine)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from site_factice import SiteFactice

from wisp import cli
from wisp.escalade import MoteurAuto
from wisp.parcours import Reponse
from wisp.recettes import contenu_json, lire_texte

FORMES = {
    "ld": ('{bloc: "ld+json", elements: "[*]"}', "text", "author.name", "tags[*]"),
    "next": ('{bloc: "next_data", elements: "props.citations[*]"}', "text", "author.name", "tags[*]"),
    "etat": ('{bloc: "etat:__INITIAL_STATE__", elements: "citations[*]"}', "text", "author.name", "tags[*]"),
    "variable": ('{bloc: "variable:data", elements: "[*]"}', "text", "author.name", "tags[*]"),
}

RECETTE = """recette: 1
nom: citations-{forme}
moteur: auto
hotes: [127.0.0.1]
depart: [{{url: '{racine}/json/{forme}', type: liste}}]
rythme: libre
pages:
  liste:
    url: '^/json/'
    enregistrements:
      - collection: citations
        cle: texte
        json: {source}
        champs:
          texte: {{json: "{texte}"}}
          auteur: {{json: "{auteur}"}}
          etiquettes: {{json: "{etiquettes}", tous: true}}
          note: {{json: "note", format: entier}}
"""


def lancer(tmp_path: Path, site: SiteFactice, forme: str) -> int:
    source, texte, auteur, etiquettes = FORMES.get(forme, FORMES["variable"])
    recette = tmp_path / "recette.yaml"
    recette.write_text(
        RECETTE.format(
            forme=forme, racine=site.racine, source=source, texte=texte, auteur=auteur, etiquettes=etiquettes
        ),
        encoding="utf-8",
    )
    return cli.main(["recolte", "lancer", str(recette), "--sortie", str(tmp_path / "sortie")])


def lignes(tmp_path: Path) -> list[dict]:
    chemin = tmp_path / "sortie" / "passe-001" / "citations.jsonl"
    return [json.loads(ligne) for ligne in chemin.read_text(encoding="utf-8").splitlines()]


@pytest.fixture
def site():
    with SiteFactice() as s:
        yield s


@pytest.mark.parametrize("forme", list(FORMES))
def test_les_quatre_formes_sont_lues_sans_monter_au_navigateur(tmp_path, site, forme):
    assert lancer(tmp_path, site, forme) == 0
    lues = lignes(tmp_path)
    verite = site.citations_json()
    assert [(c["texte"], c["auteur"], c["etiquettes"], c["note"]) for c in lues] == [
        (v["text"], v["author"]["name"], v["tags"], v["note"]) for v in verite
    ]
    assert {c["_source"] for c in lues} == {"json"}
    escalade = json.loads((tmp_path / "sortie" / "passe-001" / "resume.json").read_text(encoding="utf-8"))["escalade"]
    assert escalade["montees"] == [] and escalade["niveau_atteint"] == "rapide"
    assert escalade["lectures_par_niveau"]["navigateur"] == 0
    csv = (tmp_path / "sortie" / "passe-001" / "citations.csv").read_text(encoding="utf-8-sig")
    assert "_source" in csv.splitlines()[0] and ";json" in csv


def test_les_enregistrements_du_dom_portent_la_source_dom(tmp_path):
    with SiteFactice(annonces=3, par_page=5) as site:
        recette = tmp_path / "recette.yaml"
        recette.write_text(site.recette(), encoding="utf-8")
        assert cli.main(["recolte", "lancer", str(recette), "--moteur", "http", "--sortie", str(tmp_path / "s")]) == 0
    sortie = (tmp_path / "s" / "passe-001" / "annonces.jsonl").read_text(encoding="utf-8")
    assert {json.loads(ligne)["_source"] for ligne in sortie.splitlines()} == {"dom"}


# --- le moteur auto : le bloc JSON vaut contenu attendu ------------------------------------------------------------


class Cran:
    def __init__(self, nom: str, html: str) -> None:
        self.nom, self.html, self.lectures = nom, html, 0

    def ouvrir(self):
        pass

    def fermer(self):
        pass

    def description(self):
        return {"nom": self.nom}

    def lire(self, adresse):
        self.lectures += 1
        return Reponse(200, adresse, self.html, 5.0, None, {})


def moteur_auto(site: SiteFactice, rapide: Cran, navigateur: Cran) -> MoteurAuto:
    source, texte, auteur, etiquettes = FORMES["variable"]
    recette = lire_texte(
        RECETTE.format(
            forme="variable", racine=site.racine, source=source, texte=texte, auteur=auteur, etiquettes=etiquettes
        )
    )
    return MoteurAuto(
        [("rapide", lambda: rapide), ("navigateur", lambda: navigateur)],
        json_de=lambda adresse: contenu_json(recette.pages["liste"]),
    )


def test_la_page_http_avec_son_bloc_json_ne_fait_pas_monter(site):
    rapide, nav = Cran("rapide", site.page_json("variable")), Cran("navigateur", site.page_json("variable"))
    moteur = moteur_auto(site, rapide, nav)
    moteur.ouvrir()
    moteur.lire(f"{site.racine}/json/variable")
    bilan = moteur.bilan_escalade()
    assert bilan["niveau_atteint"] == "rapide" and bilan["montees"] == []
    assert bilan["lectures_par_niveau"] == {"rapide": 1, "navigateur": 0}
    assert nav.lectures == 0


def test_sans_le_bloc_json_la_page_est_vide_et_le_moteur_monte(site):
    rapide, nav = Cran("rapide", site.page_json("coque")), Cran("navigateur", site.page_json("variable"))
    moteur = moteur_auto(site, rapide, nav)
    moteur.ouvrir()
    reponse = moteur.lire(f"{site.racine}/json/coque")
    bilan = moteur.bilan_escalade()
    assert bilan["niveau_atteint"] == "navigateur"
    assert bilan["montees"][0]["verdict"] == "vide" and "bloc JSON" in bilan["montees"][0]["motif"]
    assert "var data" in reponse.html


def test_un_bloc_json_casse_fait_monter_comme_un_bloc_absent(site):
    casse = "<html><body><h1>Citations</h1><script>var data = [undefined];</script></body></html>"
    rapide, nav = Cran("rapide", casse), Cran("navigateur", site.page_json("variable"))
    moteur = moteur_auto(site, rapide, nav)
    moteur.ouvrir()
    moteur.lire(f"{site.racine}/json/variable")
    assert moteur.bilan_escalade()["niveau_atteint"] == "navigateur"
