"""La recette fabriquée (étape 3 de la conception, § 2, point 5) : du plan retenu par l'essai à une recette YAML.

`fabriquer(etape, champs, …)` prend la méthode retenue par `plan.essayer` (M1, M2 : API ; M4 : JSON embarqué ;
M5 : sitemap puis fiches ; M6 : HTML servi) et écrit une recette **au format de `docs/recettes.md`**, relisible,
validée par `recettes.lire_texte`. Les autres méthodes (M3, M7, M8, M9) ne sont pas fabriquées à cette étape :
`Infabricable` le dit.

Règles :
- Rien n'est deviné. Un champ qu'on ne trouve pas sous son nom dans la source n'est pas écrit dans la recette ;
  l'avertissement le dit. Un corps POST n'est jamais inventé. La pagination d'une API n'est pas devinée (étape 5).
- La recette est **relue sur l'échantillon** avant d'être rendue : les pages modèles sont lues par
  `recettes.extraire`, la complétude est jugée avec les seuils du plan. Une recette qui ne relit pas son
  échantillon n'est pas rendue.
- Les lectures de pages passent par `lire`, l'accès de l'appelant (rythme, périmètre, robots.txt déjà posés).
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit

import yaml
from parsel import Selector

from .hotes import hotes_du_site
from .json_embarque import evaluer, lire_bloc
from .parcours import Reponse
from .plan import (
    Etape,
    Methode,
    _json_de,
    _juger,
    _lignes_json,
    _meilleure_liste,
    _meme_hote,
    _racine,
    charger_seuils,
    chemin_json,
)
from .qualite import SpecChamp
from .recettes import Recette, RecetteInvalide, extraire, lire_texte
from .recettes import chemin_et_parametres as _chemin_et_parametres
from .reperage import Repere, Vide, blocs_repetes, corps_de, reperer
from .reperage import lire_bloc as lire_bloc_html
from .sans_recette import lien_page_suivante
from .sitemap import Lecture, lire_sitemap

FABRIQUEES = (Methode.M1, Methode.M2, Methode.M4, Methode.M5, Methode.M6)
PAGES_MODELES = 3  # les pages lues pour trouver les sélecteurs (comme l'échantillon de l'essai)
_RE_CLASSE = re.compile(r"[A-Za-z_][\w-]*")
_MOTIFS = {
    Methode.M3: "l'API en POST rejoue un corps relevé : la fabrique ne l'écrit pas encore (étape 5 de la conception)",
    Methode.M7: "la page demande le navigateur : la recette de page rendue n'est pas fabriquée à cette étape",
    Methode.M8: "la page demande le navigateur à identité : la recette n'est pas fabriquée à cette étape",
    Methode.M9: "les champs sont dans les fiches liées depuis la liste : la recette à deux niveaux n'est pas fabriquée",
}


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


# ── Outils communs ──────────────────────────────────────────────────────────────────────────────────


def motif_d_adresses(adresses: list[str]) -> str:
    """Le motif `url` d'un type de page : le chemin et les paramètres vus, chaque suite de chiffres devenue `\\d+`."""
    formes: list[str] = []
    for adresse in adresses:
        cible = _chemin_et_parametres(adresse)
        forme = "".join(r"\d+" if morceau.isdigit() else re.escape(morceau) for morceau in re.split(r"(\d+)", cible))
        if forme not in formes:
            formes.append(forme)
    return f"^{formes[0]}$" if len(formes) == 1 else f"^(?:{'|'.join(formes)})$"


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
        for e in valeur[:3]:
            yield from _chemins_de_listes(e, elements, profondeur + 1)
    elif isinstance(valeur, dict):
        for cle, v in valeur.items():
            if isinstance(cle, str) and re.fullmatch(r"[^.\[\]\s]+", cle):
                yield from _chemins_de_listes(v, f"{chemin}.{cle}" if chemin else cle, profondeur + 1)


def _chemin_de_la_liste(valeur: Any, champs: list[SpecChamp], voulu: str | None) -> tuple[str, list[dict[str, Any]]]:
    """Le chemin des éléments : celui que le profil a relevé s'il donne des éléments, sinon la liste qui porte le
    plus de champs demandés (le critère de l'essai)."""
    if voulu:
        try:
            trouves = evaluer(valeur, voulu)
        except ValueError:
            trouves = []
        dicts = [e for e in trouves if isinstance(e, dict)]
        if dicts:
            return voulu, dicts
    meilleure = _meilleure_liste(valeur, champs)
    for chemin, liste in _chemins_de_listes(valeur):
        if liste == [e for e in meilleure if isinstance(e, dict)]:
            return chemin, liste
    raise Infabricable("aucune liste d'objets dans la réponse JSON : rien à lire")


