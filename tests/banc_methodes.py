"""Banc des méthodes d'acquisition (étape 2) : de petits sites factices locaux, un par cas, chacun avec la méthode que
le plan doit retenir. Aucun réseau extérieur : un serveur HTTP sur la boucle locale, un « navigateur » et un
« observateur » factices (ce que Chrome rendrait ou relèverait est écrit ici, pas lu sur un vrai site).

Les champs demandés sont toujours les mêmes : titre, prix, ville, lien. Un cas dit sa méthode attendue SANS que le plan
la connaisse : le plan ne reçoit que le profil et l'accès réseau.
"""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import urlsplit

import httpx

from wisp.api_json import Releve, decrire
from wisp.parcours import Reponse
from wisp.plan import Acces
from wisp.qualite import SpecChamp

CHAMPS = [
    SpecChamp("titre", "texte"),
    SpecChamp("prix", "nombre"),
    SpecChamp("ville", "texte"),
    SpecChamp("lien", "lien"),
]
VILLES = ("Lyon", "Nantes", "Lille", "Rennes", "Dijon")
DEFI = (
    '<html><head><title>Just a moment...</title></head><body><form id="challenge-form" '
    'action="/annonces?__cf_chl_f_tk=zz"></form></body></html>'
)
COQUILLE = (
    '<html><head><title>Catalogue</title></head><body><div id="root"></div>'
    + "".join(f'<script src="/static/p{i}.js"></script>' for i in range(8))
    + "</body></html>"
)


def fiche(i: int) -> dict[str, Any]:
    return {"titre": f"Maison {i}", "prix": 100_000 + 2_500 * i, "ville": VILLES[i % len(VILLES)]}


def _milliers(n: int) -> str:
    return f"{n:,}".replace(",", " ")


def carte(i: int, *, avec_champs: bool = True) -> str:
    f = fiche(i)
    if not avec_champs:
        return (
            f'<article class="annonce"><a class="lien" href="/fiche/{i}"><h2 class="titre">{f["titre"]}</h2></a>'
            f'<span class="ref">Réf. {i:04d}</span><p class="resume">Belle maison, voir la fiche.</p></article>'
        )
    return (
        f'<article class="annonce"><a class="lien" href="/fiche/{i}"><h2 class="titre">{f["titre"]}</h2></a>'
        f'<span class="prix">{_milliers(f["prix"])} €</span><span class="ville">{f["ville"]}</span></article>'
    )


def page_cartes(numeros: range, suivante: str | None = None, *, avec_champs: bool = True) -> str:
    lien = f'<a rel="next" href="{suivante}">Page suivante</a>' if suivante else ""
    corps = "".join(carte(i, avec_champs=avec_champs) for i in numeros)
    return f"<html><head><title>Annonces</title></head><body><h1>Annonces</h1><main>{corps}</main>{lien}</body></html>"


def page_fiche(i: int) -> str:
    f = fiche(i)
    return (
        f'<html><head><title>{f["titre"]}</title></head><body><h1 class="titre">{f["titre"]}</h1>'
        f'<p>Ville : <span class="ville">{f["ville"]}</span></p>'
        f'<p>Prix : <span class="prix">{_milliers(f["prix"])} €</span></p>'
        f'<a class="lien" href="/fiche/{i}">Lien permanent</a></body></html>'
    )


def element_json(i: int, racine: str, *, sans: tuple[str, ...] = ()) -> dict[str, Any]:
    f = {**fiche(i), "lien": f"{racine}/fiche/{i}"}
    return {k: v for k, v in f.items() if k not in sans}


Route = tuple[int, str, str]  # (statut, type de contenu, corps)


