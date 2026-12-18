"""La commande sans groupe, `wisp "<demande>" <adresse>` : de la demande à la recette et à la récolte.

`_demande` (guide `docs/demande.md`) : la garde d'autorisation et robots.txt d'abord, puis la demande en champs
typés, le profil, le plan, l'essai, la recette, la récolte, le contrôle de qualité et les exports (`wisp.boucle`).
Ici : les vrais moteurs, le registre des cibles (`autorisations.yaml`), les pages gardées et la mémoire des méthodes.
`_demande_avec_pages` tient le seul moteur de toute la commande (une connexion gardée par hôte, la mémoire des pages)
et un seul Chrome à la fois (`_Chromes`) : celui du profil, du défi (M7) puis de l'identité (M8, `--identite`).
`construire_parser_demande` décrit la commande.
"""

from __future__ import annotations

import argparse
import contextlib
import dataclasses
import json
import os
import re
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from .. import methodes_gardees, pages_gardees
from ..entetes_locaux import entetes_du_chrome_local
from ..fabrique import CONCURRENCE_AUTO
from ..identite import IdentiteRefusee
from ..identite import verifier_nom as verifier_nom_identite
from ..navigateur import MoteurNavigateur
from ..pages_lues import PAUSE_ENTRE_FICHES_S, LecteurDeFiches, MoteurDePagesLues, PagesLues
from ..parcours import RefusParcours
from ..plan import Acces, Methode, sous_garde
from ..profil import AGENT as AGENT_PROFIL
from ..profil import chemin_et_requete
from ..rapide import MoteurPrete, MoteurRapide
from ..recettes import CONCURRENCE_MAX, NOMS_DE_RYTHME, _est_local
from ..reglages import Reglages, outputs
from ..requetes import CachePages, Compteur
from ..rythme import RYTHME_PAR_DEFAUT
from ..transport import Choix, choisir
from . import moteurs
from .commun import (
    USAGE,
    _defis_de_la_ligne,
    _err,
    _lignes_nettoyees,
    _lire_recette,
    _recette_de_profil,
)
from .options import (
    EPILOGUE,
    _ajouter_defis,
    _ajouter_magasin_ca,
    _ajouter_robots,
    _formatter,
)


class _Chromes:
    """Un seul Chrome ouvert à la fois : en demander un autre ferme le précédent. `creer(identite, resoudre_defis)`
    construit le moteur (rien n'est lancé avant `donner`). Un Chrome déjà ouvert pour la même clé est rendu tel quel."""

    def __init__(self, creer: Callable[[str | None, bool], MoteurNavigateur]) -> None:
        self._creer = creer
        self._cle: str | None = None
        self._moteur: MoteurNavigateur | None = None

    def donner(self, cle: str, identite: str | None, resoudre_defis: bool) -> MoteurNavigateur:
        if self._moteur is not None and self._cle == cle:
            return self._moteur
        self.fermer()
        moteur = self._creer(identite, resoudre_defis)
        moteur.ouvrir()
        self._cle, self._moteur = cle, moteur
        return moteur

    def fermer(self) -> None:
        moteur, self._moteur, self._cle = self._moteur, None, None
        if moteur is not None:
            moteur.fermer()


def _demande(args: argparse.Namespace, reglages: Reglages) -> int:
    """`wisp "<demande>" <adresse>` : la garde, la demande, le profil, le plan, l'essai, la recette, la récolte, le
    contrôle de qualité et les exports (`wisp.boucle`). Ici : les vrais moteurs et le registre des cibles."""
    from .. import boucle
    from ..autorisations import charger as charger_autorisations
    from ..ia.exploration import ExperienceRefusee

    adresse = args.adresse
    try:
        boucle.verifier_adresse(adresse)
        sites = charger_autorisations()
    except (boucle.Refus, ExperienceRefusee) as erreur:
        _err(f"Refus : {_lignes_nettoyees(str(erreur))}")
        return USAGE
    try:
        _regler_les_pages_gardees(args)
    except (OSError, pages_gardees.PageAbsente) as erreur:
        _err(f"Refus : pages gardées : {_lignes_nettoyees(str(erreur))}")
        return USAGE
    try:
        return _demande_avec_pages(args, reglages, adresse, sites)
    finally:
        pages_gardees.desactiver()


