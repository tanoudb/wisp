"""Gardes : ce qui arrête un hôte quoi que disent la mémoire ou un modèle.

Un refus explicite d'accès n'est pas un blocage à contourner : le site dit qu'il faut un compte (401), qu'une raison
légale interdit la page (451), ou que l'accès est banni (403 dont le corps porte le motif JSON `bannissement`, lu par
`sentinelle.motif_de_refus`). L'hôte est alors arrêté pour la passe : aucune montée de cran, aucune identité neuve,
quelles que soient les règles de mémoire. Un 403 ou un 407 sans ce motif reste un blocage, traité par l'escalade comme
avant ; un `robots.txt` qui interdit aussi. L'en-tête `X-Wisp-Refus: bannissement` d'une page (un VISITEUR banni) reste
traité comme avant : l'identité est bannie et la récolte partagée peut la remplacer (`gestionnaire.Renouveleur`).

Ce module ne dépend d'aucune mémoire, d'aucun encodeur, d'aucun modèle : il ne lit que la réponse.
"""

from __future__ import annotations

from collections.abc import Mapping

from .sentinelle import MOTIF_BANNISSEMENT, motif_de_refus

AUTH_REQUISE = "auth_requise"
RAISON_LEGALE = "raison_legale"
BANNISSEMENT = MOTIF_BANNISSEMENT
CODES = (AUTH_REQUISE, RAISON_LEGALE, BANNISSEMENT)


def refus_explicite(statut: int | None, entetes: Mapping[str, str] | None, corps: str | None) -> str | None:
    """Le code du refus explicite d'accès que porte la réponse (`auth_requise`, `raison_legale`, `bannissement`), ou
    None. Ne fait que lire : aucune requête, aucune action."""
    if statut == 401:
        return AUTH_REQUISE
    if statut == 451:
        return RAISON_LEGALE
    if statut != 403:
        return None
    return BANNISSEMENT if corps and motif_de_refus(corps) == MOTIF_BANNISSEMENT else None
