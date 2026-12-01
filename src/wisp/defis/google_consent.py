"""Gestion du bandeau de consentement GDPR de Google.

Google affiche « Avant d'accéder à Google » (ou sa variante anglaise) quand
il n'y a pas de cookies de consentement. Ce n'est pas de la détection anti-bot,
c'est du RGPD standard. Le moteur clique « Tout refuser » et continue.
"""

from __future__ import annotations

import logging
import time

log = logging.getLogger(__name__)

TIMEOUT_S = 10.0

_SIGNES_TITRE = (
    "avant d'accéder à google",
    "before you continue to google",
)

_BOUTONS_REFUSER = (
    "Tout refuser",
    "Reject all",
)


def est_page_consentement(page) -> bool:
    """Détecte le bandeau de consentement GDPR de Google."""
    try:
        url = page.url
        if "consent.google" in url:
            return True
    except Exception:
        pass
    try:
        titre = (page.title() or "").lower()
        for signe in _SIGNES_TITRE:
            if signe in titre:
                return True
    except Exception:
        pass
    return False


def refuser(page, souris=None, timeout: float = TIMEOUT_S) -> bool:
    """Clique « Tout refuser » sur le bandeau de consentement Google.

    Retourne True si le consentement a été refusé et la page a changé.
    """
    for libelle in _BOUTONS_REFUSER:
        try:
            bouton = page.get_by_role("button", name=libelle)
            if bouton.is_visible(timeout=2000):
                if souris:
                    try:
                        box = bouton.bounding_box()
                        if box:
                            souris.deplacer_vers(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
                            time.sleep(0.1)
                    except Exception:
                        pass
                bouton.click()
                log.info("Consentement Google refusé (bouton « %s »)", libelle)
                try:
                    page.wait_for_load_state("load", timeout=int(timeout * 1000))
                except Exception:
                    pass
                return True
        except Exception:
            continue

    log.debug("Bouton de refus du consentement Google non trouvé")
    return False
