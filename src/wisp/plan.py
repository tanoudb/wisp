"""Du profil d'un site au plan de méthodes (étape 2 de la conception, § 3).

Deux temps, sans état et sans accès réseau propre (l'accès est celui de l'appelant : `Acces`) :

1. `dresser_plan(profil)` : la liste **ordonnée** des méthodes d'acquisition possibles (M1 à M9), chacune avec la raison
   de son rang. Du moins cher au plus cher, en sautant ce que le profil exclut : M4 → M1/M2 → M3 → M5 → M6 → M9 → M7
   → M8. Un plan vide : le profil a dit d'arrêter (robots.txt, refus, redirection).
2. `essayer(plan, champs, acces)` : chaque méthode, dans l'ordre, sur un petit échantillon. La complétude (module
   `qualite`) juge : on garde la **première** méthode qui atteint le seuil ; sinon la meilleure, avec un avertissement.
   Le coût de l'essai est borné (pages, secondes) et écrit dans le journal.

Les seuils et les bornes sont lus dans `docs/essais/seuils-plan-<date>.json`, jamais écrits ici : on ne les change pas
après avoir vu un résultat, on écrit une version nouvelle du fichier.

Jamais de valeur inventée : un champ qu'une méthode ne sait pas lire reste vide (et pèse sur sa complétude). Un corps de
requête POST n'est rejoué que tel que le navigateur l'a relevé.
"""

from __future__ import annotations

import json
import re
import time
import unicodedata
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlsplit

from parsel import Selector

from .json_embarque import evaluer, lire_bloc
from .lexique import CONCEPTS, jeton, jetons
from .liste_fiches import adresses_de_fiches, blocs_et_lien, repartir
from .liste_fiches import lignes as lignes_deux_niveaux
from .marchands import (
    BLOCS_SCHEMA_ORG,
    Plateforme,
    champs_de,
    champs_schema,
    lignes_de_recette,
    liste_de_produits,
)
from .parcours import Reponse
from .profil import Profil, _bloc_utile, _pertinence, peu_de_texte
from .qualite import DOSSIER_SEUILS, SpecChamp, completude_globale, completude_par_champ
from .reperage import lignes_de_pages
from .sans_recette import lien_page_suivante
from .sitemap import Lecture, lire_sitemap


class Methode(StrEnum):
    M1 = "M1"
    M2 = "M2"
    M3 = "M3"
    M4 = "M4"
    M5 = "M5"
    M6 = "M6"
    M7 = "M7"
    M8 = "M8"
    M9 = "M9"


LIBELLES: dict[Methode, str] = {
    Methode.M1: "API GET du même hôte",
    Methode.M2: "API GET d'un sous-domaine du site",
    Methode.M3: "API POST JSON (corps relevé)",
    Methode.M4: "JSON embarqué dans la page",
    Methode.M5: "sitemap comme source d'adresses, puis les fiches",
    Methode.M6: "HTML servi en HTTP",
    Methode.M7: "HTML rendu par le navigateur",
    Methode.M8: "navigateur avec identité",
    Methode.M9: "liste puis fiches (HTML, deux niveaux)",
}


@dataclass(frozen=True)
class Etape:
    """Un rang du plan : la méthode, pourquoi ici, et ce qu'il faut pour la jouer (appel, chemin de liste, bloc…)."""

    rang: int
    methode: Methode
    raison: str
    adresse: str | None = None  # l'appel API, le sitemap, ou la page de départ
    liste: str | None = None  # chemin des éléments dans une réponse JSON (`results[*]`)
    corps: str | None = None  # POST : le corps relevé
    bloc: str | None = None  # M4 : la désignation du bloc JSON
    # M1, M2 : les en-têtes que le script de la page a ajoutés à l'appel (valeurs masquées à l'affichage)
    entetes: Any = field(default=None, repr=False)
    plateforme: Plateforme | None = None  # M1 : la plateforme marchande reconnue (Shopify, WooCommerce)


# ── Seuils ──────────────────────────────────────────────────────────────────────────────────────────


def charger_seuils(chemin: Path | str | None = None) -> dict[str, Any]:
    """Le fichier donné, sinon le plus récent `seuils-plan-<date>.json` de `docs/essais`."""
    if chemin is None:
        fichiers = sorted(DOSSIER_SEUILS.glob("seuils-plan-*.json"))
        if not fichiers:
            raise FileNotFoundError(f"aucun fichier seuils-plan-<date>.json dans {DOSSIER_SEUILS}")
        chemin = fichiers[-1]
    return json.loads(Path(chemin).read_text(encoding="utf-8"))


# ── Champs demandés ─────────────────────────────────────────────────────────────────────────────────

_TYPES = ("texte", "entier", "nombre", "lien", "duree_ms")


def lire_champs(texte: str) -> list[SpecChamp]:
    """`prix:nombre,ville,lien:lien,note:nombre?` : nom, type facultatif (texte par défaut), `?` pour un champ
    facultatif. Lève `ValueError` avec la raison."""
    champs: list[SpecChamp] = []
    for brut in (morceau.strip() for morceau in texte.split(",")):
        if not brut:
            continue
        obligatoire = not brut.endswith("?")
        nom, _, type_ = brut.rstrip("?").partition(":")
        type_ = type_ or "texte"
        if not re.fullmatch(r"[\w-]{1,60}", nom):
            raise ValueError(f"nom de champ simple attendu (prix, surface…), reçu « {nom} »")
        if type_ not in _TYPES:
            raise ValueError(f"type de champ inconnu « {type_} » (attendu : {', '.join(_TYPES)})")
        champs.append(SpecChamp(nom, type_, obligatoire))  # type: ignore[arg-type]
    if not champs:
        raise ValueError("aucun champ demandé")
    return champs


