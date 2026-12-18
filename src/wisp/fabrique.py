"""La recette fabriquée (étape 3 de la conception, § 2, point 5) : du plan retenu par l'essai à une recette YAML.

`fabriquer(etape, champs, …)` prend la méthode retenue par `plan.essayer` (M1, M2 : API ; M4 : JSON embarqué ;
M5 : sitemap puis fiches ; M6 : HTML servi ; M7 : page rendue par Chrome ; M9 : liste puis fiches) et écrit une recette
**au format de `docs/recettes.md`**, relisible, validée par `recettes.lire_texte`. Les autres méthodes (M3, M8) ne sont
pas fabriquées : `Infabricable` le dit.

Règles :
- Rien n'est deviné. Un champ qu'on ne trouve pas sous son nom dans la source n'est pas écrit dans la recette ;
  l'avertissement le dit. Un corps POST n'est jamais inventé. La suite d'une API n'est écrite que si elle a un signe
  reconnu (`pagination.py`) ET si la page suivante, lue, apporte des éléments neufs.
- La recette est **relue sur l'échantillon** avant d'être rendue : les pages modèles sont lues par
  `recettes.extraire`, la complétude est jugée avec les seuils du plan. Une recette qui ne relit pas son
  échantillon n'est pas rendue.
- Les lectures de pages passent par `lire`, l'accès de l'appelant (rythme, périmètre, robots.txt déjà posés).
"""

from __future__ import annotations

import copy
import json
import re
from collections import Counter
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import parse_qsl, urldefrag, urljoin, urlsplit, urlunsplit

import yaml
from parsel import Selector

from .bouton import bouton_de_chargement
from .fiches_structurees import champs_de_recette as champs_de_la_structure
from .fiches_structurees import chercher as chercher_structure
from .fiches_structurees import noms_du_site
from .fiches_structurees import prefere as prefere_la_structure
from .hotes import hotes_du_site
from .json_embarque import evaluer, lire_bloc
from .liste_fiches import (
    adresses_de_fiches,
    blocs_et_lien,
    echantillon_varie,
    motif_de_fiches,
    motif_de_la_liste,
    repartir,
)
from .lots_htmx import AppelHtmx, EntetesProuves, appel_htmx, prouver_les_entetes
from .marchands import BLOCS_SCHEMA_ORG, SHOPIFY, champs_de, champs_schema, elements_de, liste_de_produits
from .pagination import Suivi, drapeau_de_suite, reconnaitre, variables_de_page
from .parcours import Reponse
from .plan import (
    Etape,
    Fiches,
    Methode,
    _json_de,
    _juger,
    _lignes_json,
    _liste_du_meme_type,
    _meilleure_liste,
    _meme_hote,
    _racine,
    apprendre_le_lien,
    cause_non_lu_json,
    champs_a_completer,
    charger_seuils,
    chemin_json,
    en_centimes,
    lignes_structurees,
    lire_les_fiches,
    listes_des_sections,
)
from .qualite import SpecChamp
from .recettes import CORPS_POST_MAX, Recette, RecetteInvalide, corps_avec_valeur, extraire, lire_texte
from .recettes import _est_local as est_local
from .recettes import chemin_et_parametres as _chemin_et_parametres
from .reperage import Repere, Signature, Vide, blocs_comme, blocs_pour_champs, classes_parlantes, corps_de, reperer
from .reperage import lire_bloc as lire_bloc_html
from .sans_recette import lien_page_suivante
from .sitemap import Lecture, lire_sitemap
from .transport import Choix

CONCURRENCE_AUTO = 6  # pages lues à la fois quand le profil a prouvé le transport nu et que rien n'est demandé
FABRIQUEES = (
    Methode.M1, Methode.M2, Methode.M3, Methode.M4, Methode.M5, Methode.M6, Methode.M7, Methode.M8, Methode.M9
)  # fmt: skip
PAGES_MODELES = 3  # les pages lues pour trouver les sélecteurs (comme l'échantillon de l'essai)
PARAMETRE_SUITE = "_suite"  # le paramètre d'adresse virtuel qui porte la page d'une API en POST (`post.variable`)
_RE_CLASSE = re.compile(r"[A-Za-z_][\w-]*")
# `data-testid` qui nomme chaque bloc d'un numéro : `product-item-id-11233772252` → préfixe `product-item-id-`
_RE_TESTID = re.compile(r"(?P<prefixe>[A-Za-z][\w-]*[_-])\d+")
_MOTIFS: dict[Methode, str] = {}


class Infabricable(Exception):
    """La recette ne peut pas être écrite (ou ne relit pas son échantillon) : la raison est dite, rien n'est inventé."""


@dataclass
class Fabrication:
    methode: Methode
    recette: Recette
    texte: str  # le YAML, relisible
    avertissements: list[str] = field(default_factory=list)
    pages_lues: int = 0
    completude: float = 0.0
    par_champ: dict[str, float] = field(default_factory=dict)
    reperes: dict[str, Repere | Vide] = field(default_factory=dict)  # champs HTML : confiance et raison de chacun
    modeles: list[tuple[str, str, str]] = field(
        default_factory=list
    )  # (type de page, adresse, corps) lus pour l'écrire
    transport: Choix | None = None  # le transport écrit dans la recette (nu ou empreinte) et pourquoi


# ── Outils communs ──────────────────────────────────────────────────────────────────────────────────


def motif_d_adresses(adresses: list[str]) -> str:
    """Le motif `url` d'un type de page : le chemin et les paramètres vus, chaque suite de chiffres devenue `\\d+`.
    Quand les adresses n'ont ni paramètre ni autre différence que des segments de même rang (le nom d'un produit dans
    son adresse : `/produit/sac-cabas`, `/produit/lampe`), ce segment devient « n'importe quel segment » : la liste des
    exemples vus ne dit rien des produits qu'on n'a pas encore lus."""
    cibles = [_chemin_et_parametres(adresse) for adresse in adresses]
    formes: list[str] = []
    for cible in cibles:
        forme = "".join(r"\d+" if morceau.isdigit() else re.escape(morceau) for morceau in re.split(r"(\d+)", cible))
        if forme not in formes:
            formes.append(forme)
    if len(formes) == 1:
        return f"^{formes[0]}$"
    if all("?" not in cible and cible.startswith("/") for cible in cibles):
        segments = [cible.split("/")[1:] for cible in cibles]
        if len({len(s) for s in segments}) == 1:
            morceaux: list[str] = []
            for rang in zip(*segments, strict=True):
                formes_du_rang = {
                    "".join(r"\d+" if m.isdigit() else re.escape(m) for m in re.split(r"(\d+)", segment))
                    for segment in rang
                }
                if len(formes_du_rang) == 1:
                    morceaux.append(next(iter(formes_du_rang)))
                else:
                    # Un segment vide (l'accueil `/` à côté de `/liste`) doit aussi passer.
                    morceaux.append("[^/?#]*" if "" in rang else "[^/?#]+")
            return "^/" + "/".join(morceaux) + "$"
    return f"^(?:{'|'.join(formes)})$"


def _format(champ: SpecChamp) -> dict[str, str]:
    return {"format": champ.type} if champ.type in ("entier", "nombre", "duree_ms") else {}


def _lire(lire: Callable[[str], Reponse], adresse: str, compte: list[int]) -> Reponse:
    compte[0] += 1
    return lire(adresse)


def _chemins_de_listes(
    valeur: Any, chemin: str = "", profondeur: int = 0
) -> Iterator[tuple[str, list[dict[str, Any]]]]:
    """Les listes d'objets d'un JSON avec leur chemin de recette (`results[*]`, `[*]`, `[*].itemListElement[*]`).
    Même parcours que `plan._meilleure_liste`, mais le chemin est gardé."""
    if profondeur > 6:
        return
    if isinstance(valeur, list):
        elements = f"{chemin}[*]"
        dicts = [e for e in valeur if isinstance(e, dict)]
        if dicts:
            yield elements, dicts
            for cle, liste in listes_des_sections(dicts):
                yield f"{elements}.{cle}[*]", liste  # une liste de sections (`buckets[*].events[*]`)
            noeuds = [e["node"] for e in dicts if isinstance(e.get("node"), dict)]
            if noeuds and len(noeuds) == len(valeur):
                yield f"{elements}.node", noeuds  # une connexion GraphQL (`edges[*].node`)
        for e in valeur[:3]:
            yield from _chemins_de_listes(e, elements, profondeur + 1)
    elif isinstance(valeur, dict):
        for cle, v in valeur.items():
            if isinstance(cle, str) and re.fullmatch(r"[^.\[\]\s]+", cle):
                yield from _chemins_de_listes(v, f"{chemin}.{cle}" if chemin else cle, profondeur + 1)


def _type_de(objet: dict[str, Any]) -> str | None:
    """Le `@type` schema.org d'un objet, sans le début d'adresse (`MusicEvent`), `None` s'il n'y en a pas."""
    genre = objet.get("@type")
    genre = genre[0] if isinstance(genre, list) and genre else genre
    return genre.rsplit("/", 1)[-1] if isinstance(genre, str) and genre.strip() else None


def _chemin_de_la_liste(valeur: Any, champs: list[SpecChamp], voulu: str | None) -> tuple[str, list[dict[str, Any]]]:
    """Le chemin des éléments : celui que le profil a relevé s'il donne des éléments, sinon la liste qui porte le
    plus de champs demandés (le critère de l'essai). Une liste filtrée par son type (`[MusicEvent, WebSite,
    Organization]` → `[MusicEvent]`) donne le chemin de ce seul type (`[@type=MusicEvent]`), pas les objets qui
    accompagnent la fiche."""
    if voulu:
        try:
            trouves = evaluer(valeur, voulu)
        except ValueError:
            trouves = []
        dicts = [e for e in trouves if isinstance(e, dict)]
        if dicts:
            return voulu, dicts
    meilleure = _meilleure_liste(valeur, champs)
    cible = [e for e in meilleure if isinstance(e, dict)]
    for chemin, liste in _chemins_de_listes(valeur):
        if liste == cible:
            return chemin, liste
        if cible and _liste_du_meme_type(liste) == cible and chemin.endswith("[*]"):
            genre = _type_de(cible[0])
            if genre:
                return f"{chemin[:-3]}[@type={genre}]", cible
    raise Infabricable("aucune liste d'objets dans la réponse JSON : rien à lire")


def _champs_json(
    elements: list[dict[str, Any]], champs: list[SpecChamp], avertissements: list[str], base: str = ""
) -> dict[str, Any]:
    ecrits: dict[str, Any] = {}
    for champ in champs:
        trouve = next((c for e in elements[:3] if (c := chemin_json(champ, e, base)) is not None), None)
        if trouve is None or not re.fullmatch(r"[^\s]+", trouve[0]):
            # La cause est dite : clés du concept à égalité, indice faible seulement, aucune clé du concept…
            cause = cause_non_lu_json(champ, [e for e in elements[:3] if isinstance(e, dict)])
            avertissements.append(f"champ « {champ.nom} » : non lu, {cause}")
            continue
        chemin, tous = trouve
        detail: dict[str, Any] = {"json": chemin, **_format(champ)}
        if tous:
            detail["tous"] = True
        if champ.type == "lien":
            detail["lien"] = True
        if champ.type == "nombre" and en_centimes(chemin):  # le prix exact : `price_cents`, divisé par 100
            detail["diviseur"] = 100
        ecrits[champ.nom] = detail
    return ecrits


def _champs_html(
    reperes: dict[str, Repere | Vide], champs: list[SpecChamp], avertissements: list[str]
) -> dict[str, Any]:
    """Les champs de la recette : ceux que le repérage a trouvés (`reperage.reperer`). Un champ qu'il laisse vide
    n'est pas écrit : l'avertissement dit pourquoi (rien n'est deviné)."""
    ecrits: dict[str, Any] = {}
    for champ in champs:
        repere = reperes[champ.nom]
        if isinstance(repere, Vide):
            avertissements.append(f"champ « {champ.nom} » : non lu, {repere.raison}")
        else:
            ecrits[champ.nom] = repere.detail()
    return ecrits


