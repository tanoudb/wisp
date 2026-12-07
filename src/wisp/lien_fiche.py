"""Le lien d'une ligne lue dans une API : un vrai lien du site, jamais un document ni une adresse d'un autre site.

Deux outils sans requête (la vérification est donnée par l'appelant) :
- `lien_du_site(valeur, base)` : une valeur de l'API peut-elle servir de lien de fiche ? Un document (PDF, image,
  fichier), un hôte étranger au site, un texte qui n'est pas une adresse : non.
- `modele_de_lien(html, page, identifiants, verifier)` : quand l'API ne donne aucun lien de fiche mais que la page de
  liste en porte (`<a href>` qui contiennent les identifiants lus), le modèle d'adresse appris (`…/annonce/{id}`),
  vérifié sur l'échantillon. Sans modèle sûr, `None` et la raison : le lien reste vide, jamais un faux lien.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from urllib.parse import unquote, urldefrag, urljoin, urlsplit

EXTENSIONS_DOCUMENT = frozenset(
    {
        "pdf", "doc", "docx", "xls", "xlsx", "ppt", "pptx", "odt", "ods", "csv", "txt", "rtf", "zip", "rar", "7z",
        "jpg", "jpeg", "png", "gif", "webp", "svg", "avif", "bmp", "ico", "tif", "tiff",
        "mp3", "mp4", "mov", "avi", "webm", "xml", "json",
    }
)  # fmt: skip
CLES_IDENTIFIANT = ("id", "identifiant", "identifier", "uuid", "ref", "reference", "guid")
IDENTIFIANTS_MIN = 2  # il faut au moins deux fiches qui portent leur identifiant dans la page pour apprendre un modèle
VERIFIES = 3  # fiches demandées pour prouver un modèle raccourci

_RE_HREF = re.compile(r"""<a\b[^>]*?\bhref\s*=\s*(?:"([^"]*)"|'([^']*)')""", re.IGNORECASE | re.DOTALL)


def _site(hote: str) -> str:
    """Le nom de domaine sans `www.` : `www.exemple.fr` et `api.exemple.fr` partagent `exemple.fr`."""
    hote = (hote or "").lower()
    if re.fullmatch(r"[\d.]+|[0-9a-f:]+", hote) or hote == "localhost" or hote.endswith(".localhost"):
        return "machine-locale"  # le banc et les sites locaux : une adresse IP ou `*.localhost` sont un seul site
    morceaux = (hote or "").lower().removeprefix("www.").split(".")
    return ".".join(morceaux[-2:]) if len(morceaux) >= 2 else ".".join(morceaux)


def meme_site(adresse: str, base: str) -> bool:
    hote = urlsplit(adresse).hostname or ""
    return bool(hote) and _site(hote) == _site(urlsplit(base).hostname or "")


def est_document(adresse: str) -> bool:
    chemin = unquote(urlsplit(adresse).path).rsplit("/", 1)[-1]
    return "." in chemin and chemin.rsplit(".", 1)[-1].lower() in EXTENSIONS_DOCUMENT


def lien_du_site(valeur: object, base: str) -> bool:
    """La valeur est-elle l'adresse d'une page du site de `base` (relative ou absolue) et non un document ?"""
    if not isinstance(valeur, str) or not valeur.strip():
        return False
    texte = valeur.strip()
    if re.match(r"^[a-z][a-z0-9+.\-]*:", texte, re.IGNORECASE) and not re.match(r"^https?://", texte, re.IGNORECASE):
        return False  # mailto:, tel:, data:, javascript:
    adresse = urljoin(base, texte)
    return not est_document(adresse) and (not base or meme_site(adresse, base))


def cle_identifiant(elements: list[dict]) -> str | None:
    """La clé qui porte l'identifiant des éléments : remplie (texte ou entier) et différente dans **tous**."""
    for nom in CLES_IDENTIFIANT:
        for cle in elements[0] if elements else ():
            if str(cle).lower() != nom:
                continue
            valeurs = [e.get(cle) for e in elements]
            if all(isinstance(v, str | int) and not isinstance(v, bool) and str(v).strip() for v in valeurs) and len(
                {str(v) for v in valeurs}
            ) == len(valeurs):
                return str(cle)
    return None


@dataclass(frozen=True)
class Modele:
    gabarit: str  # `https://exemple.fr/annonce/{id}`
    raison: str  # ce que l'écran dit : le modèle exact ou raccourci, et comment il a été prouvé


