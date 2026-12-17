"""Lecteur de sitemaps (sitemaps.org) : une liste d'adresses avec leur date de modification, sans parcourir le site.

Pur : le réseau est injecté (`lire`), rien ici ne fait de requête. Deux formes : un `<urlset>` (les adresses du site) et
un `<sitemapindex>` (d'autres fichiers de sitemap, lus à leur tour, imbriqués), en clair ou compressés (`.gz`, ou
`Content-Encoding` : reconnus à l'en-tête du fichier, pas au nom).

**Aucun analyseur XML** : un fichier de sitemap vient du site visé, donc il est hostile par hypothèse (entités externes,
« milliard de rires »). On cherche à la main, en un seul passage, les balises `<url>`/`<sitemap>` puis leur `<loc>` et
`<lastmod>`. Seules les cinq entités de base (`&amp; &lt; &gt; &quot; &apos;`) et les références numériques de
caractère (`&#xE9;`, `&#233;`) sont décodées, en un seul passage : `&amp;lt;` donne `&lt;`, `&amp;#xE9;` donne
`&#xE9;`, et une référence hors d'Unicode (`&#x110000;`, un demi-codet) reste telle quelle ; le bloc
`<![CDATA[…]]>` est déballé. Un DOCTYPE, une entité déclarée ne sont jamais interprétés, et un
commentaire est ignoré (son contenu ne compte pas).

Bornes (celles de sitemaps.org, plus celles d'un fichier hostile) :
- 50 000 adresses et 50 Mo décompressés par fichier : au-delà, la lecture de CE fichier s'arrête, avec un motif, et les
  adresses déjà lues sont gardées. Une bombe gzip n'a jamais plus de 50 Mo en mémoire : la décompression s'arrête à la
  borne, morceau par morceau ;
- profondeur d'index 3 (le sitemap de départ est la profondeur 1) ;
- nombre total de fichiers lus plafonné (`fichiers_max`, 50 par défaut) et nombre total d'adresses plafonné ;
- une adresse de plus de 2 048 caractères, qui n'est pas en http(s), ou sans `<loc>` est écartée et comptée.

Une adresse d'un autre hôte que `hotes` est écartée et comptée (`hors_hotes`) : un sitemap ne fait jamais sortir
du site.
"""

from __future__ import annotations

import re
import zlib
from collections import deque
from collections.abc import Callable, Collection
from dataclasses import dataclass, field
from urllib.parse import urldefrag, urljoin, urlsplit

from .hotes import correspond

ADRESSES_MAX = 50_000  # par fichier (sitemaps.org)
OCTETS_MAX = 50 * 1024 * 1024  # par fichier, décompressé (sitemaps.org)
PROFONDEUR_MAX = 3
FICHIERS_MAX = 50  # par défaut, tous les fichiers d'un même départ
ADRESSES_TOTAL_MAX = 500_000
LONGUEUR_ADRESSE_MAX = 2048
SITEMAPS_MAX = 10  # lignes `Sitemap:` d'un robots.txt gardées
_MORCEAU = 1024 * 1024
_GZIP = b"\x1f\x8b"

_RE_OUVERTURE = re.compile(r"<(urlset|sitemapindex)(?=[\s>/])")
# Un seul passage : les sections CDATA sont reconnues (et gardées) avant les commentaires, donc un `<!--` écrit dans
# un CDATA n'ouvre aucun commentaire.
_RE_COMMENTAIRE = re.compile(r"<!\[CDATA\[.*?(?:\]\]>|\Z)|<!--.*?(?:-->|\Z)", re.DOTALL)
# Les cinq entités de base et les références numériques de caractère (décimales `&#233;`, hexadécimales `&#xE9;`) :
# un seul passage, comme les entités de base (`&amp;#xE9;` donne `&#xE9;`). Une référence qui n'est pas un caractère
# Unicode valide (hors des codets, demi-codet, zéro) reste telle quelle, jamais une erreur.
_RE_ENTITE = re.compile(r"&(amp|lt|gt|quot|apos);|&#(?:[xX]([0-9a-fA-F]{1,8})|([0-9]{1,9}));")
_ENTITES = {"amp": "&", "lt": "<", "gt": ">", "quot": '"', "apos": "'"}
_RE_CDATA = re.compile(r"\s*<!\[CDATA\[(.*?)\]\]>\s*", re.DOTALL)
_RE_LASTMOD = re.compile(r"\d{4}-\d{2}-\d{2}(?:[Tt ][0-9:.,+\-Zz]{0,30})?")