def _prefixe_de_testid(blocs: list[Any]) -> str | None:
    """Le préfixe de `data-testid` qui nomme chaque bloc d'un numéro (`product-item-id-11233772252` →
    `product-item-id-`), le plus courant du groupe ; `None` sans `data-testid` numéroté. Il distingue les blocs
    d'une section de ceux d'une autre qui portent la même classe : le carrousel « closet » de Vinted
    (`item-8752298393`) porte la même classe que les cartes du catalogue (`NoC3Da_new-item-box__container`,
    mesuré le 16/12/2026 : 60 cartes de plus, 141–142 annonces au lieu de 96)."""
    prefixes = Counter(
        trouve.group("prefixe")
        for bloc in blocs
        if (trouve := _RE_TESTID.fullmatch((bloc.get("data-testid") or "").strip()))
    )
    return prefixes.most_common(1)[0][0] if prefixes else None


def _selecteur_du_bloc(blocs: list[Any]) -> str:
    """Le sélecteur du premier bloc : sa balise et les classes que tous les blocs ont en commun (`similaires`
    retrouve les sœurs de même forme, même sans classe) ; quand `data-testid` nomme les blocs d'un numéro, son
    préfixe s'ajoute (`[data-testid^="product-item-id-"]`), et `_blocs_du_selecteur` écarte les blocs d'une autre
    section qui portent la même classe. Les jetons de classe hachés (`bway-epUWUS` de Viagogo, 18/12/2026) tombent
    quand la partie parlante (`performerEventGridListItem__listItem`) désigne exactement les mêmes blocs dans la page
    (`_memes_blocs`) ; sinon ils restent : sur la page d'accueil, `div.group` désignerait 50 blocs (40 cartes + 10
    cartes « Suivi ») au lieu de 40, et toutes ses classes sont hachées."""
    premier = blocs[0]
    classes = set((premier.get("class") or "").split())
    for bloc in blocs[1:]:
        classes &= set((bloc.get("class") or "").split())
    ok = sorted(c for c in classes if _RE_CLASSE.fullmatch(c))
    attribut = f'[data-testid^="{prefixe}"]' if (prefixe := _prefixe_de_testid(blocs)) else ""
    parlantes = sorted(classes_parlantes(ok))
    if parlantes != ok:
        reduit = premier.tag + "".join(f".{c}" for c in parlantes) + attribut
        if _memes_blocs(blocs, reduit):
            return reduit
    return premier.tag + "".join(f".{c}" for c in ok) + attribut


def _memes_blocs(blocs: list[Any], selecteur: str) -> bool:
    """Le sélecteur désigne-t-il exactement `blocs` dans la page (mêmes éléments, ni plus ni moins) ? Un arbre
    sans racine ou un sélecteur refusé : non (les jetons hachés restent)."""
    try:
        racine = blocs[0].getroottree().getroot()
        trouves = Selector(root=racine).css(selecteur)
    except Exception:  # noqa: BLE001 — sélecteur refusé ou arbre sans racine : pas de retrait
        return False
    return len(trouves) == len(blocs) and {id(t.root) for t in trouves} == {id(b) for b in blocs}


def _blocs_du_selecteur(blocs: list[Any], selecteur: str) -> list[Any]:
    """Les blocs de `blocs` que le sélecteur désigne eux-mêmes : un attribut qu'il porte (`[data-testid^=…]`)
    écarte les blocs d'une autre section de la page ; sans attribut, tous restent."""
    return [bloc for bloc in blocs if any(s.root is bloc for s in Selector(root=bloc).css(selecteur))]


def _rempli(valeur: Any) -> bool:
    return valeur is not None and valeur != "" and valeur != []


def _cle_de(champs: list[SpecChamp], ecrits: dict[str, Any], lignes: list[dict[str, Any]] | None = None) -> list[str]:
    """La clé de l'enregistrement : le lien s'il est lu, sinon les champs obligatoires lus (l'empreinte des champs).
    Une ligne dont un champ de la clé est vide est ignorée à la récolte : quand on a lu des lignes (`lignes`, celles
    des pages modèles), la clé ne garde que les champs remplis dans **toutes** (un pays dont la surface est illisible
    reste un pays) ; si aucun ne l'est, le champ le plus souvent rempli."""
    if "lien" in ecrits and any(c.nom == "lien" and c.type == "lien" for c in champs):
        # Un lien à trous ne sert pas de clé (70 % de liens : 30 % des lignes jetées) ; un lien construit d'un
        # identifiant (`gabarit`) est rempli partout par construction.
        construit = isinstance(ecrits["lien"], dict) and "gabarit" in ecrits["lien"]
        if construit or not lignes or all(_rempli(ligne.get("lien")) for ligne in lignes):
            return ["lien"]

    def unique(nom: str) -> bool:  # une liste (`tous`) ne peut pas servir de clé
        detail = ecrits[nom]
        return not (isinstance(detail, dict) and detail.get("tous"))

    obligatoires = [c.nom for c in champs if c.obligatoire and c.nom in ecrits and unique(c.nom)]
    candidats = obligatoires or [n for n in ecrits if unique(n)]
    if lignes and candidats:
        partout = [n for n in candidats if all(_rempli(ligne.get(n)) for ligne in lignes)]
        if partout:
            return partout
        autres = [n for n in ecrits if unique(n) and all(_rempli(ligne.get(n)) for ligne in lignes)]
        return autres[:1] or [max(candidats, key=lambda n: sum(_rempli(ligne.get(n)) for ligne in lignes))]
    return candidats or list(ecrits)


def _lignes_des_pages(
    reperes: dict[str, Repere | Vide], pages: list[tuple[Any, str]], *, fiche: bool, signature: Signature | None = None
) -> list[dict[str, Any]]:
    """Les lignes que la recette lirait dans les pages modèles `(racine, adresse)` : un bloc répété ou une page."""
    lignes: list[dict[str, Any]] = []
    for racine, base in pages:
        blocs = [corps_de(racine)] if fiche else blocs_comme(racine, signature)
        lignes += [{nom: lire_bloc_html(b, repere, base) for nom, repere in reperes.items()} for b in blocs]
    return lignes


# ── Les méthodes ────────────────────────────────────────────────────────────────────────────────────


@dataclass
class _Plan:
    """Ce que chaque méthode prépare : le nom du type de page, ses pages modèles, et les morceaux de recette."""

    depart: dict[str, Any]
    hotes: list[str]
    type_page: str
    adresses_modeles: list[str]
    pages: dict[str, dict[str, Any]]
    moteur: str
    modeles: list[tuple[str, str]]  # (adresse, corps) lus pour relire la recette
    avertissements: list[str] = field(default_factory=list)
    reperes: dict[str, Repere | Vide] = field(default_factory=dict)  # les champs HTML trouvés, avec leur confiance
    # Liste puis fiches : les pages modèles de chaque type (type de page → [(adresse, corps)]) ; la recette est relue
    # sur les deux, les lignes rassemblées par la clé.
    niveaux: dict[str, list[tuple[str, str]]] | None = None
    # Départs en plus du premier (les lots d'une page htmx : l'adresse du lot 2, de type `lot`).
    departs_en_plus: list[dict[str, Any]] = field(default_factory=list)


def _cles_de_lignes(elements: list[dict[str, Any]]) -> set[str]:
    return {json.dumps(e, sort_keys=True, ensure_ascii=False, default=str) for e in elements}


def _suivre_la_suite(
    suivi: Suivi,
    recette_essai: Callable[[list[dict[str, Any]]], Recette],
    premiere: tuple[str, str],
    lire: Callable[[str], Reponse],
    n: list[int],
    chemin: str,
    avertissements: list[str],
) -> list[tuple[str, str]] | None:
    """Les pages d'API que la règle fait lire (jusqu'à `PAGES_MODELES`), la première comprise ; `None` quand la règle ne
    tient pas : la page suivante ne se lit pas, n'est pas du JSON, ou répète la page d'avant. Chaque page est lue par
    `lire` (rythme, périmètre et robots.txt de l'appelant)."""
    recette = recette_essai([{**suivi.regle, "vers": "api"}])
    pages = [premiere]
    vus: set[str] = set()
    while len(pages) < PAGES_MODELES:
        adresse, corps = pages[-1]
        resultat = extraire(recette, corps, adresse, "api")
        if not resultat.liens:
            break
        suivante = resultat.liens[0].adresse
        if suivante in {a for a, _ in pages}:
            return None
        try:
            reponse = _lire(lire, suivante, n)
        except Exception as erreur:  # noqa: BLE001 — refus de périmètre ou de robots.txt, réseau : la règle n'est pas prouvée
            avertissements.append(f"la suite de l'API n'est pas écrite : la page suivante ne se lit pas ({erreur})")
            return None
        valeur = _json_de(reponse)
        if valeur is None:
            return None
        try:
            trouves = [e for e in evaluer(valeur, chemin) if isinstance(e, dict)]
        except ValueError:
            return None
        avant = _cles_de_lignes([e for e in evaluer(json.loads(corps), chemin) if isinstance(e, dict)])
        if not trouves or _cles_de_lignes(trouves) <= avant:
            return None  # vide, ou rien de neuf : le paramètre n'est pas la pagination
        vus |= avant
        pages.append((reponse.adresse_finale or suivante, reponse.html))
    return pages


def _entetes_de_l_api(
    etape: Etape,
    page_depart: str,
    lire: Callable[[str], Reponse],
    lire_entetes: Callable[[str, dict[str, str]], Reponse],
    n: list[int],
    avertissements: list[str],
) -> EntetesProuves | None:
    """L'API est refusée telle quelle, mais la page l'appelle avec des en-têtes de son script (`fetch`, XHR) : essai
    avec tous (et le `referer` de la page), puis retrait de ceux dont l'API se passe, puis origine de chaque valeur dans
    la page de départ. `None` (avec la raison aux avertissements) si l'API n'est pas servie même ainsi, ou si une valeur
    nécessaire ne se retrouve pas dans la page."""
    assert etape.adresse is not None and etape.entetes
    appel = AppelHtmx(etape.adresse, "", etape.entetes.en_dict())

    def bon(reponse: Reponse) -> bool:
        return _json_de(reponse) is not None

    def lire_avec(adresse: str, entetes: dict[str, str]) -> Reponse:
        n[0] += 1
        return lire_entetes(adresse, entetes)

    page = _lire(lire, page_depart, n)
    if page.statut is None or not 200 <= page.statut < 300:
        avertissements.append(
            f"la page de départ {page_depart} répond {page.statut} : les en-têtes de l'API ne s'y relèvent pas"
        )
        return None
    return prouver_les_entetes(appel, page_depart, page.html, lire_avec, bon, sans_deja_refuse=True, dit=avertissements)


def _lien_depuis_l_identifiant(
    elements: list[dict[str, Any]],
    ecrits: dict[str, Any],
    etape: Etape,
    page_depart: str | None,
    lire: Callable[[str], Reponse],
    n: list[int],
    avertissements: list[str],
    rendu: Callable[[str], Reponse] | None = None,
) -> None:
    """L'API ne donne aucun lien de fiche du site : le modèle d'adresse de la page de liste, appris sur l'échantillon et
    vérifié (`plan.apprendre_le_lien`), écrit en `gabarit` sur la clé d'identifiant. Sans modèle sûr, le lien reste
    vide : l'avertissement dit pourquoi, jamais un faux lien."""
    base = etape.adresse or ""
    try:
        appris = apprendre_le_lien(
            elements,
            page_depart or etape.depart,
            base,
            lambda adresse: _lire(lire, adresse, n),
            None if rendu is None else lambda adresse: _lire(rendu, adresse, n),
        )
    except Exception as erreur:  # noqa: BLE001 — refus de périmètre ou de robots.txt, réseau : le lien n'est pas prouvé
        avertissements.append(
            f"champ « lien » : aucun lien de fiche dans l'API et la page de liste ne se lit pas ({erreur})"
        )
        return
    if appris.modele is None or appris.cle is None:
        avertissements.append(f"champ « lien » : l'API ne donne aucun lien de fiche du site et {appris.raison}")
        return
    morceaux = urlsplit(appris.modele.gabarit)
    local = (morceaux.hostname or "") == (urlsplit(base).hostname or "")
    gabarit = appris.modele.gabarit.replace("{id}", f"{{{appris.cle}}}")
    if local:  # relatif : suit l'hôte de la recette
        gabarit = urlunsplit(("", "", morceaux.path, morceaux.query, "")).replace("{id}", f"{{{appris.cle}}}")
    ecrits["lien"] = {"gabarit": gabarit, "lien": True}
    if appris.modele.tables:
        ecrits["lien"]["tables"] = appris.modele.tables
    if appris.modele.surveille:
        ecrits["lien"]["surveille"] = appris.modele.surveille
    avertissements.append(f"champ « lien » : {appris.modele.raison}")