# ═══ 1. Le plan ═══════════════════════════════════════════════════════════════════════════════════════


def dresser_plan(profil: Profil, champs: tuple[str, ...] = ()) -> list[Etape]:
    """La liste ordonnée des méthodes que le profil permet, avec la raison de chaque rang. Aucune requête."""
    if profil.recommandation == "arret" or profil.page is None:
        return []
    plan: list[Etape] = []

    def ajouter(methode: Methode, raison: str, **reste: Any) -> None:
        plan.append(Etape(len(plan) + 1, methode, raison, **reste))

    if profil.api_adresse == profil.adresse and profil.api is not None and not profil.api.apres_clic:
        # L'adresse donnée répond directement du JSON : il n'y a pas de page, la seule méthode est de lire cet appel.
        r = profil.api.au_chargement[0]
        forme = f"{r.elements} éléments à {r.liste}" if r.liste else r.forme
        ajouter(
            Methode.M1,
            f"l'adresse répond directement du JSON : {r.adresse} ({forme})",
            adresse=profil.adresse,
            liste=r.liste,
        )
        return plan

    pf = profil.plateforme
    if pf is not None:
        ajouter(
            Methode.M1,
            f"{pf.preuve} : l'API documentée de la plateforme donne les produits sans lire une page de plus",
            adresse=pf.adresse,
            liste=pf.liste,
            plateforme=pf,
        )

    bloc = _bloc_utile(profil.json.blocs)
    if bloc is not None:
        ajouter(
            Methode.M4,
            f"la page porte un bloc JSON {bloc.bloc} ({bloc.forme}, {bloc.taille} caractères) : des champs propres, "
            "sans lire une page de plus",
            adresse=profil.adresse,
            bloc=bloc.bloc,
        )

    if profil.microdonnees:
        ajouter(
            Methode.M4,
            f"la page porte {profil.microdonnees} produit(s) en microdonnées schema.org (itemscope Product) : leurs "
            "champs sont documentés, sans repérage dans le HTML",
            adresse=profil.adresse,
            bloc="microdata",
        )

    reponses = [r for r in (*profil.api.au_chargement, *profil.api.apres_clic) if r.donnees] if profil.api else []
    gets = [r for r in reponses if r.methode.upper() == "GET"]
    for r in sorted(gets, key=lambda r: _pertinence(r, champs), reverse=True)[:2]:
        forme = f"{r.elements} éléments à {r.liste}" if r.liste else r.forme
        if r.sous_domaine:
            ajouter(
                Methode.M2,
                f"la page appelle l'API d'un sous-domaine du site : {r.adresse} ({forme})",
                adresse=r.adresse,
                liste=r.liste,
                entetes=r.entetes_requete,
            )
        else:
            ajouter(
                Methode.M1,
                f"la page appelle une API du même hôte : {r.adresse} ({forme})",
                adresse=r.adresse,
                liste=r.liste,
                entetes=r.entetes_requete,
            )
    posts = [r for r in reponses if r.methode.upper() == "POST" and r.corps_requete]
    for r in sorted(posts, key=lambda r: _pertinence(r, champs), reverse=True)[:1]:
        ajouter(
            Methode.M3,
            f"la page appelle une API en POST : {r.adresse} ; le corps relevé est rejoué tel quel, jamais inventé",
            adresse=r.adresse,
            liste=r.liste,
            corps=r.corps_requete,
        )

    js, page = profil.js, profil.page
    lisible = (
        page.verdict == "ok"
        and js is not None
        and not js.probable
        and js.racine_vide is None
        and not peu_de_texte(js)  # peu de texte et des scripts : la page se remplit sans doute par JavaScript
    )
    if lisible and profil.sitemap is not None and (profil.sitemap.adresses or profil.sitemap.locs):
        nombre = profil.sitemap.adresses or profil.sitemap.locs
        ajouter(
            Methode.M5,
            f"un sitemap annonce {nombre} adresses : la source d'adresses la plus économe pour revenir",
            adresse=profil.sitemap.adresse,
        )
    if lisible:
        ajouter(
            Methode.M6,
            f"le texte est lisible en HTTP ({js.texte_visible} caractères visibles) : pas de navigateur nécessaire",  # type: ignore[union-attr]
            adresse=profil.adresse,
        )
        ajouter(
            Methode.M9,
            "si les champs ne sont que dans les fiches : la liste donne les liens, puis chaque fiche est lue",
            adresse=profil.adresse,
        )
    # Un défi (vu en HTTP ou au rendu du profil, qui ne clique jamais) : M7 le passe par Chrome (clic de la case,
    # `--defis oui` par défaut), M8 avec identité suit.
    defi_navigateur = profil.comparaison is not None and profil.comparaison.verdict_navigateur == "defi"
    if not lisible:
        ajouter(
            Methode.M7,
            f"la page n'est pas lisible en HTTP ({profil.raison}) : le navigateur la rend",
            adresse=profil.adresse,
        )
    if page.verdict == "defi" or defi_navigateur:
        ajouter(
            Methode.M8,
            "la page est un défi : seul le navigateur avec identité peut la lire (l'escalade existante décide de "
            "la montée ; jamais de nouvelle résolution de défi)",
            adresse=profil.adresse,
        )
    return plan


