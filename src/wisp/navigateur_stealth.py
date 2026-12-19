"""Navigateur stealth : abstraction multi-backend pour résoudre les défis WAF par JS.

Backends supportés (par ordre de préférence) :
1. **Camoufox** — Firefox patché, empreinte TLS Firefox native, pas de fuite Chromium
2. **CloakBrowser** — Chromium patché à la source (71 patchs), reCAPTCHA score 0.9
3. **Patchright** — Chromium patché (fallback, déjà installé)

Le module expose une interface unifiée pour :
- Ouvrir un contexte navigateur stealth (headless ou headful)
- Naviguer vers une URL et attendre la résolution du défi
- Extraire les cookies WAF résultants au format `CookieFarme`
- Fermer proprement le navigateur

Usage typique (cookie farming pour sites DataDome strict / AWS WAF) :

    from wisp.navigateur_stealth import ouvrir_stealth, farmer_cookies
    cookies = farmer_cookies("https://www.fnac.com/", proxy="socks5h://...")
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from enum import Enum
from typing import Any

log = logging.getLogger(__name__)


class Backend(Enum):
    CAMOUFOX = "camoufox"
    CLOAKBROWSER = "cloakbrowser"
    PATCHRIGHT = "patchright"


@dataclass
class ConfigStealth:
    """Configuration d'un contexte navigateur stealth."""

    headless: bool = True
    proxy: str | None = None
    user_agent: str | None = None
    locale: str = "fr-FR"
    viewport: tuple[int, int] = (1920, 1080)
    timeout_defi_s: float = 30.0
    backend: Backend | None = None  # None = auto-détection


def _backends_disponibles() -> list[Backend]:
    """Liste les backends installés, du plus stealth au moins stealth."""
    disponibles: list[Backend] = []

    try:
        import camoufox  # noqa: F401
        disponibles.append(Backend.CAMOUFOX)
    except ImportError:
        pass

    try:
        import cloakbrowser  # noqa: F401
        disponibles.append(Backend.CLOAKBROWSER)
    except ImportError:
        pass

    try:
        import patchright  # noqa: F401
        disponibles.append(Backend.PATCHRIGHT)
    except ImportError:
        pass

    return disponibles


def _choisir_backend(prefere: Backend | None = None) -> Backend:
    """Choisit le meilleur backend disponible."""
    disponibles = _backends_disponibles()
    if not disponibles:
        raise RuntimeError(
            "Aucun navigateur stealth installé. "
            "Installer : uv pip install camoufox (recommandé) "
            "ou uv pip install cloakbrowser"
        )

    if prefere and prefere in disponibles:
        return prefere

    return disponibles[0]


def _contexte_camoufox(config: ConfigStealth) -> Any:
    """Crée un contexte navigateur Camoufox (Firefox stealth)."""
    from camoufox.sync_api import Camoufox

    kwargs: dict[str, Any] = {
        "headless": config.headless,
        "locale": config.locale,
    }

    if config.proxy:
        proto, _, reste = config.proxy.partition("://")
        hote_port = reste.split("@")[-1] if "@" in reste else reste
        hote, _, port_str = hote_port.rpartition(":")
        kwargs["proxy"] = {
            "server": f"{proto}://{hote}:{port_str}",
        }

    return Camoufox(**kwargs)


def _contexte_cloakbrowser(config: ConfigStealth) -> Any:
    """Crée un contexte navigateur CloakBrowser (Chromium patché)."""
    from cloakbrowser.sync_api import CloakBrowser

    kwargs: dict[str, Any] = {
        "headless": config.headless,
    }

    if config.proxy:
        kwargs["proxy"] = {"server": config.proxy}

    ctx = CloakBrowser(**kwargs)
    return ctx


def _contexte_patchright(config: ConfigStealth) -> Any:
    """Crée un contexte navigateur Patchright (fallback)."""
    from patchright.sync_api import sync_playwright

    pw = sync_playwright().start()
    navigateur = pw.chromium.launch(
        headless=config.headless,
        channel="chrome",
    )

    ctx_opts: dict[str, Any] = {
        "locale": config.locale,
        "viewport": {"width": config.viewport[0], "height": config.viewport[1]},
    }
    if config.proxy:
        ctx_opts["proxy"] = {"server": config.proxy}
    if config.user_agent:
        ctx_opts["user_agent"] = config.user_agent

    contexte = navigateur.new_context(**ctx_opts)
    contexte._pw = pw  # type: ignore[attr-defined]  # pour fermeture propre
    contexte._navigateur = navigateur  # type: ignore[attr-defined]
    return contexte


