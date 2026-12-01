"""Score d'usure d'une identité : de quoi la retirer AVANT que le site la bannisse.

Une identité qui a déjà rencontré beaucoup de défis, d'alertes et de refus, ou lu beaucoup de pages, ressemble de moins
en moins à un visiteur ordinaire : mieux vaut la retirer (`retiree`) que d'attendre le bannissement. Les compteurs sont
écrits dans son `identite.json` (clé `usure`) ; l'âge vient de `creee_le`. Le score est une somme pondérée :

    score = 10 × défis + 25 × alertes + 5 × refus de ressource + 0,1 × pages lues + 0,5 × jours d'âge

Le seuil par défaut (`SEUIL_DEFAUT`) retire une identité après 4 alertes, ou 10 défis, ou 1 000 pages sans incident.
Ces poids sont des estimations de ce qu'un site tolère, pas des valeurs mesurées sur une vraie protection : le seuil se
règle (`--seuil-usure`, clé `renouvellement.seuil_usure` de la recette). Ce module ne fait que calculer.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

COMPTEURS = ("defis", "alertes", "refus_ressources", "pages")
POIDS = {"defis": 10.0, "alertes": 25.0, "refus_ressources": 5.0, "pages": 0.1}
POIDS_AGE_JOUR = 0.5
SEUIL_DEFAUT = 100.0


def compteurs(donnees: dict[str, Any]) -> dict[str, int]:
    """Les compteurs notés dans l'état de l'identité (0 pour ceux qui manquent ; une valeur illisible vaut 0)."""
    notes = donnees.get("usure")
    notes = notes if isinstance(notes, dict) else {}
    rendus = {}
    for nom in COMPTEURS:
        valeur = notes.get(nom, 0)
        rendus[nom] = valeur if isinstance(valeur, int) and not isinstance(valeur, bool) and valeur > 0 else 0
    return rendus


def age_jours(donnees: dict[str, Any], maintenant: datetime) -> int:
    try:
        creee = datetime.fromisoformat(str(donnees["creee_le"]))
    except (KeyError, ValueError):
        return 0
    if creee.tzinfo is None:
        creee = creee.replace(tzinfo=UTC)
    if maintenant.tzinfo is None:
        maintenant = maintenant.replace(tzinfo=UTC)
    return max(0, (maintenant - creee).days)


def score(donnees: dict[str, Any], maintenant: datetime | None = None) -> float:
    """Le score d'usure de l'identité décrite par `donnees` (le contenu de son `identite.json`)."""
    maintenant = maintenant or datetime.now(UTC)
    total = sum(POIDS[nom] * n for nom, n in compteurs(donnees).items())
    return round(total + POIDS_AGE_JOUR * age_jours(donnees, maintenant), 2)


def detail(donnees: dict[str, Any], maintenant: datetime | None = None) -> dict[str, Any]:
    """Les compteurs, l'âge et le score : ce que `resume.json` et `wisp recolte etat` montrent."""
    maintenant = maintenant or datetime.now(UTC)
    return {**compteurs(donnees), "age_jours": age_jours(donnees, maintenant), "score": score(donnees, maintenant)}


def depasse(donnees: dict[str, Any], seuil: float | None, maintenant: datetime | None = None) -> bool:
    """Vrai si le score atteint le seuil (`seuil` None : jamais)."""
    return seuil is not None and score(donnees, maintenant) >= seuil
