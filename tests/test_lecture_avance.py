"""Pages lues d'avance : quand l'adresse des pages suivantes se devine sans risque (suite numérotée `page=N`, lien
« page suivante » qui suit un modèle évident `/p/N`), la récolte les demande en parallèle, dans le rythme. Une page
devinée n'entre jamais dans la récolte tant qu'un vrai lien ne la désigne pas : une page vide ou absente n'ouvre rien.
Faux site local avec latence. Le parallélisme se prouve contre un **aller simple mesuré** (médiane de 3 lectures),
jamais contre la latence nominale du faux site.
"""

from __future__ import annotations

import json
import random
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest
from outils_duree import ECART_DE_MESURE, PART_DU_PARALLELE, aller_simple

from wisp import cli
from wisp.devinette import deviner_la_suite
from wisp.parcours import Options, Parcours
from wisp.rapide import MoteurRapide
from wisp.recettes import lire_texte

LATENCE_S = 0.12


class Site:
    """Pages `/p/N` (3 lignes chacune, lien « suivant » vers N+1 jusqu'à `pages`) et API `/api?page=N` (JSON)."""

    def __init__(self, pages: int, saut: int = 1) -> None:
        self.pages, self.saut = pages, saut
        self.vues: list[str] = []
        self.en_vol = self.max_en_vol = 0
        self._verrou = threading.Lock()
        site = self

        class H(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def do_GET(self) -> None:  # noqa: N802
                chemin, _, requete = self.path.partition("?")
                if chemin == "/robots.txt":
                    self._rendre(200, "text/plain", "User-agent: *\nAllow: /\n")
                    return
                with site._verrou:
                    site.vues.append(self.path)
                    site.en_vol += 1
                    site.max_en_vol = max(site.max_en_vol, site.en_vol)
                time.sleep(LATENCE_S)
                try:
                    if chemin.startswith("/p/"):
                        n = int(chemin.split("/")[2])
                        if n > site.pages:
                            self._rendre(404, "text/html", "<html>absent</html>")
                            return
                        lignes = "".join(f'<li class="a"><b>{n}-{i}</b></li>' for i in range(3))
                        suivant = f'<a class="suivant" href="/p/{n + site.saut}">suivant</a>' if n < site.pages else ""
                        self._rendre(200, "text/html", f"<html><body><ul>{lignes}</ul>{suivant}</body></html>")
                    elif chemin == "/api":
                        n = int(dict(p.split("=") for p in requete.split("&"))["page"])
                        elements = [{"id": f"{n}-{i}"} for i in range(3)] if n <= site.pages else []
                        corps = json.dumps({"page": n, "dernier": site.pages, "elements": elements})
                        self._rendre(200, "application/json", corps)
                    else:
                        self._rendre(404, "text/html", "<html>absent</html>")
                finally:
                    with site._verrou:
                        site.en_vol -= 1

            def _rendre(self, statut: int, genre: str, texte: str) -> None:
                corps = texte.encode()
                self.send_response(statut)
                self.send_header("Content-Type", f"{genre}; charset=utf-8")
                self.send_header("Content-Length", str(len(corps)))
                self.end_headers()
                self.wfile.write(corps)

            def log_message(self, *args) -> None:
                pass

        ThreadingHTTPServer.request_queue_size = 64
        self._http = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.racine = f"http://127.0.0.1:{self._http.server_address[1]}"
        threading.Thread(target=self._http.serve_forever, daemon=True).start()

    def fermer(self) -> None:
        self._http.shutdown()
        self._http.server_close()

    def recette_html(self, concurrence: int) -> str:
        return f"""recette: 1
nom: avance
moteur: http
hotes: [127.0.0.1]
rythme: libre
concurrence: {concurrence}
depart: [{{url: '{self.racine}/p/1', type: liste}}]
pages:
  liste:
    url: '^/p/\\d+$'
    enregistrements:
      - collection: lignes
        cle: [ref]
        similaires: li.a
        champs:
          ref: {{css: b}}
    suivre:
      - liens: a.suivant
        vers: liste
"""

    def recette_api(self, concurrence: int, fin: str) -> str:
        return f"""recette: 1
nom: avance-api
moteur: http
hotes: [127.0.0.1]
rythme: libre
concurrence: {concurrence}
depart: [{{url: '{self.racine}/api?page=1', type: lot}}]
pages:
  lot:
    url: '^/api'
    reponse: json
    enregistrements:
      - collection: lignes
        cle: ref
        json: {{bloc: reponse, elements: "elements[*]"}}
        champs:
          ref: {{json: id}}
    suivre:
      - suite: {{parametre: page{fin}}}
        vers: lot
"""


@pytest.fixture
def site():
    ouverts: list[Site] = []

    def faire(pages: int, saut: int = 1) -> Site:
        ouverts.append(Site(pages, saut))
        return ouverts[-1]

    yield faire
    for s in ouverts:
        s.fermer()


def recolter(tmp_path: Path, texte: str) -> list[str]:
    tmp_path.mkdir(parents=True, exist_ok=True)
    recette = tmp_path / "recette.yaml"
    recette.write_text(texte, encoding="utf-8")
    assert cli.main(["recolte", "lancer", str(recette), "--sortie", str(tmp_path / "s")]) == 0
    fichier = next((tmp_path / "s").glob("passe-*/lignes.jsonl"))
    return sorted(json.loads(ligne)["ref"] for ligne in fichier.read_text(encoding="utf-8").splitlines())


def recolter_et_mesurer(tmp_path: Path, texte: str) -> tuple[list[str], float]:
    """La récolte d'une recette et sa durée (`monotonic`, attentes de `Retry-After` comprises)."""
    debut = time.monotonic()
    lignes = recolter(tmp_path, texte)
    return lignes, time.monotonic() - debut


def attendues(pages: int) -> list[str]:
    return sorted(f"{n}-{i}" for n in range(1, pages + 1) for i in range(3))


# ── Ce qui se devine ────────────────────────────────────────────────────────────────────────────────────────


def test_un_lien_suivant_qui_suit_un_modele_evident_se_devine():
    assert deviner_la_suite("http://s/p/2", "http://s/p/3", 3) == ["http://s/p/4", "http://s/p/5", "http://s/p/6"]
    assert deviner_la_suite("http://s/liste?page=4", "http://s/liste?page=5", 2) == [
        "http://s/liste?page=6",
        "http://s/liste?page=7",
    ]
    assert deviner_la_suite("http://s/page-9.html", "http://s/page-10.html", 2) == [
        "http://s/page-11.html",
        "http://s/page-12.html",
    ]


def test_ce_qui_ne_suit_pas_un_modele_evident_ne_se_devine_pas():
    assert deviner_la_suite("http://s/", "http://s/p/2", 3) == []  # pas de numéro à avancer
    assert deviner_la_suite("http://s/p/2", "http://s/p/5", 3) == []  # saut de 3 : pas le pas d'une page
    assert deviner_la_suite("http://s/a/2", "http://s/b/3", 3) == []  # autre chemin
    assert deviner_la_suite("http://s/p/2/x/7", "http://s/p/3/x/8", 3) == []  # deux numéros changent
    assert deviner_la_suite("http://s/p/2", "http://s/p/3", 0) == []


# ── La récolte ──────────────────────────────────────────────────────────────────────────────────────────────


def test_les_pages_suivantes_d_un_lien_se_lisent_en_parallele_sans_rien_changer_aux_donnees(site, tmp_path):
    """Le parallélisme se mesure sur le même faux site, au même instant, deux fois : les mêmes 12 pages avec
    `concurrence: 4`, puis avec `concurrence: 1` (recette construite dans le test). Le coût fixe d'une passe et
    l'extraction de chaque page sont payés pareil des deux côtés, donc le rapport est celui du parallélisme.
    Mesuré le 13/12 : 1,0-1,1 s à quatre de front contre 2,1-2,4 s en série (0,43-0,46), avec un aller simple de
    page (médiane de 3 lectures) de 0,14-0,27 s — `0,55 × 12 × aller simple` tombe sous le coût fixe d'une passe,
    donc l'aller simple contrôle la page de la série (à 2 près) et la borne des 55 % se mesure contre la série."""
    s = site(12)
    # La latence réelle du poste à cet instant : une page lue seule (médiane de 3 lectures), avant et après les
    # deux passes, pour que la charge du poste ne compte pas d'un seul côté.
    avant = aller_simple(s.racine + "/p/1")
    deja = len([v for v in s.vues if v.startswith("/p/")])  # la mesure de l'aller simple n'est pas la récolte
    lignes_quatre, quatre = recolter_et_mesurer(tmp_path / "quatre", s.recette_html(4))
    lignes_une, une = recolter_et_mesurer(tmp_path / "une", s.recette_html(1))
    aller = (avant + aller_simple(s.racine + "/p/1")) / 2
    assert lignes_quatre == lignes_une == attendues(12)
    # L'aller simple mesuré vaut bien la page que la série paie (à 2 près) : c'est la latence réelle du poste, pas
    # une latence nominale (mesuré le 13/12 : 0,80-1,45 fois, dont 0,80 sous charge).
    assert une / 12 / ECART_DE_MESURE <= aller <= une / 12 * ECART_DE_MESURE, (
        f"{une / 12:.3f} s la page contre {aller:.3f} s d'aller simple"
    )
    # Lue à quatre de front, la même récolte coûte moins de 55 % de la série : c'est le parallélisme.
    assert quatre < une * PART_DU_PARALLELE, f"{quatre:.2f} s contre {une:.2f} s en série"
    vues = [v for v in s.vues if v.startswith("/p/")]
    assert len(vues) - deja <= 2 * (12 + 4)  # la devinette ne dépasse pas la fenêtre au-delà de la dernière page


class MoteurQuiRelitEnSerie:
    """Le vrai moteur http du parcours, mais un verrou : une page lue à la fois, même quand la recette demande
    `concurrence: 4`. Il dit pourtant `lecture_parallele` : le parcours lui lance bien quatre lectures, il les relit
    en série — exactement le cas que la borne des 55 % doit voir rouge."""

    def __init__(self, moteur: MoteurRapide) -> None:
        self.moteur = moteur
        self.nom = moteur.nom
        self.accepte_post = moteur.accepte_post
        self.accepte_entetes = moteur.accepte_entetes
        self.accepte_conditionnel = moteur.accepte_conditionnel
        self.lecture_parallele = True
        self._verrou = threading.Lock()

    def lire(self, adresse: str, conditionnel=None):
        with self._verrou:  # une seule lecture à la fois : la seconde attend la première
            return self.moteur.lire(adresse, conditionnel)

    def ouvrir(self) -> None:
        self.moteur.ouvrir()

    def fermer(self) -> None:
        self.moteur.fermer()

    def relire(self):
        return self.moteur.relire()

    def description(self) -> dict[str, Any]:
        return self.moteur.description()

    def __getattr__(self, nom: str):
        return getattr(self.moteur, nom)


def test_la_borne_du_parallele_rougit_quand_le_moteur_relit_une_page_a_la_fois(site, tmp_path):
    """La preuve que la borne des 55 % mesure bien le parallélisme : même faux site, mêmes recettes, mais un moteur
    qui relit une page à la fois. Les deux passes redeviennent une série, et la borne est rouge."""
    s = site(12)
    moteur = MoteurQuiRelitEnSerie(MoteurRapide(("127.0.0.1",), ("127.0.0.1",)))
    try:
        lignes_quatre, quatre = _passe_avec(moteur, tmp_path / "quatre", s.recette_html(4))
        lignes_une, une = _passe_avec(moteur, tmp_path / "une", s.recette_html(1))
    finally:
        moteur.fermer()
    assert lignes_quatre == lignes_une == attendues(12)  # les deux passes ont bien lu leurs douze pages
    # La borne du test de parallélisme (`quatre < une × 0,55`) est rouge : une page à la fois, les quatre lectures
    # lancées ensemble attendent l'une après l'autre, et le temps redevient celui de la série.
    assert quatre >= une * PART_DU_PARALLELE, f"{quatre:.2f} s contre {une:.2f} s en série"


def _passe_avec(moteur: MoteurQuiRelitEnSerie, dossier: Path, texte: str) -> tuple[list[str], float]:
    """Une passe du parcours sur ce moteur, sa durée, et les lignes écrites (le travail de la passe)."""
    debut = time.monotonic()
    Parcours(
        lire_texte(texte), texte, "essai.yaml", moteur, dossier, Options(),
        ecran=lambda _m: None, dormir=lambda _s: None, alea=random.Random(3),
    ).lancer()  # fmt: skip
    duree = time.monotonic() - debut
    fichier = next(Path(dossier).glob("passe-*/lignes.jsonl"))
    lignes = sorted(json.loads(ligne)["ref"] for ligne in fichier.read_text(encoding="utf-8").splitlines())
    return lignes, duree


def test_une_page_devinee_qui_n_est_pas_un_vrai_lien_n_entre_jamais_dans_la_recolte(site, tmp_path):
    s = site(7, saut=1)
    # le site saute les numéros pairs : 1 → 3 → 5 → 7 ; la devinette « +1 » se trompe
    s.saut = 2
    lignes = recolter(tmp_path / "a", s.recette_html(4))
    assert lignes == sorted(f"{n}-{i}" for n in (1, 3, 5, 7) for i in range(3))


def test_sans_concurrence_rien_n_est_devine(site, tmp_path):
    s = site(6)
    lignes = recolter(tmp_path / "a", s.recette_html(1))
    assert lignes == attendues(6) and s.max_en_vol == 1
    assert len([v for v in s.vues if v.startswith("/p/")]) == 6


def test_une_suite_numerotee_avec_total_connu_ne_depasse_pas_la_derniere_page(site, tmp_path):
    s = site(9)
    lignes = recolter(tmp_path / "a", s.recette_api(4, ", dernier: dernier"))
    assert lignes == attendues(9)
    assert max(int(v.split("=")[1]) for v in s.vues if v.startswith("/api")) == 9  # jamais la page 10
    assert s.max_en_vol >= 2


def test_une_suite_numerotee_sans_total_s_arrete_au_premier_lot_vide(site, tmp_path):
    s = site(5)
    lignes = recolter(tmp_path / "a", s.recette_api(4, ""))
    assert lignes == attendues(5)
    assert s.max_en_vol >= 2
    assert max(int(v.split("=")[1]) for v in s.vues if v.startswith("/api")) <= 5 + 4
