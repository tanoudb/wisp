"""En-têtes de recette et POST (M3) : un type de page qui porte `post` et `entetes` envoie ses en-têtes avec chaque
POST — fixes (`accept-language: fr-FR`) et relevés sur la page de départ (`{script: appData, cle: jeton, page: liste}`),
avec le corps écrit ou sans corps (`post: {}`). Mesuré sur Viagogo le 18/12 : `lire(..., entetes=...)` n'envoyait aucun
en-tête pour un POST, et le POST de l'API en rendait la page HTML sans la langue. Faux site local (127.0.0.1) : l'API
`/api/recherche` en POST ne rend le JSON que si `x-langue: fr-FR` et le jeton relevé arrivent."""

from __future__ import annotations

import json
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from wisp import cli, pages_gardees

JETON_PAGE = "jeton-page-7"
LISTE = (
    '<html><body><script id="appData" type="application/json">{"jeton": "' + JETON_PAGE + '"}</script>'
    '<div class="t"><p class="x">liste-1</p></div></body></html>'
)

RECETTE = """recette: 1
nom: entetes-post
moteur: {moteur}
transport: {transport}
hotes: [127.0.0.1]
rythme: libre
depart:
  - {{url: '{racine}/liste', type: liste}}
  - {{url: '{racine}/api/recherche', type: api}}
pages:
  liste:
    url: '^/liste$'
    enregistrements:
      - collection: textes
        cle: ref
        similaires: div.t
        champs:
          ref: {{css: p.x}}
  api:
    url: '^/api/recherche$'
    reponse: json
    post: {post}
{entetes}    enregistrements:
      - collection: citations
        cle: id
        json: {{bloc: reponse, elements: "hits[*]"}}
        champs:
          id: {{json: "id", format: entier}}
          texte: {{json: "texte"}}
"""
ENTETES = "    entetes:\n      x-langue: fr-FR\n      x-jeton: {script: appData, cle: jeton, page: liste}\n"


