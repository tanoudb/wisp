"""La commande `wisp "<demande>" <adresse>` (étape 3 de la conception, § 2) : de la demande à la récolte.

Déroulé, dans l'ordre (les gardes passent avant toute page) :
0. la garde d'entrée : l'hôte est local, ou au registre des cibles (`autorisations.yaml`, à part de celui des
   expériences), ou son autorisation est donnée à la main (`--autorisation`, ou la réponse à l'unique question) ;
   puis robots.txt. Jamais déduite ;
1. la demande devient des champs typés (`demande.comprendre`) ; un mot ambigu arrête, il n'est jamais deviné ;
2. le profil du site, le plan de méthodes, l'essai sur échantillon (`plan`) ;
3. la recette fabriquée (`fabrique`), écrite dans `<sortie>/recette.yaml` ;
4. la récolte existante avec cette recette, son contrôle de qualité et ses exports (`parcours`), sauf avec `--essai` :
   la commande s'arrête alors à la recette et aux 5 premières lignes.

Ce module ne touche ni au réseau ni au moteur : tout ce qui y ressemble est donné (`Services`, `recolter`), si bien
que le même code tourne sur le vrai moteur (`cli`) et sur le banc (faux site, faux navigateur).
"""

from __future__ import annotations

import json
import re
import time
from collections.abc import Callable, Mapping, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import yaml

from . import methodes_gardees, pages_gardees, reparation
from .demande import Demande, comprendre
from .fabrique import Fabrication, Infabricable, fabriquer
from .hotes import normaliser
from .multisource import (
    BilanSources,
    PlanInvalide,
    PlanSources,
    ResultatSource,
    SourceDecl,
    decrire,
    executer,
    sources_retenues,
)
from .parcours import Reponse, nettoyer
from .plan import Acces, Essai, Methode, dresser_plan, essayer, etape_retenue
from .profil import Profil, chemin_et_requete, profiler
from .recettes import Recette, _est_local, lire_texte, niveaux_par_collection
from .requetes import Compteur
from .robots_lecteur import LecteurRobots
from .rythme import RYTHME_PAR_DEFAUT
from .sources import BudgetVolume, Fusion, Protection, SourceCandidate, recouper_entites, selectionner
from .transport import Choix

OK, ALERTE, USAGE = 0, 1, 2
# La page de départ a répondu par un défi ou un refus (403, DataDome…) et aucune méthode n'atteint le seuil : Wisp ne
# le franchit pas plus loin (aucun contournement n'est ajouté). Distinct de l'alerte (1) : refaire la demande n'y
# change rien.
DEFI = 3
LIGNES_ESSAI = 5  # le mode `--essai` montre les 5 premières lignes
PAGES_ESSAI = 5  # …et ne lit pas plus de pages que cela pour les trouver


class Refus(Exception):
    """Refusée avant toute page (code 2) : la raison est dite."""


class RefusAutorisation(Refus):
    """Aucune autorisation pour cet hôte : la seule question que la commande peut poser."""


@dataclass(frozen=True)
class Cible:
    hote: str
    autorisation: str  # le texte écrit dans la recette
    origine: str  # « local », « registre » ou « ligne de commande »


def verifier_adresse(adresse: str) -> str:
    morceaux = urlsplit(adresse)
    if morceaux.scheme not in ("http", "https") or not morceaux.hostname or "'" in adresse or "\n" in adresse:
        raise Refus(f"adresse http(s) complète attendue, reçu « {nettoyer(adresse)} »")
    return normaliser(morceaux.hostname)


def nom_de_recette(adresse: str) -> str:
    """Le nom court de la recette et du dossier : l'hôte sans `www.`, en minuscules, tirets pour le reste."""
    hote = (urlsplit(adresse).hostname or "site").lower().removeprefix("www.")
    return re.sub(r"[^a-z0-9]+", "-", hote).strip("-") or "site"


def verifier_cible(
    adresse: str, *, sites: Mapping[str, str], autorisation: str | None, permis: Callable[[str], bool]
) -> Cible:
    """La garde d'entrée (§ 2, point 0), avant toute page. Dans l'ordre : l'adresse, l'autorisation, robots.txt.
    `sites` : hôte normalisé → texte de l'autorisation (le registre). `permis(adresse)` : robots.txt permet-il ?"""
    hote = verifier_adresse(adresse)
    cible: Cible | None = None
    if _est_local(hote):
        cible = Cible(hote, "hôte local (banc ou laboratoire) : aucune autorisation écrite nécessaire", "local")
    else:
        texte = sites.get(hote) or sites.get(hote.removeprefix("www."))
        if texte:
            cible = Cible(hote, texte, "registre")
        elif autorisation and autorisation.strip():
            cible = Cible(hote, autorisation.strip(), "ligne de commande")
    if cible is None:
        raise RefusAutorisation(
            f"aucune autorisation enregistrée pour {hote} : ajoute l'hôte à autorisations.yaml avec le "
            "texte de l'accord, ou donne ce texte avec --autorisation « … » (jamais déduit)"
        )
    if not permis(adresse):
        raise Refus(f"robots.txt interdit {chemin_et_requete(adresse)} sur {hote} : rien n'est lu")
    return cible


@dataclass
class Services:
    """Ce que la commande peut demander à l'extérieur, une fois la garde passée (les vrais : `cli.demande._demande`)."""

    http: Callable[[str], Reponse]
    acces: Acces  # déjà sous la garde de robots.txt
    rendu: Callable[[str], Reponse] | None = None
    observateur: Any | None = None
    lire_borne: Callable[..., Any] | None = None
    lecteur_robots: LecteurRobots | None = None
    # Le transport du cran HTTP : `choisir_transport(profil)` le règle sur le moteur (nu seulement si le profil le
    # prouve) et en dit la raison.
    choisir_transport: Callable[[Profil], Choix] | None = None
    # Quand le profil a vu un défi (le passage par Chrome est le défaut) : l'accès complété du Chrome qui
    # clique la case du défi (M7) et, avec `--identite`, du Chrome à identité (M8). Ouverts à la première lecture.
    acces_de_defi: Callable[[], Acces] | None = None
    # Règle le cran de transport du cran HTTP (`nu` ou `empreinte`) : la mémoire des méthodes repart du cran gardé.
    regler_transport: Callable[[str], None] | None = None


# (recette, dossier de sortie, pages max, `tout_refaire` : repartir de zéro, pour `--reparer`) → code de sortie
Recolter = Callable[..., int]


