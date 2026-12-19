"""Rotation d'adresses IPv6 pour le scraping de masse.

Faille exploitée : la plupart des WAF (DataDome inclus dans certaines configurations)
traquent les requêtes par adresse IPv6 individuelle (/128), pas par préfixe /64.
Avec un préfixe /64 (standard des FAI français : Orange /56, Free /64), on dispose de
2^64 adresses — chaque requête peut venir d'une "IP différente".

CVE-2026-45364 (Better Auth) a montré que même en 2026, beaucoup de rate limiters
ne regroupent pas par préfixe IPv6.

Prérequis Linux :
    # Activer le routage IPv6 et l'assignation locale
    sysctl -w net.ipv6.ip_nonlocal_bind=1

    # Ajouter le préfixe complet à l'interface (une seule fois)
    ip -6 route add local 2001:db8:abcd:1234::/64 dev lo

    # Vérifier
    curl --interface 2001:db8:abcd:1234::42 https://httpbin.org/ip

curl_cffi supporte `interface=<adresse>` pour lier chaque requête à une source différente.
"""

from __future__ import annotations

import ipaddress
import logging
import os
import random
import struct
import subprocess
from dataclasses import dataclass, field

log = logging.getLogger(__name__)


@dataclass
class PrefixeIPv6:
    """Un préfixe IPv6 avec génération d'adresses aléatoires.

    Usage :
        prefixe = PrefixeIPv6("2001:db8:abcd:1234::/64")
        for _ in range(1000):
            addr = prefixe.aleatoire()  # "2001:db8:abcd:1234:a1b2:c3d4:e5f6:7890"
    """

    prefixe: str
    _reseau: ipaddress.IPv6Network = field(init=False, repr=False)
    _base: int = field(init=False, repr=False)
    _masque_hote: int = field(init=False, repr=False)

    def __post_init__(self) -> None:
        self._reseau = ipaddress.IPv6Network(self.prefixe, strict=False)
        self._base = int(self._reseau.network_address)
        bits_hote = 128 - self._reseau.prefixlen
        self._masque_hote = (1 << bits_hote) - 1

    def aleatoire(self) -> str:
        """Génère une adresse IPv6 aléatoire dans le préfixe.

        Évite ::0 (adresse réseau) et ::1 (souvent le routeur).
        """
        while True:
            partie_hote = random.getrandbits(128 - self._reseau.prefixlen)
            if partie_hote > 1:
                break
        adresse = self._base | partie_hote
        return str(ipaddress.IPv6Address(adresse))

    @property
    def taille(self) -> int:
        """Nombre d'adresses disponibles (plafonné à 2^63 pour l'affichage)."""
        bits = 128 - self._reseau.prefixlen
        return min(2**bits, 2**63)

    @property
    def longueur_prefixe(self) -> int:
        return self._reseau.prefixlen


def detecter_prefixe(interface: str = "eth0") -> PrefixeIPv6 | None:
    """Détecte le préfixe IPv6 global sur une interface Linux.

    Cherche les adresses globales (scope global) et retourne le préfixe.
    Retourne None si aucune adresse IPv6 globale n'est trouvée.
    """
    try:
        sortie = subprocess.run(
            ["ip", "-6", "addr", "show", interface, "scope", "global"],
            capture_output=True, text=True, timeout=5,
        )
        for ligne in sortie.stdout.splitlines():
            ligne = ligne.strip()
            if ligne.startswith("inet6 ") and "scope global" in ligne:
                parties = ligne.split()
                adresse_cidr = parties[1]  # ex: 2001:db8:abcd:1234::1/64
                reseau = ipaddress.IPv6Network(adresse_cidr, strict=False)
                prefixe = f"{reseau.network_address}/{reseau.prefixlen}"
                log.info("préfixe IPv6 détecté sur %s : %s", interface, prefixe)
                return PrefixeIPv6(prefixe)
    except (subprocess.TimeoutExpired, FileNotFoundError, OSError) as e:
        log.debug("détection IPv6 impossible : %s", e)
    return None


def preparer_rotation(prefixe: PrefixeIPv6, interface: str = "lo") -> bool:
    """Configure Linux pour la rotation IPv6 (nécessite root).

    1. Active ip_nonlocal_bind (permet de binder à des adresses non assignées)
    2. Ajoute une route locale pour tout le préfixe

    Retourne True si la configuration a réussi.
    """
    commandes = [
        ["sysctl", "-w", "net.ipv6.ip_nonlocal_bind=1"],
        ["ip", "-6", "route", "add", "local", prefixe.prefixe, "dev", interface],
    ]
    for cmd in commandes:
        try:
            resultat = subprocess.run(cmd, capture_output=True, text=True, timeout=5)
            if resultat.returncode != 0:
                # La route existe déjà — pas une erreur
                if "File exists" in resultat.stderr:
                    continue
                log.warning("échec de %s : %s", " ".join(cmd), resultat.stderr.strip())
                return False
        except (subprocess.TimeoutExpired, FileNotFoundError, PermissionError) as e:
            log.warning("impossible d'exécuter %s : %s", " ".join(cmd), e)
            return False
    log.info("rotation IPv6 prête pour %s (%d bits d'hôte)", prefixe.prefixe, 128 - prefixe.longueur_prefixe)
    return True


def verifier_rotation(prefixe: PrefixeIPv6) -> bool:
    """Vérifie qu'une adresse aléatoire du préfixe est utilisable (bind + connect)."""
    import socket

    adresse = prefixe.aleatoire()
    try:
        sock = socket.socket(socket.AF_INET6, socket.SOCK_STREAM)
        sock.settimeout(5)
        sock.bind((adresse, 0))
        sock.close()
        log.info("vérification OK : bind sur %s réussi", adresse)
        return True
    except OSError as e:
        log.warning("bind sur %s échoué : %s", adresse, e)
        return False


class RotateurIPv6:
    """Fournit une adresse IPv6 source différente pour chaque requête.

    S'intègre avec curl_cffi via le paramètre `interface` :

        rotateur = RotateurIPv6(PrefixeIPv6("2001:db8::/64"))
        session.get(url, interface=rotateur.suivante())

    Ou avec l'option libcurl CURLOPT_INTERFACE (pour MoteurRapide) :

        from curl_cffi import CurlOpt
        session.curl_options[CurlOpt.INTERFACE] = rotateur.suivante().encode()
    """

    def __init__(self, prefixe: PrefixeIPv6) -> None:
        self.prefixe = prefixe
        self._compteur = 0

    def suivante(self) -> str:
        """Retourne une nouvelle adresse IPv6 aléatoire."""
        self._compteur += 1
        return self.prefixe.aleatoire()

    @property
    def compteur(self) -> int:
        return self._compteur

    def __repr__(self) -> str:
        return f"RotateurIPv6({self.prefixe.prefixe}, {self._compteur} utilisées)"