class Site:
    """`/liste` : jeton dans `<script id=appData>` ; `/api/recherche` en POST : le JSON seulement si les deux en-têtes
    arrivent (`x-langue` fixe et `x-jeton` relevé), sinon un JSON à `hits` vide. Chaque POST reçu est gardé."""

    def __init__(self, *, langue: bool = False) -> None:
        self.posts: list[tuple[str, dict[str, str], bytes]] = []
        self.langue = langue  # True : répond selon `accept-language` (M3 en POST, Viagogo le 18/12)
        site = self

        class H(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def _rendre(self, statut: int, genre: str, corps: bytes) -> None:
                self.send_response(statut)
                self.send_header("Content-Type", genre)
                self.send_header("Content-Length", str(len(corps)))
                self.end_headers()
                self.wfile.write(corps)

            def do_GET(self) -> None:  # noqa: N802
                chemin = self.path.split("?")[0]
                if chemin == "/robots.txt":
                    return self._rendre(200, "text/plain", b"User-agent: *\nAllow: /\n")
                if chemin == "/liste":
                    return self._rendre(200, "text/html; charset=utf-8", LISTE.encode())
                return self._rendre(404, "text/html; charset=utf-8", b"<html>absent</html>")

            def do_POST(self) -> None:  # noqa: N802
                longueur = int(self.headers.get("Content-Length") or 0)
                corps = self.rfile.read(longueur)
                entetes = {k.lower(): v for k, v in self.headers.items()}
                site.posts.append((self.path, entetes, corps))
                if site.langue:
                    texte = "23/02/2027" if entetes.get("accept-language") == "fr-FR" else "02/23/2027"
                    donnees = {"hits": [{"id": 1, "texte": texte}]}
                else:
                    bon = entetes.get("x-langue") == "fr-FR" and entetes.get("x-jeton") == JETON_PAGE
                    donnees = {"hits": [{"id": 1, "texte": "titre 1"}]} if bon else {"hits": []}
                return self._rendre(200, "application/json", json.dumps(donnees).encode())

            def log_message(self, *args: object) -> None:
                pass

        ThreadingHTTPServer.request_queue_size = 16
        self._http = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.racine = f"http://127.0.0.1:{self._http.server_address[1]}"
        threading.Thread(target=self._http.serve_forever, daemon=True).start()

    def fermer(self) -> None:
        self._http.shutdown()
        self._http.server_close()


@pytest.fixture
def site():
    ouverts: list[Site] = []

    def faire(**options: bool) -> Site:
        ouverts.append(Site(**options))
        return ouverts[-1]

    yield faire
    for s in ouverts:
        s.fermer()


def recolter(tmp_path: Path, site: Site, *, moteur: str, transport: str, post: str, entetes: str) -> list[dict]:
    tmp_path.mkdir(parents=True, exist_ok=True)
    fichier = tmp_path / "recette.yaml"
    fichier.write_text(
        RECETTE.format(moteur=moteur, transport=transport, racine=site.racine, post=post, entetes=entetes),
        encoding="utf-8",
    )
    code = cli.main(["recolte", "lancer", str(fichier), "--sortie", str(tmp_path / "s")])
    assert code == 0
    lignes: list[dict] = []
    for f in (tmp_path / "s").glob("passe-*/citations.jsonl"):
        lignes = [json.loads(ligne) for ligne in f.read_text(encoding="utf-8").splitlines()]
    return lignes


@pytest.mark.parametrize(("moteur", "transport"), [("http", "empreinte"), ("http", "nu"), ("auto", "empreinte")])
def test_les_entetes_de_recette_partent_avec_le_post_sans_corps(site, tmp_path, moteur, transport):
    s = site()
    lignes = recolter(tmp_path, s, moteur=moteur, transport=transport, post="{}", entetes=ENTETES)
    assert len(s.posts) == 1 and s.posts[0][0] == "/api/recherche"
    _, entetes, corps = s.posts[0]
    assert entetes.get("x-langue") == "fr-FR"  # fixe, écrit dans la recette
    assert entetes.get("x-jeton") == JETON_PAGE  # relevé sur la page de départ de chaque passe
    assert corps == b""  # POST sans corps : `post: {}`
    assert [(c["id"], c["texte"]) for c in lignes] == [(1, "titre 1")]


def test_les_entetes_de_recette_partent_aussi_avec_un_corps_json(site, tmp_path):
    s = site()
    lignes = recolter(tmp_path, s, moteur="http", transport="empreinte", post='{corps: {query: "t"}}', entetes=ENTETES)
    assert len(s.posts) == 1
    _, entetes, corps = s.posts[0]
    assert entetes.get("x-langue") == "fr-FR" and entetes.get("x-jeton") == JETON_PAGE
    assert json.loads(corps) == {"query": "t"}  # le corps écrit reste tel quel
    assert [(c["id"], c["texte"]) for c in lignes] == [(1, "titre 1")]


def test_sans_entetes_de_recette_le_post_n_en_porte_aucun(site, tmp_path):
    s = site()
    lignes = recolter(tmp_path, s, moteur="http", transport="empreinte", post="{}", entetes="")
    assert len(s.posts) == 1
    _, entetes, _ = s.posts[0]
    assert "x-langue" not in entetes and "x-jeton" not in entetes
    assert lignes == []  # le faux site ne rend le JSON qu'avec les en-têtes : aucune ligne, aucun en-tête ajouté


# ── Pages gardées : le rejeu d'un POST rend la page de ses entêtes ────────────────────────────────────────────────────

ENTETES_LANGUE = "    entetes:\n      accept-language: fr-FR\n"


def garder(tmp_path: Path, site: Site, pages: Path, *, avec_fr: bool) -> None:
    """Une passe gardée (`--garder-pages`) dans `pages` : avec `accept-language: fr-FR`, ou sans en-tête de recette."""
    pages_gardees.activer_garde(pages)
    try:
        lignes = recolter(
            tmp_path / ("avec-fr" if avec_fr else "sans-fr"), site, moteur="http", transport="empreinte",
            post="{}", entetes=ENTETES_LANGUE if avec_fr else "",
        )  # fmt: skip
    finally:
        pages_gardees.desactiver()
    assert [(c["id"], c["texte"]) for c in lignes] == [(1, "23/02/2027" if avec_fr else "02/23/2027")]


def rejouer(tmp_path: Path, racine: str, pages: Path, *, avec_fr: bool) -> list[tuple[int, str]]:
    """Le rejeu hors ligne (`--rejouer-pages`, réseau coupé) de la même recette : la page de SES entêtes."""
    dossier = tmp_path / ("rejeu-avec-fr" if avec_fr else "rejeu-sans-fr")
    fichier = dossier / "recette.yaml"
    dossier.mkdir(parents=True, exist_ok=True)
    fichier.write_text(
        RECETTE.format(
            moteur="http", transport="empreinte", racine=racine, post="{}", entetes=ENTETES_LANGUE if avec_fr else ""
        ),
        encoding="utf-8",
    )
    connecter = socket.socket.connect

    def interdit(self, adresse, *reste):
        raise AssertionError(f"requête réseau pendant un rejeu hors ligne : {adresse}")

    socket.socket.connect = interdit
    pages_gardees.activer_rejeu(pages)
    try:
        code = cli.main(["recolte", "lancer", str(fichier), "--sortie", str(dossier / "s")])
    finally:
        pages_gardees.desactiver()
        socket.socket.connect = connecter
    assert code == 0
    lues: list[dict] = []
    for f in (dossier / "s").glob("passe-*/citations.jsonl"):
        lues = [json.loads(ligne) for ligne in f.read_text(encoding="utf-8").splitlines() if ligne.strip()]
    return [(c["id"], c["texte"]) for c in lues]


def test_le_rejeu_d_un_post_rend_la_page_de_ses_entetes(tmp_path, site):
    """Deux lectures du même POST avec des `entetes` différents (`accept-language: fr-FR` → 23/02/2027, défaut →
    02/23/2027, mesuré sur Viagogo le 18/12) se gardent chacune dans le même dossier ; le rejeu hors ligne (réseau
    coupé) rend celle de sa demande, jamais la première gardée, dans les deux ordres de garde."""
    s = site(langue=True)
    pages = tmp_path / "pages"
    garder(tmp_path, s, pages, avec_fr=True)
    garder(tmp_path, s, pages, avec_fr=False)
    s.fermer()  # le site est arrêté : le rejeu ne l'atteint pas
    assert rejouer(tmp_path, s.racine, pages, avec_fr=False) == [(1, "02/23/2027")]
    assert rejouer(tmp_path, s.racine, pages, avec_fr=True) == [(1, "23/02/2027")]
    pages_if = tmp_path / "pages-inverse"
    s2 = site(langue=True)
    garder(tmp_path / "inverse", s2, pages_if, avec_fr=False)
    garder(tmp_path / "inverse", s2, pages_if, avec_fr=True)
    s2.fermer()
    assert rejouer(tmp_path / "inverse", s2.racine, pages_if, avec_fr=True) == [(1, "23/02/2027")]
    assert rejouer(tmp_path / "inverse", s2.racine, pages_if, avec_fr=False) == [(1, "02/23/2027")]
