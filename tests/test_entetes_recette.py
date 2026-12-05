"""En-têtes de recette : un type de page peut envoyer des en-têtes fixes (`referer`) et des en-têtes relevés sur la
page de départ à chaque passe (un jeton écrit dans un script, un attribut ou un cookie). Jamais un en-tête
d'identification d'un compte (Authorization, cookie de session) écrit dans une recette. `statuts_de_fin` : un statut
qui dit « plus de page » (le site refuse la page qui n'existe pas) ferme la suite sans alerte. Faux site qui exige le
jeton et le referer."""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from wisp import cli
from wisp.recettes import RecetteInvalide, lire_texte

BASE = """recette: 1
nom: x
moteur: http
hotes: [127.0.0.1]
depart: [{url: 'http://127.0.0.1:1/a', type: lot}]
pages:
  lot:
    url: '^/a'
    entetes:
%s
"""


def recette(entetes: str) -> str:
    return BASE % "\n".join("      " + ligne for ligne in entetes.strip().splitlines())


# ── Le format ───────────────────────────────────────────────────────────────────────────────────────────────


def test_des_entetes_fixes_et_releves_sont_lus():
    r = lire_texte(
        recette(
            "referer: https://exemple.test/liste\n"
            "x-secret-token: {script: appData, cle: x-secret-token}\n"
            "x-csrf: {selecteur: 'meta[name=csrf]', attribut: content}\n"
            "x-xsrf: {cookie: XSRF-TOKEN}\n"
            "x-motif: {motif: 'token=(\\w+)'}"
        )
    )
    entetes = r.pages["lot"].entetes
    assert entetes["referer"] == "https://exemple.test/liste"
    assert entetes["x-secret-token"].script == "appData" and entetes["x-secret-token"].cle == "x-secret-token"
    assert entetes["x-csrf"].selecteur == "meta[name=csrf]" and entetes["x-xsrf"].cookie == "XSRF-TOKEN"


@pytest.mark.parametrize(
    "ligne, mot",
    [
        ("authorization: Bearer abc", "identification"),
        ("Cookie: sid=1", "identification"),
        ("x-api-key: abc", "identification"),
        ("x-session-token: abc", "identification"),
        ('referer: "a\\nb"', "valeur"),
        ("'mauvais nom': x", "nom"),
        ("x-t: {cookie: sessionid}", "session"),
        ("x-t: {cookie: auth_token}", "session"),
        ("authorization: {script: s, cle: k}", "identification"),
        ("x-t: {script: s}", "source"),
        ("x-t: {script: s, cle: k, cookie: c}", "source"),
        ("x-t: {}", "source"),
        ("x-t: {motif: '(['}", "motif"),
    ],
)
def test_un_en_tete_d_identification_ou_mal_forme_est_refuse(ligne, mot):
    with pytest.raises(RecetteInvalide, match=mot):
        lire_texte(recette(ligne))


def test_statuts_de_fin_borne_aux_statuts_de_page_absente():
    texte = BASE.replace("    entetes:\n%s\n", "    statuts_de_fin: [403, 404]\n")
    assert lire_texte(texte).pages["lot"].statuts_de_fin == [403, 404]
    with pytest.raises(RecetteInvalide, match="statuts_de_fin"):
        lire_texte(BASE.replace("    entetes:\n%s\n", "    statuts_de_fin: [200]\n"))
    with pytest.raises(RecetteInvalide, match="statuts_de_fin"):
        lire_texte(BASE.replace("    entetes:\n%s\n", "    statuts_de_fin: [500, 401]\n"))


# ── La récolte ──────────────────────────────────────────────────────────────────────────────────────────────

LOTS = 6
JETON = "jeton-de-la-page-42"


class Site:
    """`/liste` : premier lot et jeton dans `<script id=appData>` ; `/api/lots?page=N` : lots 2 à 6, servis seulement
    avec `x-secret-token` et un `referer` de la liste ; la page 7 (qui n'existe pas) répond 403, comme le vrai site."""

    def __init__(self, jeton: str = JETON) -> None:
        self.vues: list[tuple[str, dict[str, str]]] = []
        self.jeton = jeton
        site = self

        class H(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def do_GET(self) -> None:  # noqa: N802
                chemin, _, requete = self.path.partition("?")
                if chemin == "/robots.txt":
                    return self._rendre(200, "User-agent: *\nAllow: /\n")
                entetes = {k.lower(): v for k, v in self.headers.items()}
                site.vues.append((self.path, entetes))
                if chemin == "/liste":
                    cookie = {"Set-Cookie": "XSRF-TOKEN=cookie-42; Path=/"}
                    page = (
                        f'<html><body><script id="appData" type="application/json">{{"x-secret-token": "{site.jeton}"}}'
                        f"</script>{self.lot(1)}</body></html>"
                    )
                    return self._rendre(200, page, cookie)
                if chemin == "/api/lots":
                    n = int(dict(p.split("=") for p in requete.split("&"))["page"])
                    bon = entetes.get("x-secret-token") == site.jeton and entetes.get("referer", "").endswith("/liste")
                    if n > LOTS or not bon:
                        return self._rendre(403, "<html>Forbidden</html>")
                    return self._rendre(200, self.lot(n))
                self._rendre(404, "<html>absent</html>")

            @staticmethod
            def lot(n: int) -> str:
                return "".join(f'<div class="t"><p class="x">texte {n}-{i}</p></div>' for i in range(2))

            def _rendre(self, statut: int, texte: str, entetes: dict[str, str] | None = None) -> None:
                corps = texte.encode()
                self.send_response(statut)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(corps)))
                for k, v in (entetes or {}).items():
                    self.send_header(k, v)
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

    def recette(self, entetes: str, concurrence: int = 1, fin: str = "statuts_de_fin: [403]") -> str:
        bloc = "\n".join("      " + ligne for ligne in entetes.strip().splitlines())
        return f"""recette: 1
nom: entetes
moteur: http
hotes: [127.0.0.1]
rythme: libre
concurrence: {concurrence}
depart:
  - {{url: '{self.racine}/liste', type: liste}}
  - {{url: '{self.racine}/api/lots?page=2', type: lot}}
pages:
  liste:
    url: '^/liste$'
    enregistrements:
      - collection: textes
        cle: ref
        similaires: div.t
        champs:
          ref: {{css: p.x}}
  lot:
    url: '^/api/lots'
    {fin}
    entetes:
{bloc}
    enregistrements:
      - collection: textes
        cle: ref
        similaires: div.t
        champs:
          ref: {{css: p.x}}
    suivre:
      - suite: {{parametre: page}}
        vers: lot
"""


