"""Faux site de petites annonces à la forme d'une page de recherche Next.js (le cas d'un essai réel du 05/12 : Wisp
gardait une méthode sans aucun prix alors que la page portait toutes les annonces dans son bloc `__NEXT_DATA__`).

Tout est inventé ; seule la forme est celle d'un vrai site de ce genre :
- `/recherche?text=…&page=N` rend une page HTML dont le seul vrai contenu est le bloc `__NEXT_DATA__`
  (`props.pageProps.searchData` : `ads`, `total`, `max_pages`) ; pas de lien « page suivante » dans le HTML ;
- le bloc porte aussi des tableaux leurres, placés **avant** les annonces : une petite liste de liens (4 éléments),
  une longue liste de rubriques (30 éléments) et des annonces « à voir aussi » (2 éléments, un prix seul) ;
- chaque annonce a `subject`, `body`, `price` (une liste : `[149]`), `location.city`, `first_publication_date`,
  `index_date`, `url` (absolue) et `list_id` ; une page de fiche existe pour chacune (`/annonce/<id>`), que la voie
  directe n'a aucune raison de lire.
"""

from __future__ import annotations

import json
from typing import Any

from banc_marchands import ServeurMarchand, Site
from banc_marchands import mesurer as mesurer  # noqa: PLC0414 — réexporté : la même mesure que le banc marchand

PAR_PAGE = 5
TOTAL = 13
PAGES = (TOTAL + PAR_PAGE - 1) // PAR_PAGE
DEMANDE = "titre, prix, description, ville, date et lien de chaque annonce"
VILLES = ("Lorient", "Vannes", "Quimper", "Saint-Brieuc", "Brest", "Rennes", "Nantes")
MODELES = ("Aquila", "Borée", "Cirrus", "Doris", "Eolia", "Fulgor")


def annonces() -> list[dict[str, Any]]:
    """La vérité (13 annonces) : jamais montrée à Wisp, comparée à ce qu'il récolte."""
    sortie = []
    for k in range(TOTAL):
        numero = 7_000_100 + 17 * k
        sortie.append(
            {
                "id": numero,
                "titre": f"Mini PC {MODELES[k % len(MODELES)]} {k + 1} 16 Go",
                "prix": 90 + 13 * k,
                "description": f"Machine {k + 1} révisée, alimentation fournie, remise en main propre. Réf. {numero}.",
                "ville": VILLES[k % len(VILLES)],
                "date": f"2026-11-{10 + k:02d} 1{k % 10}:0{k % 6}:2{k % 10}",
                "mise_en_avant": f"2026-12-0{1 + k % 4} 08:15:00",
            }
        )
    return sortie


def _annonce_brute(racine: str, a: dict[str, Any]) -> dict[str, Any]:
    """L'annonce telle que le bloc la porte : les noms du site, pas ceux de la demande."""
    return {
        "list_id": a["id"],
        "subject": a["titre"],
        "body": a["description"],
        "price": [a["prix"]],
        "price_cents": a["prix"] * 100,
        "location": {"city": a["ville"], "department_name": "Morbihan", "zipcode": "56100"},
        "first_publication_date": a["date"],
        "index_date": a["mise_en_avant"],
        "url": f"{racine}/annonce/{a['id']}",
        "images": {"nb_images": 2, "urls": [f"{racine}/media/{a['id']}-1.jpg", f"{racine}/media/{a['id']}-2.jpg"]},
        "attributes": [
            {"key": "etat", "value": "bon", "value_label": "Bon état"},
            {"key": "marque", "value": "lenovo", "value_label": "Lenovo"},
        ],
    }


def _bloc(racine: str, numero: int, toutes: list[dict[str, Any]]) -> dict[str, Any]:
    tranche = toutes[(numero - 1) * PAR_PAGE : numero * PAR_PAGE]
    leurres = {
        "breadcrumb": [
            {"label": "Accueil", "url": f"{racine}/"},
            {"label": "Informatique", "url": f"{racine}/c/informatique"},
            {"label": "Ordinateurs", "url": f"{racine}/c/ordinateurs"},
            {"label": "Mini PC", "url": f"{racine}/c/mini-pc"},
        ],
        "categories": [
            {"label": f"Rubrique {i}", "url": f"{racine}/c/rubrique-{i}", "count": 10 * i} for i in range(30)
        ],
        "similar": [
            {"list_id": 9_000_000 + i, "price": [15 + i], "url": f"{racine}/annonce/{9_000_000 + i}"} for i in range(2)
        ],
    }
    return {
        "props": {
            "pageProps": {
                **leurres,
                "searchData": {
                    "ads": [_annonce_brute(racine, a) for a in tranche],
                    "total": TOTAL,
                    "max_pages": PAGES,
                    "pivot": f"{numero:02d}",
                },
            }
        },
        "page": "/recherche",
        "query": {},
        "buildId": "essai",
    }


def nextdata(racine: str) -> Site:
    toutes = annonces()

    def recherche(chemin: str) -> tuple[int, str, str, dict[str, str]]:
        requete = dict(p.split("=", 1) for p in chemin.partition("?")[2].split("&") if "=" in p)
        numero = max(1, int(requete.get("page", "1")))
        if numero > PAGES:  # une page hors limites rend une liste vide
            bloc = _bloc(racine, 1, toutes)
            bloc["props"]["pageProps"]["searchData"]["ads"] = []
        else:
            bloc = _bloc(racine, numero, toutes)
        html = (
            "<html><head><title>Mini PC - petites annonces</title>"
            f'<script id="__NEXT_DATA__" type="application/json">{json.dumps(bloc, ensure_ascii=False)}</script>'
            '</head><body><div id="__next"></div><script src="/_next/app.js"></script></body></html>'
        )
        return 200, "text/html", html, {}

    def fiche(chemin: str) -> tuple[int, str, str, dict[str, str]]:
        numero = int(chemin.split("?")[0].rsplit("/", 1)[1])
        a = next((x for x in toutes if x["id"] == numero), None)
        if a is None:
            return 404, "text/html", "<html><body>introuvable</body></html>", {}
        return (
            200,
            "text/html",
            f"<html><head><title>{a['titre']}</title></head><body><h1>{a['titre']}</h1></body></html>",
            {},
        )

    routes = {"/recherche": recherche}
    routes.update({f"/annonce/{a['id']}": fiche for a in toutes})
    verite = [{**a, "lien": f"{racine}/annonce/{a['id']}"} for a in toutes]
    return Site(
        "nextdata",
        "/recherche?text=mini%20pc",
        routes,
        lambda: verite,
        DEMANDE,
        ("titre", "prix", "description", "ville", "date", "lien"),
    )


__all__ = ["DEMANDE", "PAGES", "TOTAL", "ServeurMarchand", "mesurer", "nextdata"]
