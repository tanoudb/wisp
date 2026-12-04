"""Le contrôle de qualité branché sur la récolte : sur un faux site local, une sortie propre est ACCEPTÉE et écrite,
un champ obligatoire vidé à 30 % est BLOQUÉ (aucun fichier de données, un rapport qui dit pourquoi), 5 % de vides
donnent une alerte (données écrites, avertissement dans le rapport)."""

from __future__ import annotations

import csv
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from wisp import cli

N = 20

RECETTE = """recette: 1
nom: faux-site
moteur: http
hotes: [127.0.0.1]
depart: [{departs}]
rythme: libre
pages:
  fiche:
    url: '^/f/'
    enregistrements:
      - collection: fiches
        cle: ref
        champs:
          ref: ".ref"
          prix: {{css: ".prix", format: entier}}
          surface: {{css: ".surface", format: entier}}
"""


class FauxSite:
    """Fiches `/f/<n>` ; `abime(n)` dit quelles fiches ont un prix vide ou hors plage (valeur `prix_hors`)."""

    def __init__(self, vide=lambda n: False, prix=lambda n: 200_000 + 100 * (n % 10)) -> None:
        def page(n: int) -> str:
            prix_n = "" if vide(n) else prix(n)
            return (
                f"<html><body><h1>Fiche {n}</h1><span class='ref'>R{n}</span>"
                f"<span class='prix'>{prix_n}</span><span class='surface'>{40 + n % 5}</span></body></html>"
            )

        class Gestionnaire(BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802
                if not self.path.startswith("/f/"):
                    self.send_error(404)
                    return
                corps = page(int(self.path[3:])).encode()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(corps)))
                self.end_headers()
                self.wfile.write(corps)

            def log_message(self, *args):
                pass

        self._serveur = ThreadingHTTPServer(("127.0.0.1", 0), Gestionnaire)
        self.racine = f"http://127.0.0.1:{self._serveur.server_address[1]}"

    def __enter__(self) -> FauxSite:
        threading.Thread(target=self._serveur.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *_):
        self._serveur.shutdown()
        self._serveur.server_close()


def recolter(tmp_path: Path, site: FauxSite) -> Path:
    departs = ", ".join(f"{{url: '{site.racine}/f/{n}', type: fiche}}" for n in range(N))
    recette = tmp_path / "recette.yaml"
    recette.write_text(RECETTE.format(departs=departs), encoding="utf-8")
    cli.main(["recolte", "lancer", str(recette), "--sortie", str(tmp_path / "sortie")])
    return tmp_path / "sortie" / "passe-001"


def resume_de(passe: Path) -> dict:
    return json.loads((passe / "resume.json").read_text(encoding="utf-8"))


def test_une_recolte_propre_est_acceptee_et_ecrite(tmp_path):
    with FauxSite() as site:
        passe = recolter(tmp_path, site)
    assert resume_de(passe)["qualite"]["verdict"] == "ACCEPTÉ"
    assert (passe / "fiches.jsonl").exists() and (passe / "qualite.csv").exists()
    assert "ACCEPTÉ" in (passe / "rapport.md").read_text(encoding="utf-8")
    assert len((passe / "fiches.jsonl").read_text(encoding="utf-8").splitlines()) == N


def test_un_champ_obligatoire_vide_a_30_pour_cent_bloque_la_sortie(tmp_path):
    with FauxSite(vide=lambda n: n % 10 < 3) as site:
        passe = recolter(tmp_path, site)
    assert resume_de(passe)["qualite"]["verdict"] == "BLOQUÉ"
    assert not (passe / "fiches.jsonl").exists() and not (passe / "fiches.csv").exists()
    rapport = (passe / "rapport.md").read_text(encoding="utf-8")
    assert "BLOQUÉ" in rapport and "fiches.prix" in rapport
    # les données restent dans l'état de la récolte
    assert (tmp_path / "sortie" / "etat.sqlite3").exists()


def test_un_champ_vide_a_5_pour_cent_alerte_et_les_donnees_sont_ecrites(tmp_path):
    with FauxSite(vide=lambda n: n == 0) as site:
        passe = recolter(tmp_path, site)
    assert resume_de(passe)["qualite"]["verdict"] == "ACCEPTÉ avec avertissements"
    assert (passe / "fiches.jsonl").exists()
    debut = (passe / "rapport.md").read_text(encoding="utf-8").split("\n## ")[0]
    assert "fiches.prix" in debut


def test_une_valeur_hors_plage_est_mise_de_cote_dans_qualite_csv(tmp_path):
    with FauxSite(prix=lambda n: -5 if n == 7 else 200_000 + 100 * (n % 10)) as site:
        passe = recolter(tmp_path, site)
    with (passe / "qualite.csv").open(encoding="utf-8-sig", newline="") as flux:
        lignes = list(csv.DictReader(flux, delimiter=";"))
    assert [(r["raison"], r["champ"], r["valeur"]) for r in lignes] == [("valeur douteuse", "prix", "-5")]
    assert len((passe / "fiches.jsonl").read_text(encoding="utf-8").splitlines()) == N - 1
