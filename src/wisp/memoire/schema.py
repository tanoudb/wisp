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
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

VERSION_SCHEMA = 1
VERSION_OBSERVATION = 1

ISSUES = ("ok", "bloque", "defi", "limite", "vide", "304", "erreur_reseau")
SOURCES = ("reel", "synthetique", "labo", "rejeu")
# Partition de la base : le réel d'un côté, tout ce qui est fabriqué (faux site, laboratoire, rejeu) de l'autre.
PARTITION = {"reel": "reel", "synthetique": "banc", "labo": "banc", "rejeu": "banc"}

# Les actions possibles d'une tentative (les crans du moteur `auto` ; le moteur `http` est le cran `rapide`).
CRANS = ("rapide", "navigateur", "navigateur-identite")

# La politique qui a choisi l'action : les règles fixes du moteur, ou les règles de mémoire (`--cerveau`) quand elles
# ont choisi le cran de départ. Leur version est écrite dans le code (`regles.VERSIONS_POLITIQUE`), pas le commit.
POLITIQUES = ("regles-fixes", "regles-memoire", "collecte-eps", "bandit-reference")
TOLERANCE_DISTRIBUTION = 1e-9
# Les trois points de décision de la partie 2 ; leurs décisions `rythme` et `retrait` n'existent pas dans les
# épisodes : elles ont leur journal (`LigneDecision`, table `decisions_<partition>`).
POINTS = ("cran", "rythme", "retrait")
# Les seuls noms que le contexte d'une décision peut porter (bloc explicite sans cran ni type de page, plus les faits).
CONTEXTE_DECISION = (
    *(n for n in (
        "numero_tentative", "pages_hote_passe", "defis_hote_passe", "refus_hote_passe", "limites_hote_passe",
        "secondes_depuis_derniere", "debit_recent_par_min", "fournisseur", "json_vu", "api_vue",
    )),
    "cran_qui_suffit", "crans_perdants", "limites_recentes", "defis_recents", "age_j",
    "pages_identite",  # le nombre de pages lues par l'identité (point `retrait`) : l'état de l'identité
)  # fmt: skip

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
    # Journal de décision (aucune décision n'en dépend ; il sert aux évaluations hors ligne, IPW et DR).
    politique: str
    version_politique: str
    actions_possibles: tuple[str, ...]  # les crans disponibles au moment du choix
    propension: float  # probabilité de l'action choisie (1.0 pour une politique déterministe)
    distribution: dict[str, float] | None  # probabilité de chaque action possible, quand elle est connue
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
    nom: str, bloc: dict[str, float | str], permis: tuple[str, ...], enumeres: Mapping[str, Sequence[str]]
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


def _defauts_decision(e: Episode) -> list[str]:
    """Les défauts du journal de décision : politique, actions possibles, propension, distribution."""
    defauts: list[str] = []
    if e.politique not in POLITIQUES:
        defauts.append(f"politique inconnue ({e.politique!r})")
    version = e.version_politique
    if not isinstance(version, str) or not version or len(version) > 64 or not version.isprintable():
        defauts.append("version_politique : texte court imprimable attendu")
    possibles = e.actions_possibles
    possibles_valides = (
        isinstance(possibles, tuple)
        and bool(possibles)
        and len(set(possibles)) == len(possibles)
        and all(a in CRANS for a in possibles)
    )
    if not possibles_valides:
        defauts.append("actions_possibles : crans connus, sans doublon, au moins un")
    elif e.action not in possibles:
        defauts.append("actions_possibles : l'action choisie n'y figure pas")
    propension = e.propension
    propension_valide = _nombre_valide(propension) and 0 < float(propension) <= 1
    if not propension_valide:
        defauts.append("propension : nombre dans ]0, 1] attendu")
    distribution = e.distribution
    if distribution is None:
        return defauts
    if not isinstance(distribution, dict):
        return [*defauts, "distribution : dictionnaire ou vide attendu"]
    if possibles_valides and set(distribution) != set(possibles):
        defauts.append("distribution : les clés doivent être exactement les actions_possibles")
    valeurs = list(distribution.values())
    if not all(_nombre_valide(v) and float(v) <= 1 for v in valeurs):
        defauts.append("distribution : probabilités dans [0, 1] attendues")
    elif abs(sum(float(v) for v in valeurs) - 1) > TOLERANCE_DISTRIBUTION:
        defauts.append("distribution : la somme doit valoir 1")
    elif propension_valide and e.action in distribution and abs(float(distribution[e.action]) - propension) > 0:
        defauts.append("distribution : la probabilité de l'action choisie doit égaler la propension")
    return defauts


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
    defauts += _defauts_decision(e)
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


