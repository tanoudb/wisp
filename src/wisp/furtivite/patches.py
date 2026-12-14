"""Orchestration des scripts de furtivité.

Charge les scripts JS, les paramètre avec le profil, et les injecte dans le contexte
navigateur via add_init_script (exécutés avant tout JS de la page).
"""

from __future__ import annotations

import json
from pathlib import Path

from ..profils.generateur import ProfilNavigateur
from .entetes import marques

SCRIPTS_DIR = Path(__file__).parent


def _charger_script(nom: str) -> str:
    """Charge un script JS depuis le répertoire furtivite/."""
    chemin = SCRIPTS_DIR / nom
    return chemin.read_text(encoding="utf-8")


def script_profil(profil: ProfilNavigateur) -> str:
    """Génère le script d'injection du profil dans window.__WISP_PROFIL__."""
    donnees = {
        "canvas_seed": profil.canvas_seed,
        "audio_seed": profil.audio_seed,
        "gpu_vendor": profil.gpu_vendor,
        "gpu_renderer": profil.gpu_renderer,
        "webgl_extensions": profil.webgl_extensions,
        "hardware_concurrency": profil.hardware_concurrency,
        "device_memory": profil.device_memory,
        "platform": profil.platform,
        "platform_name": profil.platform_name,
        "fonts": profil.fonts,
        "timezone": profil.timezone,
        "screen_width": profil.screen_width,
        "screen_height": profil.screen_height,
        "device_pixel_ratio": profil.device_pixel_ratio,
        "locale": profil.locale,
        # UA client hints : de quoi aligner `navigator.userAgentData` dans les workers sur la page
        # (sinon un SharedWorker révèle le vrai Chromium et platformVersion).
        "ua_brands": marques(profil.sec_ch_ua),
        "ua_full_version_list": marques(profil.sec_ch_ua, profil.chrome_full),
        "ua_platform_version": profil.os_version,
    }
    return f"window.__WISP_PROFIL__ = {json.dumps(donnees)};"


def scripts_furtivite(
    profil: ProfilNavigateur,
    canvas: bool = True,
    webgl: bool = True,
    audio: bool = True,
    navigateur: bool = True,
    environnement: bool = True,
    codecs: bool = True,
    polices: bool = True,
    headless: bool = True,
    automation: bool = True,
    workers: bool = True,
    cdp: bool = True,
    marqueur: bool = False,
) -> list[str]:
    """Retourne la liste ordonnée des scripts à injecter.

    L'ordre est important : le script profil d'abord, puis navigateur
    (qui définit natif()), puis les scripts qui l'utilisent.
    """
    scripts = [script_profil(profil)]

    if navigateur:
        scripts.append(_charger_script("navigateur.js"))

    # iframes.js (évasion iframe.contentWindow de puppeteer-extra-stealth) n'est plus injecté : add_init_script de
    # Patchright s'applique déjà aux iframes srcdoc (vérifié), et l'évasion est détectée par rebrowser
    # (`nativeTampering` : « returned the parent window from contentWindow »). Le fichier devient mort.

    if environnement:
        scripts.append(_charger_script("environnement.js"))

    if canvas:
        scripts.append(_charger_script("canvas.js"))

    if webgl:
        scripts.append(_charger_script("webgl.js"))

    if audio:
        scripts.append(_charger_script("audio.js"))

    if codecs:
        scripts.append(_charger_script("codecs.js"))

    if polices:
        scripts.append(_charger_script("polices.js"))

    if headless:
        scripts.append(_charger_script("headless.js"))

    if workers:
        scripts.append(_charger_script("workers.js"))

    if cdp:
        scripts.append(_charger_script("cdp.js"))

    if automation:
        scripts.append(_charger_script("automation.js"))

    if marqueur:
        # Diagnostic seulement (`marqueur: true`) : `automation.js` supprime `window.__WISP_PROFIL__` du
        # monde principal pour qu'aucun script du site ne lise l'empreinte ; la preuve d'injection le
        # repose après lui. Présent dans le monde principal = tous les scripts ont tourné, dans l'ordre.
        # Jamais pendant une récolte (un site lirait le nom du moteur).
        scripts.append(script_profil(profil))

    return scripts


def injecter(
    contexte,
    profil: ProfilNavigateur,
    *,
    webgpu_sans_adaptateur: bool = False,
    marqueur: bool = False,
    **kwargs,
) -> None:
    """Injecte tous les scripts de furtivité dans un contexte Playwright/Patchright.

    Concatène tous les scripts en un seul appel `add_init_script` : l'ordre des fichiers est celui de
    l'injection, et un seul script est posé par document. Mesuré (`scripts/mesure_injection_furtivite.py`,
    `docs/essais/injection-furtivite-2026-12-13.md`) : 79 523 o passent sans erreur, il n'y a donc **pas** de
    limite de 75 Ko par appel ; c'est `automation.js`, le dernier script, qui efface les marqueurs du moteur.
    """
    scripts = scripts_furtivite(profil, marqueur=marqueur, **kwargs)
    if webgpu_sans_adaptateur:  # Linux sans carte graphique : `requestAdapter()` → null, comme Chrome
        scripts.append(_charger_script("webgpu.js"))
    contexte.add_init_script("\n".join(scripts))