@dataclass
class Options:
    sortie: Path
    essai: bool = False
    autorisation: str | None = None
    oui: bool = False  # non interactif : aucune question, la valeur par défaut ou l'arrêt
    nom: str | None = None
    pages_max: int | None = None
    seuils: dict[str, Any] | None = None
    # P5 : jouer toutes les sources du plan et retenir celles qui passent le seuil (`plan.essayer(multi_source=True)`) ;
    # faux par défaut : la première méthode qui passe suffit, comme avant
    multi_source: bool = False
    sites: Mapping[str, str] = field(default_factory=dict)
    reparer: bool = False  # reprendre la recette déjà écrite dans la sortie ; si elle casse, la réparer (étape 6)
    rythme: str = (
        RYTHME_PAR_DEFAUT  # le rythme nommé écrit dans la recette (`rythme.py`) ; sans objet sur un hôte local
    )
    compteur: Compteur | None = None  # les requêtes envoyées, par étape (le rapport les donne)
    montees: Callable[[], list[dict[str, Any]]] | None = None  # les montées de transport (le rapport les donne)
    # des pages lues à la fois (écrit dans la recette, avec le moteur http) ; None : la fabrique décide (voir
    # `fabrique.CONCURRENCE_AUTO`) quand le profil a prouvé le transport nu, une page à la fois sinon
    concurrence: int | None = None
    cliquer: str | None = None  # UN clic demandé par la personne, pour relever l'appel d'API qu'il déclenche
    respecter_robots: bool = False  # `--robots` : pages interdites et Crawl-delay strict (sinon robots.txt est ignoré)
    robots_dit: Callable[[str], str] | None = None  # avec `--robots` : les règles appliquées à ce chemin, en une ligne
    # `--defis oui|non` (actif par défaut). Faux : un défi arrête la commande ; la recette écrit
    # `resoudre_defis: false`.
    resoudre_defis: bool = True
    methode_retenue: Methode | None = None  # écrite par la commande une fois la recette fabriquée (la récolte la lit)
    # La mémoire des méthodes (étape 8) : None = ni lue ni écrite (`--sans-memoire`, ou aucun dossier donné)
    memoire: methodes_gardees.Memoire | None = None
    sans_memoire: bool = False  # `--sans-memoire` : le rapport le dit
    suivi: Suivi | None = None  # ce que la mémoire a fait pendant cette commande (posé par `lancer`)


@dataclass
class Suivi:
    """Ce que la mémoire des méthodes a fait pendant la commande : lue ou non, l'issue de la vérification, ce que le
    plan complet avait coûté, et si la récolte finale est propre (seule une passe propre met la mémoire à jour)."""

    cle: methodes_gardees.Cle
    adresse: str
    souvenir: methodes_gardees.Souvenir | None = None
    etat: str = "absente"  # absente · verification_passee · reparee · plan_complet
    raison: str = ""  # pourquoi la méthode gardée n'a pas servi (état plan_complet)
    verification_s: float = 0.0
    verification_requetes: int | None = None
    cout: dict[str, float] = field(default_factory=dict)  # profil + essai + fabrique du plan complet, de cette passe
    recolte_faite: bool = False  # une récolte est déjà partie avec la méthode gardée : le plan complet repart de zéro
    propre: bool = True  # la récolte finale ne montre aucune casse
    ecrite: str = ""  # ce que la fin de commande a fait de la mémoire (dit au rapport)

    def en_dict(self) -> dict[str, Any]:
        sortie: dict[str, Any] = {"etat": self.etat, "empreinte": self.cle.empreinte, "forme": self.cle.forme}
        if self.raison:
            sortie["raison"] = self.raison
        if self.souvenir is not None:
            sortie["methode_gardee"] = self.souvenir.methode
        if self.etat in ("verification_passee", "reparee"):
            sortie["verification_secondes"] = round(self.verification_s, 2)
            sortie["verification_requetes"] = self.verification_requetes
            gain = self.gain()
            if gain is not None:
                sortie["gain_secondes"], sortie["gain_requetes"] = gain
        if self.cout:
            sortie["cout_plan_complet"] = self.cout
        return sortie

    def gain(self) -> tuple[float, int | None] | None:
        """Ce que le profil et l'essai sautés valaient (mesuré à la passe qui les a faits), moins la vérification."""
        cout = self.souvenir.cout if self.souvenir is not None else {}
        if not cout or self.etat != "verification_passee":
            return None
        requetes = None
        if cout.get("requetes") is not None and self.verification_requetes is not None:
            requetes = max(0, int(cout["requetes"]) - self.verification_requetes)
        return round(max(0.0, float(cout.get("secondes", 0.0)) - self.verification_s), 2), requetes


def _etape(options: Options, nom: str) -> None:
    pages_gardees.definir_etape(nom)  # l'étape des pages gardées (sans effet sans `--garder-pages`)
    if options.compteur is not None:
        options.compteur.passer_a(nom)


def _requetes(options: Options, fabrication: Fabrication | None = None) -> dict[str, Any]:
    """La ligne « Requêtes » du rapport (dite à l'écran) et ses chiffres pour le journal ; vide sans compteur. Avec la
    fabrication : la ligne « Transport » (le cran choisi, pourquoi, et quand il est monté)."""
    sortie: dict[str, Any] = {}
    choix = fabrication.transport if fabrication is not None else None
    if choix is not None:
        montees = options.montees() if options.montees is not None else []
        _dire(f"Transport          {choix.dire()}")
        for montee in montees:
            _dire(
                f"                   monté de {montee['de']} à {montee['a']} à {montee['adresse']} "
                f"(statut {montee['statut']} : {montee['raison']}) ; empreinte pour toute la suite"
            )
        sortie["transport"] = {"choisi": choix.transport, "raisons": list(choix.raisons), "montees": montees}
    if options.compteur is not None:
        _dire(f"Requêtes           {options.compteur.ligne()}")
        _dire(f"Durée par étape    {options.compteur.ligne_des_durees()}")
        sortie["requetes"] = options.compteur.en_dict()
    return sortie


def _dire(texte: str) -> None:
    for ligne in str(texte).splitlines() or [""]:
        print(nettoyer(ligne))


def _arreter(raison: str, code: int = ALERTE) -> int:
    import sys

    print(nettoyer(f"Arrêt : {raison}"), file=sys.stderr)
    return code


def _refuser(raison: str) -> int:
    import sys

    print(nettoyer(f"Refus : {raison}"), file=sys.stderr)
    return USAGE


def _resume_de(sortie: Path) -> dict[str, Any]:
    passes = sorted(sortie.glob("passe-*"))
    if not passes or not (passes[-1] / "resume.json").is_file():
        return {}
    return json.loads((passes[-1] / "resume.json").read_text(encoding="utf-8"))


def _lignes_de(dossier: Path, collection: str) -> list[dict[str, Any]]:
    passes = sorted(dossier.glob("passe-*"))
    fichier = passes[-1] / f"{collection}.jsonl" if passes else None
    if fichier is None or not fichier.is_file():
        return []
    return [json.loads(ligne) for ligne in fichier.read_text(encoding="utf-8").splitlines() if ligne.strip()]


def _journal(chemin: Path, contenu: dict[str, Any]) -> None:
    chemin.write_text(json.dumps(contenu, ensure_ascii=True, indent=2, default=str) + "\n", encoding="utf-8")


def _verifier_demande(texte: str) -> Demande | str:
    """La demande comprise, ou la raison du refus (vide, trop longue, ambiguë)."""
    try:
        demande = comprendre(texte)
    except ValueError as erreur:
        return str(erreur)
    if demande.ambigus:
        return "demande ambiguë : " + " ; ".join(demande.avertissements()[len(demande.inconnus) :])
    return demande


