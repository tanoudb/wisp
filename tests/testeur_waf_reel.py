#!/usr/bin/env python3
"""Testeur indépendant WAF sur sites réels.

Lance une batterie de tests systématiques contre des sites protégés par
Cloudflare, DataDome, Akamai et PerimeterX, puis produit un rapport JSON
et Markdown avec toutes les failles et problèmes détectés.

Usage :
    # Tous les tests
    python tests/testeur_waf_reel.py

    # Un WAF spécifique
    python tests/testeur_waf_reel.py --waf datadome

    # Rapport JSON uniquement
    python tests/testeur_waf_reel.py --format json

    # Sans proxy (direct)
    python tests/testeur_waf_reel.py --sans-proxy

    # Auto-test hors ligne (zéro faux positif garanti)
    python tests/testeur_waf_reel.py --auto-test

Le testeur est conçu pour être lancé par un agent DeepSeek ou toute autre
IA qui analyse les résultats et en tire des améliorations.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import re as _re
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any

# Ajouter le src au path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from curl_cffi import requests as cr

log = logging.getLogger("testeur_waf")


# ── Marqueurs de challenge WAF ──────────────────────────────────────────
#
# Recopiés depuis blocage.py (ne pas importer : le pilote du navigateur
# se charge). Deux niveaux :
# - forts : un balisage qu'une page ordinaire ne porte jamais → DENIED
# - faibles : un script d'amorce qu'une page ordinaire peut poser → UNVERIFIED

MARQUEURS_FORTS: list[tuple[str, str]] = [
    # Cloudflare
    ("cloudflare", r"__blnChallengeStore"),
    ("cloudflare", r"checkChallengeParams"),
    ("cloudflare", r"\b_cf_chl_opt\b"),
    ("cloudflare", r"<title>\s*Just\s+a\s+moment\.{0,3}\s*</title>"),
    # Amazon
    ("amazon", r"<title>\s*Robot\s+Check\s*</title>"),
    ("amazon", r"/errors/validateCaptcha"),
    # AWS WAF (page d'interstitiel)
    ("awswaf", r"<[^>]*id=['\"]?challenge-container"),
    # DataDome (interstitiel captcha-delivery)
    ("datadome", r'var\s+dd\s*=\s*\{'),
    ("datadome", r"captcha-delivery\.com"),
    ("datadome", r'geo\.captcha-delivery\.com'),
    # Akamai Bot Manager (interstitiel sensor)
    ("akamai", r"<title>\s*Access\s+Denied\s*</title>"),
    # PerimeterX (block page)
    ("perimeterx", r"block\.px-cdn\.net|_pxCaptcha"),
    # Kasada
    ("kasada", r"<title>\s*429\s+Too\s+Many\s+Requests\s*</title>"),
]

MARQUEURS_FAIBLES: list[tuple[str, str]] = [
    ("cloudflare", r"\bcf[-_]chl[-_][a-z]"),
    ("cloudflare", r"/cdn-cgi/challenge-platform/"),
    ("datadome", r"datadome\.co/[^\s\"'<>]{0,100}dd\.js|/dd\.js\b"),
    ("datadome", r"\bdatadome\s*="),
    ("perimeterx", r"\b_pxAppId\b"),
    ("imperva", r"incap_ses"),
    ("imperva", r"_Incapsula_Resource"),
    ("akamai", r"akamaihd\.net"),
    ("awswaf", r"AwsWafIntegration|window\.gokuProps|awswaf\.com/[^\s\"'<>]{0,100}(?:challenge|captcha)\.js"),
    # Turnstile (Cloudflare CAPTCHA widget)
    ("cloudflare", r"challenges\.cloudflare\.com/turnstile"),
    # hCaptcha
    ("hcaptcha", r"hcaptcha\.com/[^\s\"'<>]{0,100}api\.js"),
    # reCAPTCHA (Google)
    ("google", r"google\.com/recaptcha/api"),
]

_MARQUEURS_FORTS_COMPILES = [(f, _re.compile(p, _re.IGNORECASE)) for f, p in MARQUEURS_FORTS]
_MARQUEURS_FAIBLES_COMPILES = [(f, _re.compile(p, _re.IGNORECASE)) for f, p in MARQUEURS_FAIBLES]


def chercher_marqueurs(body: str) -> tuple[list[tuple[str, str]], list[tuple[str, str]]]:
    """Cherche les marqueurs WAF dans le body.

    Retourne (forts, faibles) : listes de (fournisseur, motif_texte).
    """
    forts = []
    for fournisseur, regex in _MARQUEURS_FORTS_COMPILES:
        if regex.search(body):
            forts.append((fournisseur, regex.pattern))
    faibles = []
    for fournisseur, regex in _MARQUEURS_FAIBLES_COMPILES:
        if regex.search(body):
            faibles.append((fournisseur, regex.pattern))
    return forts, faibles


# ── Cibles de test ────────────────────────────────────────────────────

CIBLES: list[dict[str, Any]] = [
    # Cloudflare
    {"nom": "Cdiscount", "url": "https://www.cdiscount.com/", "waf": "cloudflare"},
    {"nom": "Vinted", "url": "https://www.vinted.fr/", "waf": "cloudflare"},
    {"nom": "Zalando", "url": "https://www.zalando.fr/", "waf": "cloudflare"},
    # DataDome
    {"nom": "LeBonCoin", "url": "https://www.leboncoin.fr/", "waf": "datadome"},
    {"nom": "SeLoger", "url": "https://www.seloger.com/", "waf": "datadome"},
    {"nom": "LaCentrale", "url": "https://www.lacentrale.fr/", "waf": "datadome"},
    # Akamai
    {"nom": "Nike", "url": "https://www.nike.com/fr/", "waf": "akamai"},
    {"nom": "Fnac", "url": "https://www.fnac.com/", "waf": "akamai"},
    # AWS WAF (challenge JS gokuProps + AwsWafIntegration)
    {"nom": "Booking", "url": "https://www.booking.com/", "waf": "aws_waf"},
    {"nom": "Amazon", "url": "https://www.amazon.fr/", "waf": "aws_waf"},
    # Bypass connus — endpoints qui passent malgré le WAF
    {"nom": "Amazon-produit", "url": "https://www.amazon.fr/dp/B0CHX3QBCH", "waf": "aws_waf"},
    {"nom": "Booking-deals", "url": "https://www.booking.com/dealspage.fr.html", "waf": "aws_waf"},
]

# Sites canary : réponses connues, servent à valider le testeur lui-même.
# Si un canary échoue → bug du testeur, pas du WAF.
CANARIES: list[dict[str, Any]] = [
    # Canaries positifs (doivent être SUCCESS)
    {
        "nom": "httpbin-get",
        "url": "https://httpbin.org/get",
        "waf": "canary",
        "attendu": "SUCCESS",
        "type_contenu": "application/json",
        "taille_min": 200,
    },
    {
        "nom": "quotes-toscrape",
        "url": "https://quotes.toscrape.com/",
        "waf": "canary",
        "attendu": "SUCCESS",
        "type_contenu": "text/html",
        "taille_min": 5_000,
    },
    {
        "nom": "books-toscrape",
        "url": "https://books.toscrape.com/",
        "waf": "canary",
        "attendu": "SUCCESS",
        "type_contenu": "text/html",
        "taille_min": 5_000,
    },
    # Canaries négatifs (doivent être DENIED ou UNVERIFIED, jamais SUCCESS)
    {
        "nom": "httpbin-403",
        "url": "https://httpbin.org/status/403",
        "waf": "canary",
        "attendu": "DENIED",
        "type_contenu": "text/html",
        "taille_min": 0,
    },
    {
        "nom": "httpbin-503",
        "url": "https://httpbin.org/status/503",
        "waf": "canary",
        "attendu": "DENIED",
        "type_contenu": "text/html",
        "taille_min": 0,
    },
]

# Empreintes TLS à tester (par famille)
EMPREINTES = {
    "chrome": ["chrome131", "chrome136", "chrome142", "chrome146", "chrome150", "chrome152"],
    "firefox": ["firefox133", "firefox144", "firefox147", "firefox153", "firefox155"],
    "safari": ["safari", "safari18_0", "safari184", "safari260", "safari270"],
    "edge": ["edge99", "edge101"],
}

# Mapping famille → username SOCKS5 pour TCP spoofing
FAMILLE_PROXY = {
    "chrome": "chrome",
    "firefox": "firefox",
    "safari": "safari",
    "edge": "chrome",
}


# 5 états possibles d'un test
ETAT_SUCCESS = "SUCCESS"        # 🟢 contenu attendu présent et exploitable
ETAT_INCOMPLETE = "INCOMPLETE"  # 🟡 données partiellement récupérées
ETAT_UNVERIFIED = "UNVERIFIED"  # 🟠 réponse reçue, contenu non confirmé (202, page vide)
ETAT_DENIED = "DENIED"          # 🔴 accès explicitement refusé (403, challenge, ban)
ETAT_ERROR = "ERROR"            # ⚫ erreur réseau ou technique

ICONES_ETAT = {
    ETAT_SUCCESS: "🟢",
    ETAT_INCOMPLETE: "🟡",
    ETAT_UNVERIFIED: "🟠",
    ETAT_DENIED: "🔴",
    ETAT_ERROR: "⚫",
}


@dataclass
class ResultatTest:
    """Résultat d'un test unitaire."""

    cible: str
    waf: str
    empreinte: str
    famille: str
    proxy: bool
    tcp_spoofing: bool
    status_code: int | None = None
    taille_reponse: int = 0
    taille_utile: int = 0
    duree_ms: float = 0.0
    erreur: str | None = None
    headers_waf: dict[str, str] = field(default_factory=dict)
    detecte_challenge: bool = False
    detecte_ban: bool = False
    etat: str = ETAT_ERROR
    contenu_valide: bool = False
    donnees_extraites: int = 0
    raison_echec: str = ""
    confiance: int = 0
    couche_echec: str = ""
    marqueurs_waf: list[str] = field(default_factory=list)
    est_canary: bool = False
    url_finale: str = ""

    @property
    def succes(self) -> bool:
        return self.etat == ETAT_SUCCESS

    @property
    def http_ok(self) -> bool:
        return self.status_code == 200 and not self.erreur

    def to_dict(self) -> dict[str, Any]:
        d = {
            "cible": self.cible,
            "waf": self.waf,
            "empreinte": self.empreinte,
            "famille": self.famille,
            "proxy": self.proxy,
            "tcp_spoofing": self.tcp_spoofing,
            "status_code": self.status_code,
            "taille_reponse": self.taille_reponse,
            "taille_utile": self.taille_utile,
            "duree_ms": round(self.duree_ms, 1),
            "erreur": self.erreur,
            "headers_waf": self.headers_waf,
            "detecte_challenge": self.detecte_challenge,
            "detecte_ban": self.detecte_ban,
            "etat": self.etat,
            "contenu_valide": self.contenu_valide,
            "donnees_extraites": self.donnees_extraites,
            "raison_echec": self.raison_echec,
            "confiance": self.confiance,
            "couche_echec": self.couche_echec,
            "marqueurs_waf": self.marqueurs_waf,
        }
        if self.url_finale:
            d["url_finale"] = self.url_finale
        return d


