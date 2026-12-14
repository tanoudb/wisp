"""La récolte partagée entre identités : `wisp recolte lancer|reprendre … --identites a,b,c`.

Chaque identité est un profil Chrome à elle, dans son processus, à son rythme et avec ses hasards
(`wisp.gestionnaire`) ; la file de pages est commune, une page n'est tenue que par une identité à la fois.
`_lancer_partage` ouvre la passe, `_reprendre_partage` la continue (identités de la passe ou `--identites`, les
bannies écartées), `_faire_vivre` supervise les processus, remplace une identité bannie ou retirée
(`_renouveleur`) et clôt la passe. `_travailleur_identite` est la vie d'une identité dans son processus ;
`_retrait_appris` lui donne le point `retrait` appris (modèle des identités usées, journalisé dans la mémoire).
`_rythme` et `_politique` viennent de la ligne, sinon de la recette ; `_reveil_de_la_file` réveille une identité qui
attend la file.
"""

from __future__ import annotations

import argparse
import dataclasses
import functools
import random
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any

from ... import gestionnaire
from ... import memoire as memoire_des_sites
from ...etat import Etat
from ...godmode import AVERTISSEMENT, reglages_ouverts
from ...identite import lire_etat
from ...lecture import LectureHumaine
from ...parcours import (
    Bilan,
    Options,
    Parcours,
    RefusParcours,
    Verrou,
    mode_sensible_de_la_reprise,
    robots_respecte_dans,
)
from ...recettes import Recette, lire_texte
from ...reglage_defis import ReglageDefis
from ...reglages import Reglages
from .. import moteurs
from ..commun import (
    _code,
    _dire_sensible,
    _dossier,
    _hotes_de_la_ligne,
    _identifiant_sensible,
    _options_reprise,
    _tranche,
    _types_exclus,
)
from .etat_de_passe import (
    _defis_de_la_passe,
    _hotes_de_la_passe,
    _passe_en_godmode,
    _passe_en_strict,
    _recette_de_la_passe,
)

EN_FILS = False  # tests : les identités dans des fils au lieu de processus neufs
ATTENTE_FILE_S = gestionnaire.ATTENTE_FILE_S  # rien à prendre : la file est relue après
PLAFOND_VISITE_S = gestionnaire.PLAFOND_VISITE_S  # une visite qui dure plus longtemps est coupée, avec un message
LECTURE_PARTAGEE = LectureHumaine()  # chaque visite lit avec des durées de page dispersées et des retours à la liste


def _sans_identites(args: argparse.Namespace) -> None:
    """Les réglages du rythme d'une identité ne vont qu'avec `--identites` : sans, un refus (rien d'ignoré)."""
    reglages = (
        ("--pages-visite", args.pages_visite),
        ("--ecart", args.ecart),
        ("--plage", args.plage),
        ("--renouveler", args.renouveler),
        ("--seuil-usure", args.seuil_usure),
    )
    for option, valeur in reglages:
        if valeur is not None:
            raise RefusParcours(f"{option} ne va qu'avec `--identites` (récolte partagée entre identités)")


def _noms_identites(valeur: str) -> list[str]:
    return [nom.strip() for nom in valeur.split(",") if nom.strip()]


def _rythme(args: argparse.Namespace) -> gestionnaire.Rythme:
    """Le rythme des identités : l'ordonnanceur de visites par défaut ; `--pages-visite`, `--ecart` (minutes) et
    `--plage` (heures « 8-23 », « 0-24 » : à toute heure) le fixent pour un essai. Les plafonds par heure et par jour
    restent."""
    if args.pages_visite is not None and args.pages_visite < 1:
        raise RefusParcours("--pages-visite : au moins 1")
    if args.ecart is not None and args.ecart < 0:
        raise RefusParcours("--ecart : un nombre de minutes, positif")
    plage = None
    if args.plage is not None:
        debut, tiret, fin = args.plage.partition("-")
        try:
            plage = (int(debut), int(fin))
        except ValueError:
            plage = None
        if not tiret or plage is None or not 0 <= plage[0] < plage[1] <= 24:
            raise RefusParcours(f"--plage attend deux heures « A-B » (0 ≤ A < B ≤ 24), reçu « {args.plage} »")
    return gestionnaire.Rythme(pages=args.pages_visite, ecart_min=args.ecart, plage=plage)