@dataclass
class Cas:
    """Un site du banc : ses routes, sa méthode attendue, ce que le « navigateur » rend et relève."""

    nom: str
    attendue: str
    routes: dict[tuple[str, str], Route | Callable[[str], Route]]
    robots: str = "User-agent: *\nAllow: /\n"
    depart: str = "/"
    rendu: dict[str, str] = field(default_factory=dict)  # chemin → page rendue par le navigateur
    rendu_identite: dict[str, str] = field(default_factory=dict)
    appels_json: list[dict[str, Any]] = field(default_factory=list)  # relevé : adresse (chemin), méthode, corps, hôte
    avec_navigateur: bool = True  # le profil a-t-il lu la page rendue ?
    # Une route qui lit l'adresse COMPLÈTE (paramètres compris) : `(méthode, adresse, corps) -> Route | None` ; `None` :
    # on retombe sur `routes`. Pour une API paginée par un paramètre d'adresse.
    route_requete: Callable[[str, str, str], Route | None] | None = None


class Serveur:
    def __init__(self, fabrique: Callable[[str], Cas]) -> None:
        self.requetes: list[tuple[str, str]] = []
        self.instants: list[float] = []  # l'arrivée de chaque requête (horloge monotone), dans l'ordre de `requetes`
        self.cas: Cas | None = None
        serveur = self

        class Gestionnaire(BaseHTTPRequestHandler):
            def _repondre(self, methode: str) -> None:
                chemin = self.path
                serveur.requetes.append((methode, chemin))
                serveur.instants.append(time.monotonic())
                assert serveur.cas is not None
                if chemin == "/robots.txt":
                    route: Any = (
                        200,
                        "text/plain",
                        serveur.cas.robots + f"Sitemap: http://127.0.0.1:{serveur.port}/sitemap.xml\n"
                        if "sitemap" in serveur.cas.nom
                        else serveur.cas.robots,
                    )
                else:
                    route = None
                    if serveur.cas.route_requete is not None:
                        longueur = int(self.headers.get("Content-Length") or 0)
                        corps_recu = self.rfile.read(longueur).decode() if longueur else ""
                        route = serveur.cas.route_requete(methode, chemin, corps_recu)
                    if route is None:
                        route = serveur.cas.routes.get((methode, chemin.split("?")[0]))
                if callable(route):
                    longueur = int(self.headers.get("Content-Length") or 0)
                    route = route(self.rfile.read(longueur).decode() if longueur else "")
                if route is None:
                    route = (404, "text/html", "<html><body>introuvable</body></html>")
                statut, type_contenu, corps = route
                octets = corps.encode()
                self.send_response(statut)
                self.send_header("Content-Type", f"{type_contenu}; charset=utf-8")
                self.send_header("Content-Length", str(len(octets)))
                self.end_headers()
                self.wfile.write(octets)

            def do_GET(self) -> None:  # noqa: N802
                self._repondre("GET")

            def do_POST(self) -> None:  # noqa: N802
                self._repondre("POST")

            def log_message(self, *_: Any) -> None:
                pass

        self._http = ThreadingHTTPServer(("127.0.0.1", 0), Gestionnaire)
        self.port = self._http.server_address[1]
        self.racine = f"http://127.0.0.1:{self.port}"
        self.cas = fabrique(self.racine)
        self._fil = threading.Thread(target=self._http.serve_forever, daemon=True)

    def __enter__(self) -> Serveur:
        self._fil.start()
        return self

    def __exit__(self, *_: Any) -> None:
        self._http.shutdown()
        self._http.server_close()


