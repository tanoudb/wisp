"""Façade de bibliothèque : les capacités de Wisp appelables depuis un projet, sans passer par la CLI.

Le moteur complet (profiler → plan → récolter) reste derrière la commande `wisp` ; cette façade expose les
briques réutilisables par les projets qui construisent leur propre collecte. Elle ne remplace pas le moteur :
elle mutualise le geste le plus répété par les projets (charger une page en Chrome headful derrière un défi,
avec un proxy), pour qu'aucun projet ne le réécrive.

Deux niveaux, le même geste : `lire_page` rend le contenu (un `str`, compatible avec ce que les projets
appellent déjà) ; `lire_page_detail` rend la `Reponse` du moteur (`statut`, `adresse_finale`, `entetes`,
`html`, `corps`, `location`, `tronque`), de quoi décider — un 404 ne passe plus pour une page lue.
"""

from __future__ import annotations

import os
import time

from . import sessions
from .parcours import Reponse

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


def _etat_de(reponse, page, demandee: str) -> tuple[int | None, str, dict[str, str], str | None, bytes | None]:
    """(statut, adresse finale, en-têtes, location, octets) de la réponse de navigation.

    Le statut est celui que le serveur a rendu (`404` compris), l'adresse finale celle de la page une fois les
    redirections suivies, les en-têtes ceux de la réponse (clés en minuscules). `octets` : le corps tel que le
    serveur l'a envoyé (jamais le DOM que le parseur a normalisé). Sans réponse de navigation (un `goto` dans le
    même document, ou une page de test sans moteur), le statut et les octets restent inconnus (`None`) plutôt
    que de laisser croire à un 200.
    """
    adresse = getattr(page, "url", None) or demandee
    if reponse is None:
        return None, adresse, {}, None, None
    entetes = {str(cle).lower(): str(valeur) for cle, valeur in reponse.headers.items()}
    adresse = getattr(reponse, "url", None) or adresse
    try:
        corps = reponse.body()
    except Exception:  # corps non livrable (navigation remplacée, 204, redirection) : jamais une invention
        corps = None
    return reponse.status, adresse, entetes, entetes.get("location"), corps


def _lire_detail(page, url: str, delai_defi_s: int, rendu: bool) -> Reponse:
    """Charge `url` dans `page`, attend la fin du défi, rend la `Reponse` complète (jamais un `str`)."""
    debut = time.perf_counter()
    reponse = page.goto(url, timeout=45000)
    passe = _attendre_fin_du_defi(page, delai_defi_s)
    if passe:
        try:
            page.wait_for_load_state("domcontentloaded", timeout=10000)
        except Exception:
            pass  # un long-polling ne doit pas casser la lecture
        page.wait_for_timeout(1500)  # laisse la page (React) finir de se poser
    duree_ms = (time.perf_counter() - debut) * 1000
    statut, adresse, entetes, location, corps = _etat_de(reponse, page, url)
    contenu = (page.inner_text("body") if rendu else page.content()) if passe else ""
    if not passe:
        raise RuntimeError(f"Défi non passé pour {url} (après {delai_defi_s} s)")
    return Reponse(statut, adresse, contenu, duree_ms, location, entetes, corps)


def _lire(page, url: str, delai_defi_s: int, rendu: bool) -> str:
    """`lire_page` : le seul contenu de `_lire_detail` (compatibilité avec les projets)."""
    return _lire_detail(page, url, delai_defi_s, rendu).html


def _lire_en_session(nom: str, url: str, proxy: str | None, channel: str, delai_defi_s: int, rendu: bool) -> Reponse:
    """`lire_page_detail` sur le profil persistant `nom` (mêmes cookies). Le site et le proxy sont ceux de la
    session."""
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
            return _lire_detail(page, url, delai_defi_s, rendu)
        finally:
            page.close()
    verrou = sessions.prendre_verrou(dossier)
    try:
        pilote, contexte = sessions._lancer_contexte(dossier / "chrome", notes.get("proxy"), channel)
        try:
            page = contexte.pages[0] if contexte.pages else contexte.new_page()
            return _lire_detail(page, url, delai_defi_s, rendu)
        finally:
            contexte.close()
            pilote.stop()
    finally:
        sessions.liberer_verrou(verrou)


def lire_page_detail(
    url: str,
    *,
    proxy: str | None = None,
    channel: str = "chrome",
    delai_defi_s: int = 30,
    rendu: bool = False,
    session: str | None = None,
) -> Reponse:
    """Charge `url` en Chrome headful et rend la `Reponse` complète une fois le défi passé.

    De quoi décider, pas seulement de quoi parser : `statut` (un `404` est visible, jamais un succès muet),
    `adresse_finale` (redirections suivies), `entetes` (clés en minuscules), `location`, `corps` (les octets
    envoyés par le serveur, fidèles) et `html` (la page telle que le navigateur la rend : le DOM, ou le texte
    visible avec `rendu=True`). `lire_page` rend le seul `html` de cette réponse : les deux gestes sont le même.

    Le headless est détecté (Cloudflare, DataDome) : on lance toujours en headful, comme le mode `--identite`
    de Wisp. `proxy` : `http://hote:port`, sinon `WISP_PROXY` s'il est défini, sinon connexion directe. Lève
    `RuntimeError` si le défi ne passe pas (aucune page rendue à moitié).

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
            return _lire_detail(nav.new_page(), url, delai_defi_s, rendu)
        finally:
            nav.close()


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

    Le contenu seul (compatible avec les projets) ; pour décider — statut, en-têtes, octets, adresse finale —
    appeler `lire_page_detail`, qui fait exactement le même geste et rend la `Reponse` entière.
    `proxy` : `http://hote:port`, sinon `WISP_PROXY` s'il est défini, sinon connexion directe.
    `rendu` : rend le texte visible (`inner_text`) au lieu du HTML brut — utile quand le champ cherché est
    rendu côté client (React) et absent du HTML initial. Lève `RuntimeError` si le défi ne passe pas.

    `session` : nom d'une session ouverte au moins une fois par `ouvrir_session` (voir `wisp.sessions`) : la page
    est lue avec son profil persistant (cookies du login fait à la main). Le proxy et le site sont ceux de la
    session ; un `proxy` différent, un autre site ou une session prise par un autre processus lèvent
    `SessionRefusee`. Le profil est gardé après la lecture.
    """
    return lire_page_detail(
        url,
        proxy=proxy,
        channel=channel,
        delai_defi_s=delai_defi_s,
        rendu=rendu,
        session=session,
    ).html


def ouvrir_session(nom: str, *, proxy: str | None = None, channel: str = "chrome", url: str | None = None):
    """Voir `wisp.sessions.ouvrir_session` : ouvre le profil persistant, Chrome reste ouvert pour un login à la main."""
    return sessions.ouvrir_session(nom, proxy=proxy, channel=channel, url=url)


def fermer_session(nom: str) -> bool:
    """Voir `wisp.sessions.fermer_session` : ferme Chrome, garde le profil."""
    return sessions.fermer_session(nom)


__all__ = ["Reponse", "fermer_session", "lire_page", "lire_page_detail", "ouvrir_session"]
