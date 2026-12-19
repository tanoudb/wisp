"""Sessions persistantes (P4) : un profil Chrome qui dure, pour se connecter UNE fois à la main puis relire.

Disposition (`WISP_SESSIONS`, sinon `<outputs()>/sessions` — donc sous `WISP_RACINE` quand un projet embarque le
moteur —, jamais `~/.wisp/sessions`) :

    <racine_sessions()>/<nom>/session.json   nom, date de création, site (hôte), proxy (adresse seule, jamais
                                             d'identifiants)
                   chrome/                  dossier de profil de Chrome (cookies, stockage) : 0700
                   verrou                   un seul processus à la fois sur une session

Garde-fous, tenus ici et non laissés aux appelants :
- le login est À LA MAIN : ce module n'a ni champ identifiant ni mot de passe, il ouvre la fenêtre et s'efface ;
- une session = un site : le premier site lu (ou donné à l'ouverture) est noté, tout autre hôte est refusé ;
- le proxy est celui de la session : noté à l'ouverture, imposé ensuite ; un autre est refusé, jamais substitué ;
- aucun jeton de contournement n'est repris : on ne garde que ce que Chrome garde dans son profil.

Les fonctions de chemin, de verrou et de notation sont pures (aucun navigateur) ; seul `_lancer_contexte` lance Chrome.
"""

from __future__ import annotations

import fcntl
import json
import os
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast
from urllib.parse import urlsplit

from .proxy_identite import ProxyInvalide, analyser
from .reglages import outputs

if TYPE_CHECKING:  # le type du proxy de Patchright : lui s'importe au lancement du navigateur
    from patchright.sync_api import ProxySettings

NOM_VALIDE = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")
FICHIER_SESSION = "session.json"


class SessionRefusee(RuntimeError):
    """La session ne peut pas servir (déjà prise par un autre processus, autre site, autre proxy)."""


def verifier_nom(nom: str) -> str:
    if not isinstance(nom, str) or not NOM_VALIDE.fullmatch(nom):
        raise ValueError(
            f"nom de session invalide : {nom!r} (minuscules, chiffres et tirets, 40 caractères au plus, "
            "commence par une lettre ou un chiffre)"
        )
    return nom


def racine_sessions() -> Path:
    """Le dossier des sessions : `WISP_SESSIONS`, sinon `<outputs()>/sessions` — donc `<racine()>/outputs/sessions`, et
    sous `WISP_RACINE` (`<projet>/var/wisp/outputs/sessions`) quand un projet embarque le moteur. Jamais
    `~/.wisp/sessions` : un projet embarqué n'écrit pas dans le HOME de l'utilisateur. Un Wisp installé sans variable
    écrit dans l'état de l'utilisateur (`~/.local/state/wisp/outputs/sessions`), comme le reste de ses fichiers.
    """
    valeur = os.environ.get("WISP_SESSIONS", "").strip()
    return Path(valeur).expanduser() if valeur else outputs() / "sessions"


def dossier_session(nom: str, *, creer: bool = False) -> Path:
    """Le dossier de la session `nom`. Avec `creer` : créé en 0700 (racine comprise), droits resserrés s'il existait.
    Un lien symbolique n'est jamais suivi (le dossier d'une session ne doit pas pointer ailleurs)."""
    dossier = racine_sessions() / verifier_nom(nom)
    if dossier.is_symlink():
        raise SessionRefusee(f"dossier de la session {nom!r} : lien symbolique refusé")
    if creer:
        dossier.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        dossier.mkdir(exist_ok=True, mode=0o700)
        dossier.chmod(0o700)
        profil = dossier / "chrome"
        profil.mkdir(exist_ok=True, mode=0o700)
        profil.chmod(0o700)
    return dossier


def dossier_profil(nom: str) -> Path:
    return dossier_session(nom) / "chrome"


