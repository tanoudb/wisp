"""Le type de page `reponse: json`, de bout en bout : faux site local, API paginée (`next`), moteur `http` puis `auto`
(aucun réseau hors machine, aucun navigateur : le moteur `auto` ne monte pas sur un JSON vide)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from site_factice import SiteFactice

from wisp import cli
from wisp.escalade import MoteurAuto
from wisp.parcours import Reponse
from wisp.recettes import contenu_json, lire_texte

RECETTE = """recette: 1
nom: citations-api
moteur: {moteur}
hotes: [127.0.0.1]
depart: [{{url: '{racine}{depart}', type: api}}]
rythme: libre
pages:
  api:
    url: '^/api/(citations|vide|casse|liste)'
    reponse: json
    enregistrements:
      - collection: citations
        cle: id
        json: {{bloc: "reponse", elements: "{elements}"}}
        champs:
          id: {{json: "id", format: entier}}
          texte: {{json: "texte"}}
          auteur: {{json: "auteur.nom"}}
          note: {{json: "note", format: entier}}
    suivre:
      - {{json: "next", vers: api}}
"""


@pytest.fixture
def site():
    with SiteFactice() as s:
        yield s


def lancer(tmp_path: Path, site: SiteFactice, depart: str, moteur: str = "http", elements: str = "results[*]") -> int:
    recette = tmp_path / "recette.yaml"
    recette.write_text(
        RECETTE.format(moteur=moteur, racine=site.racine, depart=depart, elements=elements), encoding="utf-8"
    )
    return cli.main(["recolte", "lancer", str(recette), "--sortie", str(tmp_path / "sortie")])


def lignes(tmp_path: Path) -> list[dict]:
    chemin = tmp_path / "sortie" / "passe-001" / "citations.jsonl"
    return [json.loads(ligne) for ligne in chemin.read_text(encoding="utf-8").splitlines()]


def test_la_pagination_par_next_va_au_bout_et_rend_les_citations_exactes(tmp_path, site):
    assert lancer(tmp_path, site, "/api/citations?page=1") == 0
    lues = lignes(tmp_path)
    verite = site.citations_api()
    assert [(c["id"], c["texte"], c["auteur"], c["note"]) for c in lues] == [
        (v["id"], v["texte"], v["auteur"]["nom"], v["note"]) for v in verite
    ]
    assert {c["_source"] for c in lues} == {"json"}
    assert [r for r in site.requetes if r.startswith("/api/")] == [f"/api/citations?page={n}" for n in (1, 2, 3)]


def test_un_next_absolu_du_meme_hote_est_suivi(tmp_path, site):
    assert lancer(tmp_path, site, "/api/citations?page=1&absolu=1") == 0
    assert len(lignes(tmp_path)) == 7
    assert site.requetes.count("/api/citations?page=3&absolu=1") == 1


def test_un_tableau_a_la_racine_se_lit(tmp_path, site):
    assert lancer(tmp_path, site, "/api/liste", elements="[*]") == 0
    assert [c["id"] for c in lignes(tmp_path)] == list(range(1, 8))


@pytest.mark.parametrize("depart", ["/api/vide", "/api/casse"])
def test_une_reponse_vide_ou_cassee_ne_donne_rien_et_n_ouvre_pas_de_navigateur(tmp_path, site, depart):
    """Moteur `auto` : un JSON vide ou coupé est le verdict `vide`, que le cran navigateur n'améliorerait pas."""
    lancer(tmp_path, site, depart, moteur="auto")
    assert not (tmp_path / "sortie" / "passe-001" / "citations.jsonl").exists() or lignes(tmp_path) == []
    resume = json.loads((tmp_path / "sortie" / "passe-001" / "resume.json").read_text(encoding="utf-8"))
    assert resume["escalade"]["niveau_atteint"] == "rapide" and resume["escalade"]["montees"] == []
    assert resume["escalade"]["lectures_par_niveau"]["navigateur"] == 0


# --- le moteur auto, avec de faux crans -------------------------------------------------------------------------


class Cran:
    def __init__(self, nom: str, statut: int, corps: str) -> None:
        self.nom, self.statut, self.corps, self.lectures = nom, statut, corps, 0

    def ouvrir(self):
        pass

    def fermer(self):
        pass

    def description(self):
        return {"nom": self.nom}

    def lire(self, adresse):
        self.lectures += 1
        return Reponse(self.statut, adresse, self.corps, 5.0, None, {"content-type": "application/json"})


def auto(site: SiteFactice, rapide: Cran, navigateur: Cran) -> MoteurAuto:
    recette = lire_texte(
        RECETTE.format(moteur="auto", racine=site.racine, depart="/api/citations", elements="results[*]")
    )
    return MoteurAuto(
        [("rapide", lambda: rapide), ("navigateur", lambda: navigateur)],
        json_de=lambda adresse: contenu_json(recette.pages["api"]),
    )


def test_auto_ne_monte_pas_sur_un_json_vide_mais_monte_sur_un_refus_ou_un_defi(site):
    utile = json.dumps(site.api_citations(1))
    adresse = f"{site.racine}/api/citations?page=1"

    rapide, nav = Cran("rapide", 200, '{"results": []}'), Cran("navigateur", 200, utile)
    moteur = auto(site, rapide, nav)
    moteur.ouvrir()
    moteur.lire(adresse)
    assert moteur.bilan_escalade()["niveau_atteint"] == "rapide" and nav.lectures == 0
    assert moteur.dernier_verdict.etat == "vide"

    rapide, nav = (
        Cran(
            "rapide", 403, "<html><head><title>Attention Required! | Cloudflare</title></head><body>Sorry</body></html>"
        ),
        Cran("navigateur", 200, utile),
    )
    moteur = auto(site, rapide, nav)
    moteur.ouvrir()
    moteur.lire(adresse)
    assert moteur.bilan_escalade()["niveau_atteint"] == "navigateur" and moteur.dernier_verdict.etat == "ok"
