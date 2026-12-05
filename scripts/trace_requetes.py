"""Trace d'une commande : chaque requête réellement envoyée au site (instant, durée, statut, adresse) et chaque attente
du Crawl-delay. Sert à compter le minimum imposé par robots.txt et à voir ce qui le dépasse. Sites : ceux de
`scripts/banc_sites_reels.py` (entraînement seulement).

    uv run python scripts/trace_requetes.py web-scraping-dev-produits --pages-max 12
"""

from __future__ import annotations

import argparse
import contextlib
import io
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from banc_sites_reels import AUTORISATION, RYTHME_BANC, SITES  # noqa: E402


def main() -> None:
    from wisp import cli
    from wisp.rapide import MoteurRapide

    parser = argparse.ArgumentParser()
    parser.add_argument("site")
    parser.add_argument("--pages-max", type=int, default=None)
    args = parser.parse_args()
    site = next(s for s in SITES if args.site in s.nom)
    debut = time.perf_counter()
    lignes: list[str] = []
    vrai = MoteurRapide._envoyer

    def espion(self, adresse, conditionnel, corps_post):  # type: ignore[no-untyped-def]
        t = time.perf_counter() - debut
        reponse = vrai(self, adresse, conditionnel, corps_post)
        lignes.append(f"{t:6.1f} s  +{reponse.duree_ms / 1000:4.2f} s  {reponse.statut}  {adresse}")
        return reponse

    MoteurRapide._envoyer = espion  # type: ignore[method-assign]
    sortie = Path("outputs") / "trace" / f"{site.nom}-{int(time.time())}"
    tampon = io.StringIO()
    options = ["--pages-max", str(args.pages_max)] if args.pages_max else []
    with contextlib.redirect_stdout(tampon), contextlib.redirect_stderr(tampon):
        code = cli.main(
            [site.demande, site.adresse, "--sortie", str(sortie), "--autorisation", AUTORISATION,
             "--rythme", RYTHME_BANC, *options, *site.options]
        )  # fmt: skip
    total = time.perf_counter() - debut
    print(f"{site.nom} : code {code}, {total:.1f} s, {len(lignes)} requêtes")
    print("\n".join(lignes))
    for ligne in tampon.getvalue().splitlines():
        if ligne.startswith(("Requêtes", "Durée par étape", "Temps")):
            print(ligne)


if __name__ == "__main__":
    main()
