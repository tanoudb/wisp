"""Le proxy d'essai de la sortie du transport rapide : il sert la boucle locale et refuse le reste, en notant tout.

Éprouve `proxy_environnement` et le choix des deux transports du cran rapide (`nu` et `empreinte`) : un proxy posé
doit **voir** la requête (le test ne croit pas un compte, il lit ce que le proxy a reçu).

Ce qu'il fait, comme le proxy d'un poste qui n'a le droit de sortir que par lui :
- un hôte de la boucle locale (`127.0.0.1`, `localhost`, `::1`) est **servi** : la requête est recopiée vers
  `hôte:port` (une page locale reste lisible à travers lui) et le chemin servi est noté (`servies`) ;
- tout autre hôte est **refusé** : `403`, sans résolution ni connexion ; le refus est noté (`refuses`) ;
- un tunnel `CONNECT` est refusé de même : il n'y a pas de sortie chiffrée par ce proxy d'essai.

Il ne comprend que HTTP/1.1 en forme absolue (`GET http://hôte/chemin HTTP/1.1`) : c'est la forme qu'un client
derrière un proxy envoie, et la forme qui porte l'hôte demandé.

Usage :

    import outils_proxy_sortie

    with outils_proxy_sortie.ProxyDEssai() as proxy:
        monkeypatch.setenv("HTTP_PROXY", proxy.url)
        ...                                   # le moteur lit
        assert proxy.servies == ["/page"]      # ce que le proxy a vraiment servi
"""

from __future__ import annotations

import http.client
import threading
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

LOCAUX = frozenset({"127.0.0.1", "localhost", "::1"})
REFUS = "<html><body><h1>403</h1><p>refusé par le proxy d'essai</p></body></html>"
# En-têtes qui valent pour une connexion, pas pour une requête : ils ne sont pas recopiés vers l'amont.
HOP_PAR_HOP = frozenset(
    {
        "connection",
        "proxy-connection",
        "keep-alive",
        "proxy-authorization",
        "proxy-authenticate",
        "te",
        "trailer",
        "transfer-encoding",
        "upgrade",
        "content-length",
        "host",
    }
)


@dataclass(frozen=True)
class Refus:
    """Une requête refusée : l'hôte demandé, son port, son chemin et la méthode (pour la dire telle quelle)."""

    hote: str
    chemin: str = ""
    methode: str = "GET"
    port: int | None = None

    def __str__(self) -> str:
        port = f":{self.port}" if self.port else ""
        return f"{self.methode} {self.hote}{port}{self.chemin}"


@dataclass
class ProxyDEssai:
    """Le proxy d'essai : `url` (à poser dans l'environnement), `refuses`, `servies`, `vus` (toute requête reçue)."""

    url: str = ""
    refuses: list[Refus] = field(default_factory=list)
    servies: list[str] = field(default_factory=list)  # les chemins servis, dans l'ordre
    vus: list[str] = field(default_factory=list)  # toute requête reçue (refusée comprise), en forme absolue
    _serveur: ThreadingHTTPServer | None = None
    _fil: threading.Thread | None = None

    def demarrer(self) -> ProxyDEssai:
        proxy = self

        class Gestionnaire(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def do_GET(self) -> None:  # noqa: N802
                proxy._servir(self, "GET")

            def do_POST(self) -> None:  # noqa: N802
                proxy._servir(self, "POST")

            def do_CONNECT(self) -> None:  # noqa: N802
                hote, _, port = self.path.rpartition(":")
                proxy.refuses.append(
                    Refus(hote.strip("[]") or self.path, "", "CONNECT", int(port) if port.isdigit() else None)
                )
                proxy.vus.append(f"CONNECT {self.path}")
                _repondre(self, 403, REFUS.encode("utf-8"))

            def log_message(self, *_args) -> None:  # silence : le journal du test suffit
                pass

        ThreadingHTTPServer.request_queue_size = 16
        self._serveur = ThreadingHTTPServer(("127.0.0.1", 0), Gestionnaire)
        self.url = f"http://127.0.0.1:{self._serveur.server_address[1]}"
        self._fil = threading.Thread(target=self._serveur.serve_forever, daemon=True)
        self._fil.start()
        return self

    def _servir(self, client: BaseHTTPRequestHandler, methode: str) -> None:
        morceaux = urlsplit(client.path)
        if not morceaux.hostname:  # une requête en forme d'origine : un client n'a pas parlé au proxy
            _repondre(client, 400, b"<html><body>400</body></html>")  # corps muet, sans accent : ASCII
            return
        self.vus.append(f"{methode} {client.path}")
        hote = morceaux.hostname.lower()
        port = morceaux.port or (443 if morceaux.scheme == "https" else 80)
        chemin = (morceaux.path or "/") + (f"?{morceaux.query}" if morceaux.query else "")
        if hote not in LOCAUX:
            self.refuses.append(Refus(hote, chemin, methode, morceaux.port))
            _repondre(client, 403, REFUS.encode("utf-8"))
            return
        longueur = int(client.headers.get("Content-Length") or 0)
        corps = client.rfile.read(longueur) if longueur else None
        entetes = {n: v for n, v in client.headers.items() if n.lower() not in HOP_PAR_HOP}
        amont = http.client.HTTPConnection(hote, port, timeout=10)
        try:
            amont.request(methode, chemin, body=corps, headers=entetes)
            reponse = amont.getresponse()
            rendu = reponse.read()
            entetes_amont, statut = dict(reponse.getheaders()), reponse.status
        except OSError as erreur:  # la cible ne répond pas : le proxy le dit, il ne ment pas
            _repondre(client, 502, f"<html><body>502 {erreur}</body></html>".encode())
            return
        finally:
            amont.close()
        self.servies.append(chemin)
        _repondre(client, statut, rendu, entetes_amont)

    def fermer(self) -> None:
        """Arrête le proxy (les refus et les services déjà notés restent lisibles)."""
        if self._serveur is not None:
            self._serveur.shutdown()
            self._serveur.server_close()
            self._serveur = None
        if self._fil is not None:
            self._fil.join(timeout=5)
            self._fil = None

    def __enter__(self) -> ProxyDEssai:
        return self.demarrer()

    def __exit__(self, *_exc) -> None:
        self.fermer()


def _repondre(client: BaseHTTPRequestHandler, statut: int, corps: bytes, entetes: dict[str, str] | None = None) -> None:
    """La réponse du proxy au client : le corps tel quel, et les en-têtes de l'amont qui valent encore."""
    client.send_response(statut)
    for nom, valeur in (entetes or {}).items():
        if nom.lower() in ("location", "content-type"):  # ce qui dit encore quelque chose au client
            client.send_header(nom, valeur)
    client.send_header("Content-Length", str(len(corps)))
    client.end_headers()
    client.wfile.write(corps)