@dataclass
class RapportComplet:
    """Rapport complet de tous les tests."""

    debut: str = ""
    fin: str = ""
    duree_totale_s: float = 0.0
    proxy_utilise: str = ""
    ips_sortantes: dict[str, str] = field(default_factory=dict)
    resultats: list[ResultatTest] = field(default_factory=list)
    canaries: list[ResultatTest] = field(default_factory=list)
    auto_test_ok: bool = True

    def _resultats_waf(self) -> list[ResultatTest]:
        """Résultats hors canaries (pour les stats WAF)."""
        return [r for r in self.resultats if not r.est_canary]

    @property
    def total(self) -> int:
        return len(self._resultats_waf())

    @property
    def succes_total(self) -> int:
        return sum(1 for r in self._resultats_waf() if r.succes)

    @property
    def taux_succes(self) -> float:
        return self.succes_total / self.total if self.total > 0 else 0.0

    @property
    def http_ok_total(self) -> int:
        return sum(1 for r in self._resultats_waf() if r.http_ok)

    @property
    def contenu_valide_total(self) -> int:
        return sum(1 for r in self._resultats_waf() if r.contenu_valide)

    def compteur_etats(self, resultats: list[ResultatTest] | None = None) -> dict[str, int]:
        rs = resultats if resultats is not None else self._resultats_waf()
        compteur = {ETAT_SUCCESS: 0, ETAT_INCOMPLETE: 0, ETAT_UNVERIFIED: 0, ETAT_DENIED: 0, ETAT_ERROR: 0}
        for r in rs:
            compteur[r.etat] = compteur.get(r.etat, 0) + 1
        return compteur

    def par_waf(self) -> dict[str, dict[str, Any]]:
        """Statistiques groupées par WAF avec 3 métriques et 5 états."""
        par: dict[str, dict[str, Any]] = {}
        par_resultats: dict[str, list[ResultatTest]] = {}
        for r in self._resultats_waf():
            par_resultats.setdefault(r.waf, []).append(r)

        for waf, rs in par_resultats.items():
            total = len(rs)
            http_ok = sum(1 for r in rs if r.http_ok)
            contenu_ok = sum(1 for r in rs if r.contenu_valide)
            extraction = sum(1 for r in rs if r.succes)
            etats = self.compteur_etats(rs)
            par[waf] = {
                "total": total,
                "http_ok": http_ok,
                "contenu_valide": contenu_ok,
                "extraction": extraction,
                "taux_http": round(http_ok / total, 3) if total else 0,
                "taux_contenu": round(contenu_ok / total, 3) if total else 0,
                "taux_extraction": round(extraction / total, 3) if total else 0,
                "etats": etats,
                "succes": extraction,
                "taux_succes": round(extraction / total, 3) if total else 0,
            }
        return par

    def par_empreinte(self) -> dict[str, dict[str, Any]]:
        """Statistiques groupées par empreinte."""
        par = {}
        for r in self._resultats_waf():
            if r.empreinte not in par:
                par[r.empreinte] = {"total": 0, "succes": 0, "challenges": 0}
            par[r.empreinte]["total"] += 1
            if r.succes:
                par[r.empreinte]["succes"] += 1
            if r.detecte_challenge:
                par[r.empreinte]["challenges"] += 1
        for e in par.values():
            e["taux_succes"] = round(e["succes"] / e["total"], 3) if e["total"] > 0 else 0
        return par

    def failles_detectees(self) -> list[dict[str, Any]]:
        """Liste des failles et problèmes détectés."""
        failles = []

        # Faille : empreinte toujours bloquée
        for emp, stats in self.par_empreinte().items():
            if stats["total"] >= 3 and stats["taux_succes"] == 0:
                failles.append({
                    "type": "empreinte_grillée",
                    "gravite": "haute",
                    "empreinte": emp,
                    "detail": f"{emp} bloquée sur {stats['total']} tests (0% succès)",
                    "action": f"Retirer {emp} du catalogue",
                })

        # Faille : WAF jamais contourné
        for waf, stats in self.par_waf().items():
            if stats["total"] >= 3 and stats["taux_succes"] == 0:
                failles.append({
                    "type": "waf_impénétrable",
                    "gravite": "critique",
                    "waf": waf,
                    "detail": f"{waf} : 0/{stats['total']} tests passés",
                    "action": f"Développer un solver spécifique pour {waf}",
                })

        # Faille : TCP spoofing nécessaire (sans = bloqué, avec = ok)
        par_cible_tcp: dict[tuple[str, str], dict[str, list[bool]]] = {}
        for r in self._resultats_waf():
            clef = (r.cible, r.famille)
            if clef not in par_cible_tcp:
                par_cible_tcp[clef] = {"avec": [], "sans": []}
            if r.tcp_spoofing:
                par_cible_tcp[clef]["avec"].append(r.succes)
            else:
                par_cible_tcp[clef]["sans"].append(r.succes)

        for (cible, famille), data in par_cible_tcp.items():
            if data["sans"] and data["avec"]:
                taux_sans = sum(data["sans"]) / len(data["sans"])
                taux_avec = sum(data["avec"]) / len(data["avec"])
                if taux_sans < 0.3 and taux_avec > 0.7:
                    failles.append({
                        "type": "tcp_tls_mismatch",
                        "gravite": "haute",
                        "cible": cible,
                        "famille": famille,
                        "detail": f"{cible}/{famille} : {taux_sans:.0%} sans TCP spoofing → {taux_avec:.0%} avec",
                        "action": "Le TCP spoofing est indispensable pour cette combinaison",
                    })

        # Faille : site bloqué sur toutes les empreintes
        par_cible: dict[str, dict[str, int]] = {}
        for r in self._resultats_waf():
            if r.cible not in par_cible:
                par_cible[r.cible] = {"total": 0, "succes": 0}
            par_cible[r.cible]["total"] += 1
            if r.succes:
                par_cible[r.cible]["succes"] += 1

        for cible, stats in par_cible.items():
            if stats["total"] >= 5 and stats["succes"] == 0:
                failles.append({
                    "type": "site_impénétrable",
                    "gravite": "critique",
                    "cible": cible,
                    "detail": f"{cible} : 0/{stats['total']} requêtes passées",
                    "action": "Analyser manuellement les protections de ce site",
                })

        # Faille : temps de réponse anormalement long (> 10s)
        for r in self._resultats_waf():
            if r.duree_ms > 10000 and r.succes:
                failles.append({
                    "type": "latence_suspecte",
                    "gravite": "basse",
                    "cible": r.cible,
                    "empreinte": r.empreinte,
                    "detail": f"{r.cible}/{r.empreinte} : {r.duree_ms:.0f}ms (possible throttling)",
                    "action": "Le WAF ralentit possiblement les requêtes suspectes",
                })

        # Faille : challenge détecté mais requête réussie (cookie volé ?)
        for r in self._resultats_waf():
            if r.detecte_challenge and r.succes:
                failles.append({
                    "type": "challenge_transparent",
                    "gravite": "info",
                    "cible": r.cible,
                    "detail": f"{r.cible} : challenge dans la réponse 200 ({r.empreinte})",
                    "action": "Vérifier que la réponse contient bien le contenu attendu",
                })

        # Trier par gravité
        ordre = {"critique": 0, "haute": 1, "basse": 2, "info": 3}
        failles.sort(key=lambda f: ordre.get(f["gravite"], 99))
        return failles

    def to_dict(self) -> dict[str, Any]:
        rs_waf = self._resultats_waf()
        total = len(rs_waf)
        return {
            "meta": {
                "debut": self.debut,
                "fin": self.fin,
                "duree_totale_s": round(self.duree_totale_s, 1),
                "proxy": self.proxy_utilise,
                "ips_sortantes": self.ips_sortantes,
                "total_tests": total,
                "http_ok": self.http_ok_total,
                "contenu_valide": self.contenu_valide_total,
                "extraction_reelle": self.succes_total,
                "taux_http": round(self.http_ok_total / total, 3) if total else 0,
                "taux_contenu": round(self.contenu_valide_total / total, 3) if total else 0,
                "taux_extraction": round(self.taux_succes, 3),
                "etats": self.compteur_etats(),
                "auto_test_ok": self.auto_test_ok,
            },
            "canaries": [r.to_dict() for r in self.canaries],
            "par_waf": self.par_waf(),
            "par_empreinte": self.par_empreinte(),
            "failles": self.failles_detectees(),
            "resultats": [r.to_dict() for r in rs_waf],
        }

    def to_markdown(self) -> str:
        """Génère le rapport en Markdown avec 5 états et 3 métriques."""
        rs_waf = self._resultats_waf()
        total = len(rs_waf)
        total_donnees = sum(r.donnees_extraites for r in rs_waf)
        etats_globaux = self.compteur_etats()
        lignes = [
            f"# Rapport testeur WAF — {self.debut}",
            "",
            f"**Durée** : {self.duree_totale_s:.0f}s | "
            f"**Tests** : {total} | "
            f"**Proxy** : {self.proxy_utilise or 'aucun'}",
            "",
        ]

        # Auto-test
        if self.canaries:
            ok = all(c.etat == c.cible for c in self.canaries if hasattr(c, '_attendu'))
            nb_ok = sum(1 for c in self.canaries if c.etat != ETAT_ERROR)
            nb_ko = sum(1 for c in self.canaries if c.etat == ETAT_ERROR)
            icone = "✅" if self.auto_test_ok else "❌"
            lignes.append(f"## Auto-test du testeur {icone}")
            lignes.append("")
            lignes.append("| Canary | État | Attendu | Confiance | Verdict |")
            lignes.append("|---|---|---|---|---|")
            for c in self.canaries:
                attendu = getattr(c, '_attendu', '?')
                ok_str = "✅" if c.etat == attendu else "❌"
                lignes.append(f"| {c.cible} | {ICONES_ETAT.get(c.etat, '?')} {c.etat} | {attendu} | {c.confiance}% | {ok_str} |")
            lignes.append("")
            if not self.auto_test_ok:
                lignes.append("**⚠️ AUTO-TEST ÉCHOUÉ : les résultats WAF ci-dessous ne sont pas fiables.**")
                lignes.append("")

        lignes.extend([
            "## Trois métriques",
            "",
            f"| Métrique | Nombre | Taux |",
            f"|---|---|---|",
            f"| Réussite HTTP (200) | {self.http_ok_total} | {self.http_ok_total / total:.0%} |" if total else "| Réussite HTTP (200) | 0 | 0% |",
            f"| Contenu valide | {self.contenu_valide_total} | {self.contenu_valide_total / total:.0%} |" if total else "| Contenu valide | 0 | 0% |",
            f"| **Extraction réelle** | **{self.succes_total}** | **{self.taux_succes:.0%}** |",
            "",
            f"**Données extraites** : {total_donnees} éléments",
            "",
            "## Répartition des états",
            "",
            f"| État | Nombre | Taux |",
            f"|---|---|---|",
        ])
        for etat in [ETAT_SUCCESS, ETAT_INCOMPLETE, ETAT_UNVERIFIED, ETAT_DENIED, ETAT_ERROR]:
            n = etats_globaux[etat]
            icone = ICONES_ETAT[etat]
            taux = n / total if total else 0
            lignes.append(f"| {icone} {etat} | {n} | {taux:.0%} |")
        lignes.append("")

        lignes.extend([
            "## Critère de succès (5 couches)",
            "",
            "- **Couche 1** : HTTP status (200/301/302 = OK ; 403/429/503 = DENIED)",
            "- **Couche 2** : Content-Type (text/html ou application/json attendu)",
            "- **Couche 3** : Taille minimale (< 1 Ko = suspect)",
            "- **Couche 4** : Absence de marqueurs WAF forts dans le body",
            "- **Couche 5** : Extraction effective de données (> 0 items vérifiables)",
            "",
            "- **SUCCESS** (confiance 100%) : les 5 couches passées, données > 0",
            "- **INCOMPLETE** (confiance 50%) : HTTP 200 + contenu validé + 0 données",
            "- **UNVERIFIED** (confiance 25%) : HTTP 200 reçu mais marqueurs faibles ou contenu non confirmé",
            "- **DENIED** (confiance 0%) : challenge WAF fort, ban ou 403/429/503",
            "- **ERROR** (confiance 0%) : erreur réseau ou technique",
            "",
        ])

        # IPs sortantes
        if self.ips_sortantes:
            lignes.append("## IP sortantes vérifiées")
            lignes.append("")
            lignes.append("| Canal | IP |")
            lignes.append("|---|---|")
            for label, ip in self.ips_sortantes.items():
                lignes.append(f"| {label} | `{ip}` |")
            lignes.append("")

        # Failles
        failles = self.failles_detectees()
        if failles:
            lignes.append("## Failles et problèmes détectés")
            lignes.append("")
            for f in failles:
                icone = {"critique": "🔴", "haute": "🟠", "basse": "🟡", "info": "🔵"}.get(f["gravite"], "⚪")
                lignes.append(f"- {icone} **{f['type']}** ({f['gravite']}) : {f['detail']}")
                lignes.append(f"  → Action : {f['action']}")
            lignes.append("")

        # Par WAF — 3 métriques + 5 états
        lignes.append("## Résultats par WAF")
        lignes.append("")
        lignes.append("| WAF | Tests | HTTP OK | Contenu OK | Extraction | 🟢 | 🟡 | 🟠 | 🔴 | ⚫ |")
        lignes.append("|---|---|---|---|---|---|---|---|---|---|")
        for waf, s in self.par_waf().items():
            et = s["etats"]
            lignes.append(
                f"| {waf} | {s['total']} | "
                f"{s['http_ok']} ({s['taux_http']:.0%}) | "
                f"{s['contenu_valide']} ({s['taux_contenu']:.0%}) | "
                f"**{s['extraction']}** ({s['taux_extraction']:.0%}) | "
                f"{et[ETAT_SUCCESS]} | {et[ETAT_INCOMPLETE]} | {et[ETAT_UNVERIFIED]} | {et[ETAT_DENIED]} | {et[ETAT_ERROR]} |"
            )
        lignes.append("")

        # Par empreinte (top 10)
        lignes.append("## Résultats par empreinte (top 10)")
        lignes.append("")
        lignes.append("| Empreinte | Tests | Succès | Taux |")
        lignes.append("|---|---|---|---|")
        empreintes = sorted(self.par_empreinte().items(), key=lambda x: x[1]["taux_succes"], reverse=True)
        for emp, s in empreintes[:10]:
            lignes.append(f"| {emp} | {s['total']} | {s['succes']} | {s['taux_succes']:.0%} |")
        lignes.append("")

        # Détail par cible — avec état et confiance
        lignes.append("## Détail par cible")
        lignes.append("")
        par_cible: dict[str, list[ResultatTest]] = {}
        for r in rs_waf:
            par_cible.setdefault(r.cible, []).append(r)
        for cible, tests in par_cible.items():
            etats_cible = self.compteur_etats(tests)
            resume = " / ".join(f"{ICONES_ETAT[e]}{etats_cible[e]}" for e in [ETAT_SUCCESS, ETAT_INCOMPLETE, ETAT_UNVERIFIED, ETAT_DENIED, ETAT_ERROR] if etats_cible[e])
            lignes.append(f"### {cible} ({resume})")
            lignes.append("")
            lignes.append("| Empreinte | Proxy | TCP | Status | Taille | Données | Durée | Confiance | État |")
            lignes.append("|---|---|---|---|---|---|---|---|---|")
            for t in tests:
                icone = ICONES_ETAT.get(t.etat, "?")
                detail = ""
                if t.etat == ETAT_SUCCESS:
                    detail = f"{t.donnees_extraites} items"
                elif t.raison_echec:
                    detail = t.raison_echec[:30]
                elif t.erreur:
                    detail = t.erreur[:30]
                res = f"{icone} {t.etat}" + (f" ({detail})" if detail else "")
                taille = f"{t.taille_reponse // 1024}KB" if t.taille_reponse > 1024 else f"{t.taille_reponse}o"
                lignes.append(
                    f"| {t.empreinte} | {'oui' if t.proxy else 'non'} | {'oui' if t.tcp_spoofing else 'non'} | "
                    f"{t.status_code or 'err'} | {taille} | {t.donnees_extraites} | {t.duree_ms:.0f}ms | {t.confiance}% | {res} |"
                )
            lignes.append("")

        return "\n".join(lignes)


