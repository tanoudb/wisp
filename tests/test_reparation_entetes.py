"""Étape 6 : la réparation d'une recette M3 (API en POST) qui porte `entetes` rejoue le POST avec ces en-têtes.
Le POST seul ne rend que la page HTML ; les en-têtes de recette (`accept-language` fixe, `x-jeton` relevé sur la page
de départ) sont relus à chaque réparation, le jeton n'est jamais écrit dans la recette ni dans un message, et un jeton
introuvable dans la page arrête la réparation en le disant. Faux site local (127.0.0.1), aucun réseau hors machine."""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import httpx
import pytest
import yaml

from wisp import boucle
from wisp import reparation as rep
from wisp.boucle import Options, Services
from wisp.demande import comprendre
from wisp.parcours import Reponse
from wisp.plan import Acces
from wisp.qualite import SpecChamp
from wisp.recettes import extraire, lire_texte

JETON = "jeton-reparation-m3-7"
PAGE = (
    '<html><body><script id="appData" type="application/json">{"jeton": "' + JETON + '"}</script>'
    "<p>Bienvenue sur le faux site des avis, une page de départ lisible.</p></body></html>"
)
PAGE_SANS_JETON = (
    '<html><body><script id="appData" type="application/json">{"autre": "valeur"}</script>'
    "<p>Bienvenue sur le faux site des avis, une page de départ lisible.</p></body></html>"
)
# Le jeton est dans la page, mais pas sous le script `appData` que la recette désigne : la source ne le retrouve pas.
PAGE_AUTRE_SCRIPT = (
    '<html><body><script id="donnees" type="application/json">{"jeton": "' + JETON + '"}</script>'
    "<p>Bienvenue sur le faux site des avis, une page de départ lisible.</p></body></html>"
)
HITS = [{"titre": f"Maison {i}", "prix": 100000 + 2500 * i} for i in range(1, 9)]
CHAMPS = [SpecChamp("titre"), SpecChamp("prix", "nombre")]


class Site:
    """`/` : page de départ avec le jeton dans `<script id="appData">` (`jeton_page` None : plus de jeton dans la
    page) ; `/api/recherche` en POST : le JSON `donnees` (`hits` puis `resultats`…) seulement avec `accept-language:
    fr-FR` ET `x-jeton` (celui que le site attend), sinon la page HTML (pas de JSON). Chaque POST et chaque GET
    reçus sont gardés."""

    def __init__(self, *, jeton_page: str | None = JETON, jeton_attendu: str = JETON) -> None:
        self.posts: list[tuple[str, dict[str, str], bytes]] = []
        self.gets: list[str] = []
        self.donnees: dict[str, Any] = {"hits": [dict(h) for h in HITS]}
        self.jeton_page, self.jeton_attendu = jeton_page, jeton_attendu
        self.page: str | None = None  # une page de départ choisie par le test (sinon celle du jeton)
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
                site.gets.append(chemin)
                if chemin == "/robots.txt":
                    return self._rendre(200, "text/plain", b"User-agent: *\nAllow: /\n")
                if chemin == "/":
                    page = site.page or (PAGE if site.jeton_page is not None else PAGE_SANS_JETON)
                    return self._rendre(200, "text/html; charset=utf-8", page.encode())
                return self._rendre(404, "text/html; charset=utf-8", b"<html>absent</html>")

            def do_POST(self) -> None:  # noqa: N802
                longueur = int(self.headers.get("Content-Length") or 0)
                corps = self.rfile.read(longueur)
                entetes = {k.lower(): v for k, v in self.headers.items()}
                site.posts.append((self.path, entetes, corps))
                bon = entetes.get("accept-language") == "fr-FR" and entetes.get("x-jeton") == site.jeton_attendu
                if bon:
                    return self._rendre(200, "application/json", json.dumps(site.donnees).encode())
                return self._rendre(200, "text/html; charset=utf-8", PAGE.encode())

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

    def faire(**options: object) -> Site:
        ouverts.append(Site(**options))  # type: ignore[arg-type]
        return ouverts[-1]

    yield faire
    for s in ouverts:
        s.fermer()


