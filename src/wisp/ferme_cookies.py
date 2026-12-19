"""Ferme à cookies : résout les défis WAF par navigateur et alimente les workers HTTP.

Principe : un site protégé par DataDome/Cloudflare exige que le visiteur exécute du JavaScript
et/ou résolve un CAPTCHA. Le cookie résultant (`datadome`, `cf_clearance`, etc.) prouve que le
défi a été passé. Ce cookie est ensuite réutilisable par des requêtes HTTP pures (curl_cffi),
sans navigateur, pendant toute sa durée de vie (5-30 min selon le WAF).

Architecture pour 1-2 IP :
1. Un fermier (navigateur) résout un défi → produit un cookie + l'empreinte TLS utilisée
2. N workers HTTP reprennent ce cookie et font des centaines de requêtes
3. Quand le cookie expire ou qu'un worker reçoit un challenge → le fermier en produit un neuf
4. Les cookies sont indexés par (empreinte, hôte)

Le fermier tourne en tâche de fond et maintient un stock de cookies frais.
"""

from __future__ import annotations

import logging
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Any

from .profils.cookies_waf import charger, sauver, TTL_DEFAUT_S
from .transport import COOKIES_DE_DEFI

log = logging.getLogger(__name__)

# Un cookie est considéré « frais » tant qu'il lui reste au moins ce temps de vie
MARGE_FRAICHEUR_S = 120.0  # 2 minutes avant expiration → on re-farme


@dataclass
class CookieFarme:
    """Un cookie WAF produit par le fermier."""

    hote: str
    cookies: dict[str, str]
    empreinte: str  # l'impersonate utilisé pour le farming
    user_agent: str
    farme_a: float = field(default_factory=time.time)
    ttl_s: float = TTL_DEFAUT_S
    utilisations: int = 0

    @property
    def frais(self) -> bool:
        return time.time() - self.farme_a < self.ttl_s - MARGE_FRAICHEUR_S

    @property
    def age_s(self) -> float:
        return time.time() - self.farme_a

    @property
    def reste_s(self) -> float:
        return max(0, self.ttl_s - (time.time() - self.farme_a))


class StockCookies:
    """Stock thread-safe de cookies farmés, indexés par hôte.

    Les workers HTTP tirent un cookie frais du stock. Quand le stock est vide ou que
    tous les cookies sont périmés, les workers attendent qu'un fermier en produise.
    """

    def __init__(self) -> None:
        self._par_hote: dict[str, deque[CookieFarme]] = {}
        self._verrou = threading.Lock()
        self._disponible = threading.Event()

    def deposer(self, cookie: CookieFarme) -> None:
        """Le fermier dépose un cookie frais."""
        with self._verrou:
            if cookie.hote not in self._par_hote:
                self._par_hote[cookie.hote] = deque()
            self._par_hote[cookie.hote].append(cookie)
            self._disponible.set()
        log.info(
            "cookie farmé pour %s (empreinte=%s, TTL=%ds)",
            cookie.hote, cookie.empreinte, cookie.ttl_s,
        )

    def tirer(self, hote: str, timeout_s: float = 60.0) -> CookieFarme | None:
        """Un worker tire le cookie le plus frais pour cet hôte. Attend si le stock est vide."""
        debut = time.monotonic()
        while time.monotonic() - debut < timeout_s:
            with self._verrou:
                file = self._par_hote.get(hote)
                if file:
                    # Nettoyer les périmés
                    while file and not file[0].frais:
                        file.popleft()
                    if file:
                        cookie = file[0]  # on partage le même cookie entre workers
                        cookie.utilisations += 1
                        return cookie
            self._disponible.wait(timeout=2.0)
            self._disponible.clear()
        return None

    def invalider(self, cookie: CookieFarme) -> None:
        """Un worker signale qu'un cookie ne marche plus (re-challenge reçu)."""
        with self._verrou:
            file = self._par_hote.get(cookie.hote)
            if file:
                try:
                    file.remove(cookie)
                except ValueError:
                    pass

    def stats(self) -> dict[str, Any]:
        with self._verrou:
            return {
                hote: {
                    "total": len(file),
                    "frais": sum(1 for c in file if c.frais),
                    "utilisations": sum(c.utilisations for c in file),
                }
                for hote, file in self._par_hote.items()
            }

    def besoin_de_farming(self, hote: str, seuil: int = 2) -> bool:
        """Vrai s'il faut farmer de nouveaux cookies pour cet hôte.

        Seuil à 2 : on maintient toujours un cookie de secours prêt pendant
        que le cookie actif est consommé par les workers.
        """
        with self._verrou:
            file = self._par_hote.get(hote)
            if not file:
                return True
            frais = sum(1 for c in file if c.frais)
            return frais < seuil


# ── Fermier stealth en tâche de fond ────────────────────────────────────


class FermierStealth:
    """Boucle de farming qui maintient un stock de cookies frais via navigateur stealth.

    Usage :
        stock = StockCookies()
        fermier = FermierStealth(stock, ["www.fnac.com", "www.seloger.com"])
        fermier.demarrer()
        # ... les workers tirent du stock ...
        fermier.arreter()
    """

    def __init__(
        self,
        stock: StockCookies,
        hotes: list[str],
        *,
        proxy: str | None = None,
        intervalle_s: float = 300.0,
        headless: bool = True,
    ) -> None:
        self.stock = stock
        self.hotes = hotes
        self.proxy = proxy
        self.intervalle_s = intervalle_s
        self.headless = headless
        self._actif = threading.Event()
        self._fil: threading.Thread | None = None

    def _boucle(self) -> None:
        from .navigateur_stealth import farmer_cookies

        log.info("fermier stealth démarré pour %s", ", ".join(self.hotes))
        echecs_consecutifs = 0

        while self._actif.is_set():
            for hote in self.hotes:
                if not self._actif.is_set():
                    break

                if not self.stock.besoin_de_farming(hote):
                    echecs_consecutifs = 0
                    continue

                url = f"https://{hote}/"
                try:
                    cookie = farmer_cookies(
                        url,
                        proxy=self.proxy,
                        headless=self.headless,
                    )
                except Exception as e:
                    echecs_consecutifs += 1
                    log.error("fermier stealth : crash sur %s (%s)", hote, e)
                    if echecs_consecutifs >= 5:
                        pause = min(60 * echecs_consecutifs, 600)
                        log.warning("fermier stealth : %d crashs consécutifs, pause %ds", echecs_consecutifs, pause)
                        self._actif.wait(timeout=pause)
                    continue

                if cookie is not None:
                    self.stock.deposer(cookie)
                    echecs_consecutifs = 0
                else:
                    echecs_consecutifs += 1
                    log.warning("fermier stealth : échec farming %s (%d consécutifs)", hote, echecs_consecutifs)

            # Attendre avant le prochain cycle (interruptible)
            self._actif.wait(timeout=self.intervalle_s)

        log.info("fermier stealth arrêté")

    def demarrer(self) -> None:
        """Lance le fermier en arrière-plan."""
        if self._fil is not None and self._fil.is_alive():
            return
        self._actif.set()
        self._fil = threading.Thread(
            target=self._boucle, name="fermier-stealth", daemon=True,
        )
        self._fil.start()

    def arreter(self) -> None:
        """Arrête le fermier proprement."""
        self._actif.clear()
        if self._fil is not None:
            self._fil.join(timeout=10.0)
            self._fil = None