def _api(
    etape: Etape,
    champs: list[SpecChamp],
    collection: str,
    lire: Callable[[str], Reponse],
    n: list[int],
    *,
    lire_entetes: Callable[[str, dict[str, str]], Reponse] | None = None,
    page_depart: str | None = None,
    rendu: Callable[[str], Reponse] | None = None,
) -> _Plan:
    assert etape.adresse is not None
    reponse = _lire(lire, etape.adresse, n)
    valeur = _json_de(reponse)
    avertissements: list[str] = []
    entetes_ecrits: dict[str, Any] = {}
    if valeur is None and etape.entetes and lire_entetes is not None and page_depart is not None:
        preuves = _entetes_de_l_api(etape, page_depart, lire, lire_entetes, n, avertissements)
        if preuves is not None and preuves.sources:
            valeurs = dict(preuves.valeurs)
            lire = lambda adresse: lire_entetes(adresse, valeurs)  # noqa: E731 — la suite de l'API se lit avec eux
            reponse = _lire(lire, etape.adresse, n)
            valeur = _json_de(reponse)
            entetes_ecrits = {
                nom: source
                if isinstance(source, str)
                else source.model_copy(update={"adresse": page_depart}).model_dump(exclude_none=True)
                for nom, source in preuves.sources.items()
            }
    if valeur is None:
        raise Infabricable(
            f"l'API {etape.adresse} ne répond plus en JSON"
            + (f" ({' ; '.join(avertissements)})" if avertissements else "")
        )
    chemin, elements = _chemin_de_la_liste(valeur, champs, etape.liste)
    ecrits = _champs_json(elements, champs, avertissements, etape.adresse or "")
    hote_api = urlsplit(etape.adresse).hostname or ""
    if any(c.nom == "lien" and c.type == "lien" for c in champs) and "lien" not in ecrits:
        _lien_depuis_l_identifiant(elements, ecrits, etape, page_depart, lire, n, avertissements, rendu)

    page_base: dict[str, Any] = {
        "url": "^/",
        "reponse": "json",
        "enregistrements": [
            {
                "collection": collection,
                "cle": _cle_de(champs, ecrits, _lignes_json(elements, champs, etape.adresse, 500)),
                "json": {"bloc": "reponse", "elements": chemin},
                "champs": ecrits,
            }
        ],
    }

    def recette_essai(suivre: list[dict[str, Any]]) -> Recette:
        page = {**page_base, "suivre": suivre}
        return lire_texte(
            yaml.safe_dump(
                {
                    "recette": 1, "nom": "essai", "autorisation": "essai de la suite, aucune récolte",
                    "hotes": [hote_api] if hote_api else ["*"],
                    "depart": [{"url": etape.adresse, "type": "api"}], "pages": {"api": page},
                },
                allow_unicode=True,
            ),
            "essai de la suite",
        )  # fmt: skip

    pages = [(reponse.adresse_finale or etape.adresse, reponse.html)]
    suite: list[dict[str, Any]] = []
    suivi = reconnaitre(pages[0][0], valeur, len(elements))
    if suivi is None:
        avertissements.append(
            "aucun signe de suite reconnu dans l'API (page, décalage, curseur, adresse suivante) : une seule page "
            "est lue ; si l'API est paginée, la suite s'écrit à la main dans la recette (docs/recettes.md)"
        )
    else:
        trouvees = _suivre_la_suite(suivi, recette_essai, pages[0], lire, n, chemin, avertissements)
        if trouvees is None:
            avertissements.append(
                f"la suite reconnue ({suivi.raison}) n'a pas pu être vérifiée sur la page suivante : elle n'est pas "
                "écrite, une seule page est lue"
            )
        else:
            pages, suite = trouvees, [{**suivi.regle, "vers": "api"}]
            if len(pages) > 1:
                avertissements.append(f"suite de l'API écrite : {suivi.raison}")
    lots = [[e for e in evaluer(json.loads(corps), chemin) if isinstance(e, dict)] for _, corps in pages]
    adresses = [a for a, _ in pages]
    # Un curseur ou une adresse venue du corps change à chaque page : le motif ne garde que le chemin.
    # Un paramètre JSON (`suite.dans`) change de texte à chaque page : de même, seul le chemin est gardé.
    generique = (
        suivi is not None and bool(suite) and ("json" in suite[0] or {"jeton", "dans"} & set(suite[0].get("suite", {})))
    )
    if generique or len(pages) == 1:
        motif = (
            f"^{re.escape(urlsplit(etape.adresse).path)}(?:\\?.*)?$" if generique else motif_d_adresses(adresses[:1])
        )
    else:
        motif = motif_d_adresses(adresses)
    page: dict[str, Any] = {
        "url": motif,
        "reponse": "json",
        "enregistrements": [
            {
                "collection": collection,
                "cle": _cle_de(
                    champs, ecrits, _lignes_json([e for lot in lots for e in lot], champs, etape.adresse, 500)
                ),
                "json": {"bloc": "reponse", "elements": chemin},
                "champs": ecrits,
            }
        ],
    }
    if suite:
        page["suivre"] = suite
    if entetes_ecrits:
        page["entetes"] = entetes_ecrits
    return _Plan(
        {"url": etape.adresse, "type": "api"},
        [hote_api],
        "api",
        adresses,
        {"api": page},
        "http",
        pages,
        avertissements,
    )


def _page_suivante_de(adresse: str, parametre: str = "page") -> str:
    """L'adresse de la page suivante d'une API paginée par numéro : le même paramètre, un de plus (comme la règle
    `suite`)."""
    morceaux = urlsplit(adresse)
    parametres = parse_qsl(morceaux.query, keep_blank_values=True)
    nouveaux = [(k, str(int(v) + 1) if k == parametre and v.isdigit() else v) for k, v in parametres]
    return morceaux._replace(query="&".join(f"{k}={v}" for k, v in nouveaux), fragment="").geturl()


def _plateforme(
    etape: Etape, champs: list[SpecChamp], collection: str, lire: Callable[[str], Reponse], n: list[int]
) -> _Plan:
    """M1 sur une plateforme marchande reconnue (Shopify, WooCommerce) : les champs sont ceux que sa documentation donne
    (`marchands.champs_de`), la suite est le numéro de page de son API, vérifiée en lisant la page suivante. Un produit
    ou une variante par ligne, avec son prix propre."""
    pf = etape.plateforme
    assert pf is not None and etape.adresse is not None
    reponse = _lire(lire, etape.adresse, n)
    valeur = _json_de(reponse)
    if valeur is None:
        raise Infabricable(f"l'API {etape.adresse} de {pf.titre()} ne répond plus en JSON")
    avertissements: list[str] = [f"{pf.preuve}"]
    ecrits = champs_de(pf, champs, avertissements)
    if pf.nom == SHOPIFY and not pf.devise and any(c.nom == "devise" for c in champs):
        avertissements.append("la devise ne se lit ni dans Shopify.currency ni dans une balise Open Graph de la page")
    if not ecrits:
        raise Infabricable(f"{pf.titre()} ne publie aucun des champs demandés")
    elements = elements_de(valeur, pf)
    if not elements:
        raise Infabricable(f"l'API {etape.adresse} de {pf.titre()} ne rend aucun produit")
    hote_api = urlsplit(etape.adresse).hostname or ""
    chemin_page = f"^{re.escape(urlsplit(etape.adresse).path)}(?:\\?.*)?$"
    source: dict[str, Any] = {"bloc": "reponse", "elements": pf.liste, **({"dans": pf.dans} if pf.dans else {})}
    page: dict[str, Any] = {
        "url": chemin_page,
        "reponse": "json",
        "enregistrements": [
            {"collection": collection, "cle": _cle_de(champs, ecrits, None), "json": source, "champs": ecrits}
        ],
    }
    # La suite : le numéro de page, jusqu'au premier lot vide. Écrite seulement si la page suivante, lue, apporte
    # du neuf.
    pages = [(reponse.adresse_finale or etape.adresse, reponse.html)]
    vus = _cles_de_lignes(elements)
    suite = {"suite": {"parametre": "page"}, "vers": "api"}
    while len(pages) < PAGES_MODELES:
        suivante = _page_suivante_de(pages[-1][0])
        try:
            lue = _lire(lire, suivante, n)
        except Exception as erreur:  # noqa: BLE001 — refus de périmètre ou de robots.txt, réseau : la suite n'est pas prouvée
            avertissements.append(f"la suite de l'API n'est pas écrite : la page suivante ne se lit pas ({erreur})")
            break
        autre = _json_de(lue)
        neufs = elements_de(autre, pf) if autre is not None else []
        if not neufs or _cles_de_lignes(neufs) <= vus:
            break  # la dernière page est derrière nous : tout tient dans les pages lues
        vus |= _cles_de_lignes(neufs)
        pages.append((lue.adresse_finale or suivante, lue.html))
    if len(pages) > 1:
        page["suivre"] = [suite]
        avertissements.append("suite de l'API écrite : numéro de page « page » de 1 en 1, jusqu'au premier lot vide")
    else:
        avertissements.append("une seule page de produits : aucune suite écrite")
    return _Plan(
        {"url": etape.adresse, "type": "api"}, [hote_api], "api", [a for a, _ in pages], {"api": page}, "http", pages,
        avertissements,
    )  # fmt: skip


def _poster(post: Callable[[str, str], Reponse], adresse: str, corps: str, compte: list[int]) -> Reponse:
    compte[0] += 1
    return post(adresse, corps)


def _entetes_de_l_api_post(
    etape: Etape,
    page_depart: str,
    corps: str,
    lire: Callable[[str], Reponse],
    post_entetes: Callable[[str, str, dict[str, str]], Reponse],
    n: list[int],
    avertissements: list[str],
) -> EntetesProuves | None:
    """L'API en POST est refusée sans en-tête, mais la page l'appelle avec les en-têtes de son script : essai
    `post_entetes(adresse, corps, en-têtes)` avec tous (et le `referer` de la page), puis retrait de ceux dont
    l'API se passe, puis origine de chaque valeur dans la page de départ. `None` (avec la raison aux
    avertissements) si l'API ne rend pas du JSON même ainsi, ou si une valeur nécessaire ne se retrouve pas dans
    la page."""
    assert etape.adresse is not None and etape.entetes
    appel = AppelHtmx(etape.adresse, "", etape.entetes.en_dict())

    def bon(reponse: Reponse) -> bool:
        return _json_de(reponse) is not None

    def lire_avec(adresse: str, entetes: dict[str, str]) -> Reponse:
        n[0] += 1
        return post_entetes(adresse, corps, entetes)

    page = _lire(lire, page_depart, n)
    if page.statut is None or not 200 <= page.statut < 300:
        avertissements.append(
            f"la page de départ {page_depart} répond {page.statut} : les en-têtes du POST ne s'y relèvent pas"
        )
        return None
    return prouver_les_entetes(appel, page_depart, page.html, lire_avec, bon, sans_deja_refuse=True, dit=avertissements)