def _politique(
    args: argparse.Namespace, recette: Recette, gardee: dict[str, Any] | None = None
) -> gestionnaire.Politique:
    """Le renouvellement des identités tombées et le seuil d'usure : la clé `renouvellement` de la recette (ou, à la
    reprise, la politique gardée dans la passe), que `--renouveler` et `--seuil-usure` l'emportent."""
    if args.renouveler is not None and args.renouveler < 0:
        raise RefusParcours("--renouveler : un nombre d'identités neuves, au moins 0 (0 : jamais)")
    if args.seuil_usure is not None and args.seuil_usure <= 0:
        raise RefusParcours("--seuil-usure : un nombre positif")
    politique = gestionnaire.politique_de(
        recette, renouveler=args.renouveler, seuil_usure=args.seuil_usure, gardee=gardee
    )
    gestionnaire.controler_reserve(politique)
    return politique


def _refus_partage(args: argparse.Namespace, nom_moteur: str) -> None:
    if getattr(args, "identite", None) is not None:  # `reprendre` n'a pas cette option
        raise RefusParcours("--identite (une seule identité) et --identites (récolte partagée) ne vont pas ensemble")
    if nom_moteur != "navigateur":
        raise RefusParcours(
            "--identites ne va qu'avec le moteur navigateur (`--moteur navigateur`) : chaque identité est un profil "
            "Chrome à elle"
        )
    if args.pages_max is not None:
        raise RefusParcours(
            "--pages-max ne va pas avec --identites : `--pages-visite N` borne une visite, `bornes.pages_max` de la "
            "recette borne toute la récolte"
        )


def _lancer_partage(
    args: argparse.Namespace,
    reglages: Reglages,
    chemin: Path,
    recette: Recette,
    texte: str,
    defis: ReglageDefis,
    hotes_en_plus: tuple[str, ...] = (),
) -> int:
    """`wisp recolte lancer <recette> --moteur navigateur --identites a,b,c` : une passe neuve, partagée par les
    identités, chacune dans son processus, à son rythme, jusqu'à la fin de la récolte."""
    _refus_partage(args, args.moteur or recette.moteur)
    rythme = _rythme(args)
    politique = _politique(args, recette)
    identites, _ = gestionnaire.controler_identites(_noms_identites(args.identites), recette)
    options = Options(
        tranche=_tranche(args.tranche),
        sans=_types_exclus(args.sans),
        tout_refaire=args.tout_refaire,
        respecter_robots=args.robots,
        sans_cache=args.sans_cache,
        proxy_robots=args.proxy_robots,
        user_agent_robots=args.user_agent_robots,
        lecture=LECTURE_PARTAGEE,
        defis=defis,
        hotes_en_plus=hotes_en_plus,
        memoire=not args.sans_memoire,
        source=args.source,
        sensible=_identifiant_sensible(args),
        cerveau=args.cerveau,
        sans_modele=args.sans_modele,  # `--exploration` reste refusée avec `--identites` (`_verifier_exploration`)
        godmode=getattr(args, "godmode", False),
        strict=getattr(args, "strict", False),
    )
    if getattr(args, "godmode", False):
        print(AVERTISSEMENT, flush=True)
    _dire_sensible(options.sensible, ecrit=options.memoire)
    modele = Parcours(
        recette,
        texte,
        str(chemin.resolve()),
        moteurs.construire_moteur(
            "navigateur", recette, reglages, defis=defis
        ),  # sa seule description : rien n'est lancé
        _dossier(args, recette.nom),
        options,
        options_reprise=_options_reprise(args),
    )
    verrou = modele.ouvrir_passe_partagee({i.nom: i.proxy_masque for i in identites}, politique.donnees())
    return _faire_vivre(modele, verrou, identites, rythme, reglages, args, politique)


