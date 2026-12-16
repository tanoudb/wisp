"""Gardes : ce qui arrête un hôte quoi que disent la mémoire ou un modèle.

Un refus explicite d'accès n'est pas un blocage à contourner : le site dit qu'il faut un compte (401), qu'une raison
légale interdit la page (451), ou que l'accès est banni (403 dont le corps porte le motif JSON `bannissement`, lu par
`sentinelle.motif_de_refus`). L'hôte est alors arrêté pour la passe : aucune montée de cran, aucune identité neuve,
quelles que soient les règles de mémoire. Un 403 ou un 407 sans ce motif reste un blocage, traité par l'escalade comme
avant ; un `robots.txt` qui interdit aussi. Un **blocage** Cloudflare (`403`/`429` « Attention Required! |
Cloudflare », « You have been blocked », erreur 1020/1015, `sentinelle.detecter_blocage`) n'est pas un refus
explicite : il ne porte pas le motif `bannissement`, l'hôte n'est pas arrêté, et la façade le dit `DefiNonPasse`
(« blocage ») tout de suite. L'en-tête `X-Wisp-Refus: bannissement` d'une page (un VISITEUR banni) reste
traité comme avant : l'identité est bannie et la récolte partagée peut la remplacer (`gestionnaire.Renouveleur`).

Ce module ne dépend d'aucune mémoire, d'aucun encodeur, d'aucun modèle : il ne lit que la réponse.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from .sentinelle import MOTIF_BANNISSEMENT, motif_de_refus

AUTH_REQUISE = "auth_requise"
RAISON_LEGALE = "raison_legale"
BANNISSEMENT = MOTIF_BANNISSEMENT
CODES = (AUTH_REQUISE, RAISON_LEGALE, BANNISSEMENT)


def refus_explicite(statut: int | None, entetes: Mapping[str, str] | None, corps: str | None) -> str | None:
    """Le code du refus explicite d'accès que porte la réponse (`auth_requise`, `raison_legale`, `bannissement`), ou
    None. Un blocage Cloudflare (`403` « Attention Required! ») n'en est pas un : None, la façade le dit
    `DefiNonPasse` (« blocage ») et l'hôte n'est pas arrêté. Ne fait que lire : aucune requête, aucune action."""
    if statut == 401:
        return AUTH_REQUISE
    if statut == 451:
        return RAISON_LEGALE
    if statut != 403:
        return None
    return BANNISSEMENT if corps and motif_de_refus(corps) == MOTIF_BANNISSEMENT else None


# ── Ce qu'un modèle appris ne peut jamais franchir ─────────────────────────────────────────────────────────────
# Fonctions pures : elles ne lisent aucune représentation apprise. Le modèle ne choisit qu'un multiplicateur de délai
# ≥ 1, jamais un cran déjà refusé dans la passe, et ne peut qu'AVANCER le retrait d'une identité.
MULTIPLICATEUR_MAX = 4.0


def cran_permis(action: str, possibles: Sequence[str], crans: Sequence[str], niveau: int) -> bool:
    """Vrai si `action` est un cran permis (dans `possibles`) et que son rang est au moins le niveau déjà atteint."""
    return action in possibles and action in crans and list(crans).index(action) >= niveau


def multiplicateur_permis(m: object) -> float:
    """Le multiplicateur de délai ramené dans [1, MULTIPLICATEUR_MAX] ; ce qui n'est pas un nombre vaut 1."""
    try:
        v = float(m)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return 1.0
    if v != v:
        return 1.0
    return min(MULTIPLICATEUR_MAX, max(1.0, v))


def retrait_final(regle_dit_retirer: bool, modele_dit_retirer: bool | None) -> bool:
    """OU : le modèle peut avancer le retrait d'une identité, jamais le retarder."""
    return bool(regle_dit_retirer) or bool(modele_dit_retirer)
