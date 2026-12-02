"""Un faux lecteur de robots.txt pour les tests qui ont un faux moteur à plusieurs hôtes : il répond à la place du
réseau, et enregistre ce qu'il a lu (le faux moteur, lui, ne reçoit jamais de demande de robots.txt)."""

from __future__ import annotations

from pathlib import Path

import httpx

from wisp.robots_lecteur import LecteurRobots


def lecteur_factice(
    hotes: list[str],
    textes: dict[str, str | None],
    dossier: Path,
    lues: list[str] | None = None,
    **options,
) -> LecteurRobots:
    """`textes` : le robots.txt de chaque hôte (None ou absent : 404). `lues` reçoit l'URL de chaque lecture réseau."""

    def repondre(requete: httpx.Request) -> httpx.Response:
        if lues is not None:
            lues.append(str(requete.url))
        texte = textes.get(requete.url.host)
        return httpx.Response(404 if texte is None else 200, text=texte or "")

    return LecteurRobots(hotes, dossier=dossier / "cache-robots", transport=httpx.MockTransport(repondre), **options)
