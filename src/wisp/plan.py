"""Du profil d'un site au plan de méthodes (étape 2 de la conception, § 3).

Deux temps, sans état et sans accès réseau propre (l'accès est celui de l'appelant : `Acces`) :

1. `dresser_plan(profil)` : la liste **ordonnée** des méthodes d'acquisition possibles (M1 à M9), chacune avec la raison
   de son rang. Du moins cher au plus cher, en sautant ce que le profil exclut : M4 → M1/M2 → M3 → M5 → M6 → M9 → M7
   → M8. Un plan vide : le profil a dit d'arrêter (robots.txt, refus, redirection).
2. `essayer(plan, champs, acces)` : chaque méthode, dans l'ordre, sur un petit échantillon. La complétude (module
   `qualite`) juge : on garde la **première** méthode qui atteint le seuil ; sinon la meilleure, avec un avertissement.
   Le coût de l'essai est borné (pages, secondes) et écrit dans le journal.

Les seuils et les bornes sont lus dans `docs/essais/seuils-plan-<date>.json` (dans la roue : `wisp/seuils/`), jamais
écrits ici : on ne les change pas après avoir vu un résultat, on écrit une version nouvelle du fichier.

Jamais de valeur inventée : un champ qu'une méthode ne sait pas lire reste vide (et pèse sur sa complétude). Un corps de
requête POST n'est rejoué que tel que le navigateur l'a relevé. Un POST **sans corps** (le navigateur n'a vu ni texte ni
octets envoyés : `corps_requete` vide) est rejoué sans corps (`corps=""`) : jamais l'objet vide `{}` (mesuré sur Viagogo
le 18/12 : un POST sans corps rend le JSON, l'objet vide `{}` envoyé en JSON rend la page HTML).
"""

from __future__ import annotations

import json
import re
import time
import unicodedata
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field, replace
from enum import StrEnum
from itertools import islice
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urldefrag, urljoin, urlsplit

from parsel import Selector

from . import pages_gardees
from .blocage import juger
from .fiches_structurees import NON_BIENS, Structure, noms_du_site
from .fiches_structurees import chercher as chercher_structure
from .fiches_structurees import lire as lire_structure
from .fiches_structurees import prefere as prefere_la_structure
from .hotes import hotes_du_site, meme_domaine
from .json_embarque import evaluer, lire_bloc, vide_dans_la_source
from .lexique import CONCEPTS, Concept, jeton, jetons
from .lien_fiche import (
    IDENTIFIANTS_MIN,
    Modele,
    cle_identifiant,
    est_document,
    lien_du_site,
    liens_exacts,
    modele_de_lien,
    page_porte_l_annonce,
    rendre,
)
from .liste_fiches import (
    LIEN,
    adresses_de_fiches,
    blocs_et_lien,
    echantillon_varie,
    motif_de_fiches,
    pourquoi_sans_lien,
    repartir,
)
from .liste_fiches import lignes as lignes_deux_niveaux
from .marchands import (
    BLOCS_SCHEMA_ORG,
    Plateforme,
    champs_de,
    champs_schema,
    lignes_de_recette,
    liste_de_produits,
)
from .multisource import PlanSources, ResultatSource, SourceDecl, executer, sources_retenues
from .parcours import Reponse
from .profil import Profil, _bloc_utile, _pertinence, lire_json, peu_de_texte
from .qualite import (
    CHAMPS_MEDIA,
    SpecChamp,
    _bon_type,
    _dans_le_perimetre,
    _vide,
    completude_globale,
    completude_par_champ,
    vides_dans_la_source,
)
from .recettes import chemin_et_parametres
from .reglages import message_sans_seuils, seuils
from .reperage import Repere, Vide, corps_de, lignes_de_pages, reperer
from .reperage import lire_bloc as lire_bloc_html
from .sans_recette import lien_page_suivante
from .sitemap import Lecture, lire_sitemap
from .sources import Fusion, Protection, recouper_entites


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
    Methode.M3: "API POST (corps relevé, ou sans corps)",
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
    corps: str | None = None  # POST : le corps relevé ; "" : le POST part sans corps
    bloc: str | None = None  # M4 : la désignation du bloc JSON
    # M1, M2, M3 : les en-têtes que le script de la page a ajoutés à l'appel (valeurs masquées à l'affichage)
    entetes: Any = field(default=None, repr=False)
    plateforme: Plateforme | None = None  # M1 : la plateforme marchande reconnue (Shopify, WooCommerce)
    depart: str | None = None  # la page de départ du profil : la page de liste, où lire les liens des fiches d'une API


# ── Seuils ──────────────────────────────────────────────────────────────────────────────────────────


def charger_seuils(chemin: Path | str | None = None) -> dict[str, Any]:
    """Le fichier donné, sinon le plus récent `seuils-plan-<date>.json` du dossier des seuils (`WISP_SEUILS`, sinon
    les seuils livrés avec le code — `<paquet>/seuils` d'une roue, sinon `<RACINE>/docs/essais` du dépôt ou du
    sous-module `vendor/wisp` —, sinon `<racine de travail>/docs/essais`)."""
    if chemin is None:
        dossier = seuils()
        fichiers = sorted(dossier.glob("seuils-plan-*.json"))
        if not fichiers:
            raise FileNotFoundError(message_sans_seuils("seuils-plan-<date>.json"))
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


_PARAMETRES_DE_RECHERCHE = {
    "text", "q", "query", "search", "s", "keyword", "keywords", "kw", "recherche", "terme", "term", "mot", "mots",
    "category", "categories", "categorie", "cat", "filter", "filters", "filtre",
}  # fmt: skip
_SEGMENTS_DE_RECHERCHE = {"search", "recherche", "recherches", "rechercher", "resultats", "results"}


def est_une_recherche(adresse: str) -> bool:
    """L'adresse est-elle celle d'une recherche ou d'une liste filtrée (`?text=`, `?q=`, `?category=`, `/recherche`) :
    les fiches d'un sitemap n'ont alors aucun rapport avec ce qui est demandé (M5 n'est jamais proposée)."""
    morceaux = urlsplit(adresse)
    if any(nom.lower() in _PARAMETRES_DE_RECHERCHE for nom, _ in parse_qsl(morceaux.query, keep_blank_values=False)):
        return True
    return any(segment.lower() in _SEGMENTS_DE_RECHERCHE for segment in morceaux.path.split("/"))


def dresser_plan(profil: Profil, champs: tuple[str, ...] = ()) -> list[Etape]:
    """La liste ordonnée des méthodes que le profil permet, avec la raison de chaque rang. Aucune requête."""
    if profil.recommandation == "arret" or profil.page is None:
        return []
    plan: list[Etape] = []

    def ajouter(methode: Methode, raison: str, **reste: Any) -> None:
        plan.append(Etape(len(plan) + 1, methode, raison, depart=profil.adresse, **reste))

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
    posts = [r for r in reponses if r.methode.upper() == "POST" and r.corps_requete is not None]
    for r in sorted(posts, key=lambda r: _pertinence(r, champs), reverse=True)[:1]:
        # `corps_requete` vide : le navigateur n'a vu aucun corps envoyé (Viagogo, 18/12) ; le POST est rejoué sans
        # corps, jamais avec l'objet vide `{}` (mesuré : `{}` en JSON rend la page HTML, sans corps rend le JSON).
        raison = (
            f"la page appelle une API en POST : {r.adresse} ; le corps relevé est rejoué tel quel, jamais inventé"
            if r.corps_requete
            else f"la page appelle une API en POST sans corps : {r.adresse} ; le POST sans corps est rejoué tel quel, "
            "jamais un corps inventé"
        )
        ajouter(
            Methode.M3, raison, adresse=r.adresse, liste=r.liste, corps=r.corps_requete,
            entetes=r.entetes_requete,
        )  # fmt: skip

    js, page = profil.js, profil.page
    lisible = (
        page.verdict == "ok"
        and js is not None
        and not js.probable
        and js.racine_vide is None
        and not peu_de_texte(js)  # peu de texte et des scripts : la page se remplit sans doute par JavaScript
    )
    if (
        lisible
        and profil.sitemap is not None
        and (profil.sitemap.adresses or profil.sitemap.locs)
        and not est_une_recherche(profil.adresse)  # les fiches du sitemap ne sont pas celles de la recherche
    ):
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
    # Une API en POST avec les en-têtes de recette (ceux que le script de la page ajoute à son appel) :
    # (adresse, corps, en-têtes) → réponse
    post_entetes: Callable[[str, str, dict[str, str]], Reponse] | None = None
    rendu: Callable[[str], Reponse] | None = None
    rendu_identite: Callable[[str], Reponse] | None = None
    # La page rendue après un chargement par lots (défilement, bouton) : (adresse, `chargement` de recette) → page
    rendu_charge: Callable[[str, dict[str, Any]], Reponse] | None = None
    # Une lecture avec des en-têtes (ceux que la page envoie avec ses appels de lots) : (adresse, en-têtes) → page
    lire_entetes: Callable[[str, dict[str, str]], Reponse] | None = None
    # Une fiche lue par le Chrome qui a passé le défi de la liste (mêmes cookies, même contexte) ; un défi sur la
    # fiche se passe comme sur la liste : seulement quand le profil a vu un défi (`cli.demande`, `acces_de_defi`).
    # Sans lui, rien ne change.
    rendu_fiche: Callable[[str], Reponse] | None = None
    # Pourquoi aucune fiche n'est lue par Chrome (`--defis non`) : dit dans le journal quand une fiche aurait servi
    pourquoi_sans_fiche: str = ""
    # La pause (minimum, maximum, en secondes) mise entre deux fiches lues par Chrome ; `None` : aucune (hôte local,
    # rejeu hors ligne : rien à ménager), et le journal le dit
    pause_fiches_s: tuple[float, float] | None = None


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
        http=gardee(acces.http),  # type: ignore[arg-type]
        post=gardee(acces.post),
        post_entetes=gardee(acces.post_entetes),
        rendu=gardee(acces.rendu),
        rendu_identite=gardee(acces.rendu_identite),
        rendu_charge=gardee(acces.rendu_charge),
        lire_entetes=gardee(acces.lire_entetes),
        rendu_fiche=gardee(acces.rendu_fiche),
        pourquoi_sans_fiche=acces.pourquoi_sans_fiche,
        pause_fiches_s=acces.pause_fiches_s,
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
        self._exclu = 0.0  # le temps des fiches lues par Chrome (lecture et pause), hors de l'horloge de la méthode
        self._memoire: dict[tuple[str, str, str], Reponse] = {}
        self.cause = ""  # l'étape où la méthode en cours a échoué (motif de rejet quand elle ne lit aucune ligne)

    def commencer(self) -> None:
        self.pages, self.debut = 0, self._horloge()
        self._exclu = 0.0
        self.cause = ""

    def dire(self, cause: str) -> None:
        """Note l'étape qui a échoué (une ligne). La première cause gagne : c'est la plus en amont."""
        if not self.cause:
            self.cause = " ".join(cause.split())[:300]

    def secondes(self) -> float:
        return self._horloge() - self.debut - self._exclu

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

    @property
    def a_un_rendu(self) -> bool:
        return self._acces.rendu is not None

    def peut_envoyer_des_entetes(self) -> bool:
        return self._acces.lire_entetes is not None

    def peut_envoyer_des_entetes_en_post(self) -> bool:
        return self._acces.post_entetes is not None

    def post(self, adresse: str, corps: str) -> Reponse:
        assert self._acces.post is not None
        return self._appel("post", adresse, corps, lambda: self._acces.post(adresse, corps))  # type: ignore[misc]

    def post_avec_entetes(self, adresse: str, corps: str, entetes: dict[str, str]) -> Reponse:
        """Un POST avec les en-têtes de recette (ceux que le script de la page ajoute à son appel) : même
        corps, mêmes en-têtes, une seule requête."""
        assert self._acces.post_entetes is not None
        noms = ",".join(sorted(entetes))
        return self._appel(
            "post-entetes",
            adresse,
            corps + "\n" + noms,
            lambda: self._acces.post_entetes(adresse, corps, entetes),  # type: ignore[misc]
        )

    def rendu(self, adresse: str) -> Reponse:
        assert self._acces.rendu is not None
        return self._appel("rendu", adresse, "", lambda: self._acces.rendu(adresse))  # type: ignore[misc]

    def fiche(self, adresse: str) -> Reponse:
        """Une fiche lue par le Chrome de la liste. La pause entre deux fiches fait partie de la lecture : ce temps
        n'est pas compté dans les secondes de la méthode (30 s), seulement dans celles de l'essai (120 s)."""
        assert self._acces.rendu_fiche is not None
        debut = self._horloge()
        try:
            return self._appel("fiche", adresse, "", lambda: self._acces.rendu_fiche(adresse))  # type: ignore[misc]
        finally:
            self._exclu += self._horloge() - debut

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
    # Les champs que la source laisse vides (clé présente, valeur vide) : comptés à part, jamais remplis
    vides_dans_la_source: dict[str, int] = field(default_factory=dict)
    pages: int = 0
    secondes: float = 0.0
    # M4 dont la liste ne suffit pas : les champs lus dans la fiche de chaque élément, et ce que la lecture des fiches a
    # donné (dit dans le motif)
    de_la_fiche: list[str] = field(default_factory=list)
    fiches: str = ""
    # M7 dont les annonces sont dans un bloc JSON de la page rendue (`__NEXT_DATA__`…) : le bloc, que la fabrique lira
    bloc_rendu: str | None = None
    # M9 : les lignes lues dans la liste seule, gardées avant la lecture des fiches (une fiche refusée ou en échec ne
    # les fait pas disparaître de l'essai)
    liste_lue: list[dict[str, Any]] = field(default_factory=list)
    # M4 : les hôtes exacts d'autres sous-domaines du site dont la fiche a été lue, après lecture de leur robots.txt ;
    # la recette les porte (la récolte garde les adresses de ces hôtes, et d'eux seuls)
    hotes_admis: list[str] = field(default_factory=list)
    # M7 puis M4 sur la page rendue : une fiche lue par Chrome est restée un défi ou un refus après le passage
    # habituel, la lecture s'est arrêtée là (« défi sur la fiche 3 (DataDome) non passé : aucune autre fiche ouverte »);
    # les fiches lues avant gardent leurs valeurs, les autres lignes ce que la liste a donné
    arret_fiche: str = ""