def _reprendre_partage(args: argparse.Namespace, reglages: Reglages, dossier: Path, passe: dict[str, Any]) -> int:
    """`wisp recolte reprendre <nom>` d'une passe partagée : avec les identités de la passe (ou `--identites`), sans les
    bannies, qui ne resservent jamais."""
    _refus_partage(args, "navigateur")
    if _passe_en_godmode(passe):
        reglages = reglages_ouverts(reglages)
    rythme = _rythme(args)
    nouveaux = _hotes_de_la_ligne(args)
    recette, texte = _recette_de_la_passe(passe, en_plus=nouveaux, dire=True)
    if args.identites is not None:
        noms = _noms_identites(args.identites)
    else:
        etat = Etat(dossier / "etat.sqlite3")
        try:
            noms = [i["nom"] for i in etat.identites(passe["numero"])]
        finally:
            etat.fermer()
    politique = _politique(args, recette, (passe["options"] or {}).get("renouvellement"))
    identites, ecartees = gestionnaire.controler_identites(noms, recette, ecarter_bannies=True)
    if not identites and politique.max == 0:
        raise RefusParcours(
            f"toutes les identités sont bannies ou retirées ({', '.join(ecartees)}) : une identité tombée ne "
            f"resservira jamais ; `uv run wisp recolte reprendre {passe['recette']}{_options_reprise(args)} "
            "--identites <nouvelles>`, ou `--renouveler N` pour en créer"
        )
    gardees = passe["options"] or {}
    defis = _defis_de_la_passe(passe, recette)
    options = Options(
        tranche=dict(gardees.get("tranche", {})),
        sans=tuple(gardees.get("sans", ())),
        respecter_robots=robots_respecte_dans(gardees),
        sans_cache=bool(gardees.get("sans_cache", False)),
        proxy_robots=gardees.get("proxy_robots"),
        user_agent_robots=gardees.get("user_agent_robots"),
        tout_refaire=bool(gardees.get("tout_refaire", False)),
        lecture=LECTURE_PARTAGEE,
        defis=defis,
        hotes_en_plus=_hotes_de_la_passe(passe, nouveaux),
        memoire=bool(gardees.get("memoire", True)) and not args.sans_memoire,
        source=gardees.get("source"),
        sensible=mode_sensible_de_la_reprise(gardees, args.sensible),
        cerveau=args.cerveau if args.cerveau is not None else gardees.get("cerveau"),
        sans_modele=bool(gardees.get("sans_modele", False)),
        godmode=_passe_en_godmode(passe),
        strict=_passe_en_strict(passe),
    )
    if options.godmode:
        print(AVERTISSEMENT, flush=True)
    if options.sensible is not None:
        print(f"Mission sensible « {options.sensible} » (mode gardé dans l'état de la passe) : la mémoire partagée "
              "n'est que lue, les épisodes vont dans la mémoire à part.", flush=True)  # fmt: skip
    modele = Parcours(
        recette,
        texte,
        passe["chemin_recette"],
        moteurs.construire_moteur("navigateur", recette, reglages, defis=defis),
        dossier,
        options,
        options_reprise=_options_reprise(args),
    )
    verrou = modele.reprendre_passe_partagee({i.nom: i.proxy_masque for i in identites}, politique.donnees())
    try:
        for nom in ecartees:
            print(f"Identité {nom} écartée : bannie ou retirée, elle ne resservira jamais.", flush=True)
        # Une coupure entre un bannissement et la création de la neuve : la remplaçante manquante est créée ici, dans
        # la limite du budget (celui déjà consommé est compté dans l'état de la passe).
        renouveleur = _renouveleur(modele, politique, reglages, args, rythme)
        tombees = [nom for nom in ecartees if nom in modele.noms_identites()]
        identites = [*identites, *renouveleur.remplacer_les_tombees(tombees, modele.identites_remplacees())]
        if not identites:
            raise RefusParcours(
                f"toutes les identités sont bannies ou retirées ({', '.join(ecartees)}) et aucune identité neuve : "
                f"{renouveleur.dernier_motif or 'renouvellement non demandé'} ; `uv run wisp recolte reprendre "
                f"{passe['recette']}{_options_reprise(args)} --identites <nouvelles>`"
            )
    except BaseException:
        verrou.liberer()
        raise
    return _faire_vivre(modele, verrou, identites, rythme, reglages, args, politique, renouveleur)


