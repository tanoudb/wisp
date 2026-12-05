"""Le transport de la commande `wisp "<demande>" <adresse>` : le profil choisit le client nu quand le site ne montre
aucune protection, l'écrit dans la recette avec sa raison, et la récolte monte à l'empreinte au premier refus (page
relue, rien perdu). Un site qui refuse le client nu dès le profil reçoit l'empreinte d'emblée. Faux site local."""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from banc_methodes import html_ssr

from wisp import cli

DEMANDE = "titre, prix, ville et lien de chaque annonce"


class SiteQuiRefuseLeNu:
    """Le faux site `html_ssr` ; le client nu (agent « Wisp ») est refusé (403) à partir de sa `n`-ième requête."""

    def __init__(self, pages: int, refuse_des: int | None) -> None:
        self.agents: list[tuple[str, str]] = []
        self._nu_vus = 0
        self.refuse_des = refuse_des
        site = self
        self.cas = html_ssr("", pages)

        class H(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def do_GET(self) -> None:  # noqa: N802
                agent = self.headers.get("User-Agent", "")
                site.agents.append((self.path, agent))
                nu = "Wisp" in agent
                if nu:
                    site._nu_vus += 1
                refuse = nu and site.refuse_des is not None and site._nu_vus >= site.refuse_des
                if self.path == "/robots.txt":
                    statut, corps = 200, b"User-agent: *\nAllow: /\n"
                elif refuse:
                    statut, corps = 403, b"<html><body>Forbidden</body></html>"
                else:
                    route = site.cas.routes.get(("GET", self.path.split("?")[0]))
                    statut, corps = (route[0], route[2].encode()) if route else (404, b"<html>absent</html>")
                self.send_response(statut)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(corps)))
                self.end_headers()
                self.wfile.write(corps)

            def log_message(self, *args) -> None:
                pass

        self._http = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.racine = f"http://127.0.0.1:{self._http.server_address[1]}"
        threading.Thread(target=self._http.serve_forever, daemon=True).start()

    def fermer(self) -> None:
        self._http.shutdown()
        self._http.server_close()

    def lus_par(self, nu: bool) -> list[str]:
        return [c for c, a in self.agents if c != "/robots.txt" and ("Wisp" in a) == nu]


@pytest.fixture
def faux_site():
    sites: list[SiteQuiRefuseLeNu] = []

    def faire(pages: int, refuse_des: int | None = None) -> SiteQuiRefuseLeNu:
        sites.append(SiteQuiRefuseLeNu(pages, refuse_des))
        return sites[-1]

    yield faire
    for s in sites:
        s.fermer()


def lignes_de(sortie):
    fichiers = sorted(sortie.glob("passe-*/annonces.jsonl"))
    return [json.loads(ligne) for ligne in fichiers[-1].read_text(encoding="utf-8").splitlines() if ligne.strip()]


def test_un_site_sans_protection_est_lu_par_le_client_nu_et_la_recette_le_dit(faux_site, tmp_path, capsys):
    site = faux_site(3)
    assert cli.main([DEMANDE, f"{site.racine}/", "--sortie", str(tmp_path)]) == 0
    sortie = capsys.readouterr().out
    recette = (tmp_path / "recette.yaml").read_text(encoding="utf-8")
    assert "transport: nu" in recette and "# Transport : nu (aucun signe de protection" in recette
    assert "Transport          nu (" in sortie
    assert len(lignes_de(tmp_path)) == 18
    assert site.lus_par(nu=True)  # les pages de la récolte sont passées par le client nu
    journal = json.loads((tmp_path / "essai.json").read_text(encoding="utf-8"))
    assert journal["transport"]["choisi"] == "nu" and journal["transport"]["montees"] == []


def test_un_site_qui_refuse_le_nu_des_le_profil_recoit_l_empreinte_d_emblee(faux_site, tmp_path, capsys):
    site = faux_site(3, refuse_des=1)
    assert cli.main([DEMANDE, f"{site.racine}/", "--sortie", str(tmp_path)]) == 0
    recette = (tmp_path / "recette.yaml").read_text(encoding="utf-8")
    assert "transport: empreinte" in recette and "refusé à l'adresse de départ" in recette
    assert len(lignes_de(tmp_path)) == 18
    assert len(site.lus_par(nu=True)) == 1  # une seule requête du nu : la preuve du profil, puis plus jamais


def test_le_premier_refus_pendant_la_recolte_monte_a_l_empreinte_sans_rien_perdre(faux_site, tmp_path, capsys):
    site = faux_site(12, refuse_des=6)  # profil et essai : acceptés ; la 6e requête du nu est refusée
    assert cli.main([DEMANDE, f"{site.racine}/", "--sortie", str(tmp_path)]) == 0
    sortie = capsys.readouterr().out
    assert len(lignes_de(tmp_path)) == 72  # la page refusée a été relue à l'empreinte
    assert "monté de nu à empreinte" in sortie and "statut 403" in sortie
    journal = json.loads((tmp_path / "essai.json").read_text(encoding="utf-8"))
    assert journal["transport"]["choisi"] == "nu" and len(journal["transport"]["montees"]) == 1
    apres = site.lus_par(nu=True)
    # cinq lectures acceptées, une refusée, puis plus de nu ; des lectures déjà parties en parallèle peuvent avoir été
    # refusées en même temps (une seule montée est notée)
    assert 6 <= len(apres) <= 6 + 5