def _memoire_des_methodes(args: argparse.Namespace, hote: str) -> methodes_gardees.Memoire | None:
    """La mémoire des méthodes de la commande : aucune avec `--sans-memoire` ni en rejeu hors ligne (un rejeu ne
    garde rien). Un site local (banc, essais, faux sites) n'écrit **jamais** dans la mémoire de l'utilisateur : sans
    `WISP_METHODES` explicite, il n'y a pas de mémoire (sinon `~/.local/state/wisp/methodes/` se remplit de
    `127.0.0.1_<port>`)."""
    if args.sans_memoire or args.rejouer_pages:
        return None
    if _est_local(hote) and not os.environ.get(methodes_gardees.VARIABLE):
        return None
    return methodes_gardees.Memoire()


def _regler_les_pages_gardees(args: argparse.Namespace) -> None:
    """`--garder-pages` et `--rejouer-pages` : le réglage global des moteurs (`wisp.pages_gardees`). Un dossier de
    rejeu qui n'existe pas ou n'a pas d'index est refusé avant toute page."""
    pages_gardees.desactiver()
    if args.rejouer_pages:
        pages_gardees.activer_rejeu(Path(args.rejouer_pages))
    if args.garder_pages:
        pages_gardees.activer_garde(Path(args.garder_pages))