class Reseau:
    """L'accès réseau du banc : HTTP et POST vers le serveur local (un hôte `*.localhost` est reçu en boucle locale),
    « navigateur » et « navigateur à identité » qui rendent les pages écrites dans le cas."""

    def __init__(self, serveur: Serveur) -> None:
        self.serveur = serveur
        self._client = httpx.Client(timeout=10.0, follow_redirects=False)
        self.cas = serveur.cas
        assert self.cas is not None

    def fermer(self) -> None:
        self._client.close()

    def _vers_boucle(self, adresse: str) -> tuple[str, dict[str, str]]:
        p = urlsplit(adresse)
        hote = p.hostname or ""
        if hote.endswith(".localhost"):
            return adresse.replace(f"//{p.netloc}", f"//127.0.0.1:{self.serveur.port}", 1), {"Host": p.netloc}
        return adresse, {}

    def http(self, adresse: str) -> Reponse:
        url, entetes = self._vers_boucle(adresse)
        debut = time.perf_counter()
        r = self._client.get(url, headers=entetes)
        return Reponse(r.status_code, adresse, r.text, (time.perf_counter() - debut) * 1000, entetes=dict(r.headers))

    def post(self, adresse: str, corps: str) -> Reponse:
        url, entetes = self._vers_boucle(adresse)
        debut = time.perf_counter()
        r = self._client.post(url, content=corps, headers={**entetes, "Content-Type": "application/json"})
        return Reponse(r.status_code, adresse, r.text, (time.perf_counter() - debut) * 1000)

    def _rendre(self, pages: dict[str, str], adresse: str) -> Reponse:
        chemin = urlsplit(adresse).path or "/"
        if chemin not in pages:
            return Reponse(200, adresse, DEFI)
        return Reponse(200, adresse, pages[chemin], 5.0)

    def rendu(self, adresse: str) -> Reponse:
        return self._rendre(self.cas.rendu or {}, adresse)  # type: ignore[union-attr]

    def rendu_identite(self, adresse: str) -> Reponse:
        return self._rendre(self.cas.rendu_identite or {}, adresse)  # type: ignore[union-attr]

    def acces(self) -> Acces:
        return Acces(http=self.http, post=self.post, rendu=self.rendu, rendu_identite=self.rendu_identite)

    def observateur(self) -> Any:
        cas = self.cas
        assert cas is not None
        racine = self.serveur.racine

        class Observateur:
            def releve_json(self, hote: str) -> Releve:
                reponses = []
                for appel in cas.appels_json:
                    adresse = appel["adresse"].replace("{racine}", racine)
                    corps = appel.get("corps_reponse", "[]")
                    r = decrire(
                        adresse,
                        appel.get("methode", "GET"),
                        200,
                        "application/json",
                        corps,
                        corps_requete=appel.get("corps_requete"),
                    )
                    if appel.get("sous_domaine"):
                        r = type(r)(**{**r.__dict__, "sous_domaine": True})
                    reponses.append(r)
                return Releve(tuple(reponses))

            def cliquer_une_fois(self, selecteur: str) -> None:
                raise ValueError("pas de clic dans le banc")

        return Observateur()


# ── Les cas ──────────────────────────────────────────────────────────────────────────────────────────


def _json(corps: Any) -> Route:
    return 200, "application/json", json.dumps(corps)


def _liste_json(racine: str, n: int = 14, *, sans: tuple[str, ...] = (), enveloppe: str | None = None) -> str:
    elements = [element_json(i, racine, sans=sans) for i in range(1, n + 1)]
    return json.dumps({enveloppe: elements} if enveloppe else elements)


def api_meme_hote(racine: str, enveloppe: str | None) -> Cas:
    corps = _liste_json(racine, enveloppe=enveloppe)
    return Cas(
        f"api_meme_hote_{enveloppe or 'tableau'}",
        "M1",
        {("GET", "/"): (200, "text/html", COQUILLE), ("GET", "/api/annonces"): (200, "application/json", corps)},
        appels_json=[{"adresse": "{racine}/api/annonces", "corps_reponse": corps}],
        rendu={"/": page_cartes(range(1, 15))},
    )


def api_sous_domaine(racine: str, enveloppe: str | None) -> Cas:
    corps = _liste_json(racine, enveloppe=enveloppe)
    adresse = "http://api.annonces.localhost:{port}/v2/annonces"
    return Cas(
        f"api_sous_domaine_{enveloppe or 'tableau'}",
        "M2",
        {("GET", "/"): (200, "text/html", COQUILLE), ("GET", "/v2/annonces"): (200, "application/json", corps)},
        appels_json=[
            {
                "adresse": adresse.replace("{port}", racine.rsplit(":", 1)[1]),
                "corps_reponse": corps,
                "sous_domaine": True,
            }
        ],
        rendu={"/": page_cartes(range(1, 15))},
    )