def texte_du_plan(plan: list[Etape]) -> str:
    if not plan:
        return "Plan : aucune méthode (le profil dit d'arrêter)"
    return "\n".join(
        ["Plan de méthodes (du moins cher au plus cher) :"]
        + [f"  {e.rang}. {e.methode} {LIBELLES[e.methode]} — {e.raison}" for e in plan]
    )


# ═══ 2. L'essai sur échantillon ═══════════════════════════════════════════════════════════════════════


@dataclass(frozen=True)
class Acces:
    """Ce que l'essai peut demander au réseau (rythme, périmètre, robots.txt : ceux de l'appelant). Une méthode dont
    l'accès manque n'est pas essayée, et le journal le dit."""

    http: Callable[[str], Reponse]
    post: Callable[[str, str], Reponse] | None = None
    rendu: Callable[[str], Reponse] | None = None
    rendu_identite: Callable[[str], Reponse] | None = None
    # La page rendue après un chargement par lots (défilement, bouton) : (adresse, `chargement` de recette) → page
    rendu_charge: Callable[[str, dict[str, Any]], Reponse] | None = None
    # Une lecture avec des en-têtes (ceux que la page envoie avec ses appels de lots) : (adresse, en-têtes) → page
    lire_entetes: Callable[[str, dict[str, str]], Reponse] | None = None


def lectures_gardees_en_memoire(lire: Callable[[str], Reponse]) -> Callable[[str], Reponse]:
    """La même lecture, mais une adresse déjà lue avec succès (200) pendant la commande n'est pas redemandée au site :
    le profil, l'essai de chaque méthode et la fabrique de la recette relisent les mêmes pages. Rien n'est gardé
    après la commande (la récolte lit ses pages elle-même) ; une réponse d'erreur n'est jamais gardée."""
    lues: dict[str, Reponse] = {}

    def memoire(adresse: str) -> Reponse:
        if adresse in lues:
            return lues[adresse]
        reponse = lire(adresse)
        if reponse.statut == 200:
            lues[adresse] = reponse
        return reponse

    return memoire


def sous_garde(acces: Acces, permis: Callable[[str], bool]) -> Acces:
    """Le même accès, mais chaque adresse passe d'abord par `permis` (robots.txt) : refusée, elle lève `PermissionError`
    avant toute requête. L'essai lit des adresses que le profil n'a pas lues (fiches, sitemap, API) : il ne les lit
    qu'avec la permission du site."""

    def gardee(appel: Callable[..., Reponse] | None) -> Callable[..., Reponse] | None:
        if appel is None:
            return None

        def garde(adresse: str, *reste: str) -> Reponse:
            if not permis(adresse):
                raise PermissionError(f"robots.txt interdit {adresse}")
            return appel(adresse, *reste)

        return garde

    return Acces(
        gardee(acces.http),  # type: ignore[arg-type]
        gardee(acces.post),
        gardee(acces.rendu),
        gardee(acces.rendu_identite),
        gardee(acces.rendu_charge),
        gardee(acces.lire_entetes),
    )


class BorneAtteinte(Exception):
    def __init__(self, portee: str, message: str) -> None:
        super().__init__(message)
        self.portee = portee  # « méthode » ou « essai »


class _Mesure:
    """Les accès, comptés et bornés. Une adresse déjà lue pendant l'essai n'est pas relue (ni recomptée)."""

    def __init__(self, acces: Acces, bornes: dict[str, Any], horloge: Callable[[], float]) -> None:
        self._acces, self._bornes, self._horloge = acces, bornes, horloge
        self.pages_total, self.debut_total = 0, horloge()
        self.pages, self.debut = 0, horloge()
        self._memoire: dict[tuple[str, str, str], Reponse] = {}

    def commencer(self) -> None:
        self.pages, self.debut = 0, self._horloge()

    def secondes(self) -> float:
        return self._horloge() - self.debut

    def _appel(self, genre: str, adresse: str, corps: str, appel: Callable[[], Reponse]) -> Reponse:
        cle = (genre, adresse, corps)
        if cle in self._memoire:
            return self._memoire[cle]
        if (
            self.pages_total >= self._bornes["pages_total"]
            or self._horloge() - self.debut_total >= self._bornes["secondes_total"]
        ):
            raise BorneAtteinte("essai", "borne de l'essai atteinte (pages ou secondes au total)")
        if self.pages >= self._bornes["pages_par_methode"] or self.secondes() >= self._bornes["secondes_par_methode"]:
            raise BorneAtteinte("méthode", "borne de la méthode atteinte (pages ou secondes)")
        self.pages += 1
        self.pages_total += 1
        reponse = appel()
        self._memoire[cle] = reponse
        return reponse

    def http(self, adresse: str) -> Reponse:
        return self._appel("http", adresse, "", lambda: self._acces.http(adresse))

    def avec_entetes(self, adresse: str, entetes: dict[str, str]) -> Reponse:
        assert self._acces.lire_entetes is not None
        noms = ",".join(sorted(entetes))
        return self._appel("entetes", adresse, noms, lambda: self._acces.lire_entetes(adresse, entetes))  # type: ignore[misc]

    def peut_envoyer_des_entetes(self) -> bool:
        return self._acces.lire_entetes is not None

    def post(self, adresse: str, corps: str) -> Reponse:
        assert self._acces.post is not None
        return self._appel("post", adresse, corps, lambda: self._acces.post(adresse, corps))  # type: ignore[misc]

    def rendu(self, adresse: str) -> Reponse:
        assert self._acces.rendu is not None
        return self._appel("rendu", adresse, "", lambda: self._acces.rendu(adresse))  # type: ignore[misc]

    def rendu_identite(self, adresse: str) -> Reponse:
        assert self._acces.rendu_identite is not None
        return self._appel("identite", adresse, "", lambda: self._acces.rendu_identite(adresse))  # type: ignore[misc]