def recette_de(s: Site) -> str:
    return f"""recette: 1
nom: avis
autorisation: banc local
moteur: http
hotes: [127.0.0.1]
depart:
  - {{url: '{s.racine}/api/recherche', type: api}}
pages:
  api:
    url: '^/api/recherche$'
    reponse: json
    post: {{}}
    entetes:
      accept-language: fr-FR
      x-jeton: {{adresse: '{s.racine}/', script: appData, cle: jeton}}
    enregistrements:
      - collection: annonces
        cle: [titre]
        json: {{bloc: reponse, elements: 'hits[*]'}}
        champs:
          titre: {{json: titre}}
          prix: {{json: prix, format: nombre}}
"""


def _reponse(r: httpx.Response, adresse: str) -> Reponse:
    return Reponse(
        r.status_code, adresse, r.text, 1.0, None,
        {"content-type": r.headers.get("content-type", "")},
    )  # fmt: skip


def acces_de(s: Site) -> Acces:
    def http(url: str) -> Reponse:
        return _reponse(httpx.get(url, timeout=5), url)

    def post(url: str, corps: str) -> Reponse:
        return _reponse(httpx.post(url, content=corps, headers={"Content-Type": "application/json"}, timeout=5), url)

    def post_entetes(url: str, corps: str, entetes: dict[str, str]) -> Reponse:
        return _reponse(
            httpx.post(url, content=corps, headers={**entetes, "Content-Type": "application/json"}, timeout=5), url
        )

    return Acces(http=http, post=post, post_entetes=post_entetes)


def signatures_de(s: Site, texte: str) -> rep.Signatures:
    corps = json.dumps(s.donnees)
    recette = lire_texte(texte, "essai")
    lignes = [e.donnees for e in extraire(recette, corps, f"{s.racine}/api/recherche", "api").enregistrements]
    return rep.memoriser(texte, [("api", f"{s.racine}/api/recherche", corps)], lignes, methode="M3")


def lignes_de(texte: str, s: Site) -> list[dict[str, Any]]:
    recette = lire_texte(texte, "réparée")
    return [
        e.donnees for e in extraire(recette, json.dumps(s.donnees), f"{s.racine}/api/recherche", "api").enregistrements
    ]


# ── 1. La réparation relève les en-têtes et rejoue le POST avec eux ────────────────────────────────────────


def test_la_reparation_m3_rejoue_le_post_avec_les_entetes_releves(site):
    s = site()
    texte = recette_de(s)
    signatures = signatures_de(s, texte)
    # La clé JSON change (« titre » → « intitule ») : la recette ne lit plus rien.
    s.donnees = {"hits": [{"intitule": h["titre"], "prix": h["prix"]} for h in HITS]}
    acces = acces_de(s)
    r = rep.reparer(
        texte, signatures, CHAMPS, lire=acces.http, post=acces.post, post_entetes=acces.post_entetes, raison="essai"
    )
    assert [c.champ for c in r.changements] == ["titre"]
    assert "intitule" in r.changements[0].apres
    assert "intitule" in r.texte and JETON not in r.texte
    # Le POST seul d'abord (sans en-tête), puis le POST avec les deux en-têtes relevés.
    assert [p[1].get("x-jeton") for p in s.posts] == [None, JETON]
    assert s.posts[1][1].get("accept-language") == "fr-FR"
    assert s.posts[0][2] == b"" and s.posts[1][2] == b""  # `post: {}` : POST sans corps
    assert s.gets == ["/"]  # la page de départ, lue une fois pour le jeton
    assert JETON not in "\n".join(r.lignes())
    lignes = lignes_de(r.texte, s)
    assert len(lignes) == len(HITS)
    assert [ligne["titre"] for ligne in lignes] == [h["intitule"] for h in s.donnees["hits"]]
    assert [ligne["prix"] for ligne in lignes] == [h["prix"] for h in HITS]