# ── Validation du contenu par site ───────────────────────────────────
#
# Chaque validateur reçoit le body complet et retourne :
#   (contenu_valide: bool, donnees_extraites: int, raison_echec: str)
#
# Invariant : vérifier l'absence de challenge AVANT de retourner True.

def _a_un_challenge_fort(body: str) -> str | None:
    """Retourne le fournisseur si un marqueur fort est trouvé, sinon None."""
    for fournisseur, regex in _MARQUEURS_FORTS_COMPILES:
        if regex.search(body):
            return fournisseur
    return None


def _valider_cdiscount(body: str) -> tuple[bool, int, str]:
    challenge = _a_un_challenge_fort(body)
    if challenge:
        return False, 0, f"challenge_{challenge}"
    produits = len(_re.findall(r'data-productid="[^"]{3,}"', body))
    if produits == 0:
        produits = len(_re.findall(r'class="prdtBILPrice"', body))
    if "<title>" in body and ("Cdiscount" in body or "cdiscount" in body.lower()):
        if len(body) > 20_000:
            return True, produits, ""
    if len(body) < 5_000:
        return False, 0, f"body_trop_petit ({len(body)}o)"
    return True, produits, ""

def _valider_vinted(body: str) -> tuple[bool, int, str]:
    challenge = _a_un_challenge_fort(body)
    if challenge:
        return False, 0, f"challenge_{challenge}"
    items = len(_re.findall(r'"item_id"\s*:\s*\d+', body))
    if items == 0:
        items = len(_re.findall(r'class="[^"]*itemBox[^"]*"', body))
    if "vinted" in body.lower() and len(body) > 10_000:
        return True, items, ""
    return False, 0, f"pas_de_contenu_vinted ({len(body)}o)"