def lancer(
    texte: str,
    adresse: str,
    *,
    options: Options,
    permis: Callable[[str], bool],
    ouvrir: Callable[[], AbstractContextManager[Services]],
    recolter: Recolter,
    demander: Callable[[str], str] | None = None,
    horloge: Callable[[], float] = time.perf_counter,
) -> int:
    """La commande entière. Rend le code de sortie : 0 fait, 1 arrêt (rien à récolter, ou récolte arrêtée), 2 refus."""
    debut = horloge()
    demande = _verifier_demande(texte)
    if isinstance(demande, str):
        return _refuser(demande)
    try:
        try:
            cible = verifier_cible(adresse, sites=options.sites, autorisation=options.autorisation, permis=permis)
        except RefusAutorisation as refus:
            if demander is None or options.oui:
                raise
            reponse = demander(
                f"Pas d'autorisation enregistrée pour {urlsplit(adresse).hostname}. Texte de l'accord : "
            )
            if not reponse.strip():
                raise refus from None
            cible = verifier_cible(adresse, sites=options.sites, autorisation=reponse, permis=permis)
    except Refus as refus:
        return _refuser(str(refus))
    chemin = chemin_et_requete(adresse)
    if options.respecter_robots:
        regles = options.robots_dit(chemin) if options.robots_dit is not None else "robots.txt respecté"
        robots = f"{regles} ; permis : {chemin}"
    else:
        robots = "robots.txt ignoré (sans --robots) : ni pages interdites ni Crawl-delay ; ralentissement sur 429 actif"
    _dire(f"[1/6] Cible        {cible.hote} : {cible.autorisation} ({cible.origine}) ; {robots}")
    _dire(f"[2/6] Demande      {demande.texte()}")
    for ligne in demande.avertissements():
        _dire(f"                   {ligne}")

    nom = options.nom or nom_de_recette(adresse)
    options.sortie.mkdir(parents=True, exist_ok=True)
    if options.reparer:
        code = _reprendre(demande, adresse, cible, nom, options, ouvrir, recolter, debut, horloge)
        if code is not None:
            return code
    elif options.memoire is not None and not options.essai:
        code = _repartir_de_la_memoire(demande, adresse, cible, nom, options, ouvrir, recolter, debut, horloge)
        if code is not None:
            return code
    elif options.sans_memoire:
        _dire("Mémoire            désactivée (--sans-memoire) : la mémoire des méthodes n'est ni lue ni écrite")
    suivi = options.suivi
    t_plan, requetes_avant = horloge(), _requetes_envoyees(options)
    with ouvrir() as services:
        produit = _produire(services, demande, adresse, cible, nom, options)
    if suivi is not None:
        cout: dict[str, float] = {"secondes": round(horloge() - t_plan, 2)}
        requetes = _requetes_envoyees(options)
        if requetes_avant is not None and requetes is not None:
            cout["requetes"] = requetes - requetes_avant
        suivi.cout = cout
    code_d_arret = DEFI if produit.defi else ALERTE
    if produit.essai is None:
        return _arreter(produit.motif or "aucune méthode à essayer", code_d_arret)
    essai, fabrication, motif = produit.essai, produit.fabrication, produit.motif
    _dire(f"[4/6] Méthodes     essai sur échantillon : {essai.pages} pages, {essai.secondes:.2f} s")
    for ligne in essai.journal()[:-1]:
        _dire(f"   {ligne}")
    divergence = _divergence_entre_sources(essai, demande, options)
    journal = options.sortie / "essai.json"
    base = {
        "demande": texte,
        "champs": demande.en_texte_de_champs(),
        "adresse": adresse,
        "cible": cible.origine,
        "rythme": rythme_servi(cible, options) or "libre",
        **({"divergence": divergence} if divergence else {}),
    }
    if fabrication is None:
        _journal(journal, {**base, "essai": essai.en_dict(), "arret": motif})
        _dire(f"[5/6] Recette      non écrite : {motif}")
        return _arreter(motif or "recette non fabriquée", code_d_arret)
    recette = options.sortie / "recette.yaml"
    recette.write_text(fabrication.texte, encoding="utf-8")
    options.methode_retenue = fabrication.methode
    _dire(
        f"[5/6] Recette      {recette} (méthode {fabrication.methode}, relue sur l'échantillon : "
        f"{fabrication.completude:.0%} de complétude ; à relire si tu veux, rien à remplir)"
    )
    for repere in fabrication.reperes.values():  # chaque champ lu dans la page : où, confiance, raison (relisible)
        _dire(f"                   repérage : {repere.decrire()}")
    for ligne in fabrication.avertissements:
        _dire(f"                   attention : {ligne}")
    _dire(f"                   rythme : {base['rythme']}")
    if options.essai:
        return _essai(demande, fabrication, recette, options, recolter, journal, base, essai, debut, horloge)
    t0 = horloge()
    _etape(options, "récolte")
    code = recolter(
        recette, options.sortie, options.pages_max, **({"tout_refaire": True} if suivi and suivi.recolte_faite else {})
    )
    recolte_s = horloge() - t0
    return _fin(demande, fabrication, code, options, journal, base, essai, debut, recolte_s, horloge)


def rythme_servi(cible: Cible, options: Options) -> str | None:
    """Le rythme nommé que la recette porte : celui de `--rythme`, sauf sur un hôte local (aucun délai : rien à
    ménager, la recette ne dit rien)."""
    return None if _est_local(cible.hote) else options.rythme


@dataclass
class _Produit:
    """Ce que l'essai du plan rend : l'essai (None si le profil dit d'arrêter), la recette ou le motif d'arrêt."""

    essai: Essai | None
    fabrication: Fabrication | None
    motif: str | None
    defi: bool = False  # l'arrêt vient d'un défi ou d'un refus de la page de départ (code de sortie `DEFI`)


_REPONSES_DE_DEFI = {"defi": "un défi", "bloque": "un refus", "limite": "une limite de débit"}


def _defi_du_depart(profil: Profil) -> str | None:
    """Ce que la page de départ a répondu quand c'est un défi ou un refus : « un défi (DataDome, statut 403) », ou None.
    Le texte vient du détecteur (`blocage`), jamais de la page. Une page qui n'a pas répondu (statut inconnu : réseau
    coupé, délai, nom introuvable, certificat, rejeu hors ligne d'une adresse absente) n'est pas un défi : None, et
    l'arrêt dit la vraie cause (code 1)."""
    page = profil.page
    if page is None or page.statut is None or page.verdict not in _REPONSES_DE_DEFI:
        return None
    quel = {"datadome": "DataDome", "cloudflare": "Cloudflare"}.get(page.fournisseur_verdict or "", "")
    quel = quel or (page.fournisseur_verdict or "").capitalize() or page.motif
    statut = f", statut {page.statut}" if page.statut else ""
    return f"{_REPONSES_DE_DEFI[page.verdict]} ({quel}{statut})"


def _defi_vu(profil: Profil, services: Services) -> bool:
    """Le profil a vu un défi et le passage par Chrome est branché : l'essai et la fabrique reçoivent ce Chrome."""
    return services.acces_de_defi is not None and profil.page is not None and profil.page.verdict == "defi"