def test_la_reparation_m3_deplace_le_bloc_de_la_liste_json(site):
    s = site()
    texte = recette_de(s)
    signatures = signatures_de(s, texte)
    # La liste d'objets quitte `hits` pour `resultats` : rien n'est lu, la liste est retrouvée par la forme.
    s.donnees = {"resultats": [dict(h) for h in HITS]}
    acces = acces_de(s)
    r = rep.reparer(
        texte, signatures, CHAMPS, lire=acces.http, post=acces.post, post_entetes=acces.post_entetes, raison="essai"
    )
    assert any("liste JSON" in ligne and "resultats[*]" in ligne for ligne in r.autres)
    regle = yaml.safe_load(r.texte)["pages"]["api"]["enregistrements"][0]
    assert regle["json"]["elements"] == "resultats[*]"
    assert [p[1].get("x-jeton") for p in s.posts] == [None, JETON]
    lignes = lignes_de(r.texte, s)
    assert [ligne["titre"] for ligne in lignes] == [h["titre"] for h in HITS]
    assert len(lignes) == len(HITS)


# ── 2. Un jeton introuvable dans la page arrête la réparation, la raison est dite, jamais la valeur ─────────


def test_la_reparation_m3_sans_jeton_dans_la_page_s_arrete_et_le_dit(site):
    s = site()
    texte = recette_de(s)
    signatures = signatures_de(s, texte)
    s.donnees = {"hits": [{"intitule": h["titre"], "prix": h["prix"]} for h in HITS]}
    s.jeton_page = None  # la page ne porte plus le jeton
    acces = acces_de(s)
    with pytest.raises(rep.Irreparable) as erreur:
        rep.reparer(
            texte, signatures, CHAMPS, lire=acces.http, post=acces.post, post_entetes=acces.post_entetes, raison="essai"
        )
    message = str(erreur.value)
    assert "x-jeton" in message and "introuvable sur la page de départ" in message
    assert "la page a changé" in message
    assert JETON not in message  # la valeur du jeton n'est jamais dans un message
    assert [p[1].get("x-jeton") for p in s.posts] == [None]  # un seul POST : sans en-tête, rien n'est inventé


def test_la_reparation_m3_jeton_ailleurs_dans_la_page_ne_le_dit_jamais(site):
    """Le jeton est dans la page, mais pas à la source que la recette désigne : la raison est dite, jamais sa valeur."""
    s = site()
    texte = recette_de(s)
    signatures = signatures_de(s, texte)
    s.donnees = {"hits": [{"intitule": h["titre"], "prix": h["prix"]} for h in HITS]}
    s.page = PAGE_AUTRE_SCRIPT  # le jeton reste dans la page, sous `<script id="donnees">`
    assert JETON in s.page
    acces = acces_de(s)
    with pytest.raises(rep.Irreparable) as erreur:
        rep.reparer(
            texte, signatures, CHAMPS, lire=acces.http, post=acces.post, post_entetes=acces.post_entetes, raison="essai"
        )
    message = str(erreur.value)
    assert "x-jeton" in message and "introuvable sur la page de départ" in message
    assert "appData" in message  # la source dite, pas sa valeur
    assert JETON not in message  # jamais la valeur du jeton, même dans un message d'erreur
    assert [p[1].get("x-jeton") for p in s.posts] == [None]


def test_la_reparation_m3_sans_post_entetes_ne_rejoue_pas_les_entetes(site):
    s = site()
    texte = recette_de(s)
    signatures = signatures_de(s, texte)
    s.donnees = {"hits": [{"intitule": h["titre"], "prix": h["prix"]} for h in HITS]}
    acces = acces_de(s)
    with pytest.raises(rep.Irreparable) as erreur:
        rep.reparer(texte, signatures, CHAMPS, lire=acces.http, post=acces.post, post_entetes=None, raison="essai")
    message = str(erreur.value)
    assert "ne répond plus en JSON" in message and "post_entetes" in message
    assert JETON not in message
    assert [p[1].get("x-jeton") for p in s.posts] == [None]  # aucun en-tête inventé


