"""Le plan M3 (API en POST) et les en-têtes que le script de la page ajoute à son appel : le plan les porte
(`Etape.entetes`), l'essai les rejoue (`post_entetes`) quand le POST seul ne rend pas le JSON, la fabrique
retrouve la source de chaque valeur dans la page de départ et les écrit dans la recette (`entetes` : fixe
`accept-language`, relevé `x-jeton: {script: appData, cle: jeton, adresse: …}`), et la récolte les envoie avec
chaque POST. Faux site local (127.0.0.1) : l'API `/api/recherche` ne rend le JSON que si `accept-language:
fr-FR` et le jeton relevé arrivent ; sans eux, une page HTML. Aucun réseau hors de la boucle locale."""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import httpx
import pytest

from wisp import cli
from wisp.api_json import decrire
from wisp.demande import comprendre
from wisp.entetes import EntetesVus
from wisp.fabrique import Infabricable, fabriquer
from wisp.parcours import Reponse
from wisp.plan import Acces, Etape, Methode, dresser_plan, essayer, sous_garde
from wisp.profil import Profil, ProfilApi, ProfilJson, ProfilPage, ProfilRobots, SignesJs
from wisp.recettes import ReleveEntete

JETON_PAGE = "jeton-post-7"
PAGE = (
    '<html><body><script id="appData" type="application/json">{"jeton": "' + JETON_PAGE + '"}</script>'
    "<script>fetch('/api/recherche', {method: 'POST', headers: {'x-jeton': appData.jeton}, body: '{}'})"
    "</script><p>Bienvenue sur le faux site des avis, une page de départ lisible.</p></body></html>"
)
PAGE_SANS_JETON = (
    '<html><body><script id="appData" type="application/json">{"autre": "valeur"}</script>'
    "<p>Bienvenue sur le faux site des avis, une page de départ lisible.</p></body></html>"
)
CORPS = json.dumps({"query": "avis", "limit": 12})
HITS = [{"id": i, "titre": f"titre {i}", "prix": i * 10} for i in range(1, 13)]
CHAMPS = "titre et prix de chaque résultat"

ROBOTS = ProfilRobots("lu", 200, True)


class Site:
    """`/` : page de départ, jeton dans `<script id="appData">` (`jeton_page` None : aucun jeton dans la page) ;
    `/api/recherche` en POST : le JSON seulement avec `accept-language: fr-FR` ET `x-jeton` (celui que le site
    attend), sinon une page HTML (pas de JSON). Chaque POST reçu est gardé (adresse, en-têtes, corps)."""

    def __init__(self, *, jeton_page: str | None = JETON_PAGE, jeton_attendu: str = JETON_PAGE) -> None:
        self.posts: list[tuple[str, dict[str, str], bytes]] = []
        self.jeton_page, self.jeton_attendu = jeton_page, jeton_attendu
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
                if chemin == "/":
                    page = PAGE if site.jeton_page is not None else PAGE_SANS_JETON
                    return self._rendre(200, "text/html; charset=utf-8", page.encode())
                return self._rendre(404, "text/html; charset=utf-8", b"<html>absent</html>")

            def do_POST(self) -> None:  # noqa: N802
                longueur = int(self.headers.get("Content-Length") or 0)
                corps = self.rfile.read(longueur)
                entetes = {k.lower(): v for k, v in self.headers.items()}
                site.posts.append((self.path, entetes, corps))
                bon = entetes.get("accept-language") == "fr-FR" and entetes.get("x-jeton") == site.jeton_attendu
                if bon:
                    return self._rendre(200, "application/json", json.dumps({"hits": HITS}).encode())
                # sans les en-têtes : une page HTML (pas de JSON), comme Viagogo le 18/12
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


def _reponse(r: httpx.Response, adresse: str) -> Reponse:
    return Reponse(
        r.status_code, adresse, r.text, 1.0, None,
        {"content-type": r.headers.get("content-type", "")},
    )  # fmt: skip


def acces_de(*, avec_post_entetes: bool = True) -> Acces:
    """L'accès de l'essai et de la fabrique vers le faux site : `http`, `post` (sans en-tête), et
    `post_entetes` (avec les en-têtes de recette) si `avec_post_entetes`."""

    def http(url: str) -> Reponse:
        return _reponse(httpx.get(url, timeout=5), url)

    def post(url: str, corps: str) -> Reponse:
        return _reponse(httpx.post(url, content=corps, headers={"Content-Type": "application/json"}, timeout=5), url)

    def post_avec(url: str, corps: str, entetes: dict[str, str]) -> Reponse:
        return _reponse(
            httpx.post(url, content=corps, headers={**entetes, "Content-Type": "application/json"}, timeout=5), url
        )

    return Acces(http=http, post=post, post_entetes=post_avec if avec_post_entetes else None)