def _api_post(
    etape: Etape,
    champs: list[SpecChamp],
    collection: str,
    post: Callable[[str, str], Reponse] | None,
    n: list[int],
    *,
    post_entetes: Callable[[str, str, dict[str, str]], Reponse] | None = None,
    lire: Callable[[str], Reponse] | None = None,
    page_depart: str | None = None,
) -> _Plan:
    """M3 : l'API en POST dont le corps a été relevé, ou un POST **sans corps** (`etape.corps` vide / absent : aucun
    corps n'est envoyé, mesuré sur Viagogo le 18/12 ; l'objet vide `{}` envoyé en JSON rend la page HTML). Le corps
    relevé est écrit tel qu'il l'est ; si une de ses valeurs porte la page (curseur GraphQL `after`, `page`,
    `offset`), que la réponse donne la suite et que la page suivante, demandée ainsi, apporte des éléments neufs,
    la suite est écrite (`post.variable` et `suivre: suite`). Un POST sans corps n'a ni variable ni suite.

    Les en-têtes que le script de la page ajoute à son POST (`etape.entetes`) : le POST seul ne rend pas le JSON,
    mais la page l'appelle avec eux — ils sont essayés (`post_entetes`), ceux dont l'API se passe retirés un à un,
    l'origine de chaque valeur retrouvée dans la page de départ, et la recette les écrit (`entetes`) : une valeur
    fixe (`accept-language`…) telle quelle, un jeton par sa source (`script`, `cle`, `adresse`), jamais sa valeur."""
    assert etape.adresse is not None
    if post is None:
        raise Infabricable(
            "l'API est en POST : la fabrique ne peut pas la rappeler pour la vérifier (accès POST absent)"
        )
    texte = etape.corps or ""
    post_vide = not texte.strip()
    corps: dict[str, Any] = {}
    if not post_vide:
        try:
            lu = json.loads(texte)
        except ValueError:
            lu = None
        if not isinstance(lu, dict):
            raise Infabricable("le corps relevé de l'API en POST n'est pas un objet JSON : il n'est pas rejoué")
        corps = lu
        if len(json.dumps(corps, ensure_ascii=False)) > CORPS_POST_MAX:
            raise Infabricable(f"le corps relevé de l'API en POST dépasse {CORPS_POST_MAX} caractères")
    reponse = _poster(post, etape.adresse, texte, n)
    valeur = _json_de(reponse)
    avertissements: list[str] = []
    entetes_ecrits: dict[str, Any] = {}
    if valeur is None and etape.entetes and post_entetes is not None and lire is not None and page_depart is not None:
        preuves = _entetes_de_l_api_post(etape, page_depart, texte, lire, post_entetes, n, avertissements)
        if preuves is not None and preuves.sources:
            valeurs = dict(preuves.valeurs)
            avec_entetes = lambda a, corps_texte: post_entetes(a, corps_texte, valeurs)  # noqa: E731
            post = avec_entetes  # la suite de la fabrique et la vérification envoient les en-têtes prouvés
            reponse = _poster(avec_entetes, etape.adresse, texte, n)
            valeur = _json_de(reponse)
            entetes_ecrits = {
                nom: source
                if isinstance(source, str)
                else source.model_copy(update={"adresse": page_depart}).model_dump(exclude_none=True)
                for nom, source in preuves.sources.items()
            }
    if valeur is None:
        raise Infabricable(
            f"l'API {etape.adresse} ne répond plus en JSON"
            + (f" ({' ; '.join(avertissements)})" if avertissements else "")
        )
    chemin, elements = _chemin_de_la_liste(valeur, champs, etape.liste)
    ecrits = _champs_json(elements, champs, avertissements, etape.adresse or "")
    hote_api = urlsplit(etape.adresse).hostname or ""
    enregistrement = {
        "collection": collection,
        "cle": _cle_de(champs, ecrits, _lignes_json(elements, champs, etape.adresse, 500)),
        "json": {"bloc": "reponse", "elements": chemin},
        "champs": ecrits,
    }

    def recette_essai(post_ecrit: dict[str, Any], suivre: list[dict[str, Any]]) -> Recette:
        page = {
            "url": "^/",
            "reponse": "json",
            "post": post_ecrit,
            "enregistrements": [enregistrement],
            "suivre": suivre,
        }
        return lire_texte(
            yaml.safe_dump(
                {
                    "recette": 1, "nom": "essai", "autorisation": "essai de la suite, aucune récolte",
                    "hotes": [hote_api] if hote_api else ["*"],
                    "depart": [{"url": etape.adresse, "type": "api"}], "pages": {"api": page},
                },
                allow_unicode=True,
            ),
            "essai de la suite",
        )  # fmt: skip

    def verifier(variable: dict[str, str], regle: dict[str, Any]) -> list[tuple[str, str]] | None:
        """Les pages lues avec cette règle (la première comprise), ou None : la suivante ne vient pas ou répète."""
        assert etape.adresse is not None  # une étape de la fabrication a toujours son adresse
        recette = recette_essai({"corps": corps, "variable": variable}, [regle])
        pages = [(etape.adresse, reponse.html)]
        lignes_vues = _cles_de_lignes(elements)
        while len(pages) < PAGES_MODELES:
            adresse, lu = pages[-1]
            resultat = extraire(recette, lu, adresse, "api")
            if not resultat.liens:
                break
            suivante = resultat.liens[0].adresse
            valeur_page = next((v for k, v in parse_qsl(urlsplit(suivante).query) if k == PARAMETRE_SUITE), None)
            if valeur_page is None:
                return None
            nouveau = corps_avec_valeur(corps, _variable_de(variable), valeur_page)
            try:
                suite = _poster(post, etape.adresse, json.dumps(nouveau, ensure_ascii=False), n)
            except Exception as erreur:  # noqa: BLE001 — refus de périmètre ou de robots.txt, réseau : non prouvée
                avertissements.append(f"la suite de l'API n'est pas écrite : la page suivante ne se lit pas ({erreur})")
                return None
            suite_json = _json_de(suite)
            if suite_json is None:
                return None
            try:
                trouves = [e for e in evaluer(suite_json, chemin) if isinstance(e, dict)]
            except ValueError:
                return None
            if not trouves or _cles_de_lignes(trouves) <= lignes_vues:
                return None  # vide, ou rien de neuf : la valeur changée n'est pas la pagination
            lignes_vues |= _cles_de_lignes(trouves)
            pages.append((suivante, suite.html))
        return pages

    pages = [(etape.adresse, reponse.html)]
    post_ecrit: dict[str, Any] = {} if post_vide else {"corps": corps}
    suivre: list[dict[str, Any]] = []
    reconnue = False
    for chemin_variable, _genre, _valeur in variables_de_page(corps):
        cle = chemin_variable.rsplit(".", 1)[-1]
        # l'adresse virtuelle porte la valeur du corps sous son nom : `reconnaitre` la lit comme une adresse
        suivi = reconnaitre(f"{etape.adresse}?{cle}={_valeur}", valeur, len(elements))
        if suivi is None or "suite" not in suivi.regle:
            continue
        reconnue = True
        regle_suite = {**suivi.regle["suite"], "parametre": PARAMETRE_SUITE}
        if "jeton" in regle_suite and "tant_que" not in regle_suite:
            drapeau = drapeau_de_suite(valeur)
            if drapeau is not None:
                regle_suite["tant_que"] = drapeau
        variable = {"chemin": chemin_variable, "parametre": PARAMETRE_SUITE}
        regle = {"suite": regle_suite, "vers": "api"}
        trouvees = verifier(variable, regle)
        if trouvees is not None:
            pages, suivre = trouvees, [regle]
            post_ecrit = {"corps": corps, "variable": variable}
            if len(pages) > 1:
                avertissements.append(f"suite de l'API écrite (POST, « {chemin_variable} ») : {suivi.raison}")
            break
    if not suivre:
        avertissements.append(
            "aucune suite vérifiée pour l'API en POST (curseur, page ou décalage dans le corps) : une seule page est "
            "lue ; si l'API est paginée, la suite s'écrit à la main dans la recette (docs/recettes.md)"
            if not reconnue
            else "la suite reconnue de l'API en POST n'a pas pu être vérifiée sur la page suivante : elle n'est pas "
            "écrite, une seule page est lue"
        )
    lots = [[e for e in evaluer(json.loads(lu), chemin) if isinstance(e, dict)] for _, lu in pages]
    page_ecrite: dict[str, Any] = {
        "url": f"^{re.escape(urlsplit(etape.adresse).path)}(?:\\?.*)?$",
        "reponse": "json",
        "post": post_ecrit,
        "enregistrements": [
            {
                **enregistrement,
                "cle": _cle_de(
                    champs, ecrits, _lignes_json([e for lot in lots for e in lot], champs, etape.adresse, 500)
                ),
            }
        ],
    }
    if suivre:
        page_ecrite["suivre"] = suivre
    if entetes_ecrits:
        page_ecrite["entetes"] = entetes_ecrits
    return _Plan(
        {"url": etape.adresse, "type": "api"},
        [hote_api],
        "api",
        [a for a, _ in pages],
        {"api": page_ecrite},
        "http",
        pages,
        avertissements,
    )


def _variable_de(variable: dict[str, str]) -> Any:
    from .recettes import VariablePost

    return VariablePost(**variable)


def _suite_du_bloc(
    etape: Etape,
    valeur: Any,
    chemin: str,
    cle: list[str],
    ecrits: dict[str, Any],
    collection: str,
    nb_elements: int,
    lire: Callable[[str], Reponse],
    n: list[int],
    modeles: list[tuple[str, str]],
    avertissements: list[str],
    *,
    verifier: bool = True,
) -> dict[str, Any] | None:
    """La suite `page=N` d'une page dont le JSON embarqué dit où finit la liste (`max_pages`, `total`) : la règle que
    `pagination.reconnaitre` propose, prouvée en lisant la page suivante (son bloc porte d'autres éléments) avant d'être
    écrite. Rend la règle `suivre`, et ajoute les pages lues (jusqu'à `PAGES_MODELES`) à `modeles` ; `None` sans signe
    reconnu ou si la preuve manque (l'avertissement le dit : une seule page est lue). `verifier` faux (la liste est lue
    par Chrome derrière un défi) : la page suivante n'est pas ouverte, la règle est écrite d'après le signe reconnu dans
    la liste et l'avertissement dit « pagination non vérifiée »."""
    assert etape.adresse is not None and etape.bloc is not None
    suivi = reconnaitre(etape.adresse, valeur, nb_elements, bloc=etape.bloc)
    if suivi is None:
        return None
    regle = {**suivi.regle, "vers": "liste"}
    if not verifier:
        avertissements.append(
            f"pagination non vérifiée : la page 2 n'est pas ouverte derrière le défi ; la suite est écrite d'après la "
            f"liste ({suivi.raison})"
        )
        return regle
    hote = urlsplit(etape.adresse).hostname or ""
    page_essai = {
        "url": "^/",
        "enregistrements": [
            {
                "collection": collection,
                "cle": cle,
                "json": {"bloc": etape.bloc, "elements": chemin},
                "champs": ecrits,
            }
        ],
        "suivre": [regle],
    }
    recette = lire_texte(
        yaml.safe_dump(
            {
                "recette": 1, "nom": "essai", "autorisation": "essai de la suite, aucune récolte",
                "hotes": [hote] if hote else ["*"],
                "depart": [{"url": etape.adresse, "type": "liste"}], "pages": {"liste": page_essai},
            },
            allow_unicode=True,
        ),
        "essai de la suite",
    )  # fmt: skip
    pages = [modeles[0]]
    vus = _cles_de_lignes([e for e in evaluer(valeur, chemin) if isinstance(e, dict)])
    echec = f"la suite reconnue ({suivi.raison}) n'a pas pu être vérifiée sur la page suivante : elle n'est pas écrite"
    while len(pages) < PAGES_MODELES:
        adresse, html = pages[-1]
        liens = extraire(recette, html, adresse, "liste").liens
        if not liens:
            break
        suivante = liens[0].adresse
        if suivante in {a for a, _ in pages}:
            avertissements.append(echec)
            return None
        try:
            reponse = _lire(lire, suivante, n)
        except Exception as erreur:  # noqa: BLE001 — refus de périmètre ou de robots.txt, réseau : la règle n'est pas prouvée
            avertissements.append(f"{echec} ({erreur})")
            return None
        lu = lire_bloc(reponse.html, etape.bloc) if reponse.statut is not None and 200 <= reponse.statut < 300 else None
        try:
            trouves = [e for e in evaluer(lu.valeur, chemin) if isinstance(e, dict)] if lu is not None else []
        except ValueError:
            trouves = []
        if not trouves or _cles_de_lignes(trouves) <= vus:
            avertissements.append(echec)
            return None
        vus |= _cles_de_lignes(trouves)
        pages.append((reponse.adresse_finale or suivante, reponse.html))
    if len(pages) < 2:
        avertissements.append(echec)
        return None
    modeles.extend(pages[1:])
    avertissements.append(f"suite de la page écrite : {suivi.raison}")
    return regle