def _champs_json(elements: list[dict[str, Any]], champs: list[SpecChamp], avertissements: list[str]) -> dict[str, Any]:
    ecrits: dict[str, Any] = {}
    for champ in champs:
        trouve = next((c for e in elements[:3] if (c := chemin_json(champ, e)) is not None), None)
        if trouve is None or not re.fullmatch(r"[^\s]+", trouve[0]):
            avertissements.append(f"champ « {champ.nom} » : aucune clé de ce nom dans le JSON, non lu")
            continue
        chemin, tous = trouve
        detail: dict[str, Any] = {"json": chemin, **_format(champ)}
        if tous:
            detail["tous"] = True
        if champ.type == "lien":
            detail["lien"] = True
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


def _selecteur_du_bloc(blocs: list[Any]) -> str:
    """Le sélecteur du premier bloc : sa balise et les classes que tous les blocs ont en commun (`similaires`
    retrouve les sœurs de même forme, même sans classe)."""
    premier = blocs[0]
    classes = set((premier.get("class") or "").split())
    for bloc in blocs[1:]:
        classes &= set((bloc.get("class") or "").split())
    ok = sorted(c for c in classes if _RE_CLASSE.fullmatch(c))
    return premier.tag + "".join(f".{c}" for c in ok)


def _rempli(valeur: Any) -> bool:
    return valeur is not None and valeur != "" and valeur != []


def _cle_de(champs: list[SpecChamp], ecrits: dict[str, Any], lignes: list[dict[str, Any]] | None = None) -> list[str]:
    """La clé de l'enregistrement : le lien s'il est lu, sinon les champs obligatoires lus (l'empreinte des champs).
    Une ligne dont un champ de la clé est vide est ignorée à la récolte : quand on a lu des lignes (`lignes`, celles
    des pages modèles), la clé ne garde que les champs remplis dans **toutes** (un pays dont la surface est illisible
    reste un pays) ; si aucun ne l'est, le champ le plus souvent rempli."""
    if "lien" in ecrits and any(c.nom == "lien" and c.type == "lien" for c in champs):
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
    reperes: dict[str, Repere | Vide], pages: list[tuple[Any, str]], *, fiche: bool
) -> list[dict[str, Any]]:
    """Les lignes que la recette lirait dans les pages modèles `(racine, adresse)` : un bloc répété ou une page."""
    lignes: list[dict[str, Any]] = []
    for racine, base in pages:
        blocs = [corps_de(racine)] if fiche else blocs_repetes(racine)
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