@dataclass
class ContexteStealth:
    """Contexte navigateur stealth avec gestion du cycle de vie."""

    backend: Backend
    contexte: Any  # BrowserContext ou équivalent
    _pw: Any = None  # Playwright instance (patchright only)
    _navigateur: Any = None  # Browser instance (patchright only)
    _cm: Any = None  # context manager (camoufox/cloakbrowser)

    def nouvelle_page(self) -> Any:
        """Crée une nouvelle page dans le contexte."""
        return self.contexte.new_page()

    def cookies(self) -> list[dict[str, Any]]:
        """Tous les cookies du contexte."""
        if self.backend == Backend.CAMOUFOX and hasattr(self.contexte, "contexts"):
            ctxs = self.contexte.contexts
            if ctxs:
                return ctxs[0].cookies()
            return []
        return self.contexte.cookies()

    def cookies_pour_hote(self, hote: str) -> dict[str, str]:
        """Cookies filtrés pour un hôte (matching RFC 6265)."""
        cible = hote.lower().rstrip(".")
        resultat: dict[str, str] = {}
        for c in self.cookies():
            domaine = c.get("domain", "")
            if not domaine:
                continue
            d = domaine.lstrip(".").lower().rstrip(".")
            if cible == d or cible.endswith("." + d):
                resultat[c["name"]] = c["value"]
        return resultat

    def fermer(self) -> None:
        """Ferme le contexte et le navigateur."""
        try:
            if self._cm is not None:
                self._cm.__exit__(None, None, None)
            elif self._navigateur is not None:
                self.contexte.close()
                self._navigateur.close()
                if self._pw is not None:
                    self._pw.stop()
        except Exception:
            log.debug("fermeture contexte stealth", exc_info=True)


def ouvrir_stealth(config: ConfigStealth | None = None) -> ContexteStealth:
    """Ouvre un contexte navigateur stealth avec le meilleur backend disponible."""
    if config is None:
        config = ConfigStealth()

    backend = _choisir_backend(config.backend)
    log.info("navigateur stealth : backend %s", backend.value)

    if backend == Backend.CAMOUFOX:
        cm = _contexte_camoufox(config)
        ctx = cm.__enter__()
        return ContexteStealth(backend=backend, contexte=ctx, _cm=cm)

    elif backend == Backend.CLOAKBROWSER:
        cm = _contexte_cloakbrowser(config)
        ctx = cm.__enter__()
        return ContexteStealth(backend=backend, contexte=ctx, _cm=cm)

    else:
        ctx = _contexte_patchright(config)
        return ContexteStealth(
            backend=backend,
            contexte=ctx,
            _pw=getattr(ctx, "_pw", None),
            _navigateur=getattr(ctx, "_navigateur", None),
        )


# ── Cookie farming ──────────────────────────────────────────────────────


def _attendre_defi(page: Any, timeout_s: float = 30.0) -> bool:
    """Attend que le défi WAF soit résolu (la page charge son contenu réel).

    Heuristiques :
    - Disparition du challenge DataDome (iframe #datadome)
    - Disparition du challenge Cloudflare (div #challenge-running)
    - Disparition du challenge AWS WAF (meta refresh + 202)
    - Le document.readyState passe à 'complete' ET le body a du contenu
    """
    debut = time.monotonic()

    while time.monotonic() - debut < timeout_s:
        try:
            # Vérifier si la page a du contenu réel (pas un challenge)
            etat = page.evaluate("""() => {
                const body = document.body;
                if (!body) return {pret: false, raison: 'pas de body'};

                // DataDome challenge
                const dd = document.getElementById('datadome');
                if (dd) return {pret: false, raison: 'datadome'};

                // Cloudflare challenge
                const cf = document.getElementById('challenge-running')
                    || document.getElementById('cf-challenge-running');
                if (cf) return {pret: false, raison: 'cloudflare'};

                // Akamai Bot Manager challenge
                const ak = document.getElementById('sec-cpt-if')
                    || document.querySelector('iframe[src*="akamaihd"]');
                if (ak) return {pret: false, raison: 'akamai'};

                // PerimeterX challenge
                const px = document.getElementById('px-captcha')
                    || document.querySelector('[data-px-captcha]');
                if (px) return {pret: false, raison: 'perimeterx'};

                // Shape Security challenge (F5)
                const shape = document.querySelector('script[src*="rst.js"]');
                if (shape && body.innerText.length < 500) {
                    return {pret: false, raison: 'shape'};
                }

                // AWS WAF challenge (HTTP 202 + meta refresh)
                const meta = document.querySelector('meta[http-equiv="refresh"]');
                if (meta && body.innerText.length < 500) {
                    return {pret: false, raison: 'aws_waf'};
                }

                // Page vide ou minuscule = encore en chargement
                if (body.innerText.length < 100) {
                    return {pret: false, raison: 'contenu_court'};
                }

                return {pret: true, raison: 'ok'};
            }""")

            if etat.get("pret"):
                log.debug("défi résolu après %.1fs", time.monotonic() - debut)
                return True

            log.debug("défi en cours : %s", etat.get("raison", "?"))

        except Exception:
            pass

        time.sleep(1.0)

    log.warning("timeout défi après %.0fs", timeout_s)
    return False