def _fiches_du_bloc(
    etape: Etape,
    base: str,
    elements: list[dict[str, Any]],
    champs: list[SpecChamp],
    lire: Callable[[str], Reponse],
    n: list[int],
    seuils: dict[str, Any],
    avertissements: list[str],
    *,
    arret_sur_defi: bool = False,
) -> tuple[Fiches, list[SpecChamp]] | None:
    """M4 dont la liste ne passe pas les seuils : les fiches (au plus `PAGES_MODELES`, celles que l'essai a lues) et
    l'objet de leur bloc qui porte les champs manquants (`plan.lire_les_fiches`, la même recherche que l'essai), avec
    ces champs ; None quand la liste suffit ou que la fiche n'apporte rien (la raison aux avertissements)."""
    assert etape.bloc is not None
    assert etape.adresse is not None  # une étape de la fabrication a toujours son adresse
    manquants = champs_a_completer(_lignes_json(elements, champs, etape.adresse, 500), champs, seuils)
    if not manquants:
        return None
    fiches = lire_les_fiches(
        lambda a: _lire(lire, a, n), etape.bloc, elements, base, manquants, PAGES_MODELES, arret_sur_defi=arret_sur_defi
    )
    if fiches.arret:
        raise Infabricable(fiches.arret)  # une fiche répond par un défi : aucune autre n'est ouverte, rien n'est écrit
    if fiches.objet is None:
        if fiches.html is not None and fiches.html.lus:
            return fiches, manquants  # les fiches se lisent en HTML (`_deux_niveaux_html`)
        suite = f" ; en HTML : {fiches.html.raison}" if fiches.html is not None and fiches.html.raison else ""
        avertissements.append(f"fiches : {fiches.raison}{suite}")
        return None
    return fiches, manquants


def _deux_niveaux(
    page: dict[str, Any],
    chemin: str,
    bloc: str,
    fiches: Fiches,
    manquants: list[SpecChamp],
    champs: list[SpecChamp],
    collection: str,
    avertissements: list[str],
) -> dict[str, Any]:
    """La liste lue dans le bloc, puis la fiche de chaque élément (`suivre: json` + `bloc`) : les champs trouvés dans la
    fiche n'y sont lus qu'à cet endroit (retirés de la liste), la clé des deux est le lien (`fusion` : la fiche complète
    la ligne de la liste, une valeur vide n'efface rien). Modifie `page` (la liste) et rend le type de page `fiche`."""
    objet = fiches.objet
    html = fiches.html if objet is None else None
    assert (objet is not None or html is not None) and fiches.lien is not None
    lus = list(objet.champs) if objet is not None else list(html.lus)  # type: ignore[union-attr]
    enregistrement = page["enregistrements"][0]
    de_la_liste = {nom: d for nom, d in enregistrement["champs"].items() if nom not in lus}
    de_la_liste.setdefault("lien", {"json": fiches.lien, "lien": True})
    page["enregistrements"] = [
        {
            "collection": collection,
            "cle": ["lien"],
            "fusion": True,
            "json": enregistrement["json"],
            "champs": de_la_liste,
        }
    ]
    page["suivre"] = [
        {"json": f"{chemin}.{fiches.lien}", "bloc": bloc, "vers": "fiche", "hors_motif": True},
        *page.get("suivre", []),
    ]
    if objet is None:
        return _fiche_en_html(page, html, manquants, champs, collection, avertissements)  # type: ignore[arg-type]
    specs = {c.nom: c for c in champs}
    de_la_fiche: dict[str, Any] = {"lien": {"json": objet.lien, "lien": True} if objet.lien else {"adresse_page": True}}
    for nom, (chemin_champ, tous) in objet.champs.items():
        detail: dict[str, Any] = {"json": chemin_champ, **_format(specs[nom])}
        if tous:
            detail["tous"] = True
        if specs[nom].type == "lien":
            detail["lien"] = True
        if specs[nom].type == "nombre" and en_centimes(chemin_champ):
            detail["diviseur"] = 100
        de_la_fiche[nom] = detail
    cle = f"« {objet.lien} » de la fiche" if objet.lien else "l'adresse de la fiche"
    # « non lu » (dit en lisant la liste seule, `_champs_json`) ne vaut plus pour un champ que la fiche donne
    avertissements[:] = [a for a in avertissements if not any(a.startswith(f"champ « {nom} »") for nom in objet.champs)]
    avertissements.append(
        f"champs lus dans la fiche de chaque élément : {', '.join(objet.champs)} (objet "
        f"« {objet.chemin or 'bloc entier'} » du bloc {bloc}, vu sur {len(fiches.lues)} fiches) ; la fiche complète la "
        f"ligne de la liste par le lien (lien de la liste = {cle}), une valeur vide n'efface rien"
    )
    for champ in manquants:
        if champ.nom not in objet.champs:
            avertissements.append(f"champ « {champ.nom} » : trop vide dans la liste et absent des fiches lues")
    adresses = [f.adresse for f in fiches.lues]
    motif = motif_de_fiches(adresses, par_forme=True)
    if motif != motif_de_fiches(adresses):
        avertissements.append(
            f"adresse des fiches : « {motif} », seul le premier segment gardé tel quel (une rubrique ou un nom que les "
            f"{len(adresses)} fiches lues ne montrent pas reste une fiche, au lieu d'arrêter la passe)"
        )
    return {
        "url": motif,
        "enregistrements": [
            {
                "collection": collection,
                "cle": ["lien"],
                "fusion": True,
                "json": {"bloc": bloc, **({"elements": objet.chemin} if objet.chemin else {})},
                "champs": de_la_fiche,
            }
        ],
    }


def _fiche_en_html(
    page: dict[str, Any],
    html: Any,
    manquants: list[SpecChamp],
    champs: list[SpecChamp],
    collection: str,
    avertissements: list[str],
) -> dict[str, Any]:
    """Le type de page `fiche` d'une liste JSON dont les fiches se lisent en HTML : un enregistrement pour les données
    structurées (`json`, les champs que la structure donne) et un pour le repérage HTML (les autres), tous deux
    `fusion` par le lien (l'adresse de la fiche, redite par la liste). Rend la page `fiche`."""
    adresses = [f.adresse for f in html.pages]
    motif = motif_de_fiches(adresses, par_forme=True)
    regles: list[dict[str, Any]] = []
    structure = html.structure
    specs = {c.nom: c for c in champs}
    de_la_structure = (
        {
            n: d
            for n, d in champs_de_la_structure(
                structure, [specs[n] for n in html.lus if html.lus[n] == "structure"]
            ).items()
        }
        if structure is not None
        else {}
    )
    if de_la_structure and structure is not None:  # les champs de la structure viennent d'elle
        regles.append(
            {
                "collection": collection,
                "cle": ["lien"],
                "fusion": True,
                "json": {"bloc": structure.bloc, "elements": structure.elements()},
                "champs": {"lien": {"adresse_page": True}, **de_la_structure},
            }
        )
        avertissements.append(structure.decrire())
    en_html = {n: html.reperes[n].detail() for n, o in html.lus.items() if o == "html"}
    if en_html:
        regles.append(
            {
                "collection": collection,
                "cle": ["lien"],
                "fusion": True,
                "champs": {"lien": {"adresse_page": True}, **en_html},
            }
        )
    avertissements[:] = [a for a in avertissements if not any(a.startswith(f"champ « {n} »") for n in html.lus)]
    avertissements.append(
        f"champs lus dans le HTML de la fiche de chaque élément : {', '.join(html.lus)} (données structurées d'abord, "
        f"puis repérage HTML ; vus sur {len(html.pages)} fiches) ; la fiche complète la ligne de la liste par le lien "
        "(l'adresse de la fiche), une valeur vide n'efface rien"
    )
    for champ in manquants:
        if champ.nom not in html.lus:
            avertissements.append(f"champ « {champ.nom} » : trop vide dans la liste et absent des fiches lues")
    return {"url": motif, "enregistrements": regles}


def _json_embarque(
    etape: Etape,
    champs: list[SpecChamp],
    collection: str,
    lire: Callable[[str], Reponse],
    n: list[int],
    seuils: dict[str, Any],
    rendu_fiche: Callable[[str], Reponse] | None = None,
) -> _Plan:
    """`rendu_fiche` : la liste est lue par le Chrome qui a passé un défi (M7 puis M4 sur la page rendue). Les fiches se
    lisent alors par ce même Chrome (`plan.Acces.rendu_fiche`, un défi sur une fiche se passe comme sur la liste), la
    page 2 de la recherche n'est jamais ouverte (la suite est écrite d'après la liste, « pagination non vérifiée »)."""
    assert etape.adresse is not None and etape.bloc is not None
    reponse = _lire(lire, etape.adresse, n)
    if reponse.statut is None or not 200 <= reponse.statut < 300:
        raise Infabricable(f"la page {etape.adresse} ne répond plus (statut {reponse.statut})")
    lecture = lire_bloc(reponse.html, etape.bloc)
    if not lecture.trouve:
        raise Infabricable(f"le bloc JSON « {etape.bloc} » n'est plus dans la page")
    avertissements: list[str] = []
    produits = liste_de_produits(lecture.valeur) if etape.bloc in BLOCS_SCHEMA_ORG else None
    if produits is not None:  # des `Product` schema.org : leurs champs documentés, pas ceux que le repérage devinerait
        chemin, elements = produits
        ecrits = champs_schema(elements, champs, avertissements)
        avertissements.append(f"{len(elements)} Product schema.org lus à « {chemin} » dans le bloc {etape.bloc}")
    else:
        chemin, elements = _chemin_de_la_liste(lecture.valeur, champs, None)
        ecrits = _champs_json(elements, champs, avertissements, etape.adresse or "")
    # Le lien « page suivante » de la page HTML qui porte le bloc : les pages suivantes sont lues par le même bloc.
    base = reponse.adresse_finale or etape.adresse
    racine = _racine(reponse)
    suivre = _regle_page_suivante(racine, base, avertissements) if racine is not None else None
    adresses = [etape.adresse]
    modeles = [(etape.adresse, reponse.html)]
    suite_du_bloc: dict[str, Any] | None = None
    if not suivre and not produits:
        cle = _cle_de(champs, ecrits, _lignes_json(elements, champs, etape.adresse, 500))
        suite_du_bloc = _suite_du_bloc(
            etape, lecture.valeur, chemin, cle, ecrits, collection, len(elements), lire, n, modeles, avertissements,
            verifier=rendu_fiche is None,
        )  # fmt: skip
        if suite_du_bloc is not None:
            adresses = [a for a, _ in modeles]
    if suivre:
        suivante = lien_page_suivante(racine, base)
        if suivante and _meme_hote(suivante, etape.adresse) and suivante != etape.adresse:
            if (
                rendu_fiche is not None
            ):  # derrière un défi : la page 2 n'est pas ouverte, le lien lu dans la liste suffit
                adresses.append(suivante)
                avertissements.append(
                    f"pagination non vérifiée : la page 2 ({suivante}) n'est pas ouverte derrière le défi ; "
                    "la règle est écrite d'après le lien « page suivante » de la liste"
                )
            else:
                suite = _lire(lire, suivante, n)
                if suite.statut is not None and 200 <= suite.statut < 300 and lire_bloc(suite.html, etape.bloc).trouve:
                    adresses.append(suivante)
                    modeles.append((suivante, suite.html))
    # Avec la suite du bloc, les numéros de page changent à chaque page : le motif ne garde que le chemin.
    motif = f"^{re.escape(urlsplit(etape.adresse).path)}(?:\\?.*)?$" if suite_du_bloc else motif_d_adresses(adresses)
    page: dict[str, Any] = {
        "url": motif,
        "enregistrements": [
            {
                "collection": collection,
                "cle": _cle_de(champs, ecrits, _lignes_json(elements, champs, etape.adresse, 500)),
                "json": {"bloc": etape.bloc, "elements": chemin},
                "champs": ecrits,
            }
        ],
    }
    if suite_du_bloc is not None:
        page["suivre"] = [suite_du_bloc]
    elif suivre and len(adresses) > 1:
        page["suivre"] = [{"liens": suivre, "vers": "liste"}]
    pages: dict[str, dict[str, Any]] = {"liste": page}
    niveaux: dict[str, list[tuple[str, str]]] | None = None
    deux = (
        None
        if produits
        else _fiches_du_bloc(
            etape, base, elements, champs, rendu_fiche or lire, n, seuils, avertissements,
            arret_sur_defi=rendu_fiche is not None,
        )
    )  # fmt: skip
    if deux is not None:
        fiches, manquants = deux
        pages["fiche"] = _deux_niveaux(page, chemin, etape.bloc, fiches, manquants, champs, collection, avertissements)
        lues = fiches.lues if fiches.objet is not None else fiches.html.pages  # type: ignore[union-attr]
        niveaux = {"liste": modeles, "fiche": [(f.adresse, f.corps) for f in lues]}
    return _Plan(
        {"url": etape.adresse, "type": "liste"},
        [*hotes_du_site(etape.adresse), *(deux[0].hotes if deux is not None else [])],
        "liste",
        adresses,
        pages,
        "auto",
        modeles + (niveaux["fiche"] if niveaux else []),
        avertissements,
        niveaux=niveaux,
    )