def api_post(racine: str, variante: int) -> Cas:
    requete = json.dumps({"query": "maisons", "limit": 20, "variante": variante})

    def recherche(corps: str) -> Route:
        # Le serveur ne répond qu'au corps relevé : un corps inventé ne donnerait rien.
        if json.loads(corps or "{}") != json.loads(requete):
            return 400, "application/json", json.dumps({"erreur": "corps inconnu"})
        return 200, "application/json", _liste_json(racine, enveloppe="items")

    return Cas(
        f"api_post_{variante}",
        "M3",
        {("GET", "/"): (200, "text/html", COQUILLE), ("POST", "/api/recherche"): recherche},
        appels_json=[
            {
                "adresse": "{racine}/api/recherche",
                "methode": "POST",
                "corps_requete": requete,
                "corps_reponse": _liste_json(racine, enveloppe="items"),
            }
        ],
        rendu={"/": page_cartes(range(1, 15))},
    )


def json_embarque(racine: str, forme: str) -> Cas:
    elements = [element_json(i, racine) for i in range(1, 13)]
    if forme == "next":
        donnees = json.dumps({"props": {"annonces": elements}})
        bloc = f'<script id="__NEXT_DATA__" type="application/json">{donnees}</script>'
    else:
        liste = {"@type": "ItemList", "itemListElement": elements}
        bloc = f'<script type="application/ld+json">{json.dumps(liste)}</script>'
    page = f"<html><head><title>Annonces</title>{bloc}</head><body><h1>Annonces</h1></body></html>"
    return Cas(f"json_embarque_{forme}", "M4", {("GET", "/"): (200, "text/html", page)})


def sitemap(racine: str, avec_index: bool) -> Cas:
    urls = "".join(f"<url><loc>{racine}/fiche/{i}</loc></url>" for i in range(1, 11))
    carte_urlset = f'<?xml version="1.0"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{urls}</urlset>'
    routes: dict[tuple[str, str], Route] = {
        ("GET", "/"): (
            200,
            "text/html",
            "<html><body><h1>Accueil</h1><p>"
            + "Bienvenue sur le catalogue des maisons à vendre. " * 8
            + "</p></body></html>",
        )
    }
    if avec_index:
        index = (
            '<?xml version="1.0"?><sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
            f"<sitemap><loc>{racine}/sitemap-1.xml</loc></sitemap></sitemapindex>"
        )
        routes[("GET", "/sitemap.xml")] = 200, "application/xml", index
        routes[("GET", "/sitemap-1.xml")] = 200, "application/xml", carte_urlset
    else:
        routes[("GET", "/sitemap.xml")] = 200, "application/xml", carte_urlset
    for i in range(1, 11):
        routes[("GET", f"/fiche/{i}")] = 200, "text/html", page_fiche(i)
    return Cas(f"sitemap_{'index' if avec_index else 'urlset'}", "M5", routes)


def html_ssr(racine: str, pages: int) -> Cas:
    routes: dict[tuple[str, str], Route] = {}
    par_page = 6 if pages > 1 else 12
    for p in range(pages):
        debut = 1 + p * par_page
        suivante = f"/annonces/{p + 2}" if p + 1 < pages else None
        chemin = "/" if p == 0 else f"/annonces/{p + 1}"
        routes[("GET", chemin)] = 200, "text/html", page_cartes(range(debut, debut + par_page), suivante)
    return Cas(f"html_ssr_{pages}p", "M6", routes)


