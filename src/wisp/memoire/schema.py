"""Schéma des épisodes de la mémoire (version 1) : une tentative = une requête d'un cran pour une adresse.

Un épisode ne porte que des nombres, des énumérations à vocabulaire fixe, des empreintes et un hôte normalisé : jamais
un texte de page, une valeur de requête d'URL, un en-tête brut ni une donnée personnelle (projection en liste blanche,
`projection.py`). Aucun vecteur encodé n'y figure : les encodages sont dérivés et recalculables (`wisp.encodeurs`).

Deux versions indépendantes :
- `VERSION_SCHEMA` : la forme de l'épisode (ses champs) ;
- `VERSION_OBSERVATION` : la forme de l'observation brute (bloc explicite et bloc structurel), lue par les encodeurs.
Toute évolution d'une forme crée une nouvelle version ; les épisodes déjà écrits ne sont jamais migrés.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass

VERSION_SCHEMA = 1
VERSION_OBSERVATION = 1

ISSUES = ("ok", "bloque", "defi", "limite", "vide", "304", "erreur_reseau")
SOURCES = ("reel", "synthetique", "labo", "rejeu")
# Partition de la base : le réel d'un côté, tout ce qui est fabriqué (faux site, laboratoire, rejeu) de l'autre.
PARTITION = {"reel": "reel", "synthetique": "banc", "labo": "banc", "rejeu": "banc"}

# Les actions possibles d'une tentative (les crans du moteur `auto` ; le moteur `http` est le cran `rapide`).
CRANS = ("rapide", "navigateur", "navigateur-identite")

# Codes fermés du motif d'une issue : jamais le texte d'un verdict (`projection.motif_code`).
MOTIFS = frozenset(
    {
        "statut_4xx",
        "statut_5xx",
        "defi_js",
        "captcha",
        "retry_after",
        "vide",
        "contenu_absent",
        "refus_explicite",
        "bannissement",
        "reseau",
        "aucun",
    }
)

# Fournisseurs reconnus par le détecteur de blocage (`blocage.py`, `sentinelle.py`) ; `autre` pour un nom inconnu.
FOURNISSEURS = (
    "aucun",
    "akamai",
    "arena",
    "awswaf",
    "cloudflare",
    "cloudfront",
    "datadome",
    "hcaptcha",
    "imperva",
    "kasada",
    "perimeterx",
    "recaptcha",
    "sucuri",
    "turnstile",
    "autre",
)
TYPES_CONTENU = ("html", "json", "xml", "texte", "autre", "aucun")

# Bloc explicite : les signaux nommés que Wisp calcule lui-même avant d'agir.
EXPLICITES_V1: tuple[str, ...] = (
    "cran",
    "numero_tentative",
    "pages_hote_passe",
    "defis_hote_passe",
    "refus_hote_passe",
    "limites_hote_passe",
    "secondes_depuis_derniere",
    "debit_recent_par_min",
    "type_page",
    "fournisseur",
    "json_vu",
    "api_vue",
)
# Les signaux explicites qui sont des énumérations (les autres sont des nombres).
EXPLICITES_ENUMERES = {"cran": CRANS, "fournisseur": FOURNISSEURS}
# `type_page` : le nom d'un type de page de la recette (choisi par l'utilisateur, jamais lu dans une réponse).
_NOM_TYPE = re.compile(r"[a-z0-9_-]{1,64}")

ENTETES_SUIVIS_V1: tuple[str, ...] = (
    "set-cookie",
    "cf-ray",
    "server-timing",
    "x-cache",
    "retry-after",
    "etag",
    "last-modified",
    "content-security-policy",
    "strict-transport-security",
    "vary",
    "x-robots-tag",
)
BALISES_SUIVIES_V1: tuple[str, ...] = ("script", "form", "iframe", "a", "img", "noscript")

# Bloc structurel : la forme de la réponse, en nombres et en énumérations seulement.
STRUCTURELS_V1: tuple[str, ...] = (
    "statut",
    "octets_corps",
    "ms_total",
    "redirections",
    "type_contenu",
    "cookies_poses",
    "ressources_demandees",
    "ressources_refusees",
    *(f"entete_{nom}" for nom in ENTETES_SUIVIS_V1),
    *(f"balises_{nom}" for nom in BALISES_SUIVIES_V1),
)
STRUCTURELS_ENUMERES = {"type_contenu": TYPES_CONTENU}

_HEX16 = re.compile(r"[0-9a-f]{16}")
_UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}")
# Un hôte normalisé : minuscules, chiffres, points, tirets, deux-points (IPv6) ; jamais de chemin ni de requête.
_HOTE = re.compile(r"[a-z0-9.:-]{1,253}")


@dataclass(frozen=True)
class Observation:
    """L'observation brute, versionnée : bloc explicite et bloc structurel (`None` avant toute réponse)."""

    version: int
    explicite: dict[str, float | str]
    structurel: dict[str, float | str] | None = None


