"""Le lien d'une ligne lue dans une API : un vrai lien du site, jamais un document ni une adresse d'un autre site.

Deux outils sans requête (la vérification est donnée par l'appelant) :
- `lien_du_site(valeur, base)` : une valeur de l'API peut-elle servir de lien de fiche ? Un document (PDF, image,
  fichier), un hôte étranger au site, un texte qui n'est pas une adresse : non.
- `modele_de_lien(html, page, identifiants, verifier)` : quand l'API ne donne aucun lien de fiche mais que la page de
  liste en porte (`<a href>` qui contiennent les identifiants lus), le modèle d'adresse appris (`…/annonce/{id}`),
  vérifié sur l'échantillon. Sans modèle sûr, `None` et la raison : le lien reste vide, jamais un faux lien.
"""

from __future__ import annotations

import json
import re
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass, field
from html import unescape
from urllib.parse import unquote, urldefrag, urljoin, urlsplit

from . import hotes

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


def _machine_locale(hote: str) -> bool:
    """Le banc et les sites locaux : une adresse IP ou `*.localhost` sont un seul site."""
    return bool(re.fullmatch(r"[\d.]+|[0-9a-f:]+", hote)) or hote == "localhost" or hote.endswith(".localhost")


def meme_site(adresse: str, base: str) -> bool:
    """Le lien est-il sur le site de `base` ? La règle de la récolte (`hotes.meme_site`, `hotes.meme_domaine` : un
    suffixe partagé comme `co.uk` ou `github.io` ne fait pas un site), et la machine locale est un seul site."""
    hote = (urlsplit(adresse).hostname or "").lower()
    origine = (urlsplit(base).hostname or "").lower()
    if not hote or not origine:
        return False
    if _machine_locale(hote) or _machine_locale(origine):
        return _machine_locale(hote) and _machine_locale(origine)
    return hotes.meme_site(origine, hote) or hotes.meme_domaine(origine, hote)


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
    # Un modèle à correspondances : `{champ|adresse}` et `{champ|table:champ}` dans le gabarit, les tables apprises, et
    # les champs constants dont la valeur est gardée dans le chemin (`surveille` : une autre valeur = lien vide).
    tables: dict[str, dict[str, str]] = field(default_factory=dict)
    surveille: dict[str, str] = field(default_factory=dict)


_RE_ACCOLADES = re.compile(r"\{([^{}]+)\}")
AMBIGU = "aucun choix arbitraire"  # la fin de la raison quand plusieurs sources expliquent un même morceau
_RE_NOM_DE_CHAMP = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


def texte_de(valeur: object) -> str:
    """Le texte d'une valeur d'annonce, le même à l'apprentissage et à la récolte (un booléen s'écrit comme en JSON)."""
    return json.dumps(valeur) if isinstance(valeur, bool) else str(valeur)


def adresse_de(texte: str) -> str:
    """Un texte mis en forme d'adresse : minuscules, accents retirés, espaces et ponctuation devenus `-`."""
    sans_accent = unicodedata.normalize("NFKD", texte).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^a-z0-9]+", "-", sans_accent.lower()).strip("-")