def _hrefs(html: str, page: str) -> list[str]:
    adresses = []
    for brut in _RE_HREF.findall(html):
        href = (brut[0] or brut[1]).strip()
        if not href or href.startswith("#") or "{" in href or "}" in href:
            continue
        adresse = urldefrag(urljoin(page, href))[0]
        if urlsplit(adresse).scheme in ("http", "https") and meme_site(adresse, page) and not est_document(adresse):
            adresses.append(adresse)
    return adresses


def _remplace(adresse: str, identifiant: str) -> str | None:
    """L'adresse où l'identifiant (un mot entier du chemin) est devenu `{id}` ; `None` s'il n'y est pas exactement une
    fois."""
    chemin = urlsplit(adresse).path
    motif = re.compile(rf"(?<![0-9A-Za-z]){re.escape(identifiant)}(?![0-9A-Za-z])")
    if len(motif.findall(chemin)) != 1:
        return None
    debut = adresse.index(chemin)
    return adresse[:debut] + motif.sub("{id}", chemin) + adresse[debut + len(chemin) :]


def liens_exacts(html: str, page: str, identifiants: list[str]) -> dict[str, str]:
    """Pour chaque identifiant, l'adresse de la page de liste qui le porte (un mot entier du chemin), telle qu'elle y
    est écrite : la ville, le type de bien, la requête de recherche y sont ceux de l'annonce. Sert quand aucun modèle ne
    couvre toutes les annonces ; l'adresse vient du site, elle n'est pas construite."""
    hrefs = _hrefs(html, page)
    trouves: dict[str, str] = {}
    for identifiant in identifiants:
        motif = re.compile(rf"(?<![0-9A-Za-z]){re.escape(identifiant)}(?![0-9A-Za-z])")
        for adresse in hrefs:
            if motif.search(urlsplit(adresse).path):
                trouves[identifiant] = adresse
                break
    return trouves


def modele_de_lien(
    html: str, page: str, identifiants: list[str], verifier: Callable[[str], bool]
) -> tuple[Modele | None, str]:
    """Le modèle d'adresse de fiche appris de la page de liste, ou `(None, raison)`.

    Les liens de la page qui portent l'identifiant d'un élément donnent chacun une adresse-modèle. Si tous donnent la
    même, c'est le modèle exact. Sinon (la ville, le type de bien varient dans l'adresse), seul le début commun est
    gardé (`/annonce/{id}`) : le modèle raccourci n'est écrit que si `verifier` (le site répond une vraie page) le
    prouve pour `VERIFIES` fiches de l'échantillon."""
    hrefs = _hrefs(html, page)
    trouves: dict[str, str] = {}
    for identifiant in identifiants:
        for adresse in hrefs:
            modele = _remplace(adresse, identifiant)
            if modele is not None:
                trouves[identifiant] = modele
                break
    if len(trouves) < IDENTIFIANTS_MIN:
        return None, (
            f"la page de liste ne porte le lien que de {len(trouves)} fiche(s) sur {len(identifiants)} : "
            "aucun modèle d'adresse appris"
        )
    modeles = set(trouves.values())
    if len(modeles) == 1:
        (modele,) = modeles
        return Modele(modele, f"modèle d'adresse appris de la page de liste ({len(trouves)} fiches) : {modele}"), ""
    # Le début commun des chemins, jusqu'à `{id}` : `/annonce/vente/paris/{id}` et `/annonce/vente/lyon/{id}` donnent
    # `/annonce/vente/{id}`
    chemins = [urlsplit(m).path.split("/") for m in modeles]
    if any(c[-1] != "{id}" for c in chemins):
        return None, "les adresses de fiche de la page de liste diffèrent et l'identifiant n'est pas leur fin"
    commun: list[str] = []
    for segments in zip(*(c[:-1] for c in chemins), strict=False):
        if len(set(segments)) != 1:
            break
        commun.append(segments[0])
    racine = urlsplit(next(iter(modeles)))
    court = f"{racine.scheme}://{racine.netloc}{'/'.join(commun)}/{{id}}"
    if len(commun) < 2:
        return None, f"les adresses de fiche diffèrent trop pour un modèle sûr ({court})"
    prouves = 0
    for identifiant in list(trouves)[:VERIFIES]:
        if not verifier(court.replace("{id}", identifiant)):
            return None, f"le modèle raccourci {court} n'a pas été prouvé : le site ne répond pas pour {identifiant}"
        prouves += 1
    return Modele(
        court, f"modèle d'adresse raccourci appris de la page de liste, prouvé sur {prouves} fiches : {court}"
    ), ""
