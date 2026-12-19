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

_FRAME_DEFI = "challenges.cloudflare.com"

_SIGNES_SUCCES = ("succès", "succes", "success", "vérifié", "verified")


def _frames_defi(page) -> list:
    """Les frames Turnstile de la page (celles de `challenges.cloudflare.com`).

    Le widget du défi est un iframe géré par le navigateur : il n'apparaît pas toujours
    dans `query_selector('iframe')`, mais Playwright l'expose dans `page.frames`.
    """
    try:
        return [f for f in page.frames if _FRAME_DEFI in (getattr(f, "url", "") or "")]
    except Exception:
        return []


def _succes_dans_les_frames(page) -> bool:
    """La case a-t-elle été validée (le widget affiche « Succès ! ») ?"""
    for frame in _frames_defi(page):
        try:
            texte = (frame.evaluate("document.body?.innerText || ''") or "").lower()
        except Exception:
            continue
        if any(signe in texte for signe in _SIGNES_SUCCES):
            return True
    return False


def est_page_defi(page) -> bool:
    """Détecte une page de défi Cloudflare (managed ou interactive).

    Une page de défi Cloudflare a peu de contenu (< 5 000 caractères) et des
    mots-clés caractéristiques dans le titre ou le début du corps. Une page
    chargée avec du vrai contenu (> 5 000 caractères) n'est jamais un défi,
    même si sa documentation mentionne des mots comme « just a moment ».
    Une case déjà validée (« Succès ! » dans le widget) n'est plus un défi.
    """
    if _succes_dans_les_frames(page):
        return False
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
    if _frames_defi(page):
        return True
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
    Pour un défi interactif : clique la case Turnstile dans la frame du widget,
    puis attend le succès affiché par le widget ou la page finale.
    Jusqu'à 3 tentatives de clic si le premier ne passe pas.

    Retourne True si le défi est résolu.
    """
    debut = time.monotonic()
    clics = 0
    max_clics = 3
    dernier_clic = 0.0

    while time.monotonic() - debut < timeout:
        if _succes_dans_les_frames(page) or not est_page_defi(page):
            duree = time.monotonic() - debut
            log.info("Défi Cloudflare résolu en %.1fs (clics=%d)", duree, clics)
            return True

        maintenant = time.monotonic()
        if clics < max_clics and maintenant - dernier_clic > 6.0:
            if _cliquer_case(page, souris):
                clics += 1
                dernier_clic = maintenant

        time.sleep(1.0)

    log.warning("Défi Cloudflare non résolu en %.0fs (clics=%d)", timeout, clics)
    return False


def _percer_shadow_dom(page) -> None:
    """Force les shadow roots fermés en mode ouvert pour accéder au widget Turnstile.

    Certains sites encapsulent le widget dans un shadow root fermé. On intercepte
    ``attachShadow`` avant le rendu pour forcer ``mode: 'open'``.
    """
    try:
        page.evaluate("""() => {
            if (window.__wisp_shadow_pierced) return;
            const orig = Element.prototype.attachShadow;
            Element.prototype.attachShadow = function(init) {
                return orig.call(this, {...init, mode: 'open'});
            };
            window.__wisp_shadow_pierced = true;
        }""")
    except Exception:
        pass


def _cliquer_case(page, souris=None) -> bool:
    """Clique la case du widget Turnstile, dans la frame du défi.

    Le widget est un iframe géré par Playwright : `query_selector('iframe')` ne le
    voit pas toujours, et le clic au centre de l'iframe tombe sur le texte, pas sur
    la case. On cherche donc l'`input` (la case) dans la frame et on clique son
    centre — la souris simulée d'abord, si elle est fournie.
    """
    _percer_shadow_dom(page)

    for frame in _frames_defi(page):
        for selecteur in ("input[type=checkbox]", "input", "label"):
            try:
                loc = frame.locator(selecteur).first
                if loc.count() == 0 or not loc.is_visible():
                    continue
                box = loc.bounding_box()
                if not box or box["width"] < 5 or box["height"] < 5:
                    continue
                cx = box["x"] + box["width"] / 2
                cy = box["y"] + box["height"] / 2
                if souris:
                    souris.deplacer_vers(cx, cy)
                    time.sleep(0.1 + random.uniform(0.05, 0.15))
                    page.mouse.click(cx, cy)
                else:
                    loc.click(timeout=5000)
                log.debug("Clic sur la case Turnstile à (%.0f, %.0f)", cx, cy)
                return True
            except Exception:
                continue
    return _cliquer_iframe(page, souris)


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