def _produire(
    services: Services,
    demande: Demande,
    adresse: str,
    cible: Cible,
    nom: str,
    options: Options,
    *,
    annoncer: bool = True,
) -> _Produit:
    """Du profil à la recette fabriquée : le profil, le plan de méthodes, l'essai sur échantillon, la fabrique. Sert
    à la première fabrication et, avec `--reparer`, à la réparation d'une méthode entière."""
    _etape(options, "profil")
    profil = profiler(
        adresse,
        services.http,
        services.rendu,
        observateur=services.observateur,
        cliquer=options.cliquer,
        lire_borne=services.lire_borne,
        lecteur_robots=services.lecteur_robots,
        champs=tuple(c.nom for c in demande.champs),
        respecter_robots=options.respecter_robots,
        resoudre_defis=options.resoudre_defis,
    )
    plan = dresser_plan(profil, tuple(c.nom for c in demande.champs))
    choix = services.choisir_transport(profil) if services.choisir_transport is not None and plan else None
    if annoncer:
        _dire(f"[3/6] Profil       {_ligne_de_profil(profil)}")
    defi = _defi_du_depart(profil)
    if not plan:
        if defi is not None:
            return _Produit(
                None,
                None,
                f"la page de départ a répondu par {defi} : {profil.raison}. Wisp ne franchit pas ce défi ; "
                "reformuler la demande n'y change rien",
                defi=True,
            )
        return _Produit(None, None, f"le profil dit d'arrêter ({profil.raison}) : aucune méthode à essayer")
    _etape(options, "essai")
    acces = services.acces
    if _defi_vu(profil, services) and services.acces_de_defi is not None:  # `_defi_vu` le dit : ouvert
        acces = services.acces_de_defi()
    essai = essayer(plan, demande.champs, acces, seuils=options.seuils, multi_source=options.multi_source)
    fabrication: Fabrication | None = None
    motif = _motif_d_arret(essai)
    sans_seuil = motif is not None  # aucune méthode n'atteint le seuil (et non : la fabrique n'a pas pu écrire)
    if motif is None:
        try:
            etape = etape_retenue(plan, essai)
            fabrication = fabriquer(
                etape,
                demande.champs,
                adresse=profil.adresse,
                nom=nom,
                collection=demande.collection,
                autorisation=cible.autorisation,
                lire=acces.http,
                post=acces.post,
                post_entetes=acces.post_entetes,
                rendu=acces.rendu,
                rendu_charge=acces.rendu_charge,
                lire_entetes=acces.lire_entetes,
                rendu_identite=acces.rendu_identite,
                resoudre_defis=options.resoudre_defis,
                rendu_fiche=acces.rendu_fiche,
                seuils=options.seuils,
                rythme=rythme_servi(cible, options),
                concurrence=options.concurrence,
                transport=choix,
            )
        except Infabricable as erreur:
            motif = str(erreur)
    if sans_seuil and defi is not None and not _a_lu_des_annonces(essai):
        # Aucune méthode n'atteint le seuil, la page de départ a répondu par un défi et aucune méthode n'a lu une page
        # qui n'en est pas un : la cause est là, pas dans les mots de la demande. Si Chrome l'a passé et a lu des
        # annonces, la cause est celle du champ manquant (code 1, pas 3).
        detail = essai.avertissement or "aucune méthode n'a donné d'enregistrement"
        motif = f"la page de départ a répondu par {defi} et aucune méthode ne le franchit ({detail})"
        return _Produit(essai, fabrication, motif, defi=True)
    return _Produit(essai, fabrication, motif)


_NOMS_D_IDENTIFIANT = ("id", "identifiant", "reference", "ref", "numero", "code")


def _cle_d_appariement(demande: Demande) -> str | None:
    """Le champ qui identifie une entité d'une source à l'autre : `lien` (nom ou type) s'il existe, sinon le premier
    champ d'identifiant de la demande. None si aucun : rien n'est apparié au hasard."""
    noms = [c.nom for c in demande.champs]
    if "lien" in noms:
        return "lien"
    for champ in demande.champs:
        if champ.type == "lien":
            return champ.nom
    return next((n for n in noms if n in _NOMS_D_IDENTIFIANT), None)


def _divergence_entre_sources(essai: Essai, demande: Demande, options: Options) -> dict[str, Any] | None:
    """Multi-source : recoupe les sources retenues. Si elles se contredisent sur un champ, une ligne d'avertissement
    (jamais un arrêt) ; les valeurs convergentes restent celles que l'essai donne (`Essai.convergentes`). Rend le
    détail pour le journal, ou None (option éteinte, pas de clé, aucune valeur convergente, ou sources d'accord)."""
    cle = _cle_d_appariement(demande)
    if not options.multi_source or cle is None or not essai.convergentes(cle):
        return None
    divergences = essai.divergences(cle)
    if not divergences:
        return None
    champs = sum(len(noms) for noms in divergences.values())
    _dire(
        f"   Divergence entre sources : {len(divergences)} entité(s), {champs} champ(s) divergent(s) "
        f"(clé {cle} ; valeurs convergentes gardées, les autres écartées)"
    )
    return {"cle": cle, "entites": len(divergences), "champs": champs, "detail": divergences}


def _arret_externe(resume: Mapping[str, Any]) -> str | None:
    """Un défi, un refus ou une limite n'est pas une casse de la recette : la sentinelle a arrêté la passe (`arret` du
    résumé, avec son signe) et c'est elle, avec l'escalade, qui répond."""
    arret = resume.get("arret")
    if isinstance(arret, dict) and arret:
        return str(arret.get("signe") or "alerte de la sentinelle")
    return None


def _requetes_envoyees(options: Options) -> int | None:
    return options.compteur.total if options.compteur is not None else None


def _acces_de_verification(texte: str, services: Services) -> Acces:
    """L'accès de la vérification d'une méthode gardée : le cran de transport gardé (un refus du nu fait monter la
    passe à l'empreinte comme d'habitude), et Chrome pour une recette qui lit la page rendue."""
    try:
        brute = yaml.safe_load(texte) or {}
    except yaml.YAMLError:
        brute = {}
    if services.regler_transport is not None and brute.get("transport") in ("nu", "empreinte"):
        services.regler_transport(brute["transport"])
    if brute.get("moteur") == "navigateur" and services.acces.rendu is None and services.acces_de_defi is not None:
        return services.acces_de_defi()
    return services.acces


def _champs_perdus(rep: reparation.Reparation | None) -> list[str]:
    """Les champs que la réparation n'a pas retrouvés (retirés de la recette ou mis de côté), par leur nom."""
    if rep is None:
        return []
    return [m.partition(" : ")[0] for m in [*rep.non_retrouves, *rep.a_verifier]]


def _plan_complet(suivi: Suivi, raison: str) -> None:
    """La méthode gardée ne passe plus : le plan complet prend le relais (rend None : la commande continue)."""
    suivi.etat, suivi.raison = "plan_complet", raison
    _dire(f"Mémoire            la méthode gardée ne passe plus ({raison}) : plan complet")
    return None


def _ligne_de_memoire(suivi: Suivi, rep: reparation.Reparation | None) -> str:
    """Ce que la vérification a donné, avec le temps et les requêtes qu'elle a pris (et ceux qu'elle a évités)."""
    requetes = f", {suivi.verification_requetes} requête(s)" if suivi.verification_requetes is not None else ""
    if rep is not None:
        refaite = f" (méthode refaite : {rep.methode_refaite})" if rep.methode_refaite else ""
        return (
            f"Mémoire            la méthode gardée a perdu des champs sur le site : réparée{refaite} en "
            f"{suivi.verification_s:.1f} s{requetes} ; profil et essai sautés"
        )
    texte = f"Mémoire            vérification passée en {suivi.verification_s:.1f} s{requetes} : profil et essai sautés"
    gain = suivi.gain()
    if gain is not None:
        secondes, evitees = gain
        cout = suivi.souvenir.cout if suivi.souvenir is not None else {}
        evitees_texte = f" et {evitees} requête(s)" if evitees is not None else ""
        texte += (
            f" ; environ {secondes:.1f} s{evitees_texte} gagnés (le plan complet avait pris "
            f"{cout.get('secondes', 0):.1f} s{f', {int(cout["requetes"])} requêtes' if 'requetes' in cout else ''})"
        )
    return texte


