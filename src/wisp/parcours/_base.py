"""Le socle du parcours : constantes d'une passe, exceptions, `Verrou` (une passe à la fois), `Reponse` du
moteur et le contrat `Moteur` que le parcours demande (navigateur, `rapide`, `MoteurDriver`).
"""

from __future__ import annotations

import fcntl
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

from ..rythme import ATTENTE_MAX_S
from ..sentinelle import Alerte

NOUVEAUX_ESSAIS = 2  # sur panne réseau, 500, 502, 504 (après le premier essai), attente croissante
STATUTS_A_RETENTER = frozenset({500, 502, 504})
# 429 et 503 portant `Retry-After` : on attend l'échéance du serveur (`DebitHote`) et on relit, au plus NOUVEAUX_ESSAIS
# fois ; au-delà de cette attente, ou sans `Retry-After`, la réponse est rendue à la sentinelle (arrêt, comme avant).
ATTENTE_RETRY_MAX_S = ATTENTE_MAX_S
ATTENTE_APRES_ALERTE_S = 3600  # « reprendre » conseille d'attendre 1 h (choix du document, § 5)
PAS_AFFICHAGE = 25
SITEMAP_FACTEUR_PAGES = 10  # `--pages-max N` : au plus 10 × N adresses de sitemap mises en file ...
SITEMAP_PLANCHER = 20  # ... et au moins 20 (de quoi filtrer sans relire le fichier)
LECTURE_AVANCE_MAX = 8  # pages d'après lues d'avance au plus quand la suite se devine (`devinette.py`)
PAS_ATTENTE_PORTE_S = 1.0  # la porte d'entrée relit la page toutes les secondes, sans rien faire d'autre
PAS_ATTENTE_HUMAIN_S = 1.0  # la pause d'un défi laissé à une personne relit la page toutes les secondes
# Repasser la porte en cours de passe : une protection pose parfois plusieurs laissez-passer à quelques secondes d'écart
# (l'Arena : défi, Turnstile, reCAPTCHA, CAPTCHA), qui expirent de même. Les défis vus moins de RAFALE_PORTE_S après le
# premier passage d'une porte, RAFALE_PORTE_MAX au plus ce premier compris, font partie de ce passage : ils ne comptent
# pas comme repassages et ne sont pas soumis à `ecart_min_s`.
RAFALE_PORTE_S = 120.0
RAFALE_PORTE_MAX = 4
REDIRECTIONS = frozenset({301, 302, 303, 307, 308})
REDIRECTIONS_MAX = 5  # sauts suivis un à un, chacun contrôlé avant d'être demandé
PASSES_NON_FINIES = ("en_cours", "arretee", "interrompue", "limitee")
# Porte déclarée avec sa durée (`porte_entree.duree_s`, identité persistante) : le défi revenu au plus TOLERANCE_PORTE_S
# avant la fin de cette durée est encore attendu. L'heure du passage est notée par le moteur quelques secondes APRÈS la
# pose du cookie par le site (défi validé, page rechargée, puis relue) : sans marge, un cookie de 24 h qui expire
# pendant une visite, à l'heure exacte, serait pris pour un oubli du visiteur. Au-delà de la marge, c'est une alerte.
TOLERANCE_PORTE_S = 60


class _SautRefuse(Exception):
    """Une redirection mène à un endroit qu'on ne demandera pas (alerte, ou interdit par robots.txt)."""

    def __init__(self, alerte: Alerte | None) -> None:
        super().__init__(alerte.detail if alerte else "interdit par robots.txt")
        self.alerte = alerte


class RefusParcours(Exception):
    """Refus avant toute page lue (recette, autorisation, robots.txt, verrou, passe non finie) : code de sortie 2."""


# ═══ Verrou ════════════════════════════════════════════════════════════════════════════════════


