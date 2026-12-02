"""Un faux serveur « OpenAI » local pour les tests de `recette_llm` : 127.0.0.1, aucune connexion hors de la machine.

    with FauxLLM([reponse_1, reponse_2]) as llm:
        client = ClientOpenAI(llm.point)
        llm.requetes     # les corps JSON reçus, dans l'ordre

Chaque appel à `/v1/chat/completions` rend la réponse écrite suivante (un texte : le contenu du message ; un `dict` :
le message tel quel, par exemple avec `reasoning_content`). Plus de réponse écrite : erreur 500, le test échoue.
"""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any


class FauxLLM:
    def __init__(self, reponses: list[str | dict[str, Any]]) -> None:
        self.reponses = list(reponses)
        self.requetes: list[dict[str, Any]] = []
        self.chemins: list[str] = []
        self._verrou = threading.Lock()
        self._serveur: ThreadingHTTPServer | None = None
        self.port = 0

    @property
    def point(self) -> str:
        return f"http://127.0.0.1:{self.port}/v1"

    def demarrer(self) -> FauxLLM:
        faux = self

        class Gestionnaire(BaseHTTPRequestHandler):
            def do_POST(self) -> None:  # noqa: N802 — nom imposé par http.server
                taille = int(self.headers.get("Content-Length", "0"))
                corps = json.loads(self.rfile.read(taille) or b"{}")
                with faux._verrou:
                    faux.chemins.append(self.path)
                    faux.requetes.append(corps)
                    reponse = faux.reponses.pop(0) if faux.reponses else None
                if reponse is None:
                    statut, donnees = 500, {"error": {"message": "plus de réponse écrite"}}
                else:
                    message = {"role": "assistant", "content": reponse} if isinstance(reponse, str) else reponse
                    statut = 200
                    donnees = {
                        "choices": [{"index": 0, "message": message, "finish_reason": "stop"}],
                        "usage": {"prompt_tokens": 10, "completion_tokens": 20, "total_tokens": 30},
                    }
                octets = json.dumps(donnees).encode("utf-8")
                self.send_response(statut)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(octets)))
                self.end_headers()
                self.wfile.write(octets)

            def log_message(self, *_args: Any) -> None:
                pass

        self._serveur = ThreadingHTTPServer(("127.0.0.1", 0), Gestionnaire)
        self._serveur.daemon_threads = True
        self.port = self._serveur.server_address[1]
        threading.Thread(target=self._serveur.serve_forever, name="faux-llm", daemon=True).start()
        return self

    def arreter(self) -> None:
        if self._serveur is not None:
            self._serveur.shutdown()
            self._serveur.server_close()
            self._serveur = None

    def __enter__(self) -> FauxLLM:
        return self.demarrer()

    def __exit__(self, *_exc: object) -> None:
        self.arreter()