def _repartir_de_la_memoire(
    demande: Demande,
    adresse: str,
    cible: Cible,
    nom: str,
    options: Options,
    ouvrir: Callable[[], AbstractContextManager[Services]],
    recolter: Recolter,
    debut: float,
    horloge: Callable[[], float],
) -> int | None:
    """Étape 8 : la méthode gardée pour ce site, cette forme d'adresse et ces champs est remise dans la sortie (recette
    et signatures), puis reprise comme avec `--reparer` : l'échantillon est relu avant la récolte ; si elle passe, le
    profil et l'essai sont sautés ; sinon la réparation, puis le plan complet (rend None : la commande continue).
    Passe **après** la garde d'entrée : la mémoire ne contourne ni le périmètre, ni robots.txt, ni l'autorisation."""
    assert options.memoire is not None
    cle = methodes_gardees.cle_de(adresse, demande.en_texte_de_champs().split(","))
    suivi = options.suivi = Suivi(cle, adresse)
    souvenir, avertissements = options.memoire.lire(cle)
    for ligne in avertissements:
        _dire(f"Mémoire            attention : {ligne}")
    if souvenir is None:
        _dire("Mémoire            rien de gardé pour ce site, cette forme d'adresse et ces champs : plan complet")
        return None
    suivi.souvenir = souvenir
    texte = methodes_gardees.adapter(souvenir, adresse, nom, cible.autorisation)
    try:
        signatures = reparation.Signatures.depuis_dict(souvenir.signatures)
    except (KeyError, TypeError, ValueError):
        signatures = None
    if texte is None or signatures is None:
        return _plan_complet(
            suivi, "elle ne peut pas partir de cette adresse" if texte is None else "signatures illisibles"
        )
    if options.pages_max is not None:
        signatures.volume = 0  # une récolte bornée ne dit rien du volume : pas de « volume chuté » à tort
    try:
        (options.sortie / "recette.yaml").write_text(texte, encoding="utf-8")
        reparation.ecrire(options.sortie, signatures)
    except OSError as erreur:
        return _plan_complet(suivi, f"la sortie n'est pas écrivable : {erreur}")
    _dire(
        f"Mémoire            méthode {souvenir.methode} gardée le {souvenir.maj[:10]} ({souvenir.passes} passe(s) "
        "réussie(s)) : vérifiée sur quelques pages avant de s'en servir"
    )
    return _reprendre(demande, adresse, cible, nom, options, ouvrir, recolter, debut, horloge, suivi)


def _garder_la_methode(
    options: Options,
    suivi: Suivi,
    demande: Demande,
    fabrication: Fabrication,
    signatures: reparation.Signatures | None,
    reussie: bool,
) -> None:
    """La passe réussie (qualité acceptée, récolte propre) met la mémoire à jour ; une passe ratée ne la touche jamais.
    Une écriture impossible est dite, jamais un arrêt."""
    if options.memoire is None:
        return
    if not (reussie and signatures is not None and suivi.propre):
        suivi.ecrite = "mémoire inchangée : la passe n'est pas une réussite propre"
        _dire(f"Mémoire            {suivi.ecrite}")
        return
    brutes = signatures.en_dict()
    if options.pages_max is not None and suivi.souvenir is not None:  # une passe bornée ne baisse pas le volume connu
        brutes["volume"] = max(int(suivi.souvenir.signatures.get("volume", 0) or 0), int(brutes.get("volume", 0)))
    souvenir = methodes_gardees.Souvenir(
        suivi.cle.hote,
        suivi.cle.forme,
        list(suivi.cle.champs),
        demande.collection,
        fabrication.methode.value,
        suivi.adresse,
        fabrication.texte,
        brutes,
        cout=suivi.cout,
    )
    try:
        chemin = options.memoire.ecrire(suivi.cle, souvenir)
    except (methodes_gardees.NonGardable, OSError) as erreur:
        suivi.ecrite = f"méthode pas gardée : {erreur}"
    else:
        suivi.ecrite = f"méthode {fabrication.methode.value} gardée pour la prochaine commande ({chemin})"
    _dire(f"Mémoire            {suivi.ecrite}")


def _reprendre(
    demande: Demande,
    adresse: str,
    cible: Cible,
    nom: str,
    options: Options,
    ouvrir: Callable[[], AbstractContextManager[Services]],
    recolter: Recolter,
    debut: float,
    horloge: Callable[[], float],
    suivi: Suivi | None = None,
) -> int | None:
    """`--reparer` : la recette déjà écrite dans la sortie est reprise. Avant toute récolte, l'échantillon d'aujourd'hui
    (2 ou 3 pages) est relu avec elle : si un champ se vide, change de forme ou ne se trouve plus, si la page suivante
    ou les fiches ne se suivent plus, les champs sont relocalisés par leur signature (ou la méthode refaite), l'ancienne
    recette est gardée, et la récolte part avec la nouvelle : une recette cassée ne récolte pas. Après la récolte, le
    contrôle de qualité (complétude, forme des valeurs, volume) est comparé aux signatures : une casse que l'échantillon
    ne montrait pas est réparée une fois, puis la récolte reprend. Rend None quand il n'y a rien à reprendre (la
    commande fabrique alors la recette comme d'habitude), sinon le code de sortie."""
    recette = options.sortie / "recette.yaml"
    signatures = reparation.lire(options.sortie)
    if not recette.is_file() or signatures is None:
        _dire("[3/6] Réparation   pas de recette avec ses signatures dans la sortie : la recette est fabriquée à neuf")
        return None
    ancien = recette.read_text(encoding="utf-8")
    base = {
        "demande": demande.texte(),
        "champs": demande.en_texte_de_champs(),
        "adresse": adresse,
        "cible": cible.origine,
    }
    journal = options.sortie / "essai.json"
    methode = Methode(signatures.methode) if signatures.methode else Methode.M6
    _dire(
        f"[3/6] Recette      {recette} reprise (version {signatures.version}) : l'échantillon est relu avant la récolte"
    )

    def reparer_une_fois(courant: str, sigs: reparation.Signatures, raison: str | None) -> reparation.Reparation | None:
        """La réparation écrite (None si la recette relit l'échantillon comme avant). `Irreparable` passe."""
        with ouvrir() as services:
            acces = _acces_de_verification(courant, services) if suivi is not None else services.acces

            def refaire() -> Fabrication:
                produit = _produire(services, demande, adresse, cible, nom, options, annoncer=False)
                if produit.fabrication is None:
                    raise Infabricable(produit.motif or "aucune méthode ne donne la recette")
                return produit.fabrication

            try:
                rep = reparation.reparer(
                    courant,
                    sigs,
                    demande.champs,
                    lire=acces.http,
                    rendu=acces.rendu,
                    refaire=refaire,
                    raison=raison,
                    post=acces.post,
                    post_entetes=acces.post_entetes,
                )
            except reparation.SansCasse:
                return None
        version = reparation.ecrire_version(options.sortie, courant, rep, rep.signatures or sigs)
        _dire(
            f"[4/6] Recette      version {version} écrite dans {recette} ; l'ancienne est gardée "
            f"({options.sortie / f'recette.v{version - 1}.yaml'}) ; raison : {rep.raison}"
        )
        for ligne in rep.lignes():
            _dire(f"                   réparation : {ligne}")
        if rep.a_verifier or rep.non_retrouves:
            _dire(
                "                   attention : des champs ne sont pas lus (valeurs mises de côté, rien n'est deviné)"
            )
        return rep

    t_verification, requetes_avant = horloge(), _requetes_envoyees(options)
    if suivi is not None:
        _etape(options, "vérification")
    try:
        rep = reparer_une_fois(ancien, signatures, None)
    except reparation.Irreparable as erreur:
        if suivi is not None:
            return _plan_complet(suivi, str(erreur))
        _dire(f"[4/6] Recette      non réparée : {erreur}")
        return _arreter(
            f"réparation impossible : {erreur}. La recette {recette} est gardée telle quelle, rien n'est récolté"
        )
    reparations: list[dict[str, Any]] = []
    if suivi is not None:
        suivi.verification_s = horloge() - t_verification
        if requetes_avant is not None:
            suivi.verification_requetes = (_requetes_envoyees(options) or 0) - requetes_avant
        perdus = _champs_perdus(rep)
        if perdus:  # une réparation qui retire des champs demandés donne moins que le plan complet : il passe d'abord
            return _plan_complet(suivi, f"la réparation ne retrouve pas {', '.join(perdus)}")
        suivi.etat = "verification_passee" if rep is None else "reparee"
        _dire(_ligne_de_memoire(suivi, rep))
    if rep is None:
        _dire("[4/6] Réparation   l'échantillon se lit comme à la dernière récolte : rien à réparer avant la récolte")
    else:
        signatures = rep.signatures or signatures
        methode = Methode(rep.methode_refaite) if rep.methode_refaite else methode
    t0 = horloge()
    _etape(options, "récolte")
    code = recolter(recette, options.sortie, options.pages_max, tout_refaire=True)
    resume = _resume_de(options.sortie)
    externe = _arret_externe(resume) if code != OK else None
    if externe:
        return _arreter(
            f"la récolte s'arrête sur « {externe} » : ce n'est pas une casse de la recette, rien n'est réparé"
        )
    lignes = _lignes_de(options.sortie, demande.collection)
    casse = reparation.detecter(signatures, resume.get("qualite") or {}, lignes or None)
    if not casse.vide:
        if rep is None:  # l'échantillon ne le montrait pas : une seule réparation, sur ce que la qualité a vu
            _dire(f"[5/6] Réparation   la récolte est cassée : {casse.raison()}")
            courant = recette.read_text(encoding="utf-8")
            try:
                rep = reparer_une_fois(courant, signatures, casse.raison())
            except reparation.Irreparable as erreur:
                if suivi is not None:
                    suivi.recolte_faite = True  # la récolte de la méthode gardée est partie : le plan repart de zéro
                    return _plan_complet(suivi, f"la récolte est cassée et {erreur}")
                _dire(f"[5/6] Recette      non réparée : {erreur}")
                return _arreter(f"réparation impossible : {erreur}. La recette {recette} est gardée telle quelle")
            if rep is not None:
                if suivi is not None and _champs_perdus(rep):
                    suivi.recolte_faite = True
                    return _plan_complet(suivi, f"la réparation ne retrouve pas {', '.join(_champs_perdus(rep))}")
                signatures = rep.signatures or signatures
                methode = Methode(rep.methode_refaite) if rep.methode_refaite else methode
                _etape(options, "récolte")
                code = recolter(recette, options.sortie, options.pages_max, tout_refaire=True)
                if suivi is not None:  # la récolte réparée est jugée à son tour : seule une passe propre est gardée
                    suivi.etat = "reparee"
                    resume = _resume_de(options.sortie)
                    casse = reparation.detecter(
                        signatures, resume.get("qualite") or {}, _lignes_de(options.sortie, demande.collection) or None
                    )
            else:
                _dire(
                    "[5/6] Réparation   la recette relit l'échantillon comme avant : la casse vient du site "
                    f"({casse.raison()})"
                )
        else:
            _dire(
                f"[5/6] Réparation   après réparation, la récolte reste cassée : {casse.raison()} "
                "(pas de nouvel essai en boucle)"
            )
    if suivi is not None:
        suivi.propre = casse.vide
    texte = recette.read_text(encoding="utf-8")
    if (options.sortie / reparation.FICHIER_JOURNAL).is_file():
        reparations = (
            json.loads((options.sortie / reparation.FICHIER_JOURNAL).read_text(encoding="utf-8"))[-1:] if rep else []
        )
    fabrication = Fabrication(methode, lire_texte(texte, "recette reprise"), texte)
    return _fin(
        demande,
        fabrication,
        code,
        options,
        journal,
        base,
        None,
        debut,
        horloge() - t0,
        horloge,
        signatures if rep is not None or casse.vide else None,
        reparations,
    )


