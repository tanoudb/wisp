"""Gestion du bandeau de cookies « cookie-compliance-banner » (Viagogo, mesuré le 19/12/2026).

Le bandeau `div[data-testid="cookie-compliance-banner"]` porte deux boutons seulement : « Tout autoriser »
(`button[data-testid="cookie-compliance-allow-all-button"]`) et « Gérer les préférences ». Un clic sur
« Gérer les préférences » ouvre le dialogue « Centre de confidentialité » (`[role="dialog"][aria-modal="true"]`) :
il porte les catégories de cookies (strictement nécessaires, relatives aux préférences, d'analyse et de
performance, publicitaires) et trois boutons : « Tout rejeter », « Tout autoriser » (testid
`cookie-banner-allow-all-button`) et « Confirmer les choix ». Aucune case à cocher à la mesure du 19/12.
Un clic sur « Tout rejeter » referme le dialogue (0,5 s) et pose le cookie `CookieConsent` ; le bandeau a
disparu dès « Gérer les préférences ».

Le moteur **refuse** (cookies nécessaires seulement) : « Gérer les préférences » dans le bandeau, puis
« Tout rejeter » dans le dialogue. Jamais « Tout autoriser », jamais la fermeture du dialogue. Le bandeau et
son dialogue ne sont cherchés que dans leurs propres éléments : jamais un bouton du site hors d'eux, même avec
le même libellé.
"""

from __future__ import annotations

import logging
import time

log = logging.getLogger(__name__)

TIMEOUT_S = 10.0

SELECTEUR_BANDEAU = 'div[data-testid="cookie-compliance-banner"]'
SELECTEUR_DIALOGUE = '[role="dialog"][aria-modal="true"]'
# Le bouton « Tout autoriser » du bandeau (`button[data-testid="cookie-compliance-allow-all-button"]`) n'est
# jamais cherché ; celui du dialogue (`cookie-banner-allow-all-button`) ne porte pas le libellé de refus.
_AUTORISER = ':not([data-testid="cookie-compliance-allow-all-button"])'

_LIBELLES_GERER = ("Gérer les préférences",)
_LIBELLES_REJETER = ("Tout rejeter", "Tout refuser", "Reject all")


def est_banniere(page) -> bool:
    """Détecte le bandeau de cookies ou son dialogue « Centre de confidentialité »."""
    try:
        if page.locator(SELECTEUR_BANDEAU).count() > 0:
            return True
        return page.locator(SELECTEUR_DIALOGUE).count() > 0
    except Exception:
        return False


def refuser(page, souris=None, timeout: float = TIMEOUT_S) -> bool:
    """Refuse le consentement : « Gérer les préférences » dans le bandeau, puis « Tout rejeter » dans le dialogue.

    Rend True si le refus a été cliqué et que le dialogue s'est refermé. Jamais « Tout autoriser » ; le bandeau
    et le dialogue ne sont cherchés que dans leurs propres éléments (jamais un bouton du site hors d'eux).
    """
    try:
        if page.locator(SELECTEUR_BANDEAU).count() > 0:
            if not _cliquer_le_libelle(page, SELECTEUR_BANDEAU, _LIBELLES_GERER, souris):
                log.debug("Bandeau de cookies : aucun bouton « Gérer les préférences » dans le bandeau")
                return False
            if not _attendre(page, lambda: page.locator(SELECTEUR_DIALOGUE).count() > 0, timeout):
                log.debug("Bandeau de cookies : le dialogue « Centre de confidentialité » n'est pas apparu")
                return False
            # Le dialogue entre avec une animation (`data-state="entering"`) : le laisser se poser avant le clic.
            try:
                page.wait_for_timeout(400)
            except Exception:
                pass
        elif page.locator(SELECTEUR_DIALOGUE).count() == 0:
            log.debug("Bandeau de cookies : ni bandeau ni dialogue présents")
            return False

        if not _cliquer_le_libelle(page, SELECTEUR_DIALOGUE, _LIBELLES_REJETER, souris):
            log.debug("Bandeau de cookies : aucun bouton « Tout rejeter » dans le dialogue")
            return False
        _patienter(page, timeout)
        if not _attendre(page, lambda: page.locator(SELECTEUR_DIALOGUE).count() == 0, timeout):
            log.debug("Bandeau de cookies : le dialogue ne s'est pas refermé après « Tout rejeter »")
            return False
        log.debug("Bandeau de cookies : refus fait (« Gérer les préférences » puis « Tout rejeter »)")
        return True
    except Exception:
        log.debug("Bandeau de cookies : refus impossible (page en navigation ou élément disparu)")
        return False


def _cliquer_le_libelle(page, portee: str, libelles: tuple[str, ...], souris) -> bool:
    """Clique le premier bouton visible du libellé, dans la portée seule (le bandeau ou son dialogue)."""
    for libelle in libelles:
        if portee == SELECTEUR_BANDEAU:
            selecteur = f'{portee} button{_AUTORISER}:has-text("{libelle}")'
        else:
            selecteur = f'{portee} button:has-text("{libelle}")'
        if _cliquer_si_visible(page.locator(selecteur).first, souris):
            return True
    return False


def _cliquer_si_visible(bouton, souris) -> bool:
    """Clique le bouton s'il est visible (geste de souris si possible). Rend True si le clic est parti."""
    try:
        if not bouton.is_visible():
            return False
        if souris:
            try:
                box = bouton.bounding_box()
                if box:
                    souris.deplacer_vers(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
                    time.sleep(0.1)
            except Exception:
                pass
        bouton.click(timeout=5_000)
        return True
    except Exception as exc:
        log.debug("Bandeau de cookies : clic non fait (%s)", exc)
        return False


def _attendre(page, condition, timeout: float) -> bool:
    """Attend qu'une condition sur la page soit vraie (au plus `timeout` secondes), sans `time.sleep`."""
    fin = time.monotonic() + timeout
    while True:
        try:
            if condition():
                return True
        except Exception:
            return False
        if time.monotonic() >= fin:
            return False
        try:
            page.wait_for_timeout(100)
        except Exception:
            time.sleep(0.1)


def _patienter(page, timeout: float) -> None:
    try:
        page.wait_for_load_state("load", timeout=int(timeout * 1000))
    except Exception:
        pass