def rendre(
    gabarit: str,
    tables: dict[str, dict[str, str]],
    surveille: dict[str, str],
    lire: Callable[[str], object],
) -> tuple[str | None, list[str]]:
    """Le texte d'un gabarit pour une annonce, et les alertes. `lire(chemin)` rend la valeur unique de l'annonce, ou
    `None` si elle manque. Une valeur absente, absente de sa table, ou un champ surveillé qui change :
    `(None, alertes)`, jamais un texte deviné ni à trous."""
    alertes: list[str] = []
    for chemin, attendu in surveille.items():
        valeur = lire(chemin)
        if valeur is None:
            alertes.append(f"« {chemin} » est absent : la recette est apprise sur « {attendu} »")
        elif texte_de(valeur) != attendu:
            alertes.append(f"« {chemin} » vaut « {texte_de(valeur)} » : la recette est apprise sur « {attendu} »")
    manque = bool(alertes)

    def remplacer(trouve: re.Match[str]) -> str:
        nonlocal manque
        chemin, _, filtre = trouve.group(1).partition("|")
        valeur = lire(chemin)
        if valeur is None or isinstance(valeur, dict | list) or (filtre and not texte_de(valeur).strip()):
            if filtre:
                alertes.append(f"« {chemin} » est absent ou vide : le lien n'est pas construit")
            manque = True
            return ""
        texte = texte_de(valeur)
        if filtre == "adresse":
            return adresse_de(texte)
        if filtre.startswith("table:"):
            nom = filtre.removeprefix("table:")
            if texte not in tables.get(nom, {}):
                alertes.append(f"« {chemin} » : la valeur « {texte} » n'est pas dans la table apprise ({nom})")
                manque = True
                return ""
            return tables[nom][texte]
        return texte

    texte = _RE_ACCOLADES.sub(remplacer, gabarit)
    return (None if manque else texte), alertes


def _hrefs(html: str, page: str) -> list[str]:
    adresses = []
    for brut in _RE_HREF.findall(html):
        href = unescape((brut[0] or brut[1]).strip())  # une adresse lue dans un attribut HTML : `&amp;` est `&`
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


VALEUR_MIN_TEXTE = 12  # un titre : au moins ce nombre de caractères et deux mots
VALEUR_MIN_NOMBRE = 1000  # un prix : un nombre qu'une page n'écrit pas par hasard


def _compact(texte: str) -> str:
    return re.sub(r"\s+", " ", texte.replace("\xa0", " ").replace(" ", " ")).strip().casefold()


def _ecritures_du_nombre(nombre: int) -> list[str]:
    """Un nombre tel qu'une page l'écrit : collé, ou par milliers (espace, point, virgule)."""
    brut = str(nombre)
    milliers = f"{nombre:,}"
    return [brut, milliers.replace(",", " "), milliers.replace(",", "."), milliers]


def page_porte_l_annonce(html: str, element: dict, adresse: str) -> bool:
    """La page porte-t-elle une valeur de l'annonce qui n'est pas dans son adresse (le titre, ou le prix tel que la page
    l'écrit) ? Une coquille identique à n'importe quelle adresse n'en porte aucune : elle ne prouve rien."""
    page = _compact(unescape(html))
    dans_l_adresse = _compact(unquote(adresse))
    for valeur in element.values():
        if isinstance(valeur, bool):
            continue
        if isinstance(valeur, str):
            texte = _compact(unescape(valeur))
            if len(texte) >= VALEUR_MIN_TEXTE and " " in texte and texte not in dans_l_adresse and texte in page:
                return True
        elif isinstance(valeur, int | float) and valeur >= VALEUR_MIN_NOMBRE and float(valeur).is_integer():
            for ecriture in _ecritures_du_nombre(int(valeur)):
                chiffres = rf"(?<![0-9]){re.escape(_compact(ecriture))}(?![0-9])"
                if not re.search(chiffres, dans_l_adresse) and re.search(chiffres, page):
                    return True
    return False


def _champs_simples(elements: list[dict], cle: str) -> list[str]:
    """Les champs du premier niveau dont le nom s'écrit dans un gabarit, hors la clé d'identifiant."""
    noms: dict[str, None] = {}
    for element in elements:
        for nom in element:
            if isinstance(nom, str) and nom != cle and nom != "id" and _RE_NOM_DE_CHAMP.fullmatch(nom):
                noms[nom] = None
    return list(noms)


def _valeurs_du_champ(elements: list[dict], nom: str) -> list[str] | None:
    """Le texte du champ dans chaque exemple ; `None` si l'un manque, est vide ou n'est pas une valeur simple (un champ
    absent n'est pas une valeur)."""
    valeurs = []
    for element in elements:
        valeur = element.get(nom)
        if valeur is None or isinstance(valeur, dict | list) or not texte_de(valeur).strip():
            return None
        valeurs.append(texte_de(valeur))
    return valeurs