@dataclass
class ResultatMethode:
    rang: int
    methode: Methode
    statut: str  # retenue | rejetée | non essayée | impossible | échec
    motif: str = ""
    enregistrements: int = 0
    completude: float | None = None
    par_champ: dict[str, float] = field(default_factory=dict)
    pages: int = 0
    secondes: float = 0.0


@dataclass
class Essai:
    resultats: list[ResultatMethode]
    retenue: Methode | None
    avertissement: str | None
    pages: int
    secondes: float
    seuils: str
    enregistrements: list[dict[str, Any]] = field(default_factory=list)  # ceux de l'échantillon de la méthode retenue

    def journal(self) -> list[str]:
        """Une ligne par méthode : le résultat, la complétude par champ, le coût (pages, secondes)."""
        lignes = []
        for r in self.resultats:
            champs = "  ".join(f"{nom} {part:.0%}" for nom, part in r.par_champ.items())
            cout = f"{r.pages} page{'s' if r.pages > 1 else ''}, {r.secondes:.2f} s"
            if r.statut in ("retenue", "rejetée", "échec"):
                lignes.append(
                    f"{r.rang}. {r.methode} {LIBELLES[r.methode]} : {r.statut}"
                    f"{f' ({r.motif})' if r.motif else ''} — {r.enregistrements} enregistrements, {champs} — {cout}"
                )
            else:
                lignes.append(f"{r.rang}. {r.methode} {LIBELLES[r.methode]} : {r.statut} ({r.motif})")
        lignes.append(f"Essai : {self.pages} pages, {self.secondes:.2f} s au total")
        if self.avertissement:
            lignes.append(f"AVERTISSEMENT : {self.avertissement}")
        return lignes

    def en_dict(self) -> dict[str, Any]:
        return {
            "retenue": self.retenue.value if self.retenue else None,
            "avertissement": self.avertissement,
            "pages": self.pages,
            "secondes": round(self.secondes, 3),
            "seuils": self.seuils,
            "methodes": [
                {**r.__dict__, "methode": r.methode.value, "secondes": round(r.secondes, 3)} for r in self.resultats
            ],
        }


# ── Lecture des champs ──────────────────────────────────────────────────────────────────────────────

_SYNONYMES_LIEN = {"lien", "url", "href", "link", "permalien", "adresse"}
_RE_NOMBRE = re.compile(r"-?\d[\d\s  .,]*")


def _norm(texte: str) -> str:
    sans = unicodedata.normalize("NFKD", texte).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]", "", sans.lower())


def _lire_nombre(texte: str, type_: str) -> int | float | None:
    """`12 500 €` → 12500 ; `1 234,5` → 1234.5 ; `1.234` → 1234 (convention de `docs/recettes.md`). Illisible :
    None, jamais une valeur devinée."""
    trouve = _RE_NOMBRE.search(texte)
    if not trouve:
        return None
    brut = re.sub(r"[\s  ]", "", trouve.group()).rstrip(".,")
    if "," in brut:
        brut = brut.replace(".", "").replace(",", ".")
    elif re.fullmatch(r"-?\d{1,3}(\.\d{3})+", brut):
        brut = brut.replace(".", "")
    try:
        valeur = float(brut)
    except ValueError:
        return None
    return int(valeur) if valeur.is_integer() else valeur


def _typer(valeur: Any, champ: SpecChamp) -> Any:
    if champ.type in ("entier", "nombre", "duree_ms") and isinstance(valeur, str):
        nombre = _lire_nombre(valeur, champ.type)
        return nombre if nombre is not None else valeur
    return valeur


def _du_type(valeur: Any, type_: str) -> bool:
    """La valeur a-t-elle le type demandé ? Un booléen n'est jamais un nombre ni un texte ; un nombre peut s'écrire en
    texte (`"769 500 €"`) sans que ce soit le type préféré (voir `_cle_json`)."""
    if isinstance(valeur, bool) or valeur is None:
        return False
    if type_ in ("entier", "nombre", "duree_ms"):
        return isinstance(valeur, (int, float))
    return isinstance(valeur, str)