def _profil_post(s, *, entetes: dict[str, str] | None = None) -> Profil:
    adresse = f"{s.racine}/api/recherche"
    r = decrire(
        adresse,
        "POST",
        200,
        "application/json",
        json.dumps({"hits": HITS}),
        corps_requete=CORPS,
        entetes_requete=entetes,
    )
    return Profil(
        adresse=f"{s.racine}/",
        robots=ROBOTS,
        page=ProfilPage(200, f"{s.racine}/", 200, 5.0, (), "ok", ""),
        json=ProfilJson(),
        js=SignesJs(2000, 3, None, (), True),
        sitemap=None,
        recommandation="http",
        raison="contenu lisible en HTTP",
        api=ProfilApi(au_chargement=(r,)),
    )


def _etape_post(s, *, entetes: EntetesVus | None = None) -> Etape:
    return Etape(
        1, Methode.M3, "la page appelle une API en POST", adresse=f"{s.racine}/api/recherche",
        liste="hits[*]", corps=CORPS, entetes=entetes,
    )  # fmt: skip


# ── 1. Le plan M3 porte les en-têtes du script ───────────────────────────────────────────────────────────────────


def test_le_plan_m3_porte_les_entetes_du_script_et_les_masque(site):
    s = site()
    p = _profil_post(s, entetes={"accept-language": "fr-FR", "x-jeton": JETON_PAGE})
    (etape,) = [e for e in dresser_plan(p, ("titre", "prix")) if e.methode is Methode.M3]
    assert isinstance(etape.entetes, EntetesVus)
    assert etape.entetes.en_dict() == {"accept-language": "fr-FR", "x-jeton": JETON_PAGE}
    assert JETON_PAGE not in repr(etape)  # les valeurs sont masquées à l'affichage
    assert etape.corps == CORPS


def test_sans_entetes_releves_le_plan_m3_n_en_porte_aucun(site):
    s = site()
    (etape,) = [e for e in dresser_plan(_profil_post(s), ("titre", "prix")) if e.methode is Methode.M3]
    assert etape.entetes is None


# ── 2. L'essai rejoue le POST avec les en-têtes du script quand le POST seul ne rend pas le JSON ─────────────────


def test_l_essai_m3_sans_entetes_ne_lit_aucune_ligne(site):
    s = site()
    essai = essayer([_etape_post(s)], comprendre(CHAMPS).champs, acces_de())
    assert essai.retenue != "M3"
    assert all(r.statut != "retenue" for r in essai.resultats)
    assert len(s.posts) == 1 and "x-jeton" not in s.posts[0][1]


def test_l_essai_m3_avec_les_entetes_du_script_est_retenu(site):
    s = site()
    entetes = EntetesVus({"accept-language": "fr-FR", "x-jeton": JETON_PAGE})
    essai = essayer([_etape_post(s, entetes=entetes)], comprendre(CHAMPS).champs, acces_de())
    (resultat,) = essai.resultats
    assert essai.retenue == "M3" and resultat.statut == "retenue"
    assert resultat.enregistrements == len(HITS) and resultat.completude == 1.0
    assert [p[1].get("x-jeton") for p in s.posts] == [None, JETON_PAGE]
    assert [p[1].get("accept-language") for p in s.posts] == [None, "fr-FR"]


def test_l_essai_m3_sans_acces_post_entetes_ne_rejoue_pas_les_entetes(site):
    s = site()
    entetes = EntetesVus({"x-jeton": JETON_PAGE})
    essai = essayer([_etape_post(s, entetes=entetes)], comprendre(CHAMPS).champs, acces_de(avec_post_entetes=False))
    assert essai.retenue != "M3"
    assert len(s.posts) == 1  # un seul POST, sans en-tête : rien n'est inventé


# ── 3. La fabrique retrouve la source de chaque valeur et écrit `entetes` dans la recette ─────────────────────────


def _fabriquer(s: Site, *, entetes_value: dict[str, str] | None = None):
    demande = comprendre(CHAMPS)
    entetes = EntetesVus(entetes_value or {"accept-language": "fr-FR", "x-jeton": JETON_PAGE})
    acces = acces_de()
    return fabriquer(
        _etape_post(s, entetes=entetes), demande.champs, adresse=f"{s.racine}/", nom="avis",
        collection=demande.collection, autorisation="test", lire=acces.http, post=acces.post,
        post_entetes=acces.post_entetes,
    )  # fmt: skip