def _ligne_de_profil(profil: Profil) -> str:
    page = f"page {profil.page.statut}" if profil.page is not None and profil.page.statut else "page non lue"
    return f"{page} ; recommandation {profil.recommandation} — {profil.raison}"


def _a_lu_des_annonces(essai: Essai) -> bool:
    """Une méthode a lu une page qui n'est pas un défi et en a tiré des enregistrements (Chrome a passé le défi) :
    l'arrêt n'est plus « aucune méthode ne le franchit » (code 3) mais la cause du champ manquant (code 1)."""
    return any(r.enregistrements for r in essai.resultats)


def _motif_d_arret(essai: Essai) -> str | None:
    if essai.retenue is None:
        return essai.avertissement or "aucune méthode n'a donné d'enregistrement"
    if essai.avertissement:
        return (
            f"{essai.avertissement}. Wisp ne devine pas les champs manquants : reformule la demande avec les mots "
            "du site, ou écris la recette à la main (docs/recettes.md)"
        )
    return None


def _essai(
    demande: Demande,
    fabrication: Fabrication,
    recette: Path,
    options: Options,
    recolter: Recolter,
    journal: Path,
    base: dict[str, Any],
    essai: Essai,
    debut: float,
    horloge: Callable[[], float],
) -> int:
    dossier = options.sortie / "essai"
    _etape(options, "récolte")
    # Une ligne à deux niveaux (liste puis fiche) n'est écrite que si sa fiche est lue : une page de liste, puis une
    # fiche par ligne montrée.
    pages = PAGES_ESSAI + 1 if niveaux_par_collection(fabrication.recette) else PAGES_ESSAI
    code = recolter(recette, dossier, pages)
    lignes = _lignes_de(dossier, demande.collection)[:LIGNES_ESSAI]
    _dire(f"Essai : {LIGNES_ESSAI} premières lignes (récolte limitée à {pages} pages, dans {dossier})")
    for ligne in lignes:
        _dire("  " + " | ".join(f"{k} = {v}" for k, v in ligne.items() if not k.startswith("_")))
    if not lignes:
        _dire("  aucune ligne lue")
    requetes = _requetes(options, fabrication)
    _journal(
        journal,
        {
            **base,
            **requetes,
            "essai": essai.en_dict(),
            "methode": _methode_du_journal(fabrication, essai),
            "avertissements": fabrication.avertissements,
            "mode": "essai",
            "secondes": round(horloge() - debut, 2),
        },
    )
    return OK if code == OK and lignes else ALERTE


def _methode_du_journal(fabrication: Fabrication, essai: Essai | None) -> str:
    """La méthode que le journal dit avoir lue : celle que l'essai a retenue (M4 quand M7 a lu la page rendue par
    Chrome, et que les annonces sont dans son bloc JSON), sinon celle de la recette."""
    if essai is not None and essai.retenue is not None:
        return essai.retenue.value
    return fabrication.methode.value


