"""Nombres hostiles dans un bloc JSON de la page : jamais d'exception, jamais de `Infinity` dans l'export."""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from wisp import cli
from wisp.etat import Etat
from wisp.export import _ecrire_fichiers
from wisp.parcours import RefusParcours
from wisp.recettes import extraire, lire_texte

GEANT = "1" + "0" * 400  # entier de 401 chiffres : `int` Python, mais hors de portée d'un `float`

RECETTE = """recette: 1
nom: nombres
moteur: http
hotes: [127.0.0.1]
depart: [{{url: '{racine}/p/1', type: liste}}]
rythme: libre
pages:
  liste:
    url: '^/p/'
    enregistrements:
      - collection: biens
        cle: ref
        json: {{bloc: "variable:data", elements: "[*]"}}
        champs:
          ref: {{json: "ref"}}
          prix: {{json: "prix", format: {format}}}
"""


def page(valeur: str, ref: str = "a") -> str:
    return (
        f'<html><body><h1>Biens</h1><script>var data = [{{"ref": "{ref}", "prix": {valeur}}}];</script></body></html>'
    )


class Serveur:
    """Un petit site local qui sert la même page à toute adresse sous `/p/`."""

    def __init__(self, html: str) -> None:
        corps = html.encode()

        class Gestionnaire(BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802
                if not self.path.startswith("/p/"):
                    self.send_error(404)
                    return
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(corps)))
                self.end_headers()
                self.wfile.write(corps)

            def log_message(self, *args):
                pass

        self._serveur = ThreadingHTTPServer(("127.0.0.1", 0), Gestionnaire)
        self.racine = f"http://127.0.0.1:{self._serveur.server_address[1]}"

    def __enter__(self) -> Serveur:
        threading.Thread(target=self._serveur.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *_):
        self._serveur.shutdown()
        self._serveur.server_close()


def recolter(tmp_path: Path, valeur: str, format: str) -> int:
    with Serveur(page(valeur)) as site:
        recette = tmp_path / "recette.yaml"
        recette.write_text(RECETTE.format(racine=site.racine, format=format), encoding="utf-8")
        return cli.main(["recolte", "lancer", str(recette), "--sortie", str(tmp_path / "sortie")])


@pytest.mark.parametrize("format", ["nombre", "texte", "entier"])
@pytest.mark.parametrize("valeur", ["1e400", "-1e400", GEANT])
def test_une_passe_avec_un_nombre_hostile_se_termine_et_ne_laisse_pas_d_infini(tmp_path, valeur, format):
    assert recolter(tmp_path, valeur, format) == 0
    brut = (tmp_path / "sortie" / "passe-001" / "biens.jsonl").read_text(encoding="utf-8")
    assert "Infinity" not in brut and "NaN" not in brut
    lignes = [json.loads(ligne) for ligne in brut.splitlines()]  # JSON valide, ligne par ligne
    assert [ligne.get("prix") for ligne in lignes] == [None]
    resume = json.loads((tmp_path / "sortie" / "passe-001" / "resume.json").read_text(encoding="utf-8"))
    assert resume["alertes_lecture"]["total"] >= 1


def lire_recette(format: str):
    return lire_texte(RECETTE.format(racine="http://127.0.0.1:1", format=format))


@pytest.mark.parametrize("format", ["nombre", "texte", "entier"])
@pytest.mark.parametrize("valeur", ["1e400", "-1e400", GEANT])
def test_extraire_rend_une_valeur_vide_et_une_alerte(valeur, format):
    resultat = extraire(lire_recette(format), page(valeur), "http://127.0.0.1:1/p/1", "liste")
    assert [e.donnees["prix"] for e in resultat.enregistrements] == [None]
    assert any("prix" in alerte for alerte in resultat.alertes)


@pytest.mark.parametrize("format", ["nombre", "texte"])
def test_un_nombre_ordinaire_reste_inchange(format):
    resultat = extraire(lire_recette(format), page("250000.5"), "http://127.0.0.1:1/p/1", "liste")
    assert not resultat.alertes
    assert [e.donnees["prix"] for e in resultat.enregistrements] == [250000.5]


def test_une_exception_inattendue_d_extraction_met_la_page_en_echec_et_la_passe_continue(tmp_path, monkeypatch):
    def casse(*_a, **_k):
        raise RuntimeError("extraction cassée")

    monkeypatch.setattr("wisp.parcours.repassages.extraire", casse)
    assert recolter(tmp_path, "1", "nombre") == 0
    resume = json.loads((tmp_path / "sortie" / "passe-001" / "resume.json").read_text(encoding="utf-8"))
    assert resume["pages"]["echecs"] == 1
    evenements = Etat(tmp_path / "sortie" / "etat.sqlite3").evenements(1)
    assert any(e["genre"] == "echec" and "extraction cassée" in e["detail"]["erreur"] for e in evenements)


def test_un_refus_voulu_pendant_l_extraction_n_est_pas_masque(tmp_path, monkeypatch):
    def refuse(*_a, **_k):
        raise RefusParcours("refus voulu")

    monkeypatch.setattr("wisp.parcours.repassages.extraire", refuse)
    assert recolter(tmp_path, "1", "nombre") != 0


def test_l_export_jsonl_refuse_un_non_fini_sans_planter(tmp_path):
    lignes = [{"ref": "a", "prix": float("inf")}, {"ref": "b", "prix": float("nan"), "v": [float("-inf")]}]
    _ecrire_fichiers(tmp_path, "biens", lignes, ["ref"])
    brut = (tmp_path / "biens.jsonl").read_text(encoding="utf-8")
    assert "Infinity" not in brut and "NaN" not in brut
    assert [json.loads(ligne) for ligne in brut.splitlines()] == [
        {"ref": "a", "prix": None},
        {"ref": "b", "prix": None, "v": [None]},
    ]