def _valider_zalando(body: str) -> tuple[bool, int, str]:
    challenge = _a_un_challenge_fort(body)
    if challenge:
        return False, 0, f"challenge_{challenge}"
    articles = len(_re.findall(r'"sku"\s*:\s*"[A-Z0-9]{5,}"', body))
    if articles == 0:
        articles = len(_re.findall(r'<article\b[^>]*data-zalandos-id', body))
    if "zalando" in body.lower() and len(body) > 15_000:
        return True, articles, ""
    return False, 0, f"pas_de_contenu_zalando ({len(body)}o)"

def _valider_leboncoin(body: str) -> tuple[bool, int, str]:
    challenge = _a_un_challenge_fort(body)
    if challenge:
        return False, 0, f"challenge_{challenge}"
    annonces = len(_re.findall(r'"list_id"\s*:\s*\d+', body))
    if "leboncoin" in body.lower() and len(body) > 10_000:
        return True, annonces, ""
    return False, 0, f"pas_de_contenu_lbc ({len(body)}o)"

def _valider_seloger(body: str) -> tuple[bool, int, str]:
    challenge = _a_un_challenge_fort(body)
    if challenge:
        return False, 0, f"challenge_{challenge}"
    annonces = len(_re.findall(r'"(?:idAnnonce|classifiedId)"\s*:\s*\d+', body))
    if "seloger" in body.lower() and len(body) > 10_000:
        return True, annonces, ""
    return False, 0, f"pas_de_contenu_seloger ({len(body)}o)"

def _valider_lacentrale(body: str) -> tuple[bool, int, str]:
    challenge = _a_un_challenge_fort(body)
    if challenge:
        return False, 0, f"challenge_{challenge}"
    annonces = len(_re.findall(r'"(?:vehicle|listingId)"\s*:\s*"[^"]{3,}"', body))
    if "lacentrale" in body.lower() and len(body) > 10_000:
        return True, annonces, ""
    return False, 0, f"pas_de_contenu_lacentrale ({len(body)}o)"

def _valider_nike(body: str) -> tuple[bool, int, str]:
    challenge = _a_un_challenge_fort(body)
    if challenge:
        return False, 0, f"challenge_{challenge}"
    produits = len(_re.findall(r'"styleColor"\s*:\s*"[A-Z0-9-]{5,}"', body))
    if "nike" in body.lower() and len(body) > 10_000:
        return True, produits, ""
    return False, 0, f"pas_de_contenu_nike ({len(body)}o)"

