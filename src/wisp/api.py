"""Façade de bibliothèque : les capacités de Wisp appelables depuis un projet, sans passer par la CLI.

Le moteur complet (profiler → plan → récolter) reste derrière la commande `wisp` ; cette façade expose les
briques réutilisables par les projets qui construisent leur propre collecte. Elle ne remplace pas le moteur :
elle mutualise le geste le plus répété par les projets (charger une page en Chrome headful derrière un défi,
avec un proxy), pour qu'aucun projet ne le réécrive.
"""

from __future__ import annotations

import os

# Titres de la page de défi (Cloudflare/DataDome) : tant que le titre en porte un, la page n'est pas encore lue.
_TITRES_DEFI = ("un instant", "just a moment", "attention required", "vérification", "verification")


def _attendre_fin_du_defi(page, delai_max_s: int) -> bool:
    """Vrai quand le titre ne porte plus un libellé de défi. Ne lit jamais la page avant."""
    for _ in range(delai_max_s):
        titre = page.title().lower()
        if not any(t in titre for t in _TITRES_DEFI):
            return True
        page.wait_for_timeout(1000)
    return False


def lire_page(
    url: str,
    *,
    proxy: str | None = None,
    channel: str = "chrome",
    delai_defi_s: int = 30,
    rendu: bool = False,
) -> str:
    """Charge `url` en Chrome headful (fenêtre visible) et rend la page une fois le défi passé.

    Le headless est détecté (Cloudflare, DataDome) : on lance toujours en headful, comme le mode `--identite`
    de Wisp. `proxy` : `http://hote:port`, sinon `WISP_PROXY` s'il est défini, sinon connexion directe.
    `rendu` : rend le texte visible (`inner_text`) au lieu du HTML brut — utile quand le champ cherché est
    rendu côté client (React) et absent du HTML initial. Lève `RuntimeError` si le défi ne passe pas.
    """
    from patchright.sync_api import sync_playwright

    serveur = proxy or os.environ.get("WISP_PROXY")
    options = {"server": serveur} if serveur else None
    with sync_playwright() as p:
        nav = p.chromium.launch(headless=False, channel=channel, proxy=options)
        page = nav.new_page()
        page.goto(url, timeout=45000)
        passe = _attendre_fin_du_defi(page, delai_defi_s)
        if passe:
            try:
                page.wait_for_load_state("domcontentloaded", timeout=10000)
            except Exception:
                pass  # un long-polling ne doit pas casser la lecture
            page.wait_for_timeout(1500)  # laisse la page (React) finir de se poser
        contenu = page.inner_text("body") if (passe and rendu) else (page.content() if passe else "")
        nav.close()
    if not passe:
        raise RuntimeError(f"Défi non passé pour {url} (après {delai_defi_s} s)")
    return contenu


__all__ = ["lire_page"]