@dataclass(frozen=True)
class Lecture:
    """Ce que le réseau rend pour UN fichier. `motif` : la lecture a échoué (rien reçu, refusée, interdite…) ;
    `tronque` : le corps a été coupé à la borne par celui qui l'a reçu (plus de `OCTETS_MAX`)."""

    statut: int | None
    corps: bytes = b""
    motif: str | None = None
    tronque: bool = False


Lecteur = Callable[[str], Lecture]


@dataclass(frozen=True)
class Entree:
    adresse: str
    lastmod: str | None = None


@dataclass
class Fichier:
    """Le compte rendu d'un fichier de sitemap lu (ou tenté)."""

    adresse: str
    profondeur: int
    forme: str | None = None  # `urlset` ou `sitemapindex`
    statut: int | None = None
    adresses: int = 0  # `<loc>` gardés (urlset) ou sitemaps enfants trouvés (index)
    avec_lastmod: int = 0
    motif: str | None = None  # pourquoi la lecture est incomplète ou a échoué


@dataclass
class Resultat:
    entrees: list[Entree] = field(default_factory=list)
    fichiers: list[Fichier] = field(default_factory=list)
    hors_hotes: int = 0  # adresses (et sitemaps enfants) d'un autre hôte, écartées
    hors_hotes_par_hote: dict[str, int] = field(default_factory=dict)  # les mêmes, par hôte
    invalides: int = 0  # `<loc>` vide, trop long ou qui n'est pas une adresse http(s)

    @property
    def motifs(self) -> list[str]:
        return [f"{f.adresse} : {f.motif}" for f in self.fichiers if f.motif]

    @property
    def avec_lastmod(self) -> int:
        return sum(1 for e in self.entrees if e.lastmod)


# ── Décodage ────────────────────────────────────────────────────────────────────────────────────


def decompresser(corps: bytes, limite: int = OCTETS_MAX) -> tuple[bytes, str | None]:
    """Le contenu d'un fichier : tel quel s'il n'est pas compressé, décompressé s'il l'est (en-tête gzip). Rend (octets,
    motif) ; jamais plus de `limite` octets en mémoire (une bombe est coupée à la borne, motif posé)."""
    if not corps.startswith(_GZIP):
        if len(corps) > limite:
            return corps[:limite], f"plus de {limite // (1024 * 1024)} Mo : lecture arrêtée à la borne"
        return corps, None
    morceaux: list[bytes] = []
    total = 0
    decodeur = zlib.decompressobj(wbits=31)  # 16 + 15 : gzip
    entree = corps
    try:
        while True:
            demande = min(_MORCEAU, limite + 1 - total)
            sortie = decodeur.decompress(entree, demande)
            entree = decodeur.unconsumed_tail
            total += len(sortie)
            morceaux.append(sortie)
            if total > limite:
                donnees = b"".join(morceaux)[:limite]
                return donnees, f"plus de {limite // (1024 * 1024)} Mo décompressés : lecture arrêtée à la borne"
            if decodeur.eof or (not entree and len(sortie) < demande):
                break
    except zlib.error as erreur:
        return b"".join(morceaux), f"gzip illisible ({erreur})"
    donnees = b"".join(morceaux)
    if not decodeur.eof:
        return donnees, "gzip coupé (fichier incomplet)"
    return donnees, None


def _entite(m: re.Match[str]) -> str:
    """Ce que vaut une entité de base ou une référence numérique ; une référence hors Unicode reste telle quelle."""
    nom, hexadecimal, decimal = m.group(1), m.group(2), m.group(3)
    if nom is not None:
        return _ENTITES[nom]
    codet = int(hexadecimal, 16) if hexadecimal is not None else int(decimal)
    if codet == 0 or codet > 0x10FFFF or 0xD800 <= codet <= 0xDFFF:
        return m.group(0)
    return chr(codet)