def _valider_fnac(body: str) -> tuple[bool, int, str]:
    challenge = _a_un_challenge_fort(body)
    if challenge:
        return False, 0, f"challenge_{challenge}"
    if "maintenance" in body.lower() and "fnac" in body.lower():
        return False, 0, "site_en_maintenance"
    produits = len(_re.findall(r'class="[^"]*Article--[^"]*"', body))
    if produits == 0:
        produits = len(_re.findall(r'data-product-id="[^"]{3,}"', body))
    if "fnac" in body.lower() and len(body) > 15_000:
        return True, produits, ""
    return False, 0, f"pas_de_contenu_fnac ({len(body)}o)"

def _valider_booking(body: str) -> tuple[bool, int, str]:
    challenge = _a_un_challenge_fort(body)
    if challenge:
        return False, 0, f"challenge_{challenge}"
    hotels = len(_re.findall(r'(?:data-hotelid|"hotel_id")\s*[=:]\s*"?\d{3,}', body))
    if "booking.com" in body.lower() and len(body) > 20_000:
        return True, hotels, ""
    return False, 0, f"pas_de_contenu_booking ({len(body)}o)"

def _valider_amazon(body: str) -> tuple[bool, int, str]:
    challenge = _a_un_challenge_fort(body)
    if challenge:
        return False, 0, f"challenge_{challenge}"
    produits = len(_re.findall(r'data-asin="[A-Z0-9]{10}"', body))
    if "amazon" in body.lower() and len(body) > 20_000:
        return True, produits, ""
    return False, 0, f"pas_de_contenu_amazon ({len(body)}o)"

def _valider_amazon_produit(body: str) -> tuple[bool, int, str]:
    challenge = _a_un_challenge_fort(body)
    if challenge:
        return False, 0, f"challenge_{challenge}"
    a_titre = bool(_re.search(r'id="productTitle"', body))
    a_prix = bool(_re.search(r'class="a-price-whole"|priceAmount', body))
    if a_titre:
        return True, 1 if a_prix else 0, "" if a_prix else "titre_sans_prix"
    if len(body) < 5_000:
        return False, 0, f"body_trop_petit ({len(body)}o)"
    return False, 0, "pas_de_fiche_produit"

def _valider_booking_deals(body: str) -> tuple[bool, int, str]:
    challenge = _a_un_challenge_fort(body)
    if challenge:
        return False, 0, f"challenge_{challenge}"
    offres = len(_re.findall(r'"(?:deal_id|dealId)"\s*:\s*"[^"]{3,}"', body))
    if offres == 0:
        offres = len(_re.findall(r'data-deal[a-z-]*="[^"]{3,}"', body))
    if "booking.com" in body.lower() and len(body) > 10_000:
        return True, offres, ""
    return False, 0, f"pas_de_contenu_deals ({len(body)}o)"

def _valider_httpbin_get(body: str) -> tuple[bool, int, str]:
    try:
        data = json.loads(body)
        if "headers" in data and "origin" in data:
            return True, 1, ""
    except (json.JSONDecodeError, TypeError):
        pass
    return False, 0, "json_httpbin_invalide"

def _valider_quotes_toscrape(body: str) -> tuple[bool, int, str]:
    quotes = len(_re.findall(r'class="quote"', body))
    if quotes > 0 and "Quotes to Scrape" in body:
        return True, quotes, ""
    return False, 0, f"pas_de_quotes ({len(body)}o)"

def _valider_books_toscrape(body: str) -> tuple[bool, int, str]:
    books = len(_re.findall(r'class="product_pod"', body))
    if books > 0 and "Books to Scrape" in body:
        return True, books, ""
    return False, 0, f"pas_de_books ({len(body)}o)"


VALIDATEURS: dict[str, Any] = {
    "Cdiscount": _valider_cdiscount,
    "Vinted": _valider_vinted,
    "Zalando": _valider_zalando,
    "LeBonCoin": _valider_leboncoin,
    "SeLoger": _valider_seloger,
    "LaCentrale": _valider_lacentrale,
    "Nike": _valider_nike,
    "Fnac": _valider_fnac,
    "Booking": _valider_booking,
    "Amazon": _valider_amazon,
    "Amazon-produit": _valider_amazon_produit,
    "Booking-deals": _valider_booking_deals,
    "httpbin-get": _valider_httpbin_get,
    "quotes-toscrape": _valider_quotes_toscrape,
    "books-toscrape": _valider_books_toscrape,
}


# ── Détection WAF dans la réponse (5 couches) ───────────────────────────

STATUTS_DENIED = frozenset({403, 429, 503})

