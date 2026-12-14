"""Le proxy de sortie du transport rapide, lu dans l'environnement du poste (jamais dans le code).

Décision du 14/12/2026 (carte `t_b716dff0`) : le transport rapide (`moteur: http`) **honore** les variables
standard, comme tout client HTTP embarqué s'y attend. Avant, le transport `empreinte` (le défaut, `curl_cffi`) les
lisait avec les règles de libcurl (`http_proxy` en minuscules seulement, `HTTPS_PROXY` en majuscules seulement,
jamais `WISP_PROXY`) et le transport `nu` (`httpx`) avec celles d'`urllib` (les deux casses, et les réglages de
macOS) : un `HTTP_PROXY` posé en majuscules était donc ignoré par le défaut. Mesuré le 14/12 (carte `t_b716dff0`,
côté produit) : le proxy posé ne voyait rien, la recette locale passait en direct et la recette vers un hôte
d'Internet échouait à la résolution.

Ce que Wisp lit, pour chaque schéma (`http`, `https`) :

1. `WISP_PROXY` (la variable de Wisp, celle du Chrome du moteur et des sessions) ;
2. `HTTP_PROXY` / `http_proxy` pour http, `HTTPS_PROXY` / `https_proxy` pour https (la casse est indifférente) ;
3. `ALL_PROXY` / `all_proxy` (le repli des deux schémas, comme `urllib`).

`NO_PROXY` / `no_proxy` dit ce qui reste **direct**, et vaut pour toutes les sources ci-dessus : `*` (tout), un nom
exact (`exemple.fr`, ses sous-domaines aussi), `.exemple.fr` ou `*.exemple.fr`, un `hôte:port`, une IP (`127.0.0.1`,
`::1`). Un réseau (`10.0.0.0/8`) n'est pas lu : les deux transports ne savent pas l'exprimer, et un avis le dit
plutôt que de laisser l'un et l'autre faire autre chose.

Jamais les réglages de proxy de macOS : la même règle vaut sur Linux et dans un conteneur, et une variable se pose
dans un `docker run` alors qu'un réglage du poste ne s'y transporte pas.

Un proxy `socks5` ou une adresse illisible n'est pas lu : l'avis le dit (le transport `nu` n'a pas de client SOCKS
sans `socksio`, et la même règle doit valoir pour les deux transports). Une adresse avec identifiant est montrée
masquée (`masquer`) : jamais un mot de passe dans `resume.json` ni dans un journal.
"""

from __future__ import annotations

import ipaddress
import os
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit

SCHEMAS = ("http", "https")
VARIABLE_WISP = "WISP_PROXY"
PORTS_PAR_DEFAUT = {"http": 80, "https": 443}
# Ce qu'un réseau `NO_PROXY` ne peut pas dire, et ce qu'un schéma non HTTP vaut : l'avis dit le nom de la variable.
AVIS_RESEAU = "NO_PROXY : « {entree} » n'est pas lu (un réseau n'est pas un hôte : le nommer un à un)"


@dataclass(frozen=True)
class Direct:
    """Une entrée de `NO_PROXY` : un nom (ses sous-domaines aussi) ou une IP, avec ou sans port."""

    hote: str
    port: int | None = None

    def couvre(self, hote: str, port: int | None) -> bool:
        """Vrai quand cet hôte (et ce port) reste direct.

        Un nom couvre ses sous-domaines (`exemple.fr` couvre `www.exemple.fr`), jamais un voisin qui finit
        seulement par son texte (`malexemple.fr`). Un port donné ne couvre que lui.
        """
        if self.port is not None and port is not None and self.port != port:
            return False
        return hote == self.hote or hote.endswith(f".{self.hote}")

    def motif(self) -> str:
        """Le motif de montage `httpx` qui dit la même chose (le même ordre de priorité que `httpx` : le plus
        précis d'abord). Une IPv6 littérale s'écrit entre crochets, sans le `*` des sous-domaines."""
        base = f"all://[{self.hote}]" if ":" in self.hote else f"all://*{self.hote}"
        return base if self.port is None else f"{base}:{self.port}"

    def __str__(self) -> str:
        """L'entrée telle que `NO_PROXY` la dirait (ce que le rapport montre)."""
        return self.hote if self.port is None else f"{self.hote}:{self.port}"


