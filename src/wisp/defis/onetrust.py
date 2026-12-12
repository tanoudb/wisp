"""Gestion du bandeau de consentement OneTrust (RGPD), pas un défi anti-bot.

OneTrust affiche une bannière « Nous utilisons des cookies… » avec « Tout accepter » / « Tout refuser »
(ou « gérer les préférences »). Le moteur **refuse** (cookies nécessaires seulement) : c'est le choix
respectueux de la vie privée et celui qui débloque la page sans consentir au suivi publicitaire. Jamais
« Tout accepter ».

Détection : le conteneur `#onetrust-consent-sdk`. Refus, dans l'ordre : le bouton standard de OneTrust
`#onetrust-reject-all-handler` (par son id, indépendant de la langue), puis un bouton par libellé
(« Tout refuser », « Reject all », …), puis, en dernier recours, la fermeture de la bannière
(`#onetrust-close-btn-handler`) sans accepter.
"""

from __future__ import annotations

import logging
import time

log = logging.getLogger(__name__)

TIMEOUT_S = 10.0

SELECTEUR_SDK = "#onetrust-consent-sdk"
SELECTEUR_REFUSER_ID = "#onetrust-reject-all-handler"
SELECTEUR_FERMER = "#onetrust-close-btn-handler"

_LIBELLES_REFUSER = (
    "Tout refuser",
    "Reject all",
    "Refuser",
    "Continuer sans accepter",
    "Continue without accepting",
    "N'acceptez que les cookies nécessaires",
    "Only necessary cookies",
    "Necessary cookies only",
)


def est_banniere(page) -> bool:
    """Détecte la présence du SDK OneTrust (le conteneur de la bannière)."""
    try:
        return page.locator(SELECTEUR_SDK).count() > 0
    except Exception:
        return False


def refuser(page, souris=None, timeout: float = TIMEOUT_S) -> bool:
    """Refuse le consentement OneTrust (cookies nécessaires seulement). Rend True si un bouton a été cliqué.

    L'ordre est figé : d'abord le bouton standard « Tout refuser » de OneTrust (par id), puis un bouton de
    refus par libellé, puis la fermeture de la bannière. Aucun de ces chemins n'accepte le suivi.
    """
    for selecteur in (SELECTEUR_REFUSER_ID,):
        if _cliquer_si_visible(page.locator(selecteur).first, souris):
            _patienter(page, timeout)
            return True

    for libelle in _LIBELLES_REFUSER:
        if _cliquer_si_visible(page.get_by_role("button", name=libelle), souris):
            _patienter(page, timeout)
            return True

    if _cliquer_si_visible(page.locator(SELECTEUR_FERMER).first, souris):
        _patienter(page, timeout)
        return True

    log.debug("Aucun bouton de refus OneTrust trouvé")
    return False


def _cliquer_si_visible(bouton, souris) -> bool:
    """Clique le bouton s'il est visible (geste de souris si possible). Rend True si le clic est parti."""
    try:
        if not bouton.is_visible(timeout=1500):
            return False
        if souris:
            try:
                box = bouton.bounding_box()
                if box:
                    souris.deplacer_vers(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
                    time.sleep(0.1)
            except Exception:
                pass
        bouton.click()
        return True
    except Exception:
        return False


def _patienter(page, timeout: float) -> None:
    try:
        page.wait_for_load_state("load", timeout=int(timeout * 1000))
    except Exception:
        pass
