"""Empreintes TCP/IP par système d'exploitation.

Les WAF modernes (DataDome, Akamai) corrèlent l'empreinte TLS (JA3/JA4)
avec l'empreinte TCP/IP (TTL, window size, MSS, DF bit, options).
Une incohérence (ex: TLS Safari macOS + TCP Linux) déclenche un blocage.

Ce module fournit les profils TCP réalistes pour chaque OS et configure
les sockets sortantes du proxy pour matcher l'OS déclaré par l'empreinte TLS.
"""

from __future__ import annotations

import socket
import struct
from dataclasses import dataclass

# ── Constantes socket non toujours définies ──────────────────────────

IP_TTL = getattr(socket, "IP_TTL", 2)
IPV6_UNICAST_HOPS = getattr(socket, "IPV6_UNICAST_HOPS", 16)
TCP_MAXSEG = getattr(socket, "TCP_MAXSEG", 2)
TCP_NODELAY = getattr(socket, "TCP_NODELAY", 1)
TCP_WINDOW_CLAMP = getattr(socket, "TCP_WINDOW_CLAMP", 10)
IP_MTU_DISCOVER = getattr(socket, "IP_MTU_DISCOVER", 10)
IP_PMTUDISC_DO = 2  # Linux : forcer DF (Don't Fragment)
IP_PMTUDISC_DONT = 0


@dataclass(frozen=True)
class ProfilTCP:
    """Empreinte TCP/IP d'un système d'exploitation réel.

    Les valeurs viennent de captures p0f et de la documentation des stacks réseau.
    """

    os: str
    ttl: int              # Time To Live initial (hops avant le premier routeur)
    window: int           # Taille de fenêtre TCP initiale (SYN)
    mss: int              # Maximum Segment Size
    window_scale: int     # Facteur d'échelle de fenêtre (2^n)
    df: bool              # Don't Fragment bit
    sack: bool            # SACK Permitted
    timestamps: bool      # TCP timestamps (TSval/TSecr)
    nodelay: bool         # TCP_NODELAY (Nagle off)
    rcvbuf: int           # SO_RCVBUF suggéré


# ── Profils réels par OS ─────────────────────────────────────────────

MACOS = ProfilTCP(
    os="macos",
    ttl=64,
    window=65535,
    mss=1460,
    window_scale=6,       # facteur 64
    df=True,
    sack=True,
    timestamps=True,
    nodelay=False,
    rcvbuf=131072,        # 128 Ko, typique macOS
)

WINDOWS = ProfilTCP(
    os="windows",
    ttl=128,
    window=65535,
    mss=1460,
    window_scale=8,       # facteur 256
    df=True,
    sack=True,
    timestamps=False,     # Windows désactive les timestamps par défaut
    nodelay=True,
    rcvbuf=65536,
)

LINUX = ProfilTCP(
    os="linux",
    ttl=64,
    window=29200,
    mss=1460,
    window_scale=7,       # facteur 128
    df=True,
    sack=True,
    timestamps=True,
    nodelay=False,
    rcvbuf=131072,
)

IOS = ProfilTCP(
    os="ios",
    ttl=64,
    window=65535,
    mss=1460,
    window_scale=6,       # identique à macOS
    df=True,
    sack=True,
    timestamps=True,
    nodelay=False,
    rcvbuf=131072,
)

# ── Table de correspondance famille TLS → profil TCP ─────────────────

_PROFILS: dict[str, ProfilTCP] = {
    "macos": MACOS,
    "windows": WINDOWS,
    "linux": LINUX,
    "ios": IOS,
}

# Correspondance empreinte TLS → OS attendu
_FAMILLE_VERS_OS: dict[str, str] = {
    # Chrome
    "chrome": "windows",       # Chrome majoritairement Windows
    # Firefox
    "firefox": "windows",      # Firefox majoritairement Windows
    # Safari
    "safari": "macos",         # Safari = macOS exclusivement
    "safari_ios": "ios",       # Safari iOS
    # Edge
    "edge": "windows",         # Edge = Windows exclusivement
}


def profil_pour_famille(famille: str) -> ProfilTCP:
    """Retourne le profil TCP cohérent avec une famille de navigateur TLS.

    >>> profil_pour_famille("safari").os
    'macos'
    >>> profil_pour_famille("chrome").os
    'windows'
    """
    # Chercher par préfixe (safari_ios → ios, safari → macos)
    if famille.startswith("safari") and "ios" in famille:
        return IOS
    os_cible = _FAMILLE_VERS_OS.get(famille, "linux")
    return _PROFILS.get(os_cible, LINUX)


def profil_pour_impersonate(impersonate: str) -> ProfilTCP:
    """Déduit le profil TCP depuis un identifiant curl_cffi impersonate.

    >>> profil_pour_impersonate("safari15_5").os
    'macos'
    >>> profil_pour_impersonate("chrome131").os
    'windows'
    >>> profil_pour_impersonate("safari17_2_ios").os
    'ios'
    """
    imp = impersonate.lower()
    if "safari" in imp and "ios" in imp:
        return IOS
    if "safari" in imp:
        return MACOS
    if "chrome" in imp or "edge" in imp:
        return WINDOWS
    if "firefox" in imp:
        return WINDOWS
    return LINUX


def configurer_socket(sock: socket.socket, profil: ProfilTCP) -> None:
    """Configure une socket pour matcher le profil TCP/IP d'un OS cible.

    Doit être appelé AVANT le connect(). Modifie :
    - TTL (IP_TTL ou IPV6_UNICAST_HOPS)
    - Taille du buffer de réception (influence la fenêtre TCP)
    - MSS (TCP_MAXSEG)
    - DF bit (IP_MTU_DISCOVER)
    - TCP_NODELAY
    - TCP_WINDOW_CLAMP (Linux seulement)
    """
    family = sock.family

    # TTL / Hop Limit
    if family == socket.AF_INET:
        sock.setsockopt(socket.IPPROTO_IP, IP_TTL, profil.ttl)
    elif family == socket.AF_INET6:
        sock.setsockopt(socket.IPPROTO_IPV6, IPV6_UNICAST_HOPS, profil.ttl)

    # Buffer de réception → influence la fenêtre TCP annoncée
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, profil.rcvbuf)

    # MSS
    try:
        sock.setsockopt(socket.IPPROTO_TCP, TCP_MAXSEG, profil.mss)
    except OSError:
        pass  # Certains noyaux refusent avant connect()

    # Don't Fragment (IPv4 seulement)
    if family == socket.AF_INET:
        try:
            pmtu = IP_PMTUDISC_DO if profil.df else IP_PMTUDISC_DONT
            sock.setsockopt(socket.IPPROTO_IP, IP_MTU_DISCOVER, pmtu)
        except OSError:
            pass

    # TCP_NODELAY (Nagle)
    sock.setsockopt(socket.IPPROTO_TCP, TCP_NODELAY, int(profil.nodelay))

    # TCP_WINDOW_CLAMP (Linux seulement — force la fenêtre max)
    if hasattr(socket, "TCP_WINDOW_CLAMP"):
        try:
            sock.setsockopt(socket.IPPROTO_TCP, TCP_WINDOW_CLAMP, profil.window)
        except OSError:
            pass