# Écrits dans `essai.json` seulement quand ils disent quelque chose (le fichier d'un essai sans eux ne change pas) ;
# la liste lue ne l'est que pour la méthode retenue ou en échec : celle d'une méthode simplement rejetée n'est pas la
# valeur que Wisp aurait rendue.
_CHAMPS_SI_REMPLIS = frozenset({"liste_lue", "hotes_admis", "vides_dans_la_source", "arret_fiche"})


def _ecrit(resultat: ResultatMethode, cle: str, valeur: Any) -> bool:
    if cle not in _CHAMPS_SI_REMPLIS:
        return True
    return bool(valeur) and not (cle == "liste_lue" and resultat.statut == "rejetée")


def _vides_en_texte(n: int) -> str:
    return f" ({n} vide{'s' if n > 1 else ''} dans la source)" if n else ""


@dataclass
class Essai:
    resultats: list[ResultatMethode]
    retenue: Methode | None
    avertissement: str | None
    pages: int
    secondes: float
    seuils: str
    enregistrements: list[dict[str, Any]] = field(default_factory=list)  # ceux de l'échantillon de la méthode retenue
    # Multi-source (`essayer(..., multi_source=True)`) : les sources qui passent le seuil (`rang-méthode`, dans l'ordre
    # du plan) et leurs enregistrements, pour `wisp.sources.recouper_entites`. Vides sans l'option.
    sources: list[str] = field(default_factory=list)
    par_source: dict[str, list[dict[str, Any]]] = field(default_factory=dict, repr=False)

    def journal(self) -> list[str]:
        """Une ligne par méthode : le résultat, la complétude par champ, le coût (pages, secondes)."""
        lignes = []
        for r in self.resultats:
            champs = "  ".join(
                f"{nom} {part:.0%}{_vides_en_texte(r.vides_dans_la_source.get(nom, 0))}"
                for nom, part in r.par_champ.items()
            )
            cout = f"{r.pages} page{'s' if r.pages > 1 else ''}, {r.secondes:.2f} s"
            if r.statut in ("retenue", "rejetée", "échec"):
                lignes.append(
                    f"{r.rang}. {r.methode} {LIBELLES[r.methode]} : {r.statut}"
                    f"{f' ({r.motif})' if r.motif else ''} — {r.enregistrements} enregistrements, {champs} — {cout}"
                )
            else:
                lignes.append(f"{r.rang}. {r.methode} {LIBELLES[r.methode]} : {r.statut} ({r.motif})")
        lignes.append(f"Essai : {self.pages} pages, {self.secondes:.2f} s au total")
        if self.sources:
            lignes.append(f"Sources retenues (multi-source) : {', '.join(self.sources)}")
        if self.avertissement:
            lignes.append(f"AVERTISSEMENT : {self.avertissement}")
        return lignes

    def recouper(self, cle: str) -> list[Fusion]:
        """Recoupe les lignes de chaque source retenue, entité par entité (`cle` : le champ qui les identifie, par
        exemple `lien`). Vide sans multi-source."""
        return recouper_entites(self.par_source, cle)

    def convergentes(self, cle: str) -> list[dict[str, Any]]:
        """Une ligne par entité, avec les seules valeurs convergentes (accord ou majorité de sources) ; un champ
        unique, divergent ou absent est écarté, jamais tranché au hasard. Une entité sans valeur sûre est omise."""
        lignes = []
        for fusion in self.recouper(cle):
            sures = {nom: c.valeur for nom, c in fusion.champs.items() if c.statut in ("accord", "majorite")}
            if sures:
                lignes.append({cle: fusion.cle, **sures})
        return lignes

    def divergences(self, cle: str) -> dict[str, list[str]]:
        """Par entité, les champs sur lesquels les sources retenues se contredisent (aucune valeur commune, ou une
        source dissidente face à la majorité). Vide sans multi-source ou quand les sources s'accordent."""
        trouvees: dict[str, list[str]] = {}
        for fusion in self.recouper(cle):
            noms = [nom for nom, c in fusion.champs.items() if c.statut == "divergence" or c.dissidents]
            if noms:
                trouvees[fusion.cle] = noms
        return trouvees

    def en_dict(self) -> dict[str, Any]:
        return {
            "retenue": self.retenue.value if self.retenue else None,
            "avertissement": self.avertissement,
            "pages": self.pages,
            "secondes": round(self.secondes, 3),
            "seuils": self.seuils,
            "methodes": [
                {
                    **{k: v for k, v in r.__dict__.items() if _ecrit(r, k, v)},
                    "methode": r.methode.value,
                    "secondes": round(r.secondes, 3),
                }
                for r in self.resultats
            ],
            **({"sources": self.sources} if self.sources else {}),  # absent sans multi-source : essai.json inchangé
        }


# ── Lecture des champs ──────────────────────────────────────────────────────────────────────────────

_SYNONYMES_LIEN = {"lien", "url", "href", "link", "permalien", "permalink"}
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


def _cle_json(champ: SpecChamp, cles: Any, exemples: list[dict[str, Any]] | None = None, base: str = "") -> str | None:
    """La clé JSON d'un champ (`_cle_json_brute`). Pour un lien, une clé dont les valeurs d'exemple ne sont pas des
    pages du site (un PDF de frais d'agence, une image, un autre hôte : `lien_du_site`) est écartée, et la suivante
    cherchée : jamais un faux lien. `base` : l'adresse de l'API, qui donne le site."""
    cles = list(cles)
    if champ.type != "lien" or champ.nom in CHAMPS_MEDIA or not exemples:  # une image est un fichier, pas une page
        return _cle_json_brute(champ, cles, exemples)
    while cles:
        cle = _cle_json_brute(champ, cles, exemples)
        if cle is None:
            return None
        valeurs = [e[cle] for e in exemples if cle in e and e[cle] not in (None, "")]
        if valeurs and all(lien_du_site(v, base) for v in valeurs):
            return cle
        cles = [c for c in cles if str(c) != cle]
    return None


def _adresse(valeur: Any) -> bool:
    """Une valeur écrite comme une adresse (`http…`, `www.`, `/…`) : ce n'est pas la valeur d'un champ `texte`
    (`cityUrl`, `venueUrl` de Viagogo, 18/12/2026 : la ville et le lieu restent vides, jamais une adresse)."""
    return isinstance(valeur, str) and valeur.strip().startswith(("http://", "https://", "www.", "/", "//"))


def _texte_humain(valeur: Any) -> bool:
    """Une valeur qui ressemble à un titre lisible par un humain : un texte court, ni adresse, ni code (tout en
    majuscules ou chiffres), ni nombre. Sert au repli par la forme quand le nom de la clé ne dit rien (`copy`)."""
    if not isinstance(valeur, str):
        return False
    s = valeur.strip()
    if len(s) < 2 or len(s) > 120:
        return False
    if _adresse(s):
        return False
    return any(c.islower() for c in s) or any(c in "éèêàâçùûîïôö" for c in s)


def _cle_json_brute(champ: SpecChamp, cles: Any, exemples: list[dict[str, Any]] | None = None) -> str | None:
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
    trouvees = _candidats_du_concept(champ, concept, [str(c) for c in cles], exemples)
    if not trouvees and exemples and champ.type == "texte":
        # Aucune clé par le nom : on cherche par la forme des valeurs — un texte lisible par un humain qui varie
        # d'un élément à l'autre (un titre), jamais un code, un nombre ni une adresse. Les clés que le concept
        # exclut restent écartées. Une seule clé, sinon rien.
        ecartes = {jeton(c) for c in concept.contre}

        def humains(cle: str) -> list[Any]:
            return [e[cle] for e in exemples if cle in e and _plein(e[cle])]

        candidates = [
            str(c)
            for c in cles
            if not (ecartes & set(jetons(str(c))))
            and len(humains(str(c))) >= 2
            and all(_texte_humain(v) for v in humains(str(c)))
            and len(set(humains(str(c)))) >= 2
        ]
        if len(candidates) == 1:
            return candidates[0]
    return trouvees[0] if len(trouvees) == 1 else None


def _candidats_du_concept(
    champ: SpecChamp, concept: Concept, cles: list[str], exemples: list[dict[str, Any]] | None = None
) -> list[str]:
    """Les clés candidates d'un champ par son concept : le mot direct (`price` pour `prix`, `title` pour `titre`),
    sinon les jetons de ses indices (`priceNet`), sans les jetons qui l'excluent (`oldPrice`) ; quand plusieurs clés
    en portent un, celle qui porte le plus de jetons du concept est la plus précise (`first_publication_date`).
    À égalité de jetons, un champ `texte` laisse de côté la clé qui porte un mot proche du concept, indice faible
    (`location` de `formattedVenueLocation` pour `lieu` : `venueName` reste seul, Viagogo, 18/12/2026).
    Avec `exemples` : une clé en booléen, vide ou dont les valeurs n'ont pas le type demandé est écartée (un nombre
    écrit en texte reste une candidate si rien n'est mieux typé), et une adresse (`http…`, `www.`, `/…`) n'est
    jamais la valeur d'un champ `texte` (`cityUrl`, `venueUrl` de Viagogo : la ville et le lieu restent vides)."""
    directs = {_norm(mot) for mot in concept.mots}
    trouvees = [c for c in cles if _norm(c) in directs]  # `price`, `title` : le mot même du concept
    par_jetons = not trouvees
    if par_jetons:  # le repli par jetons : `priceNet`, `product_title`
        voulus = {jeton(i) for i in concept.indices}
        ecartes = {jeton(c) for c in concept.contre}
        trouvees = [c for c in cles if voulus & set(jetons(c)) and not ecartes & set(jetons(c))]
        if len(trouvees) > 1:
            points = {c: len(voulus & set(jetons(c))) for c in trouvees}
            meilleur = max(points.values())
            trouvees = [c for c in trouvees if points[c] == meilleur]
    if exemples:

        def valeurs(cle: str) -> list[Any]:
            return [e[cle] for e in exemples if cle in e and _plein(e[cle])]

        # Un vide (`""`, un `null`) n'est pas une valeur du champ : une clé dont tous les exemples sont vides n'est
        # pas une candidate (`curfewTime`, `doorTime`, `showTime` de l'API Live Nation, 17/12/2026).
        trouvees = [c for c in trouvees if valeurs(c)]
        sans_booleen = [c for c in trouvees if not any(isinstance(v, bool) for v in valeurs(c))]
        du_type = [c for c in sans_booleen if any(_du_type(v, champ.type) for v in valeurs(c))]
        trouvees = du_type or sans_booleen  # un nombre écrit en texte reste une candidate si rien n'est mieux typé
        if champ.type == "texte":  # une adresse du site (`cityUrl`, `venueUrl`) n'est pas un texte
            trouvees = [c for c in trouvees if not all(_adresse(v) for v in valeurs(c))]
    # À égalité de jetons, une clé qui porte un mot proche du concept (indice faible : `location` de
    # `formattedVenueLocation` pour `lieu`, Viagogo 18/12/2026) n'est pas préférée à une clé qui n'en porte
    # pas (`venueName`) : on la laisse de côté quand il en reste d'autres.
    if par_jetons and champ.type == "texte" and len(trouvees) > 1:
        proches = {jeton(p) for p in concept.proches}
        sans_proche = [c for c in trouvees if not (proches & set(jetons(c)))]
        if sans_proche:
            trouvees = sans_proche
    return trouvees


def cause_non_lu_json(champ: SpecChamp, elements: list[dict[str, Any]]) -> str:
    """Pourquoi `chemin_json` ne lit pas le champ dans les éléments, dit en quelques mots (l'avertissement de la
    recette) : plusieurs clés du concept à égalité (l'API Live Nation, 17/12 : six clés de date), une clé dont la
    valeur ne se lit pas, ou aucune clé du concept (un indice faible seulement : `name` pour `titre`). Jamais un
    choix : le champ reste vide."""
    dicts = [e for e in elements[:3] if isinstance(e, dict)]
    if not dicts:
        return "aucun élément JSON où le lire"
    concept = CONCEPTS.get(champ.nom)
    if concept is None:
        return f"aucune clé de ce nom dans le JSON ({_forme_json(dicts[0])})"
    cles = [str(c) for c in dicts[0].keys()]
    trouvees = _candidats_du_concept(champ, concept, cles, dicts)
    if len(trouvees) > 1:
        noms = ", ".join(f"« {c} »" for c in trouvees[:3])
        reste = " …" if len(trouvees) > 3 else ""
        return f"{len(trouvees)} clés du concept à égalité ({noms}{reste}) : aucune n'est devinée"
    if len(trouvees) == 1:
        if champ.type == "lien":  # la clé est lue, mais ses valeurs ne sont pas des pages du site (`_cle_json`)
            return f"la clé « {trouvees[0]} » ne donne pas des pages du site : aucun lien"
        return f"la clé « {trouvees[0]} » porte un objet ou une liste, pas une valeur `{champ.type}`"
    proches = {jeton(p) for p in concept.proches}
    faibles = [
        c
        for c in cles
        if proches & set(jetons(c))
        and all(j in proches for j in jetons(c))  # le nom entier de la clé (`name`), pas `encodedName`
        and any(_plein(e.get(c)) and _du_type(e.get(c), champ.type) for e in dicts if c in e)
    ]
    mots = ", ".join(f"« {m} »" for m in concept.indices[:3])
    dit = f"aucune clé du concept dans le JSON ({mots}…)"
    if faibles:
        dit += f" ; indice faible seulement ({', '.join(f'« {c} »' for c in faibles[:2])})"
    return dit + " : rien n'est deviné"