def _cle_json(champ: SpecChamp, cles: Any, exemples: list[dict[str, Any]] | None = None) -> str | None:
    """La clé JSON d'un champ, jamais devinée entre deux candidates. Dans l'ordre : l'égalité exacte avec le nom du
    champ, avec un synonyme de lien, puis avec un mot direct du concept (`price` pour `prix`) ; ensuite le repli
    par jetons (`priceNet`), où l'on écarte les jetons qui excluent le champ (`oldPrice`), les booléens et les clés dont
    les valeurs n'ont pas le type demandé (`exemples` : les premiers éléments), puis on exige une seule candidate.
    Sur l'API d'un site d'annonces, `price` gagne ainsi sur `priceHasDecreased`, `pricePerSquareMeter` et
    `priceWithoutFees`."""
    cles = list(cles)
    cible = _norm(champ.nom)
    for cle in cles:
        if _norm(str(cle)) == cible:
            return str(cle)
    if champ.type == "lien" or cible in _SYNONYMES_LIEN:
        for cle in cles:
            if _norm(str(cle)) in _SYNONYMES_LIEN:
                return str(cle)
    concept = CONCEPTS.get(champ.nom)  # le mot de l'autre langue (`text` pour `texte`) : un mot direct d'abord
    if concept is None:
        return None
    directs = {_norm(mot) for mot in concept.mots}
    trouvees = [str(cle) for cle in cles if _norm(str(cle)) in directs]  # `price`, `title` : le mot même du concept
    if not trouvees:  # le repli par jetons : `priceNet`, `product_title`
        voulus = {jeton(i) for i in concept.indices}
        ecartes = {jeton(c) for c in concept.contre}
        trouvees = [str(cle) for cle in cles if voulus & set(jetons(str(cle))) and not ecartes & set(jetons(str(cle)))]
        if (
            len(trouvees) > 1
        ):  # la clé qui porte le plus de jetons du concept est la plus précise (`first_publication_date`)
            points = {c: len(voulus & set(jetons(c))) for c in trouvees}
            meilleur = max(points.values())
            trouvees = [c for c in trouvees if points[c] == meilleur]
    if exemples:

        def valeurs(cle: str) -> list[Any]:
            return [e[cle] for e in exemples if cle in e and e[cle] is not None]

        sans_booleen = [c for c in trouvees if not any(isinstance(v, bool) for v in valeurs(c))]
        du_type = [c for c in sans_booleen if any(_du_type(v, champ.type) for v in valeurs(c))]
        trouvees = du_type or sans_booleen  # un nombre écrit en texte reste une candidate si rien n'est mieux typé
    return trouvees[0] if len(trouvees) == 1 else None


_SOUS_CLES = ("name", "nom", "title", "titre", "label", "value")  # l'objet qui porte le texte (`author.name`)


def chemin_json(champ: SpecChamp, element: dict[str, Any]) -> tuple[str, bool] | None:
    """Le chemin du champ dans un élément JSON (`prix`, `author.name`, `tags[*]`), et s'il rend une liste.
    Rien n'est deviné : la clé vient du nom du champ ou de son synonyme ; un objet n'est lu que par une sous-clé de
    texte connue, une liste que pour un champ qui en attend une (étiquettes)."""
    cle = _cle_json(champ, element.keys(), [element])
    if cle is None:
        return _chemin_dans_un_lieu(champ, element)
    valeur = element[cle]
    concept = CONCEPTS.get(champ.nom)
    if isinstance(valeur, dict):
        sous = [
            s for s in _SOUS_CLES if isinstance(valeur.get(s), (str, int, float)) and not isinstance(valeur[s], bool)
        ]
        return (f"{cle}.{sous[0]}", False) if sous and re.fullmatch(r"[^.\[\]\s]+", cle) else None
    if isinstance(valeur, list):
        if concept is not None and concept.plusieurs and all(isinstance(v, (str, int, float)) for v in valeur):
            return f"{cle}[*]", True
        if champ.type in ("entier", "nombre", "duree_ms") and valeur and re.fullmatch(r"[^.\[\]\s]+", cle):
            premier = valeur[0]  # un prix en liste (`[149]`) : le premier nombre
            if isinstance(premier, (int, float)) and not isinstance(premier, bool):
                return f"{cle}[0]", False
            if isinstance(premier, str) and _lire_nombre(premier, champ.type) is not None:
                return f"{cle}[0]", False
        return None
    return cle, False


def _chemin_dans_un_lieu(champ: SpecChamp, element: dict[str, Any]) -> tuple[str, bool] | None:
    """Le champ que l'élément ne porte pas à plat, cherché dans **un** objet que le lexique du champ désigne comme son
    lieu (`location.city` pour la ville : `location` est un mot proche de `ville`). Un seul objet, une seule sous-clé :
    deux candidates ne se départagent pas."""
    concept = CONCEPTS.get(champ.nom)
    if concept is None:
        return None
    lieux = {jeton(m) for m in concept.proches}
    trouves: list[str] = []
    for cle, sous in element.items():
        if not isinstance(sous, dict) or not re.fullmatch(r"[^.\[\]\s]+", str(cle)):
            continue
        if not lieux & set(jetons(str(cle))):
            continue
        sous_cle = _cle_json(champ, sous.keys(), [sous])
        valeur = sous.get(sous_cle) if sous_cle is not None else None
        if (
            sous_cle is not None
            and re.fullmatch(r"[^.\[\]\s]+", sous_cle)
            and isinstance(valeur, (str, int, float))
            and not isinstance(valeur, bool)
        ):
            trouves.append(f"{cle}.{sous_cle}")
    return (trouves[0], False) if len(trouves) == 1 else None


def _lignes_json(elements: list[Any], champs: list[SpecChamp], base: str, maximum: int) -> list[dict[str, Any]]:
    lignes = []
    chemins: dict[str, tuple[str, bool] | None] = {}
    dicts = [e for e in elements[:maximum] if isinstance(e, dict)]
    for champ in champs:
        chemins[champ.nom] = next((c for e in dicts[:3] if (c := chemin_json(champ, e)) is not None), None)
    for element in dicts:
        ligne: dict[str, Any] = {}
        for champ in champs:
            chemin = chemins[champ.nom]
            if chemin is None:
                ligne[champ.nom] = None
                continue
            try:
                trouvees = evaluer(element, chemin[0])
            except ValueError:
                trouvees = []
            if chemin[1]:
                ligne[champ.nom] = [str(v) for v in trouvees] or None
                continue
            valeur = trouvees[0] if trouvees else None
            if champ.type == "lien" and isinstance(valeur, str) and valeur.strip():
                valeur = urljoin(base, valeur.strip())
            ligne[champ.nom] = _typer(valeur, champ)
        lignes.append(ligne)
    return lignes