@dataclass(frozen=True)
class Episode:
    """Une tentative. `issue` None : la tentative a été interrompue (réponse jamais jugée)."""

    id: str
    version_schema: int
    mission: str
    passe: str
    source: str
    commit: str
    empreinte_recette: str
    hote: str
    type_page: str
    identite: str
    sequence: int
    adresse_hachee: str
    tentative: int
    observation_avant: Observation
    action: str
    issue: str | None
    motif: str
    cout_ms: int
    cout_octets: int
    cout_requetes: int
    observation_apres: Observation | None
    ecart_s: float | None
    horodatage: float


def _nombre_valide(valeur: object) -> bool:
    return (
        isinstance(valeur, int | float)
        and not isinstance(valeur, bool)
        and math.isfinite(float(valeur))
        and float(valeur) >= 0
    )


def _defauts_bloc(
    nom: str, bloc: dict[str, float | str], permis: tuple[str, ...], enumeres: dict[str, tuple[str, ...]]
) -> list[str]:
    defauts: list[str] = []
    for cle, valeur in bloc.items():
        if cle not in permis:
            defauts.append(f"{nom} : signal hors liste « {cle} »")
            continue
        if cle in enumeres:
            if valeur not in enumeres[cle]:
                defauts.append(f"{nom} : {cle} hors vocabulaire")
        elif nom == "explicite" and cle == "type_page":
            if not (isinstance(valeur, str) and _NOM_TYPE.fullmatch(valeur)):
                defauts.append(f"{nom} : type_page invalide")
        elif not _nombre_valide(valeur):
            defauts.append(f"{nom} : {cle} n'est pas un nombre positif fini")
    return defauts


def defauts_observation(o: Observation | None, quoi: str) -> list[str]:
    """Les défauts d'une observation (vide si valide)."""
    if o is None:
        return []
    if not isinstance(o, Observation):
        return [f"{quoi} : pas une observation"]
    if o.version != VERSION_OBSERVATION:
        return [f"{quoi} : version d'observation inconnue ({o.version})"]
    defauts = _defauts_bloc("explicite", dict(o.explicite), EXPLICITES_V1, EXPLICITES_ENUMERES)
    if o.structurel is not None:
        defauts += _defauts_bloc("structurel", dict(o.structurel), STRUCTURELS_V1, STRUCTURELS_ENUMERES)
    return [f"{quoi} : {d}" for d in defauts]


def valider(e: Episode) -> list[str]:
    """Les défauts lisibles d'un épisode ; une liste vide s'il est valide. Ne lève jamais pour un épisode mal formé."""
    defauts: list[str] = []
    if e.version_schema != VERSION_SCHEMA:
        defauts.append(f"version de schéma inconnue ({e.version_schema})")
    if not (isinstance(e.id, str) and _UUID.fullmatch(e.id)):
        defauts.append("id : un uuid4 attendu")
    if e.source not in SOURCES:
        defauts.append(f"source inconnue ({e.source!r})")
    if e.issue is not None and e.issue not in ISSUES:
        defauts.append(f"issue inconnue ({e.issue!r})")
    if e.motif not in MOTIFS:
        defauts.append("motif hors des codes fermés")
    if e.action not in CRANS:
        defauts.append("action hors des crans connus")
    if not (isinstance(e.hote, str) and _HOTE.fullmatch(e.hote)):
        defauts.append("hôte non normalisé")
    if not (isinstance(e.type_page, str) and _NOM_TYPE.fullmatch(e.type_page)):
        defauts.append("type de page invalide")
    if not (isinstance(e.adresse_hachee, str) and _HEX16.fullmatch(e.adresse_hachee)):
        defauts.append("adresse hachée : 16 hexadécimaux attendus")
    if e.identite != "" and not (isinstance(e.identite, str) and _HEX16.fullmatch(e.identite)):
        defauts.append("identité : alias haché (16 hexadécimaux) ou vide")
    for nom in ("mission", "passe", "commit", "empreinte_recette"):
        valeur = getattr(e, nom)
        if not isinstance(valeur, str) or not valeur or len(valeur) > 128 or not valeur.isprintable():
            defauts.append(f"{nom} : texte court imprimable attendu")
    for nom in ("sequence", "tentative"):
        valeur = getattr(e, nom)
        if not isinstance(valeur, int) or isinstance(valeur, bool) or valeur < 1:
            defauts.append(f"{nom} : entier ≥ 1 attendu")
    for nom in ("cout_ms", "cout_octets", "cout_requetes"):
        valeur = getattr(e, nom)
        if not isinstance(valeur, int) or isinstance(valeur, bool) or valeur < 0:
            defauts.append(f"{nom} : entier ≥ 0 attendu")
    if e.ecart_s is not None and not _nombre_valide(e.ecart_s):
        defauts.append("ecart_s : nombre positif fini ou vide")
    if not _nombre_valide(e.horodatage):
        defauts.append("horodatage invalide")
    if e.observation_avant is None:
        defauts.append("observation avant absente")
    defauts += defauts_observation(e.observation_avant, "observation avant")
    defauts += defauts_observation(e.observation_apres, "observation après")
    return defauts