class Verrou:
    """Empêche deux passes en même temps sur la même recette (verrou de fichier : il disparaît avec le processus)."""

    def __init__(self, chemin: Path) -> None:
        self.chemin = chemin
        self._fichier: Any = None

    def prendre(self) -> None:
        self.chemin.parent.mkdir(parents=True, exist_ok=True)
        fichier = self.chemin.open("a+")
        try:
            fcntl.flock(fichier, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            fichier.seek(0)
            pid = fichier.read().strip()
            fichier.close()
            raise RefusParcours(
                f"verrou pris : une passe tourne déjà sur cette recette{f' (processus {pid})' if pid else ''}"
                f" ({self.chemin})"
            ) from None
        fichier.seek(0)
        fichier.truncate()
        fichier.write(str(os.getpid()))
        fichier.flush()
        self._fichier = fichier

    def liberer(self) -> None:
        if self._fichier is not None:
            fcntl.flock(self._fichier, fcntl.LOCK_UN)
            self._fichier.close()
            self._fichier = None

    def pris(self) -> bool:
        """Vrai si quelqu'un d'autre tient le verrou (essai non bloquant, aussitôt relâché)."""
        if not self.chemin.exists():
            return False
        with self.chemin.open("a+") as fichier:
            try:
                fcntl.flock(fichier, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                return True
            fcntl.flock(fichier, fcntl.LOCK_UN)
            return False


# ═══ Moteur ════════════════════════════════════════════════════════════════════════════════════


@dataclass
class Reponse:
    statut: int | None
    adresse_finale: str
    html: str
    duree_ms: float
    location: str | None = None  # destination d'une redirection que le moteur n'a pas suivie
    entetes: dict[str, str] = field(
        default_factory=dict
    )  # en-têtes de la réponse (clés en minuscules), si le moteur les donne
    corps: bytes | None = None  # le corps tel que reçu (`lire_borne`) : un fichier de sitemap peut être compressé
    tronque: bool = False  # `corps` coupé à la borne demandée
    # Sous-ressources de la page (hors navigation) : demandées, et refusées par un 403 du même hôte. Un moteur sans
    # navigateur n'en charge aucune : 0 est alors exact. Seul le navigateur les compte (`ressources_de_la_page`).
    ressources_demandees: int = 0
    ressources_refusees: int = 0
    # Durée de chaque étape d'une lecture de la façade (`wisp.api`), en millisecondes, dans l'ordre où elle a été
    # mesurée : `lancement`, `onglet`, `goto`, `défi`, `chargement`, `attente`, `pose`, `état`, `lecture`,
    # `fermeture`. Dit où passe une lecture lente (~31 s au lieu de 1,6 s, mesurée le 14/12/2026) ; vide pour une
    # `Reponse` qui ne vient pas de la façade (moteur, recette, projet qui la construit à la main).
    etapes_ms: dict[str, float] = field(default_factory=dict)


class Moteur(Protocol):
    """Ce que le parcours demande à un moteur : ouvrir, lire une adresse, fermer, se décrire."""

    def ouvrir(self) -> None: ...

    def fermer(self) -> None: ...

    def lire(self, adresse: str) -> Reponse: ...

    def relire(self) -> Reponse | None:
        """La page courante telle qu'elle est maintenant, SANS nouvelle requête ; None si le moteur ne peut pas
        (pas de JavaScript : la page ne change pas seule). Sert à la porte (entrée et repassages)."""
        ...

    def description(self) -> dict[str, Any]: ...

    # Facultatifs (le parcours les cherche avec `getattr`) :
    #   regler_lecture(legere: bool) : la prochaine page est parcourue vite (interaction légère) ou lue en entier ;
    #   regler_sans_geste(sans: bool) : aucun geste de visiteur (souris, défilement, pause) pour la prochaine page —
    #   un site local (`Parcours._preparer`), comme le profil d'un site sans protection : le moteur n'attend que le
    #   calme du réseau (`_attendre_le_calme`) ;
    #   refus_ressources() -> list[(adresse, statut, nature du défi ou None, motif ou None)] : les 403 reçus depuis le
    #   dernier appel pour des ressources de la page (photo, appel de données) du même hôte, que la sentinelle traite
    #   comme un refus, ou comme un défi si leur corps en est un (`RefusRessource`) ; le motif `bannissement` bannit
    #   l'identité ; un couple (adresse, statut) vaut un refus franc ;
    #   lire_borne(adresse, octets) -> Reponse : comme `lire`, mais le corps (`Reponse.corps`, octets bruts) n'est
    #   jamais lu au-delà de `octets` (`Reponse.tronque`) : ce qu'exige un fichier de sitemap (départ `sitemap`).