_SOUS_CLES = (
    "value",
    "name",
    "nom",
    "title",
    "titre",
    "label",
)  # la valeur d'abord (`amount.value`), le texte ensuite (`author.name`)
_JETONS_CENTIMES = {"cents", "cent", "centimes", "centime", "minor"}  # `price_cents`, `priceInCents`, `amount_minor`


def en_centimes(chemin: str) -> bool:
    """Le chemin d'un nombre désigne-t-il une valeur en plus petite unité (`price_cents`) : à diviser par 100."""
    dernier = re.sub(r"\[[^\]]*\]", "", chemin).rsplit(".", 1)[-1]
    return bool(_JETONS_CENTIMES & set(jetons(dernier)))


def _cle_en_centimes(champ: SpecChamp, element: dict[str, Any], cle_arrondie: str | None) -> str | None:
    """La clé de l'objet qui porte le même nombre en centimes (`price_cents` à côté de `price` arrondi : 28646 pour
    287), s'il n'y en a qu'une et qu'elle redit la valeur déjà lue à l'unité près. `price[0]` est arrondi sur les
    annonces de professionnels : le prix exact est ce champ divisé par 100."""
    concept = CONCEPTS.get(champ.nom)
    if concept is None:
        return None
    voulus = {jeton(i) for i in concept.indices} | {_norm(m) for m in concept.mots}
    ecartes = {jeton(c) for c in concept.contre}
    candidates = []
    for cle, valeur in element.items():
        morceaux = set(jetons(str(cle)))
        if (
            isinstance(valeur, (int, float))
            and not isinstance(valeur, bool)
            and morceaux & _JETONS_CENTIMES
            and morceaux & voulus
            and not morceaux & ecartes
            and re.fullmatch(r"[^.\[\]\s]+", str(cle))
        ):
            candidates.append(str(cle))
    if len(candidates) != 1:
        return None
    if cle_arrondie is not None:
        arrondie = element[cle_arrondie]
        if isinstance(arrondie, list) and arrondie:
            arrondie = arrondie[0]
        if isinstance(arrondie, str):
            arrondie = _lire_nombre(arrondie, "nombre")
        if not isinstance(arrondie, (int, float)) or isinstance(arrondie, bool):
            return None
        if abs(arrondie - element[candidates[0]] / 100) > 1:  # pas le même prix : ce n'est pas lui
            return None
    return candidates[0]


def chemin_json(champ: SpecChamp, element: dict[str, Any], base: str = "") -> tuple[str, bool] | None:
    """Le chemin du champ dans un élément JSON (`prix`, `author.name`, `tags[*]`), et s'il rend une liste.
    Rien n'est deviné : la clé vient du nom du champ ou de son synonyme ; un objet n'est lu que par une sous-clé de
    texte connue, une liste que pour un champ qui en attend une (étiquettes)."""
    cle = _cle_json(champ, element.keys(), [element], base)
    if champ.type == "nombre":
        exacte = _cle_en_centimes(champ, element, cle)
        if exacte is not None:
            return exacte, False
    if cle is None:
        return _chemin_dans_un_lieu(champ, element) or _chemin_dans_une_liste(champ, element)
    valeur = element[cle]
    concept = CONCEPTS.get(champ.nom)
    if isinstance(valeur, dict):
        sous = [
            s for s in _SOUS_CLES if isinstance(valeur.get(s), (str, int, float)) and not isinstance(valeur[s], bool)
        ]
        if sous and re.fullmatch(r"[^.\[\]\s]+", cle):
            return f"{cle}.{sous[0]}", False
        # La valeur est un objet dont une sous-clé porte le champ, par son concept (`prices.currentPrice` pour le
        # prix, `meta.title` pour le titre) : on cherche la sous-clé par le nom du champ, pas seulement par les clés
        # de texte connues. Une seule sous-clé, sinon rien n'est deviné.
        if concept is not None:
            sous_cle = _cle_json(champ, valeur.keys(), [valeur])
            if sous_cle is not None and re.fullmatch(r"[^.\[\]\s]+", sous_cle):
                sous_valeur = valeur[sous_cle]
                if isinstance(sous_valeur, (str, int, float)) and not isinstance(sous_valeur, bool):
                    return f"{cle}.{sous_cle}", False
        return None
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


def _chemin_dans_une_liste(champ: SpecChamp, element: dict[str, Any]) -> tuple[str, bool] | None:
    """Le champ que l'élément ne porte ni à plat ni dans un objet « lieu », cherché dans les **listes d'objets** qu'il
    porte (`tickets[0].priceFrom` pour le prix : le premier élément de la liste porte la clé du champ par son nom ou
    son concept, et sa valeur est remplie). Une seule liste candidate, sinon rien : un `priceFrom` et un `priceTo` ne
    se départagent pas (le `priceTo`, écarté par le lexique, n'est pas le prix). Une liste de scalaires (des
    étiquettes, un prix en liste) n'est pas fouillée ici : c'est l'affaire de la clé à plat."""
    trouves: list[str] = []
    for cle, sous in element.items():
        if not isinstance(sous, list) or not sous or not isinstance(sous[0], dict):
            continue
        if not re.fullmatch(r"[^.\[\]\s]+", str(cle)):
            continue
        premier = sous[0]
        sous_cle = _cle_json(champ, premier.keys(), [premier])
        if sous_cle is None or not re.fullmatch(r"[^.\[\]\s]+", sous_cle):
            continue
        valeur = premier.get(sous_cle)
        if isinstance(valeur, (str, int, float)) and not isinstance(valeur, bool) and _plein(valeur):
            trouves.append(f"{cle}[0].{sous_cle}")
    return (trouves[0], False) if len(trouves) == 1 else None


def _chemin_dans_un_lieu(champ: SpecChamp, element: dict[str, Any]) -> tuple[str, bool] | None:
    """Le champ que l'élément ne porte pas à plat, cherché dans **un** objet que le lexique du champ désigne comme son
    lieu (`location.city` pour la ville : `location` est un mot proche de `ville`), puis dans un objet de ce lieu que
    le lexique désigne encore (`location.address.addressLocality` de Viagogo, 18/12/2026 : deux niveaux, pas plus).
    Un seul chemin, une seule sous-clé : deux candidates ne se départagent pas, et rien n'est deviné au-delà."""
    concept = CONCEPTS.get(champ.nom)
    if concept is None:
        return None
    lieux = {jeton(m) for m in concept.proches}
    trouves: list[str] = []

    def chercher(objet: dict[str, Any], prefixe: str, niveau: int) -> None:
        for cle, sous in objet.items():
            if not isinstance(sous, dict) or not re.fullmatch(r"[^.\[\]\s]+", str(cle)):
                continue
            if not lieux & set(jetons(str(cle))):
                continue
            chemin = f"{prefixe}{cle}"
            sous_cle = _cle_json(champ, sous.keys(), [sous])
            valeur = sous.get(sous_cle) if sous_cle is not None else None
            if (
                sous_cle is not None
                and re.fullmatch(r"[^.\[\]\s]+", sous_cle)
                and isinstance(valeur, (str, int, float))
                and not isinstance(valeur, bool)
            ):
                trouves.append(f"{chemin}.{sous_cle}")
            if niveau < 2:  # un niveau de plus seulement sous le lieu (`location.address.addressLocality`)
                chercher(sous, f"{chemin}.", niveau + 1)

    chercher(element, "", 1)
    return (trouves[0], False) if len(trouves) == 1 else None


def _chemins_json(
    dicts: list[dict[str, Any]], champs: list[SpecChamp], base: str = ""
) -> dict[str, tuple[str, bool] | None]:
    """Le chemin de chaque champ, pris dans les trois premiers éléments (le premier qui le porte). `base` : l'adresse
    de l'API, pour qu'un lien soit une page du même site (`_cle_json`)."""
    return {
        champ.nom: next((c for e in dicts[:3] if (c := chemin_json(champ, e, base)) is not None), None)
        for champ in champs
    }


def _ligne_json(
    element: dict[str, Any], champs: list[SpecChamp], chemins: dict[str, tuple[str, bool] | None], base: str
) -> dict[str, Any]:
    ligne: dict[str, Any] = {}
    vides: list[str] = []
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
        if champ.type == "nombre" and en_centimes(chemin[0]) and isinstance(valeur, (int, float)):
            valeur = round(valeur / 100, 6)  # le `diviseur: 100` de la recette
        ligne[champ.nom] = _typer(valeur, champ)
        if ligne[champ.nom] in (None, "") and vide_dans_la_source(element, chemin[0]):
            vides.append(champ.nom)  # la clé existe et la source la laisse vide (jamais une clé absente)
    if vides:
        ligne["_vide_dans_la_source"] = vides
    return ligne


def _lignes_json(elements: list[Any], champs: list[SpecChamp], base: str, maximum: int) -> list[dict[str, Any]]:
    dicts = [e for e in elements[:maximum] if isinstance(e, dict)]
    chemins = _chemins_json(dicts, champs, base)
    return [_ligne_json(element, champs, chemins, base) for element in dicts]


@dataclass(frozen=True)
class LienAppris:
    """Le lien de fiche construit depuis l'identifiant (`modele`), ou `None` et `raison` : le lien reste vide."""

    modele: Modele | None
    cle: str | None  # la clé JSON qui porte l'identifiant
    raison: str
    # Sans modèle commun : l'adresse exacte de chaque annonce, lue dans la page de liste (identifiant → adresse). Elle
    # remplit les lignes de l'essai ; une recette ne sait pas l'écrire (rien ne la construit depuis l'identifiant).
    liens: dict[str, str] = field(default_factory=dict)


def apprendre_le_lien(
    elements: list[Any],
    depart: str | None,
    base: str,
    lire: Callable[[str], Reponse],
    lire_rendu: Callable[[str], Reponse] | None = None,
    *,
    exacts_d_abord: bool = False,
) -> LienAppris:
    """Quand l'API ne donne aucun lien de fiche du site, le modèle d'adresse que porte la page de liste (`depart`) :
    ses `<a href>` qui contiennent les identifiants lus. Appris sur l'échantillon et vérifié (`modele_de_lien`) ;
    sinon le lien reste vide et la raison le dit : jamais un faux lien. `lire` : l'unique accès aux pages (une requête
    de plus pour la page de liste, et celles qui prouvent un modèle raccourci). `lire_rendu` : la page de liste rendue
    par Chrome, lue quand la page servie ne porte pas les liens (une coquille que JavaScript remplit). `exacts_d_abord`
    (l'essai) : quand les adresses diffèrent, celles de la page de liste sont lues une à une, sans requête de preuve ;
    la fabrique de la recette, elle, prouve un modèle raccourci."""
    dicts = [e for e in elements if isinstance(e, dict)]
    cle = cle_identifiant(dicts)
    if cle is None:
        return LienAppris(None, None, "aucune clé d'identifiant remplie et distincte dans l'échantillon")
    if not depart:
        return LienAppris(None, cle, "aucune page de liste où lire les liens des fiches")
    page = lire(depart)
    if page.statut is None or not 200 <= page.statut < 300:
        return LienAppris(None, cle, f"la page de liste ne répond pas ({_decrire(page)}) : aucun lien appris")

    class _SansPreuve(Exception):
        """Le modèle n'est pas commun à toutes les annonces : seule une requête de plus le prouverait."""

    par_identifiant = {str(d[cle]): d for d in dicts}

    def verifier(adresse: str, identifiant: str) -> bool:
        """Une fiche ne prouve le modèle que si sa page répond 2xx, n'est pas un défi et porte une valeur de l'annonce
        qui n'est pas dans l'adresse : un site à page unique répond la même coquille à n'importe quelle adresse."""
        if exacts_d_abord:
            raise _SansPreuve
        reponse = lire(adresse)
        if reponse.statut is None or not 200 <= reponse.statut < 300:
            return False
        if juger(reponse.statut, reponse.entetes, reponse.html).etat in ("defi", "bloque"):
            return False
        return page_porte_l_annonce(reponse.html, par_identifiant[identifiant], adresse)

    identifiants = list(par_identifiant)

    def modele_de(page_lue: Reponse) -> tuple[Modele | None, str]:
        try:
            return modele_de_lien(
                page_lue.html, page_lue.adresse_finale or depart, identifiants, verifier, elements=dicts, cle=cle
            )
        except _SansPreuve:
            return None, "les adresses de fiche diffèrent d'une annonce à l'autre"

    modele, raison = modele_de(page)
    if modele is None and lire_rendu is not None and not liens_exacts(page.html, depart, identifiants):
        rendue = lire_rendu(depart)
        if rendue.statut is not None and 200 <= rendue.statut < 300:
            page = rendue
            modele, raison = modele_de(page)
    if modele is None:
        liens = liens_exacts(page.html, page.adresse_finale or depart, identifiants)
        if exacts_d_abord and len(liens) >= IDENTIFIANTS_MIN:
            return LienAppris(
                None,
                cle,
                "les adresses de fiche diffèrent d'une annonce à l'autre : lues une à une dans la page de liste, sans "
                "modèle que la recette puisse écrire",
                liens,
            )
    return LienAppris(modele, cle, raison)