def _table(valeurs: list[str], morceaux: list[str]) -> dict[str, str] | None:
    """La table valeur → morceau, si elle remplit les conditions : un pour un (autant de valeurs que de morceaux, chaque
    valeur donne toujours le même morceau) et des valeurs qui se répètent (moins de valeurs distinctes que la moitié des
    exemples : un champ aux valeurs toutes différentes « expliquerait » n'importe quoi)."""
    table: dict[str, str] = {}
    for valeur, morceau in zip(valeurs, morceaux, strict=True):
        if table.setdefault(valeur, morceau) != morceau:
            return None
    if len(set(table.values())) != len(table) or len(table) * 2 >= len(valeurs):
        return None
    return table


def modele_a_correspondances(liens: dict[str, str], elements: list[dict], cle: str) -> tuple[Modele | None, str]:
    """Le modèle d'adresse quand les liens exacts diffèrent d'une annonce à l'autre : pour chaque morceau du chemin (et
    la requête), **une** source qui reproduit tous les exemples (la valeur d'un champ, cette valeur mise en forme
    d'adresse, ou une table apprise), ou le morceau identique partout, écrit tel quel (et les champs constants qui
    l'expliquent sont surveillés). Plusieurs sources pour un morceau, ou aucune : `(None, raison)`, jamais un choix
    arbitraire."""
    exemples = [(e, liens[str(e[cle])]) for e in elements if cle in e and str(e[cle]) in liens]
    if len(exemples) < IDENTIFIANTS_MIN:
        return None, "pas assez d'exemples pour apprendre des correspondances"
    decoupes = [urlsplit(adresse) for _, adresse in exemples]
    if len({(d.scheme, d.netloc) for d in decoupes}) != 1:
        return None, "les adresses de fiche n'ont pas le même hôte"
    chemins = [d.path.split("/") for d in decoupes]
    rangs = {
        tuple(i for i, m in enumerate(chemin) if m == str(e[cle]))
        for (e, _), chemin in zip(exemples, chemins, strict=True)
    }
    if len({len(c) for c in chemins}) != 1 or len(rangs) != 1 or len(next(iter(rangs))) != 1:
        return None, "l'identifiant n'est pas, au même rang, un morceau entier du chemin de chaque adresse"
    (rang_id,) = next(iter(rangs))
    requetes = [d.query for d in decoupes]
    echantillon = [e for e, _ in exemples]
    champs = _champs_simples(echantillon, cle)
    tables: dict[str, dict[str, str]] = {}
    surveille: dict[str, str] = {}

    def source(morceaux: list[str]) -> tuple[str | None, str]:
        """`({champ|filtre}, "")` pour un morceau qui varie, ou `(None, raison)`."""
        trouvees: list[tuple[str, str, dict[str, str] | None]] = []
        for nom in champs:
            valeurs = _valeurs_du_champ(echantillon, nom)
            if valeurs is None:
                continue
            if valeurs == morceaux:
                trouvees.append((nom, "", None))
            elif [adresse_de(v) for v in valeurs] == morceaux:
                trouvees.append((nom, "|adresse", None))
            elif (table := _table(valeurs, morceaux)) is not None:
                trouvees.append((nom, f"|table:{nom}", table))
        exemple = ", ".join(sorted(set(morceaux))[:3])
        if not trouvees:
            return None, f"aucun champ de l'annonce n'explique le morceau d'adresse qui prend les valeurs {exemple}"
        if len(trouvees) > 1:
            noms = ", ".join(t[0] for t in trouvees)
            return None, f"plusieurs champs expliquent le morceau d'adresse {exemple} ({noms}) : {AMBIGU}"
        nom, filtre, table = trouvees[0]
        if table is not None:
            tables[nom] = table
        return "{" + nom + filtre + "}", ""

    def surveiller(constant: str) -> None:
        for nom in champs:
            valeurs = _valeurs_du_champ(echantillon, nom)
            if valeurs is None or len(set(valeurs)) != 1:
                continue
            if constant and (valeurs[0] == constant or adresse_de(valeurs[0]) == constant):
                surveille[nom] = valeurs[0]

    ecrits: list[str] = []
    for rang in range(len(chemins[0])):
        if rang == rang_id:
            ecrits.append("{id}")
            continue
        morceaux = [c[rang] for c in chemins]
        if len(set(morceaux)) == 1:
            ecrits.append(morceaux[0])
            surveiller(morceaux[0])
            continue
        ecrit, raison = source(morceaux)
        if ecrit is None:
            return None, raison
        ecrits.append(ecrit)
    gabarit = f"{decoupes[0].scheme}://{decoupes[0].netloc}{'/'.join(ecrits)}"
    if any(requetes):
        if len(set(requetes)) == 1:
            gabarit += f"?{requetes[0]}"
        else:
            ecrit, raison = source(requetes)
            if ecrit is None:
                return None, raison
            gabarit += f"?{ecrit}"
    raison = f"modèle à correspondances appris de la page de liste ({len(exemples)} fiches) : {gabarit}"
    return Modele(gabarit, raison, tables, surveille), ""