def _faire_vivre(
    modele: Parcours,
    verrou: Verrou,
    identites: list[gestionnaire.IdentiteDeRecolte],
    rythme: gestionnaire.Rythme,
    reglages: Reglages,
    args: argparse.Namespace,
    politique: gestionnaire.Politique,
    renouveleur: gestionnaire.Renouveleur | None = None,
) -> int:
    """Chaque identité dans son processus (`gestionnaire.superviser`), le verrou de la récolte tenu jusqu'au bout ;
    une identité bannie ou retirée est remplacée par une neuve tant que le budget le permet (`politique`) ; puis la
    passe est close (pages encore tenues remises en file, exports, `resume.json`)."""
    try:
        renouveleur = renouveleur or _renouveleur(modele, politique, reglages, args, rythme)
        taches = {i.nom: _tache_de(modele, i, rythme, reglages, args, politique) for i in identites}
        print(
            f"Récolte partagée : {len(identites)} identité(s) ({', '.join(taches)}), une file commune, une page à "
            "une seule identité à la fois"
            + (f", jusqu'à {politique.max} renouvellement(s)." if politique.max else "."),
            flush=True,
        )
        try:
            fins = gestionnaire.superviser(taches, en_fils=EN_FILS, remplacer=renouveleur)
        except KeyboardInterrupt:
            fins = {nom: "interrompue" for nom in taches}
        return _code(modele.cloturer_partage(fins, renouveleur.dernier_motif))
    finally:
        verrou.liberer()


def _tache_de(
    modele: Parcours,
    identite: gestionnaire.IdentiteDeRecolte,
    rythme: gestionnaire.Rythme,
    reglages: Reglages,
    args: argparse.Namespace,
    politique: gestionnaire.Politique,
) -> Callable[[], str]:
    """La tâche d'une identité (sa vie, dans son processus) : tout ce qu'elle reçoit se sérialise (`spawn`)."""
    return functools.partial(
        _travailleur_identite,
        modele.chemin_recette,
        modele.texte_recette,
        str(modele.dossier),
        modele.options,
        identite.nom,
        identite.graine,
        rythme,
        ATTENTE_FILE_S,
        reglages,
        _options_reprise(args),
        politique.seuil_usure,
        None if EN_FILS else PLAFOND_VISITE_S,  # en fils (tests) sortir tuerait le processus de test
    )


def _renouveleur(
    modele: Parcours,
    politique: gestionnaire.Politique,
    reglages: Reglages,
    args: argparse.Namespace,
    rythme: gestionnaire.Rythme,
) -> gestionnaire.Renouveleur:
    def ecran(message: str) -> None:
        print(message, flush=True)

    return gestionnaire.Renouveleur(
        politique,
        modele.recette,
        modele,
        lambda identite: _tache_de(modele, identite, rythme, reglages, args, politique),
        ecran,
    )


def _reveil_de_la_file(dossier: str) -> Callable[[], bool]:
    """L'événement qui réveille une identité qui attend la file (`gestionnaire.vie_d_une_identite`) : une page est
    revenue en file (liens trouvés, page rendue par une identité qui s'arrête), ou plus aucune page n'est tenue par
    personne (la récolte est finie : l'identité peut conclure). Lu dans l'état partagé ; une lecture impossible (base
    occupée) n'est pas un événement."""
    chemin = Path(dossier) / "etat.sqlite3"

    def reveil() -> bool:
        if not chemin.is_file():
            return False
        etat = Etat(chemin)
        try:
            passe = etat.derniere_passe()
            if passe is None:
                return False
            compteurs = etat.compteurs(passe["numero"])
            return compteurs["a_faire"] > 0 or compteurs["en_cours"] == 0
        except Exception:  # noqa: BLE001 — base occupée ou en cours d'écriture : le pas suivant relira
            return False
        finally:
            etat.fermer()

    return reveil