def appliquer_le_modele(lignes: list[dict[str, Any]], elements: list[Any], appris: LienAppris) -> list[str]:
    """Le lien de chaque ligne : le modèle appris avec l'identifiant de son élément (ligne et élément se suivent).
    Un modèle à correspondances laisse le lien vide quand l'annonce sort de ce qu'il connaît ; les alertes (une par
    cause, avec le nombre d'annonces) sont rendues."""
    if appris.cle is None:
        return []
    cle = appris.cle
    dicts = [e for e in elements if isinstance(e, dict)]
    alertes: dict[str, int] = {}
    for ligne, element in zip(lignes, dicts, strict=False):
        identifiant = str(element[cle])
        modele = appris.modele
        if modele is not None and (modele.tables or modele.surveille or "|" in modele.gabarit):
            ligne["lien"], dites = rendre(
                modele.gabarit,
                modele.tables,
                modele.surveille,
                lambda chemin, e=element: e.get(cle if chemin == "id" else chemin),
            )
            for dite in dites:
                alertes[dite] = alertes.get(dite, 0) + 1
        elif modele is not None:
            ligne["lien"] = modele.gabarit.replace("{id}", identifiant)
        elif identifiant in appris.liens:
            ligne["lien"] = appris.liens[identifiant]
    return [f"lien : {dite} ({nb} annonce(s))" for dite, nb in alertes.items()]


def listes_des_sections(sections: list[dict[str, Any]]) -> Iterator[tuple[str, list[dict[str, Any]]]]:
    """Les listes de dicts qu'une liste de **sections** porte sous une même clé (`buckets[*].events` : les 10
    sections portent leurs événements, 68 en tout). Une section est un conteneur : elle ne porte pas elle-même les
    champs des événements. Seule une clé portée par au moins deux sections compte (une seule section est déjà lue
    comme une liste à part par le parcours ordinaire) ; les clés à la forme simple seulement. Rend (clé, éléments
    réunis dans l'ordre des sections)."""
    cles: dict[str, list[dict[str, Any]]] = {}
    sections_par_cle: dict[str, int] = {}
    for section in sections:
        for cle, valeur in section.items():
            if not isinstance(cle, str) or not re.fullmatch(r"[^.\[\]\s]+", cle) or not isinstance(valeur, list):
                continue
            dicts = [e for e in valeur if isinstance(e, dict)]
            if not dicts:
                continue
            cles.setdefault(cle, []).extend(dicts)
            sections_par_cle[cle] = sections_par_cle.get(cle, 0) + 1
    for cle, dicts in cles.items():
        if sections_par_cle[cle] >= 2:
            yield cle, dicts


def _listes_de_dicts(valeur: Any, profondeur: int = 0) -> Iterator[list[dict[str, Any]]]:
    if profondeur > 6:
        return
    if isinstance(valeur, list):
        if any(isinstance(e, dict) for e in valeur):
            dicts = [e for e in valeur if isinstance(e, dict)]
            yield dicts
            for _cle, liste in listes_des_sections(dicts):
                yield liste  # une liste de sections (`buckets[*].events`) : tous ses événements ensemble
            noeuds = [e["node"] for e in valeur if isinstance(e, dict) and isinstance(e.get("node"), dict)]
            if noeuds and len(noeuds) == len(valeur):
                yield noeuds  # une connexion GraphQL (`edges[*].node`) : les données sont dans les nœuds
        for e in valeur[:3]:
            yield from _listes_de_dicts(e, profondeur + 1)
    elif isinstance(valeur, dict):
        for v in valeur.values():
            yield from _listes_de_dicts(v, profondeur + 1)


def _type_schema(objet: dict[str, Any]) -> str | None:
    """Le `@type` schema.org d'un objet, sans casse et sans le début d'adresse (`MusicEvent`) ; `None` s'il manque."""
    genre = objet.get("@type")
    genre = genre[0] if isinstance(genre, list) and genre else genre
    return genre.rsplit("/", 1)[-1].casefold() if isinstance(genre, str) and genre.strip() else None


