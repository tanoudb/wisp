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

Le second site (`nextdata_fiches`) a les mêmes pages de recherche, mais `body` y est **vide** dans chaque annonce (la
forme d'un vrai site : la description n'est que dans la fiche). Chaque fiche `/annonce/<id>` porte son propre bloc
`__NEXT_DATA__` : `props.pageProps.ad` (l'annonce brute entière, `body` rempli) et, avant elle, trois leurres qu'il ne
faut pas prendre : des annonces semblables sans `body` (`similar`), une annonce vue récemment avec **son** `body`
(`vues_recemment` : un autre lien, un autre `list_id`) et un objet `seo` dont la `description` est remplie mais fausse.

Le troisième (`nextdata_rubriques`) est le second dont chaque fiche est rangée dans une rubrique,
`/annonce/<rubrique>/<id>` : « informatique » partout, sauf la dernière annonce (page 3, que ni l'essai ni la fabrique
ne lisent) en « accessoires ». La récolte doit la lire comme les autres (le cas d'une recherche sans filtre de
catégorie : une annonce rangée ailleurs ne doit pas arrêter la passe).
"""

from __future__ import annotations

import json
import math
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


def _chemin(a: dict[str, Any]) -> str:
    """Le chemin de la fiche : `/annonce/<id>`, ou `/annonce/<rubrique>/<id>` quand l'annonce a une rubrique, ou celui
    que l'annonce donne (`chemin`, avec ou sans paramètres)."""
    if a.get("chemin"):
        return a["chemin"]
    return f"/annonce/{a['rubrique']}/{a['id']}" if a.get("rubrique") else f"/annonce/{a['id']}"


def _annonce_brute(racine: str, a: dict[str, Any], corps: bool = True) -> dict[str, Any]:
    """L'annonce telle que le bloc la porte : les noms du site, pas ceux de la demande. Sans `corps`, `body` est vide
    (une page de recherche qui ne porte pas la description)."""
    return {
        "list_id": a["id"],
        "subject": a["titre"],
        "body": a["description"] if corps else "",
        "price": [math.ceil(a["prix"])],  # arrondi au-dessus, comme une annonce de professionnel
        "price_cents": round(a["prix"] * 100),
        "location": {"city": a["ville"], "department_name": "Morbihan", "zipcode": "56100"},
        "first_publication_date": a["date"],
        "index_date": a["mise_en_avant"],
        "url": f"{racine}{_chemin(a)}",
        "images": {"nb_images": 2, "urls": [f"{racine}/media/{a['id']}-1.jpg", f"{racine}/media/{a['id']}-2.jpg"]},
        "attributes": [
            {"key": "etat", "value": "bon", "value_label": "Bon état"},
            {"key": "marque", "value": "lenovo", "value_label": "Lenovo"},
        ],
    }


def _bloc(racine: str, numero: int, toutes: list[dict[str, Any]], corps: bool = True) -> dict[str, Any]:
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
                    "ads": [_annonce_brute(racine, a, corps) for a in tranche],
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


PIED_DE_PAGE = (
    "<footer>"
    + " ".join(
        f"<p>Conditions générales d'utilisation, article {i} : le site met en relation des particuliers et des "
        "professionnels, il n'intervient ni dans la vente ni dans la livraison des objets annoncés.</p>"
        for i in range(1, 6)
    )
    + "</footer>"
)  # du texte de page qui ne dit rien de l'annonce : la page d'une fiche n'est pas une coquille vide


def _page(titre: str, bloc: dict[str, Any], pied: str = "") -> str:
    return (
        f"<html><head><title>{titre}</title>"
        f'<script id="__NEXT_DATA__" type="application/json">{json.dumps(bloc, ensure_ascii=False)}</script>'
        f'</head><body><div id="__next">{pied}</div><script src="/_next/app.js"></script></body></html>'
    )


def _bloc_fiche(racine: str, a: dict[str, Any], toutes: list[dict[str, Any]]) -> dict[str, Any]:
    """Le bloc d'une fiche : l'annonce entière à `props.pageProps.ad`, et avant elle trois leurres."""
    autres = [x for x in toutes if x["id"] != a["id"]]
    return {
        "props": {
            "pageProps": {
                "similar": [{k: v for k, v in _annonce_brute(racine, x).items() if k != "body"} for x in autres[:3]],
                "vues_recemment": [_annonce_brute(racine, autres[-1])],
                "seo": {
                    "title": f"{a['titre']} - petites annonces",
                    "description": f"Toutes les annonces Mini PC à {a['ville']} : achat et vente entre particuliers.",
                },
                "ad": _annonce_brute(racine, a),
            }
        },
        "page": "/annonce/[id]",
        "query": {"id": str(a["id"])},
        "buildId": "essai",
    }


def _chemins_varies(toutes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Les trois dernières annonces (page 3, que ni l'essai ni la fabrique ne lisent) ont une adresse d'une autre
    forme : une rubrique à deux niveaux, des paramètres, un autre premier segment."""
    formes = (
        "/annonce/informatique/ordinateurs/{id}",
        "/annonce/{id}?origine=recherche&rang=12",
        "/vente/mini-pc/{id}",
    )
    debut = len(toutes) - len(formes)
    return [{**a, "chemin": formes[k - debut].format(id=a["id"])} if k >= debut else a for k, a in enumerate(toutes)]


def _site(
    racine: str,
    nom: str,
    corps_dans_la_liste: bool,
    fiche_json: bool,
    rubriques: bool = False,
    adresses: bool = False,
    centimes: bool = False,
) -> Site:
    toutes = annonces()
    if rubriques:
        toutes = [{**a, "rubrique": "accessoires" if k == TOTAL - 1 else "informatique"} for k, a in enumerate(toutes)]
    if adresses:
        toutes = _chemins_varies(toutes)
    if centimes:  # une annonce sur trois est celle d'un professionnel : prix à 0,46 près, arrondi dans `price`
        toutes = [{**a, "prix": a["prix"] + 0.46} if k % 3 == 0 else a for k, a in enumerate(toutes)]

    def recherche(chemin: str) -> tuple[int, str, str, dict[str, str]]:
        requete = dict(p.split("=", 1) for p in chemin.partition("?")[2].split("&") if "=" in p)
        numero = max(1, int(requete.get("page", "1")))
        if numero > PAGES:  # une page hors limites rend une liste vide
            bloc = _bloc(racine, 1, toutes, corps_dans_la_liste)
            bloc["props"]["pageProps"]["searchData"]["ads"] = []
        else:
            bloc = _bloc(racine, numero, toutes, corps_dans_la_liste)
        return 200, "text/html", _page("Mini PC - petites annonces", bloc), {}

    def fiche(chemin: str) -> tuple[int, str, str, dict[str, str]]:
        numero = int(chemin.split("?")[0].rsplit("/", 1)[1])
        a = next((x for x in toutes if x["id"] == numero), None)
        if a is None:
            return 404, "text/html", "<html><body>introuvable</body></html>", {}
        if fiche_json:
            return 200, "text/html", _page(a["titre"], _bloc_fiche(racine, a, toutes), PIED_DE_PAGE), {}
        return (
            200,
            "text/html",
            f"<html><head><title>{a['titre']}</title></head><body><h1>{a['titre']}</h1></body></html>",
            {},
        )

    routes = {"/recherche": recherche}
    routes.update({_chemin(a).split("?")[0]: fiche for a in toutes})
    verite = [{**a, "lien": f"{racine}{_chemin(a)}"} for a in toutes]
    return Site(
        nom,
        "/recherche?text=mini%20pc",
        routes,
        lambda: verite,
        DEMANDE,
        ("titre", "prix", "description", "ville", "date", "lien"),
    )


def nextdata(racine: str) -> Site:
    """La page de recherche porte tout : aucune fiche n'a à être lue (leurs pages n'ont pas de bloc)."""
    return _site(racine, "nextdata", corps_dans_la_liste=True, fiche_json=False)


def nextdata_fiches(racine: str) -> Site:
    """La description n'est que dans la fiche : `body` vide dans la recherche, rempli dans le bloc de chaque fiche."""
    return _site(racine, "nextdata_fiches", corps_dans_la_liste=False, fiche_json=True)


def nextdata_rubriques(racine: str) -> Site:
    """Comme `nextdata_fiches`, chaque fiche rangée dans une rubrique ; la dernière (page 3) dans une autre."""
    return _site(racine, "nextdata_rubriques", corps_dans_la_liste=False, fiche_json=True, rubriques=True)


def nextdata_adresses(racine: str) -> Site:
    """Comme `nextdata_fiches`, mais les fiches de la page 3 ont des adresses d'autres formes."""
    return _site(racine, "nextdata_adresses", corps_dans_la_liste=False, fiche_json=True, adresses=True)


def nextdata_centimes(racine: str) -> Site:
    """Comme `nextdata_fiches`, avec des prix à 0,46 près : `price` est arrondi, `price_cents` est exact."""
    return _site(racine, "nextdata_centimes", corps_dans_la_liste=False, fiche_json=True, centimes=True)


__all__ = [
    "DEMANDE",
    "PAGES",
    "TOTAL",
    "ServeurMarchand",
    "annonces",
    "mesurer",
    "nextdata",
    "nextdata_adresses",
    "nextdata_centimes",
    "nextdata_fiches",
    "nextdata_rubriques",
]
