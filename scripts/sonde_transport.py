"""Sonde du transport : même série d'adresses lue par plusieurs clients HTTP, durée médiane et pire attente de chacun.

Sert à chercher la cause des arrêts de plusieurs secondes de `curl_cffi` (empreinte Chrome). Sites : ceux du banc
d'entraînement seulement.

    uv run python scripts/sonde_transport.py --pages 60
"""

from __future__ import annotations

import argparse
import asyncio
import statistics
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor

BASE = "https://books.toscrape.com/catalogue/page-{}.html"


def _bilan(nom: str, durees: list[float], total: float) -> None:
    durees = sorted(durees)
    p95 = durees[max(int(len(durees) * 0.95) - 1, 0)]
    print(
        f"{nom:42s} total {total:5.2f} s  {len(durees) / total:5.1f} p/s  "
        f"médiane {statistics.median(durees) * 1000:5.0f} ms  p95 {p95 * 1000:5.0f} ms  max {durees[-1] * 1000:6.0f} ms"
    )


def curl_fils(adresses: list[str], fils: int, **options: object) -> tuple[list[float], float]:
    from curl_cffi import requests

    sessions: dict[int, object] = {}

    def lire(adresse: str) -> float:
        cle = threading.get_ident()
        if cle not in sessions:
            sessions[cle] = requests.Session(**options)
        d = time.perf_counter()
        sessions[cle].get(adresse, timeout=30)  # type: ignore[attr-defined]
        return time.perf_counter() - d

    t0 = time.perf_counter()
    with ThreadPoolExecutor(fils) as pool:
        durees = list(pool.map(lire, adresses))
    return durees, time.perf_counter() - t0


def curl_async(adresses: list[str], clients: int, **options: object) -> tuple[list[float], float]:
    from curl_cffi import requests

    async def principal() -> tuple[list[float], float]:
        sem = asyncio.Semaphore(clients)
        async with requests.AsyncSession(max_clients=clients, **options) as session:

            async def lire(adresse: str) -> float:
                async with sem:
                    d = time.perf_counter()
                    await session.get(adresse, timeout=30)
                    return time.perf_counter() - d

            t0 = time.perf_counter()
            durees = await asyncio.gather(*(lire(a) for a in adresses))
            return list(durees), time.perf_counter() - t0

    return asyncio.run(principal())


def httpx_async(adresses: list[str], clients: int) -> tuple[list[float], float]:
    import httpx

    async def principal() -> tuple[list[float], float]:
        sem = asyncio.Semaphore(clients)
        limites = httpx.Limits(max_connections=clients, max_keepalive_connections=clients)
        async with httpx.AsyncClient(limits=limites, timeout=30) as client:

            async def lire(adresse: str) -> float:
                async with sem:
                    d = time.perf_counter()
                    await client.get(adresse)
                    return time.perf_counter() - d

            t0 = time.perf_counter()
            durees = await asyncio.gather(*(lire(a) for a in adresses))
            return list(durees), time.perf_counter() - t0

    return asyncio.run(principal())


def main() -> None:
    from wisp.rapide import options_de_connexion

    parser = argparse.ArgumentParser()
    parser.add_argument("--pages", type=int, default=60)
    parser.add_argument("--fils", type=int, default=8)
    args = parser.parse_args()
    adresses = [BASE.format(i % 50 + 1) for i in range(args.pages)]
    n = args.fils
    essais: list[tuple[str, Callable[[], tuple[list[float], float]]]] = [
        ("httpx asynchrone (HTTP/1.1)", lambda: httpx_async(adresses, n)),
        ("curl_cffi, fils, empreinte chrome", lambda: curl_fils(adresses, n, impersonate="chrome")),
        (
            "curl_cffi, fils, chrome + options de Wisp",
            lambda: curl_fils(adresses, n, impersonate="chrome", curl_options=options_de_connexion()),
        ),
        (
            "curl_cffi, fils, chrome + options de Wisp, HTTP/1.1",
            lambda: curl_fils(adresses, n, impersonate="chrome", curl_options=options_de_connexion(), http_version="v1"),
        ),
        ("curl_cffi, fils, sans empreinte", lambda: curl_fils(adresses, n)),
        ("curl_cffi, asynchrone, empreinte chrome", lambda: curl_async(adresses, n, impersonate="chrome")),
        ("curl_cffi, asynchrone, sans empreinte", lambda: curl_async(adresses, n)),
        (
            "curl_cffi, fils, chrome, HTTP/1.1",
            lambda: curl_fils(adresses, n, impersonate="chrome", http_version="v1"),
        ),
    ]
    for nom, essai in essais:
        durees, total = essai()
        _bilan(nom, durees, total)


if __name__ == "__main__":
    main()