@pytest.fixture
def site():
    ouverts: list[Site] = []

    def faire(**options) -> Site:
        ouverts.append(Site(**options))
        return ouverts[-1]

    yield faire
    for s in ouverts:
        s.fermer()


def recolter(tmp_path: Path, texte: str) -> tuple[int, list[str]]:
    tmp_path.mkdir(parents=True, exist_ok=True)
    fichier = tmp_path / "recette.yaml"
    fichier.write_text(texte, encoding="utf-8")
    code = cli.main(["recolte", "lancer", str(fichier), "--sortie", str(tmp_path / "s")])
    lignes: list[str] = []
    for f in (tmp_path / "s").glob("passe-*/textes.jsonl"):
        lignes = sorted(json.loads(ligne)["ref"] for ligne in f.read_text(encoding="utf-8").splitlines())
    return code, lignes


ATTENDUES = sorted(f"texte {n}-{i}" for n in range(1, LOTS + 1) for i in range(2))
ENTETES_BONS = "referer: {racine}/liste\nx-secret-token: {{script: appData, cle: x-secret-token}}"


def test_les_lots_se_lisent_avec_le_referer_et_le_jeton_releve_sur_la_page(site, tmp_path):
    s = site()
    code, lignes = recolter(tmp_path, s.recette(ENTETES_BONS.format(racine=s.racine)))
    assert code == 0 and lignes == ATTENDUES  # la page 7 refusée (403) ferme la suite, sans alerte
    envoyes = [e for chemin, e in s.vues if chemin.startswith("/api/lots")]
    assert envoyes and all(e["x-secret-token"] == JETON and e["referer"] == f"{s.racine}/liste" for e in envoyes)


def test_le_jeton_est_releve_a_chaque_passe_pas_garde_dans_la_recette(site, tmp_path):
    s = site(jeton="premier")
    code, lignes = recolter(tmp_path / "a", s.recette(ENTETES_BONS.format(racine=s.racine)))
    assert code == 0 and lignes == ATTENDUES
    s.jeton = "second"  # le site change son jeton : la passe suivante le relève de nouveau
    s.vues.clear()
    code, lignes = recolter(tmp_path / "b", s.recette(ENTETES_BONS.format(racine=s.racine)))
    assert code == 0 and lignes == ATTENDUES
    assert all(e["x-secret-token"] == "second" for chemin, e in s.vues if chemin.startswith("/api/lots"))


def test_le_jeton_peut_venir_d_un_cookie_de_la_page(site, tmp_path):
    s = site(jeton="cookie-42")
    entetes = f"referer: {s.racine}/liste\nx-secret-token: {{cookie: XSRF-TOKEN}}"
    code, lignes = recolter(tmp_path, s.recette(entetes))
    assert code == 0 and lignes == ATTENDUES


def test_les_lots_se_lisent_aussi_en_parallele_avec_les_memes_en_tetes(site, tmp_path):
    s = site()
    code, lignes = recolter(tmp_path, s.recette(ENTETES_BONS.format(racine=s.racine), concurrence=4))
    assert code == 0 and lignes == ATTENDUES
    assert all("x-secret-token" in e for chemin, e in s.vues if chemin.startswith("/api/lots"))


def test_sans_les_en_tetes_la_page_est_refusee_et_la_passe_s_arrete_sur_un_refus(site, tmp_path):
    s = site()
    code, lignes = recolter(tmp_path, s.recette("referer: https://autre.test/", fin="statuts_de_fin: [404]"))
    assert code != 0 and lignes[:2] == ["texte 1-0", "texte 1-1"]  # le 403 n'est plus une fin : alerte de la sentinelle


def test_un_jeton_introuvable_arrete_la_passe_avec_la_raison(site, tmp_path, capsys):
    s = site()
    entetes = f"referer: {s.racine}/liste\nx-secret-token: {{script: absent, cle: x}}"
    code, _ = recolter(tmp_path, s.recette(entetes))
    sortie = capsys.readouterr()
    assert code != 0 and "x-secret-token" in sortie.out + sortie.err
