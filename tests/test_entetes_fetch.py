"""Les en-têtes des appels `fetch` et XHR d'une page : le navigateur relève ceux que le script de la page ajoute à sa
requête (un jeton tiré d'un script), le profil essaie l'API sans puis avec, garde les nécessaires et retrouve leur
origine dans la page ; la recette ne porte jamais la valeur du jeton. Faux site local (un `fetch` envoie un jeton)."""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from wisp import cli
from wisp.api_json import decrire
from wisp.entetes import entetes_de_page

DEMANDE = "nom et prix de chaque produit"
PAGES = 3
PAR_PAGE = 10


def test_les_entetes_ordinaires_du_navigateur_ne_sont_pas_des_candidats():
    brut = {
        "user-agent": "Mozilla/5.0",
        "accept": "*/*",
        "accept-language": "fr-FR",
        "referer": "http://x/",
        "origin": "http://x",
        "sec-fetch-mode": "cors",
        "sec-ch-ua": '"Chromium"',
        "content-type": "application/json",
        "x-api-token": "abc123",
        "x-requested-with": "XMLHttpRequest",
    }
    assert entetes_de_page(brut) == {"x-api-token": "abc123", "x-requested-with": "XMLHttpRequest"}


def test_un_en_tete_d_identification_d_un_compte_n_est_jamais_candidat():
    brut = {"authorization": "Bearer zzz", "cookie": "a=b", "x-api-token": "abc123", "x-vide": " ", "x-ligne": "a\nb"}
    assert entetes_de_page(brut) == {"x-api-token": "abc123"}


def test_les_valeurs_relevees_ne_sortent_pas_dans_la_description_du_profil():
    r = decrire(
        "http://x/api",
        "GET",
        200,
        "application/json",
        '{"results": [{"a": 1}]}',
        entetes_requete={"x-api-token": "abc"},
    )
    assert "abc" not in repr(r) and "abc" not in json.dumps(r.__dict__, default=str)
    assert r.entetes_requete["x-api-token"] == "abc"  # le plan, lui, peut les rejouer


class SiteFetch:
    """Une page vide qui, en JavaScript, appelle `/api/produits?page=n` avec le jeton de son script `appData`."""

    def __init__(self, jeton: str = "jeton-du-script-42", exige: bool = True, dans_la_page: bool = True) -> None:
        self.jeton, self.exige, self.dans_la_page = jeton, exige, dans_la_page
        self.vues: list[tuple[str, dict[str, str]]] = []
        site = self

        class H(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def do_GET(self) -> None:  # noqa: N802
                chemin, _, requete = self.path.partition("?")
                entetes = {k.lower(): v for k, v in self.headers.items()}
                if chemin != "/robots.txt":
                    site.vues.append((self.path, entetes))
                if chemin == "/robots.txt":
                    return self._rendre(200, "User-agent: *\nAllow: /\n")
                if chemin == "/produits":
                    return self._rendre(200, site.page())
                if chemin == "/api/produits":
                    if site.exige and entetes.get("x-api-token") != site.jeton:
                        return self._rendre(403, json.dumps({"erreur": "jeton absent"}), "application/json")
                    n = int(dict(p.split("=") for p in requete.split("&")).get("page", "1"))
                    lot = [
                        {"nom": f"Produit {(n - 1) * PAR_PAGE + i + 1}", "prix": 10 + (n - 1) * PAR_PAGE + i}
                        for i in range(PAR_PAGE)
                        if n <= PAGES
                    ]
                    return self._rendre(200, json.dumps({"results": lot, "page": n}), "application/json")
                self._rendre(404, "<html>absent</html>")

            def _rendre(self, statut: int, texte: str, genre: str = "text/html; charset=utf-8") -> None:
                corps = texte.encode()
                self.send_response(statut)
                self.send_header("Content-Type", genre)
                self.send_header("Content-Length", str(len(corps)))
                self.end_headers()
                self.wfile.write(corps)

            def log_message(self, *args) -> None:
                pass

        ThreadingHTTPServer.request_queue_size = 64
        self._http = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.racine = f"http://127.0.0.1:{self._http.server_address[1]}"
        threading.Thread(target=self._http.serve_forever, daemon=True).start()

    def page(self) -> str:
        if self.dans_la_page:
            donnees = f'<script type="application/json" id="appData">{{"csrf": "{self.jeton}"}}</script>'
            lecture = "const d = JSON.parse(document.getElementById('appData').textContent);"
            valeur = "d.csrf"
        else:  # le jeton se calcule dans le script : aucune page servie ne le contient
            donnees, lecture = "", ""
            valeur = "'" + self.jeton[:-2] + "' + (40 + 2)"
        return (
            "<html><head><title>Produits</title></head><body><h1>Nos produits</h1><ul id='liste'></ul>"
            f"{donnees}<script>{lecture}"
            f"fetch('/api/produits?page=1', {{headers: {{'x-api-token': {valeur}}}}}).then(r => r.json()).then(j => {{"
            "document.getElementById('liste').innerHTML = j.results.map(p => '<li>' + p.nom + ' ' + p.prix + '</li>')"
            ".join('');});</script></body></html>"
        )

    def fermer(self) -> None:
        self._http.shutdown()
        self._http.server_close()


@pytest.fixture
def site():
    s = SiteFetch()
    yield s
    s.fermer()


def lignes(sortie):
    fichiers = sorted(sortie.glob("passe-*/produits.jsonl"))
    return [json.loads(ligne) for ligne in fichiers[-1].read_text(encoding="utf-8").splitlines() if ligne.strip()]


@pytest.mark.integration
def test_un_fetch_qui_envoie_un_jeton_se_lit_en_http_avec_l_origine_du_jeton(site, tmp_path, capsys):
    assert cli.main([DEMANDE, f"{site.racine}/produits", "--navigateur", "--sortie", str(tmp_path)]) == 0
    assert len(lignes(tmp_path)) == PAGES * PAR_PAGE
    recette = (tmp_path / "recette.yaml").read_text(encoding="utf-8")
    assert "x-api-token" in recette and "script: appData" in recette and "cle: csrf" in recette
    assert site.jeton not in recette  # le jeton est relevé à chaque passe, jamais écrit
    assert "moteur: http" in recette
    sortie = capsys.readouterr().out
    assert "en-tête « x-api-token » nécessaire" in sortie
    assert site.jeton not in sortie
    envoyes = [e for chemin, e in site.vues if chemin.startswith("/api/produits") and e.get("x-api-token")]
    assert envoyes and all(e["x-api-token"] == site.jeton for e in envoyes)


@pytest.mark.integration
def test_un_en_tete_dont_l_api_se_passe_n_est_pas_ecrit(tmp_path):
    s = SiteFetch(exige=False)
    try:
        assert cli.main([DEMANDE, f"{s.racine}/produits", "--navigateur", "--sortie", str(tmp_path)]) == 0
        assert len(lignes(tmp_path)) == PAGES * PAR_PAGE
        assert "x-api-token" not in (tmp_path / "recette.yaml").read_text(encoding="utf-8")
    finally:
        s.fermer()


@pytest.mark.integration
def test_un_jeton_introuvable_dans_la_page_n_est_jamais_rejoue_ni_ecrit(tmp_path):
    s = SiteFetch(dans_la_page=False)
    try:
        cli.main([DEMANDE, f"{s.racine}/produits", "--navigateur", "--sortie", str(tmp_path)])
        recette = tmp_path / "recette.yaml"
        texte = recette.read_text(encoding="utf-8") if recette.exists() else ""
        assert s.jeton not in texte and "x-api-token" not in texte
    finally:
        s.fermer()