@dataclass(frozen=True)
class Proxys:
    """Ce que les deux transports du cran rapide doivent utiliser : `http`, `https`, et ce qui reste direct."""

    http: str | None = None
    https: str | None = None
    tout_direct: bool = False  # `NO_PROXY=*` : aucune sortie ne passe par un proxy
    directes: tuple[Direct, ...] = ()
    avis: tuple[str, ...] = field(default_factory=tuple)  # ce qui n'est pas lu, dit (jamais deviné)

    def actif(self) -> bool:
        """Vrai quand au moins une sortie passe par un proxy (`NO_PROXY=*` coupe tout)."""
        return not self.tout_direct and (self.http is not None or self.https is not None)

    def par_schema(self, schema: str) -> str | None:
        """Le proxy du schéma (`https` pour https, `http` pour le reste), ou None."""
        return self.https if schema == "https" else self.http

    def direct(self, hote: str, port: int | None) -> bool:
        """`NO_PROXY` couvre-t-il cet hôte (nom ou IP, canonisée) et ce port ?"""
        if self.tout_direct:
            return True
        hote = _canonique(hote)
        return any(entree.couvre(hote, port) for entree in self.directes)

    def pour(self, adresse: str) -> str | None:
        """Le proxy de cette adresse : None quand elle reste directe (aucun proxy, `NO_PROXY`, ou hôte vide)."""
        morceaux = urlsplit(adresse)
        if morceaux.scheme not in SCHEMAS:  # une adresse qui n'est pas http(s) ne sort jamais par ce proxy
            return None
        proxy = self.par_schema(morceaux.scheme)
        if proxy is None or not self.actif():
            return None
        hote = (morceaux.hostname or "").strip().strip("[]")
        if not hote:
            return None
        port = morceaux.port or PORTS_PAR_DEFAUT.get(morceaux.scheme, 80)
        return None if self.direct(hote, port) else proxy

    def motifs(self) -> list[str]:
        """Les motifs de `httpx` qui disent `NO_PROXY` (vide quand tout reste direct : aucun montage à poser)."""
        return [] if self.tout_direct else [entree.motif() for entree in self.directes]

    def dire(self) -> dict[str, Any] | None:
        """Ce que le rapport dit de la sortie, masqué (jamais un identifiant) : None quand tout reste direct."""
        if not self.actif() and not self.directes and not self.avis:
            return None
        rendu: dict[str, Any] = {}
        if self.actif():
            if self.http is not None:
                rendu["http"] = masquer(self.http)
            if self.https is not None:
                rendu["https"] = masquer(self.https)
        if self.directes:
            rendu["direct"] = [str(entree) for entree in self.directes]
        if self.avis:
            rendu["avis"] = list(self.avis)
        return rendu


def _canonique(hote: str) -> str:
    """Un hôte en minuscules, une IP écrite de façon canonique (`0:0:0:0:0:0:0:1` → `::1`), sinon tel quel."""
    hote = hote.strip().lower().strip("[]")
    try:
        return str(ipaddress.ip_address(hote))
    except ValueError:
        return hote


def _hote_valide(hote: str) -> bool:
    """Un nom d'hôte d'un proxy : une IP, ou un nom (lettres, chiffres, points, traits). Jamais une espace ni une
    barre oblique (une valeur abîmée n'est pas prise pour un proxy : elle est dite)."""
    if not hote:
        return False
    try:
        ipaddress.ip_address(hote)
        return True
    except ValueError:
        pass
    return bool(re.fullmatch(r"[a-z0-9]([a-z0-9._-]*[a-z0-9])?", hote.lower()))


def _adresse(valeur: str) -> str | None:
    """`hote:port` → `http://hote:port` ; un proxy HTTP(S) seulement (sinon None : pas un proxy de ce transport).

    Un schéma autre que http/https (`socks5`, `socks5h`) n'est pas lu : le transport nu n'a pas de client SOCKS
    sans `socksio`, et les deux transports doivent faire la même chose. L'adresse rendue garde ses identifiants s'il
    y en a (le masquage ne sert qu'à l'affichage).
    """
    valeur = valeur.strip()
    if not valeur:
        return None
    if "://" not in valeur:
        valeur = f"http://{valeur}"
    try:
        morceaux = urlsplit(valeur)
        _ = morceaux.port  # un port illisible lève ici, avant que la requête parte
    except ValueError:
        return None
    if morceaux.scheme not in SCHEMAS or not _hote_valide(morceaux.hostname or ""):
        return None
    if morceaux.netloc.endswith(":"):  # un port annoncé et vide : une adresse abîmée, pas un proxy
        return None
    return valeur


def masquer(adresse: str) -> str:
    """L'adresse d'un proxy montrée sans identifiant : jamais un mot de passe dans un rapport ou un journal."""
    brut = adresse if "://" in adresse else f"http://{adresse}"
    try:
        morceaux = urlsplit(brut)
        port = f":{morceaux.port}" if morceaux.port else ""
        hote = morceaux.hostname or ""
    except ValueError:
        return "***"
    if not (morceaux.username or morceaux.password):
        return adresse
    return f"{morceaux.scheme}://***@{hote}{port}"


def _valeur(environ: Mapping[str, str], *noms: str) -> tuple[str, str]:
    """La première variable de ces noms qui n'est pas vide, avec son nom (la casse est indifférente)."""
    for nom in noms:
        brut = (environ.get(nom) or "").strip()
        if brut:
            return nom, brut
    return "", ""


