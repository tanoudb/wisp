"""Essai réel : robots.txt n'est jamais ouvert par le navigateur (ni par le client HTTP du moteur `auto`).

    uv run python docs/essais/robots_discret_reel.py <navigateur|auto> [options de `wisp recolte lancer`]

Lance `wisp recolte lancer` sur books.toscrape.com (1 page de liste, 3 fiches) et relève trois choses :
- le JOURNAL RÉSEAU DE CHROME : chaque requête que le navigateur a faite (le filtre réseau du moteur voit toutes les
  requêtes du contexte, navigations comprises) ;
- les adresses demandées au CLIENT HTTP du moteur (cran `rapide` du moteur `auto`) ;
- les lectures de robots.txt faites par le lecteur à part (`LecteurRobots`), avec leur statut.
Seul accès réseau : books.toscrape.com (pages et robots.txt). Écrit dans `outputs/essais-robots/`.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from wisp import cli, moteur, robots_lecteur
from wisp.rapide import MoteurRapide

RACINE = Path(__file__).resolve().parents[2]
SORTIE = RACINE / "outputs" / "essais-robots"
RECETTE = (
    (RACINE / "exemples" / "books-toscrape.yaml")
    .read_text(encoding="utf-8")
    .replace("rythme:", "bornes: {par_type: {liste: 1, fiche: 3}}\n\nrythme:", 1)
)

chrome: list[str] = []  # les requêtes vues par Chrome
http: list[str] = []  # les adresses demandées au client HTTP du moteur
lecteur: list[tuple[str, int | None]] = []  # les lectures de robots.txt (adresse, statut)

filtrer = moteur.DriverWisp._filtrer


def filtrer_et_noter(self, route) -> None:
    chrome.append(route.request.url)
    filtrer(self, route)


moteur.DriverWisp._filtrer = filtrer_et_noter

lire, lire_borne = MoteurRapide.lire, MoteurRapide.lire_borne
MoteurRapide.lire = lambda self, adresse, *a: (http.append(adresse), lire(self, adresse, *a))[1]
MoteurRapide.lire_borne = lambda self, adresse, n: (http.append(adresse), lire_borne(self, adresse, n))[1]

depuis_le_reseau = robots_lecteur.LecteurRobots._depuis_le_reseau


def lecture_notee(self, origine):
    resultat = depuis_le_reseau(self, origine)
    lecteur.append((f"{origine}/robots.txt", resultat.statut))
    return resultat


robots_lecteur.LecteurRobots._depuis_le_reseau = lecture_notee


def main() -> int:
    nom_moteur = sys.argv[1]
    sans_cache = sys.argv[2:]  # les options de plus données à `wisp recolte lancer` (`--sans-cache`, `--tout-refaire`)
    SORTIE.mkdir(parents=True, exist_ok=True)
    recette = SORTIE / f"books-{nom_moteur}.yaml"
    recette.write_text(RECETTE.replace("nom: books-toscrape", f"nom: books-{nom_moteur}"), encoding="utf-8")
    code = cli.main(
        ["recolte", "lancer", str(recette), "--moteur", nom_moteur, "--sortie", str(SORTIE / nom_moteur), *sans_cache]
    )
    robots_chrome = [u for u in chrome if u.rstrip("/").endswith("/robots.txt")]
    robots_http = [u for u in http if u.rstrip("/").endswith("/robots.txt")]
    bilan = {
        "moteur": nom_moteur,
        "options": sans_cache,
        "code_de_sortie": code,
        "chrome_requetes": len(chrome),
        "chrome_pages": [u for u in chrome if "/catalogue/" in u or u.endswith("index.html")][:6],
        "chrome_robots_txt": len(robots_chrome),
        "client_http_adresses": len(http),
        "client_http_robots_txt": len(robots_http),
        "lecteur_a_part_lectures_reseau": len(lecteur),
        "lecteur_a_part_detail": lecteur,
    }
    print("BILAN " + json.dumps(bilan, ensure_ascii=False))
    return code


if __name__ == "__main__":
    sys.exit(main())