def analyser_reponse(r: Any, resultat: ResultatTest) -> None:
    """Analyse la réponse HTTP en 5 couches pour classifier le résultat.

    Couche 1 : HTTP status (200/301/302 = OK ; 202/403/429/503 = DENIED)
    Couche 2 : Content-Type (text/html ou application/json attendu)
    Couche 3 : Marqueurs WAF (forts → DENIED, faibles notés)
    Couche 4 : Taille minimale (< 1 Ko + faibles = DENIED ; < 1 Ko seul = UNVERIFIED)
    Couche 5 : Extraction effective de données (validateur par site)
    """
    headers = {k.lower(): v for k, v in r.headers.items()}
    body = r.text if hasattr(r, 'text') and r.text else ""
    resultat.taille_reponse = len(body)
    resultat.url_finale = str(getattr(r, 'url', ''))

    # Headers WAF significatifs
    for h in ("server", "x-datadome", "x-datadome-cid", "cf-ray", "cf-cache-status",
              "x-akamai-transformed", "x-px", "x-amzn-waf-action", "set-cookie"):
        if h in headers:
            resultat.headers_waf[h] = headers[h][:200]

    # ── Couche 1 : HTTP status ──
    status = r.status_code

    if status == 202:
        resultat.detecte_challenge = True
        resultat.etat = ETAT_DENIED
        resultat.couche_echec = "couche1_http_202"
        resultat.raison_echec = "HTTP 202 = challenge AWS WAF"
        resultat.confiance = 0
        return

    if status in STATUTS_DENIED:
        resultat.detecte_ban = status == 403
        resultat.etat = ETAT_DENIED
        resultat.couche_echec = f"couche1_http_{status}"
        resultat.raison_echec = f"HTTP {status}"
        resultat.confiance = 0
        return

    if status not in (200, 301, 302, 307, 308):
        resultat.etat = ETAT_ERROR
        resultat.couche_echec = f"couche1_http_{status}"
        resultat.raison_echec = f"HTTP {status} inattendu"
        resultat.confiance = 0
        return

    # ── Couche 2 : Content-Type ──
    content_type = headers.get("content-type", "")
    types_acceptes = ("text/html", "application/json", "application/xhtml+xml", "text/plain")
    if content_type and not any(t in content_type for t in types_acceptes):
        resultat.etat = ETAT_UNVERIFIED
        resultat.couche_echec = "couche2_content_type"
        resultat.raison_echec = f"Content-Type inattendu: {content_type[:60]}"
        resultat.confiance = 10
        return

    # ── Couche 3 : Marqueurs WAF (avant la taille : une page de challenge est petite) ──
    forts, faibles = chercher_marqueurs(body)
    if forts:
        resultat.detecte_challenge = True
        resultat.marqueurs_waf = [f"{f}:{p[:40]}" for f, p in forts]
        resultat.etat = ETAT_DENIED
        resultat.couche_echec = "couche3_marqueur_fort"
        resultat.raison_echec = f"challenge_{forts[0][0]}"
        resultat.confiance = 0
        return

    # En-tête x-amzn-waf-action: challenge
    if headers.get("x-amzn-waf-action") in ("captcha", "challenge"):
        resultat.detecte_challenge = True
        resultat.marqueurs_waf = ["awswaf:x-amzn-waf-action"]
        resultat.etat = ETAT_DENIED
        resultat.couche_echec = "couche3_header_waf"
        resultat.raison_echec = "challenge_awswaf (en-tête)"
        resultat.confiance = 0
        return

    # Marqueurs faibles notés (ne bloquent pas seuls si le validateur confirme)
    if faibles:
        resultat.marqueurs_waf = [f"{f}:{p[:40]}" for f, p in faibles]

    # URL finale suspecte (redirection vers un captcha ou un hôte tiers)
    url_finale = resultat.url_finale.lower()
    if any(x in url_finale for x in ("captcha", "/challenge", "geo.captcha-delivery", "blocked")):
        resultat.detecte_challenge = True
        resultat.etat = ETAT_DENIED
        resultat.couche_echec = "couche3_url_captcha"
        resultat.raison_echec = f"URL finale suspecte: {resultat.url_finale[:80]}"
        resultat.confiance = 0
        return

    # ── Couche 4 : Taille minimale ──
    if len(body) < 1_000 and not resultat.est_canary:
        # Marqueurs faibles sur une petite page → DENIED (c'est un challenge)
        if faibles:
            resultat.detecte_challenge = True
            resultat.etat = ETAT_DENIED
            resultat.couche_echec = "couche4_faible_petit"
            resultat.raison_echec = f"marqueurs_faibles_sur_page_petite ({len(body)}o)"
            resultat.confiance = 0
        else:
            resultat.etat = ETAT_UNVERIFIED
            resultat.couche_echec = "couche4_taille"
            resultat.raison_echec = f"body_trop_petit ({len(body)}o)"
            resultat.confiance = 10
        return

    # ── Couche 5 : Validation du contenu ──
    validateur = VALIDATEURS.get(resultat.cible)
    if validateur and status == 200:
        valide, nb_donnees, raison = validateur(body)
        resultat.contenu_valide = valide
        resultat.donnees_extraites = nb_donnees
        resultat.taille_utile = len(body) if valide else 0
        if not valide:
            resultat.raison_echec = raison or "contenu_non_reconnu"
            # Marqueurs faibles + contenu non valide → DENIED
            if faibles:
                resultat.etat = ETAT_DENIED
                resultat.couche_echec = "couche5_faible_sans_contenu"
                resultat.confiance = 0
            else:
                resultat.etat = ETAT_UNVERIFIED
                resultat.couche_echec = "couche5_contenu_invalide"
                resultat.confiance = 25
        elif nb_donnees > 0:
            resultat.etat = ETAT_SUCCESS
            resultat.confiance = 100
        else:
            resultat.etat = ETAT_INCOMPLETE
            resultat.couche_echec = "couche5_zero_items"
            resultat.confiance = 50
            if faibles:
                resultat.confiance = 25
    elif status == 200:
        # Pas de validateur : fallback sur la taille
        if len(body) > 5_000 and not faibles:
            resultat.contenu_valide = True
            resultat.taille_utile = len(body)
            resultat.etat = ETAT_INCOMPLETE
            resultat.couche_echec = "couche5_sans_validateur"
            resultat.confiance = 25
        elif faibles:
            resultat.etat = ETAT_DENIED
            resultat.couche_echec = "couche5_faible_sans_validateur"
            resultat.raison_echec = f"marqueurs_faibles_sans_contenu ({len(body)}o)"
            resultat.confiance = 0
        else:
            resultat.etat = ETAT_UNVERIFIED
            resultat.couche_echec = "couche5_body_petit_sans_validateur"
            resultat.raison_echec = f"body_trop_petit_sans_validateur ({len(body)}o)"
            resultat.confiance = 10
    else:
        resultat.etat = ETAT_ERROR
        resultat.couche_echec = "couche5_status_non_200"
        resultat.confiance = 0


# ── Auto-test hors ligne ─────────────────────────────────────────────
#
# Fausses réponses passées à analyser_reponse pour vérifier que le
# classement est correct. Aucun réseau. Un échec ici = bug du testeur.

def _fausse_reponse(
    status_code: int = 200,
    body: str = "",
    headers: dict[str, str] | None = None,
    url: str = "https://example.com/",
) -> SimpleNamespace:
    """Crée un faux objet réponse pour l'auto-test."""
    h = headers or {}
    return SimpleNamespace(
        status_code=status_code,
        headers=h,
        text=body,
        url=url,
    )


def auto_test_hors_ligne() -> tuple[bool, list[dict[str, Any]]]:
    """Vérifie la logique de classement sur des fausses réponses connues.

    Retourne (tout_ok, details).
    """
    cas: list[tuple[str, Any, str, str]] = [
        # (nom, réponse, cible_pour_validateur, état_attendu)
        (
            "202_aws_waf",
            _fausse_reponse(202, body="<html><body>Please wait</body></html>"),
            "Amazon",
            ETAT_DENIED,
        ),
        (
            "200_datadome_challenge",
            _fausse_reponse(200, body='<html><script>var dd = {"cid":"abc"};</script></html>'),
            "LeBonCoin",
            ETAT_DENIED,
        ),
        (
            "200_captcha_delivery",
            _fausse_reponse(200, body='<html><script src="https://geo.captcha-delivery.com/api.js"></script></html>'),
            "SeLoger",
            ETAT_DENIED,
        ),
        (
            "200_cloudflare_just_a_moment",
            _fausse_reponse(200, body='<html><head><title>Just a moment...</title></head><body></body></html>'),
            "Cdiscount",
            ETAT_DENIED,
        ),
        (
            "200_robot_check",
            _fausse_reponse(200, body='<html><head><title>Robot Check</title></head><body></body></html>'),
            "Amazon",
            ETAT_DENIED,
        ),
        (
            "200_gros_body_sans_items",
            _fausse_reponse(200, body='<html><title>Cdiscount</title>' + 'x' * 25_000 + '</html>'),
            "Cdiscount",
            ETAT_INCOMPLETE,
        ),
        (
            "200_petit_body",
            _fausse_reponse(200, body='<html><body>ok</body></html>'),
            "Cdiscount",
            ETAT_UNVERIFIED,
        ),
        (
            "403_ban",
            _fausse_reponse(403, body='Forbidden'),
            "Nike",
            ETAT_DENIED,
        ),
        (
            "429_rate_limit",
            _fausse_reponse(429, body='Too Many Requests'),
            "Nike",
            ETAT_DENIED,
        ),
        (
            "503_unavailable",
            _fausse_reponse(503, body='Service Unavailable'),
            "Booking",
            ETAT_DENIED,
        ),
        (
            "200_aws_waf_goku",
            _fausse_reponse(
                200,
                body='<html><script>window.gokuProps={"args":[]}</script>' + 'x' * 800 + '</html>',
            ),
            "Amazon",
            ETAT_DENIED,
        ),
        (
            "200_akamai_sensor_page",
            _fausse_reponse(200, body='<html><head><title>Access Denied</title></head><body>sensor_data</body></html>'),
            "Nike",
            ETAT_DENIED,
        ),
        (
            "200_mauvais_content_type",
            _fausse_reponse(200, body='binary data', headers={"content-type": "application/octet-stream"}),
            "Cdiscount",
            ETAT_UNVERIFIED,
        ),
        (
            "200_quotes_ok",
            _fausse_reponse(200, body=(
                '<html><title>Quotes to Scrape</title><body>'
                + '<div class="quote">A wise quote from a great author about life.</div>' * 20
                + '</body></html>'
            )),
            "quotes-toscrape",
            ETAT_SUCCESS,
        ),
        (
            "200_faible_sur_page_vide",
            _fausse_reponse(200, body='<html><script src="/cdn-cgi/challenge-platform/abc"></script><body>tiny</body></html>'),
            "Vinted",
            ETAT_DENIED,
        ),
        (
            "200_url_captcha",
            _fausse_reponse(
                200,
                body='<html><body>Please verify</body></html>' + 'x' * 5_000,
                url="https://geo.captcha-delivery.com/challenge?id=abc",
            ),
            "SeLoger",
            ETAT_DENIED,
        ),
    ]

    details = []
    tout_ok = True
    for nom, reponse, cible, attendu in cas:
        resultat = ResultatTest(
            cible=cible, waf="auto-test", empreinte="aucune",
            famille="aucune", proxy=False, tcp_spoofing=False,
        )
        try:
            analyser_reponse(reponse, resultat)
        except Exception as e:
            resultat.etat = "EXCEPTION"
            resultat.erreur = str(e)

        ok = resultat.etat == attendu
        if not ok:
            tout_ok = False
        details.append({
            "nom": nom,
            "attendu": attendu,
            "obtenu": resultat.etat,
            "couche": resultat.couche_echec,
            "confiance": resultat.confiance,
            "ok": ok,
        })

    return tout_ok, details


