"""Sonde : les phases (DNS, connexion, TLS, premier octet) de chaque requête d'une `Session` curl_cffi lue par 8 fils.
Sites : ceux du banc d'entraînement seulement.

    uv run python scripts/sonde_curl_session.py --pages 40
"""

from __future__ import annotations

import argparse
import socket
import threading
import time
from concurrent.futures import ThreadPoolExecutor

BASE = "https://books.toscrape.com/catalogue/page-{}.html"


def main() -> None:
    from curl_cffi import CurlInfo, CurlOpt, requests

    parser = argparse.ArgumentParser()
    parser.add_argument("--pages", type=int, default=40)
    parser.add_argument("--fils", type=int, default=8)
    parser.add_argument("--option", action="append", default=[], help="option de Session : nom=valeur")
    parser.add_argument("--epingler", action="store_true", help="résoudre l'hôte une fois (CURLOPT_RESOLVE)")
    args = parser.parse_args()
    options: dict[str, object] = {"impersonate": "chrome"}
    if args.epingler:
        ips = sorted({a[4][0] for a in socket.getaddrinfo("books.toscrape.com", 443, socket.AF_INET)})
        options["curl_options"] = {CurlOpt.RESOLVE: [f"books.toscrape.com:443:{','.join(ips)}".encode()]}
    for o in args.option:
        nom, valeur = o.split("=", 1)
        options[nom] = {"true": True, "false": False}.get(valeur.lower(), valeur)
    adresses = [BASE.format(i % 50 + 1) for i in range(args.pages)]
    sessions: dict[int, requests.Session] = {}
    lignes: list[tuple[float, ...]] = []
    verrou = threading.Lock()

    def lire(adresse: str) -> None:
        cle = threading.get_ident()
        if cle not in sessions:
            sessions[cle] = requests.Session(**options)  # type: ignore[arg-type]
        s = sessions[cle]
        d = time.perf_counter()
        r = s.get(adresse, timeout=30)
        total = time.perf_counter() - d
        c = s.curl
        phases = [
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
        with verrou:
            lignes.append((total, r.http_version, *phases))  # type: ignore[arg-type]

    t0 = time.perf_counter()
    with ThreadPoolExecutor(args.fils) as pool:
        list(pool.map(lire, adresses))
    print(f"{options} : total {time.perf_counter() - t0:.2f} s pour {args.pages} pages")
    print("   total   http      dns connexion      tls 1er octet curl-total nouvelles")
    for ligne in sorted(lignes, reverse=True)[:5]:
        print("  ".join(f"{v:8.3f}" for v in ligne))


if __name__ == "__main__":
    main()