def _api(etape: Etape, champs: list[SpecChamp], collection: str, lire: Callable[[str], Reponse], n: list[int]) -> _Plan:
    assert etape.adresse is not None
    reponse = _lire(lire, etape.adresse, n)
    valeur = _json_de(reponse)
    if valeur is None:
        raise Infabricable(f"l'API {etape.adresse} ne répond plus en JSON")
    chemin, elements = _chemin_de_la_liste(valeur, champs, etape.liste)
    avertissements: list[str] = []
    ecrits = _champs_json(elements, champs, avertissements)
    avertissements.append("une seule page d'API est lue : la pagination n'est pas devinée (étape 5 de la conception)")
    hote_api = urlsplit(etape.adresse).hostname or ""
    return _Plan(
        {"url": etape.adresse, "type": "api"},
        [hote_api],
        "api",
        [etape.adresse],
        {
            "api": {
                "url": motif_d_adresses([etape.adresse]),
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
        },
        "http",
        [(etape.adresse, reponse.html)],
        avertissements,
    )


def _json_embarque(
    etape: Etape, champs: list[SpecChamp], collection: str, lire: Callable[[str], Reponse], n: list[int]
) -> _Plan:
    assert etape.adresse is not None and etape.bloc is not None
    reponse = _lire(lire, etape.adresse, n)
    if reponse.statut is None or not 200 <= reponse.statut < 300:
        raise Infabricable(f"la page {etape.adresse} ne répond plus (statut {reponse.statut})")
    lecture = lire_bloc(reponse.html, etape.bloc)
    if not lecture.trouve:
        raise Infabricable(f"le bloc JSON « {etape.bloc} » n'est plus dans la page")
    chemin, elements = _chemin_de_la_liste(lecture.valeur, champs, None)
    avertissements: list[str] = []
    ecrits = _champs_json(elements, champs, avertissements)
    return _Plan(
        {"url": etape.adresse, "type": "liste"},
        hotes_du_site(etape.adresse),
        "liste",
        [etape.adresse],
        {
            "liste": {
                "url": motif_d_adresses([etape.adresse]),
                "enregistrements": [
                    {
                        "collection": collection,
                        "cle": _cle_de(champs, ecrits, _lignes_json(elements, champs, etape.adresse, 500)),
                        "json": {"bloc": etape.bloc, "elements": chemin},
                        "champs": ecrits,
                    }
                ],
            }
        },
        "auto",
        [(etape.adresse, reponse.html)],
        avertissements,
    )


def _page_de_fiche(
    adresses: list[str], champs: list[SpecChamp], collection: str, racines: list[Any], avertissements: list[str]
) -> tuple[dict[str, Any], dict[str, Repere | Vide]]:
    """Le type de page d'une fiche (un enregistrement par page) : champs cherchés sur toutes les pages modèles."""
    reperes = reperer([corps_de(r) for r in racines], champs, fiche=True)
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
    page, reperes = _page_de_fiche([a for a, _ in modeles], champs, collection, racines, avertissements)
    return _Plan(
        {"sitemap": etape.adresse, "type": "fiche"},
        hotes_du_site(etape.adresse),
        "fiche",
        [a for a, _ in modeles],
        {"fiche": page},
        "auto",
        modeles,
        avertissements,
        reperes,
    )


def _html(
    etape: Etape, champs: list[SpecChamp], collection: str, lire: Callable[[str], Reponse], n: list[int]
) -> _Plan:
    assert etape.adresse is not None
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
    blocs = blocs_repetes(racines[0])
    adresses = [a for a, _ in modeles]
    if not blocs:  # une page seule : un enregistrement par page
        page_seule, reperes = _page_de_fiche(adresses, champs, collection, racines, avertissements)
        return _Plan(
            {"url": etape.adresse, "type": "liste"},
            hotes_du_site(etape.adresse),
            "liste",
            adresses,
            {"liste": page_seule},
            "auto",
            modeles,
            avertissements,
            reperes,
        )
    selecteur = _selecteur_du_bloc(blocs)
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
                    champs, ecrits, _lignes_des_pages(reperes, list(zip(racines, adresses, strict=True)), fiche=False)
                ),
                "similaires": selecteur,
                "champs": ecrits,
            }
        ],
    }
    suivre = _regle_page_suivante(racines[0], modeles[0][0], avertissements)
    if suivre:
        page["suivre"] = [{"liens": suivre, "vers": "liste"}]
    return _Plan(
        {"url": etape.adresse, "type": "liste"},
        hotes_du_site(etape.adresse),
        "liste",
        adresses,
        {"liste": page},
        "auto",
        modeles,
        avertissements,
        reperes,
    )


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
            parent = a.getparent()  # `<li class="next"><a href=…>` : la classe est sur l'élément qui enveloppe le lien
            classes = (
                [c for c in (parent.get("class") or "").split() if _RE_CLASSE.fullmatch(c)]
                if parent is not None
                else []
            )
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
    seuils: dict[str, Any] | None = None,
) -> Fabrication:
    """La recette de la méthode retenue, relue sur son échantillon. Lève `Infabricable` avec la raison."""
    if etape.methode not in FABRIQUEES:
        raise Infabricable(_MOTIFS.get(etape.methode, f"la méthode {etape.methode} n'est pas fabriquée"))
    seuils = seuils if seuils is not None else charger_seuils()
    n = [0]
    m = etape.methode
    if m in (Methode.M1, Methode.M2):
        preparation = _api(etape, champs, collection, lire, n)
    elif m is Methode.M4:
        preparation = _json_embarque(etape, champs, collection, lire, n)
    elif m is Methode.M5:
        preparation = _sitemap(etape, champs, collection, lire, n)
    else:
        preparation = _html(etape, champs, collection, lire, n)
    hotes = list(dict.fromkeys([*hotes_du_site(adresse), *preparation.hotes]))
    brute = {
        "recette": 1,
        "nom": nom,
        "autorisation": autorisation,
        "moteur": preparation.moteur,
        "hotes": hotes,
        "depart": [preparation.depart],
        "pages": preparation.pages,
    }
    entete = (
        f"# Recette fabriquée par Wisp pour {adresse}\n"
        f"# Méthode retenue : {m} — {etape.raison}\n"
        "# À relire si tu veux ; rien à remplir. Format : docs/recettes.md.\n"
    )
    for repere in preparation.reperes.values():  # chaque champ HTML : où, avec quelle confiance, pourquoi
        entete += f"# Repérage : {repere.decrire()}\n"
    texte = entete + yaml.safe_dump(brute, allow_unicode=True, sort_keys=False, width=110)
    try:
        recette = lire_texte(texte, f"recette fabriquée ({nom})")
    except RecetteInvalide as erreur:
        raise Infabricable(f"la recette écrite est refusée par le contrôle de format : {erreur}") from erreur
    lignes: list[dict[str, Any]] = []
    for adresse_modele, corps in preparation.modeles:
        resultat = extraire(recette, corps, adresse_modele, preparation.type_page)
        lignes += [e.donnees for e in resultat.enregistrements]
    globale, par_champ, rejet = _juger(lignes, champs, seuils)
    if rejet is not None:
        raise Infabricable(f"la recette ne relit pas son échantillon ({len(lignes)} lignes) : {rejet}")
    avertissements = list(preparation.avertissements)
    return Fabrication(m, recette, texte, avertissements, n[0], globale, par_champ, preparation.reperes)
