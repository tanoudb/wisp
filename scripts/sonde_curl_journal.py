"""Sonde : le journal horodaté de libcurl pour une rafale de lectures par 8 fils (une `Session` par fil). Montre quelle
étape retient chaque requête qui dépasse une seconde. Sites : ceux du banc d'entraînement seulement.

    uv run python scripts/sonde_curl_journal.py --pages 24
"""

from __future__ import annotations

import argparse
import socket
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any

BASE = "https://books.toscrape.com/catalogue/page-{}.html"


def main() -> None:
    from curl_cffi import CurlOpt, requests

    parser = argparse.ArgumentParser()
    parser.add_argument("--pages", type=int, default=24)
    parser.add_argument("--fils", type=int, default=8)
    parser.add_argument("--option", action="append", default=[], help="option de Session : nom=valeur")
    parser.add_argument("--seuil", type=float, default=1.0, help="durée à partir de laquelle on montre le journal")
    parser.add_argument("--epingler", action="store_true", help="résoudre l'hôte une fois (CURLOPT_RESOLVE)")
    parser.add_argument("--ech", default=None, help="valeur de CURLOPT_ECH (false, grease, …)")
    args = parser.parse_args()
    ip = socket.getaddrinfo("books.toscrape.com", 443, socket.AF_INET)[0][4][0]
    options: dict[str, Any] = {"impersonate": "chrome"}
    for o in args.option:
        nom, valeur = o.split("=", 1)
        options[nom] = {"true": True, "false": False}.get(valeur.lower(), valeur)
    adresses = [BASE.format(i % 50 + 1) for i in range(args.pages)]
    local = threading.local()
    journaux: dict[int, list[tuple[float, str]]] = {}
    lents: list[tuple[float, int, str]] = []
    verrou = threading.Lock()

    def ecouter(type_info: int, donnees: bytes) -> int:
        if type_info == 0:  # texte d'information de libcurl
            journaux.setdefault(threading.get_ident(), []).append(
                (time.perf_counter(), donnees.decode("utf-8", "replace").strip())
            )
        return 0

    def lire(adresse: str) -> None:
        if not hasattr(local, "session"):
            curl_options: dict[Any, Any] = {CurlOpt.VERBOSE: 1, CurlOpt.DEBUGFUNCTION: ecouter}
            if args.epingler:
                curl_options[CurlOpt.RESOLVE] = [f"books.toscrape.com:443:{ip}".encode()]
            if args.ech:
                curl_options[CurlOpt.ECH] = args.ech.encode()
            local.session = requests.Session(curl_options=curl_options, **options)
        cle = threading.get_ident()
        journaux[cle] = []
        d = time.perf_counter()
        local.session.get(adresse, timeout=30)
        total = time.perf_counter() - d
        if total >= args.seuil:
            with verrou:
                lents.append((total, cle, adresse))
                journaux[cle] = [(t - d, texte) for t, texte in journaux[cle]]

    t0 = time.perf_counter()
    with ThreadPoolExecutor(args.fils) as pool:
        list(pool.map(lire, adresses))
    print(
        f"{options} : total {time.perf_counter() - t0:.2f} s pour {args.pages} pages, {len(lents)} lecture(s) lente(s)"
    )
    for total, cle, adresse in sorted(lents, reverse=True)[:2]:
        print(f"--- {adresse} : {total:.2f} s")
        for t, texte in journaux[cle]:
            if not texte.startswith(("*   CAfile", "* Cipher", "* ALPS")):
                print(f"  {t:7.3f}  {texte[:110]}")


if __name__ == "__main__":
    main()