def _listes_de_dicts(valeur: Any, profondeur: int = 0) -> Iterator[list[dict[str, Any]]]:
    if profondeur > 6:
        return
    if isinstance(valeur, list):
        if any(isinstance(e, dict) for e in valeur):
            yield [e for e in valeur if isinstance(e, dict)]
            noeuds = [e["node"] for e in valeur if isinstance(e, dict) and isinstance(e.get("node"), dict)]
            if noeuds and len(noeuds) == len(valeur):
                yield noeuds  # une connexion GraphQL (`edges[*].node`) : les données sont dans les nœuds
        for e in valeur[:3]:
            yield from _listes_de_dicts(e, profondeur + 1)
    elif isinstance(valeur, dict):
        for v in valeur.values():
            yield from _listes_de_dicts(v, profondeur + 1)


def _meilleure_liste(valeur: Any, champs: list[SpecChamp]) -> list[Any]:
    """La liste d'objets du JSON qui porte le plus de champs demandés (puis la plus longue)."""
    meilleure: list[Any] = []
    score_max = (0, 0)
    for liste in _listes_de_dicts(valeur):
        # Un champ compte si un des trois premiers éléments le porte : à plat, imbriqué (`location.city`), en liste.
        score = (sum(any(chemin_json(c, e) is not None for e in liste[:3]) for c in champs), len(liste))
        if score[0] and score > score_max:
            meilleure, score_max = liste, score
    return meilleure


def _json_de(reponse: Reponse) -> Any:
    if reponse.statut is None or not 200 <= reponse.statut < 300:
        return None
    try:
        return json.loads(reponse.html)
    except ValueError:
        return None


def _meme_hote(adresse: str, base: str) -> bool:
    return (urlsplit(adresse).hostname or "") == (urlsplit(base).hostname or "")


def _racine(reponse: Reponse) -> Any | None:
    if reponse.statut is None or not 200 <= reponse.statut < 300 or not reponse.html.strip():
        return None
    racine = Selector(text=reponse.html).root
    return racine if hasattr(racine, "iter") else None  # une réponse JSON n'est pas une page HTML


def _lire_pages_liste(
    lire: Callable[[str], Reponse], depart: str, champs: list[SpecChamp], n: int, sortie: list[dict[str, Any]]
) -> None:
    """Les `n` premières pages d'une liste (suivant le lien « page suivante » du même hôte)."""
    courante: str | None = depart
    vues: set[str] = set()
    pages: list[tuple[Any, str]] = []
    while courante and courante not in vues and len(vues) < n:
        vues.add(courante)
        reponse = lire(courante)
        racine = _racine(reponse)
        if racine is None:
            break
        base = reponse.adresse_finale or courante
        pages.append((racine, base))
        suivante = lien_page_suivante(racine, base)
        courante = suivante if suivante and _meme_hote(suivante, depart) else None
    sortie.extend(lignes_de_pages(pages, champs)[0])


def _lire_fiches(
    lire: Callable[[str], Reponse], adresses: list[str], champs: list[SpecChamp], n: int, sortie: list[dict[str, Any]]
) -> None:
    pages: list[tuple[Any, str]] = []
    for adresse in adresses[:n]:
        reponse = lire(adresse)
        racine = _racine(reponse)
        if racine is not None:
            pages.append((racine, reponse.adresse_finale or adresse))
    sortie.extend(lignes_de_pages(pages, champs, fiche=True)[0])


# ── Les méthodes ────────────────────────────────────────────────────────────────────────────────────


def _api(
    etape: Etape, mesure: _Mesure, champs: list[SpecChamp], seuils: dict[str, Any], sortie: list[dict[str, Any]]
) -> None:
    assert etape.adresse is not None
    reponse = (
        mesure.post(etape.adresse, etape.corps or "") if etape.methode is Methode.M3 else mesure.http(etape.adresse)
    )
    valeur = _json_de(reponse)
    if etape.plateforme is not None:  # les champs que la plateforme documente, pas ceux que le repérage devinerait
        if valeur is not None:
            ecrits = champs_de(etape.plateforme, champs, [])
            sortie.extend(
                lignes_de_recette(
                    reponse.html,
                    etape.adresse,
                    bloc="reponse",
                    liste=etape.plateforme.liste,
                    dans=etape.plateforme.dans,
                    ecrits=ecrits,
                )[: seuils["echantillon"]["elements_api"]]
            )
        return
    if valeur is None and etape.entetes and etape.methode is not Methode.M3 and mesure.peut_envoyer_des_entetes():
        # L'appel est refusé tel quel : la page l'envoie avec des en-têtes de son script, la lecture les rejoue
        valeur = _json_de(mesure.avec_entetes(etape.adresse, etape.entetes.en_dict()))
    if valeur is None:
        return
    elements: list[Any] = []
    if etape.liste:
        try:
            elements = evaluer(valeur, etape.liste)
        except ValueError:
            elements = []
    if not elements:
        elements = _meilleure_liste(valeur, champs)
    sortie.extend(_lignes_json(elements, champs, etape.adresse, seuils["echantillon"]["elements_api"]))