def _fin(
    demande: Demande,
    fabrication: Fabrication,
    code: int,
    options: Options,
    journal: Path,
    base: dict[str, Any],
    essai: Essai | None,
    debut: float,
    recolte_s: float,
    horloge: Callable[[], float],
    signatures: reparation.Signatures | None = None,
    reparations: list[dict[str, Any]] | None = None,
) -> int:
    resume = _resume_de(options.sortie)
    qualite = resume.get("qualite") or {}
    lignes = _lignes_de(options.sortie, demande.collection)
    passes = sorted(options.sortie.glob("passe-*"))
    dossier_passe = passes[-1] if passes else options.sortie
    total = horloge() - debut
    _dire(f"[6/6] Récolte      {len(lignes)} {demande.collection} en {recolte_s:.1f} s (code de sortie {code})")
    verdict = qualite.get("verdict", "non contrôlé")
    _dire(f"Qualité            {_chiffres(qualite)}")
    _dire(f"                   verdict : {verdict}")
    for ligne in [*qualite.get("bloquants", []), *qualite.get("alertes", [])][:10]:
        _dire(f"                   {ligne}")
    fichiers = sorted(p.name for p in dossier_passe.iterdir() if p.suffix in (".csv", ".jsonl", ".md"))
    _dire(f"Sorties            {dossier_passe} : {' · '.join(fichiers)}")
    _dire(f"Temps              {total:.1f} s au total (récolte {recolte_s:.1f} s)")
    requetes = _requetes(options, fabrication)
    _journal(
        options.sortie / "essai.json",
        {
            **base,
            **requetes,
            "essai": essai.en_dict() if essai is not None else None,
            "methode": _methode_du_journal(fabrication, essai),
            "avertissements": fabrication.avertissements,
            **({"reparations": reparations} if reparations else {}),
            **({"memoire": options.suivi.en_dict()} if options.suivi is not None else {}),
            "verdict": verdict,
            "lignes": len(lignes),
            "secondes": round(total, 2),
            "secondes_recolte": round(recolte_s, 2),
        },
    )
    memoire: reparation.Signatures | None = None
    if verdict != "BLOQUÉ" and lignes:  # une récolte réussie : on garde de quoi reconnaître chaque champ (étape 6)
        if signatures is not None:
            memoire = reparation.actualiser(signatures, lignes)
        elif fabrication.modeles:
            memoire = reparation.memoriser(
                fabrication.texte,
                fabrication.modeles,
                lignes,
                methode=fabrication.methode.value,
                collection=demande.collection,
            )
        else:
            memoire = None
        if memoire is not None:
            reparation.ecrire(options.sortie, memoire)
    if options.suivi is not None:
        _garder_la_methode(options, options.suivi, demande, fabrication, memoire, code == OK and verdict != "BLOQUÉ")
    if verdict == "BLOQUÉ":
        return ALERTE
    return code


def _chiffres(qualite: Mapping[str, Any]) -> str:
    """Par collection : lignes lues et retenues, doublons, valeurs douteuses, champs vides (1 − complétude)."""
    morceaux = []
    for nom, c in (qualite.get("collections") or {}).items():
        vides = " ".join(f"{champ} {1 - part:.0%}" for champ, part in (c.get("completude") or {}).items())
        morceaux.append(
            f"{nom} : {c.get('lignes', '?')} lues, {c.get('retenues', '?')} retenues · doublons {c.get('doublons', 0)}"
            f" · valeurs douteuses {c.get('douteuses', 0)} · champs vides : {vides or 'aucun'}"
        )
    return " ; ".join(morceaux) or "aucune collection contrôlée"


# ═══ Une seule commande multi-source (recette qui déclare `sources:`) ═════════════════════════════


def plan_des_sources(recette: Recette, chemin: Path) -> PlanSources:
    """Le plan de sources d'une recette qui déclare `sources:` : la déclaration validée par la recette
    (`recettes.SourceDeclaree` : hôte normalisé, protection déclarée), chaque recette de source résolue par
    rapport au dossier de la recette et vérifiée présente avant toute passe. Lève `PlanInvalide` si une
    recette de source manque ; `cle`, `champs`, `fenetre_s` et `marge` sont les défauts de `PlanSources`
    (aucun champ ne filtre : chaque source est jugée sur sa complétude)."""
    base = Path(chemin).resolve().parent
    sources: list[SourceDecl] = []
    for source in recette.sources:
        recette_source = Path(source.recette)
        if not recette_source.is_absolute():
            recette_source = (base / recette_source).resolve()
        if not recette_source.is_file():
            raise PlanInvalide(f"source {source.nom} : recette introuvable ({recette_source})")
        sources.append(
            SourceDecl(
                nom=source.nom,
                recette=recette_source,
                hote=source.hote,
                protection=Protection[source.protection.upper()],
                cout=source.cout,
                champs=frozenset(source.champs),
                plafond=source.plafond,
            )
        )
    return PlanSources(sources=tuple(sources))


def budget_des_sources(plan: PlanSources) -> BudgetVolume:
    """Le budget de volume par hôte du plan (les plafonds déclarés, la fenêtre et la marge du plan), à l'horloge
    murale `time.time` — jamais `time.monotonic`, qui repart à chaque démarrage — partagé par toutes les sources."""
    plafonds = {source.hote: source.plafond for source in plan.sources if source.plafond is not None}
    return BudgetVolume(plafonds, plan.fenetre_s, plan.marge, horloge=time.time)


def ordre_des_sources(plan: PlanSources) -> tuple[SourceCandidate, ...]:
    """Les sources candidates du plan dans l'ordre de `sources.selectionner` : protection, coût, nom."""
    return tuple(selectionner((source.candidate() for source in plan.sources), plan.champs))


def _lignes_jsonl(chemin: Path) -> list[dict[str, Any]]:
    """Les lignes (objets JSON) d'un `items.jsonl` d'une passe ; vide si le fichier n'existe pas."""
    if not chemin.is_file():
        return []
    lignes: list[dict[str, Any]] = []
    for texte in chemin.read_text(encoding="utf-8").splitlines():
        if not texte.strip():
            continue
        try:
            ligne = json.loads(texte)
        except ValueError:
            continue
        if isinstance(ligne, dict):
            lignes.append(ligne)
    return lignes


def _ligne_fusion(fusion: Fusion, cle: str) -> dict[str, Any]:
    """La ligne fusionnée : les valeurs résolues (`None` sur une divergence : jamais une valeur inventée),
    puis les métadonnées `_statuts` et `_sources`."""
    ligne: dict[str, Any] = {cle: fusion.cle}
    for nom, champ in fusion.champs.items():
        ligne[nom] = champ.valeur
    ligne["_statuts"] = {nom: champ.statut for nom, champ in fusion.champs.items()}
    ligne["_sources"] = sorted({o.source for champ in fusion.champs.values() for o in champ.origines})
    return ligne


def _rapport_des_divergences(fusions: Sequence[Fusion], noms_sources: Sequence[str]) -> str:
    """Le rapport de la fusion : le compte par statut, puis chaque divergence avec les valeurs de chaque source."""
    statuts = ("accord", "majorite", "unique", "divergence", "absent")
    compte = dict.fromkeys(statuts, 0)
    for fusion in fusions:
        for champ in fusion.champs.values():
            compte[champ.statut] = compte.get(champ.statut, 0) + 1
    avec = [fusion for fusion in fusions if fusion.divergences]
    lignes = [
        "# Fusion de sources",
        "",
        f"{len(fusions)} entité(s) · {len(noms_sources)} source(s) : {', '.join(noms_sources)}",
        "",
        "| statut | champs |",
        "|---|---|",
        *(f"| {s} | {compte[s]} |" for s in statuts if compte[s]),
        "",
        f"**{len(avec)} entité(s) avec au moins une divergence.**",
    ]
    if avec:
        lignes += ["", "## Divergences", ""]
        for fusion in avec:
            for nom in fusion.divergences:
                champ = fusion.champs[nom]
                valeurs = " · ".join(
                    f"{observation.source} = {json.dumps(observation.valeur, ensure_ascii=False)}"
                    for observation in champ.origines
                )
                lignes.append(f"- `{fusion.cle}` · **{nom}** : {valeurs}")
    return "\n".join(lignes) + "\n"