def _page_de_fiche(
    adresses: list[str],
    champs: list[SpecChamp],
    collection: str,
    racines: list[Any],
    avertissements: list[str],
    htmls: list[str] | None = None,
) -> tuple[dict[str, Any], dict[str, Repere | Vide]]:
    """Le type de page d'une fiche (un enregistrement par page) : champs cherchés sur toutes les pages modèles. Quand
    les fiches portent des données structurées (schema.org) qui lisent plus de champs que le repérage HTML, la règle
    lit ce bloc JSON (`fiches_structurees`), comme l'essai (`plan._lire_fiches`)."""
    reperes = reperer([corps_de(r) for r in racines], champs, fiche=True, noms_du_site=noms_du_site(adresses, htmls))
    structure = chercher_structure(htmls or [], champs, adresses)
    if prefere_la_structure(structure):
        assert structure is not None
        ecrits = champs_de_la_structure(structure, champs)
        # Le repérage HTML lit ce que la structure ne donne pas (à la condition d'avoir un lien pour rassembler les deux
        # lectures d'une même fiche).
        a_lire_en_html = [
            c for c in champs if c.nom not in ecrits and c.nom != "lien" and isinstance(reperes.get(c.nom), Repere)
        ]
        avec_lien = "lien" in ecrits
        html = {c.nom: reperes[c.nom].detail() for c in a_lire_en_html} if avec_lien else {}  # type: ignore[union-attr]
        for champ in champs:
            if champ.nom not in ecrits and champ.nom not in html:
                avertissements.append(f"champ « {champ.nom} » : non lu, aucun chemin des données structurées n'y mène")
        avertissements.append(structure.decrire())
        avertissements.extend(f"champ écarté : {motif}" for motif in structure.rejets)
        lignes = lignes_structurees(
            structure, list(zip(htmls or [], adresses, strict=True)), champs, reperes if html else None
        )
        regle = {
            "collection": collection,
            "cle": ["lien"] if html else _cle_de(champs, ecrits, lignes),
            "json": {"bloc": structure.bloc, "elements": structure.elements()},
            "champs": ecrits,
        }
        regles = [regle]
        if html:
            regle["fusion"] = True
            regles.append(
                {
                    "collection": collection,
                    "cle": ["lien"],
                    "fusion": True,
                    "champs": {"lien": {"adresse_page": True}, **html},
                }
            )
            avertissements.append(f"lus par le repérage HTML (la structure ne les donne pas) : {', '.join(html)}")
        return {"url": motif_d_adresses(adresses), "enregistrements": regles}, {}
    ecrits = _champs_html(reperes, champs, avertissements)
    page = {
        "url": motif_d_adresses(adresses),
        "enregistrements": [
            {
                "collection": collection,
                "cle": _cle_de(
                    champs, ecrits, _lignes_des_pages(reperes, list(zip(racines, adresses, strict=True)), fiche=True)
                ),
                "champs": ecrits,
            }
        ],
    }
    return page, reperes


def _sitemap(
    etape: Etape, champs: list[SpecChamp], collection: str, lire: Callable[[str], Reponse], n: list[int]
) -> _Plan:
    assert etape.adresse is not None
    hote = urlsplit(etape.adresse).hostname or ""

    def lecteur(adresse: str) -> Lecture:
        r = _lire(lire, adresse, n)
        return Lecture(r.statut, r.html.encode("utf-8"))

    lu = lire_sitemap(etape.adresse, lecteur, {hote}, fichiers_max=2, adresses_max=200, adresses_total_max=200)
    adresses = [e.adresse for e in lu.entrees if _meme_hote(e.adresse, etape.adresse)][:PAGES_MODELES]
    modeles: list[tuple[str, str]] = []
    racines = []
    for adresse in adresses:
        reponse = _lire(lire, adresse, n)
        racine = _racine(reponse)
        if racine is not None:
            racines.append(racine)
            modeles.append((reponse.adresse_finale or adresse, reponse.html))
    if not racines:
        raise Infabricable("aucune fiche du sitemap ne se lit : rien pour trouver les champs")
    avertissements: list[str] = []
    page, reperes = _page_de_fiche(
        [a for a, _ in modeles], champs, collection, racines, avertissements, [h for _, h in modeles]
    )
    depart: dict[str, Any] = {"sitemap": etape.adresse, "type": "fiche"}
    if r"\d+" in page["url"] or "[^/?#]+" in page["url"]:
        # Un index de sitemap rend aussi ses pages, ses collections : seules les adresses de la forme des fiches lues
        # (un numéro, un nom de produit dans l'adresse) sont gardées. Un motif qui n'est que la liste des exemples
        # vus ne
        # filtre rien : il écarterait les fiches qu'on n'a pas encore lues.
        depart["filtre"] = page["url"]
    return _Plan(
        depart,
        hotes_du_site(etape.adresse),
        "fiche",
        [a for a, _ in modeles],
        {"fiche": page},
        "auto",
        modeles,
        avertissements,
        reperes,
    )


def _limite_du_rendu(racine: Any) -> str:
    """Ce que la lecture d'une page rendue ne fait pas : suivre un défilement infini ou un bouton « voir plus ». Dit,
    jamais deviné : la recette ne lit que la page rendue au chargement (et les liens « page suivante »)."""
    trouve = bouton_de_chargement(racine)
    if trouve is not None:
        return (
            f"un bouton « {trouve[1]} » charge la suite de la liste : Wisp ne clique pas pendant une récolte, "
            "seule la première page rendue est lue (limite)"
        )
    return (
        "aucun lien « page suivante » dans la page rendue : seule cette page est lue ; un défilement infini ou un "
        "bouton « voir plus » n'est pas suivi (Wisp ne défile pas et ne clique pas pendant une récolte : limite)"
    )


CHARGEMENT_ESSAI_LOTS = 3  # lots joués pour prouver qu'un défilement ou un bouton apporte des éléments (l'essai)


_bouton_de_chargement = bouton_de_chargement  # la recherche du bouton est partagée avec le profil


def _chargement_prouve(
    adresse: str,
    selecteur: str,
    avant: int,
    racine: Any,
    rendu_charge: Callable[[str, dict[str, Any]], Reponse],
    n: list[int],
    avertissements: list[str],
) -> tuple[dict[str, Any], str] | None:
    """Le `chargement` (bouton « voir plus », puis défilement) qui apporte des éléments de plus à la page rendue, avec
    la page chargée ; `None` si aucun n'en apporte. Chaque essai recharge la page dans le navigateur (jamais plus de
    `CHARGEMENT_ESSAI_LOTS` lots) ; la recette garde les bornes par défaut."""
    essais: list[tuple[dict[str, Any], str]] = []
    bouton = _bouton_de_chargement(racine)
    if bouton is not None:
        essais.append(({"cliquer": bouton[0]}, f"bouton « {bouton[1]} » ({bouton[0]})"))
    essais.append(({"defiler": True}, "défilement"))
    for regle, nom in essais:
        n[0] += 1
        try:
            reponse = rendu_charge(adresse, {**regle, "element": selecteur, "lots_max": CHARGEMENT_ESSAI_LOTS})
        except Exception as erreur:  # noqa: BLE001 — refus de robots.txt, page fermée : ce chargement n'est pas prouvé
            avertissements.append(f"chargement par {nom} non essayé : {erreur}")
            continue
        apres = len(Selector(text=reponse.html).css(selecteur))
        if apres > avant:
            avertissements.append(
                f"chargement par {nom} écrit : {avant} → {apres} éléments sur {CHARGEMENT_ESSAI_LOTS} lots d'essai ; "
                "la récolte va jusqu'à la fin (lots_max et secondes_max bornent)"
            )
            return regle, reponse.html
    avertissements.append(
        "défilement et bouton « voir plus » essayés : aucun élément de plus ; seule la page rendue est lue"
    )
    return None


def _lots_http(
    racine: Any,
    base: str,
    html_liste: str,
    selecteur: str,
    page_liste: dict[str, Any],
    lire_entetes: Callable[[str, dict[str, str]], Reponse],
    n: list[int],
    avertissements: list[str],
) -> tuple[dict[str, Any], dict[str, Any], str] | None:
    """Une page qui charge ses lots par htmx (`hx-get`, `hx-headers`) se lit en HTTP : le départ du lot 2, le type de
    page `lot` (en-têtes nécessaires, fixes ou relevés sur la page de départ, fin sur 403 ou 404, suite numérique) et
    le lot lu. `None` si la page n'annonce pas de lots, ou si le lot n'est pas servi même avec les en-têtes de la
    page."""
    appel = appel_htmx(racine, base)
    if appel is None:
        return None
    lot_lu: list[str] = []

    def bon(reponse: Reponse) -> bool:
        servi = reponse.statut is not None and 200 <= reponse.statut < 300
        if servi and len(Selector(text=reponse.html).css(selecteur)) >= 1:
            lot_lu[:] = [reponse.html]
            return True
        return False

    def lire(adresse: str, entetes: dict[str, str]) -> Reponse:
        n[0] += 1
        return lire_entetes(adresse, entetes)

    preuves = prouver_les_entetes(appel, base, html_liste, lire, bon)
    if preuves is None or not lot_lu:
        avertissements.append(
            f"la page charge ses lots par htmx ({appel.adresse}) mais le lot n'est pas servi en HTTP, même avec les "
            "en-têtes de la page : lots non lus en HTTP"
        )
        return None
    avertissements.extend(preuves.dit)
    ecrits = {
        nom: source if isinstance(source, str) else source.model_dump(exclude_none=True)
        for nom, source in preuves.sources.items()
    }
    lot: dict[str, Any] = {
        "url": "^" + re.escape(urlsplit(appel.adresse).path),
        **({"entetes": ecrits} if ecrits else {}),
        "statuts_de_fin": [403, 404],
        "enregistrements": copy.deepcopy(page_liste["enregistrements"]),
        "suivre": [{"suite": {"parametre": appel.parametre}, "vers": "lot"}],
    }
    avertissements.append(
        f"lots lus en HTTP ({appel.adresse}, paramètre « {appel.parametre} ») : la suite s'arrête au premier lot sans "
        "élément, ou sur un 403 ou 404 (le site refuse la page qui n'existe pas) ; chaque passe relève de nouveau les "
        "jetons sur la page de départ"
    )
    return {"url": appel.adresse, "type": "lot"}, lot, lot_lu[0]


def _attendre_la_page(
    adresse: str,
    selecteurs: list[str],
    rendu: str,
    lire_servi: Callable[[str], Reponse] | None,
    rendu_charge: Callable[[str, dict[str, Any]], Reponse] | None,
    n: list[int],
    avertissements: list[str],
) -> str | None:
    """Le `attendre` de la page rendue (M7) : le sélecteur des éléments que la page rendue par Chrome porte et que
    la page servie en HTTP ne porte pas (les éléments sont écrits par JavaScript après la page). La fabrique l'essaie
    avant de l'écrire (`rendu_charge` : `{attendre: …}`, la page relue sans geste de visiteur, le navigateur attend
    le sélecteur au plus `navigateur.ATTENTE_ELEMENT_S`) : quand la page rendue le porte après cette attente, le
    sélecteur est rendu (`attendre` de la recette) et l'avertissement dit ce que l'essai a trouvé ; sinon rien n'est
    écrit et il le dit. Sans `lire_servi` (page servie absente) ou sans `rendu_charge` (aucun Chrome pour l'essai :
    le banc), rien n'est prouvé ni écrit. Un `:contains(…)` de cssselect n'est pas lu par Chrome : écarté."""
    if lire_servi is None or rendu_charge is None:
        return None
    try:
        servie = lire_servi(adresse)
    except Exception as erreur:  # noqa: BLE001 — robots.txt, page servie illisible : rien n'est prouvé
        avertissements.append(f"attendre non prouvé : la page servie ne se lit plus ({erreur})")
        return None
    if servie.statut is None or not 200 <= servie.statut < 300:
        return None
    for selecteur in selecteurs:
        if not selecteur or ":contains(" in selecteur:  # lu par parsel, pas par le navigateur
            continue
        if len(Selector(text=servie.html).css(selecteur)) > 0:
            continue  # la page servie porte déjà les éléments : rien à attendre
        if len(Selector(text=rendu).css(selecteur)) < 1:
            continue
        n[0] += 1
        try:
            reponse = rendu_charge(adresse, {"attendre": selecteur})
        except Exception as erreur:  # noqa: BLE001 — refus, page fermée : l'attente n'est pas prouvée
            avertissements.append(f"attendre par « {selecteur} » non essayé : {erreur}")
            continue
        if (
            reponse.statut is not None
            and 200 <= reponse.statut < 300
            and len(Selector(text=reponse.html).css(selecteur)) > 0
        ):
            avertissements.append(
                f"attendre écrit : la page servie ne porte pas « {selecteur} », la page rendue le porte ; "
                "l'essai (lecture rapide, sélecteur attendu) le retrouve"
            )
            return selecteur
        avertissements.append(
            f"attendre par « {selecteur} » essayé : le sélecteur ne vient pas (le navigateur l'attend au plus 8 s ; "
            "la page est lue quand même)"
        )
    return None