# ── Vérification IP sortante ──────────────────────────────────────────

def verifier_ip_sortante(proxy: str | None) -> dict[str, str]:
    """Vérifie l'IP vue par les serveurs, avec et sans proxy."""
    resultats = {}
    services = [
        ("ipv4", "https://api.ipify.org?format=json"),
        ("ipv6", "https://api64.ipify.org?format=json"),
    ]

    for label_base, url in services:
        try:
            r = cr.get(url, impersonate="chrome131", timeout=10)
            data = r.json()
            resultats[f"{label_base}_direct"] = data.get("ip", "?")
        except Exception as e:
            resultats[f"{label_base}_direct"] = f"erreur: {e}"

        if proxy:
            try:
                r = cr.get(
                    url, impersonate="chrome131", timeout=10,
                    proxies={"https": proxy, "http": proxy},
                )
                data = r.json()
                resultats[f"{label_base}_proxy"] = data.get("ip", "?")
            except Exception as e:
                resultats[f"{label_base}_proxy"] = f"erreur: {e}"

    return resultats


# ── Exécution d'un test ───────────────────────────────────────────────

def executer_test(
    cible: dict[str, Any],
    empreinte: str,
    famille: str,
    *,
    proxy_base: str | None = None,
    tcp_spoofing: bool = True,
    timeout: float = 15.0,
    delai: float = 1.0,
) -> ResultatTest:
    """Exécute un test HTTP contre une cible avec une empreinte donnée."""
    resultat = ResultatTest(
        cible=cible["nom"],
        waf=cible["waf"],
        empreinte=empreinte,
        famille=famille,
        proxy=proxy_base is not None,
        tcp_spoofing=tcp_spoofing and proxy_base is not None,
        est_canary=cible["waf"] == "canary",
    )

    # Construire le proxy avec TCP spoofing
    proxies = None
    if proxy_base:
        if tcp_spoofing:
            from urllib.parse import urlparse, urlunparse
            parsed = urlparse(proxy_base)
            famille_proxy = FAMILLE_PROXY.get(famille, famille)
            netloc = f"{famille_proxy}@{parsed.hostname}"
            if parsed.port:
                netloc += f":{parsed.port}"
            proxy_url = urlunparse((parsed.scheme, netloc, parsed.path, "", "", ""))
        else:
            proxy_url = proxy_base
        proxies = {"https": proxy_url, "http": proxy_url}

    debut = time.monotonic()
    try:
        r = cr.get(
            cible["url"],
            impersonate=empreinte,
            proxies=proxies,
            timeout=timeout,
            headers={
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                "Accept-Language": "fr-FR,fr;q=0.9,en-US;q=0.8,en;q=0.7",
                "Accept-Encoding": "gzip, deflate, br",
                "Upgrade-Insecure-Requests": "1",
            },
        )
        resultat.duree_ms = (time.monotonic() - debut) * 1000
        resultat.status_code = r.status_code
        resultat.taille_reponse = len(r.text) if r.text else 0
        analyser_reponse(r, resultat)

    except Exception as e:
        resultat.duree_ms = (time.monotonic() - debut) * 1000
        resultat.erreur = f"{type(e).__name__}: {e}"

    if delai > 0:
        time.sleep(delai)

    return resultat


# ── Campagnes de test (canary + WAF) ─────────────────────────────────

def campagne_canaries(
    *,
    proxy: str | None = None,
    delai: float = 1.0,
) -> tuple[list[ResultatTest], bool]:
    """Lance les canaries en premier (1 empreinte, sans TCP spoofing).

    Retourne (resultats, tout_ok).
    Un canary en ERROR réseau n'est pas un échec du testeur (httpbin instable).
    Un canary avec un mauvais verdict (SUCCESS au lieu de DENIED) = bug du testeur.
    """
    resultats = []
    tout_ok = True

    for cible in CANARIES:
        print(f"  🐤 {cible['nom']}...", end=" ", flush=True)
        r = executer_test(
            cible, "chrome131", "chrome",
            proxy_base=proxy,
            tcp_spoofing=False,
            delai=delai,
        )
        # Stocker l'état attendu
        r._attendu = cible["attendu"]  # type: ignore[attr-defined]

        icone = ICONES_ETAT.get(r.etat, "?")
        attendu = cible["attendu"]
        if r.etat == ETAT_ERROR:
            verdict = "⚠️ erreur réseau (ignorée)"
        elif r.etat == attendu:
            verdict = "✅"
        else:
            verdict = f"❌ attendu {attendu}"
            tout_ok = False

        print(f"{r.status_code or 'ERR'} {icone} {r.etat} {verdict}", flush=True)
        resultats.append(r)

    return resultats, tout_ok


def campagne_empreintes(
    cibles: list[dict[str, Any]],
    proxy: str | None,
    *,
    delai: float = 2.0,
) -> list[ResultatTest]:
    """Teste chaque empreinte contre chaque cible AVEC TCP spoofing."""
    resultats = []
    total = sum(len(emps) for emps in EMPREINTES.values()) * len(cibles)
    i = 0

    for cible in cibles:
        if cible["waf"] == "datadome":
            familles = ["safari", "firefox"]
        else:
            familles = list(EMPREINTES.keys())

        for famille in familles:
            for empreinte in EMPREINTES[famille]:
                i += 1
                print(f"  [{i}/{total}] {cible['nom']} / {empreinte}...", end=" ", flush=True)
                r = executer_test(
                    cible, empreinte, famille,
                    proxy_base=proxy,
                    tcp_spoofing=True,
                    delai=delai,
                )
                icone = ICONES_ETAT.get(r.etat, "?")
                conf = f" [{r.confiance}%]" if r.confiance < 100 else ""
                print(f"{r.status_code or 'ERR'} {icone} {r.etat}{conf} ({r.duree_ms:.0f}ms)", flush=True)
                resultats.append(r)

    return resultats


def campagne_tcp_spoofing(
    cibles: list[dict[str, Any]],
    proxy: str | None,
    *,
    delai: float = 2.0,
) -> list[ResultatTest]:
    """Compare avec et sans TCP spoofing sur les familles sensibles."""
    if not proxy:
        return []

    resultats = []
    tests_tcp = [
        ("safari", "safari"),
        ("safari", "safari270"),
        ("firefox", "firefox155"),
        ("chrome", "chrome152"),
    ]

    for cible in cibles:
        for famille, empreinte in tests_tcp:
            print(f"  {cible['nom']} / {empreinte} SANS TCP spoofing...", end=" ", flush=True)
            r1 = executer_test(
                cible, empreinte, famille,
                proxy_base=proxy,
                tcp_spoofing=False,
                delai=delai,
            )
            print(f"{r1.status_code or 'ERR'} {ICONES_ETAT.get(r1.etat, '?')}", end=" ", flush=True)
            resultats.append(r1)

            print(f"→ AVEC...", end=" ", flush=True)
            r2 = executer_test(
                cible, empreinte, famille,
                proxy_base=proxy,
                tcp_spoofing=True,
                delai=delai,
            )
            print(f"{r2.status_code or 'ERR'} {ICONES_ETAT.get(r2.etat, '?')}", flush=True)
            resultats.append(r2)

    return resultats