def _texte(valeur: str) -> str:
    """Le texte d'un élément : CDATA déballé, sinon entités de base et références numériques décodées en un seul
    passage, espaces autour retirés."""
    cdata = _RE_CDATA.fullmatch(valeur)
    if cdata is not None:
        return cdata.group(1).strip()
    return _RE_ENTITE.sub(_entite, valeur).strip()


def _element(bloc: str, nom: str) -> str | None:
    """Le texte du premier `<nom>…</nom>` d'un bloc, ou None."""
    debut = bloc.find(f"<{nom}>")
    if debut < 0:
        return None
    debut += len(nom) + 2
    fin = bloc.find(f"</{nom}>", debut)
    return None if fin < 0 else _texte(bloc[debut:fin])


def _blocs(texte: str, balise: str, debut: int):
    """Chaque `<balise …>…</balise>` à partir de `debut`, en un seul passage (aucun retour en arrière : un fichier de
    millions de balises jamais fermées reste linéaire). Rend le contenu de chaque bloc."""
    ouverture = re.compile(rf"<{balise}(?=[\s>])")
    fermeture = f"</{balise}>"
    position = debut
    while True:
        trouve = ouverture.search(texte, position)
        if trouve is None:
            return
        fin_balise = texte.find(">", trouve.end())
        fin = texte.find(fermeture, fin_balise + 1) if fin_balise >= 0 else -1
        if fin < 0:
            return
        yield texte[fin_balise + 1 : fin]
        position = fin + len(fermeture)


def _adresse_valide(brute: str | None, base: str) -> str | None:
    if not brute or len(brute) > LONGUEUR_ADRESSE_MAX:
        return None
    adresse = urldefrag(urljoin(base, brute))[0]
    morceaux = urlsplit(adresse)
    if morceaux.scheme not in ("http", "https") or not morceaux.hostname:
        return None
    return adresse


# ── Lecture ─────────────────────────────────────────────────────────────────────────────────────


def lire_sitemap(
    adresse: str,
    lire: Lecteur,
    hotes: Collection[str],
    *,
    fichiers_max: int = FICHIERS_MAX,
    profondeur_max: int = PROFONDEUR_MAX,
    adresses_max: int = ADRESSES_MAX,
    adresses_total_max: int = ADRESSES_TOTAL_MAX,
    octets_max: int = OCTETS_MAX,
    arret: Callable[[], bool] = lambda: False,
) -> Resultat:
    """Toutes les adresses d'un sitemap ou d'un index de sitemaps, dans l'ordre du fichier.

    `lire(adresse)` rend une `Lecture` (le réseau est celui de l'appelant : rythme, `robots.txt`, redirections).
    `hotes` : les seuls hôtes gardés (adresses et sitemaps enfants). `arret()` : vrai pour cesser de lire de nouveaux
    fichiers (un refus du site : l'appelant s'arrête, sans autre requête). Ne lève rien pour un fichier hostile ou
    illisible : le motif est dans `Resultat.fichiers`."""
    hotes = tuple(hotes)
    resultat = Resultat()
    connus: set[str] = {adresse}  # les fichiers lus ou en attente : jamais lus deux fois, jamais plus de `fichiers_max`
    file: deque[tuple[str, int]] = deque([(adresse, 1)])
    while file:
        courante, profondeur = file.popleft()
        fichier = Fichier(courante, profondeur)
        resultat.fichiers.append(fichier)
        if arret():
            fichier.motif = "lecture arrêtée"
            continue
        lecture = lire(courante)
        fichier.statut = lecture.statut
        if lecture.motif:
            fichier.motif = lecture.motif
            continue
        if lecture.statut is None or not 200 <= lecture.statut < 300:
            fichier.motif = f"statut {lecture.statut}"
            continue
        donnees, motif = decompresser(lecture.corps, octets_max)
        if lecture.tronque and motif is None:
            motif = f"plus de {octets_max // (1024 * 1024)} Mo : lecture arrêtée à la borne"
        texte = donnees.decode("utf-8", errors="replace").lstrip("﻿")
        del donnees
        _lire_fichier(
            texte,
            fichier,
            resultat,
            hotes,
            profondeur,
            file,
            connus,
            fichiers_max,
            profondeur_max,
            adresses_max,
            adresses_total_max,
        )
        if motif:
            fichier.motif = f"{fichier.motif} ; {motif}" if fichier.motif else motif
        if len(resultat.entrees) >= adresses_total_max:
            break
    return resultat