@dataclass(frozen=True)
class LigneDecision:
    """Une décision journalisée (les points `rythme` et `retrait`, et le point `cran` quand on veut la relier).

    `id_episode` relie la décision `cran` à l'épisode de sa première tentative ; `identite` (alias haché) et `passe`
    relient les autres aux pages suivantes de la même identité. `resultat` : la récompense observée une fois l'horizon
    écoulé ; None tant qu'elle n'est pas connue, ou si la trajectoire est censurée (jamais « aucun incident »)."""

    id: str
    passe: str
    mission: str
    source: str
    hote: str
    point: str
    horodatage: float
    action: str  # l'action, en texte (`1.5` pour un multiplicateur)
    actions_possibles: tuple[str, ...]
    propension: float
    distribution: dict[str, float]
    politique: str
    version_politique: str
    contexte: dict[str, float | str]
    identite: str = ""
    id_episode: str = ""
    jour: int = 0
    resultat: float | None = None


def valider_decision(d: LigneDecision) -> list[str]:
    """Les défauts lisibles d'une décision journalisée ; vide si elle est valide. Ne lève jamais."""
    defauts: list[str] = []
    if not (isinstance(d.id, str) and _UUID.fullmatch(d.id)):
        defauts.append("id : un uuid4 attendu")
    if d.point not in POINTS:
        defauts.append(f"point inconnu ({d.point!r})")
    if d.source not in SOURCES:
        defauts.append(f"source inconnue ({d.source!r})")
    if d.politique not in POLITIQUES:
        defauts.append(f"politique inconnue ({d.politique!r})")
    if not (isinstance(d.version_politique, str) and d.version_politique and len(d.version_politique) <= 64):
        defauts.append("version_politique : texte court attendu")
    if not (isinstance(d.hote, str) and _HOTE.fullmatch(d.hote)):
        defauts.append("hôte non normalisé")
    if d.identite != "" and not (isinstance(d.identite, str) and _HEX16.fullmatch(d.identite)):
        defauts.append("identité : alias haché ou vide")
    if not _nombre_valide(d.horodatage):
        defauts.append("horodatage invalide")
    possibles = d.actions_possibles
    if not (isinstance(possibles, tuple) and possibles and len(set(possibles)) == len(possibles)):
        defauts.append("actions_possibles : au moins une, sans doublon")
    elif d.action not in possibles:
        defauts.append("actions_possibles : l'action choisie n'y figure pas")
    if not (_nombre_valide(d.propension) and 0 < float(d.propension) <= 1):
        defauts.append("propension : nombre dans ]0, 1] attendu")
    dist = d.distribution
    if not isinstance(dist, dict) or set(dist) != set(possibles):
        defauts.append("distribution : exactement les actions possibles")
    elif abs(sum(dist.values()) - 1) > TOLERANCE_DISTRIBUTION or any(not (0 <= v <= 1) for v in dist.values()):
        defauts.append("distribution : probabilités dans [0, 1], somme 1")
    elif d.action in dist and dist[d.action] != d.propension:
        defauts.append("distribution : la probabilité de l'action choisie doit égaler la propension")
    if not isinstance(d.contexte, dict) or any(k not in CONTEXTE_DECISION for k in d.contexte):
        defauts.append("contexte : signal hors liste")
    if d.resultat is not None and not (isinstance(d.resultat, int | float) and math.isfinite(float(d.resultat))):
        defauts.append("resultat : nombre fini ou vide")
    return defauts