def _html(
    etape: Etape,
    champs: list[SpecChamp],
    collection: str,
    lire: Callable[[str], Reponse],
    n: list[int],
    *,
    navigateur: bool = False,
    rendu_charge: Callable[[str, dict[str, Any]], Reponse] | None = None,
    lire_entetes: Callable[[str, dict[str, str]], Reponse] | None = None,
    lire_servi: Callable[[str], Reponse] | None = None,
    exiger_lots: bool = False,
) -> _Plan:
    """M6 (HTML servi) ou, avec `navigateur`, M7 (la page est lue rendue par Chrome : moteur `navigateur`, `requis`).
    `lire_servi` : la page servie en HTTP (M7) ; quand elle ne porte pas les éléments que la page rendue porte, la
    fabrique essaie `attendre` (`_attendre_la_page`) et l'écrit si l'essai le prouve."""
    assert etape.adresse is not None
    moteur = "navigateur" if navigateur else "auto"
    courante: str | None = etape.adresse
    vues: list[str] = []
    modeles: list[tuple[str, str]] = []
    racines = []
    while courante and courante not in vues and len(vues) < PAGES_MODELES:
        vues.append(courante)
        reponse = _lire(lire, courante, n)
        racine = _racine(reponse)
        if racine is None:
            break
        base = reponse.adresse_finale or courante
        racines.append(racine)
        modeles.append((base, reponse.html))
        suivante = lien_page_suivante(racine, base)
        courante = suivante if suivante and _meme_hote(suivante, etape.adresse) else None
    if not racines:
        raise Infabricable(f"la page {etape.adresse} ne se lit plus")
    avertissements: list[str] = []
    blocs, signature = blocs_pour_champs(racines[0], champs)
    adresses = [a for a, _ in modeles]
    if not blocs:  # une page seule : un enregistrement par page
        page_seule, reperes = _page_de_fiche(
            adresses, champs, collection, racines, avertissements, [h for _, h in modeles]
        )
        if navigateur:  # les champs du repérage HTML sont les éléments que la page rendue porte après un délai
            selecteurs = []
            for champ in champs:
                repere = reperes.get(champ.nom)
                if isinstance(repere, Repere) and not repere.adresse_page:
                    selecteurs.append(repere.css)
            attendre = _attendre_la_page(
                etape.adresse, selecteurs, modeles[0][1], lire_servi, rendu_charge, n, avertissements
            )
            if attendre is not None:
                page_seule = {
                    "url": page_seule["url"],
                    "attendre": attendre,
                    **{k: v for k, v in page_seule.items() if k != "url"},
                }
        return _Plan(
            {"url": etape.adresse, "type": "liste"},
            hotes_du_site(etape.adresse),
            "liste",
            adresses,
            {"liste": page_seule},
            moteur,
            modeles,
            avertissements,
            reperes,
        )
    selecteur = _selecteur_du_bloc(blocs)
    blocs = _blocs_du_selecteur(blocs, selecteur)  # un `data-testid` du sélecteur écarte une autre section
    if len(Selector(text=modeles[0][1]).css(selecteur)) < 1:
        raise Infabricable(f"le sélecteur de bloc « {selecteur} » ne retrouve pas les blocs de la page")
    reperes = reperer(blocs, champs)
    ecrits = _champs_html(reperes, champs, avertissements)
    page: dict[str, Any] = {
        "url": motif_d_adresses(adresses),
        "enregistrements": [
            {
                "collection": collection,
                "cle": _cle_de(
                    champs,
                    ecrits,
                    _lignes_des_pages(
                        reperes, list(zip(racines, adresses, strict=True)), fiche=False, signature=signature
                    ),
                ),
                "similaires": selecteur,
                "champs": ecrits,
            }
        ],
    }
    suivre = _regle_page_suivante(racines[0], modeles[0][0], avertissements)
    lots: tuple[dict[str, Any], dict[str, Any], str] | None = None
    if suivre:
        page["suivre"] = [{"liens": suivre, "vers": "liste"}]
    elif lire_entetes is not None and (
        lots := _lots_http(racines[0], modeles[0][0], modeles[0][1], selecteur, page, lire_entetes, n, avertissements)
    ):
        pass  # les lots se lisent en HTTP : ni Chrome ni défilement
    elif exiger_lots:
        raise Infabricable("la page demande le navigateur et il n'est pas disponible : ajoute --navigateur")
    elif navigateur and rendu_charge is not None:
        prouve = _chargement_prouve(
            etape.adresse, selecteur, len(Selector(text=modeles[0][1]).css(selecteur)), racines[0], rendu_charge, n,
            avertissements,
        )  # fmt: skip
        if prouve is not None:
            page["chargement"], charge = prouve
            modeles[0] = (modeles[0][0], charge)  # la recette est relue sur la page chargée
    elif navigateur:
        avertissements.append(_limite_du_rendu(racines[0]))
    if lots is not None:
        depart_lot, page_lot, html_lot = lots
        return _Plan(
            {"url": etape.adresse, "type": "liste"},
            hotes_du_site(etape.adresse),
            "liste",
            [*adresses, depart_lot["url"]],
            {"liste": page, "lot": page_lot},
            "auto",
            [*modeles, (depart_lot["url"], html_lot)],
            avertissements,
            reperes,
            departs_en_plus=[depart_lot],
        )
    if navigateur:  # la page n'est lue qu'une fois le JavaScript passé : sans ses blocs, ce n'est pas la bonne page
        attendre = _attendre_la_page(
            etape.adresse, [selecteur], modeles[0][1], lire_servi, rendu_charge, n, avertissements
        )
        page = {
            "url": page["url"],
            "requis": selecteur,
            **({"attendre": attendre} if attendre is not None else {}),
            **{k: v for k, v in page.items() if k != "url"},
        }
    return _Plan(
        {"url": etape.adresse, "type": "liste"},
        hotes_du_site(etape.adresse),
        "liste",
        adresses,
        {"liste": page},
        moteur,
        modeles,
        avertissements,
        reperes,
    )


def _liste_puis_fiches(
    etape: Etape, champs: list[SpecChamp], collection: str, lire: Callable[[str], Reponse], n: list[int]
) -> _Plan:
    """M9 : la liste donne les liens des fiches (blocs répétés) et la page suivante ; chaque champ est lu où il est le
    plus sûr, dans la liste ou dans la fiche ; les deux lectures d'un même enregistrement se rassemblent par le lien."""
    assert etape.adresse is not None
    courante: str | None = etape.adresse
    vues: list[str] = []
    listes: list[tuple[str, str]] = []
    racines = []
    while courante and courante not in vues and len(vues) < PAGES_MODELES:
        vues.append(courante)
        reponse = _lire(lire, courante, n)
        racine = _racine(reponse)
        if racine is None:
            break
        base = reponse.adresse_finale or courante
        racines.append(racine)
        listes.append((base, reponse.html))
        suivante = lien_page_suivante(racine, base)
        courante = suivante if suivante and _meme_hote(suivante, etape.adresse) else None
    if not racines:
        raise Infabricable(f"la page {etape.adresse} ne se lit plus")
    base = listes[0][0]
    blocs, lien = blocs_et_lien(racines[0])
    if lien is None:
        raise Infabricable(
            "la liste ne porte pas de blocs répétés avec un lien propre à chacun : pas de fiche à suivre"
        )
    if lien.attribut not in (None, "href"):
        raise Infabricable(f"le lien des fiches est lu dans « {lien.attribut} », pas dans href : il n'est pas suivi")
    selecteur = _selecteur_du_bloc(blocs)
    blocs = _blocs_du_selecteur(blocs, selecteur)  # un `data-testid` du sélecteur écarte une autre section
    page_liste = Selector(text=listes[0][1])
    adresses = adresses_de_fiches(blocs, lien, base)
    liens_css = f"{selecteur} {lien.css}"
    vus = [urldefrag(urljoin(base, a.attrib.get("href", "")))[0] for a in page_liste.css(liens_css)]
    if len(page_liste.css(selecteur)) != len(blocs) or list(dict.fromkeys(vus)) != adresses:
        raise Infabricable(
            f"le sélecteur « {liens_css} » ne retrouve pas les liens de fiches des blocs : recette infidèle"
        )
    modeles_fiches: list[tuple[str, str]] = []
    racines_fiches = []
    liens_de_la_liste = [a for a in adresses if _meme_hote(a, etape.adresse)]
    for adresse in echantillon_varie(liens_de_la_liste, PAGES_MODELES):  # une fiche de chaque forme d'abord
        reponse = _lire(lire, adresse, n)
        racine = _racine(reponse)
        if racine is not None:
            racines_fiches.append(racine)
            modeles_fiches.append((reponse.adresse_finale or adresse, reponse.html))
    if not racines_fiches:
        raise Infabricable("aucune fiche de la liste ne se lit : rien pour trouver les champs")
    deux = repartir(
        champs,
        blocs,
        lien,
        racines_fiches,
        htmls=[h for _, h in modeles_fiches],
        adresses=[a for a, _ in modeles_fiches],
    )
    avertissements: list[str] = []
    de_la_liste: dict[str, Any] = {"lien": lien.detail()}
    de_la_fiche: dict[str, Any] = {"lien": {"adresse_page": True}}
    reperes: dict[str, Repere | Vide] = {}
    for champ in champs:
        if champ.nom != "lien" and deux.ou[champ.nom] == "structure":
            continue  # lu par la donnée structurée : le repérage HTML (écarté ou non) ne s'affiche ni ne s'écrit
        repere = deux.repere(champ.nom)
        reperes[champ.nom] = repere
        if isinstance(repere, Vide):
            avertissements.append(f"champ « {champ.nom} » : non lu, {repere.raison}")
        elif champ.nom != "lien" and deux.ou[champ.nom] != "structure":
            (de_la_liste if deux.ou[champ.nom] == "liste" else de_la_fiche)[champ.nom] = repere.detail()
    structure = deux.structure
    de_la_structure = (
        {
            n: d
            for n, d in champs_de_la_structure(structure, champs).items()
            if n != "lien" and deux.ou.get(n) == "structure"
        }
        if structure is not None
        else {}
    )
    if de_la_structure:
        avertissements.append(structure.decrire())  # type: ignore[union-attr]
        avertissements.extend(f"champ écarté : {m}" for m in structure.rejets)  # type: ignore[union-attr]
        avertissements.append(
            f"lus dans les données structurées de la fiche (avant le repérage HTML) : {', '.join(de_la_structure)}"
        )
    # Des champs lus dans la liste, ou deux lectures de la fiche (structure, HTML) : elles se rassemblent par le lien.
    fusion = len(de_la_liste) > 1 or bool(de_la_structure)
    pages: dict[str, dict[str, Any]] = {}
    pages["liste"] = {
        "url": motif_d_adresses([a for a, _ in listes]),
        "suivre": [{"liens": liens_css, "vers": "fiche", "hors_motif": True}],
    }
    if fusion:
        pages["liste"]["enregistrements"] = [
            {
                "collection": collection,
                "cle": ["lien"],
                "fusion": True,
                "similaires": selecteur,
                "champs": de_la_liste,
            }
        ]
    suivre = _regle_page_suivante(racines[0], base, avertissements)
    if suivre:
        pages["liste"]["suivre"].append({"liens": suivre, "vers": "liste"})
    pages["fiche"] = {
        # appris sur tous les liens de fiche de la liste, pas sur les seules fiches lues
        "url": motif_de_la_liste([*liens_de_la_liste, *(a for a, _ in modeles_fiches if a not in liens_de_la_liste)]),
        "enregistrements": [
            {"collection": collection, "cle": ["lien"], **({"fusion": True} if fusion else {}), "champs": de_la_fiche}
        ],
    }
    if de_la_structure:
        assert structure is not None
        pages["fiche"]["enregistrements"].append(
            {
                "collection": collection,
                "cle": ["lien"],
                "fusion": True,
                "json": {"bloc": structure.bloc, "elements": structure.elements()},
                "champs": {"lien": {"adresse_page": True}, **de_la_structure},
            }
        )
    return _Plan(
        {"url": etape.adresse, "type": "liste"},
        hotes_du_site(etape.adresse),
        "liste",
        [a for a, _ in listes],
        pages,
        "auto",
        listes + modeles_fiches,
        avertissements,
        reperes,
        {"liste": listes, "fiche": modeles_fiches},
    )


