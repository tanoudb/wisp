"""Résolution des défis Cloudflare (managed et interactive).

Le défi **managed** se résout automatiquement (JavaScript + vérification navigateur).
Le défi **interactif** demande un clic sur la case Turnstile dans l'iframe.

Ce n'est PAS un solveur de CAPTCHA : le clic déclenche la vérification par
Turnstile, qui juge le navigateur sur son empreinte et son comportement — c'est
exactement ce qu'on mesure. Le résultat dépend du navigateur, pas du clic.
"""

from __future__ import annotations

import logging
import random
import time

log = logging.getLogger(__name__)

TIMEOUT_S = 35.0

_SIGNES_TEXTE = (
    "just a moment",
    "un instant",
    "checking your browser",
    "vérification de sécurité en cours",
    "performing security verification",
    "attention required",
)


def est_page_defi(page) -> bool:
    """Détecte une page de défi Cloudflare (managed ou interactive).

    Une page de défi Cloudflare a peu de contenu (< 5 000 caractères) et des
    mots-clés caractéristiques dans le titre ou le début du corps. Une page
    chargée avec du vrai contenu (> 5 000 caractères) n'est jamais un défi,
    même si sa documentation mentionne des mots comme « just a moment ».
    """
    try:
        titre = (page.title() or "").lower()
        for signe in _SIGNES_TEXTE:
            if signe in titre:
                return True
    except Exception:
        pass
    try:
        if page.query_selector('iframe[src*="challenges.cloudflare.com"]'):
            return True
    except Exception:
        pass
    try:
        taille = page.evaluate("document.body?.innerText?.length || 0")
        if taille < 5000:
            texte = page.evaluate("document.body?.innerText?.slice(0, 300)?.toLowerCase() || ''")
            for signe in _SIGNES_TEXTE:
                if signe in texte:
                    return True
    except Exception:
        pass
    return False


def attendre_resolution(page, souris=None, timeout: float = TIMEOUT_S) -> bool:
    """Attend la résolution d'un défi Cloudflare.

    Pour un défi managed : attend que la page change (résolution automatique).
    Pour un défi interactif : clique sur l'iframe Turnstile puis attend.

    Retourne True si le défi est résolu (la page finale ne porte plus les signes).
    """
    debut = time.monotonic()
    clic_fait = False

    while time.monotonic() - debut < timeout:
        if not est_page_defi(page):
            duree = time.monotonic() - debut
            log.info("Défi Cloudflare résolu en %.1fs (clic=%s)", duree, clic_fait)
            return True

        if not clic_fait:
            clic_fait = _cliquer_iframe(page, souris)

        time.sleep(1.0)

    log.warning("Défi Cloudflare non résolu en %.0fs", timeout)
    return False


def _cliquer_iframe(page, souris) -> bool:
    """Clique au centre de l'iframe Cloudflare (la case Turnstile)."""
    try:
        iframe = page.query_selector('iframe[src*="challenges.cloudflare.com"]')
        if not iframe:
            return False
        box = iframe.bounding_box()
        if not box or box["width"] < 10 or box["height"] < 10:
            return False
        cx = box["x"] + box["width"] / 2
        cy = box["y"] + box["height"] / 2
        if souris:
            souris.deplacer_vers(cx, cy)
            time.sleep(0.1 + random.uniform(0.05, 0.15))
        page.mouse.click(cx, cy)
        log.debug("Clic sur l'iframe Cloudflare à (%.0f, %.0f)", cx, cy)
        return True
    except Exception as e:
        log.debug("Clic iframe Cloudflare échoué: %s", e)
        return False
