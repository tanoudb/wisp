"""Profil de durée d'une commande `wisp "<demande>" <adresse>` : où part le temps ?

Mesure, pour une commande lancée en entier : le temps total, le temps passé à dormir (pauses de rythme, reprises), le
nombre et la durée des requêtes HTTP (par phase : profil et essai, puis récolte), les lancements de Chrome, les
adresses lues plus d'une fois. Sites : ceux de `scripts/banc_sites_reels.py` (entraînement seulement).

    uv run python scripts/profil_vitesse.py books-toscrape-fiches --pages-max 6
"""

from __future__ import annotations

import collections
import contextlib
import io
import sys
import threading
import time
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))

from banc_sites_reels import AUTORISATION, SITES  # noqa: E402


def profiler(nom: str, pages_max: int | None, sortie: Path, options: list[str]) -> dict[str, object]:
    from curl_cffi import requests as http

    from wisp import cli

    site = next(s for s in SITES if nom in s.nom)
    requetes: list[tuple[float, float, str]] = []  # (début relatif, durée, adresse)
    pauses: list[tuple[float, float]] = []
    lancements: list[float] = []
    verrou = threading.Lock()
    t0 = time.perf_counter()

    vrai_dormir = time.sleep

    def dormir(s: float) -> None:
        d = time.perf_counter()
        vrai_dormir(s)
        with verrou:
            pauses.append((d - t0, time.perf_counter() - d))

    vraie_requete = http.Session.request

    def requete(self, *a, **k):  # type: ignore[no-untyped-def]
        d = time.perf_counter()
        try:
            return vraie_requete(self, *a, **k)
        finally:
            with verrou:
                requetes.append((d - t0, time.perf_counter() - d, str(a[1] if len(a) > 1 else k.get("url"))))

    from wisp import rythme as module_rythme

    vraie_attente = module_rythme.Cadence.attendre

    def attendre(self, *a, **k):  # type: ignore[no-untyped-def]
        d = time.perf_counter()
        duree = vraie_attente(self, *a, **k)
        if duree:
            with verrou:
                pauses.append((d - t0, duree))
        return duree

    module_rythme.Cadence.attendre = attendre  # type: ignore[method-assign]
    time.sleep = dormir  # type: ignore[assignment]
    http.Session.request = requete  # type: ignore[assignment,method-assign]
    try:
        from playwright import sync_api

        vrai_lancer = sync_api.BrowserType.launch

        def lancer(self, *a, **k):  # type: ignore[no-untyped-def]
            lancements.append(time.perf_counter() - t0)
            return vrai_lancer(self, *a, **k)

        sync_api.BrowserType.launch = lancer  # type: ignore[method-assign]
    except Exception:  # noqa: BLE001
        pass
    tampon = io.StringIO()
    ligne = [
        site.demande,
        site.adresse,
        "--sortie",
        str(sortie),
        "--autorisation",
        AUTORISATION,
        "--sans-memoire",  # jamais la mémoire des méthodes de l'utilisateur
        *site.options,
        *options,
    ]
    if pages_max is not None:
        ligne += ["--pages-max", str(pages_max)]
    with contextlib.redirect_stdout(tampon), contextlib.redirect_stderr(tampon):
        code = cli.main(ligne)
    total = time.perf_counter() - t0
    time.sleep = vrai_dormir  # type: ignore[assignment]
    module_rythme.Cadence.attendre = vraie_attente  # type: ignore[method-assign]
    sortie_texte = tampon.getvalue()
    # Phase : l'essai se termine à la ligne « [5/6] Recette » ; on la situe par la première requête de la récolte
    # (premier `robots.txt` ou page après l'essai) : approximation par l'ordre, donnée par le nombre de requêtes.
    lues = collections.Counter(u for _, _, u in requetes)
    doubles = {u: n for u, n in lues.items() if n > 1}
    return {
        "site": site.nom,
        "code": code,
        "total_s": round(total, 1),
        "requetes": len(requetes),
        "requetes_s": round(sum(d for _, d, _ in requetes), 1),
        "pause_s": round(sum(d for _, d in pauses), 1),
        "pauses": len(pauses),
        "chrome": len(lancements),
        "adresses_relues": len(doubles),
        "relues_exemples": list(doubles)[:5],
        "sortie": sortie_texte,
    }


def main(argv: list[str]) -> int:
    nom = argv[0]
    pages_max = int(argv[argv.index("--pages-max") + 1]) if "--pages-max" in argv else None
    dossier = RACINE / "outputs" / "profil-vitesse" / f"{nom}-{int(time.time())}"
    options = [a for a in argv[1:] if a not in ("--pages-max", str(pages_max))]
    resultat = profiler(nom, pages_max, dossier, options)
    texte = str(resultat.pop("sortie"))
    for cle, valeur in resultat.items():
        print(f"{cle:>16} : {valeur}")
    print("--- sortie de la commande (extrait) ---")
    print("\n".join(texte.splitlines()[:14]))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