def _lire_fichier(
    texte: str,
    fichier: Fichier,
    resultat: Resultat,
    hotes: tuple[str, ...],
    profondeur: int,
    file: deque[tuple[str, int]],
    connus: set[str],
    fichiers_max: int,
    profondeur_max: int,
    adresses_max: int,
    adresses_total_max: int,
) -> None:
    if "<!--" in texte:
        texte = _RE_COMMENTAIRE.sub(lambda m: m.group() if m.group().startswith("<![") else "", texte)
    ouverture = _RE_OUVERTURE.search(texte)
    if ouverture is None:
        fichier.motif = "illisible : ni <urlset> ni <sitemapindex>"
        return
    fichier.forme = ouverture.group(1)
    index = fichier.forme == "sitemapindex"
    balise = "sitemap" if index else "url"
    blocs_vus = 0
    for bloc in _blocs(texte, balise, ouverture.end()):
        blocs_vus += 1
        if fichier.adresses >= adresses_max:
            fichier.motif = f"plus de {adresses_max} {'sitemaps' if index else 'adresses'} : lecture arrêtée"
            return
        if len(resultat.entrees) >= adresses_total_max:
            fichier.motif = f"plus de {adresses_total_max} adresses en tout : lecture arrêtée"
            return
        adresse = _adresse_valide(_element(bloc, "loc"), fichier.adresse)
        if adresse is None:
            resultat.invalides += 1
            continue
        hote = (urlsplit(adresse).hostname or "").lower()
        if not correspond(hote, hotes):
            resultat.hors_hotes += 1
            resultat.hors_hotes_par_hote[hote] = resultat.hors_hotes_par_hote.get(hote, 0) + 1
            continue
        fichier.adresses += 1
        if index:
            if profondeur >= profondeur_max:
                fichier.motif = f"index imbriqué sur plus de {profondeur_max} niveaux : sitemaps enfants non lus"
            elif adresse in connus:
                continue
            elif len(connus) >= fichiers_max:
                fichier.motif = f"plus de {fichiers_max} fichiers de sitemap : les suivants ne sont pas lus"
            else:
                connus.add(adresse)
                file.append((adresse, profondeur + 1))
            continue
        lastmod = _element(bloc, "lastmod")
        if lastmod is not None and _RE_LASTMOD.fullmatch(lastmod) is None:
            lastmod = None
        if lastmod:
            fichier.avec_lastmod += 1
        resultat.entrees.append(Entree(adresse, lastmod or None))
    if blocs_vus == 0 and not index and not fichier.motif:
        fichier.motif = "urlset sans aucune adresse"


def filtrer(entrees: list[Entree], filtre: re.Pattern[str] | None) -> tuple[list[Entree], int]:
    """Gardent les adresses dont le chemin (et les paramètres) correspond au motif ; sans motif, toutes. Rend
    (gardées, écartées)."""
    if filtre is None:
        return list(entrees), 0
    gardees = []
    for e in entrees:
        morceaux = urlsplit(e.adresse)
        cible = (morceaux.path or "/") + (f"?{morceaux.query}" if morceaux.query else "")
        if filtre.search(cible):  # regex-recette
            gardees.append(e)
    return gardees, len(entrees) - len(gardees)


def sitemaps_annonces(texte: str, base: str) -> tuple[str, ...]:
    """Les lignes `Sitemap:` d'un robots.txt (adresses http(s) du même hôte seulement, au plus `SITEMAPS_MAX`)."""
    hote = urlsplit(base).netloc.lower()
    trouves: list[str] = []
    for brute in texte.splitlines():
        ligne = brute.split("#", 1)[0].strip()
        nom, _, valeur = ligne.partition(":")
        if nom.strip().lower() != "sitemap" or not valeur.strip():
            continue
        adresse = urljoin(base, valeur.strip())
        morceaux = urlsplit(adresse)
        if morceaux.scheme in ("http", "https") and morceaux.netloc.lower() == hote and adresse not in trouves:
            trouves.append(adresse)
        if len(trouves) >= SITEMAPS_MAX:
            break
    return tuple(trouves)
