"""Sonde : l'empreinte de Chrome avec le cache DNS partagé entre les poignées (`CurlShare`) ou l'hôte épinglé
(`CURLOPT_RESOLVE`), contre la session ordinaire. Sites : ceux du banc d'entraînement seulement.

    uv run python scripts/sonde_curl_partage.py --pages 60 --repetitions 3
"""

from __future__ import annotations

import argparse
import socket
import statistics
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import Any

EN_SERIE: dict[str, Any] = {"actif": False, "verrou": threading.Lock()}
HOTE = "books.toscrape.com"
BASE = f"https://{HOTE}/catalogue/page-{{}}.html"


def passe(adresses: list[str], fils: int, fabrique: Callable[[], dict[str, Any]], par_requete: dict[str, Any]) -> float:
    from curl_cffi import requests

    sessions: dict[int, Any] = {}
    options = fabrique()

    def lire(adresse: str) -> float:
        cle = threading.get_ident()
        d = time.perf_counter()
        if cle not in sessions:
            sessions[cle] = requests.Session(impersonate="chrome", **options)
            if EN_SERIE.get("actif"):
                with EN_SERIE["verrou"]:  # une seule connexion se monte à la fois (résolution, TLS)
                    sessions[cle].get(adresse, timeout=30, **par_requete)
                return time.perf_counter() - d
        sessions[cle].get(adresse, timeout=30, **par_requete)
        return time.perf_counter() - d

    t0 = time.perf_counter()
    with ThreadPoolExecutor(fils) as pool:
        durees = list(pool.map(lire, adresses))
    total = time.perf_counter() - t0
    for s in sessions.values():
        s.close()
    print(
        f"    total {total:5.2f} s  médiane {statistics.median(durees) * 1000:5.0f} ms  max {max(durees) * 1000:6.0f} ms"
    )
    return total


def main() -> None:
    from curl_cffi import CurlOpt
    from curl_cffi.curl import CurlShare

    parser = argparse.ArgumentParser()
    parser.add_argument("--pages", type=int, default=60)
    parser.add_argument("--fils", type=int, default=8)
    parser.add_argument("--repetitions", type=int, default=3)
    args = parser.parse_args()
    adresses = [BASE.format(i % 50 + 1) for i in range(args.pages)]
    ips = sorted({a[4][0] for a in socket.getaddrinfo(HOTE, 443, socket.AF_INET)})
    epingle = {"curl_options": {CurlOpt.RESOLVE: [f"{HOTE}:443:{','.join(ips)}".encode()]}}
    cas: list[tuple[str, Callable[[], dict[str, Any]], dict[str, Any]]] = [
        ("session ordinaire", dict, {}),
        ("DNS partagé (CurlShare)", lambda: {"curl_share": CurlShare(dns=True, ssl_session=True)}, {}),
        ("hôte épinglé (RESOLVE)", lambda: epingle, {}),
        ("connexions en série", dict, {}),
        ("ECH en GREASE", lambda: {"curl_options": {CurlOpt.ECH: b"grease"}}, {}),
        (
            "hôte épinglé + ECH en GREASE",
            lambda: {"curl_options": {**epingle["curl_options"], CurlOpt.ECH: b"grease"}},
            {},
        ),
        ("ECH coupé", lambda: {"curl_options": {CurlOpt.ECH: b"false"}}, {}),
        ("hôte épinglé + ECH coupé", lambda: {"curl_options": {**epingle["curl_options"], CurlOpt.ECH: b"false"}}, {}),
    ]
    for nom, fabrique, par_requete in cas:
        EN_SERIE["actif"] = nom.startswith("connexions en série")
        print(nom)
        for _ in range(args.repetitions):
            passe(adresses, args.fils, fabrique, par_requete)


if __name__ == "__main__":
    main()
