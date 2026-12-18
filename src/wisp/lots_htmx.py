"""Les lots d'une page qui se charge par htmx (`hx-get` + `hx-trigger="revealed"`, ou un bouton) : la page dit elle-même
l'adresse du lot suivant et les en-têtes qu'elle envoie avec cet appel (`hx-headers`). Le profil les relève, essaie
l'adresse sans en-tête puis avec, ne garde que les nécessaires, et retrouve d'où vient chaque valeur dans la page de
départ : un jeton se relève à chaque passe (script, motif), il n'est jamais écrit dans la recette. Un en-tête qui ne
se retrouve pas dans la page, ou qui identifie un compte, n'est pas rejoué : la méthode n'est pas fabriquée.

Pur, hors les lectures que l'appelant fournit (`lire(adresse, entetes) -> Reponse`)."""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import parse_qsl, urlsplit

from parsel import Selector

from .entetes import relever, source_de
from .json_embarque import analyser_chemin
from .recettes import _RE_NOM_IDENTIFIANT, ReleveEntete

# Des en-têtes sans compte derrière : la valeur fixe peut s'écrire dans la recette.
FIXES_PERMIS = frozenset({"referer", "x-requested-with", "accept", "accept-language", "origin"})
_RE_DECLENCHEUR = re.compile(r"revealed|intersect|click", re.IGNORECASE)
_RE_NOMBRE = re.compile(r"\d+")
_RE_NOM_ENTETE = re.compile(r"^[A-Za-z0-9!#$%&'*+.^_`|~-]+$")
PROFONDEUR_MAX = 5


@dataclass(frozen=True)
class AppelHtmx:
    """L'appel de lot que la page déclare : son adresse, le paramètre de page (un numéro) et les en-têtes envoyés."""

    adresse: str
    parametre: str
    entetes: dict[str, str]


@dataclass
class EntetesProuves:
    """Les en-têtes qu'il faut pour que le lot réponde, chacun avec sa source (`str` fixe ou `ReleveEntete`)."""

    sources: dict[str, str | ReleveEntete] = field(default_factory=dict)
    valeurs: dict[str, str] = field(default_factory=dict)  # les valeurs qui ont servi à la preuve (jamais écrites)
    lectures: int = 0
    dit: list[str] = field(default_factory=list)  # ce que le profil écrit dans le rapport (jamais une valeur relevée)


def appel_htmx(racine: Any, base: str) -> AppelHtmx | None:
    """Le premier appel `hx-get` d'un chargement par lots (adresse du même hôte avec un paramètre de page numérique)."""
    hote = (urlsplit(base).hostname or "").lower()
    for element in racine.iter():
        if not isinstance(element.tag, str):
            continue
        adresse = (element.get("hx-get") or "").strip()
        if not adresse or not _RE_DECLENCHEUR.search(element.get("hx-trigger") or "revealed"):
            continue
        morceaux = urlsplit(adresse)
        if morceaux.scheme not in ("http", "https") or (morceaux.hostname or "").lower() != hote:
            continue
        numeriques = [k for k, v in parse_qsl(morceaux.query) if _RE_NOMBRE.fullmatch(v)]
        if len(numeriques) != 1:
            continue
        entetes: dict[str, str] = {}
        try:
            declares = json.loads(element.get("hx-headers") or "{}")
        except ValueError:
            declares = {}
        if isinstance(declares, dict):
            entetes = {
                str(k): str(v)
                for k, v in declares.items()
                if isinstance(v, str | int | float)
                and _RE_NOM_ENTETE.match(str(k))
                and not _RE_NOM_IDENTIFIANT.match(str(k).lower())  # jamais un en-tête d'identification d'un compte
                and str(v).strip()
            }
        return AppelHtmx(adresse, numeriques[0], entetes)
    return None


def _chemins_de(valeur: Any, chemin: str = "", profondeur: int = 0) -> list[tuple[str, Any]]:
    if profondeur > PROFONDEUR_MAX or not isinstance(valeur, dict):
        return []
    trouves: list[tuple[str, Any]] = []
    for cle, v in valeur.items():
        ici = f"{chemin}.{cle}" if chemin else str(cle)
        if isinstance(v, dict):
            trouves += _chemins_de(v, ici, profondeur + 1)
        elif isinstance(v, str | int | float):
            trouves.append((ici, v))
    return trouves


def origine_de(nom: str, valeur: str, html: str, base: str) -> str | ReleveEntete | None:
    """D'où vient la valeur d'un en-tête dans la page de départ : une valeur fixe (referer, sans compte), le JSON d'un
    script de la page, ou un motif du HTML. `None` : introuvable, l'en-tête ne peut pas être rejoué."""
    if nom.lower() == "referer":
        return base
    if nom.lower() in FIXES_PERMIS:
        return valeur
    racine = Selector(text=html)
    for script in racine.css("script[id]"):
        identifiant = script.attrib.get("id", "")
        try:
            lu = json.loads(script.xpath("string()").get() or "")
        except ValueError:
            continue
        for chemin, v in _chemins_de(lu):
            if str(v) != valeur:
                continue
            try:
                analyser_chemin(chemin)
            except ValueError:
                continue
            releve = ReleveEntete(script=identifiant, cle=chemin)
            if relever(releve, html, ()) == valeur:
                return releve
    motif = re.escape(nom) + r"""["']?\s*[:=]\s*["']([^"']+)["']"""
    releve = ReleveEntete(motif=motif)
    if relever(releve, html, ()) == valeur:
        return releve
    return None


def prouver_les_entetes(
    appel: AppelHtmx,
    base: str,
    html: str,
    lire: Callable[[str, dict[str, str]], Any],
    bon: Callable[[Any], bool],
    *,
    sans_deja_refuse: bool = False,
    dit: list[str] | None = None,
) -> EntetesProuves | None:
    """Essaie le lot sans en-tête, puis avec tous ceux que la page envoie (et le `referer` de la page), puis retire un à
    un ceux dont le lot se passe. `bon(reponse)` : le lot est servi (statut 2xx et des éléments). `None` : même avec
    tous, le lot n'est pas servi, ou un en-tête nécessaire ne se retrouve pas dans la page. `dit` : la liste où
    écrire ce qui a été essayé (elle garde la raison même quand la preuve rend `None`)."""
    preuves = EntetesProuves(dit=dit if dit is not None else [])

    def essayer(entetes: dict[str, str]) -> bool:
        preuves.lectures += 1
        try:
            return bool(bon(lire(appel.adresse, entetes)))
        except Exception as erreur:  # noqa: BLE001 — refus de robots.txt, panne : ce lot n'est pas prouvé
            preuves.dit.append(f"lot non essayé : {erreur}")
            return False

    if not sans_deja_refuse and essayer({}):
        preuves.dit.append("le lot est servi sans en-tête")
        return preuves
    candidats = {**appel.entetes, "referer": base}
    if not essayer(candidats):
        return None
    gardes = dict(candidats)
    for nom in list(candidats):
        sans = {k: v for k, v in gardes.items() if k != nom}
        if essayer(sans):
            gardes = sans
    for nom, valeur in gardes.items():
        origine = origine_de(nom, valeur, html, base)
        if origine is None:
            preuves.dit.append(
                f"en-tête « {nom} » nécessaire, mais sa valeur ne se retrouve pas dans la page de départ"
            )
            return None
        preuves.sources[nom] = origine
        preuves.valeurs[nom] = valeur
        quoi = "fixe" if isinstance(origine, str) else source_de(origine)
        preuves.dit.append(f"en-tête « {nom} » nécessaire ({quoi})")
    return preuves