def _direct(brut: str, avis: list[str]) -> Direct | None:
    """Une entrée de `NO_PROXY` : `hôte`, `hôte:port`, `[::1]:port`, `.exemple.fr` ou `*.exemple.fr`. None : dite."""
    entree = brut.strip().lower()
    hote, port = entree, None
    if "/" in entree:  # un réseau n'est pas un hôte : les deux transports ne savent pas l'exprimer
        avis.append(AVIS_RESEAU.format(entree=entree))
        return None
    if entree.startswith("["):  # IPv6 littérale, avec ou sans port
        fin = entree.find("]")
        reste = entree[fin + 1 :] if fin >= 0 else ""
        if fin < 0 or (reste and (not reste.startswith(":") or not reste[1:].isdigit())):
            avis.append(AVIS_RESEAU.format(entree=entree))
            return None
        hote = entree[1:fin]
        port = int(reste[1:]) if reste else None
    elif entree.count(":") == 1:  # `hôte:port` (une IPv6 a plusieurs `:`, elle n'a pas de port ici)
        nom, _, texte_port = entree.partition(":")
        if not texte_port.isdigit():
            avis.append(AVIS_RESEAU.format(entree=entree))
            return None
        hote, port = nom, int(texte_port)
    hote = hote.strip().lstrip(".").removeprefix("*.").strip()
    if not hote:
        avis.append(AVIS_RESEAU.format(entree=entree))
        return None
    return Direct(_canonique(hote), port)


def reglages(environ: Mapping[str, str] | None = None) -> Proxys:
    """Les proxys du transport rapide, lus une fois (par moteur) dans l'environnement du poste.

    `WISP_PROXY` d'abord, puis `HTTP(S)_PROXY` (les deux casses), puis `ALL_PROXY` ; `NO_PROXY` dit ce qui reste
    direct. Une valeur qui n'est pas un proxy HTTP(S) n'est jamais prise pour un proxy : elle est **dite** (`avis`),
    parce qu'un proxy posé qui ne voit rien est pire qu'une erreur dite.
    """
    environ = os.environ if environ is None else environ
    avis: list[str] = []

    def adresse(nom: str, brut: str) -> str | None:
        if not brut:
            return None
        lue = _adresse(brut)
        if lue is None:
            avis.append(f"{nom} ignoré : « {masquer(brut)} » n'est pas un proxy HTTP(S)")
        return lue

    nom_wisp, wisp = _valeur(environ, VARIABLE_WISP)
    proxy_wisp = adresse(nom_wisp, wisp)
    nom_http, brut_http = _valeur(environ, "HTTP_PROXY", "http_proxy")
    nom_https, brut_https = _valeur(environ, "HTTPS_PROXY", "https_proxy")
    http = proxy_wisp or adresse(nom_http, brut_http)
    https = proxy_wisp or adresse(nom_https, brut_https)
    if http is None and https is None:
        nom_all, brut_all = _valeur(environ, "ALL_PROXY", "all_proxy")
        http = https = adresse(nom_all, brut_all)

    nom_hors, brut_hors = _valeur(environ, "NO_PROXY", "no_proxy")
    tout_direct = any(morceau.strip() == "*" for morceau in brut_hors.split(","))
    directes: list[Direct] = []
    for morceau in brut_hors.split(","):
        if not morceau.strip() or morceau.strip() == "*":
            continue
        entree = _direct(morceau, avis)
        if entree is not None and entree not in directes:
            directes.append(entree)
    return Proxys(http, https, tout_direct, tuple(directes), tuple(avis))


def montages_httpx(proxys: Proxys, *, verify: Any, limits: Any) -> dict[str, Any] | None:
    """Les montages d'un `httpx.Client` qui disent les mêmes proxys que le transport `empreinte` : un transport par
    schéma, et un direct par entrée de `NO_PROXY` (le plus précis d'abord, comme `httpx` trie ses montages).

    None quand aucune sortie ne passe par un proxy : le transport direct par défaut du client suffit alors. Le client
    qui reçoit ces montages ne lit **jamais** l'environnement pour son compte (`trust_env=False`) : une seule règle,
    celle de ce module, vaut pour les deux transports.
    """
    if not proxys.actif():
        return None
    import httpx

    def direct() -> Any:
        return httpx.HTTPTransport(verify=verify, limits=limits)

    monts: dict[str, Any] = {}
    for schema in SCHEMAS:
        proxy = proxys.par_schema(schema)
        if proxy is not None:
            monts[f"{schema}://"] = httpx.HTTPTransport(proxy=httpx.Proxy(proxy), verify=verify, limits=limits)
    for motif in proxys.motifs():
        monts[motif] = direct()
    return monts
