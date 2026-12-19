"""Signal de santé d'un profil : détecte quand un profil est « grillé ».

Un profil accumule des incidents (challenges WAF, 403 répétés, bans). Quand le nombre d'incidents
dépasse un seuil dans une fenêtre glissante, le profil est marqué compromis. Ce signal sert à la
décision (Thompson Bandit) : un profil grillé ne sera plus choisi et un nouveau profil sera généré.
"""

from __future__ import annotations

import time
from collections import deque
from dataclasses import dataclass, field


SEUIL_INCIDENTS = 5
FENETRE_S = 300.0  # 5 minutes


@dataclass
class SanteProfil:
    """État de santé d'un profil. Chaque incident (challenge, ban, 403 répété) est noté.
    Au-delà du seuil dans la fenêtre, le profil est considéré grillé."""

    nom: str
    seuil: int = SEUIL_INCIDENTS
    fenetre_s: float = FENETRE_S
    _incidents: deque[float] = field(default_factory=deque)
    _grille: bool = False
    _horloge: float = field(default=0.0, repr=False)

    def noter_incident(self, horloge: float | None = None) -> None:
        """Enregistre un incident (challenge, 403, ban)."""
        t = horloge if horloge is not None else time.monotonic()
        self._incidents.append(t)
        self._purger(t)
        if len(self._incidents) >= self.seuil:
            self._grille = True

    def _purger(self, maintenant: float) -> None:
        seuil = maintenant - self.fenetre_s
        while self._incidents and self._incidents[0] < seuil:
            self._incidents.popleft()

    @property
    def est_grille(self) -> bool:
        if self._grille:
            return True
        self._purger(time.monotonic())
        return len(self._incidents) >= self.seuil

    @property
    def incidents_recents(self) -> int:
        self._purger(time.monotonic())
        return len(self._incidents)

    def reinitialiser(self) -> None:
        """Remet le compteur à zéro (nouveau profil ou réinitialisation manuelle)."""
        self._incidents.clear()
        self._grille = False


class RegistreSante:
    """Registre global de santé des profils. Un seul par commande."""

    def __init__(self, seuil: int = SEUIL_INCIDENTS, fenetre_s: float = FENETRE_S) -> None:
        self._profils: dict[str, SanteProfil] = {}
        self._seuil = seuil
        self._fenetre_s = fenetre_s

    def profil(self, nom: str) -> SanteProfil:
        if nom not in self._profils:
            self._profils[nom] = SanteProfil(nom=nom, seuil=self._seuil, fenetre_s=self._fenetre_s)
        return self._profils[nom]

    def noter(self, nom: str, horloge: float | None = None) -> bool:
        """Note un incident et retourne True si le profil est désormais grillé."""
        p = self.profil(nom)
        p.noter_incident(horloge)
        return p.est_grille

    def profils_grilles(self) -> list[str]:
        return [nom for nom, p in self._profils.items() if p.est_grille]

    def est_grille(self, nom: str) -> bool:
        p = self._profils.get(nom)
        return p.est_grille if p else False
