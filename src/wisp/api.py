"""Façade de bibliothèque : les capacités de Wisp appelables depuis un projet, sans passer par la CLI.

Le moteur complet (profiler → plan → récolter) reste derrière la commande `wisp` ; cette façade expose les
briques réutilisables par les projets qui construisent leur propre collecte. Elle ne remplace pas le moteur :
elle mutualise le geste le plus répété par les projets (charger une page en Chrome headful derrière un défi,
avec un proxy), pour qu'aucun projet ne le réécrive.
"""

from __future__ import annotations

import os

from . import sessions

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


def _lire(page, url: str, delai_defi_s: int, rendu: bool) -> str:
    """Charge `url` dans `page`, attend la fin du défi, rend le HTML (ou le texte visible si `rendu`)."""
    page.goto(url, timeout=45000)
    passe = _attendre_fin_du_defi(page, delai_defi_s)
    if passe:
        try:
            page.wait_for_load_state("domcontentloaded", timeout=10000)
        except Exception:
            pass  # un long-polling ne doit pas casser la lecture
        page.wait_for_timeout(1500)  # laisse la page (React) finir de se poser
    contenu = page.inner_text("body") if (passe and rendu) else (page.content() if passe else "")
    if not passe:
        raise RuntimeError(f"Défi non passé pour {url} (après {delai_defi_s} s)")
    return contenu


def _lire_en_session(nom: str, url: str, proxy: str | None, channel: str, delai_defi_s: int, rendu: bool) -> str:
    """`lire_page` sur le profil persistant `nom` (mêmes cookies). Le site et le proxy sont ceux de la session."""
    dossier = sessions.dossier_session(nom)
    if not dossier.is_dir():
        raise sessions.SessionRefusee(f"session {nom!r} inconnue : l'ouvrir d'abord avec ouvrir_session")
    notes = sessions.lire_notes(dossier)
    if proxy is not None and sessions.verifier_proxy(proxy) != notes.get("proxy"):
        raise sessions.SessionRefusee(f"session {nom!r} : son proxy est fixé à l'ouverture, un autre est refusé")
    sessions.verifier_ou_noter_site(dossier, sessions.hote_de(url))
    ouverte = sessions.session_ouverte(nom)
    if ouverte is not None:  # navigateur déjà ouvert ici (login fait) : un nouvel onglet, le même profil
        page = ouverte.contexte.new_page()
        try:
            return _lire(page, url, delai_defi_s, rendu)
        finally:
            page.close()
    verrou = sessions.prendre_verrou(dossier)
    try:
        pilote, contexte = sessions._lancer_contexte(dossier / "chrome", notes.get("proxy"), channel)
        try:
            page = contexte.pages[0] if contexte.pages else contexte.new_page()
            return _lire(page, url, delai_defi_s, rendu)
        finally:
            contexte.close()
            pilote.stop()
    finally:
        sessions.liberer_verrou(verrou)


def lire_page(
    url: str,
    *,
    proxy: str | None = None,
    channel: str = "chrome",
    delai_defi_s: int = 30,
    rendu: bool = False,
    session: str | None = None,
) -> str:
    """Charge `url` en Chrome headful (fenêtre visible) et rend la page une fois le défi passé.

    Le headless est détecté (Cloudflare, DataDome) : on lance toujours en headful, comme le mode `--identite`
    de Wisp. `proxy` : `http://hote:port`, sinon `WISP_PROXY` s'il est défini, sinon connexion directe.
    `rendu` : rend le texte visible (`inner_text`) au lieu du HTML brut — utile quand le champ cherché est
    rendu côté client (React) et absent du HTML initial. Lève `RuntimeError` si le défi ne passe pas.

    `session` : nom d'une session ouverte au moins une fois par `ouvrir_session` (voir `wisp.sessions`) : la page
    est lue avec son profil persistant (cookies du login fait à la main). Le proxy et le site sont ceux de la
    session ; un `proxy` différent, un autre site ou une session prise par un autre processus lèvent
    `SessionRefusee`. Le profil est gardé après la lecture.
    """
    if session is not None:
        return _lire_en_session(session, url, proxy, channel, delai_defi_s, rendu)
    from patchright.sync_api import sync_playwright

    serveur = proxy or os.environ.get("WISP_PROXY")
    options = {"server": serveur} if serveur else None
    with sync_playwright() as p:
        nav = p.chromium.launch(headless=False, channel=channel, proxy=options)
        try:
            return _lire(nav.new_page(), url, delai_defi_s, rendu)
        finally:
            nav.close()


def ouvrir_session(nom: str, *, proxy: str | None = None, channel: str = "chrome", url: str | None = None):
    """Voir `wisp.sessions.ouvrir_session` : ouvre le profil persistant, Chrome reste ouvert pour un login à la main."""
    return sessions.ouvrir_session(nom, proxy=proxy, channel=channel, url=url)


def fermer_session(nom: str) -> bool:
    """Voir `wisp.sessions.fermer_session` : ferme Chrome, garde le profil."""
    return sessions.fermer_session(nom)


__all__ = ["fermer_session", "lire_page", "ouvrir_session"]