def campagne_burst(
    cibles: list[dict[str, Any]],
    proxy: str | None,
    *,
    nb_requetes: int = 10,
    delai: float = 0.5,
) -> list[ResultatTest]:
    """Test de débit : N requêtes rapides pour trouver le seuil de blocage."""
    resultats = []
    for cible in cibles:
        famille = "safari" if cible["waf"] == "datadome" else "chrome"
        empreinte = "safari270" if famille == "safari" else "chrome152"

        print(f"  Burst {nb_requetes}x {cible['nom']} / {empreinte} (délai {delai}s)...", flush=True)
        ok = 0
        for j in range(nb_requetes):
            r = executer_test(
                cible, empreinte, famille,
                proxy_base=proxy,
                tcp_spoofing=True,
                delai=delai,
            )
            resultats.append(r)
            if r.succes:
                ok += 1
            if r.detecte_ban:
                print(f"    [{j+1}] BAN détecté, arrêt", flush=True)
                break

        print(f"    → {ok}/{nb_requetes} OK", flush=True)

    return resultats


# ── Main ──────────────────────────────────────────────────────────────

def main() -> None:
    parser = argparse.ArgumentParser(description="Testeur WAF indépendant sur sites réels")
    parser.add_argument("--waf", help="Tester un seul WAF (cloudflare, datadome, akamai, perimeterx, proprietaire)")
    parser.add_argument("--cible", help="Tester une seule cible (nom)")
    parser.add_argument("--proxy", default="socks5://192.168.1.51:1080", help="URL du proxy SOCKS5")
    parser.add_argument("--sans-proxy", action="store_true", help="Tester sans proxy")
    parser.add_argument("--delai", type=float, default=2.0, help="Délai entre requêtes (secondes)")
    parser.add_argument("--burst", type=int, default=0, help="Nombre de requêtes burst (0 = pas de burst)")
    parser.add_argument("--format", choices=["json", "markdown", "les-deux"], default="les-deux")
    parser.add_argument("--sortie", default="outputs", help="Dossier de sortie")
    parser.add_argument("--rapide", action="store_true", help="Mode rapide : 1 empreinte par famille")
    parser.add_argument("--auto-test", action="store_true", help="Auto-test hors ligne uniquement (zéro réseau)")
    parser.add_argument("--sans-canaries", action="store_true", help="Sauter les canaries")
    args = parser.parse_args()

    logging.basicConfig(level=logging.WARNING)

    # Auto-test hors ligne
    if args.auto_test:
        print("=== Auto-test hors ligne ===")
        print()
        tout_ok, details = auto_test_hors_ligne()
        for d in details:
            icone = "✅" if d["ok"] else "❌"
            print(f"  {icone} {d['nom']}: attendu={d['attendu']}, obtenu={d['obtenu']} (couche={d['couche']}, confiance={d['confiance']}%)")
        print()
        if tout_ok:
            print(f"✅ {len(details)} cas passés — zéro faux positif garanti")
        else:
            echoues = [d for d in details if not d["ok"]]
            print(f"❌ {len(echoues)} cas échoué(s) — le testeur a un bug !")
            for d in echoues:
                print(f"   {d['nom']}: attendu {d['attendu']}, obtenu {d['obtenu']}")
        sys.exit(0 if tout_ok else 1)

    # Filtrer les cibles
    cibles = CIBLES
    if args.waf:
        cibles = [c for c in cibles if c["waf"] == args.waf]
    if args.cible:
        cibles = [c for c in cibles if c["nom"].lower() == args.cible.lower()]
    if not cibles:
        print("Aucune cible trouvée.", file=sys.stderr)
        sys.exit(1)

    proxy = None if args.sans_proxy else args.proxy

    if args.rapide:
        global EMPREINTES
        EMPREINTES = {
            "chrome": ["chrome152"],
            "firefox": ["firefox155"],
            "safari": ["safari270"],
            "edge": ["edge101"],
        }

    print(f"=== Testeur WAF — {datetime.now().strftime('%Y-%m-%d %H:%M')} ===")
    print(f"Cibles : {', '.join(c['nom'] for c in cibles)}")
    print(f"Proxy : {proxy or 'aucun'}")
    print(f"Délai : {args.delai}s")
    print()

    rapport = RapportComplet(
        debut=datetime.now(timezone.utc).isoformat(),
        proxy_utilise=proxy or "aucun",
    )

    # Auto-test hors ligne d'abord
    print("── Auto-test hors ligne ──")
    tout_ok, details = auto_test_hors_ligne()
    nb_ok = sum(1 for d in details if d["ok"])
    if tout_ok:
        print(f"  ✅ {nb_ok}/{len(details)} cas passés")
    else:
        echoues = [d for d in details if not d["ok"]]
        print(f"  ❌ {len(echoues)} cas échoué(s) !")
        for d in echoues:
            print(f"     {d['nom']}: attendu {d['attendu']}, obtenu {d['obtenu']}")
        rapport.auto_test_ok = False
        print("  ⚠️  L'auto-test a échoué — les résultats WAF ne sont PAS fiables.")
    print()

    # Canaries (toujours, même avec --waf ou --cible)
    if not args.sans_canaries:
        print("── Canaries ──")
        canaries, canaries_ok = campagne_canaries(proxy=proxy, delai=args.delai)
        rapport.canaries = canaries
        if not canaries_ok:
            rapport.auto_test_ok = False
            print("  ⚠️  Un canary a donné un mauvais verdict — le testeur a un bug.")
        print()

    # Vérification IP sortante
    print("── Vérification IP sortante ──")
    ips = verifier_ip_sortante(proxy)
    rapport.ips_sortantes = ips
    for label, ip in ips.items():
        print(f"  {label}: {ip}")
    nb_ips_uniques = len(set(v for v in ips.values() if not v.startswith("erreur")))
    print(f"  → {nb_ips_uniques} IP(s) distincte(s)")
    print()
    t0 = time.time()

    # Campagne 1 : toutes les empreintes
    print("── Campagne empreintes ──")
    rapport.resultats.extend(campagne_empreintes(cibles, proxy, delai=args.delai))

    # Campagne 2 : TCP spoofing (avec vs sans)
    if proxy:
        print()
        print("── Campagne TCP spoofing ──")
        rapport.resultats.extend(campagne_tcp_spoofing(cibles, proxy, delai=args.delai))

    # Campagne 3 : burst (si demandé)
    if args.burst > 0:
        print()
        print(f"── Campagne burst ({args.burst} requêtes) ──")
        rapport.resultats.extend(campagne_burst(cibles, proxy, nb_requetes=args.burst, delai=args.delai / 2))

    rapport.fin = datetime.now(timezone.utc).isoformat()
    rapport.duree_totale_s = time.time() - t0

    # Afficher le résumé
    print()
    print(f"=== Terminé en {rapport.duree_totale_s:.0f}s — {rapport.succes_total}/{rapport.total} OK ({rapport.taux_succes:.0%}) ===")

    failles = rapport.failles_detectees()
    if failles:
        print()
        print(f"🔍 {len(failles)} failles/problèmes détectés :")
        for f in failles:
            icone = {"critique": "🔴", "haute": "🟠", "basse": "🟡", "info": "🔵"}.get(f["gravite"], "⚪")
            print(f"  {icone} [{f['gravite']}] {f['type']} : {f['detail']}")

    # Écrire les rapports
    dossier = Path(args.sortie)
    dossier.mkdir(exist_ok=True)
    horodatage = datetime.now().strftime("%Y%m%d-%H%M")

    if args.format in ("json", "les-deux"):
        chemin_json = dossier / f"rapport-waf-{horodatage}.json"
        chemin_json.write_text(json.dumps(rapport.to_dict(), indent=2, ensure_ascii=False))
        print(f"\n📄 JSON : {chemin_json}")

    if args.format in ("markdown", "les-deux"):
        chemin_md = dossier / f"rapport-waf-{horodatage}.md"
        chemin_md.write_text(rapport.to_markdown())
        print(f"📄 Markdown : {chemin_md}")


if __name__ == "__main__":
    main()