def farmer_cookies(
    url: str,
    *,
    proxy: str | None = None,
    backend: Backend | None = None,
    headless: bool = True,
    timeout_s: float = 30.0,
) -> "CookieFarme | None":
    """Ouvre un navigateur stealth, charge l'URL, attend le défi, extrait les cookies.

    Retourne un CookieFarme prêt pour le pipeline masse.py, ou None si échec.
    """
    from urllib.parse import urlsplit

    from .ferme_cookies import CookieFarme

    config = ConfigStealth(
        headless=headless,
        proxy=proxy,
        backend=backend,
        timeout_defi_s=timeout_s,
    )

    parties = urlsplit(url)
    hote = parties.hostname or ""

    ctx = ouvrir_stealth(config)
    try:
        page = ctx.nouvelle_page()

        log.info("farming stealth %s → %s (backend=%s)", hote, url, ctx.backend.value)
        page.goto(url, wait_until="domcontentloaded", timeout=int(timeout_s * 1000))

        resolu = _attendre_defi(page, timeout_s)
        if not resolu:
            log.warning("farming échoué pour %s : défi non résolu", hote)
            return None

        cookies = ctx.cookies_pour_hote(hote)
        if not cookies:
            log.warning("farming %s : aucun cookie obtenu", hote)
            return None

        ua = page.evaluate("() => navigator.userAgent")

        log.info(
            "farming réussi pour %s : %d cookies (backend=%s)",
            hote, len(cookies), ctx.backend.value,
        )

        return CookieFarme(
            hote=hote,
            cookies=cookies,
            empreinte=f"stealth-{ctx.backend.value}",
            user_agent=ua or "",
            ttl_s=1800.0,  # 30 min par défaut pour les cookies stealth
        )

    except Exception as exc:
        log.error("farming stealth %s : %s", hote, exc)
        return None

    finally:
        ctx.fermer()


def farmer_multiple(
    urls: list[str],
    *,
    proxy: str | None = None,
    backend: Backend | None = None,
    headless: bool = True,
) -> list["CookieFarme"]:
    """Farme des cookies pour plusieurs hôtes avec un seul contexte navigateur.

    Plus efficace que farmer_cookies() en boucle : un seul navigateur,
    un onglet par site.
    """
    from urllib.parse import urlsplit

    from .ferme_cookies import CookieFarme

    config = ConfigStealth(headless=headless, proxy=proxy, backend=backend)
    ctx = ouvrir_stealth(config)
    resultats: list[CookieFarme] = []

    try:
        for url in urls:
            parties = urlsplit(url)
            hote = parties.hostname or ""

            try:
                page = ctx.nouvelle_page()
                page.goto(url, wait_until="domcontentloaded", timeout=30000)

                if _attendre_defi(page, 30.0):
                    cookies = ctx.cookies_pour_hote(hote)
                    if cookies:
                        ua = page.evaluate("() => navigator.userAgent")
                        resultats.append(CookieFarme(
                            hote=hote,
                            cookies=cookies,
                            empreinte=f"stealth-{ctx.backend.value}",
                            user_agent=ua or "",
                            ttl_s=1800.0,
                        ))
                        log.info("farmé %s : %d cookies", hote, len(cookies))
                    else:
                        log.warning("farmé %s : 0 cookies", hote)
                else:
                    log.warning("farmé %s : défi non résolu", hote)

                page.close()

            except Exception as exc:
                log.warning("farming %s : %s", hote, exc)

    finally:
        ctx.fermer()

    return resultats
