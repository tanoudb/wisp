"""Sonde des phases d'une requête `curl_cffi` (poignée libcurl directe) : où passent les secondes d'un arrêt
(résolution, connexion, TLS, premier octet, transfert). Sites : ceux du banc d'entraînement seulement.

    uv run python scripts/sonde_curl_phases.py --pages 40 --fils 8 --empreinte chrome
    uv run python scripts/sonde_curl_phases.py --pages 40 --fils 8 --sans-empreinte --http 1
"""

from __future__ import annotations

import argparse
import socket
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO

BASE = "https://books.toscrape.com/catalogue/page-{}.html"


def main() -> None:
    from curl_cffi import Curl, CurlInfo, CurlOpt

    parser = argparse.ArgumentParser()
    parser.add_argument("--pages", type=int, default=40)
    parser.add_argument("--fils", type=int, default=8)
    parser.add_argument("--empreinte", default="chrome")
    parser.add_argument("--sans-empreinte", action="store_true")
    parser.add_argument("--http", choices=("1", "2"), default=None)
    parser.add_argument("--ipv4", action="store_true")
    parser.add_argument("--une-poignee-par-requete", action="store_true")
    parser.add_argument("--epingler", action="store_true", help="résoudre l'hôte une fois, avant la rafale")
    args = parser.parse_args()
    ip = socket.getaddrinfo("books.toscrape.com", 443, socket.AF_INET)[0][4][0] if args.epingler else ""
    adresses = [BASE.format(i % 50 + 1) for i in range(args.pages)]
    poignees: dict[int, Curl] = {}
    lignes: list[tuple[float, ...]] = []
    verrou = threading.Lock()

    def lire(adresse: str) -> None:
        cle = threading.get_ident()
        c = None if args.une_poignee_par_requete else poignees.get(cle)
        if c is None:
            c = Curl()
            if not args.une_poignee_par_requete:
                poignees[cle] = c
        else:
            c.reset()
        corps = BytesIO()
        c.setopt(CurlOpt.URL, adresse.encode())
        c.setopt(CurlOpt.WRITEDATA, corps)
        c.setopt(CurlOpt.TIMEOUT, 30)
        if not args.sans_empreinte:
            c.impersonate(args.empreinte)
        if args.http == "1":
            c.setopt(CurlOpt.HTTP_VERSION, 2)  # CURL_HTTP_VERSION_1_1
        elif args.http == "2":
            c.setopt(CurlOpt.HTTP_VERSION, 3)  # CURL_HTTP_VERSION_2_0
        if args.ipv4:
            c.setopt(CurlOpt.IPRESOLVE, 1)
        if args.epingler:
            c.setopt(CurlOpt.RESOLVE, [f"books.toscrape.com:443:{ip}".encode()])
        d = time.perf_counter()
        c.perform()
        total = time.perf_counter() - d
        infos = [
            c.getinfo(i)
            for i in (
                CurlInfo.NAMELOOKUP_TIME,
                CurlInfo.CONNECT_TIME,
                CurlInfo.APPCONNECT_TIME,
                CurlInfo.STARTTRANSFER_TIME,
                CurlInfo.TOTAL_TIME,
                CurlInfo.NUM_CONNECTS,
            )
        ]
        if args.une_poignee_par_requete:
            c.close()
        with verrou:
            lignes.append((total, *infos))  # type: ignore[arg-type]

    t0 = time.perf_counter()
    with ThreadPoolExecutor(args.fils) as pool:
        list(pool.map(lire, adresses))
    print(f"{vars(args)} : total {time.perf_counter() - t0:.2f} s pour {args.pages} pages")
    print("   total      dns connexion      tls 1er octet curl-total nouvelles")
    for ligne in sorted(lignes, reverse=True)[:6]:
        print("  ".join(f"{v:8.3f}" for v in ligne))


if __name__ == "__main__":
    main()