def _derniere_passe_de_source(dossier_source: Path) -> dict[str, Any] | None:
    """Le `resume.json` de la dernière passe écrite d'une source (`<sortie>/<nom>/passe-NNN/resume.json`), ou
    `None` s'il n'y en a pas : source laissée à son seuil dès le début ou refusée avant le site (aucune passe
    écrite), fichier absent ou illisible. Jamais une valeur devinée."""
    if not dossier_source.is_dir():
        return None
    passes: list[tuple[int, Path]] = []
    for chemin in dossier_source.glob("passe-*"):
        numero = chemin.name[len("passe-") :]
        if chemin.is_dir() and numero.isdigit():
            passes.append((int(numero), chemin))
    if not passes:
        return None
    _, derniere = max(passes)
    fichier = derniere / "resume.json"
    if not fichier.is_file():
        return None
    try:
        resume = json.loads(fichier.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return resume if isinstance(resume, dict) else None


def _bilan_de_la_commande(
    sortie: Path,
    plan: PlanSources,
    bilan: BilanSources,
    resultats: Mapping[str, ResultatSource],
    fusion: dict[str, int] | None,
) -> dict[str, Any]:
    """Le bilan de qualité de la commande multi-source : une ligne par source, dans l'ordre de `selectionner`
    (celui de `bilan.essais`) — `nom`, `hote`, `code`, `retenue`, `raison` (celle de `multisource.decrire`),
    `pages` demandées, `enregistrements` et `qualite` relus dans le `resume.json` de la dernière passe de la
    source (le verdict et les chiffres, `None` s'il n'y en a pas : aucune valeur inventée) —, et le recoupement :
    `fusion` `{entites, divergences}` (entités recoupées, champs en divergence), ou `None` s'il n'y a rien à
    recouper."""
    par_nom = {source.nom: source for source in plan.sources}
    retenues = set(bilan.retenues)
    lignes: list[dict[str, Any]] = []
    for essai in bilan.essais:
        resume = _derniere_passe_de_source(sortie / essai.nom)
        pages = 0
        if resume is not None and isinstance(resume.get("pages"), dict):
            faites = resume["pages"].get("faites")
            if isinstance(faites, int) and not isinstance(faites, bool):
                pages = faites
        elif essai.nom in resultats:
            pages = resultats[essai.nom].requetes  # la passe n'a pas écrit son resume.json : ses pages demandées
        qualite = resume.get("qualite") if resume is not None else None
        lignes.append(
            {
                "nom": essai.nom,
                "hote": par_nom[essai.nom].hote,
                "code": essai.code,
                "retenue": essai.nom in retenues,
                "raison": essai.raison,
                "pages": pages,
                "enregistrements": resume.get("enregistrements") if resume is not None else None,
                "qualite": qualite if isinstance(qualite, dict) else None,
            }
        )
    return {"sources": lignes, "fusion": fusion}


def _ecrire_bilan_de_la_commande(
    sortie: Path,
    plan: PlanSources,
    bilan: BilanSources,
    resultats: Mapping[str, ResultatSource],
    fusion: dict[str, int] | None,
) -> None:
    """Écrit `<sortie>/resume.json` : le bilan de qualité de la commande (une ligne par source, `fusion`)."""
    contenu = _bilan_de_la_commande(sortie, plan, bilan, resultats, fusion)
    sortie.mkdir(parents=True, exist_ok=True)
    (sortie / "resume.json").write_text(json.dumps(contenu, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def lancer_sources(
    plan: PlanSources,
    lancer: Callable[[SourceDecl], ResultatSource],
    sortie: Path,
    *,
    budget: BudgetVolume | None = None,
    ecrire: Callable[[str], None] = _dire,
) -> int:
    """Une seule commande multi-source : essaie les sources du plan dans l'ordre de `sources.selectionner`, avec
    un seul budget de volume par hôte (`BudgetVolume`) — chaque source à son seuil est laissée et la suivante est
    essayée, jamais d'insistance —, puis recoupe ce que les sources retenues ont rendu.

    `lancer(source)` joue une passe de la source (`parcours`, avec `Options.budget` : chaque page demandée y est
    comptée et la passe s'arrête à son seuil) et rend ce qui a été lu ; `compter=False` est passé à
    `multisource.executer` : le budget n'est compté qu'une fois (par le parcours). Une ligne par source est
    écrite (`multisource.decrire`, la source et la divergence dite) ; `fusion.jsonl` et `divergences.md` vont dans
    `sortie / "fusion"` (aucune valeur inventée : une divergence rend `None`). Le bilan de qualité de la commande
    est écrit dans `sortie / "resume.json"` : une ligne par source (`sources`, dans l'ordre de `selectionner` :
    `nom`, `hote`, `code`, `retenue`, `raison`, `pages` demandées, `enregistrements` et `qualite` relus dans le
    `resume.json` de la dernière passe de la source, `None` s'il n'y en a pas) et le recoupement (`fusion`
    `{entites, divergences}`, `None` s'il n'y a rien à recouper). Rend 0 avec au moins une source retenue, 1
    sinon."""
    if not selectionner((source.candidate() for source in plan.sources), plan.champs):
        ecrire("Aucune source ne couvre les champs demandés.")
        _ecrire_bilan_de_la_commande(sortie, plan, BilanSources(arret="aucune"), {}, None)
        return 1
    donnees: dict[str, Any] = {}
    resultats: dict[str, ResultatSource] = {}

    def lancer_et_garder(source: SourceDecl) -> ResultatSource:
        resultat = lancer(source)
        resultats[source.nom] = resultat
        if resultat.donnees is not None:
            donnees[source.nom] = resultat.donnees
        return resultat

    bilan = executer(plan, lancer_et_garder, budget=budget, toutes=True, compter=False)
    for ligne in decrire(bilan):
        ecrire(ligne)
    if not bilan.retenues:
        _ecrire_bilan_de_la_commande(sortie, plan, bilan, resultats, None)
        return 1
    retenues = sources_retenues(plan, bilan)
    ecrire(f"Sources retenues : {', '.join(source.nom for source in retenues)}")
    if len(retenues) < 2:
        ecrire(f"Une seule source retenue ({retenues[0].nom}) : rien à recouper.")
        _ecrire_bilan_de_la_commande(sortie, plan, bilan, resultats, None)
        return 0
    par_source: dict[str, list[dict[str, Any]]] = {}
    for source in retenues:
        lignes = donnees.get(source.nom)
        if isinstance(lignes, Path):
            lignes = _lignes_jsonl(lignes)
        if lignes:
            par_source[source.nom] = [dict(ligne) for ligne in lignes]
    if len(par_source) < 2:
        ecrire("Une seule source a rendu des données : rien à recouper.")
        _ecrire_bilan_de_la_commande(sortie, plan, bilan, resultats, None)
        return 0
    fusions = recouper_entites(par_source, plan.cle)
    dossier = sortie / "fusion"
    dossier.mkdir(parents=True, exist_ok=True)
    (dossier / "fusion.jsonl").write_text(
        "".join(json.dumps(_ligne_fusion(fusion, plan.cle), ensure_ascii=False) + "\n" for fusion in fusions),
        encoding="utf-8",
    )
    texte = _rapport_des_divergences(fusions, list(par_source))
    (dossier / "divergences.md").write_text(texte, encoding="utf-8")
    avec = sum(1 for fusion in fusions if fusion.divergences)
    ecrire(f"Fusion : {len(fusions)} entité(s), {avec} avec divergence(s) — {dossier / 'divergences.md'}")
    recoupement = {"entites": len(fusions), "divergences": sum(len(f.divergences) for f in fusions)}
    _ecrire_bilan_de_la_commande(sortie, plan, bilan, resultats, recoupement)
    return 0