def html_rendu(racine: str, pages: int) -> Cas:
    par_page = 6 if pages > 1 else 12
    rendu = {"/": page_cartes(range(1, 1 + par_page), "/p2" if pages > 1 else None)}
    for p in range(2, pages + 1):
        rendu[f"/p{p}"] = page_cartes(range(1 + (p - 1) * par_page, 1 + p * par_page))
    return Cas(f"html_rendu_{pages}p", "M7", {("GET", "/"): (200, "text/html", COQUILLE)}, rendu=rendu)


def html_identite(racine: str, avec_navigateur: bool) -> Cas:
    return Cas(
        f"html_defi_{'profil_rendu' if avec_navigateur else 'profil_http'}",
        "M8",  # un défi se passe par Chrome (M7 voit le défi, M8 avec identité lit la liste)
        {("GET", "/"): (200, "text/html", DEFI)},
        rendu={"/": DEFI},
        rendu_identite={"/": page_cartes(range(1, 13))},
        avec_navigateur=avec_navigateur,
    )


def liste_vers_fiches(racine: str, nombre: int) -> Cas:
    routes: dict[tuple[str, str], Route] = {
        ("GET", "/"): (200, "text/html", page_cartes(range(1, nombre + 1), avec_champs=False))
    }
    for i in range(1, nombre + 1):
        routes[("GET", f"/fiche/{i}")] = 200, "text/html", page_fiche(i)
    return Cas(f"liste_vers_fiches_{nombre}", "M9", routes)


def carte_ville(i: int) -> str:
    """Une carte de liste qui porte le titre et la ville, pas le prix (le prix est dans la fiche)."""
    f = fiche(i)
    return (
        f'<article class="annonce"><a class="lien" href="/fiche/{i}"><h2 class="titre">{f["titre"]}</h2></a>'
        f'<span class="ville">{f["ville"]}</span></article>'
    )


def page_fiche_sans_ville(i: int) -> str:
    """La fiche porte le titre et le prix, pas la ville (la ville n'est que dans la liste)."""
    f = fiche(i)
    return (
        f'<html><head><title>{f["titre"]}</title></head><body><h1 class="titre">{f["titre"]}</h1>'
        f'<p>Prix : <span class="prix">{_milliers(f["prix"])} €</span></p>'
        "<p>Une maison familiale lumineuse, proche des commerces et des écoles, avec un jardin exposé au sud.</p>"
        "</body></html>"
    )  # assez de texte pour qu'une page lue en HTTP ne passe pas pour une coquille vide (et ne monte pas au navigateur)


def liste_fiches_paginee(racine: str) -> Cas:
    """Deux pages de liste de 5 annonces : la ville est dans la liste, le prix dans la fiche (champs répartis)."""
    routes: dict[tuple[str, str], Route] = {}
    for p in range(2):
        numeros = range(1 + 5 * p, 6 + 5 * p)
        suivante = '<a rel="next" href="/annonces/2">Page suivante</a>' if p == 0 else ""
        corps = "".join(carte_ville(i) for i in numeros)
        page = (
            f"<html><head><title>Annonces</title></head><body><h1>Annonces</h1><main>{corps}</main>"
            f"{suivante}</body></html>"
        )
        routes[("GET", "/" if p == 0 else "/annonces/2")] = 200, "text/html", page
    for i in range(1, 11):
        routes[("GET", f"/fiche/{i}")] = 200, "text/html", page_fiche_sans_ville(i)
    return Cas("liste_fiches_paginee", "M9", routes)


def _interieur_cartes(numeros: range, suivante: str | None) -> str:
    lien = f'<a rel="next" href="{suivante}">Page suivante</a>' if suivante else ""
    return f"<main>{''.join(carte(i) for i in numeros)}</main>{lien}"


