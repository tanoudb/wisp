"""Le déploiement Linux : unité systemd et lanceur de veille (syntaxe, arguments, garde-fous)."""

from __future__ import annotations

import configparser
import json
import os
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

RACINE = Path(__file__).resolve().parent.parent
DEPLOI = RACINE / "deploy"
UNITE = DEPLOI / "wisp-veille.service"
LANCEUR = DEPLOI / "wisp-veille.sh"


def _unite() -> configparser.ConfigParser:
    analyseur = configparser.ConfigParser(strict=False, interpolation=None)
    analyseur.read(UNITE, encoding="utf-8")
    return analyseur


def test_l_unite_tourne_sous_un_utilisateur_dedie_et_redemarre():
    service = _unite()["Service"]
    assert service["User"] == "wisp" and service["Group"] == "wisp"
    assert service["Restart"] == "always" and int(service["RestartSec"]) > 0
    assert service["WorkingDirectory"] == "/opt/wisp"
    assert service["NoNewPrivileges"].lower() == "yes"
    # Une passe en cours doit pouvoir finir sur SIGTERM avant que systemd ne tue.
    assert int(service["TimeoutStopSec"]) >= 300


def test_l_unite_lit_la_configuration_et_ecrit_seulement_dans_deux_dossiers():
    service = _unite()["Service"]
    assert service["EnvironmentFile"] == "-/etc/wisp/wisp.env"
    ecritures = service["ReadWritePaths"].split()
    assert "/opt/wisp/outputs" in ecritures and "/var/lib/wisp" in ecritures


def test_l_unite_lance_le_lanceur_de_veille_qui_existe():
    commande = _unite()["Service"]["ExecStart"].split()
    assert commande[0] == "/opt/wisp/deploy/wisp-veille.sh"
    assert (RACINE / "deploy" / "wisp-veille.sh").is_file()
    assert os.access(LANCEUR, os.X_OK)


def test_le_lanceur_est_un_script_posix_valide():
    assert subprocess.run(["sh", "-n", str(LANCEUR)], capture_output=True).returncode == 0


def _commande(*arguments: str, **environnement: str) -> list[str]:
    env = {
        **os.environ,
        "WISP_DRY_RUN": "1",
        "WISP_BIN": "/bin/echo",
        **environnement,
    }
    sortie = subprocess.run([str(LANCEUR), *arguments], env=env, capture_output=True, text=True, check=True).stdout
    return sortie.split()


def test_le_lanceur_demande_la_veille_et_ne_franchit_rien():
    commande = _commande("recettes/a.yaml")
    assert commande[:3] == ["/bin/echo", "recolte", "veiller"]
    assert "recettes/a.yaml" in commande
    assert "--continuer-sur-alerte" in commande  # un site qui bloque met en repli, ne s'acharne pas
    assert "--robots" in commande  # service de longue durée : robots.txt et Crawl-delay
    assert "--sans-notif" in commande
    assert commande[commande.index("--intervalle") + 1] == "300"


def test_le_lanceur_transmet_intervalle_plafond_webhook_et_cycles():
    commande = _commande(
        "recettes/a.yaml",
        "recettes/b.yaml",
        WISP_INTERVALLE="120",
        WISP_PAGES_MAX="50",
        WISP_WEBHOOK="https://exemple.test/hook",
        WISP_CYCLES="2",
        WISP_SORTIE="/tmp/sortie",
    )  # fmt: skip
    assert commande[commande.index("--intervalle") + 1] == "120"
    assert commande[commande.index("--pages-max") + 1] == "50"
    assert commande[commande.index("--webhook") + 1] == "https://exemple.test/hook"
    assert commande[commande.index("--cycles") + 1] == "2"
    assert commande[commande.index("--sortie") + 1] == "/tmp/sortie"
    assert "recettes/a.yaml" in commande and "recettes/b.yaml" in commande


def test_le_lanceur_transmet_les_heures_calmes():
    commande = _commande("recettes/a.yaml", WISP_HEURES_CALMES="22:00-07:00")
    assert commande[commande.index("--heures-calmes") + 1] == "22:00-07:00"
    sans = _commande("recettes/a.yaml", WISP_HEURES_CALMES="")
    assert "--heures-calmes" not in sans  # vide : aucun répit, rien de changé
    exemple = (DEPLOI / "wisp.env.example").read_text(encoding="utf-8")
    assert "WISP_HEURES_CALMES=" in exemple