def prendre_verrou(dossier: Path):
    """Prend le verrou exclusif de la session (non bloquant) et rend le fichier ouvert ; `liberer_verrou` le rend.
    Lève `SessionRefusee` si un autre processus (ou un autre objet de ce processus) la tient."""
    verrou = (dossier / "verrou").open("a+")
    try:
        fcntl.flock(verrou, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        verrou.close()
        raise SessionRefusee(f"session {dossier.name!r} déjà utilisée par un autre lancement (verrou pris)") from None
    return verrou


def liberer_verrou(verrou) -> None:
    if verrou is None:
        return
    try:
        fcntl.flock(verrou, fcntl.LOCK_UN)
    finally:
        verrou.close()


# ── Notes de la session (session.json) : site et proxy ──────────────────────


def lire_notes(dossier: Path) -> dict[str, Any]:
    try:
        donnees = json.loads((dossier / FICHIER_SESSION).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return donnees if isinstance(donnees, dict) else {}


def _ecrire_notes(dossier: Path, donnees: dict[str, Any]) -> None:
    fichier = dossier / FICHIER_SESSION
    temporaire = fichier.with_suffix(".tmp")
    descripteur = os.open(temporaire, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
    with os.fdopen(descripteur, "w", encoding="utf-8") as f:
        json.dump(donnees, f, ensure_ascii=False, indent=2)
    os.replace(temporaire, fichier)


def hote_de(url: str) -> str:
    """L'hôte (minuscules) d'une URL http(s) ; `ValueError` sinon."""
    morceaux = urlsplit(url)
    if morceaux.scheme not in ("http", "https") or not morceaux.hostname:
        raise ValueError(f"URL http(s) attendue : {url!r}")
    return morceaux.hostname.lower()


def meme_site(hote: str, site: str) -> bool:
    """`hote` est le site noté ou l'un de ses sous-domaines."""
    return hote == site or hote.endswith("." + site)


def verifier_proxy(proxy: str | None) -> str | None:
    """Le proxy tel qu'on le note : adresse seule (`analyser` refuse les identifiants dans l'adresse). None = direct."""
    if proxy is None:
        return None
    try:
        analyser(proxy)
    except ProxyInvalide as erreur:
        raise ValueError(f"proxy de session refusé : {erreur}") from None
    return proxy


def initialiser(dossier: Path, nom: str, proxy: str | None, site: str | None) -> dict[str, Any]:
    """Crée les notes (1re ouverture) ou vérifie qu'on ne change ni de proxy ni de site (réouverture).

    Réouverture : `proxy=None` reprend celui de la session ; un proxy différent est refusé. Un site donné doit être
    celui déjà noté ; sans site noté, `site` le fixe."""
    notes = lire_notes(dossier)
    nom_proxy = verifier_proxy(proxy)
    if not notes:
        creee = datetime.now(UTC).isoformat(timespec="seconds")
        notes = {"nom": nom, "creee_le": creee, "site": site, "proxy": nom_proxy}
        _ecrire_notes(dossier, notes)
        return notes
    if nom_proxy is not None and nom_proxy != notes.get("proxy"):
        raise SessionRefusee(f"session {nom!r} : son proxy est fixé à l'ouverture, un autre est refusé")
    if site is not None:
        notes = verifier_ou_noter_site(dossier, site)
    return notes


def verifier_ou_noter_site(dossier: Path, hote: str) -> dict[str, Any]:
    """Une session = un site : note `hote` s'il n'y en a pas encore, sinon refuse un autre site
    (sous-domaines admis)."""
    notes = lire_notes(dossier)
    site = notes.get("site")
    if site and not meme_site(hote, site):
        raise SessionRefusee(f"session {dossier.name!r} réservée à {site} : {hote} refusé (une session = un site)")
    if not site:
        notes = {**notes, "site": hote}
        _ecrire_notes(dossier, notes)
    return notes


# ── Sessions ouvertes dans ce processus ─────────────────────────────────────


@dataclass
class Session:
    """Une session dont le navigateur est ouvert dans ce processus. `fermer()` ferme Chrome, garde le profil."""

    nom: str
    dossier: Path
    proxy: str | None
    contexte: Any = field(repr=False, default=None)
    _pilote: Any = field(repr=False, default=None)
    _verrou: Any = field(repr=False, default=None)

    @property
    def site(self) -> str | None:
        return lire_notes(self.dossier).get("site")

    def fermer(self) -> None:
        """Ferme le navigateur (même s'il l'a été à la main) et rend le verrou ; le profil reste pour
        la prochaine fois."""
        _OUVERTES.pop(self.nom, None)
        try:
            if self.contexte is not None:
                try:
                    self.contexte.close()
                except Exception:
                    pass  # fenêtre déjà fermée par l'utilisateur
            if self._pilote is not None:
                try:
                    self._pilote.stop()
                except Exception:
                    pass
        finally:
            self.contexte = self._pilote = None
            liberer_verrou(self._verrou)
            self._verrou = None


_OUVERTES: dict[str, Session] = {}


def extraire_cookies_http(session: Session, hote: str | None = None) -> dict[str, str]:
    """Extrait les cookies du navigateur pour un hôte donné, au format {nom: valeur}.

    Si `hote` est None, utilise le site de la session.
    Les cookies sont ceux de Chrome (profil persistant) : session authentifiée incluse.
    """
    if session.contexte is None:
        raise SessionRefusee(f"session {session.nom!r} : navigateur fermé")
    cible = hote or session.site
    if not cible:
        raise SessionRefusee(f"session {session.nom!r} : aucun hôte cible")
    tous = session.contexte.cookies()
    cible_n = cible.lower().rstrip(".")
    resultat: dict[str, str] = {}
    for c in tous:
        domaine = c.get("domain", "")
        if not domaine:
            continue
        d = domaine.lstrip(".").lower().rstrip(".")
        if cible_n == d or cible_n.endswith("." + d):
            resultat[c["name"]] = c["value"]
    return resultat


_NOMS_COOKIES_SESSION = frozenset({
    "session", "sessionid", "session_id", "sid", "connect.sid",
    "phpsessid", "jsessionid", "asp.net_sessionid", "csrf_token",
    "_csrf", "token", "access_token", "auth", "auth_token",
})

_MOTIFS_REDIRECT_LOGIN = re.compile(
    r"login|signin|sign-in|sign_in|connexion|authentification|auth/|oauth|sso",
    re.IGNORECASE,
)


def session_expiree(session: Session, hote: str | None = None) -> bool:
    """Vérifie si la session authentifiée semble expirée.

    Heuristique : si les cookies de session connus (sessionid, token, auth…)
    ont disparu alors qu'ils étaient présents, la session est probablement expirée.
    Retourne True si aucun cookie de session n'est trouvé pour l'hôte.
    """
    cookies = extraire_cookies_http(session, hote)
    if not cookies:
        return True
    noms = {n.lower() for n in cookies}
    return not noms.intersection(_NOMS_COOKIES_SESSION)


def detecter_redirect_login(url_finale: str) -> bool:
    """Détecte si une URL finale est une page de login (redirection post-expiration)."""
    return bool(_MOTIFS_REDIRECT_LOGIN.search(url_finale))


def cookies_pour_masse(session: Session, hote: str | None = None) -> "CookieFarme":
    """Extrait les cookies d'une session authentifiée au format CookieFarme pour masse.py.

    Retourne un CookieFarme avec TTL=3600s (les cookies de session durent longtemps).
    Le User-Agent du navigateur est capturé pour que masse.py l'utilise — un cookie
    posé par Chrome 131 envoyé avec un UA Firefox est un signal de fraude trivial.
    """
    from .ferme_cookies import CookieFarme

    cible = hote or session.site
    if not cible:
        raise SessionRefusee(f"session {session.nom!r} : aucun hôte cible")
    cookies = extraire_cookies_http(session, cible)
    if not cookies:
        raise SessionRefusee(f"session {session.nom!r} : aucun cookie pour {cible}")

    # Capturer le User-Agent du navigateur de session pour cohérence cookie/UA
    ua = ""
    if session.contexte is not None:
        try:
            pages = session.contexte.pages
            if pages:
                ua = pages[0].evaluate("navigator.userAgent")
        except Exception:
            pass
    return CookieFarme(
        hote=cible,
        cookies=cookies,
        empreinte="session",
        user_agent=ua,
        ttl_s=3600.0,
    )


def options_proxy(proxy: str | None) -> dict[str, str] | None:
    return {"server": proxy} if proxy else None


def _lancer_contexte(profil: Path, proxy: str | None, channel: str | None):
    """Lance Chrome headful sur un profil persistant. Rend (pilote, contexte). Le headless est détecté : jamais.

    Le canal est celui que le moteur calcule (`moteur.canal_pour_la_machine`) : sous Linux sans Google Chrome,
    `chrome` retombe sur le Chromium de Patchright au lieu d'échouer ; `None` lance le Chromium embarqué."""
    from patchright.sync_api import sync_playwright

    from .moteur import canal_pour_la_machine

    pilote = sync_playwright().start()
    try:
        contexte = pilote.chromium.launch_persistent_context(
            str(profil),
            headless=False,
            channel=canal_pour_la_machine(channel),
            proxy=cast("ProxySettings | None", options_proxy(proxy)),
        )
    except BaseException:
        pilote.stop()
        raise
    return pilote, contexte


def session_ouverte(nom: str) -> Session | None:
    return _OUVERTES.get(nom)


def ouvrir_session(
    nom: str, *, proxy: str | None = None, channel: str | None = "chrome", url: str | None = None
) -> Session:
    """Ouvre le profil persistant `nom` en Chrome headful et LAISSE le navigateur ouvert : l'utilisateur s'y connecte
    à la main (Wisp ne saisit jamais d'identifiant). `url` : page à afficher, et site de la session s'il n'en a pas.

    `proxy` : `http://hote:port`, sinon `WISP_PROXY`, sinon direct ; fixé à la première ouverture. Rend la `Session` ;
    `fermer_session(nom)` (ou `session.fermer()`) ferme Chrome et garde le profil.
    `channel` : le navigateur lancé, calculé comme le moteur (`moteur.canal_pour_la_machine`) — sous Linux sans
    Google Chrome, `chrome` (défaut) retombe sur le Chromium de Patchright au lieu d'échouer ; `None` lance le
    Chromium embarqué."""
    verifier_nom(nom)
    if nom in _OUVERTES:
        raise SessionRefusee(f"session {nom!r} déjà ouverte dans ce processus")
    site = hote_de(url) if url else None
    dossier = dossier_session(nom, creer=True)
    verrou = prendre_verrou(dossier)
    try:
        notes = initialiser(
            dossier, nom, proxy or (None if lire_notes(dossier) else os.environ.get("WISP_PROXY")), site
        )
        proxy_session = notes.get("proxy")
        pilote, contexte = _lancer_contexte(dossier / "chrome", proxy_session, channel)
    except BaseException:
        liberer_verrou(verrou)
        raise
    session = Session(nom, dossier, proxy_session, contexte, pilote, verrou)
    _OUVERTES[nom] = session
    if url:
        page = contexte.pages[0] if contexte.pages else contexte.new_page()
        page.goto(url, timeout=45000)
    return session


def fermer_session(nom: str) -> bool:
    """Ferme le navigateur de la session `nom` et garde le profil. Rend False si elle n'est pas ouverte ici."""
    session = _OUVERTES.get(verifier_nom(nom))
    if session is None:
        return False
    session.fermer()
    return True