def test_la_fabrique_m3_ecrit_les_entetes_fixe_et_releve_par_leur_source(site):
    s = site()
    fab = _fabriquer(s)
    page = fab.recette.pages["api"]
    assert page.post is not None and page.post.corps is not None
    assert page.entetes["accept-language"] == "fr-FR"  # valeur fixe : écrite telle quelle
    releve = page.entetes["x-jeton"]
    assert isinstance(releve, ReleveEntete)
    assert (releve.script, releve.cle) == ("appData", "jeton")
    assert releve.adresse == f"{s.racine}/"  # la page de départ, où le jeton se relève à chaque passe
    assert JETON_PAGE not in fab.texte  # un jeton relevé n'est jamais écrit dans la recette
    assert "x-jeton" in fab.texte and "appData" in fab.texte
    assert any("x-jeton" in a for a in fab.avertissements)
    # le POST seul (sans en-tête) est déjà refusé : la preuve n'essaie pas une seconde fois nu
    assert [p[1].get("x-jeton") for p in s.posts[:2]] == [None, JETON_PAGE]


def test_la_fabrique_m3_retire_un_en_tete_dont_l_api_se_passe(site):
    s = site()
    fab = _fabriquer(s, entetes_value={"accept-language": "fr-FR", "x-jeton": JETON_PAGE, "x-inutile": "abc"})
    entetes = fab.recette.pages["api"].entetes
    assert set(entetes) == {"accept-language", "x-jeton"}  # `x-inutile` n'est pas nécessaire
    assert "x-inutile" not in fab.texte


def test_la_fabrique_m3_sans_source_dans_la_page_ne_devine_pas_le_jeton(site):
    """Le site accepte le jeton, mais la page de départ ne le porte plus : la fabrique refuse, la raison est dite."""
    s = site(jeton_page=None, jeton_attendu=JETON_PAGE)
    with pytest.raises(Infabricable) as erreur:
        _fabriquer(s)
    assert "ne répond plus en JSON" in str(erreur.value)
    assert "x-jeton" in str(erreur.value) and "ne se retrouve pas dans la page" in str(erreur.value)


def test_la_fabrique_m3_sans_acces_post_entetes_refuse(site):
    s = site()
    demande = comprendre(CHAMPS)
    entetes = EntetesVus({"x-jeton": JETON_PAGE})
    acces = acces_de(avec_post_entetes=False)
    with pytest.raises(Infabricable) as erreur:
        fabriquer(
            _etape_post(s, entetes=entetes), demande.champs, adresse=f"{s.racine}/", nom="avis",
            collection=demande.collection, autorisation="test", lire=acces.http, post=acces.post,
        )  # fmt: skip
    assert "ne répond plus en JSON" in str(erreur.value)
    assert len(s.posts) == 1  # le POST seul, sans en-tête : aucun en-tête inventé


# ── 4. La recette écrite se récolte : la récolte relève le jeton et l'envoie avec chaque POST ─────────────────────


def test_la_recette_m3_ecrite_se_recolte_avec_les_entetes_releves(site, tmp_path: Path):
    s = site()
    fab = _fabriquer(s)
    fichier = tmp_path / "recette.yaml"
    fichier.write_text(fab.texte, encoding="utf-8")
    avant = len(s.posts)
    code = cli.main(["recolte", "lancer", str(fichier), "--sortie", str(tmp_path / "s"), "--sans-memoire"])
    assert code == 0, fab.avertissements
    posts = s.posts[avant:]
    assert len(posts) == 1 and posts[0][0] == "/api/recherche"
    _, entetes, corps = posts[0]
    assert entetes.get("accept-language") == "fr-FR"
    assert entetes.get("x-jeton") == JETON_PAGE  # relevé sur la page de départ de chaque passe
    assert json.loads(corps) == json.loads(CORPS)
    lignes = [
        json.loads(ligne)
        for ligne in next((tmp_path / "s").glob("passe-*/resultats.jsonl")).read_text(encoding="utf-8").splitlines()
    ]
    assert sorted(ligne["titre"] for ligne in lignes) == sorted(h["titre"] for h in HITS)
    par_prix = sorted(lignes, key=lambda e: e["prix"])
    assert all(ligne["prix"] == h["prix"] for ligne, h in zip(par_prix, HITS, strict=True))


# ── 5. La garde robots.txt s'applique aussi au POST avec en-têtes (`sous_garde`) ──────────────────────────────────


def test_sous_garde_garde_le_post_avec_entetes():
    acces = acces_de()
    garde = sous_garde(acces, lambda url: False)
    assert garde.post_entetes is not None
    with pytest.raises(PermissionError):
        garde.post_entetes("http://127.0.0.1:1/api/recherche", "{}", {"x-jeton": "j"})
    libre = sous_garde(acces, lambda url: True)
    assert libre.post_entetes is not None and libre.post_entetes is not acces.post_entetes  # enveloppé par la garde