def _demande_avec_pages(args: argparse.Namespace, reglages: Reglages, adresse: str, sites: Any) -> int:
    from .. import boucle
    from .executer import executer
    from .parser import construire_parser

    nom = args.nom or boucle.nom_de_recette(adresse)
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", nom):
        _err("Refus : --nom en minuscules, chiffres, - et _ (il sert de dossier de sortie)")
        return USAGE
    if args.pages_max is not None and args.pages_max < 1:
        _err("Refus : --pages-max : au moins 1")
        return USAGE
    if args.concurrence is not None and not 1 <= args.concurrence <= CONCURRENCE_MAX:
        _err(f"Refus : --concurrence : de 1 à {CONCURRENCE_MAX} pages à la fois")
        return USAGE
    if args.cliquer is not None and (not args.navigateur or not args.cliquer.strip()):
        _err("Refus : --cliquer demande --navigateur et un sélecteur CSS (un seul clic, sur un élément de la page)")
        return USAGE
    if args.identite is not None:
        try:
            verifier_nom_identite(args.identite)
        except IdentiteRefusee as erreur:
            _err(f"Refus : --identite : {_lignes_nettoyees(str(erreur))}")
            return USAGE
    morceaux = urlsplit(adresse)
    recette = _recette_de_profil(adresse)
    try:
        defis = _defis_de_la_ligne(args, recette)
    except RefusParcours as erreur:
        _err(f"Refus : {_lignes_nettoyees(str(erreur))}")
        return USAGE
    compteur = Compteur()
    pages_lues = PagesLues()  # les pages que le Chrome du défi lit pendant la commande (aucune n'est rouverte)
    # Un seul moteur pour toute la commande : une connexion gardée par hôte (robots.txt, profil, essai, récolte) et la
    # mémoire des pages (une page déjà lue n'est pas retéléchargée). Il se ferme à la fin de la commande.
    http = MoteurRapide(
        reglages.hotes_autorises,
        tuple(recette.hotes),
        cafile=reglages.cafile or recette.cafile,
        entetes=entetes_du_chrome_local(),  # le même visiteur que `auto`
        cache=CachePages(),
        compteur=compteur,
    )
    lecteur = moteurs._lecteur_de_la_ligne(args, recette, session=lambda: http.session, compteur=compteur)
    regles: list[Any] = []

    def permis(url: str) -> bool:
        if not args.robots:  # le défaut : robots.txt n'est ni lu ni appliqué (ni Disallow, ni Crawl-delay)
            return True
        if not regles:  # robots.txt est lu une fois, et seulement après l'autorisation (la garde le veut ainsi)
            regles.append(lecteur.lire(f"{morceaux.scheme}://{morceaux.netloc}").robots(AGENT_PROFIL))
            # Le Crawl-delay vaut dès la première page : profil, essai et récolte partagent l'horloge de l'hôte.
            http.regler_crawl_delay(morceaux.hostname or "", regles[0].crawl_delay)
        return regles[0].permis(chemin_et_requete(url))

    def choisir_transport(profil: Any) -> Choix:
        """Le client nu seulement si le profil (lu par le cran à empreinte) ne voit aucune protection et que le
        client nu lit la même chose à la même adresse ; sinon l'empreinte. Le choix règle le moteur partagé."""

        def lire_nu(adresse: str) -> tuple[int | None, Any, str]:
            lue = http.lire_nu(adresse)
            return lue.statut, lue.entetes, lue.html

        choix = choisir(profil.page, [c["name"] for c in http.cookies()], lire_nu)
        http.regler_transport(choix.transport)
        return choix

    @contextlib.contextmanager
    def ouvrir() -> Any:
        # Un seul Chrome à la fois (deux Chrome pilotés par Playwright ne cohabitent pas dans un même fil) : celui du
        # profil (`--navigateur`, ne clique jamais), puis celui qui passe un défi (M7), puis celui à identité (M8).
        chromes = _Chromes(
            lambda identite, resoudre: MoteurNavigateur.depuis(
                recette, reglages, identite=identite, resoudre_defis=resoudre
            )
        )
        http.ouvrir()
        try:
            navigateur = chromes.donner("profil", None, False) if args.navigateur else None
            lire_http = http.lire  # sa mémoire de pages sert le profil, l'essai et la récolte
            # Chrome (profil, essai) n'attend pas moins que le client HTTP : même horloge d'hôte, donc même Crawl-delay.
            rendu = http.en_cadence(navigateur.lire) if navigateur is not None else None
            rendu_charge = http.en_cadence(navigateur.lire_charge) if navigateur is not None else None
            acces = Acces(
                http=lire_http,
                post=lambda url, corps: http.lire(url, corps_post="" if corps == "" else json.loads(corps)),
                post_entetes=lambda url, corps, entetes: http.lire(
                    url, corps_post="" if corps == "" else json.loads(corps), entetes=entetes
                ),
                rendu=rendu,
                rendu_charge=rendu_charge,
                lire_entetes=lambda url, entetes: http.lire(url, entetes=entetes),
            )  # sans défi vu, pas de navigateur à identité : M8 n'est pas essayée

            def acces_de_defi() -> Acces:
                """Le profil a vu un défi : M7 le passe par un Chrome qui clique la case (si `--defis oui`, le défaut),
                M8 par le Chrome à identité de `--identite`. Chacun s'ouvre à sa première lecture. Les pages que ce
                Chrome lit sont gardées en mémoire (`pages_lues`) : l'essai, la fabrique et la récolte de l'échantillon
                ne rouvrent rien. Les fiches d'une liste qu'il a lue se lisent par ce même Chrome, sans passer de
                nouveau défi ; `--defis non` coupe cette lecture, et le journal le dit."""
                en_plus: dict[str, Any] = {}
                if defis.resoudre:
                    en_plus["rendu"] = pages_lues.garder(
                        http.en_cadence(lambda url: chromes.donner("defi", None, True).lire(url))
                    )
                    en_plus["rendu_charge"] = http.en_cadence(
                        lambda url, chargement: chromes.donner("defi", None, True).lire_charge(url, chargement)
                    )
                    avec_pause = not _est_local(recette.hotes[0]) and pages_gardees.rejeu() is None
                    en_plus["rendu_fiche"] = LecteurDeFiches(
                        http.en_cadence(lambda url: chromes.donner("defi", None, True).lire_fiche(url)),
                        pages_lues,
                        avec_pause=avec_pause,
                        lire_selon=http.en_cadence(
                            lambda url, legere: chromes.donner("defi", None, True).lire_fiche(url, legere=legere)
                        ),
                        graine=recette.hotes[0],
                    )
                    en_plus["pause_fiches_s"] = PAUSE_ENTRE_FICHES_S if avec_pause else None
                    if args.identite is not None:
                        en_plus["rendu_identite"] = http.en_cadence(
                            lambda url: chromes.donner("identite", args.identite, True).lire(url)
                        )
                else:
                    en_plus["pourquoi_sans_fiche"] = (
                        "--defis non : Wisp ne passe aucun défi, aucune fiche n'est lue par Chrome "
                        "(--defis oui pour les lire)"
                    )
                return sous_garde(dataclasses.replace(acces, **en_plus), permis)

            yield boucle.Services(
                http=lire_http,
                acces=sous_garde(acces, permis),
                rendu=rendu,
                observateur=navigateur,
                lire_borne=http.lire_borne,
                lecteur_robots=lecteur,
                choisir_transport=choisir_transport,
                acces_de_defi=acces_de_defi,
                regler_transport=http.regler_transport,
            )
        finally:
            chromes.fermer()

    def recolter(chemin: Path, sortie: Path, pages_max: int | None, tout_refaire: bool = False) -> int:
        ligne = ["recolte", "lancer", str(chemin), "--sortie", str(sortie)]
        if args.identite is not None and options.methode_retenue is Methode.M8:
            ligne += ["--identite", args.identite]
        if pages_max is not None:
            ligne += ["--pages-max", str(pages_max)]
        if tout_refaire:
            ligne += ["--tout-refaire"]
        if args.robots:
            ligne += ["--robots"]
        if getattr(args, "cafile", None):
            ligne += ["--cafile", args.cafile]
        # L'échantillon d'un `--essai` lu par Chrome derrière un défi : il rend les pages que l'essai a lues et ne
        # rouvre rien (ni second Chrome, ni second défi), comme en HTTP où seul robots.txt est relu.
        prete: Any = MoteurPrete(http)
        if args.essai and len(pages_lues) and _lire_recette(chemin)[0].moteur == "navigateur":
            prete = MoteurDePagesLues(pages_lues)
        return executer(construire_parser().parse_args(ligne), reglages, moteur_prete=prete)

    options = boucle.Options(
        sortie=Path(args.sortie) if args.sortie else outputs() / "boucle" / nom,
        essai=args.essai,
        autorisation=args.autorisation,
        oui=args.oui,
        nom=nom,
        pages_max=args.pages_max,
        multi_source=args.multi_source,
        sites=sites,
        reparer=args.reparer,
        rythme=args.rythme,
        compteur=compteur,
        montees=lambda: list(http.montees),
        concurrence=args.concurrence,
        cliquer=args.cliquer,
        respecter_robots=args.robots,
        robots_dit=lambda chemin: regles[0].dire(chemin) if regles else "robots.txt respecté",
        resoudre_defis=defis.resoudre,
        memoire=_memoire_des_methodes(args, recette.hotes[0]),
        sans_memoire=args.sans_memoire,
    )
    interactif = sys.stdin.isatty() and not args.oui
    try:
        return boucle.lancer(
            args.demande,
            adresse,
            options=options,
            permis=permis,
            ouvrir=ouvrir,
            recolter=recolter,
            demander=input if interactif else None,
        )
    finally:
        http.fermer()


