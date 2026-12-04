"""Références du banc des sites réels qu'aucune recette de Wisp ne peut lire : écrites sans Wisp, avec `httpx` et `parsel`.

Deux sites de `web-scraping.dev` (publié par Scrapfly pour s'entraîner au scraping) chargent leur liste par lots :
- `/testimonials` : un défilement infini ; chaque lot est `GET /api/testimonials?page=N`, un fragment HTML, que le site ne
  sert qu'avec les en-têtes `referer` et `x-secret-token` (donné dans la page) : une recette n'envoie pas d'en-tête ;
- `/reviews` : un bouton « Load More » ; chaque lot est un `POST /api/graphql` (`first`, `after`) dont la requête est dans
  la page (`#reviewsGQL`).
Ce script lit chaque lot jusqu'au bout (`hasNextPage`, ou fragment vide), au rythme du `Crawl-delay: 2` du robots.txt, et
écrit un fichier JSON Lines. Ce n'est pas un test : c'est la mesure de ce qui existe, relue par le banc comme référence.

    uv run python scripts/references_banc.py            # les deux
    uv run python scripts/references_banc.py temoignages

Sorties : `docs/essais/references/web-scraping-dev-<nom>.jsonl` (versionnées : la référence ne change pas d'un banc à
l'autre ; la relire n'est utile que si le site change).
"""

from __future__ import annotations

import json
import re
import sys
import time
from pathlib import Path

import httpx
from parsel import Selector

RACINE = Path(__file__).resolve().parent.parent
SORTIE = RACINE / "docs" / "essais" / "references"
SITE = "https://web-scraping.dev"
ENTETES = {"User-Agent": "Mozilla/5.0 (banc de references)", "Accept-Language": "en"}
PAUSE_S = 2.0  # le Crawl-delay du robots.txt
LOTS_MAX = 100  # garde-fou : jamais plus de lots que cela


def _nettoyer(texte: str) -> str:
    return " ".join(texte.split())


def temoignages(client: httpx.Client) -> list[dict[str, str]]:
    page = client.get(f"{SITE}/testimonials")
    page.raise_for_status()
    jeton = json.loads(Selector(text=page.text).css("script#appData::text").get() or "{}").get("x-secret-token", "")
    lignes: list[dict[str, str]] = []
    for numero in range(1, LOTS_MAX + 1):
        if numero == 1:
            corps = page.text
        else:
            time.sleep(PAUSE_S)
            reponse = client.get(
                f"{SITE}/api/testimonials?page={numero}",
                headers={"x-secret-token": jeton, "referer": f"{SITE}/testimonials"},
            )
            if reponse.status_code in (403, 404):  # le site refuse la page qui n'existe plus : la liste est finie
                break
            reponse.raise_for_status()
            corps = reponse.text
        textes = [_nettoyer(t) for t in Selector(text=corps).css("div.testimonial p.text::text").getall()]
        if not textes:
            break
        lignes += [{"texte": t} for t in textes]
        print(f"  témoignages : lot {numero}, {len(textes)} éléments", flush=True)
    return lignes


def avis(client: httpx.Client) -> list[dict[str, str]]:
    page = client.get(f"{SITE}/reviews")
    page.raise_for_status()
    requete = Selector(text=page.text).css("script#reviewsGQL::text").get() or ""
    lignes: list[dict[str, str]] = []
    curseur = ""
    for numero in range(1, LOTS_MAX + 1):
        time.sleep(PAUSE_S)
        reponse = client.post(
            f"{SITE}/api/graphql",
            json={"query": requete, "variables": {"first": 20, "after": curseur}},
            headers={"Accept": "application/json"},
        )
        reponse.raise_for_status()
        donnees = reponse.json()["data"]["reviews"]
        for arete in donnees["edges"]:
            noeud = arete["node"]
            lignes.append({"texte": _nettoyer(noeud["text"]), "date": str(noeud["date"]), "id": str(noeud["rid"])})
            curseur = arete["cursor"]
        print(f"  avis : lot {numero}, {len(donnees['edges'])} éléments", flush=True)
        if not donnees["pageInfo"]["hasNextPage"]:
            break
    return lignes


CAS = {"temoignages": temoignages, "avis": avis}


def main(argv: list[str]) -> int:
    SORTIE.mkdir(parents=True, exist_ok=True)
    with httpx.Client(headers=ENTETES, timeout=30, follow_redirects=True) as client:
        for nom, lire in CAS.items():
            if argv and nom not in argv:
                continue
            lignes = lire(client)
            chemin = SORTIE / f"web-scraping-dev-{nom}.jsonl"
            chemin.write_text(
                "".join(json.dumps(ligne, ensure_ascii=False) + "\n" for ligne in lignes), encoding="utf-8"
            )
            print(f"{nom} : {len(lignes)} éléments → {chemin.relative_to(RACINE)}")
            if re.search(r"\bavis\b", nom):
                time.sleep(PAUSE_S)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
