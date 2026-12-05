"""Sonde : le ClientHello (TLS) que `curl_cffi` envoie, lu par un petit serveur local qui ne répond pas. Compare l'empreinte
de la session ordinaire et celle d'une session aux options de connexion de Wisp (`rapide.options_de_connexion`) : les
extensions TLS, leur ordre et leurs valeurs doivent être identiques. Aucune adresse extérieure.

    uv run python scripts/sonde_clienthello.py
"""

from __future__ import annotations

import socket
import threading
from typing import Any


TAILLES_ECH: list[int] = []  # la taille de l'extension ECH (GREASE) de chaque ClientHello lu


def _extensions(hello: bytes) -> list[int]:
    """Les types d'extension d'un ClientHello (enregistrement TLS), dans l'ordre où ils sont envoyés."""
    corps = hello[5:]  # enregistrement
    position = 4 + 2 + 32  # en-tête de poignée de main, version, aléa
    position += 1 + corps[position]  # identifiant de session
    position += 2 + int.from_bytes(corps[position : position + 2], "big")  # suites de chiffrement
    position += 1 + corps[position]  # méthodes de compression
    fin = position + 2 + int.from_bytes(corps[position : position + 2], "big")
    position += 2
    types: list[int] = []
    while position + 4 <= fin:
        types.append(int.from_bytes(corps[position : position + 2], "big"))
        taille = int.from_bytes(corps[position + 2 : position + 4], "big")
        if types[-1] == 0xFE0D:
            TAILLES_ECH.append(taille)
        position += 4 + taille
    return types


def _hello_recu(options_session: dict[str, Any]) -> bytes:
    from curl_cffi import requests

    ecoute = socket.socket()
    ecoute.bind(("127.0.0.1", 0))
    ecoute.listen(1)
    port = ecoute.getsockname()[1]
    recu: list[bytes] = []

    def servir() -> None:
        connexion, _ = ecoute.accept()
        recu.append(connexion.recv(4096))
        connexion.close()

    fil = threading.Thread(target=servir, daemon=True)
    fil.start()
    try:
        with requests.Session(impersonate="chrome", verify=False, **options_session) as session:
            session.get(f"https://localhost:{port}/", timeout=3)
    except Exception:  # noqa: BLE001 — le serveur ferme sans répondre : l'erreur attendue
        pass
    fil.join(3)
    ecoute.close()
    return recu[0] if recu else b""


def main() -> None:
    from wisp.rapide import options_de_connexion

    def sans_grease(types: list[int]) -> list[int]:
        """Chrome mélange l'ordre des extensions à chaque connexion et y glisse des valeurs GREASE (0x?a?a) : on compare
        l'ensemble des extensions réelles."""
        return sorted(t for t in types if t & 0x0F0F != 0x0A0A)

    ordinaire = sans_grease(_extensions(_hello_recu({})))
    wisp = sans_grease(_extensions(_hello_recu({"curl_options": options_de_connexion()})))
    print("ordinaire :", ordinaire)
    print("wisp      :", wisp)
    print("identiques" if ordinaire == wisp else "DIFFÉRENTES")
    print("taille de l'extension ECH (ordinaire, wisp) :", TAILLES_ECH)


if __name__ == "__main__":
    main()