def construire_parser_demande() -> argparse.ArgumentParser:
    """`wisp "<demande>" <adresse>` : la commande sans groupe, de la demande à la récolte (`wisp.boucle`)."""
    parser = argparse.ArgumentParser(
        prog="wisp",
        formatter_class=_formatter,
        description="De la demande à la recette et à la récolte, en une commande : la garde d'autorisation et "
        "robots.txt d'abord, puis la demande en champs typés, le profil du site, le plan de méthodes, l'essai sur "
        "échantillon, la recette (écrite dans <sortie>/recette.yaml, relisible), la récolte, le contrôle de qualité "
        "et les exports. Un mot ambigu de la demande arrête la commande : il n'est jamais deviné. Une demande ne "
        "doit pas porter le nom d'un groupe (profiler, recette, recolte, memoire, modele).",
        epilog=EPILOGUE,
    )
    parser.add_argument("demande", metavar="DEMANDE", help="ce qu'il faut lire, en français : « prix, ville et lien »")
    parser.add_argument("adresse", metavar="ADRESSE", help="l'adresse de départ du site (http ou https)")
    parser.add_argument(
        "--essai",
        action="store_true",
        help="s'arrêter à la recette et aux 5 premières lignes (récolte limitée à 5 pages, dans <sortie>/essai)",
    )
    parser.add_argument(
        "--oui",
        action="store_true",
        help="aucune question : la valeur par défaut, ou l'arrêt (sans terminal, c'est le cas)",
    )
    parser.add_argument(
        "--autorisation",
        metavar="TEXTE",
        help="en vertu de quoi on lit ce site (accord écrit, référence) ; sans lui, l'hôte doit être au registre "
        "experiences/sites-autorises.yaml. Jamais déduit.",
    )
    parser.add_argument(
        "--navigateur",
        action="store_true",
        help="le profil lit aussi la page rendue par Chrome et relève les appels d'API (jamais de clic sur un défi)",
    )
    parser.add_argument(
        "--cliquer",
        metavar="SÉLECTEUR",
        help="avec --navigateur : UN clic sur cet élément de la page (bouton « voir plus »), pour relever l'appel "
        "d'API qu'il déclenche ; une API lisible évite alors de cliquer à chaque lot (jamais un défi ni un autre site)",
    )
    _ajouter_robots(parser)
    _ajouter_magasin_ca(parser)
    _ajouter_defis(parser, humain=False)
    parser.add_argument(
        "--identite",
        metavar="NOM",
        help="une identité persistante (le même profil Chrome d'une récolte à l'autre) : permet la méthode M8, un défi "
        "lu par ce navigateur après M7. Sans elle, M8 n'est pas essayée",
    )
    parser.add_argument("--nom", metavar="NOM", help="nom de la recette et du dossier (défaut : l'hôte)")
    parser.add_argument("--pages-max", type=int, metavar="N", help="s'arrêter après N pages lues")
    parser.add_argument(
        "--sortie", metavar="DOSSIER", help="dossier de la recette et de la récolte (défaut : outputs/boucle/<nom>)"
    )
    parser.add_argument(
        "--rythme",
        choices=[n for n in NOMS_DE_RYTHME if n != "libre"],
        default=RYTHME_PAR_DEFAUT,
        help="le rythme de la récolte (défaut : %(default)s) : `prudent` (plusieurs secondes entre deux pages, pour un "
        "site tiers fragile), `normal` (une demi-seconde, ralentit seul sur 429, 503 ou temps de réponse qui monte), "
        "`rapide` (le plus court). Le Crawl-delay de robots.txt passe toujours avant. Sans objet sur un hôte local",
    )
    parser.add_argument(
        "--concurrence",
        type=int,
        default=None,
        metavar="N",
        help=f"lire N pages à la fois (1 à {CONCURRENCE_MAX}). Sans cette option : {CONCURRENCE_AUTO} pages à la fois "
        "quand le profil a prouvé que le site ne se protège pas (client HTTP nu), une à la fois sinon. Écrit "
        "`concurrence` et le moteur `http` dans la recette : pas d'escalade vers Chrome si le site bloque. Le rythme "
        "(`--rythme`) et le ralentissement sur 429 ou 503 s'appliquent toujours",
    )
    parser.add_argument(
        "--reparer",
        action="store_true",
        help="reprendre la recette déjà écrite dans la sortie (avec ses signatures) ; si la récolte la montre cassée "
        "(champ qui se vide, valeurs d'une autre forme, volume qui chute), relocaliser les champs, ou refaire "
        "l'essai du plan ; l'ancienne recette est gardée (recette.vN.yaml), aucune valeur n'est devinée",
    )
    parser.add_argument(
        "--sans-memoire",
        action="store_true",
        help="ignorer la mémoire des méthodes, dans les deux sens : la méthode gardée d'une commande précédente n'est "
        "pas lue, celle de cette commande n'est pas écrite (la mémoire des sites, de `recolte lancer`, n'est pas "
        "concernée). Sans cette option, une commande réussie garde sa méthode, et la suivante, sur le même site, la "
        "même forme d'adresse et les mêmes champs, la vérifie sur quelques pages avant de s'en servir. "
        "`wisp memoire methodes` les liste, `wisp memoire oublier-methodes HÔTE` les oublie",
    )
    parser.add_argument(
        "--multi-source",
        action="store_true",
        help="jouer toutes les sources du plan (API, sitemap, HTML…) et garder celles qui passent le seuil, pour les "
        "recouper ; sans cette option, la première méthode qui passe suffit",
    )
    parser.add_argument(
        "--garder-pages",
        metavar="DOSSIER",
        help="écrire dans ce dossier chaque page lue (profil, essai de chaque méthode, récolte) : HTML, JSON, sitemap "
        "(coupé), HTML rendu par Chrome, et un index.jsonl (adresse, étape, moteur, statut, type, octets, fichier, "
        "défi ou non, coupée ou non). Jamais un cookie, un en-tête ni un jeton ; un paramètre d'adresse au nom de "
        "secret est masqué. Bornes : 200 pages, 5 Mo par page, 100 Mo au total (docs/essais/a-rejouer.md)",
    )
    parser.add_argument(
        "--rejouer-pages",
        metavar="DOSSIER",
        help="rejouer hors ligne un dossier de pages gardées : aucune requête réseau, aucun Chrome ; une adresse "
        "absente du dossier est refusée avec un message clair (robots.txt absent : 404). Les pages se relisent "
        "comme au premier passage (même `essai.json`). Sans mémoire des méthodes",
    )
    return parser