def test_un_lanceur_sans_recette_refuse_avant_toute_requete():
    resultat = subprocess.run([str(LANCEUR)], env={**os.environ, "WISP_DRY_RUN": "1"}, capture_output=True)
    assert resultat.returncode == 2


def test_l_exemple_d_environnement_porte_les_chemins_durables():
    texte = (DEPLOI / "wisp.env.example").read_text(encoding="utf-8")
    for cle in ("WISP_AUTORISATIONS", "WISP_MEMOIRE", "WISP_METHODES"):
        assert f"{cle}=" in texte


def test_le_mode_d_emploi_donne_les_commandes_de_service():
    texte = (DEPLOI / "README.md").read_text(encoding="utf-8")
    assert "systemctl enable --now wisp-veille" in texte
    assert "journalctl -u wisp-veille" in texte
    assert "ne franchit ni CAPTCHA" in texte


@pytest.mark.parametrize("chemin", ["wisp-veille.service", "wisp-veille.sh", "wisp.env.example", "README.md"])
def test_les_fichiers_de_deploiement_sont_presents(chemin):
    assert (DEPLOI / chemin).is_file()


class _SiteLocal:
    """Un catalogue local d'une page : la veille peut tourner deux cycles sans réseau."""

    def __init__(self) -> None:
        html = (
            b"<html><body>"
            b'<div class="item"><span class="ref">A1</span><span class="titre">Paire Alpha</span>'
            b'<span class="prix">190</span><a class="lien" href="/p/A1">voir</a></div>'
            b"</body></html>"
        )

        robots = b"User-agent: *\nAllow: /\n"

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                # `/robots.txt` est un fichier (texte) : une page à sa place, même en 200, vaudrait « non lu ».
                corps = robots if self.path == "/robots.txt" else html
                self.send_response(200)
                self.send_header(
                    "Content-Type",
                    "text/plain; charset=utf-8" if self.path == "/robots.txt" else "text/html; charset=utf-8",
                )
                self.send_header("Content-Length", str(len(corps)))
                self.end_headers()
                self.wfile.write(corps)

            def log_message(self, *_args: object) -> None:
                return

        self._httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.racine = f"http://127.0.0.1:{self._httpd.server_address[1]}"
        self._fil = threading.Thread(target=self._httpd.serve_forever, daemon=True)

    def __enter__(self) -> _SiteLocal:
        self._fil.start()
        return self

    def __exit__(self, *_args: object) -> None:
        self._httpd.shutdown()
        self._httpd.server_close()


def test_le_lanceur_fait_deux_cycles_sur_un_site_local(tmp_path):
    """Le service, de bout en bout : le lanceur, le vrai `wisp recolte veiller`, deux cycles, puis sortie code 0."""
    binaire = Path(sys.executable).parent / "wisp"
    if not binaire.is_file():
        pytest.skip("console script `wisp` absent de cet environnement")
    with _SiteLocal() as site:
        recette = tmp_path / "catalogue.yaml"
        recette.write_text(
            f"""recette: 1
nom: catalogue
hotes: [127.0.0.1]
depart: [{{url: '{site.racine}/liste', type: liste}}]
rythme: libre
pages:
  liste:
    url: '^/liste$'
    requis: ".item"
    enregistrements:
      - collection: produits
        cle: ref
        similaires: ".item"
        champs:
          ref: ".ref"
          titre: ".titre"
          prix: {{css: ".prix", format: entier}}
          lien: {{css: ".lien", attribut: href, lien: true}}
""",
            encoding="utf-8",
        )
        sortie = tmp_path / "sortie"
        env = {
            **os.environ,
            "WISP_BIN": str(binaire),
            "WISP_CYCLES": "2",
            "WISP_INTERVALLE": "0",
            "WISP_PAGES_MAX": "1",
            "WISP_SORTIE": str(sortie),
            "WISP_MEMOIRE": str(tmp_path / "memoire"),
            "WISP_METHODES": str(tmp_path / "methodes"),
        }
        fini = subprocess.run(  # noqa: S603 — le lanceur du dépôt, arguments fixes
            [str(LANCEUR), str(recette)], env=env, capture_output=True, text=True, timeout=180
        )

    assert fini.returncode == 0, f"out={fini.stdout}\nerr={fini.stderr}"
    contenu = (sortie / "veille.jsonl").read_text(encoding="utf-8")
    lignes = [json.loads(ligne) for ligne in contenu.splitlines() if ligne]
    assert [ligne["cycle"] for ligne in lignes] == [1, 2]
    assert all(ligne["code"] == 0 for ligne in lignes)
