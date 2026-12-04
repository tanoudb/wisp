"""Enregistre dans `tests/pages_reelles/` quelques pages des sites d'entraînement (les seules adresses extérieures permises).

Une page par adresse, robots.txt respecté, 2 s entre deux pages. Les tests unitaires lisent ces fichiers : aucun réseau.
    uv run python scripts/enregistrer_pages_reelles.py
"""

from __future__ import annotations

import sys
import time
import urllib.robotparser
from pathlib import Path
from urllib.parse import urlsplit

import httpx

DOSSIER = Path(__file__).resolve().parent.parent / "tests" / "pages_reelles"
AGENT = "wisp-banc-entrainement"
PAGES = {
    "books-liste.html": "https://books.toscrape.com/index.html",
    "books-fiche.html": "https://books.toscrape.com/catalogue/a-light-in-the-attic_1000/index.html",
    "quotes-liste.html": "https://quotes.toscrape.com/",
    "pays-liste.html": "https://www.scrapethissite.com/pages/simple/",
    "oscars-annee.json": "https://www.scrapethissite.com/pages/ajax-javascript/?ajax=true&year=2015",
    "quotes-js.html": "https://quotes.toscrape.com/js/",
    "web-scraping-dev-produits.html": "https://web-scraping.dev/products",
    "web-scraping-dev-fiche.html": "https://web-scraping.dev/product/1",
    "quotes-api-page1.json": "https://quotes.toscrape.com/api/quotes?page=1",
    "quotes-api-page10.json": "https://quotes.toscrape.com/api/quotes?page=10",
    "web-scraping-dev-avis.html": "https://web-scraping.dev/reviews",
    "web-scraping-dev-temoignages.html": "https://web-scraping.dev/testimonials",
}


def main(noms: list[str]) -> None:
    """Sans argument, toutes les pages ; sinon seulement celles dont le nom de fichier est donné."""
    DOSSIER.mkdir(parents=True, exist_ok=True)
    robots: dict[str, urllib.robotparser.RobotFileParser] = {}
    with httpx.Client(headers={"User-Agent": AGENT}, timeout=20, follow_redirects=True) as http:
        for nom, adresse in PAGES.items():
            if noms and nom not in noms:
                continue
            hote = urlsplit(adresse).netloc
            if hote not in robots:
                rp = urllib.robotparser.RobotFileParser()
                rp.parse(http.get(f"https://{hote}/robots.txt").text.splitlines())
                robots[hote] = rp
                time.sleep(2)
            if not robots[hote].can_fetch(AGENT, adresse):
                print(f"interdit par robots.txt, ignoré : {adresse}")
                continue
            reponse = http.get(adresse)
            (DOSSIER / nom).write_text(reponse.text, encoding="utf-8")
            print(nom, reponse.status_code, len(reponse.text))
            time.sleep(2)


if __name__ == "__main__":
    main(sys.argv[1:])