def _json_embarque(
    etape: Etape, mesure: _Mesure, champs: list[SpecChamp], seuils: dict[str, Any], sortie: list[dict[str, Any]]
) -> None:
    assert etape.adresse is not None and etape.bloc is not None
    reponse = mesure.http(etape.adresse)
    if reponse.statut is None or not 200 <= reponse.statut < 300:
        return
    lecture = lire_bloc(reponse.html, etape.bloc)
    produits = liste_de_produits(lecture.valeur) if lecture.trouve and etape.bloc in BLOCS_SCHEMA_ORG else None
    if produits is not None:  # des `Product` schema.org : leurs champs documentés
        chemin, trouves = produits
        sortie.extend(
            lignes_de_recette(
                reponse.html,
                etape.adresse,
                bloc=etape.bloc,
                liste=chemin,
                dans=None,
                ecrits=champs_schema(trouves, champs, []),
            )[: seuils["echantillon"]["elements_api"]]
        )
        return
    if lecture.trouve:
        sortie.extend(
            _lignes_json(
                _meilleure_liste(lecture.valeur, champs), champs, etape.adresse, seuils["echantillon"]["elements_api"]
            )
        )


def _sitemap(etape: Etape, mesure: _Mesure, champs: list[SpecChamp], n: int, sortie: list[dict[str, Any]]) -> None:
    assert etape.adresse is not None
    hote = urlsplit(etape.adresse).hostname or ""

    def lecteur(adresse: str) -> Lecture:
        reponse = mesure.http(adresse)
        return Lecture(reponse.statut, reponse.html.encode("utf-8"))

    lu = lire_sitemap(etape.adresse, lecteur, {hote}, fichiers_max=2, adresses_max=200, adresses_total_max=200)
    adresses = [e.adresse for e in lu.entrees if _meme_hote(e.adresse, etape.adresse)]
    _lire_fiches(mesure.http, adresses, champs, n, sortie)


def _liste_puis_fiches(
    etape: Etape, mesure: _Mesure, champs: list[SpecChamp], n: int, sortie: list[dict[str, Any]]
) -> None:
    """M9 : les liens des fiches sont dans les blocs répétés de la liste ; `n` fiches sont lues, chaque champ est pris
    où le repérage est le plus sûr (la liste ou la fiche), et une ligne est rendue par fiche (`liste_fiches`)."""
    assert etape.adresse is not None
    reponse = mesure.http(etape.adresse)
    racine = _racine(reponse)
    if racine is None:
        return
    base = reponse.adresse_finale or etape.adresse
    blocs, lien = blocs_et_lien(racine)
    if lien is None:
        return
    adresses = [a for a in adresses_de_fiches(blocs, lien, base) if _meme_hote(a, etape.adresse)][:n]
    fiches: list[tuple[Any, str]] = []
    for adresse in adresses:
        page = mesure.http(adresse)
        racine_fiche = _racine(page)
        if racine_fiche is not None:
            fiches.append((racine_fiche, page.adresse_finale or adresse))
    if not fiches:
        return
    deux = repartir(champs, blocs, lien, [r for r, _ in fiches])
    sortie.extend(lignes_deux_niveaux(deux, [(racine, base)], fiches))


def _jouer(
    etape: Etape,
    mesure: _Mesure,
    acces: Acces,
    champs: list[SpecChamp],
    seuils: dict[str, Any],
    n: int,
    sortie: list[dict[str, Any]],
) -> None:
    m = etape.methode
    assert etape.adresse is not None
    if m in (Methode.M1, Methode.M2, Methode.M3):
        _api(etape, mesure, champs, seuils, sortie)
    elif m is Methode.M4:
        _json_embarque(etape, mesure, champs, seuils, sortie)
    elif m is Methode.M5:
        _sitemap(etape, mesure, champs, n, sortie)
    elif m is Methode.M6:
        _lire_pages_liste(mesure.http, etape.adresse, champs, n, sortie)
    elif m is Methode.M7:
        # Sans navigateur, la page servie est essayée : si ses lots sont des appels htmx, la fabrique les lit en HTTP
        # (`fabrique._lots_http`) ; sinon elle refuse la méthode (« ajoute --navigateur »).
        if acces.rendu is None:
            page = mesure.http(etape.adresse)
            if 'hx-get="' not in page.html:  # aucun lot htmx : sans navigateur, la page n'est pas lisible
                raise RuntimeError("pas de navigateur disponible (ajoute --navigateur)")
        _lire_pages_liste(mesure.http if acces.rendu is None else mesure.rendu, etape.adresse, champs, n, sortie)
    elif m is Methode.M8:
        _lire_pages_liste(mesure.rendu_identite, etape.adresse, champs, n, sortie)
    elif m is Methode.M9:
        _liste_puis_fiches(etape, mesure, champs, n, sortie)


_PAR_PAGES = (Methode.M5, Methode.M6, Methode.M7, Methode.M8, Methode.M9)


def _manque(etape: Etape, acces: Acces) -> str | None:
    if etape.methode is Methode.M3 and acces.post is None:
        return "le rejeu d'une requête POST n'est pas branché ici"
    if etape.methode is Methode.M7 and acces.rendu is None and acces.lire_entetes is None:
        return "pas de navigateur disponible (ajoute --navigateur)"
    if etape.methode is Methode.M8 and acces.rendu_identite is None:
        return "pas de navigateur à identité disponible"
    return None


