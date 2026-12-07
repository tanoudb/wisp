"""Un faux site d'annonces fidèle aux essais réels du 06/12 (bienici) : l'API `realEstateAds` n'a que les clés
`id, title, price, surfaceArea, city` (pas de lien de fiche, pas d'adresse), plus `agencyFeeUrl` (un PDF d'un autre
hôte, rempli pour 70 % des annonces). La page de liste porte les liens
`/annonce/vente/<ville>/<type>/<n>pieces/<id>`. La
pagination est un décalage `from` et une taille `size` dans le paramètre JSON `filters`. Aucun réseau extérieur."""

from __future__ import annotations

import json
from typing import Any
from urllib.parse import parse_qsl, quote, urlsplit

from banc_methodes import Cas

from wisp.qualite import SpecChamp

CHAMPS = [
    SpecChamp("titre", "texte"),
    SpecChamp("prix", "nombre"),
    SpecChamp("surface", "nombre"),
    SpecChamp("ville", "texte"),
    SpecChamp("lien", "lien"),
]
DEMANDE = "titre, prix, surface, ville et lien de chaque annonce"
TOTAL = 61
TAILLE = 24
VILLES = ("paris", "lyon", "lille", "nantes", "dijon")
TYPES = ("appartement", "maison")
HOTE_PDF = "https://honoraires.autre-hote.net"


def identifiant(i: int) -> str:
    return f"ag{i:05d}"


def annonce(i: int) -> dict[str, Any]:
    element: dict[str, Any] = {
        "id": identifiant(i),
        "title": f"Bien {i} à vendre",
        "price": 180_000 + 7_500 * i,
        "surfaceArea": 30 + 2 * i,
        "city": VILLES[i % len(VILLES)].capitalize(),
    }
    if i % 10 < 7:  # 70 % : le PDF des frais d'agence, chez un autre hôte
        element["agencyFeeUrl"] = f"{HOTE_PDF}/frais/{identifiant(i)}.pdf"
    return element


def chemin_de_fiche(i: int) -> str:
    return f"/annonce/vente/{VILLES[i % len(VILLES)]}/{TYPES[i % 2]}/{2 + i % 3}pieces/{identifiant(i)}"


def adresse_api(racine: str, depart: int = 0) -> str:
    filtres = {"size": TAILLE, "from": depart, "filterType": "buy", "page": 1 + depart // TAILLE}
    return f"{racine}/realEstateAds.json?filters={quote(json.dumps(filtres, separators=(',', ':')))}&extensionType=x"


def page_de_liste(numeros: range, *, liens: bool = True) -> str:
    def lien(i: int) -> str:
        return f'<a href="{chemin_de_fiche(i)}">Voir</a>' if liens else ""

    cartes = "".join(f'<article class="ad"><h2>Bien {i} à vendre</h2>{lien(i)}</article>' for i in numeros)
    return f"<html><head><title>Annonces</title></head><body><main>{cartes}</main></body></html>"


def reponse_api(depart: int) -> str:
    lot = [annonce(i) for i in range(depart, min(depart + TAILLE, TOTAL))]
    return json.dumps({"realEstateAds": lot, "total": TOTAL})


def faux_bienici_sans_liens(racine: str) -> Cas:
    """Le même site, dont la page de liste ne porte aucun lien de fiche : le lien ne peut pas être appris."""
    return faux_bienici(racine, liens=False)


def faux_bienici_page_unique(racine: str) -> Cas:
    """Le même site, dont les fiches répondent 200 avec la même coquille à n'importe quelle adresse : le modèle
    raccourci ne se prouve pas."""
    return faux_bienici(racine, page_unique=True)


def faux_bienici(racine: str, *, liens: bool = True, page_unique: bool = False) -> Cas:
    requetes: list[str] = []

    def route(methode: str, adresse: str, _corps: str) -> tuple[int, str, str] | None:
        requetes.append(adresse)
        morceaux = urlsplit(adresse)
        if morceaux.path == "/realEstateAds.json":
            filtres = json.loads(dict(parse_qsl(morceaux.query))["filters"])
            return 200, "application/json", reponse_api(int(filtres["from"]))
        if morceaux.path.startswith("/annonce/"):
            if page_unique:  # un site à page unique : la même coquille à n'importe quelle adresse
                return 200, "text/html", "<html><body><div id='app'></div><p>Un bien à vendre.</p></body></html>"
            numero = int(morceaux.path.rsplit("/", 1)[-1].removeprefix("ag"))
            return (
                200,
                "text/html",
                f"<html><body><h1>Bien {numero} à vendre</h1><p>Un bien à vendre.</p></body></html>",
            )
        return None

    premiere = adresse_api(racine)
    cas = Cas(
        "faux_bienici",
        "M1",
        {("GET", "/recherche"): (200, "text/html", page_de_liste(range(TAILLE), liens=liens))},
        depart="/recherche",
        rendu={"/recherche": page_de_liste(range(TAILLE), liens=liens)},
        appels_json=[{"adresse": premiere, "corps_reponse": reponse_api(0)}],
        route_requete=route,
    )
    cas.requetes_vues = requetes  # type: ignore[attr-defined]
    return cas
