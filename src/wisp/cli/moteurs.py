"""Le moteur d'une commande : le client HTTP, Chrome ou `auto`, son lecteur de robots.txt et l'identité d'une passe.

`construire_moteur` ne touche pas au réseau (rien n'est lancé avant `ouvrir()`) : `--identite` refusé avec le moteur
HTTP et nom invalide (`_controler_identite`), `MoteurNavigateur` pour `navigateur`, l'escalade pour `auto`, le client
rapide prêté par `wisp "<demande>"` (`rapide.MoteurPrete`). `identite_de_la_passe` relit l'identité persistante
gardée dans l'état d'une passe : une reprise est le même visiteur. `_lecteur_de_la_ligne` donne le lecteur de
robots.txt d'une commande qui n'ouvre pas de passe (profil, essai, brouillon), selon `--proxy-robots`,
`--user-agent-robots`, `--cafile` et `--sans-cache` (`wisp.robots_lecteur`).
"""

from __future__ import annotations

import argparse
import os
from collections.abc import Callable
from typing import Any

from ..escalade import moteur_auto_de
from ..identite import verifier_nom as verifier_nom_identite
from ..navigateur import MoteurNavigateur
from ..parcours import (
    Moteur,
    RefusParcours,
    lecteur_de_recette,
)
from ..proxy_identite import ProxyInvalide
from ..rapide import MoteurRapide
from ..recettes import Recette
from ..reglage_defis import ReglageDefis, defis_effectifs
from ..reglages import Reglages
from ..robots_lecteur import LecteurRobots, refuser_proxy_d_identite
from .commun import MOTEURS


def _controler_identite(nom_moteur: str, identite: str | None) -> None:
    """`--identite` ne va qu'avec un moteur à navigateur, et son nom doit être valide : sinon un refus (code 2)."""
    if identite is None:
        return
    if nom_moteur == "http":
        raise RefusParcours("--identite ne va pas avec le moteur http : un client HTTP n'a pas de profil de navigateur")
    try:
        verifier_nom_identite(identite)
    except ValueError as erreur:
        raise RefusParcours(str(erreur)) from erreur


def construire_moteur(
    nom: str,
    recette: Recette,
    reglages: Reglages,
    identite: str | None = None,
    defis: ReglageDefis | None = None,
    rapide_prete: Any | None = None,
) -> Moteur:
    """Le moteur de la passe (rien n'est lancé avant `ouvrir()`). `defis` : l'option des défis, sinon celle de la
    recette ; le moteur `http` n'a pas de défi à résoudre. `rapide_prete` : le moteur rapide d'une commande, prêté
    (`rapide.MoteurPrete`) : le moteur `http` et le cran rapide de `auto` le prennent au lieu d'en ouvrir un."""
    if nom not in MOTEURS:
        raise RefusParcours(f"moteur inconnu : « {nom} » (disponibles : {', '.join(MOTEURS)})")
    _controler_identite(nom, identite)
    defis = defis or defis_effectifs(recette)
    if nom == "navigateur":
        return MoteurNavigateur.depuis(recette, reglages, identite=identite, resoudre_defis=defis.resoudre)
    if nom == "auto":
        return moteur_auto_de(recette, reglages, identite, defis=defis, rapide_prete=rapide_prete)
    if rapide_prete is not None:
        rapide_prete.regler_transport(recette.transport)
        return rapide_prete
    return MoteurRapide(
        reglages.hotes_autorises,
        tuple(recette.hotes),
        cafile=reglages.cafile or recette.cafile,
        transport=recette.transport,
    )


def identite_de_la_passe(passe: dict[str, Any]) -> str | None:
    """L'identité persistante dont la passe s'est servie (gardée dans la description du moteur au lancement), ou None :
    une reprise doit être le même visiteur, pas un nouveau."""
    moteur = passe.get("moteur") or {}
    return (
        (moteur.get("options") or {}).get("identite")
        or (moteur.get("configuration") or {}).get("identite")
        or moteur.get("identite_demandee")
    )


def _lecteur_de_la_ligne(
    args: argparse.Namespace,
    recette: Recette,
    *,
    session: Callable[[], Any] | None = None,
    compteur: Any | None = None,
) -> LecteurRobots:
    """Le lecteur de robots.txt d'une commande qui n'ouvre pas de passe (profil, essai, brouillon). Refus (code 2) si
    son proxy est celui d'une identité ou de `WISP_PROXY`."""
    proxy = getattr(args, "proxy_robots", None)
    try:
        refuser_proxy_d_identite(proxy or recette.robots.proxy, [os.environ.get("WISP_PROXY")])
        return lecteur_de_recette(
            recette,
            cafile=getattr(args, "cafile", None),
            proxy=proxy,
            user_agent=getattr(args, "user_agent_robots", None),
            sans_cache=getattr(args, "sans_cache", False),
            session=session,
            compteur=compteur,
        )
    except (ProxyInvalide, ValueError) as erreur:
        raise RefusParcours(str(erreur)) from None