def _liste_du_meme_type(liste: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Les éléments d'une liste qui sont tous du même type d'objet (`@type`) : un `WebSite`, une `Organization`
    ou un autre objet qui accompagne la fiche sans être le bien (`fiches_structurees.NON_BIENS`) est écarté —
    `[MusicEvent, WebSite, Organization]` (les trois scripts `ld+json` de Viagogo, 18/12/2026) rend
    `[MusicEvent]`. Sans `@type` dans la liste : elle est rendue telle quelle (une API sans données structurées,
    comme `__NEXT_DATA__`). Une liste qui mêle plusieurs types après cet écartement, ou qui n'a que des objets
    écartés, n'est pas une liste d'enregistrements : vide, rien n'est deviné."""
    types = [(e, t) for e in liste if (t := _type_schema(e))]
    if not types:
        return liste
    restants = [(e, t) for e, t in types if t not in NON_BIENS]
    if len({t for _, t in restants}) != 1:
        return []
    garde = restants[0][1]
    return [e for e, t in restants if t == garde]


def _meilleure_liste(valeur: Any, champs: list[SpecChamp]) -> list[Any]:
    """La liste d'objets du JSON qui porte le plus de champs demandés (puis la plus longue). Ses éléments sont
    d'abord ceux d'un même `@type` (`_liste_du_meme_type`) : les scripts `ld+json` d'un `MusicEvent`, d'un
    `WebSite` et d'une `Organization` ne font pas une liste de trois enregistrements, mais d'un seul."""
    meilleure: list[Any] = []
    score_max = (0, 0)
    for brute in _listes_de_dicts(valeur):
        liste = _liste_du_meme_type(brute)
        if not liste:
            continue
        # Un champ compte si un des trois premiers éléments le porte : à plat, imbriqué (`location.city`), en liste.
        score = (sum(any(chemin_json(c, e) is not None for e in liste[:3]) for c in champs), len(liste))
        if score[0] and score > score_max:
            meilleure, score_max = liste, score
    return meilleure


# ── Les fiches d'une liste lue dans un JSON embarqué ────────────────────────────────────────────────

# Objets du bloc d'une fiche examinés au plus : une page réelle porte des milliers de libellés d'interface avant
# l'objet de l'annonce (4 831 sur une fiche relevée le 05/12/2026), d'où une borne large plutôt qu'un premier tri.
CANDIDATS_FICHE_MAX = 20_000


@dataclass(frozen=True)
class FicheLue:
    """Une fiche de l'échantillon : le lien de la liste qui y mène (absolu, sans fragment : la clé qui rassemble la
    liste et la fiche), l'adresse où elle a été lue (après redirection), son bloc JSON, l'élément de la liste qui y mène
    et la page lue (pour relire la recette)."""

    lien: str
    adresse: str
    bloc: Any = field(repr=False)
    element: dict[str, Any] = field(repr=False)
    corps: str = field(default="", repr=False)


@dataclass(frozen=True)
class ObjetDeFiche:
    """L'objet du bloc de chaque fiche qui porte les champs que la liste n'a pas."""

    chemin: str  # dans le bloc (`props.pageProps.ad`) ; vide : le bloc entier
    champs: dict[str, tuple[str, bool]]  # champ lu dans la fiche → (chemin dans l'objet, liste ?)
    lien: str | None  # chemin, dans l'objet, du lien que la liste donne ; None : l'adresse de la fiche est ce lien


@dataclass
class FichesHtml:
    """Les fiches d'une liste JSON lues **en HTML** (aucun bloc JSON utile dans la fiche) : les données structurées
    (`structure`) d'abord, puis le repérage HTML (`reperes`) pour les champs qu'elles ne donnent pas. `lus` : champ →
    « structure » ou « html » ; `pages` : les fiches lues (`corps` = leur HTML)."""

    pages: list[FicheLue]
    structure: Structure | None
    reperes: dict[str, Any]
    lus: dict[str, str]
    raison: str = ""

    def dire(self) -> str:
        lus = ", ".join(f"{n} ({o})" for n, o in self.lus.items())
        return f"lu dans le HTML de la fiche : {lus} ({len(self.pages)} fiches lues)"


FICHES_HTML_MIN = 3  # « identique partout » et le repérage d'une fiche ne prouvent rien sur moins de fiches


def fiches_en_html(pages: list[FicheLue], manquants: list[SpecChamp]) -> FichesHtml:
    """Cherche les champs manquants dans le HTML des fiches lues, avec les sources de M9 : les données structurées
    (schema.org, microdonnées), puis le repérage HTML. La fiche doit redire le lien de la liste (son adresse)."""
    if len(pages) < FICHES_HTML_MIN:
        return FichesHtml(pages, None, {}, {})  # trop peu de fiches pour rien prouver : aucune lecture, rien à dire
    if any(f.adresse != f.lien for f in pages):
        return FichesHtml(
            pages, None, {}, {}, "la fiche ne redit pas le lien de la liste (redirigée) : pas de rassemblement"
        )
    htmls = [f.corps for f in pages]
    structure = chercher_structure(htmls, manquants, [f.adresse for f in pages])
    restants = [c for c in manquants if structure is None or c.nom not in structure.chemins]
    noms = noms_du_site([f.adresse for f in pages], htmls)
    racines = [corps_de(Selector(text=h).root) for h in htmls]
    reperes = reperer(racines, restants, fiche=True, noms_du_site=noms) if restants else {}
    lus = {n: "structure" for n in (structure.chemins if structure else {})}
    lus.update({n: "html" for n, r in reperes.items() if isinstance(r, Repere)})
    raison = ""
    if not lus:
        raison = "aucun champ manquant ne se lit dans le HTML des fiches : " + (
            _raisons_du_reperage(reperes) or "rien ne le donne"
        )
    return FichesHtml(pages, structure, reperes, lus, raison)


def _html_des_fiches(pages: list[FicheLue], manquants: list[SpecChamp]) -> FichesHtml | None:
    return fiches_en_html(pages, manquants) if pages else None


@dataclass
class Fiches:
    """Ce que les fiches d'une liste apportent : le chemin du lien dans les éléments de la liste, les fiches lues, et
    l'objet de leur bloc qui porte les champs manquants (`None` : `raison` dit pourquoi rien n'est pris). `manquees` :
    les éléments dont la fiche a été demandée sans se lire (statut, robots.txt, réseau, pas de bloc) ; la récolte les
    laisserait sans les champs de la fiche, l'essai les compte ainsi."""

    lien: str | None
    lues: list[FicheLue]
    objet: ObjetDeFiche | None
    raison: str = ""
    manquees: list[dict[str, Any]] = field(default_factory=list)
    hotes: list[str] = field(default_factory=list)  # les hôtes voisins admis (robots.txt lu), exacts
    html: FichesHtml | None = None  # sans objet JSON : les fiches lues en HTML (champs trouvés dans `html.lus`)
    essayees: int = 0  # les fiches demandées
    sans_reponse: int = 0  # celles qui n'ont eu aucune réponse (erreur, aucun statut) : pas un défi
    arret: str = ""  # une fiche a répondu par un défi ou un refus (`arret_sur_defi`) : aucune autre n'a été ouverte
    erreur: str = ""  # la première fiche sans réponse : ce qui l'a empêchée (type et début du message)

    def dire(self, bloc: str) -> str:
        assert self.objet is not None
        illisibles = f", {len(self.manquees)} illisibles" if self.manquees else ""
        return (
            f"lu dans la fiche : {', '.join(self.objet.champs)} ({len(self.lues)} fiches lues{illisibles}, objet "
            f"« {self.objet.chemin or 'bloc entier'} » du bloc {bloc})"
        )


def champs_a_completer(
    lignes: list[dict[str, Any]], champs: list[SpecChamp], seuils: dict[str, Any]
) -> list[SpecChamp]:
    """Les champs que la liste ne remplit pas assez (sous `obligatoire_min`) quand elle ne passe pas les seuils : ceux à
    chercher dans la fiche de chaque élément. Rien quand la liste suffit (aucune fiche n'est alors lue)."""
    if not lignes or _juger(lignes, champs, seuils)[2] is None:
        return []
    par_champ = completude_par_champ(lignes, champs)
    minimum = seuils["completude"]["obligatoire_min"]
    return [c for c in champs if c.nom != LIEN.nom and par_champ[c.nom] < minimum]


def _plein(valeur: Any) -> bool:
    if isinstance(valeur, str):
        return bool(valeur.strip())
    return valeur is not None and valeur != [] and valeur != {}


def _objets(valeur: Any, chemin: str = "", profondeur: int = 0) -> Iterator[tuple[str, dict[str, Any]]]:
    """Les objets d'un JSON avec leur chemin (`props.pageProps.ad`, `queries[0].state.data`), le bloc entier compris
    (chemin vide) ; les trois premiers éléments d'une liste seulement, comme `_listes_de_dicts`."""
    if profondeur > 8:
        return
    if isinstance(valeur, dict):
        yield chemin, valeur
        for cle, sous in valeur.items():
            if isinstance(cle, str) and re.fullmatch(r"[^.\[\]\s]+", cle):
                yield from _objets(sous, f"{chemin}.{cle}" if chemin else cle, profondeur + 1)
    elif isinstance(valeur, list):
        for rang, sous in enumerate(valeur[:3]):
            yield from _objets(sous, f"{chemin}[{rang}]", profondeur + 1)


def objet_a(valeur: Any, chemin: str) -> dict[str, Any] | None:
    """L'objet unique que le chemin désigne (le bloc entier pour un chemin vide), ou None."""
    if not chemin:
        return valeur if isinstance(valeur, dict) else None
    try:
        trouves = evaluer(valeur, chemin)
    except ValueError:
        return None
    return trouves[0] if len(trouves) == 1 and isinstance(trouves[0], dict) else None


def _rempli_dans(objet: dict[str, Any], champ: SpecChamp) -> tuple[str, bool] | None:
    """Le chemin du champ dans l'objet, s'il y a une valeur (un `body` vide ne compte pas)."""
    trouve = chemin_json(champ, objet)
    if trouve is None:
        return None
    try:
        return trouve if any(_plein(v) for v in evaluer(objet, trouve[0])) else None
    except ValueError:
        return None


def _texte_de(objet: dict[str, Any], chemin: str) -> str:
    """Les valeurs qu'un chemin désigne dans l'objet, en un texte comparable d'une fiche à l'autre."""
    try:
        return json.dumps(evaluer(objet, chemin), ensure_ascii=False, sort_keys=True, default=str)
    except ValueError:
        return ""


def _lien_dans(objet: dict[str, Any], base: str) -> tuple[str, str] | None:
    """(chemin, adresse absolue sans fragment) du lien que l'objet porte, ou None."""
    trouve = chemin_json(LIEN, objet)
    if trouve is None or trouve[1]:
        return None
    try:
        valeurs = evaluer(objet, trouve[0])
    except ValueError:
        return None
    valeur = valeurs[0] if valeurs else None
    if not isinstance(valeur, str) or not valeur.strip():
        return None
    return trouve[0], urldefrag(urljoin(base, valeur.strip()))[0]


def _identite(objet: dict[str, Any], fiche: FicheLue) -> int:
    """2 : l'objet redit le lien de la liste ; 1 : il porte l'identifiant de l'élément de la liste, sous la même clé
    (`list_id`, `id`) et avec la même valeur ; 0 : rien ne dit que c'est le même enregistrement."""
    lien = _lien_dans(objet, fiche.adresse)
    if lien is not None and lien[1] == fiche.lien:
        return 2
    for cle, valeur in fiche.element.items():
        if (
            "id" in jetons(str(cle))
            and isinstance(valeur, (int, str))
            and not isinstance(valeur, bool)
            and str(valeur).strip()
            and objet.get(cle) == valeur
        ):
            return 1
    return 0


def objet_des_fiches(fiches: list[FicheLue], manquants: list[SpecChamp]) -> ObjetDeFiche | str:
    """L'objet du bloc des fiches qui porte les champs manquants, au même chemin dans toutes : d'abord celui qui redit
    le lien de la liste (ou son identifiant), puis celui qui porte le plus de ces champs remplis, sommés sur les
    fiches. Deux objets à égalité ne se départagent pas. La clé qui rassemble la liste et la fiche est le lien que
    l'objet redit, sinon l'adresse de la fiche si c'est le lien de la liste. Rend la raison (un texte) quand rien n'est
    pris dans la fiche : rien n'est deviné."""
    noms = ", ".join(c.nom for c in manquants)
    scores: dict[str, list[int]] = {}
    valeurs: dict[str, list[tuple[str, ...]]] = {}
    for fiche in fiches:
        for chemin, objet in islice(_objets(fiche.bloc), CANDIDATS_FICHE_MAX):
            remplis = [t for c in manquants if (t := _rempli_dans(objet, c)) is not None]
            if remplis:
                score = scores.setdefault(chemin, [0, 0])
                score[0] += _identite(objet, fiche)
                score[1] += len(remplis)
                valeurs.setdefault(chemin, []).append(tuple(_texte_de(objet, t[0]) for t in remplis))
    # Un texte identique sur chaque fiche lue (deux au moins) est un libellé de la page (« Description »), pas une
    # valeur de l'enregistrement : cet objet n'est pas candidat.
    for chemin in [c for c, vus in valeurs.items() if len(vus) >= 2 and len(set(vus)) == 1]:
        del scores[chemin]
    if not scores:
        return f"aucun objet de leur bloc ne porte {noms} rempli"
    classes = sorted(scores.items(), key=lambda item: (item[1][0], item[1][1]), reverse=True)
    chemin, meilleur = classes[0]
    egaux = [c for c, s in classes if s == meilleur]
    if len(egaux) > 1:
        # Des objets emboîtés (un objet et celui qu'il contient) qui portent la même valeur : c'est la même donnée,
        # prise dans le plus profond. Deux objets qui ne sont pas l'un dans l'autre ne se départagent pas.
        profond = max(egaux, key=lambda c: c.count(".") + c.count("["))
        if all(c == profond or not c or profond.startswith((f"{c}.", f"{c}[")) for c in egaux):
            chemin = profond
        elif all(valeurs[c] == valeurs[chemin] for c in egaux):
            # La même annonce à deux chemins du bloc (la copie d'un état de page, d'une requête mise en cache) : les
            # mêmes textes sur chaque fiche lue, rien à deviner. Le chemin le plus court, sans indice de liste (un
            # rang change d'une page à l'autre), est le plus stable.
            chemin = min(egaux, key=lambda c: (c.count("["), len(c), c))
        else:
            autre = next(c for c in egaux if c != chemin)
            return f"deux objets de leur bloc portent {noms} à égalité (« {chemin} », « {autre} ») : rien n'est deviné"
    paires = [(f, o) for f in fiches if (o := objet_a(f.bloc, chemin)) is not None]
    champs: dict[str, tuple[str, bool]] = {}
    for champ in manquants:
        trouve = next((t for _, o in paires if (t := _rempli_dans(o, champ)) is not None), None)
        if trouve is not None and re.fullmatch(r"[^\s]+", trouve[0]):
            champs[champ.nom] = trouve
    if not champs:
        return f"aucun objet de leur bloc ne porte {noms} rempli"
    liens = [_lien_dans(o, f.adresse) for f, o in paires]
    chemins_du_lien = {lien[0] for lien in liens if lien is not None}
    if len(chemins_du_lien) == 1 and all(
        lien is not None and lien[1] == f.lien for lien, (f, _) in zip(liens, paires, strict=True)
    ):
        return ObjetDeFiche(chemin, champs, chemins_du_lien.pop())
    if all(f.adresse == f.lien for f, _ in paires):
        return ObjetDeFiche(chemin, champs, None)
    return (
        "la fiche ne redit pas le lien de la liste (ni dans son JSON, ni à son adresse) : la liste et la fiche ne se "
        "rassemblent pas"
    )


def lire_les_fiches(
    lire: Callable[[str], Reponse],
    bloc: str,
    elements: list[Any],
    base: str,
    manquants: list[SpecChamp],
    n: int,
    *,
    arret_sur_defi: bool = False,
) -> Fiches:
    """Les `n` premières fiches de la liste (le lien de chaque élément, sur l'hôte de la liste), lues par `lire`, et
    l'objet de leur bloc qui porte les champs manquants (`objet_des_fiches`). Une fiche qui ne se lit pas (statut,
    robots.txt, réseau) est sautée ; `BorneAtteinte` passe (l'essai juge ce qu'il a déjà). `arret_sur_defi` : une fiche
    qui répond encore par un défi, un refus ou une limite (`blocage.juger`) alors que `lire` a déjà passé ce qu'il sait
    passer arrête tout : aucune autre fiche n'est lue, `arret` le dit ; les fiches lues avant gardent leurs valeurs."""
    dicts = [e for e in elements if isinstance(e, dict)]
    chemin = next((t[0] for e in dicts[:3] if (t := chemin_json(LIEN, e)) is not None and not t[1]), None)
    if chemin is None:
        return Fiches(None, [], None, "les éléments de la liste ne portent pas de lien : aucune fiche à lire")
    lues: list[FicheLue] = []
    en_html: list[FicheLue] = []  # toute fiche lue (2xx), avec ou sans bloc JSON
    manquees: list[dict[str, Any]] = []
    essayees: set[str] = set()
    admis: list[str] = []
    refuses: dict[str, str] = {}
    sans_reponse = 0
    arret = ""
    erreur = ""
    for element in dicts:
        if len(essayees) >= n or arret:
            break
        try:
            valeurs = evaluer(element, chemin)
        except ValueError:
            continue
        valeur = valeurs[0] if valeurs else None
        if not isinstance(valeur, str) or not valeur.strip():
            continue
        adresse = urldefrag(urljoin(base, valeur.strip()))[0]
        if adresse in essayees or urlsplit(adresse).scheme not in ("http", "https"):
            continue
        hote = urlsplit(adresse).hostname or ""
        if not _meme_hote(adresse, base) and hote not in admis:
            # Un autre sous-domaine du même site (`ssl-api.` pour `world.`) : seulement cet hôte exact, après la
            # lecture de son robots.txt (jamais le domaine entier ; `a.co.uk` et `b.co.uk` ne sont pas le même site).
            if hote in refuses or est_document(adresse) or not meme_domaine(urlsplit(base).hostname or "", hote):
                continue
            try:
                lire(f"{urlsplit(adresse).scheme}://{hote}/robots.txt")
            except BorneAtteinte:
                raise
            except Exception as souci:  # noqa: BLE001 — refus, périmètre, réseau, page absente du rejeu : dit dans le motif
                refuses[hote] = f"robots.txt de {hote} non lu ({type(souci).__name__}: {str(souci)[:300]})"
                continue
            admis.append(hote)
        essayees.add(adresse)
        try:
            reponse = lire(adresse)
        except BorneAtteinte:
            raise
        except Exception as echec:  # noqa: BLE001 — robots.txt, périmètre, réseau : cette fiche ne se lit pas, la suivante peut-être
            manquees.append(element)
            sans_reponse += 1
            erreur = erreur or f"{type(echec).__name__}: {' '.join(str(echec).split())[:200]}"
            continue
        if reponse.statut is None:
            sans_reponse += 1
        if arret_sur_defi:
            verdict = juger(reponse.statut, reponse.entetes, reponse.html)
            if verdict.etat in ("defi", "bloque", "limite"):
                quel = nom_du_fournisseur(verdict.fournisseur) or f"refus, {verdict.motif}"
                arret = f"défi sur la fiche {len(essayees)} ({quel}) non passé : aucune autre fiche ouverte"
                manquees.append(element)  # cette ligne garde ce que la liste a donné
                break
        lisible = reponse.statut is not None and 200 <= reponse.statut < 300
        lecture = lire_bloc(reponse.html, bloc) if lisible else None
        finale = urldefrag(reponse.adresse_finale or adresse)[0]
        if lisible:
            en_html.append(FicheLue(adresse, finale, None, element, reponse.html))
        if lecture is None or not lecture.trouve:
            manquees.append(element)
            continue
        lues.append(FicheLue(adresse, finale, lecture.valeur, element, reponse.html))
    if not essayees:
        return Fiches(
            chemin, [], None, " ; ".join(["aucun lien de fiche sur l'hôte de la liste", *refuses.values()]), hotes=admis
        )
    if not lues:
        return Fiches(
            chemin,
            [],
            None,
            f"aucune des {len(essayees)} fiches essayées ne se lit avec un bloc {bloc}",
            manquees,
            admis,
            _html_des_fiches(en_html, manquants),
            len(essayees),
            sans_reponse,
            arret,
            erreur,
        )
    trouve = objet_des_fiches(lues, manquants)
    if isinstance(trouve, str):
        return Fiches(
            chemin, lues, None, trouve, manquees, admis, _html_des_fiches(en_html, manquants), len(essayees),
            sans_reponse, arret, erreur,
        )  # fmt: skip
    return Fiches(chemin, lues, trouve, "", manquees, admis, None, len(essayees), sans_reponse, arret, erreur)


def lignes_des_fiches(fiches: Fiches, elements: list[Any], champs: list[SpecChamp], base: str) -> list[dict[str, Any]]:
    """Les lignes que la recette à deux niveaux lirait sur l'échantillon : une par fiche demandée, les champs de la
    liste lus dans l'élément qui y mène, ceux de la fiche dans son objet (vides si la fiche ne s'est pas lue ou n'a pas
    l'objet)."""
    objet = fiches.objet
    assert objet is not None
    chemins = _chemins_json([e for e in elements if isinstance(e, dict)], champs, base)
    lignes = []
    illisibles = [FicheLue("", "", None, element) for element in fiches.manquees]
    for fiche in [*fiches.lues, *illisibles]:
        de_la_liste = _ligne_json(fiche.element, champs, chemins, base)
        dans_la_fiche = objet_a(fiche.bloc, objet.chemin) if fiche.bloc is not None else None
        ligne: dict[str, Any] = {}
        for champ in champs:
            if champ.nom not in objet.champs:
                ligne[champ.nom] = de_la_liste[champ.nom]
            elif dans_la_fiche is None:
                ligne[champ.nom] = None
            else:
                ligne[champ.nom] = _ligne_json(
                    dans_la_fiche, [champ], {champ.nom: objet.champs[champ.nom]}, fiche.adresse
                )[champ.nom]
        lignes.append(ligne)
    return lignes


def lignes_des_fiches_html(
    fiches: Fiches, elements: list[Any], champs: list[SpecChamp], base: str
) -> list[dict[str, Any]]:
    """Les lignes de la recette à deux niveaux quand la fiche se lit en HTML : une par fiche demandée, les champs de la
    liste lus dans l'élément qui y mène, ceux de la fiche dans ses données structurées puis par le repérage HTML (vides
    si la fiche ne s'est pas lue)."""
    html = fiches.html
    assert html is not None
    chemins = _chemins_json([e for e in elements if isinstance(e, dict)], champs, base)
    specs = {c.nom: c for c in champs}
    lignes = []
    vues = {id(f.element) for f in html.pages}
    illisibles = [FicheLue("", "", None, e) for e in fiches.manquees if id(e) not in vues]
    for fiche in [*html.pages, *illisibles]:
        ligne = dict(_ligne_json(fiche.element, champs, chemins, base))
        if fiche.corps:
            lus_structure = lire_structure(fiche.corps, html.structure) if html.structure else {}
            corps = corps_de(Selector(text=fiche.corps).root) if html.reperes else None
            for nom, origine in html.lus.items():
                if origine == "structure":
                    ligne[nom] = _typer(lus_structure.get(nom), specs[nom])
                else:
                    ligne[nom] = lire_bloc_html(corps, html.reperes[nom], fiche.adresse)
        else:
            for nom in html.lus:
                ligne[nom] = None
        lignes.append(ligne)
    return lignes


def _json_de(reponse: Reponse) -> Any:
    if reponse.statut is None or not 200 <= reponse.statut < 300:
        return None
    try:
        return json.loads(reponse.html)
    except ValueError:
        return None


def _meme_hote(adresse: str, base: str) -> bool:
    return (urlsplit(adresse).hostname or "") == (urlsplit(base).hostname or "")


def _decrire(reponse: Reponse) -> str:
    """Une réponse en quelques mots, pour un motif : statut, type, taille (jamais le corps ni un en-tête)."""
    type_contenu = reponse.entetes.get("content-type", "").split(";")[0].strip() or "type inconnu"
    return f"statut {reponse.statut}, {type_contenu}, {len(reponse.html)} o"


def _forme_json(valeur: Any) -> str:
    if isinstance(valeur, list):
        return f"tableau de {len(valeur)} éléments"
    if isinstance(valeur, dict):
        cles = ", ".join(list(valeur)[:6])
        return f"objet de clés {cles}" if cles else "objet vide"
    return type(valeur).__name__


def _raisons_du_reperage(reperes: dict[str, Any]) -> str:
    """Les raisons dites par le repérage pour les champs qu'il n'a pas lus (`Vide`), en une phrase."""
    raisons = [f"{nom} : {r.raison}" for nom, r in reperes.items() if hasattr(r, "raison")]
    return " ; ".join(raisons[:3])


def _racine(reponse: Reponse) -> Any | None:
    if reponse.statut is None or not 200 <= reponse.statut < 300 or not reponse.html.strip():
        return None
    racine = Selector(text=reponse.html).root
    return racine if hasattr(racine, "iter") else None  # une réponse JSON n'est pas une page HTML


def _lire_pages_liste(
    lire: Callable[[str], Reponse],
    depart: str,
    champs: list[SpecChamp],
    n: int,
    sortie: list[dict[str, Any]],
    mesure: _Mesure | None = None,
) -> None:
    """Les `n` premières pages d'une liste (suivant le lien « page suivante » du même hôte). `mesure` : où dire
    l'étape qui a échoué (page illisible, liste non repérée)."""
    courante: str | None = depart
    vues: set[str] = set()
    pages: list[tuple[Any, str]] = []
    while courante and courante not in vues and len(vues) < n:
        vues.add(courante)
        reponse = lire(courante)
        racine = _racine(reponse)
        if racine is None:
            if mesure is not None and not pages:
                mesure.dire(f"page {courante} illisible ({_decrire(reponse)})")
            break
        base = reponse.adresse_finale or courante
        pages.append((racine, base))
        suivante = lien_page_suivante(racine, base)
        courante = suivante if suivante and _meme_hote(suivante, depart) else None
    lignes, reperes, fiche = lignes_de_pages(pages, champs)
    if mesure is not None and pages:
        if fiche:
            mesure.dire(
                "aucune liste repérée (aucun bloc répété dans la page, lue comme une fiche)"
                + (f" ; {_raisons_du_reperage(reperes)}" if _raisons_du_reperage(reperes) else "")
            )
        elif _raisons_du_reperage(reperes):
            mesure.dire(f"champs non repérés dans la liste : {_raisons_du_reperage(reperes)}")
    sortie.extend(lignes)


def _lire_fiches(
    lire: Callable[[str], Reponse],
    adresses: list[str],
    champs: list[SpecChamp],
    n: int,
    sortie: list[dict[str, Any]],
    mesure: _Mesure | None = None,
    resultat: ResultatMethode | None = None,
) -> None:
    pages: list[tuple[Any, str]] = []
    htmls: list[str] = []
    statuts: list[str] = []
    for adresse in adresses[:n]:
        reponse = lire(adresse)
        racine = _racine(reponse)
        if racine is not None:
            pages.append((racine, reponse.adresse_finale or adresse))
            htmls.append(reponse.html)
        else:
            statuts.append(str(reponse.statut))
    if mesure is not None and not pages and adresses:
        mesure.dire(
            f"aucune fiche lisible sur {len(adresses[:n])} adresses lues (statuts {', '.join(sorted(set(statuts)))})"
        )
    lignes, reperes, _ = lignes_de_pages(
        pages, champs, fiche=True, noms_du_site=noms_du_site([b for _, b in pages], htmls)
    )
    structure = chercher_structure(htmls, champs, [base for _, base in pages])
    if prefere_la_structure(structure):
        assert structure is not None
        lignes = lignes_structurees(
            structure, [(h, b) for h, (_, b) in zip(htmls, pages, strict=True)], champs, reperes
        )
        # Les champs que ni la structure ni le repérage HTML ne lisent : leur cause est dite (date ambiguë, prix
        # absent du HTML : une fiche de billetweb, 17/12) — jamais un champ vide sans raison.
        raisons = _raisons_du_reperage(
            {nom: r for nom, r in reperes.items() if nom not in structure.chemins and isinstance(r, Vide)}
        )
        if resultat is not None:
            resultat.fiches = structure.decrire() + (f" ; champs non lus : {raisons}" if raisons else "")
        elif mesure is not None and pages and raisons:
            mesure.dire(f"champs non lus dans les fiches : {raisons}")
        sortie.extend(lignes)
        return
    if mesure is not None and pages and _raisons_du_reperage(reperes):
        mesure.dire(f"champs non repérés dans les fiches : {_raisons_du_reperage(reperes)}")
    sortie.extend(lignes)


def lignes_structurees(
    structure: Structure,
    fiches: list[tuple[str, str]],
    champs: list[SpecChamp],
    reperes: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Une ligne par fiche `(html, adresse)` : chaque champ que la structure donne est lu dans ses données structurées,
    les autres par le repérage HTML (`reperes`, quand il en a trouvé un) ; le lien est l'adresse de la fiche, un champ
    que ni l'un ni l'autre ne donne reste vide."""
    lignes = []
    for html, base in fiches:
        lues = lire_structure(html, structure)
        corps = corps_de(Selector(text=html).root) if reperes else None
        ligne: dict[str, Any] = {}
        for champ in champs:
            if champ.nom == "lien" and champ.type == "lien":
                ligne["lien"] = urldefrag(base)[0]
            elif champ.nom in structure.chemins or not reperes or not isinstance(reperes.get(champ.nom), Repere):
                ligne[champ.nom] = _typer(lues.get(champ.nom), champ)
            else:
                ligne[champ.nom] = lire_bloc_html(corps, reperes[champ.nom], base)
        lignes.append(ligne)
    return lignes


# ── Les méthodes ────────────────────────────────────────────────────────────────────────────────────


def _api(
    etape: Etape,
    mesure: _Mesure,
    champs: list[SpecChamp],
    seuils: dict[str, Any],
    sortie: list[dict[str, Any]],
    resultat: ResultatMethode | None = None,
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
            if not sortie:
                mesure.dire(f"la plateforme répond ({_forme_json(valeur)}) mais sa liste d'éléments est vide")
        else:
            mesure.dire(_cause_sans_json(reponse))
        return
    if valeur is None and etape.entetes:
        if etape.methode is Methode.M3:
            if mesure.peut_envoyer_des_entetes_en_post():
                # Le POST est refusé tel quel : la page l'envoie avec des en-têtes de son script, l'essai les rejoue
                reponse = mesure.post_avec_entetes(etape.adresse, etape.corps or "", etape.entetes.en_dict())
                valeur = _json_de(reponse)
        elif mesure.peut_envoyer_des_entetes():
            # L'appel est refusé tel quel : la page l'envoie avec des en-têtes de son script, la lecture les rejoue
            reponse = mesure.avec_entetes(etape.adresse, etape.entetes.en_dict())
            valeur = _json_de(reponse)
    if valeur is None:
        mesure.dire(_cause_sans_json(reponse))
        return
    elements: list[Any] = []
    if etape.liste:
        try:
            elements = evaluer(valeur, etape.liste)
        except ValueError:
            elements = []
    if not elements:
        elements = _meilleure_liste(valeur, champs)
    if not elements:
        sans_liste = not any(True for _ in _listes_de_dicts(valeur))
        mesure.dire(
            f"aucune liste d'objets dans le JSON ({_forme_json(valeur)})"
            if sans_liste
            else f"aucune liste du JSON ne porte un champ demandé ({_forme_json(valeur)})"
        )
    maximum = seuils["echantillon"]["elements_api"]
    lignes = _lignes_json(elements, champs, etape.adresse, maximum)
    _lien_des_fiches(etape, mesure, champs, elements[:maximum], lignes)
    if resultat is not None:
        resultat.liste_lue = [dict(ligne) for ligne in lignes]
    sortie.extend(lignes)


def _lien_des_fiches(
    etape: Etape, mesure: _Mesure, champs: list[SpecChamp], elements: list[Any], lignes: list[dict[str, Any]]
) -> None:
    """Un lien demandé que l'API ne donne pas (ou pas pour toutes les annonces) : construit depuis l'identifiant avec le
    modèle de la page de liste, vérifié (`apprendre_le_lien`). Sans modèle sûr le lien reste vide, la cause est dite."""
    if not any(c.type == "lien" and c.nom == "lien" for c in champs) or not lignes:
        return
    if all(ligne.get("lien") not in (None, "") for ligne in lignes):
        return  # l'API donne un vrai lien de fiche
    appris = apprendre_le_lien(
        elements,
        etape.depart,
        etape.adresse or "",
        mesure.http,
        mesure.rendu if mesure.a_un_rendu else None,
        exacts_d_abord=True,
    )
    if appris.modele is None and not appris.liens:
        mesure.dire(f"lien : l'API ne donne aucun lien de fiche du site et {appris.raison}")
        return
    for alerte in appliquer_le_modele(lignes, elements, appris):
        mesure.dire(alerte)


def _cause_sans_json(reponse: Reponse) -> str:
    if reponse.statut is None or not 200 <= reponse.statut < 300:
        return f"l'appel a répondu {_decrire(reponse)} : aucune donnée"
    return f"la réponse n'est pas du JSON lisible ({_decrire(reponse)})"


def _json_embarque(
    etape: Etape,
    mesure: _Mesure,
    champs: list[SpecChamp],
    seuils: dict[str, Any],
    sortie: list[dict[str, Any]],
    resultat: ResultatMethode | None = None,
) -> None:
    """M4 : les éléments du bloc. Quand la liste ne passe pas les seuils et que ses éléments ont un lien sur le site,
    quelques fiches sont lues (l'échantillon de M9) : les champs manquants trouvés dans leur bloc complètent les lignes,
    rendues alors une par fiche lue (`lire_les_fiches`). Sinon les lignes de la liste restent, et `resultat` dit
    pourquoi."""
    assert etape.adresse is not None and etape.bloc is not None
    reponse = mesure.http(etape.adresse)
    if reponse.statut is None or not 200 <= reponse.statut < 300:
        mesure.dire(f"page de départ illisible ({_decrire(reponse)})")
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
    if not lecture.trouve:
        ecartes = f" ; blocs écartés : {', '.join(lecture.ecartes[:3])}" if lecture.ecartes else ""
        mesure.dire(f"bloc JSON {etape.bloc} absent de la page ({_decrire(reponse)}){ecartes}")
        return
    elements = _meilleure_liste(lecture.valeur, champs)
    if not elements:
        mesure.dire(f"bloc JSON {etape.bloc} lu ({_forme_json(lecture.valeur)}) mais aucune liste n'a de champ demandé")
    lignes = _lignes_json(elements, champs, etape.adresse, seuils["echantillon"]["elements_api"])
    if resultat is not None:
        resultat.liste_lue = [dict(ligne) for ligne in lignes[: seuils["echantillon"]["elements_api"]]]
    debut = len(sortie)
    sortie.extend(lignes)  # une borne atteinte pendant la lecture des fiches laisse juger la liste
    manquants = champs_a_completer(lignes, champs, seuils)
    if not manquants or resultat is None:
        return
    ech = seuils["echantillon"]
    n = ech["pages"] if ech["pages"] >= ech["enregistrements_min"] else ech["pages"] + ech["pages_en_plus"]
    fiches = lire_les_fiches(mesure.http, etape.bloc, elements, reponse.adresse_finale or etape.adresse, manquants, n)
    resultat.fiches = _completer_par_les_fiches(
        fiches, elements, champs, etape.adresse, etape.bloc, sortie, debut, resultat
    )


def _completer_par_les_fiches(
    fiches: Fiches,
    elements: list[Any],
    champs: list[SpecChamp],
    adresse: str,
    bloc: str,
    sortie: list[dict[str, Any]],
    debut: int,
    resultat: ResultatMethode,
) -> str:
    """Ce que les fiches lues apportent aux lignes de la liste (`sortie[debut:]`) : les champs trouvés dans leur objet
    (ou dans leur HTML) remplacent les lignes, rendues alors une par fiche demandée. Rien n'est pris sans objet ni
    HTML lisible. Rend ce que le journal en dit (le `fiches` du résultat)."""
    resultat.hotes_admis = list(fiches.hotes)
    if fiches.objet is None:
        html = fiches.html
        if html is not None and html.lus:
            sortie[debut:] = lignes_des_fiches_html(fiches, elements, champs, adresse)
            resultat.de_la_fiche = list(html.lus)
            return html.dire()
        suite = f" ; en HTML : {html.raison}" if html is not None and html.raison else ""
        return f"fiches{f' ({len(fiches.lues)} lues)' if fiches.lues else ''} : {fiches.raison}{suite}"
    sortie[debut:] = lignes_des_fiches(fiches, elements, champs, adresse)
    resultat.de_la_fiche = list(fiches.objet.champs)
    return fiches.dire(bloc)


def _qui_ressemblent_aux_fiches_de_la_liste(adresses: list[str], depart: str | None, mesure: _Mesure) -> list[str]:
    """Un sitemap liste aussi des pages qui ne sont pas des fiches (avis, estimer, mentions) : quand la page de départ
    donne elle-même les liens de ses fiches (au moins trois, chacun avec son identifiant), seules les adresses du
    sitemap qui ont cette forme sont lues. Sans liens lisibles dans la page de départ, rien n'est écarté."""
    if not depart or not adresses:
        return adresses
    reponse = mesure.http(depart)
    racine = _racine(reponse)
    if racine is None:
        return adresses
    blocs, lien = blocs_et_lien(racine)
    if lien is None:
        return adresses
    vues = [a for a in adresses_de_fiches(blocs, lien, reponse.adresse_finale or depart) if _meme_hote(a, depart)]
    # Une page de départ dont les liens ne portent pas d'identifiant (des rubriques, des villes) ne montre pas la forme
    # des fiches : le sitemap n'est pas filtré.
    avec_identifiant = [a for a in vues if re.search(r"\d{4,}", urlsplit(a).path.rstrip("/").rsplit("/", 1)[-1])]
    if len(vues) < 3 or len(avec_identifiant) < len(vues):
        return adresses
    motif = re.compile(motif_de_fiches(vues, par_forme=True))
    return [a for a in adresses if motif.match(chemin_et_parametres(a))]


def _sitemap(
    etape: Etape,
    mesure: _Mesure,
    champs: list[SpecChamp],
    n: int,
    sortie: list[dict[str, Any]],
    resultat: ResultatMethode | None = None,
) -> None:
    assert etape.adresse is not None
    hote = urlsplit(etape.adresse).hostname or ""

    def lecteur(adresse: str) -> Lecture:
        reponse = mesure.http(adresse)
        return Lecture(reponse.statut, reponse.html.encode("utf-8"))

    lu = lire_sitemap(etape.adresse, lecteur, {hote}, fichiers_max=2, adresses_max=200, adresses_total_max=200)
    adresses = [e.adresse for e in lu.entrees if _meme_hote(e.adresse, etape.adresse)]
    du_site = len(adresses)
    adresses = _qui_ressemblent_aux_fiches_de_la_liste(adresses, etape.depart, mesure)
    # Un sitemap range souvent ses pages fixes en tête (sans `lastmod`) et ses fiches derrière (avec `lastmod`, elles
    # changent : relevé sur billetweb, 90 pages fixes puis 6 290 fiches) : une page fixe lue en tête ne dit pas ce
    # que sont les fiches. Les adresses qui changent sont lues d'abord ; les autres gardent leur ordre.
    changeantes = {e.adresse for e in lu.entrees if e.lastmod}
    adresses = [a for a in adresses if a in changeantes] + [a for a in adresses if a not in changeantes]
    if du_site and not adresses:
        mesure.dire(f"sitemap : {du_site} adresses, aucune ne ressemble aux liens de fiche de la page de départ")
    elif not adresses:
        fichiers = ", ".join(f"statut {f.statut}{f' ({f.motif})' if f.motif else ''}" for f in lu.fichiers[:2])
        autre = f", {lu.hors_hotes} d'un autre hôte" if lu.hors_hotes else ""
        mesure.dire(f"sitemap : aucune adresse du site ({fichiers or 'aucun fichier lu'}{autre})")
    _lire_fiches(mesure.http, adresses, champs, n, sortie, mesure, resultat)


def _liste_puis_fiches(
    etape: Etape,
    mesure: _Mesure,
    champs: list[SpecChamp],
    n: int,
    sortie: list[dict[str, Any]],
    resultat: ResultatMethode | None = None,
) -> None:
    """M9 : les liens des fiches sont dans les blocs répétés de la liste ; `n` fiches sont lues, chaque champ est pris
    où le repérage est le plus sûr (la liste ou la fiche), et une ligne est rendue par fiche (`liste_fiches`)."""
    assert etape.adresse is not None
    reponse = mesure.http(etape.adresse)
    racine = _racine(reponse)
    if racine is None:
        mesure.dire(f"page de départ illisible ({_decrire(reponse)})")
        return
    base = reponse.adresse_finale or etape.adresse
    blocs, lien = blocs_et_lien(racine)
    if lien is None:
        mesure.dire(pourquoi_sans_lien(blocs))
        return
    toutes = adresses_de_fiches(blocs, lien, base)
    adresses = echantillon_varie(
        [a for a in toutes if _meme_hote(a, etape.adresse)], n
    )  # une fiche de chaque forme d'abord
    if not adresses:
        mesure.dire(
            f"aucune adresse de fiche du même hôte dans les {len(blocs)} blocs"
            + (
                f" ({len(toutes)} adresses lues, toutes d'un autre hôte)"
                if toutes
                else " (le lien repéré ne donne aucune adresse)"
            )
        )
    if resultat is not None:
        resultat.liste_lue = lignes_de_pages([(racine, base)], champs)[0][:n]
    fiches: list[tuple[Any, str]] = []
    htmls: list[str] = []
    statuts: list[str] = []
    for adresse in adresses:
        page = mesure.http(adresse)
        racine_fiche = _racine(page)
        if racine_fiche is not None:
            fiches.append((racine_fiche, page.adresse_finale or adresse))
            htmls.append(page.html)
        else:
            statuts.append(str(page.statut))
    if not fiches:
        if adresses:
            mesure.dire(
                f"aucune fiche lisible : {len(adresses)} adresses lues, statuts {', '.join(sorted(set(statuts)))}"
            )
        return
    deux = repartir(champs, blocs, lien, [r for r, _ in fiches], htmls=htmls, adresses=[b for _, b in fiches])
    lues = lignes_deux_niveaux(deux, [(racine, base)], fiches, htmls=htmls, typer=_typer)
    autres = [c for c in champs if c.nom != "lien"]
    if not lues or (autres and not any(deux.ou.get(c.nom) for c in autres)):
        raisons = _raisons_du_reperage({**deux.reperes_liste, **deux.reperes_fiche})
        mesure.dire("aucun champ repéré ni dans la liste ni dans les fiches" + (f" ({raisons})" if raisons else ""))
    sortie.extend(lues)


def _jouer(
    etape: Etape,
    mesure: _Mesure,
    acces: Acces,
    champs: list[SpecChamp],
    seuils: dict[str, Any],
    n: int,
    sortie: list[dict[str, Any]],
    resultat: ResultatMethode | None = None,
) -> None:
    m = etape.methode
    assert etape.adresse is not None
    if m in (Methode.M1, Methode.M2, Methode.M3):
        _api(etape, mesure, champs, seuils, sortie, resultat)
    elif m is Methode.M4:
        _json_embarque(etape, mesure, champs, seuils, sortie, resultat)
    elif m is Methode.M5:
        _sitemap(etape, mesure, champs, n, sortie, resultat)
    elif m is Methode.M6:
        _lire_pages_liste(mesure.http, etape.adresse, champs, n, sortie, mesure)
    elif m is Methode.M7:
        # Sans navigateur, la page servie est essayée : si ses lots sont des appels htmx, la fabrique les lit en HTTP
        # (`fabrique._lots_http`) ; sinon elle refuse la méthode (« ajoute --navigateur »).
        if acces.rendu is None:
            page = mesure.http(etape.adresse)
            if 'hx-get="' not in page.html:  # aucun lot htmx : sans navigateur, la page n'est pas lisible
                raise RuntimeError("pas de navigateur disponible (ajoute --navigateur)")
        if acces.rendu is None:
            _lire_pages_liste(mesure.http, etape.adresse, champs, n, sortie, mesure)
            return
        rendues: list[Reponse] = []

        def lire_rendu(adresse: str) -> Reponse:
            rendues.append(mesure.rendu(adresse))
            return rendues[-1]

        if acces.rendu_fiche is not None and resultat is not None:
            # Derrière un défi, Chrome n'ouvre que la liste : la page 2 n'est lue que si la première n'a aucun bloc JSON
            # (la page 1 est alors rendue par la mémoire de l'essai, sans être rouverte).
            premiere: list[dict[str, Any]] = []
            _lire_pages_liste(lire_rendu, etape.adresse, champs, 1, premiere, mesure)
            if rendues:
                _json_de_la_page_rendue(etape, rendues[0], mesure, champs, seuils, premiere, resultat, acces)
            if resultat.bloc_rendu:
                sortie.extend(premiere)
                return
        _lire_pages_liste(lire_rendu, etape.adresse, champs, n, sortie, mesure)
        if rendues:
            _json_de_la_page_rendue(etape, rendues[0], mesure, champs, seuils, sortie, resultat, acces)
    elif m is Methode.M8:
        _lire_pages_liste(mesure.rendu_identite, etape.adresse, champs, n, sortie, mesure)
    elif m is Methode.M9:
        _liste_puis_fiches(etape, mesure, champs, n, sortie, resultat)


def _json_de_la_page_rendue(
    etape: Etape,
    rendue: Reponse,
    mesure: _Mesure,
    champs: list[SpecChamp],
    seuils: dict[str, Any],
    sortie: list[dict[str, Any]],
    resultat: ResultatMethode | None,
    acces: Acces,
) -> None:
    """M7 a lu une page rendue : M4 est tentée sur ce même HTML (les blocs JSON qu'il porte, `__NEXT_DATA__`…), sans
    requête de plus. Si le bloc donne de meilleures lignes que le repérage HTML, il les remplace et le résultat garde
    `bloc_rendu` (`etape_retenue`) : la fabrique lira ce bloc sur la page rendue (moteur navigateur). Sinon M7 reste ce
    qu'elle était."""
    bloc = _bloc_utile(lire_json(rendue.html).blocs)
    if bloc is None:
        if not sortie:
            mesure.dire("aucun bloc JSON dans la page rendue non plus")
        return
    lecture = lire_bloc(rendue.html, bloc.bloc)
    if not lecture.trouve:
        return
    elements = _meilleure_liste(lecture.valeur, champs)
    if not elements:
        return
    base = rendue.adresse_finale or etape.adresse or ""
    lignes = _lignes_json(elements, champs, base, seuils["echantillon"]["elements_api"])
    lignes = comme_la_recolte(lignes, champs, [a for a in (base, etape.depart) if a])
    meilleure = _juger(lignes, champs, seuils)[0]
    if lignes and (not sortie or meilleure >= _juger(comme_la_recolte(sortie, champs, [base]), champs, seuils)[0]):
        sortie[:] = _lignes_json(elements, champs, base, seuils["echantillon"]["elements_api"])
        if resultat is not None:
            resultat.bloc_rendu = bloc.bloc
            resultat.liste_lue = [dict(ligne) for ligne in sortie]
            resultat.fiches = "; ".join(
                [
                    f"M4 sur la page rendue : bloc {bloc.bloc}, {len(sortie)} lignes (aucune requête de plus)",
                    *_champs_absents_de_la_liste(elements, champs, base),
                ]
            )
            _fiches_du_meme_chrome(bloc.bloc, elements, champs, seuils, sortie, resultat, mesure, acces, base)


def _noms_absents_de_la_liste(elements: list[Any], champs: list[SpecChamp], base: str) -> list[str]:
    """Les champs demandés vides dans **tous** les éléments de la liste (pas seulement l'échantillon)."""
    toutes = _lignes_json(elements, champs, base, len(elements))
    return [c.nom for c in champs if c.nom != "lien" and toutes and all(_vide(ligne.get(c.nom)) for ligne in toutes)]


def _champs_absents_de_la_liste(elements: list[Any], champs: list[SpecChamp], base: str) -> list[str]:
    """Un champ demandé vide dans **tous** les éléments de la liste (pas seulement l'échantillon) : la cause est dite,
    c'est elle qui explique un champ à 0 % (« la description n'est que sur la fiche »)."""
    total = len(_lignes_json(elements, champs, base, len(elements)))
    return [
        f"{nom} absente de la liste (vide dans {total} annonces sur {total}) : elle n'est que sur la fiche"
        for nom in _noms_absents_de_la_liste(elements, champs, base)
    ]


def nom_du_fournisseur(fournisseur: str | None) -> str:
    """Le nom d'un fournisseur de défi tel qu'on l'écrit (« DataDome »), vide s'il n'est pas reconnu."""
    if not fournisseur:
        return ""
    return {"datadome": "DataDome", "cloudflare": "Cloudflare", "akamai": "Akamai"}.get(fournisseur, fournisseur)


def _fiches_du_meme_chrome(
    bloc: str,
    elements: list[Any],
    champs: list[SpecChamp],
    seuils: dict[str, Any],
    sortie: list[dict[str, Any]],
    resultat: ResultatMethode,
    mesure: _Mesure,
    acces: Acces,
    base: str,
) -> None:
    """La liste lue sur la page rendue par Chrome laisse un champ vide partout alors que ses éléments portent un lien de
    fiche : les fiches (autant que le chemin HTTP) se lisent par **le même Chrome** (`Acces.rendu_fiche`, mêmes cookies,
    même contexte, une pause entre deux fiches). Un défi sur une fiche se passe comme sur la liste ; la première fiche
    qui reste un défi ou un refus arrête tout : les fiches lues avant gardent leurs valeurs, les autres lignes ce que
    la liste a donné. Sans accès à Chrome pour les fiches
    (`--defis non`), le journal le dit."""
    absents = _noms_absents_de_la_liste(elements, champs, base)
    manquants = [c for c in champs_a_completer(sortie, champs, seuils) if c.nom in absents]
    if not manquants:
        return
    if acces.rendu_fiche is None:
        if acces.pourquoi_sans_fiche:
            resultat.fiches = f"{resultat.fiches} ; {acces.pourquoi_sans_fiche}"
        return
    ech = seuils["echantillon"]
    n = ech["pages"] if ech["pages"] >= ech["enregistrements_min"] else ech["pages"] + ech["pages_en_plus"]
    fiches = lire_les_fiches(mesure.fiche, bloc, elements, base, manquants, n, arret_sur_defi=True)
    pause = (
        f"pause de {acces.pause_fiches_s[0]:g} à {acces.pause_fiches_s[1]:g} s entre deux fiches"
        if acces.pause_fiches_s is not None
        else "aucune pause : hôte local ou rejeu hors ligne"
    )
    dit = [f"fiches lues par le même Chrome ({pause})"]
    if fiches.sans_reponse:
        cause = f" ({fiches.erreur})" if fiches.erreur else ""
        dit.append(f"{fiches.sans_reponse} fiches sur {fiches.essayees} sans réponse{cause}")
    dit.append(_completer_par_les_fiches(fiches, elements, champs, base, bloc, sortie, 0, resultat))
    if fiches.arret:
        resultat.arret_fiche = fiches.arret  # code 1 avec la cause ; les fiches lues avant gardent leurs valeurs
        dit.append(fiches.arret)
    resultat.fiches = " ; ".join([resultat.fiches, " : ".join(dit[:1] + [" ; ".join(dit[1:])])])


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


def etape_retenue(plan: list[Etape], essai: Essai) -> Etape:
    """L'étape du plan que l'essai a retenue, avec ce qu'il a appris d'elle (le bloc JSON d'une page rendue)."""
    gardee = next((r for r in essai.resultats if r.statut == "retenue"), None)
    if gardee is not None and gardee.bloc_rendu:  # M4 sur la page rendue par une méthode à navigateur : son étape
        return replace(next(e for e in plan if e.rang == gardee.rang), bloc=gardee.bloc_rendu)
    return next(e for e in plan if e.methode == essai.retenue)


def comme_la_recolte(
    lignes: list[dict[str, Any]], champs: list[SpecChamp], bases: list[str], hotes_en_plus: tuple[str, ...] = ()
) -> list[dict[str, Any]]:
    """Les lignes de l'échantillon telles que le contrôle de qualité de la récolte les verrait : un lien qui n'est pas
    une page des hôtes de la recette (un document, un autre hôte : `qualite._dans_le_perimetre`, la fonction de la
    récolte ; `hotes_en_plus` : les hôtes exacts ajoutés après lecture de leur robots.txt) et une valeur qui n'a
    pas son type
    (`qualite._bon_type`) sont vides. L'essai juge ainsi comme la récolte : un essai à 100 % ne peut plus être suivi
    d'une récolte qui ne garde aucune ligne. Les lignes reçues ne sont pas modifiées."""
    hotes = tuple(dict.fromkeys([*(h for b in bases for h in hotes_du_site(b)), *hotes_en_plus]))
    rendues = []
    for ligne in lignes:
        copie = dict(ligne)
        for champ in champs:
            valeur = copie.get(champ.nom)
            if _vide(valeur):
                continue
            if champ.type == "lien":
                if (
                    champ.nom not in CHAMPS_MEDIA
                    and isinstance(valeur, str)
                    and not (
                        lien_du_site(valeur, "")
                        and _dans_le_perimetre(urljoin(bases[0] if bases else "", valeur), hotes)
                    )
                ):
                    copie[champ.nom] = None
            elif not _bon_type(valeur, champ.type):
                copie[champ.nom] = None
        rendues.append(copie)
    return rendues


def essayer(
    plan: list[Etape],
    champs: list[SpecChamp],
    acces: Acces,
    *,
    seuils: dict[str, Any] | None = None,
    horloge: Callable[[], float] = time.perf_counter,
    multi_source: bool = False,
) -> Essai:
    """Joue le plan dans l'ordre, sur un échantillon. S'arrête à la première méthode qui passe le seuil ; sinon garde la
    meilleure (la moins chère à égalité) avec un avertissement. Un échantillon de moins de `enregistrements_min`
    enregistrements est élargi de `pages_en_plus` pages avant de juger (méthodes par pages seulement).

    `multi_source=True` (P5) : quand le plan dresse plusieurs sources pour les mêmes champs (API, sitemap, HTML…), il
    est confié à `multisource.executer` : **toutes** les méthodes sont jouées, celles qui passent le seuil sont retenues
    (`Essai.sources`, `Essai.par_source`), pour la redondance et le recoupement. La méthode gardée pour la recette
    reste la première du plan qui passe, comme sans l'option. Un plan d'une seule méthode suit le chemin habituel."""
    seuils = seuils if seuils is not None else charger_seuils()
    ech = seuils["echantillon"]
    mesure = _Mesure(acces, seuils["bornes"], horloge)
    resultats: list[ResultatMethode] = []
    retenue: ResultatMethode | None = None
    meilleure: tuple[float, ResultatMethode, list[dict[str, Any]]] | None = None
    gardes: dict[Methode, list[dict[str, Any]]] = {}
    arret_essai = ""

    def jouer(etape: Etape, resultat: ResultatMethode) -> bool:
        """Joue une méthode et remplit son résultat ; vrai si elle passe le seuil."""
        nonlocal arret_essai, meilleure
        manque = _manque(etape, acces)
        if manque:
            resultat.statut, resultat.motif = "impossible", manque
            return False
        mesure.commencer()
        pages_gardees.definir_etape(f"essai {etape.methode}")
        lignes: list[dict[str, Any]] = []
        motif_borne = ""
        try:
            _jouer(etape, mesure, acces, champs, seuils, ech["pages"], lignes, resultat)
            if etape.methode in _PAR_PAGES and len(lignes) < ech["enregistrements_min"]:
                lignes = []
                _jouer(etape, mesure, acces, champs, seuils, ech["pages"] + ech["pages_en_plus"], lignes, resultat)
        except BorneAtteinte as borne:
            motif_borne = str(borne)
            if borne.portee == "essai":
                arret_essai = "borne de l'essai atteinte"
        except Exception as erreur:  # noqa: BLE001 — une méthode qui échoue ne casse pas l'essai : son motif est dit
            # Une page absente du rejeu dit laquelle : son adresse est le renseignement (elle dépasse cent signes).
            coupe = 300 if type(erreur).__name__ == "PageAbsente" else 100
            resultat.statut, resultat.motif = "échec", f"{type(erreur).__name__}: {str(erreur)[:coupe]}"
        resultat.pages, resultat.secondes = mesure.pages, mesure.secondes()
        if motif_borne and mesure.pages == 0:  # la borne a refusé la toute première page : rien n'a été essayé
            resultat.statut, resultat.motif = "non essayée", motif_borne
            return False
        if resultat.statut == "échec":
            resultat.par_champ = completude_par_champ([], champs)
            resultat.completude = 0.0
            return False
        lignes = comme_la_recolte(
            lignes, champs, [a for a in (etape.adresse, etape.depart) if a], tuple(resultat.hotes_admis)
        )
        globale, par_champ, rejet = _juger(lignes, champs, seuils)
        resultat.enregistrements, resultat.completude, resultat.par_champ = len(lignes), globale, par_champ
        resultat.vides_dans_la_source = vides_dans_la_source(lignes, champs)
        if rejet and mesure.cause:  # l'étape qui a échoué, pas seulement le taux : le journal doit suffire à corriger
            cause = f"{etape.methode} : {mesure.cause}"
            rejet = cause if not lignes else f"{rejet} ({cause})"
        elif rejet and not lignes:
            rejet = f"{etape.methode} : aucune ligne lue, étape non relevée"
        resultat.statut = "rejetée" if rejet else "retenue"
        resultat.motif = "; ".join(m for m in (rejet or "", motif_borne, resultat.fiches) if m)
        gardes[etape.methode] = lignes
        if rejet is not None and (meilleure is None or globale > meilleure[0]):
            meilleure = (globale, resultat, lignes)
        return rejet is None

    sources: list[str] = []
    par_source: dict[str, list[dict[str, Any]]] = {}
    if multi_source and len(plan) > 1:
        resultats = [ResultatMethode(e.rang, e.methode, "non essayée") for e in plan]
        jeu = {_nom_de_source(e): (e, r) for e, r in zip(plan, resultats, strict=True)}
        plan_sources = _plan_de_sources(plan, champs)

        def lancer(source: SourceDecl) -> ResultatSource:
            etape, resultat = jeu[source.nom]
            if arret_essai:
                resultat.motif = arret_essai
                return ResultatSource(source.nom, 1, 0, None, arret_essai)
            ok = jouer(etape, resultat)
            lues = gardes.get(etape.methode) if ok else None
            if lues is not None:
                par_source[source.nom] = lues  # lues tout de suite : deux sources de même méthode se partagent `gardes`
            return ResultatSource(source.nom, 0 if ok else 1, resultat.pages, lues, resultat.motif)

        bilan = executer(plan_sources, lancer, toutes=True)
        noms = {s.nom for s in sources_retenues(plan_sources, bilan)}
        for nom, (etape, resultat) in jeu.items():  # dans l'ordre du plan, quel que soit l'ordre d'exécution
            if nom in noms:
                sources.append(nom)
                if retenue is None:
                    retenue = resultat
                    gardes[etape.methode] = par_source[nom]
    else:
        for etape in plan:
            resultat = ResultatMethode(etape.rang, etape.methode, "non essayée")
            resultats.append(resultat)
            if retenue is not None:
                resultat.motif = f"la méthode {retenue.rang} suffit"
                continue
            if arret_essai:
                resultat.motif = arret_essai
                continue
            if jouer(etape, resultat):
                retenue = resultat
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
    if choisie is not None and choisie.arret_fiche:
        # Chrome a lu des annonces mais une fiche a répondu par un défi : la cause est dite, le code est 1 (pas 3)
        avertissement = f"{avertissement} ; {choisie.arret_fiche}" if avertissement else choisie.arret_fiche
    # Les données structurées de la page rendue (M4) l'emportent sur le repérage du HTML rendu : M4 est retenue
    # (l'étape jouée reste celle du navigateur, `etape_retenue`).
    nom_retenu = Methode.M4 if choisie and choisie.bloc_rendu else (choisie.methode if choisie else None)
    return Essai(
        resultats,
        nom_retenu,
        avertissement,
        mesure.pages_total,
        horloge() - mesure.debut_total,
        str(seuils.get("version", "")),
        lignes_choisies,
        sources,
        par_source,
    )


# ── Le multi-source (P5) : le plan vu comme un plan de sources ─────────────────────────────────────

# Protection déclarée de chaque méthode (jamais devinée d'un site) : l'ordre de `multisource.executer` (la moins
# protégée, puis la moins chère) redonne celui du plan, car `cout` est le rang.
_PROTECTION_DE_METHODE: dict[Methode, Protection] = {
    Methode.M1: Protection.OUVERTE,
    Methode.M2: Protection.OUVERTE,
    Methode.M3: Protection.OUVERTE,
    Methode.M4: Protection.OUVERTE,
    Methode.M5: Protection.OUVERTE,
    Methode.M6: Protection.LEGERE,
    Methode.M9: Protection.LEGERE,
    Methode.M7: Protection.MODEREE,
    Methode.M8: Protection.FORTERESSE,
}


def _nom_de_source(etape: Etape) -> str:
    return f"{etape.rang}-{etape.methode}"


def _plan_de_sources(plan: list[Etape], champs: list[SpecChamp]) -> PlanSources:
    """Le plan de méthodes comme `PlanSources` : une source par étape (nom `rang-méthode`), l'hôte de son adresse, la
    protection de sa méthode. Les champs ne filtrent rien : chaque méthode est jugée sur sa complétude."""
    sources = tuple(
        SourceDecl(
            nom=_nom_de_source(e),
            recette=Path(),  # l'essai ne lit aucune recette : la méthode est jouée par `_jouer`
            hote=urlsplit(e.adresse or "").hostname or "inconnu",
            protection=_PROTECTION_DE_METHODE[e.methode],
            cout=float(e.rang),
        )
        for e in plan
    )
    return PlanSources(sources=sources, champs=frozenset())
