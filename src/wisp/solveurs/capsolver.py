"""Adaptateur CapSolver : un service de résolution générique, optionnel.

Même contrat que SurSolver : import paresseux, clé reçue (jamais en recette), tout échec rendu comme un
`Resolution` en échec avec une cause nommée. La forme des tâches suit la documentation publique de
CapSolver (clé `type`, `websiteURL`, `websiteKey`) et reste minimale et défensive.
"""

from __future__ import annotations

from typing import Any

from ..defis.descripteur import DeFi, TypeDeFi
from .base import Resolution


class CapSolverSolveur:
    """Le solveur CapSolver, construit avec la clé de l'utilisateur."""

    nom = "capsolver"

    def __init__(self, cle: str) -> None:
        self._cle = cle

    def resoudre(self, defi: DeFi) -> Resolution:
        try:
            import capsolver  # type: ignore[import-not-found]
        except ImportError:
            return Resolution(False, cause="paquet_absent")
        tache = _tache(defi)
        if tache is None:
            return Resolution(False, cause="type_non_suivi")
        try:
            reponse = capsolver.solve({**tache, "apiKey": self._cle})
        except Exception as e:  # noqa: BLE001 — refus du service : cause nommée, jamais d'exception dehors
            return Resolution(False, cause=f"refuse: {type(e).__name__}")
        return _extraire(defi, reponse or {})


def _extraire(defi: DeFi, reponse: dict[str, Any]) -> Resolution:
    """Lit le résultat du service : cookie `datadome` pour un slider, sinon le jeton rendu."""
    solution = reponse.get("solution")
    if defi.type == TypeDeFi.DATADOME_SLIDER and isinstance(solution, dict) and solution.get("datadome"):
        return Resolution(True, cookie=str(solution["datadome"]))
    jeton = solution if isinstance(solution, str) else reponse.get("token")
    if jeton:
        return Resolution(True, jeton=str(jeton))
    return Resolution(False, cause="solution_vide")


def _tache(defi: DeFi) -> dict[str, Any] | None:
    """Le corps de tâche envoyé au service, selon le type du défi (minimal ; à ajuster sur la doc du service)."""
    if defi.type == TypeDeFi.DATADOME_SLIDER:
        return {"type": "DataDomeSliderTask", "websiteURL": defi.url, "captchaUrl": defi.captcha_url or defi.url}
    if defi.type == TypeDeFi.TURNSTILE:
        return {"type": "AntiTurnstileTaskProxyLess", "websiteURL": defi.url, "websiteKey": defi.sitekey}
    if defi.type in (TypeDeFi.RECAPTCHA_V2, TypeDeFi.RECAPTCHA_V3):
        return {"type": "ReCaptchaV2TaskProxyLess", "websiteURL": defi.url, "websiteKey": defi.sitekey}
    return None
