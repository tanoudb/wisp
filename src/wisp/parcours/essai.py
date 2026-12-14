"""L'essai d'une page (`essayer`, `Essai`, `type_de_page`) et le lecteur de robots.txt d'une recette
(`lecteur_de_recette`) : rien n'est écrit, aucune file.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..recettes import (
    Recette,
    Resultat,
    chemin_et_parametres,
    extraire,
)
from ..reglages import charger
from ..robots import phrase_non_lu
from ..robots_lecteur import LecteurRobots
from ._base import Moteur, RefusParcours
from .options import _chemin_et_requete


@dataclass
class Essai:
    """Une page lue pour voir : rien n'est écrit, aucune file."""

    adresse: str
    type: str
    statut: int | None
    adresse_finale: str
    resultat: Resultat | None  # None : statut hors 2xx, rien n'a été lu


def type_de_page(recette: Recette, adresse: str) -> str:
    """Le premier type de page dont le motif `url` correspond à l'adresse."""
    cible = chemin_et_parametres(adresse, recette.parametres_ignores)
    for nom, page in recette.pages.items():
        if re.search(page.url, cible):  # regex-recette
            return nom
    raise RefusParcours(
        f"aucun type de page de la recette « {recette.nom} » ne correspond à {cible} (`--type` pour en imposer un)"
    )


def lecteur_de_recette(
    recette: Recette,
    *,
    cafile: str | Path | None = None,
    proxy: str | None = None,
    user_agent: str | None = None,
    sans_cache: bool = False,
    alerte: Callable[[str], None] | None = None,
    session: Callable[[], Any] | None = None,
    compteur: Any | None = None,
) -> LecteurRobots:
    """Le lecteur de robots.txt d'une recette : ses hôtes, son en-tête `User-Agent` (`user_agent`, sinon
    `robots.user_agent`, sinon celui de httpx), son cache (`robots.cache_h`) et sa sortie (`proxy`, sinon
    `robots.proxy`, sinon direct). Le seul moyen de lire un robots.txt hors du parcours. `session` : la session de la
    commande, pour lire sur la même connexion que les pages (sans proxy). `cafile` : le magasin de CA de la
    vérification TLS (sinon `cafile` de la recette, sinon `WISP_CAFILE`, sinon celui du venv) ; la vérification
    n'est jamais coupée (voir `magasins.py`)."""
    r = recette.robots
    return LecteurRobots(
        recette.hotes,
        charger().hotes_autorises,
        agent=r.agent,
        user_agent=user_agent or r.user_agent,
        proxy=proxy or r.proxy,
        cache_h=r.cache_h,
        sans_cache=sans_cache,
        cafile=cafile or recette.cafile,
        alerte=alerte,
        session=session,
        compteur=compteur,
    )


def essayer(
    recette: Recette,
    moteur: Moteur | None,
    adresse: str,
    *,
    type_page: str | None = None,
    tranche: Mapping[str, str] | None = None,
    respecter_robots: bool = False,
    html: str | None = None,
    lecteur_robots: LecteurRobots | None = None,
) -> Essai:
    """Lit UNE page (par le moteur, ou le `html` donné) et rend ce que la recette y trouve. N'écrit rien."""
    type_page = type_page or type_de_page(recette, adresse)
    if type_page not in recette.pages:
        raise RefusParcours(f"type de page inconnu : « {type_page} » (connus : {', '.join(recette.pages)})")
    if html is not None:
        return Essai(adresse, type_page, None, adresse, extraire(recette, html, adresse, type_page, tranche))
    assert moteur is not None
    if respecter_robots or recette.robots.respecter:  # lu par le lecteur à part, avant que le moteur ne s'ouvre
        lecteur = lecteur_robots or lecteur_de_recette(recette)
        robots = lecteur.lire(adresse).robots(recette.robots.agent)
        if robots.etat == "non lu":  # une page à la place du fichier : rien n'est lu, donc rien n'est permis
            raise RefusParcours(f"{phrase_non_lu(robots.statut)} : {adresse} (sans `--robots`, robots.txt est ignoré)")
        if robots.etat == "inaccessible" or not robots.permis(_chemin_et_requete(adresse)):
            raise RefusParcours(
                f"robots.txt ne permet pas cette page : {adresse} (sans `--robots`, robots.txt est ignoré)"
            )
    moteur.ouvrir()
    try:
        reponse = moteur.lire(adresse)
    finally:
        moteur.fermer()
    if reponse.statut is None or not 200 <= reponse.statut < 300:
        return Essai(adresse, type_page, reponse.statut, reponse.adresse_finale, None)
    resultat = extraire(recette, reponse.html, reponse.adresse_finale, type_page, tranche)
    return Essai(adresse, type_page, reponse.statut, reponse.adresse_finale, resultat)