def html_js(racine: str, pages: int) -> Cas:
    """Les annonces sont écrites par un JavaScript de la page : le HTML servi est une coquille vide, un vrai Chrome les
    voit. `rendu` est ce que ce Chrome rend (pour le « navigateur » factice de l'essai)."""
    par_page = 6 if pages > 1 else 12
    routes: dict[tuple[str, str], Route] = {}
    rendu: dict[str, str] = {}
    for p in range(1, pages + 1):
        suivante = f"/p{p + 1}" if p < pages else None
        interieur = _interieur_cartes(range(1 + (p - 1) * par_page, 1 + p * par_page), suivante)
        chemin = "/" if p == 1 else f"/p{p}"
        script = f'<script>document.getElementById("root").innerHTML = {json.dumps(interieur)};</script>'
        routes[("GET", chemin)] = (
            200,
            "text/html",
            COQUILLE.replace("</body>", f"{script}</body>"),
        )
        rendu[chemin] = (
            f'<html><head><title>Catalogue</title></head><body><div id="root">{interieur}</div></body></html>'
        )
    return Cas(f"html_js_{pages}p", "M7", routes, rendu=rendu)


# Des pièges : la méthode la moins chère a l'air bonne au profil mais ne donne pas les champs demandés.
def json_embarque_sans_prix(racine: str) -> Cas:
    elements = [element_json(i, racine, sans=("prix",)) for i in range(1, 13)]
    bloc = (
        f'<script id="__NEXT_DATA__" type="application/json">{json.dumps({"props": {"annonces": elements}})}</script>'
    )
    page = (
        f"<html><head><title>Annonces</title>{bloc}</head><body>{''.join(carte(i) for i in range(1, 13))}</body></html>"
    )
    return Cas("piege_json_sans_prix", "M6", {("GET", "/"): (200, "text/html", page)})


def api_sans_prix(racine: str) -> Cas:
    corps = _liste_json(racine, sans=("prix",))
    return Cas(
        "piege_api_sans_prix",
        "M7",
        {("GET", "/"): (200, "text/html", COQUILLE), ("GET", "/api/annonces"): (200, "application/json", corps)},
        appels_json=[{"adresse": "{racine}/api/annonces", "corps_reponse": corps}],
        rendu={"/": page_cartes(range(1, 15))},
    )


def sitemap_et_liste_riche(racine: str) -> Cas:
    # Un sitemap existe, mais ses fiches sont des coquilles : la liste en HTTP donne tout. M5 est essayée, rejetée.
    urls = "".join(f"<url><loc>{racine}/fiche/{i}</loc></url>" for i in range(1, 11))
    carte_urlset = f'<?xml version="1.0"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{urls}</urlset>'
    routes: dict[tuple[str, str], Route] = {
        ("GET", "/"): (200, "text/html", page_cartes(range(1, 13))),
        ("GET", "/sitemap.xml"): (200, "application/xml", carte_urlset),
    }
    for i in range(1, 11):
        routes[("GET", f"/fiche/{i}")] = (
            200,
            "text/html",
            f"<html><body><p>Fiche {i} : voir la liste.</p></body></html>",
        )
    return Cas("piege_sitemap_fiches_vides", "M6", routes)


FABRIQUES: list[Callable[[str], Cas]] = [
    lambda r: api_meme_hote(r, None),
    lambda r: api_meme_hote(r, "results"),
    lambda r: api_sous_domaine(r, None),
    lambda r: api_sous_domaine(r, "data"),
    lambda r: api_post(r, 1),
    lambda r: api_post(r, 2),
    lambda r: json_embarque(r, "next"),
    lambda r: json_embarque(r, "ld"),
    lambda r: sitemap(r, False),
    lambda r: sitemap(r, True),
    lambda r: html_ssr(r, 1),
    lambda r: html_ssr(r, 3),
    lambda r: html_rendu(r, 1),
    lambda r: html_rendu(r, 3),
    lambda r: html_identite(r, True),
    lambda r: html_identite(r, False),
    lambda r: liste_vers_fiches(r, 8),
    lambda r: liste_vers_fiches(r, 12),
    liste_fiches_paginee,
    lambda r: html_js(r, 1),
    lambda r: html_js(r, 3),
    json_embarque_sans_prix,
    api_sans_prix,
    sitemap_et_liste_riche,
]
