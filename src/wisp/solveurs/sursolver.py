"""Adaptateur SurSolver : un client d'un service de résolution payant, optionnel.

Le paquet `sursolver` n'est importé qu'ici, paresseusement, au moment de résoudre : sans lui, `resoudre`
rend un échec nommé `paquet_absent` et Wisp tourne quand même. La clé vient de l'utilisateur (variable
d'environnement ou fichier), jamais d'une recette : ce module n'en connaît pas la source, il la reçoit.

La forme exacte des tâches suit la documentation publique de SurSolver (clé `type`, `websiteURL`,
`websiteKey` pour Turnstile/reCAPTCHA, `captchaUrl` pour DataDome) ; elle est volontairement minimale et
défensive : tout échec du service est rendu comme un `Resolution` en échec, jamais comme une exception.
"""

from __future__ import annotations

from typing import Any

from ..defis.descripteur import DeFi, TypeDeFi
from .base import Resolution


class SurSolverSolveur:
    """Le solveur SurSolver, construit avec la clé de l'utilisateur."""

    nom = "sursolver"

    def __init__(self, cle: str) -> None:
        self._cle = cle

    def resoudre(self, defi: DeFi) -> Resolution:
        try:
            from sursolver import SurSolver  # type: ignore[import-not-found]
        except ImportError:
            return Resolution(False, cause="paquet_absent")
        tache = _tache(defi)
        if tache is None:
            return Resolution(False, cause="type_non_suivi")
        try:
            resultat = SurSolver(self._cle).solve(tache)
        except Exception as e:  # noqa: BLE001 — le service a refusé : cause nommée, jamais d'exception dehors
            return Resolution(False, cause=f"refuse: {type(e).__name__}")
        solution = getattr(resultat, "solution", None) or {}
        # DataDome : le service rend le cookie de session sous la clé `datadome`.
        if defi.type == TypeDeFi.DATADOME_SLIDER and solution.get("datadome"):
            return Resolution(True, cookie=str(solution["datadome"]))
        jeton = solution.get("token") or solution.get("gRecaptchaResponse") or solution.get("turnstileToken")
        if jeton:
            return Resolution(True, jeton=str(jeton))
        return Resolution(False, cause="solution_vide")


def _tache(defi: DeFi) -> dict[str, Any] | None:
    """Le corps de tâche envoyé au service, selon le type du défi (minimal ; à ajuster sur la doc du service)."""
    if defi.type == TypeDeFi.DATADOME_SLIDER:
        return {
            "type": "DataDomeSlider",
            "websiteURL": defi.url,
            "captchaUrl": defi.captcha_url or defi.url,
        }
    if defi.type == TypeDeFi.TURNSTILE:
        return {"type": "TurnstileTask", "websiteURL": defi.url, "websiteKey": defi.sitekey}
    if defi.type in (TypeDeFi.RECAPTCHA_V2, TypeDeFi.RECAPTCHA_V3):
        return {"type": "ReCaptchaV2Task", "websiteURL": defi.url, "websiteKey": defi.sitekey}
    return None