def _juger(
    lignes: list[dict[str, Any]], champs: list[SpecChamp], seuils: dict[str, Any]
) -> tuple[float, dict[str, float], str | None]:
    """(complétude globale, par champ, motif de rejet ou None si la méthode passe le seuil)."""
    c = seuils["completude"]
    par_champ = completude_par_champ(lignes, champs)
    globale = completude_globale(lignes, champs)
    obligatoires = [champ for champ in champs if champ.obligatoire]
    pire = min(((par_champ[champ.nom], champ.nom) for champ in obligatoires), default=(0.0, ""))
    if not lignes:
        return globale, par_champ, "aucun enregistrement lu"
    if pire[0] < c["obligatoire_rejet"]:
        return globale, par_champ, f"{pire[1]} {pire[0]:.0%} : champ trop vide"
    if pire[0] < c["obligatoire_min"]:
        return globale, par_champ, f"{pire[1]} {pire[0]:.0%} sous {c['obligatoire_min']:.0%}"
    if globale < c["globale_min"]:
        return globale, par_champ, f"complétude {globale:.0%} sous {c['globale_min']:.0%}"
    return globale, par_champ, None


def essayer(
    plan: list[Etape],
    champs: list[SpecChamp],
    acces: Acces,
    *,
    seuils: dict[str, Any] | None = None,
    horloge: Callable[[], float] = time.perf_counter,
) -> Essai:
    """Joue le plan dans l'ordre, sur un échantillon. S'arrête à la première méthode qui passe le seuil ; sinon garde la
    meilleure (la moins chère à égalité) avec un avertissement. Un échantillon de moins de `enregistrements_min`
    enregistrements est élargi de `pages_en_plus` pages avant de juger (méthodes par pages seulement)."""
    seuils = seuils if seuils is not None else charger_seuils()
    ech = seuils["echantillon"]
    mesure = _Mesure(acces, seuils["bornes"], horloge)
    resultats: list[ResultatMethode] = []
    retenue: ResultatMethode | None = None
    meilleure: tuple[float, ResultatMethode, list[dict[str, Any]]] | None = None
    gardes: dict[Methode, list[dict[str, Any]]] = {}
    arret_essai = ""
    for etape in plan:
        resultat = ResultatMethode(etape.rang, etape.methode, "non essayée")
        resultats.append(resultat)
        if retenue is not None:
            resultat.motif = f"la méthode {retenue.rang} suffit"
            continue
        if arret_essai:
            resultat.motif = arret_essai
            continue
        manque = _manque(etape, acces)
        if manque:
            resultat.statut, resultat.motif = "impossible", manque
            continue
        mesure.commencer()
        lignes: list[dict[str, Any]] = []
        motif_borne = ""
        try:
            _jouer(etape, mesure, acces, champs, seuils, ech["pages"], lignes)
            if etape.methode in _PAR_PAGES and len(lignes) < ech["enregistrements_min"]:
                lignes = []
                _jouer(etape, mesure, acces, champs, seuils, ech["pages"] + ech["pages_en_plus"], lignes)
        except BorneAtteinte as borne:
            motif_borne = str(borne)
            if borne.portee == "essai":
                arret_essai = "borne de l'essai atteinte"
        except Exception as erreur:  # noqa: BLE001 — une méthode qui échoue ne casse pas l'essai : son motif est dit
            resultat.statut, resultat.motif = "échec", f"{type(erreur).__name__}: {str(erreur)[:100]}"
        resultat.pages, resultat.secondes = mesure.pages, mesure.secondes()
        if motif_borne and mesure.pages == 0:  # la borne a refusé la toute première page : rien n'a été essayé
            resultat.statut, resultat.motif = "non essayée", motif_borne
            continue
        if resultat.statut == "échec":
            resultat.par_champ = completude_par_champ([], champs)
            resultat.completude = 0.0
            continue
        globale, par_champ, rejet = _juger(lignes, champs, seuils)
        resultat.enregistrements, resultat.completude, resultat.par_champ = len(lignes), globale, par_champ
        resultat.statut = "rejetée" if rejet else "retenue"
        resultat.motif = "; ".join(m for m in (rejet or "", motif_borne) if m)
        gardes[etape.methode] = lignes
        if rejet is None:
            retenue = resultat
        elif meilleure is None or globale > meilleure[0]:
            meilleure = (globale, resultat, lignes)
    avertissement = None
    choisie = retenue
    lignes_choisies = gardes.get(retenue.methode, []) if retenue else []
    if retenue is None:
        if meilleure is not None and meilleure[0] > 0:
            choisie, lignes_choisies = meilleure[1], meilleure[2]
            choisie.statut = "retenue"
            choisie.motif = f"meilleure sans atteindre le seuil ({choisie.motif})"
            avertissement = (
                f"aucune méthode n'atteint le seuil : {choisie.methode} gardée avec {choisie.completude:.0%} de "
                "complétude ; les champs manquants resteront vides"
            )
        else:
            avertissement = "aucune méthode n'a donné d'enregistrement : rien à récolter avec ce plan"
    return Essai(
        resultats,
        choisie.methode if choisie else None,
        avertissement,
        mesure.pages_total,
        horloge() - mesure.debut_total,
        str(seuils.get("version", "")),
        lignes_choisies,
    )
