"""Persistance des cookies WAF entre sessions d'une même identité.

Les cookies de défi (`cf_clearance`, `datadome`, `_abck`, etc.) ont un TTL limité mais suffisant
pour éviter de repasser un challenge à chaque nouvelle session navigateur. Ce module les persiste
sur disque, indexés par (nom du profil, hôte), avec un TTL par défaut de 30 minutes.
"""

from __future__ import annotations

import json
import logging
import time
from pathlib import Path

from ..reglages import outputs
from ..transport import COOKIES_DE_DEFI

log = logging.getLogger(__name__)

TTL_DEFAUT_S = 1800  # 30 minutes


def _chemin_cookies(nom_profil: str) -> Path:
    return outputs() / "cookies_waf" / f"{nom_profil}.json"


def sauver(nom_profil: str, hote: str, cookies: dict[str, str]) -> None:
    """Persiste les cookies WAF d'un hôte pour un profil donné."""
    waf = {nom: val for nom, val in cookies.items() if COOKIES_DE_DEFI.match(nom)}
    if not waf:
        return
    chemin = _chemin_cookies(nom_profil)
    chemin.parent.mkdir(parents=True, exist_ok=True)
    try:
        donnees = json.loads(chemin.read_text()) if chemin.exists() else {}
    except (json.JSONDecodeError, OSError):
        donnees = {}
    donnees[hote] = {"cookies": waf, "timestamp": time.time()}
    try:
        chemin.write_text(json.dumps(donnees, ensure_ascii=False, indent=2))
    except OSError as e:
        log.warning("cookies WAF non persistés pour %s/%s : %s", nom_profil, hote, e)


def charger(nom_profil: str, hote: str, ttl_s: float = TTL_DEFAUT_S) -> dict[str, str]:
    """Charge les cookies WAF persistés pour un profil et un hôte, si encore valides."""
    chemin = _chemin_cookies(nom_profil)
    if not chemin.exists():
        return {}
    try:
        donnees = json.loads(chemin.read_text())
    except (json.JSONDecodeError, OSError):
        return {}
    entree = donnees.get(hote)
    if not entree:
        return {}
    if time.time() - entree.get("timestamp", 0) > ttl_s:
        return {}
    return entree.get("cookies", {})


def purger(nom_profil: str) -> None:
    """Supprime tous les cookies persistés d'un profil (profil grillé, réinitialisation)."""
    chemin = _chemin_cookies(nom_profil)
    if chemin.exists():
        chemin.unlink(missing_ok=True)