def modele_de_lien(
    html: str,
    page: str,
    identifiants: list[str],
    verifier: Callable[[str, str], bool],
    *,
    elements: list[dict] | None = None,
    cle: str = "id",
) -> tuple[Modele | None, str]:
    """Le modèle d'adresse de fiche appris de la page de liste, ou `(None, raison)`.

    Les liens de la page qui portent l'identifiant d'un élément donnent chacun une adresse-modèle. Si tous donnent la
    même, c'est le modèle exact. Sinon (la ville, le type de bien varient dans l'adresse), seul le début commun est
    gardé (`/annonce/{id}`) : le modèle raccourci n'est écrit que si `verifier` (le site répond une vraie page) le
    prouve pour `VERIFIES` fiches de l'échantillon. Avant lui, quand `elements` est donné, un modèle à correspondances
    (`modele_a_correspondances`) : il reproduit chaque lien de la page, aucune requête n'est nécessaire.
    `verifier(adresse, identifiant)` : la fiche demandée est-elle une vraie page de cette annonce ?"""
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
    avant = ""
    if elements is not None:
        modele, avant = modele_a_correspondances(liens_exacts(html, page, identifiants), elements, cle)
        if modele is not None:
            return modele, ""
        if avant.endswith(AMBIGU):  # deux sources : pas de modèle, et pas de modèle raccourci à la place
            return None, f"les adresses de fiche diffèrent d'une annonce à l'autre ; {avant}"
        avant = f" ({avant})"
    # Le début commun des chemins, jusqu'à `{id}` : `/annonce/vente/paris/{id}` et `/annonce/vente/lyon/{id}` donnent
    # `/annonce/vente/{id}`
    chemins = [urlsplit(m).path.split("/") for m in modeles]
    if any(c[-1] != "{id}" for c in chemins):
        return None, f"les adresses de fiche de la page de liste diffèrent et l'identifiant n'est pas leur fin{avant}"
    commun: list[str] = []
    for segments in zip(*(c[:-1] for c in chemins), strict=False):
        if len(set(segments)) != 1:
            break
        commun.append(segments[0])
    racine = urlsplit(next(iter(modeles)))
    court = f"{racine.scheme}://{racine.netloc}{'/'.join(commun)}/{{id}}"
    if len(commun) < 2:
        return None, f"les adresses de fiche diffèrent trop pour un modèle sûr ({court}){avant}"
    prouves = 0
    for identifiant in list(trouves)[:VERIFIES]:
        if not verifier(court.replace("{id}", identifiant), identifiant):
            return None, (
                f"le modèle raccourci {court} n'a pas été prouvé : la page de {identifiant} ne porte rien de l'annonce"
                f"{avant}"
            )
        prouves += 1
    return Modele(
        court, f"modèle d'adresse raccourci appris de la page de liste, prouvé sur {prouves} fiches : {court}"
    ), ""
