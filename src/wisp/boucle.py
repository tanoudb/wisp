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
from collections.abc import Callable, Mapping
from contextlib import AbstractContextManager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from . import reparation
from .demande import Demande, comprendre
from .fabrique import Fabrication, Infabricable, fabriquer
from .hotes import normaliser
from .parcours import Reponse, nettoyer
from .plan import Acces, Essai, Methode, dresser_plan, essayer
from .profil import Profil, chemin_et_requete, profiler
from .recettes import _est_local, lire_texte, niveaux_par_collection
from .requetes import Compteur
from .robots_lecteur import LecteurRobots
from .rythme import RYTHME_PAR_DEFAUT
from .transport import Choix

OK, ALERTE, USAGE = 0, 1, 2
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
    """Ce que la commande peut demander à l'extérieur, une fois la garde passée (les vrais : `cli._demande`)."""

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


def _etape(options: Options, nom: str) -> None:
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


def _arreter(raison: str) -> int:
    import sys

    print(nettoyer(f"Arrêt : {raison}"), file=sys.stderr)
    return ALERTE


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
    with ouvrir() as services:
        produit = _produire(services, demande, adresse, cible, nom, options)
    if produit.essai is None:
        return _arreter(produit.motif or "aucune méthode à essayer")
    essai, fabrication, motif = produit.essai, produit.fabrication, produit.motif
    _dire(f"[4/6] Méthodes     essai sur échantillon : {essai.pages} pages, {essai.secondes:.2f} s")
    for ligne in essai.journal()[:-1]:
        _dire(f"   {ligne}")
    journal = options.sortie / "essai.json"
    base = {
        "demande": texte,
        "champs": demande.en_texte_de_champs(),
        "adresse": adresse,
        "cible": cible.origine,
        "rythme": rythme_servi(cible, options) or "libre",
    }
    if fabrication is None:
        _journal(journal, {**base, "essai": essai.en_dict(), "arret": motif})
        _dire(f"[5/6] Recette      non écrite : {motif}")
        return _arreter(motif or "recette non fabriquée")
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
    code = recolter(recette, options.sortie, options.pages_max)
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
    if not plan:
        return _Produit(None, None, f"le profil dit d'arrêter ({profil.raison}) : aucune méthode à essayer")
    _etape(options, "essai")
    acces = services.acces_de_defi() if _defi_vu(profil, services) else services.acces
    essai = essayer(plan, demande.champs, acces, seuils=options.seuils)
    fabrication: Fabrication | None = None
    motif = _motif_d_arret(essai)
    if motif is None:
        try:
            etape = next(e for e in plan if e.methode == essai.retenue)
            fabrication = fabriquer(
                etape,
                demande.champs,
                adresse=adresse,
                nom=nom,
                collection=demande.collection,
                autorisation=cible.autorisation,
                lire=acces.http,
                post=acces.post,
                rendu=acces.rendu,
                rendu_charge=acces.rendu_charge,
                lire_entetes=acces.lire_entetes,
                rendu_identite=acces.rendu_identite,
                resoudre_defis=options.resoudre_defis,
                seuils=options.seuils,
                rythme=rythme_servi(cible, options),
                concurrence=options.concurrence,
                transport=choix,
            )
        except Infabricable as erreur:
            motif = str(erreur)
    return _Produit(essai, fabrication, motif)


def _arret_externe(resume: Mapping[str, Any]) -> str | None:
    """Un défi, un refus ou une limite n'est pas une casse de la recette : la sentinelle a arrêté la passe (`arret` du
    résumé, avec son signe) et c'est elle, avec l'escalade, qui répond."""
    arret = resume.get("arret")
    if isinstance(arret, dict) and arret:
        return str(arret.get("signe") or "alerte de la sentinelle")
    return None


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
                    lire=services.acces.http,
                    rendu=services.acces.rendu,
                    refaire=refaire,
                    raison=raison,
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

    try:
        rep = reparer_une_fois(ancien, signatures, None)
    except reparation.Irreparable as erreur:
        _dire(f"[4/6] Recette      non réparée : {erreur}")
        return _arreter(
            f"réparation impossible : {erreur}. La recette {recette} est gardée telle quelle, rien n'est récolté"
        )
    reparations: list[dict[str, Any]] = []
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
                _dire(f"[5/6] Recette      non réparée : {erreur}")
                return _arreter(f"réparation impossible : {erreur}. La recette {recette} est gardée telle quelle")
            if rep is not None:
                signatures = rep.signatures or signatures
                methode = Methode(rep.methode_refaite) if rep.methode_refaite else methode
                _etape(options, "récolte")
                code = recolter(recette, options.sortie, options.pages_max, tout_refaire=True)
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
            "methode": fabrication.methode.value,
            "avertissements": fabrication.avertissements,
            "mode": "essai",
            "secondes": round(horloge() - debut, 2),
        },
    )
    return OK if code == OK and lignes else ALERTE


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
            "methode": fabrication.methode.value,
            "avertissements": fabrication.avertissements,
            **({"reparations": reparations} if reparations else {}),
            "verdict": verdict,
            "lignes": len(lignes),
            "secondes": round(total, 2),
            "secondes_recolte": round(recolte_s, 2),
        },
    )
    if verdict != "BLOQUÉ" and lignes:  # une récolte réussie : on garde de quoi reconnaître chaque champ (étape 6)
        if signatures is not None:
            memoire: reparation.Signatures | None = reparation.actualiser(signatures, lignes)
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