def test_la_reparation_m3_sans_entetes_dans_la_recette_garde_le_post_seul(site):
    """Une recette M3 sans `entetes` : le POST seul part, rien n'est relevé, aucun GET de page de départ."""
    s = site()
    texte = recette_de(s).replace(
        "    entetes:\n"
        "      accept-language: fr-FR\n"
        f"      x-jeton: {{adresse: '{s.racine}/', script: appData, cle: jeton}}\n",
        "",
    )
    assert "entetes" not in texte
    signatures = signatures_de(s, texte)
    s.donnees = {"hits": [{"intitule": h["titre"], "prix": h["prix"]} for h in HITS]}
    acces = acces_de(s)
    with pytest.raises(rep.Irreparable, match="ne répond plus en JSON"):
        rep.reparer(texte, signatures, CHAMPS, lire=acces.http, post=acces.post, post_entetes=acces.post_entetes)
    assert len(s.posts) == 1 and s.posts[0][1].get("x-jeton") is None
    assert s.gets == []  # aucune page de départ lue : rien à relever


# ── 3. La boucle passe `post_entetes` à la réparation (`boucle._reparer`) ───────────────────────────────────


def test_la_boucle_passe_les_entetes_au_post_de_la_reparation(site, tmp_path: Path, monkeypatch):
    s = site()
    ancienne = recette_de(s)
    signatures = signatures_de(s, ancienne)
    tmp_path.mkdir(parents=True, exist_ok=True)
    (tmp_path / "recette.yaml").write_text(ancienne, encoding="utf-8")
    rep.ecrire(tmp_path, signatures)
    s.donnees = {"hits": [{"intitule": h["titre"], "prix": h["prix"]} for h in HITS]}
    acces = acces_de(s)
    demande = comprendre("titre et prix")
    adresse_api = f"{s.racine}/api/recherche"

    @contextmanager
    def ouvrir() -> Iterator[Services]:
        yield Services(http=acces.http, acces=acces)

    recolees: list[int] = []

    def recolter(recette: Path, sortie: Path, pages_max: int | None = None, **options: Any) -> int:
        texte = recette.read_text(encoding="utf-8")
        lignes = lignes_de(texte, s)
        passe = sortie / "passe-1"
        passe.mkdir(parents=True, exist_ok=True)
        (passe / f"{demande.collection}.jsonl").write_text(
            "\n".join(json.dumps(ligne) for ligne in lignes) + "\n", encoding="utf-8"
        )
        qualite = {
            "verdict": "ACCEPTÉ",
            "collections": {demande.collection: {"lignes": len(lignes), "completude": {"titre": 1.0, "prix": 1.0}}},
        }
        (passe / "resume.json").write_text(json.dumps({"qualite": qualite}), encoding="utf-8")
        recolees.append(len(lignes))
        return boucle.OK

    def fausse_fin(*args: Any, **options: Any) -> int:
        return int(args[2])

    monkeypatch.setattr(boucle, "_fin", fausse_fin)
    code = boucle._reprendre(
        demande,
        adresse_api,
        boucle.Cible("127.0.0.1", "banc local", "local"),
        "avis",
        Options(sortie=tmp_path),
        ouvrir,
        recolter,
        time.monotonic(),
        time.monotonic,
    )
    assert code == boucle.OK and recolees == [len(HITS)]
    assert [p[1].get("x-jeton") for p in s.posts] == [None, JETON]
    assert s.posts[1][1].get("accept-language") == "fr-FR"
    assert (tmp_path / "recette.v1.yaml").is_file()
    recette_ecrite = (tmp_path / "recette.yaml").read_text(encoding="utf-8")
    assert "intitule" in recette_ecrite and JETON not in recette_ecrite
    journal = json.loads((tmp_path / rep.FICHIER_JOURNAL).read_text(encoding="utf-8"))
    assert journal[0]["version"] == 2 and [c["champ"] for c in journal[0]["changements"]] == ["titre"]
