"""Une page attendue qui n'a rien rendu remonte partout : un compteur `echecs` (résumé de fin, `resume.json` et
`rapport.md`), un fichier `echecs.jsonl` dans le dossier de la passe (adresse, type, statut, décision), et `--strict`
qui rend le code de sortie non nul. Avant : un 404 de fiche passait pour une page faite (« 0 échec(s) », rapport
ACCEPTÉ, aucune trace).

Une fin déclarée par la recette (`statuts_de_fin`, décision `fin`) reste une fin attendue : ni échec, ni fichier, ni
code non nul. Faux site local et moteur `http` : aucune requête vers un hôte réel.
"""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from wisp import cli

LISTE = """<!doctype html><html><head><meta charset="utf-8"><title>Liste</title></head><body>
<a href="/fiche-un">fiche un</a> <a href="/fiche-manquante">fiche manquante</a>
</body></html>"""

FICHE = """<!doctype html><html><head><meta charset="utf-8"><title>Fiche</title></head><body>
<h1 class="titre">produit un</h1><span class="prix">10</span></body></html>"""

RECETTE = """recette: 1
nom: sonde-echecs
autorisation: "boucle locale : site de test local, sans réseau"
moteur: http
hotes: [127.0.0.1]
depart:
  - {{url: '{base}/liste', type: liste}}
rythme: libre

pages:
  liste:
    url: '^/liste$'
    requis: "a"
    suivre:
      - {{liens: "a", vers: fiche}}
  fiche:
    url: '^/fiche-[a-z-]+$'
    requis: "h1.titre"{fin}
    enregistrements:
      - collection: produits
        cle: titre
        champs:
          titre: "h1.titre"
          prix: {{css: "span.prix", format: nombre}}
"""


class FauxSite:
    """`/liste` donne deux fiches : `/fiche-un` (200, `h1.titre`) et `/fiche-manquante` (404, sans `h1.titre`)."""

    def __init__(self) -> None:
        class Gestionnaire(BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802 — nom imposé par http.server
                if self.path == "/liste":
                    corps, statut = LISTE.encode(), 200
                elif self.path == "/fiche-un":
                    corps, statut = FICHE.encode(), 200
                else:
                    corps, statut = "<html><body>introuvable</body></html>".encode(), 404
                self.send_response(statut)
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


def recolter(tmp_path: Path, site: FauxSite, *, fin: str = "", strict: bool = False) -> tuple[int, Path]:
    recette = tmp_path / "recette.yaml"
    recette.write_text(RECETTE.format(base=site.racine, fin=fin), encoding="utf-8")
    commande = ["recolte", "lancer", str(recette), "--sortie", str(tmp_path / "sortie")]
    if strict:
        commande.append("--strict")
    code = cli.main(commande)
    return code, tmp_path / "sortie" / "passe-001"


def resume_de(passe: Path) -> dict:
    return json.loads((passe / "resume.json").read_text(encoding="utf-8"))


def test_une_fiche_404_est_comptee_et_tracee(tmp_path):
    with FauxSite() as site:
        code, passe = recolter(tmp_path, site)
    assert code == 0  # sans `--strict`, le code ne change pas : Stok seul décide de relancer
    r = resume_de(passe)
    assert r["pages"]["echecs"] == 1 and r["pages"]["introuvables"] == 1
    assert r["pages"]["faites"] == 2 and r["pages"]["par_type"] == {"fiche": 1, "liste": 1}
    assert r["strict"] is False
    # la trace, dans le dossier de la passe
    lignes = (passe / "echecs.jsonl").read_text(encoding="utf-8").splitlines()
    assert [json.loads(ligne) for ligne in lignes] == [
        {
            "adresse": f"{site.racine}/fiche-manquante",
            "type": "fiche",
            "statut": 404,
            "decision": "introuvable",
        }
    ]
    assert "echecs.jsonl" in r["fichiers"]
    # le rapport ne dit plus 100 % sans le dire
    rapport = (passe / "rapport.md").read_text(encoding="utf-8")
    assert "ACCEPTÉ avec avertissements" in rapport and "Échecs de lecture" in rapport
    assert "/fiche-manquante" in rapport and "statut 404" in rapport
    assert "100.0% (lignes écrites" in rapport
    assert r["qualite"]["echecs_lecture"] == 1


def test_strict_rend_le_code_de_sortie_non_nul(tmp_path):
    with FauxSite() as site:
        code, passe = recolter(tmp_path, site, strict=True)
    assert code == 1  # `--strict` : une page attendue sans contenu n'est pas un succès
    assert resume_de(passe)["strict"] is True and resume_de(passe)["pages"]["echecs"] == 1


def test_une_fin_declaree_par_la_recette_n_est_pas_un_echec(tmp_path):
    with FauxSite() as site:
        code, passe = recolter(tmp_path, site, fin="\n    statuts_de_fin: [404]", strict=True)
    assert code == 0  # le site a dit « plus de page » : la recette l'a déclaré, rien à compter
    r = resume_de(passe)
    assert r["pages"]["echecs"] == 0 and r["pages"]["fins"] == 1 and r["pages"]["introuvables"] == 0
    assert not (passe / "echecs.jsonl").exists() and "echecs.jsonl" not in r["fichiers"]
    rapport = (passe / "rapport.md").read_text(encoding="utf-8")
    assert "Échecs de lecture" not in rapport and "Verdict : ACCEPTÉ" in rapport