def _travailleur_identite(
    chemin_recette: str,
    texte: str,
    dossier: str,
    options: Options,
    nom: str,
    graine: int,
    rythme: gestionnaire.Rythme,
    attente_file_s: float,
    reglages: Reglages,
    options_reprise: str,
    seuil_usure: float | None = None,
    plafond_visite_s: float | None = None,
) -> str:
    """La vie d'une identité (dans son processus) : chaque visite construit SON moteur (son profil Chrome, son proxy) et
    lit la file commune ; ses hasards viennent de SA graine. Usée (`seuil_usure`), elle est retirée avant le site."""
    recette = lire_texte(texte, source=chemin_recette, sans_autorisation=options.godmode)

    def ecran(message: str) -> None:
        print(f"[{nom}] {message}", flush=True)

    def visiter(pages: int, alea: random.Random) -> Bilan:
        moteur = moteurs.construire_moteur("navigateur", recette, reglages, identite=nom, defis=options.defis)
        parcours = Parcours(
            recette,
            texte,
            chemin_recette,
            moteur,
            Path(dossier),
            dataclasses.replace(options),
            ecran=ecran,
            alea=alea,
            options_reprise=options_reprise,
        )
        with gestionnaire.garde_de_visite(nom, plafond_visite_s, ecran):
            return parcours.visiter_partage(nom, pages)

    retrait, fermer_journal = _retrait_appris(options, recette, texte, nom, ecran)
    try:
        return gestionnaire.vie_d_une_identite(
            nom, graine, visiter, rythme, attente_file_s=attente_file_s, ecran=ecran, seuil_usure=seuil_usure,
            reveil=_reveil_de_la_file(dossier), decideur_retrait=retrait,
        )  # fmt: skip
    finally:
        fermer_journal()


def _retrait_appris(
    options: Options, recette: Recette, texte: str, nom: str, ecran: Callable[[str], None]
) -> tuple[Callable[[dict[str, Any]], bool | None] | None, Callable[[], None]]:
    """Le point `retrait` appris, entre deux visites d'une identité : `(décideur, fermer le journal)`, ou
    `(None, rien)` : `--sans-modele`, mission sensible (rien n'y entre dans un jeu d'entraînement), aucun modèle
    actif ou illisible. La décision est journalisée dans la mémoire (hôte : le premier de la recette ; identité
    hachée), sauf pour une identité marquée sensible ; les résultats se rattachent à l'entraînement. La garde est
    `retrait_final`."""
    rien: tuple[None, Callable[[], None]] = (None, lambda: None)
    if options.sans_modele or options.sensible is not None:
        return rien
    try:
        from ...ia.chargeur import charger_decideur
        from ...ia.retrait import decideur_de_retrait

        modele = charger_decideur(alerte=ecran)
        if modele is None:
            return rien
        journal: dict[str, Any] = {}

        def noter(d: Any) -> None:
            if not options.memoire:
                return
            if "producteur" not in journal:
                # Une identité sensible n'écrit rien dans la mémoire partagée (ni passe, ni décision), et le contrôle
                # vient AVANT toute écriture ; l'identifiant de passe est opaque (jamais le nom de l'identité).
                if (lire_etat(nom) or {}).get("sensible"):
                    return
                from ...memoire.ecrivain import Ecrivain
                from ...memoire.producteur import Producteur, commit_de_wisp
                from ...parcours import _empreinte

                passe = f"retrait-{uuid.uuid4()}"
                ecrivain = Ecrivain(memoire_des_sites.chemins(None).partagee)
                ecrivain.debut_passe(passe, recette.nom, sensible=False)
                journal["producteur"] = Producteur(
                    ecrivain, recette.nom, passe, options.source, commit_de_wisp(), _empreinte(texte),
                    identite=nom, taire_identite=False,
                )  # fmt: skip
            if "producteur" in journal:
                journal["producteur"].decision(d, sorted(recette.hotes)[0], identite=nom)

        def fermer() -> None:
            producteur = journal.pop("producteur", None)
            if producteur is not None and producteur.ecrivain is not None:
                producteur.ecrivain.fin_passe(producteur.passe)
                producteur.ecrivain.fermer()

        return decideur_de_retrait(modele, noter), fermer
    except Exception:  # noqa: BLE001 — un modèle ou un journal qui plante : la règle d'usure seule
        return rien