def _lignes_deux_niveaux(recette: Recette, niveaux: dict[str, list[tuple[str, str]]]) -> list[dict[str, Any]]:
    """Les lignes que la recette rend sur ses pages modèles : une par fiche lue, les valeurs de la liste et de la fiche
    rassemblées par la clé (comme la récolte le fait avec `fusion`) ; un champ vide n'efface pas un champ lu."""
    rassembles: dict[Any, dict[str, Any]] = {}
    fiches: list[Any] = []
    for type_page, pages in niveaux.items():
        for adresse, corps in pages:
            for e in extraire(recette, corps, adresse, type_page).enregistrements:
                rassembles.setdefault(e.cle, {}).update({k: v for k, v in e.donnees.items() if _rempli(v)})
                if type_page == "fiche":
                    fiches.append(e.cle)
    return [rassembles[cle] for cle in dict.fromkeys(fiches)]


def _regle_page_suivante(racine: Any, base: str, avertissements: list[str]) -> str | None:
    """Le sélecteur du lien « page suivante » (celui que l'essai a suivi), s'il y en a un lisible."""
    suivante = lien_page_suivante(racine, base)
    if suivante is None:
        return None
    for a in racine.iter("a"):
        if (a.get("href") or "") and lien_page_suivante(_Seul(a), base) == suivante:
            if "next" in (a.get("rel") or "").split():
                return 'a[rel~="next"]'
            classes = [c for c in (a.get("class") or "").split() if _RE_CLASSE.fullmatch(c)]
            if classes:
                return "a." + ".".join(classes)
            # `<li class="next"><a href=…>` : la classe est sur l'élément qui enveloppe le lien.
            parent = a.getparent()
            if parent is not None:
                classes = [c for c in (parent.get("class") or "").split() if _RE_CLASSE.fullmatch(c)]
                if classes:
                    selecteur = f"{parent.tag}." + ".".join(classes) + " a"
                    # Le lien « suivant » est le dernier du bloc de pagination (après la flèche « < » et les numéros) :
                    # sans cela, la règle suivrait aussi le retour en arrière, déjà lu, avant la page suivante.
                    liens = [s for s in parent if s.tag == "a"]
                    return f"{selecteur}:last-of-type" if liens and liens[-1] is a else selecteur
    avertissements.append(
        "le lien « page suivante » n'a ni rel=next ni classe : les pages suivantes ne sont pas suivies"
    )
    return None


class _Seul:
    """Un lien seul, avec l'interface dont `lien_page_suivante` a besoin (`iter("a")`)."""

    def __init__(self, a: Any) -> None:
        self._a = a

    def iter(self, _balise: str) -> Iterator[Any]:
        yield self._a


# ── La fabrique ─────────────────────────────────────────────────────────────────────────────────────


def fabriquer(
    etape: Etape,
    champs: list[SpecChamp],
    *,
    adresse: str,
    nom: str,
    collection: str,
    autorisation: str,
    lire: Callable[[str], Reponse],
    rendu: Callable[[str], Reponse] | None = None,
    rendu_charge: Callable[[str, dict[str, Any]], Reponse] | None = None,
    seuils: dict[str, Any] | None = None,
    rythme: str | None = None,
    concurrence: int | None = None,
    post: Callable[[str, str], Reponse] | None = None,
    post_entetes: Callable[[str, str, dict[str, str]], Reponse] | None = None,
    transport: Choix | None = None,
    lire_entetes: Callable[[str, dict[str, str]], Reponse] | None = None,
    rendu_identite: Callable[[str], Reponse] | None = None,
    resoudre_defis: bool = True,
    rendu_fiche: Callable[[str], Reponse] | None = None,
) -> Fabrication:
    """La recette de la méthode retenue, relue sur son échantillon. Lève `Infabricable` avec la raison. `rythme` : un
    rythme nommé (`rythme.py`) écrit dans la recette ; sans lui, la recette n'en dit rien (le défaut du parcours).
    `concurrence` : des pages lues à la fois (`concurrence` de la recette) ; elle demande le moteur `http` (sans
    escalade ni Chrome), écrit alors dans la recette ; une méthode qui lit par Chrome reste à une page à la fois.
    `rendu_identite` : la lecture du navigateur à identité (M8 : la recette est celle de M7, l'identité se donne à la
    récolte par `--identite`). `resoudre_defis` faux : la recette écrit `resoudre_defis: false` (jamais de clic).
    `rendu_fiche` : les fiches d'une liste lue par Chrome derrière un défi se lisent par ce même Chrome, sans passer
    aucun défi (`_json_embarque`) ; la recette écrit alors `rythme: prudent` sur un site qui n'est pas local."""
    if etape.methode not in FABRIQUEES:
        raise Infabricable(_MOTIFS.get(etape.methode, f"la méthode {etape.methode} n'est pas fabriquée"))
    seuils = seuils if seuils is not None else charger_seuils()
    n = [0]
    m = etape.methode
    if m is Methode.M7 and rendu is None and lire_entetes is None:
        raise Infabricable("la page demande le navigateur et il n'est pas disponible : ajoute --navigateur")
    if m is Methode.M8 and rendu_identite is None:
        raise Infabricable(
            "la page demande le navigateur à identité et il n'est pas disponible : ajoute --identite NOM"
        )
    if m is Methode.M1 and etape.plateforme is not None:
        preparation = _plateforme(etape, champs, collection, lire, n)
    elif m is Methode.M8:
        preparation = _html(etape, champs, collection, rendu_identite, n, navigateur=True)  # type: ignore[arg-type]
    elif m in (Methode.M1, Methode.M2):
        preparation = _api(
            etape, champs, collection, lire, n, lire_entetes=lire_entetes, page_depart=adresse, rendu=rendu
        )
    elif m is Methode.M3:
        preparation = _api_post(
            etape, champs, collection, post, n, post_entetes=post_entetes, lire=lire, page_depart=adresse
        )
    elif m is Methode.M4:
        preparation = _json_embarque(etape, champs, collection, lire, n, seuils)
    elif m is Methode.M5:
        preparation = _sitemap(etape, champs, collection, lire, n)
    elif m is Methode.M9:
        preparation = _liste_puis_fiches(etape, champs, collection, lire, n)
    elif m is Methode.M7 and rendu is None:  # sans Chrome : seulement si les lots se lisent en HTTP (htmx)
        preparation = _html(etape, champs, collection, lire, n, lire_entetes=lire_entetes, exiger_lots=True)
    elif m is Methode.M7 and etape.bloc is not None:
        # L'essai a trouvé les annonces dans un bloc JSON de la page rendue (`plan._json_de_la_page_rendue`) :
        # la recette lit ce bloc, sur la page que Chrome rend.
        preparation = _json_embarque(etape, champs, collection, rendu, n, seuils, rendu_fiche)  # type: ignore[arg-type]
        preparation.moteur = "navigateur"
        preparation.avertissements.append(f"M4 sur la page rendue : les annonces sont lues dans le bloc {etape.bloc}")
    elif m is Methode.M7:
        assert rendu is not None  # M7 sans page rendue : le cas d'avant a rendu `Infabricable`
        preparation = _html(
            etape,
            champs,
            collection,
            rendu,
            n,
            navigateur=True,
            rendu_charge=rendu_charge,
            lire_entetes=lire_entetes,
            lire_servi=lire,
        )
    else:
        preparation = _html(etape, champs, collection, lire, n, lire_entetes=lire_entetes)
    hotes = list(dict.fromkeys([*hotes_du_site(adresse), *preparation.hotes]))
    if rendu_fiche is not None and "fiche" in preparation.pages and not all(est_local(h) for h in hotes):
        rythme = (
            "prudent"  # des fiches ouvertes à la suite derrière un défi : le rythme entier, pas celui de la demande
        )
    auto = concurrence is None
    if (
        concurrence is None
    ):  # sans demande : en parallèle seulement quand le profil a prouvé que le site ne se protège pas
        concurrence = CONCURRENCE_AUTO if transport is not None and transport.transport == "nu" else 1
    en_parallele = concurrence > 1 and preparation.moteur == "auto"
    if en_parallele:
        preparation.moteur = "http"
        raison = "transport nu prouvé, aucune protection vue" if auto else "demandé"
        preparation.avertissements.append(
            f"{concurrence} pages lues à la fois ({raison}) : moteur http, le transport monte à l'empreinte au premier "
            "refus, mais pas d'escalade vers Chrome si le site bloque"
        )
    elif concurrence > 1 and not auto:
        preparation.avertissements.append(
            f"--concurrence {concurrence} sans effet : la méthode {m} lit par le navigateur, une page à la fois"
        )
    if preparation.moteur == "navigateur":
        transport = None  # Chrome lit lui-même : pas de transport HTTP à choisir
    brute = {
        "recette": 1,
        "nom": nom,
        "autorisation": autorisation,
        "moteur": preparation.moteur,
        **({"resoudre_defis": False} if not resoudre_defis else {}),
        **({"transport": transport.transport} if transport is not None else {}),
        "hotes": hotes,
        "depart": [preparation.depart, *preparation.departs_en_plus],
        **({"rythme": rythme} if rythme else {}),
        **({"concurrence": concurrence} if en_parallele else {}),
        "pages": preparation.pages,
    }
    entete = (
        f"# Recette fabriquée par Wisp pour {adresse}\n"
        f"# Méthode retenue : {m} — {etape.raison}\n"
        "# À relire si tu veux ; rien à remplir. Format : docs/recettes.md.\n"
    )
    if transport is not None:
        entete += f"# Transport : {transport.dire()}\n"
    for repere in preparation.reperes.values():  # chaque champ HTML : où, avec quelle confiance, pourquoi
        entete += f"# Repérage : {repere.decrire()}\n"
    texte = entete + yaml.safe_dump(brute, allow_unicode=True, sort_keys=False, width=110)
    try:
        recette = lire_texte(texte, f"recette fabriquée ({nom})")
    except RecetteInvalide as erreur:
        raise Infabricable(f"la recette écrite est refusée par le contrôle de format : {erreur}") from erreur
    lignes: list[dict[str, Any]] = []
    if preparation.niveaux is not None:
        lignes = _lignes_deux_niveaux(recette, preparation.niveaux)
    else:
        for adresse_modele, corps in preparation.modeles:
            resultat = extraire(recette, corps, adresse_modele, preparation.type_page)
            lignes += [e.donnees for e in resultat.enregistrements]
    globale, par_champ, rejet = _juger(lignes, champs, seuils)
    if rejet is not None:
        raise Infabricable(f"la recette ne relit pas son échantillon ({len(lignes)} lignes) : {rejet}")
    avertissements = list(preparation.avertissements)
    if preparation.niveaux is not None:
        modeles = [(type_page, a, c) for type_page, pages in preparation.niveaux.items() for a, c in pages]
    else:
        modeles = [(preparation.type_page, a, c) for a, c in preparation.modeles]
    return Fabrication(
        m, recette, texte, avertissements, n[0], globale, par_champ, preparation.reperes, modeles, transport
    )
