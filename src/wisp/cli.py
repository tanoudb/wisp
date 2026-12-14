"""La commande `wisp` : `wisp recolte lancer | reprendre | etat | essayer | noter`, `wisp profiler <url>`, et
`wisp memoire voir | qualite | geler | oublier | exporter | importer | juger` (la mémoire des sites,
`memoire/commandes.py`).

Un branchement fin sur `parcours.py` (le travail) : lecture de la recette, choix du moteur, affichage, codes de sortie.

Codes de sortie :
- 0 : tout s'est bien passé (récolte terminée ou limite de pages atteinte, état affiché, page lue, notation
  réussie) ;
- 1 : alerte ou arrêt (récolte arrêtée sur un signe d'alerte, interrompue, notation sous le seuil, page non lue,
  erreur inattendue) : l'état est gardé, `wisp recolte reprendre <nom>` continue ;
- 2 : erreur d'usage, refusée avant toute requête (option inconnue ou incompatible, recette invalide ou sans
  autorisation, `robots.txt`, verrou pris, récolte introuvable, identité refusée).

Où vont les fichiers : `outputs/recoltes/<nom de la recette>/` à la racine du dépôt (`--sortie` pour un autre dossier).
Format de la recette : `docs/recettes.md`.
"""

from __future__ import annotations

import argparse
import contextlib
import dataclasses
import functools
import json
import math
import os
import random
import re
import shlex
import sys
import uuid
from collections.abc import Callable, Iterable, Sequence
from dataclasses import asdict, replace
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from . import __version__, gestionnaire, methodes_gardees, pages_gardees
from . import memoire as memoire_des_sites
from . import mission as missions
from .entetes_locaux import entetes_du_chrome_local
from .escalade import moteur_auto_de
from .etat import Etat
from .fabrique import CONCURRENCE_AUTO
from .godmode import AVERTISSEMENT, reglages_ouverts
from .hotes import controler_motif, correspond, hotes_du_site, lignes_hors_site, normaliser
from .ia import commandes as commandes_modele
from .identite import IdentiteRefusee, lire_etat
from .identite import verifier_nom as verifier_nom_identite
from .lecture import LectureHumaine
from .magasins import controler_cafile
from .memoire import commandes as commandes_memoire
from .memoire.schema import SOURCES as SOURCES_MEMOIRE
from .navigateur import MoteurNavigateur
from .pages_lues import PAUSE_ENTRE_FICHES_S, LecteurDeFiches, MoteurDePagesLues, PagesLues
from .parcours import (
    Bilan,
    Essai,
    Moteur,
    Options,
    Parcours,
    RefusParcours,
    Verrou,
    essayer,
    lecteur_de_recette,
    lignes_alertes,
    mode_sensible_de_la_reprise,
    nettoyer,
    pages_faites,
    proxy_masque_de,
    robots_respecte_dans,
)
from .plan import Acces, Methode, dresser_plan, lire_champs, sous_garde, texte_du_plan
from .plan import essayer as essayer_plan
from .profil import AGENT as AGENT_PROFIL
from .profil import chemin_et_requete, explication_certificat, profiler, signes_js
from .profil import texte as profil_texte
from .proxy_identite import ProxyInvalide
from .rapide import MoteurPrete, MoteurRapide
from .recette_llm import MODELE_DEFAUT, POINT_DEFAUT, ClientOpenAI, ErreurLLM, PointRefuse, RecetteLLMEchec, proposer
from .recettes import CONCURRENCE_MAX, NOMS_DE_RYTHME, Recette, RecetteInvalide, _est_local, lire_texte
from .reglage_defis import ReglageDefis, controler_attente_humain, defis_effectifs
from .reglages import Reglages, charger, outputs
from .requetes import CachePages, Compteur
from .robots_lecteur import LecteurRobots, refuser_proxy_d_identite
from .rythme import RYTHME_PAR_DEFAUT
from .transport import Choix, choisir
from .veille import (
    INTERVALLE_DEFAUT_S,
    INTERVALLE_MIN_S,
    Alerte,
    ConfigurationVeille,
    FenetrePic,
    ResultatPasse,
    analyser_date_iso,
    analyser_filtre,
    notifier_macos,
    notifier_terminal,
    notifier_webhook,
    ouvrir_lien,
    veiller,
    verifier_url_webhook,
)

MOTEURS = ("http", "navigateur", "auto")
NOM_SENSIBLE = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}")
OK, ALERTE, USAGE = 0, 1, 2
# Récolte partagée entre identités (`--identites`).
EN_FILS = False  # tests : les identités dans des fils au lieu de processus neufs
ATTENTE_FILE_S = gestionnaire.ATTENTE_FILE_S  # rien à prendre : la file est relue après
PLAFOND_VISITE_S = gestionnaire.PLAFOND_VISITE_S  # une visite qui dure plus longtemps est coupée, avec un message
LECTURE_PARTAGEE = LectureHumaine()  # chaque visite lit avec des durées de page dispersées et des retours à la liste


def _err(message: str) -> None:
    print(message, file=sys.stderr)


def _lignes_nettoyees(texte: str) -> str:
    """Une ligne reste une ligne ; ce qui n'est pas imprimable devient « ? »."""
    return "\n".join(nettoyer(ligne) for ligne in str(texte).split("\n"))


def _fermer_la_sortie() -> None:
    """Le lecteur du tube est parti (`… | head`) : la sortie va dans le vide, pour que l'arrêt de Python se taise."""
    with contextlib.suppress(AttributeError, OSError, ValueError):
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())


def _pourcent(valeur: float | None) -> str:
    return "—" if valeur is None else f"{valeur * 100:.1f} %".replace(".", ",")


def _code(bilan: Bilan) -> int:
    """Le code de sortie d'un bilan du parcours : 0 terminée ou limitée ; 1 arrêtée sur alerte ou interrompue."""
    return OK if bilan.code == 0 else ALERTE


# ═══ Moteur, recette, dossier ══════════════════════════════════════════════════════════════════


def _controler_identite(nom_moteur: str, identite: str | None) -> None:
    """`--identite` ne va qu'avec un moteur à navigateur, et son nom doit être valide : sinon un refus (code 2)."""
    if identite is None:
        return
    if nom_moteur == "http":
        raise RefusParcours("--identite ne va pas avec le moteur http : un client HTTP n'a pas de profil de navigateur")
    try:
        verifier_nom_identite(identite)
    except ValueError as erreur:
        raise RefusParcours(str(erreur)) from erreur


def construire_moteur(
    nom: str,
    recette: Recette,
    reglages: Reglages,
    identite: str | None = None,
    defis: ReglageDefis | None = None,
    rapide_prete: Any | None = None,
) -> Moteur:
    """Le moteur de la passe (rien n'est lancé avant `ouvrir()`). `defis` : l'option des défis, sinon celle de la
    recette ; le moteur `http` n'a pas de défi à résoudre. `rapide_prete` : le moteur rapide d'une commande, prêté
    (`rapide.MoteurPrete`) : le moteur `http` et le cran rapide de `auto` le prennent au lieu d'en ouvrir un."""
    if nom not in MOTEURS:
        raise RefusParcours(f"moteur inconnu : « {nom} » (disponibles : {', '.join(MOTEURS)})")
    _controler_identite(nom, identite)
    defis = defis or defis_effectifs(recette)
    if nom == "navigateur":
        return MoteurNavigateur.depuis(recette, reglages, identite=identite, resoudre_defis=defis.resoudre)
    if nom == "auto":
        return moteur_auto_de(recette, reglages, identite, defis=defis, rapide_prete=rapide_prete)
    if rapide_prete is not None:
        rapide_prete.regler_transport(recette.transport)
        return rapide_prete
    return MoteurRapide(
        reglages.hotes_autorises,
        tuple(recette.hotes),
        cafile=reglages.cafile or recette.cafile,
        transport=recette.transport,
    )


def identite_de_la_passe(passe: dict[str, Any]) -> str | None:
    """L'identité persistante dont la passe s'est servie (gardée dans la description du moteur au lancement), ou None :
    une reprise doit être le même visiteur, pas un nouveau."""
    moteur = passe.get("moteur") or {}
    return (
        (moteur.get("options") or {}).get("identite")
        or (moteur.get("configuration") or {}).get("identite")
        or moteur.get("identite_demandee")
    )


def _lire_recette(chemin: Path, *, sans_autorisation: bool = False) -> tuple[Recette, str]:
    try:
        texte = chemin.read_text(encoding="utf-8")
    except OSError as erreur:
        raise RecetteInvalide(f"recette introuvable ou illisible : {chemin} ({erreur})") from erreur
    return lire_texte(texte, source=str(chemin), sans_autorisation=sans_autorisation), texte


def _hotes_de_la_ligne(args: argparse.Namespace) -> tuple[str, ...]:
    """Les `--hote` de la ligne de commande, contrôlés comme `hotes` d'une recette (jokers trop larges refusés)."""
    gardes: list[str] = []
    for brut in getattr(args, "hote", None) or []:
        defaut = controler_motif(brut)
        if defaut:
            raise RefusParcours(f"--hote : {defaut}")
        hote = normaliser(brut)
        if hote not in gardes:
            gardes.append(hote)
    return tuple(gardes)


def recette_elargie(recette: Recette, en_plus: Iterable[str]) -> Recette:
    """La recette avec des hôtes de plus pour cette commande : le fichier de la recette n'est jamais touché."""
    hotes = list(dict.fromkeys([*recette.hotes, *en_plus]))
    return recette if hotes == recette.hotes else recette.model_copy(update={"hotes": hotes})


def _dossier(args: argparse.Namespace, nom: str) -> Path:
    return Path(args.sortie) if args.sortie else outputs() / "recoltes" / nom


def _options_reprise(args: argparse.Namespace) -> str:
    """Ce qu'il faut rappeler à `reprendre` pour qu'il retrouve la récolte : `--sortie` quand elle a servi."""
    return f" --sortie {shlex.quote(str(args.sortie))}" if args.sortie else ""


def _tranche(valeurs: list[str]) -> dict[str, str]:
    tranche: dict[str, str] = {}
    for valeur in valeurs:
        nom, egal, contenu = valeur.partition("=")
        if not egal or not nom.strip():
            raise RefusParcours(f"--tranche attend nom=valeur, reçu « {valeur} »")
        tranche[nom.strip()] = contenu.strip()
    return tranche


def _types_exclus(valeur: str) -> tuple[str, ...]:
    return tuple(t.strip() for t in valeur.split(",") if t.strip())


def _defis_de_la_ligne(args: argparse.Namespace, recette: Recette) -> ReglageDefis:
    """L'option des défis : la recette, surchargée par `--defis oui|non` (ou `--sans-defis`), `--humain` et
    `--attente-humain`. Valeurs incohérentes : un refus (code 2)."""
    if args.sans_defis and args.defis == "oui":
        raise RefusParcours("--sans-defis et --defis oui se contredisent")
    resoudre = False if args.sans_defis else None if args.defis is None else args.defis == "oui"
    humain = getattr(args, "humain", False)  # `essayer` n'a pas de pause humaine
    attente = getattr(args, "attente_humain", None)
    if attente is not None:
        try:
            controler_attente_humain(attente, "--attente-humain")
        except ValueError as erreur:
            raise RefusParcours(str(erreur)) from erreur
    reglage = defis_effectifs(recette, resoudre=resoudre, humain=True if humain else None, attente_s=attente)
    if (humain or attente is not None) and reglage.resoudre:
        _err("Avertissement : --humain et --attente-humain ne servent que sans clic automatique (--defis non).")
    return reglage


# ═══ Actions ═══════════════════════════════════════════════════════════════════════════════════


def _recette_de_profil(adresse: str, en_plus: Iterable[str] = ()) -> Recette:
    """Une recette de passage, sans enregistrement, pour construire les moteurs sur le site de l'adresse (son hôte sans
    `www.` et ses sous-domaines, plus `en_plus`)."""
    hotes = list(dict.fromkeys([*hotes_du_site(adresse), *en_plus]))
    return lire_texte(
        f"recette: 1\nnom: profil\nautorisation: profil en lecture seule\nhotes: {json.dumps(hotes)}\n"
        f"depart: [{{url: '{adresse}', type: page}}]\npages: {{page: {{url: '.*'}}}}\n"
    )


def _profiler(args: argparse.Namespace, reglages: Reglages) -> int:
    adresse = args.adresse
    morceaux = urlsplit(adresse)
    if morceaux.scheme not in ("http", "https") or not morceaux.hostname or "'" in adresse or "\n" in adresse:
        _err(f"Refus : adresse http(s) complète attendue, reçu « {nettoyer(adresse)} »")
        return USAGE
    if args.cliquer is not None and (not args.navigateur or not args.cliquer.strip()):
        _err("Refus : --cliquer demande --navigateur et un sélecteur CSS (un seul clic, sur un élément de la page)")
        return USAGE
    demande = [c.strip() for c in (args.champs or "").split(",") if c.strip()]
    if args.essayer and not demande:
        _err("Refus : --essayer demande --champs (les champs à retrouver : prix:nombre,ville,lien:lien)")
        return USAGE
    if args.essayer and not args.plan:
        args.plan = True
    specs = None
    if args.plan:  # `nom:type` et `nom?` n'ont de sens qu'avec le plan ; sans lui, noms simples seulement (comme avant)
        try:
            specs = lire_champs(args.champs) if demande else None
        except ValueError as erreur:
            _err(f"Refus : --champs : {erreur}")
            return USAGE
    champs = tuple(s.nom for s in specs) if specs else tuple(demande)
    if any(not re.fullmatch(r"[\w-]{1,60}", c) for c in champs):
        _err("Refus : --champs attend des noms de champs simples séparés par des virgules (prix,surface,ville)")
        return USAGE
    _dire_sensible(_identifiant_sensible(args), ecrit=False)
    recette = _recette_de_profil(adresse)
    lecteur = _lecteur_de_la_ligne(args, recette)
    http = MoteurRapide(reglages.hotes_autorises, tuple(recette.hotes), cafile=reglages.cafile or recette.cafile)
    navigateur = (
        MoteurNavigateur.depuis(recette, reglages, resoudre_defis=False)  # jamais de clic sur un défi
        if args.navigateur
        else None
    )
    http.ouvrir()
    try:
        if navigateur is not None:
            navigateur.ouvrir()
        try:
            profil = profiler(
                adresse,
                http.lire,
                navigateur.lire if navigateur is not None else None,
                observateur=navigateur,
                cliquer=args.cliquer,
                lire_borne=http.lire_borne,
                lecteur_robots=lecteur,
                champs=champs,
                respecter_robots=args.robots,
            )
            plan = dresser_plan(profil, champs) if args.plan else None
            essai = None
            if args.essayer and plan:  # l'essai lit des pages en plus : seulement sur demande, sous garde robots.txt
                origine = f"{morceaux.scheme}://{morceaux.netloc}"
                regles = lecteur.lire(origine).robots(AGENT_PROFIL) if args.robots else None
                acces = Acces(
                    http=http.lire,
                    post=lambda url, corps: http.lire(url, corps_post=json.loads(corps)),
                    rendu=navigateur.lire if navigateur is not None else None,
                    rendu_charge=navigateur.lire_charge if navigateur is not None else None,
                )  # pas de navigateur à identité ici : M8 reste « impossible » (l'escalade de la récolte la gère)
                permis = lambda url: regles is None or regles.permis(chemin_et_requete(url))  # noqa: E731
                essai = essayer_plan(plan, specs, sous_garde(acces, permis))  # type: ignore[arg-type]
        finally:
            if navigateur is not None:
                navigateur.fermer()
    finally:
        http.fermer()
    journal = _ecrire_journal_essai(essai, morceaux.hostname or "site") if essai is not None else None
    if args.json:
        sortie = profil.en_dict()
        if plan is not None:
            sortie["plan"] = [asdict(e) for e in plan]
        if essai is not None:
            sortie["essai"] = essai.en_dict()
        print(
            json.dumps(sortie, ensure_ascii=True, indent=2, default=str)
        )  # ASCII : un texte hostile ne sort jamais brut
    else:
        for ligne in profil_texte(profil).splitlines():  # `nettoyer` : une ligne à la fois (texte venu du site)
            print(nettoyer(ligne))
        if plan is not None:
            for ligne in texte_du_plan(plan).splitlines():
                print(nettoyer(ligne))
        if essai is not None:
            print("Essai sur échantillon :")
            for ligne in essai.journal():
                print(nettoyer(f"  {ligne}"))
            print(f"  Méthode retenue : {essai.retenue or 'aucune'} — journal : {journal}")
    return OK


def _ecrire_journal_essai(essai: Any, hote: str) -> Path:
    """Le journal de l'essai (méthodes, complétude, pages, secondes) : `outputs/plan/<hôte>/essai.json`."""
    dossier = outputs() / "plan" / re.sub(r"[^\w.-]", "_", hote)
    dossier.mkdir(parents=True, exist_ok=True)
    chemin = dossier / "essai.json"
    chemin.write_text(json.dumps(essai.en_dict(), ensure_ascii=True, indent=2), encoding="utf-8")
    return chemin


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
    from . import boucle
    from .autorisations import charger as charger_autorisations
    from .ia.exploration import ExperienceRefusee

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
    from . import boucle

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
    lecteur = _lecteur_de_la_ligne(args, recette, session=lambda: http.session, compteur=compteur)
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
                post=lambda url, corps: http.lire(url, corps_post=json.loads(corps)),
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


def executer(args: argparse.Namespace, reglages: Reglages, moteur_prete: Any | None = None) -> int:
    """`moteur_prete` : le moteur rapide d'une commande `wisp "<demande>"`, que sa récolte réutilise (connexion, mémoire
    des pages) au lieu d'en ouvrir un neuf. `--cafile` : le magasin de CA de la vérification TLS, contrôlé avant tout
    moteur (refusé : code 2)."""
    cafile = getattr(args, "cafile", None)
    if cafile:
        try:
            reglages = replace(reglages, cafile=controler_cafile(cafile))
        except ValueError as erreur:
            _err(f"Refus : {erreur}")
            return USAGE
    if args.groupe == "profiler":
        return _executer_protege(lambda: _profiler(args, reglages))
    if args.groupe == "recette":
        return _executer_protege(lambda: _proposer(args, reglages))
    if args.groupe == "memoire":
        return _executer_protege(lambda: _action_de_memoire(args))
    if args.groupe == "modele":
        return _executer_protege(lambda: _action_de_modele(args))
    if args.groupe == "mission":
        return _executer_protege(lambda: _action_de_mission(args))
    return _executer_protege(lambda: _action_de_recolte(args, reglages, moteur_prete))


# ═══ Mémoire des sites (`wisp memoire`) ══════════════════════════════════════════════════════════


def _json(donnees: Any) -> str:
    return json.dumps(donnees, ensure_ascii=True, indent=2, default=str)  # ASCII : jamais de contrôle brut


def _filtres_memoire(args: argparse.Namespace) -> Any:
    return commandes_memoire.filtres(args.source, args.hote, args.depuis, args.jusqu_a, args.mission)


def _action_de_memoire(args: argparse.Namespace) -> int:
    """Le groupe `wisp memoire` : 0 succès, 2 entrée invalide (refus écrit sur la sortie d'erreur)."""
    try:
        return {
            "voir": _memoire_voir,
            "qualite": _memoire_qualite,
            "geler": _memoire_geler,
            "oublier": _memoire_oublier,
            "exporter": _memoire_exporter,
            "importer": _memoire_importer,
            "juger": _memoire_juger,
            "methodes": _memoire_methodes,
            "oublier-methodes": _memoire_oublier_methodes,
        }[args.action](args)
    except (commandes_memoire.MemoireRefusee, commandes_memoire.InstantaneRefuse) as erreur:
        _err(f"Refus : {_lignes_nettoyees(str(erreur))}")
        return USAGE


def _memoire_methodes(args: argparse.Namespace) -> int:
    """Les méthodes gardées (étape 8) : jamais la recette ni les signatures, de quoi les reconnaître seulement."""
    memoire = methodes_gardees.Memoire()
    souvenirs = [
        s for s in memoire.lister() if not args.hote or s.hote == methodes_gardees.hote_de(f"http://{args.hote}")
    ]
    for ligne in memoire.avertissements_de_liste:
        _err(f"Attention : {_lignes_nettoyees(ligne)}")
    if args.json:
        print(_json([s.resume() for s in souvenirs]))
        return OK
    if not souvenirs:
        print(f"Aucune méthode gardée dans {memoire.racine}")
        return OK
    print(f"{len(souvenirs)} méthode(s) gardée(s) dans {memoire.racine}")
    for s in souvenirs:
        r = s.resume()
        cout = f" ; plan complet : {s.cout['secondes']:.1f} s" if s.cout.get("secondes") is not None else ""
        print(
            _lignes_nettoyees(
                f"  {s.hote} {s.forme} · champs {','.join(s.champs)} · méthode {s.methode} · {s.passes} passe(s) "
                f"· gardée le {s.maj[:10]} · clé {r['empreinte']}{cout}"
            )
        )
    return OK


def _memoire_oublier_methodes(args: argparse.Namespace) -> int:
    memoire = methodes_gardees.Memoire()
    hote = methodes_gardees.hote_de(f"http://{args.hote}")
    retirees = memoire.oublier(hote, empreinte=args.cle)
    if args.json:
        print(_json({"hote": hote, "methodes_retirees": retirees}))
        return OK
    print(_lignes_nettoyees(f"{retirees} méthode(s) oubliée(s) pour {hote}"))
    return OK


def _memoire_voir(args: argparse.Namespace) -> int:
    d = commandes_memoire.voir(args.hote)
    if args.json:
        print(_json(d))
        return OK
    effectifs = d["effectifs"]
    issues = ", ".join(f"{k} {v}" for k, v in effectifs["par_issue"].items()) or "aucune"
    lignes = [f"Hôte {d['hote']} : {effectifs['total']} épisode(s) (issues : {issues})"]
    for f in d["faits"]:
        lignes.append(
            f"  type « {f['type_page']} » (recette {f['empreinte_recette'][:19]}) : cran qui suffit "
            f"{f['cran_qui_suffit'] or 'aucun'} ; crans perdants : {', '.join(f['crans_perdants']) or 'aucun'} ; "
            f"limites {f['limites_recentes']}, défis {f['defis_recents']} ; dernier épisode il y a {f['age_j']:.1f} j"
        )
    if not d["faits"]:
        lignes.append("  aucun fait de moins de 30 jours")
    signales = d["derive"].get("signales") or []
    lignes.append(f"Dérive : {', '.join(map(str, signales)) if signales else 'rien de signalé'}")
    print(_lignes_nettoyees("\n".join(lignes)))
    return OK


def _memoire_qualite(args: argparse.Namespace) -> int:
    d = commandes_memoire.qualite(_filtres_memoire(args))
    if args.json:
        print(_json(d))
        return OK
    signales = d["derive"].get("signales") or []
    print(
        _lignes_nettoyees(
            f"{d['total']} épisode(s) ; défauts de schéma {d['defauts_schema']} ; doublons {d['doublons']} ; "
            f"valeurs hors bornes {d['valeurs_hors_bornes']} ; trajectoires incomplètes "
            f"{len(d['trajectoires_incompletes'])} ({_pourcent(d['taux_incompletes'])}) ; dérive : "
            f"{', '.join(map(str, signales)) if signales else 'rien de signalé'}"
        )
    )
    return OK


def _memoire_geler(args: argparse.Namespace) -> int:
    m = commandes_memoire.geler(args.nom, _filtres_memoire(args), avec_incompletes=args.avec_incompletes)
    print(
        _lignes_nettoyees(
            f"Instantané « {m['nom']} » (version {m['version']}) : {m['effectifs']['total']} épisode(s), empreinte "
            f"{m['empreinte']} ; trajectoires incomplètes exclues : {m['incompletes_exclues']}"
        )
    )
    return OK


def _memoire_oublier(args: argparse.Namespace) -> int:
    d = commandes_memoire.oublier(hote=args.hote, mission=args.mission)
    if args.json:
        print(_json(d))
        return OK
    print(
        _lignes_nettoyees(
            f"{d['episodes_retires']} épisode(s) retiré(s) ; instantanés réécrits : "
            f"{', '.join(d['instantanes_reecrits']) or 'aucun'} ; à réentraîner : "
            f"{', '.join(d['composants_a_reentrainer']) or 'rien'}"
        )
    )
    return OK


def _memoire_exporter(args: argparse.Namespace) -> int:
    objets = commandes_memoire.exporter(args.instantane, args.format, args.sensible)
    texte = "".join(json.dumps(o, ensure_ascii=True, sort_keys=True, separators=(",", ":")) + "\n" for o in objets)
    if args.sortie is None:
        sys.stdout.write(texte)
        return OK
    sortie = Path(args.sortie)
    temporaire = sortie.with_name(sortie.name + ".tmp")
    temporaire.write_text(texte, encoding="ascii")
    temporaire.replace(sortie)
    print(_lignes_nettoyees(f"{len(objets)} ligne(s) écrite(s) dans {sortie}"))
    return OK


def _memoire_importer(args: argparse.Namespace) -> int:
    bilan = commandes_memoire.importer(Path(args.fichier), source=args.source)
    print(_lignes_nettoyees(f"{bilan.lus} ligne(s) lue(s) : {bilan.ecrits} écrite(s), {bilan.doublons} doublon(s), "
                            f"{len(bilan.refuses)} refusée(s)."))  # fmt: skip
    for refus in bilan.refuses[:20]:
        print(_lignes_nettoyees(f"  {refus}"))
    return OK


def _memoire_juger(args: argparse.Namespace) -> int:
    d = commandes_memoire.juger(args.entrainement, args.evaluation)
    if args.json:
        print(_json(d))
        return OK
    e, v = d["entrainement"], d["evaluation"]
    lignes = [
        f"Entraînement : « {e['instantane']} » v{e['version']}, {e['effectif']} épisode(s), {', '.join(e['hotes'])}",
        f"Évaluation : « {v['instantane']} » v{v['version']}, {v['effectif']} épisode(s), {', '.join(v['hotes'])}",
    ]
    for nom, r in d["temoins"].items():
        lignes.append(f"  {nom} : perte log {r['perte_log']:.4f} ; Brier {r['brier']:.4f} ; jugés {r['effectif']}")
    print(_lignes_nettoyees("\n".join(lignes)))
    return OK


# ═══ Modèles appris (`wisp modele`) ══════════════════════════════════════════════════════════════


def _action_de_modele(args: argparse.Namespace) -> int:
    """Le groupe `wisp modele` : 0 succès, 2 entrée invalide (refus écrit sur la sortie d'erreur)."""
    try:
        return {
            "entrainer": _modele_entrainer,
            "evaluer": _modele_evaluer,
            "activer": _modele_activer,
            "lister": _modele_lister,
            "revenir": _modele_revenir,
        }[args.action](args)
    except (commandes_modele.ModeleRefuse, commandes_memoire.InstantaneRefuse) as erreur:
        _err(f"Refus : {_lignes_nettoyees(str(erreur))}")
        return USAGE


def _modele_entrainer(args: argparse.Namespace) -> int:
    m = commandes_modele.entrainer(
        args.instantane, nom=args.nom, graine=args.graine, jour_de_coupure=args.jour_de_coupure
    )
    print(_lignes_nettoyees(
        f"Candidat « {m['nom']} » version {m['version']} ({m['nb_parametres']} paramètres, graine {m['graine']}). "
        "Il n'est pas actif : `wisp modele evaluer` puis `wisp modele activer`."
    ))  # fmt: skip
    return OK


def _graines(texte: str) -> range:
    debut, _, fin = texte.partition("-")
    try:
        return range(int(debut), int(fin or debut) + 1)
    except ValueError:
        raise commandes_modele.ModeleRefuse(f"graines illisibles : {texte!r} (ex. 1-5)") from None


def _modele_evaluer(args: argparse.Namespace) -> int:
    rapport = commandes_modele.evaluer(
        args.nom, args.version, args.instantane_eval, graines=_graines(args.graines), pages=args.pages, monde=args.monde
    )
    if args.json:
        print(_json(rapport))
        return OK
    for c in rapport["criteres"]:
        etat = "non mesuré" if c["tenu"] is None else "tenu" if c["tenu"] else "non tenu"
        print(_lignes_nettoyees(f"{c['code']}  {etat:<10}  {c['valeur']}  (seuil : {c['seuil']})"))
    print(_lignes_nettoyees(f"Verdict : {rapport['verdict']}" + "".join(f"\n  - {r}" for r in rapport["raisons"])))
    return OK  # un verdict « echoue » est un résultat, pas une erreur


def _modele_activer(args: argparse.Namespace) -> int:
    commandes_modele.activer(args.nom, args.version)
    print(f"Version active : {args.nom} {args.version}")
    return OK


def _modele_lister(args: argparse.Namespace) -> int:
    versions = commandes_modele.lister(args.nom)
    if args.json:
        print(_json(versions))
        return OK
    if not versions:
        print(f"Aucune version de « {args.nom} ».")
    for v in versions:
        verdict = v["verdict"] or "pas évalué"
        print(
            _lignes_nettoyees(f"{v['version']}  {v['statut']:<8}  {verdict:<10}  instantané {v['instantane']['nom']}")
        )
    return OK


def _modele_revenir(args: argparse.Namespace) -> int:
    print(f"Version active rétablie : {commandes_modele.revenir(args.nom)}")
    return OK


def _action_de_recolte(args: argparse.Namespace, reglages: Reglages, moteur_prete: Any | None = None) -> int:
    if args.action == "lancer":
        return _lancer(args, reglages, moteur_prete)
    actions = {
        "lancer": _lancer,
        "reprendre": _reprendre,
        "etat": _etat,
        "essayer": _essayer,
        "noter": _noter,
        "veiller": _veiller,
    }
    return actions[args.action](args, reglages)


def _executer_protege(faire: Callable[[], int]) -> int:
    try:
        return faire()
    except IdentiteRefusee as erreur:  # bannie, en alerte depuis moins d'une heure, ou prise : un refus
        _err(f"Refus : {_lignes_nettoyees(str(erreur))}")
        return USAGE
    except (RefusParcours, RecetteInvalide) as erreur:
        texte = _lignes_nettoyees(str(erreur))
        _err(texte if isinstance(erreur, RecetteInvalide) else f"Refus : {texte}")
        return USAGE
    except BrokenPipeError:  # `wisp recolte etat --pages | head` : le lecteur a fermé le tube, ce n'est pas une erreur
        _fermer_la_sortie()
        return OK
    except Exception as erreur:  # noqa: BLE001 — la commande rend un code, jamais une trace
        # Un certificat TLS non vérifiable : la cause est nommée (le magasin de CA, jamais « intermédiaire non
        # envoyé » à tort), comme le profil le fait (`profil.explication_certificat`).
        _err(f"Erreur : {nettoyer(str(erreur))}{explication_certificat(str(erreur))}")
        return ALERTE


def _appliquer_generation(args: argparse.Namespace) -> bool:
    """`--generation` : remplit les options équivalentes (`wisp.generations`). Vrai pour le hasard (exploration à 1, que
    `--exploration` seul refuse). Un conflit ou un bandit sans modèle actif : refus avant toute requête (code 2)."""
    nom = getattr(args, "generation", None)
    if nom is None:
        return False
    from .generations import GENERATIONS, conflits

    pris = conflits(args)
    if pris:
        raise RefusParcours(f"--generation {nom} remplace {', '.join(pris)} : donner l'un ou l'autre")
    g = GENERATIONS[nom]
    if g.modele:
        from .ia.chargeur import charger_decideur

        if charger_decideur(alerte=lambda _: None) is None:
            raise RefusParcours(
                f"--generation {nom} demande un modèle actif (`wisp modele activer`) : aucun, ou illisible"
            )
    args.moteur, args.sans_memoire, args.sans_modele = g.moteur, not g.memoire, not g.modele
    args.cerveau = True if g.cerveau else (False if g.memoire else None)
    args.exploration = g.exploration
    return g.exploration is not None


def _lancer(args: argparse.Namespace, reglages: Reglages, moteur_prete: Any | None = None) -> int:
    if getattr(args, "lecture_humaine", False):
        os.environ["WISP_LECTURE_HUMAINE"] = "1"  # lu par `navigateur.options_navigateur`
    hasard = _appliquer_generation(args)
    chemin = Path(args.recette)
    godmode = getattr(args, "godmode", False)
    if godmode:  # périmètre ouvert, aucune autorisation exigée ; appliqué après la recette et les options
        reglages = reglages_ouverts(reglages)
    recette, texte = _lire_recette(chemin, sans_autorisation=godmode)
    hotes_en_plus = _hotes_de_la_ligne(args)
    recette = recette_elargie(recette, hotes_en_plus)
    if args.pages_max is not None and args.pages_max < 1:
        raise RefusParcours("--pages-max : au moins 1")
    defis = _defis_de_la_ligne(args, recette)
    _verifier_exploration(args, recette, hasard=hasard)
    if args.identites is not None:
        return _lancer_partage(args, reglages, chemin, recette, texte, defis, hotes_en_plus)
    _sans_identites(args)
    nom_moteur = args.moteur or recette.moteur
    options = Options(
        tranche=_tranche(args.tranche),
        pages_max=args.pages_max,
        sans=_types_exclus(args.sans),
        tout_refaire=args.tout_refaire,
        respecter_robots=args.robots,
        sans_cache=args.sans_cache,
        proxy_robots=args.proxy_robots,
        user_agent_robots=args.user_agent_robots,
        defis=defis,
        hotes_en_plus=hotes_en_plus,
        memoire=not args.sans_memoire,
        source=args.source,
        sensible=_identifiant_sensible(args),
        cerveau=args.cerveau,
        exploration=args.exploration,
        sans_modele=args.sans_modele,
        godmode=godmode,
        strict=getattr(args, "strict", False),
    )
    if isinstance(moteur_prete, MoteurDePagesLues) and nom_moteur == "navigateur":
        moteur = moteur_prete  # l'échantillon d'un `--essai` : les pages que Chrome a lues, rien d'autre
    else:
        moteur = construire_moteur(  # ne touche pas au réseau
            nom_moteur, recette, reglages, args.identite, defis, rapide_prete=moteur_prete
        )  # `wisp "<demande>"` prête son moteur rapide : même connexion, mêmes pages lues
    parcours = Parcours(
        recette, texte, str(chemin.resolve()), moteur, _dossier(args, recette.nom), options,
        options_reprise=_options_reprise(args),
    )  # fmt: skip
    parcours.verifier_avant_lancer()  # tous les refus qui n'ont pas besoin du site, avant d'ouvrir quoi que ce soit
    parcours.refuser_proxy_robots([proxy_masque_de(args.identite)] if args.identite else [])
    _dire_sensible(options.sensible, ecrit=options.memoire)
    return _code(parcours.lancer())


def _verifier_exploration(args: argparse.Namespace, recette, *, hasard: bool = False) -> None:
    """`--exploration` : refusée (code 2) avant toute requête si un hôte de la recette n'est pas d'expérience.
    `hasard` (`--generation hasard`) : l'exploration à 1 est permise, avec les mêmes contrôles d'hôtes."""
    if args.exploration is None:
        return
    from .ia.exploration import EPSILON_MAX, ExperienceRefusee, charger_sites_autorises, hote_d_experience

    if not hasard and not 0.0 <= args.exploration <= EPSILON_MAX:
        raise RefusParcours(f"--exploration : un nombre de 0 à {EPSILON_MAX}")
    if args.identites is not None:
        raise RefusParcours("--exploration ne va pas encore avec `--identites` (récolte partagée)")
    try:
        sites = charger_sites_autorises()
    except ExperienceRefusee as erreur:
        raise RefusParcours(str(erreur)) from None
    interdits = sorted(h for h in recette.hotes if not hote_d_experience(h, sites))
    if interdits:
        raise RefusParcours(
            f"--exploration refusée : {', '.join(interdits)} n'est pas un hôte d'expérience (faux site, laboratoire "
            "local ou site de experiences/sites-autorises.yaml). Une vraie récolte n'est jamais une expérience."
        )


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
        construire_moteur("navigateur", recette, reglages, defis=defis),  # sa seule description : rien n'est lancé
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
        construire_moteur("navigateur", recette, reglages, defis=defis),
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
        moteur = construire_moteur("navigateur", recette, reglages, identite=nom, defis=options.defis)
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
        from .ia.chargeur import charger_decideur
        from .ia.retrait import decideur_de_retrait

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
                from .memoire.ecrivain import Ecrivain
                from .memoire.producteur import Producteur, commit_de_wisp
                from .parcours import _empreinte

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


def _passe_de(args: argparse.Namespace) -> tuple[Path, dict[str, Any]]:
    """Dossier et dernière passe de la récolte nommée, ou refus."""
    dossier = _dossier(args, args.nom)
    if not (dossier / "etat.sqlite3").is_file():
        raise RefusParcours(f"aucune récolte « {args.nom} » dans {dossier} (`--sortie` si elle est ailleurs)")
    etat = Etat(dossier / "etat.sqlite3")
    try:
        passe = etat.derniere_passe()
    finally:
        etat.fermer()
    if passe is None:
        raise RefusParcours(f"aucune passe dans l'état de « {args.nom} »")
    return dossier, passe


def _passe_en_godmode(passe: dict[str, Any]) -> bool:
    """La passe a-t-elle été lancée avec `--godmode` ? Gardé dans son état : la reprise reste en godmode."""
    return bool((passe["options"] or {}).get("godmode", False))


def _passe_en_strict(passe: dict[str, Any]) -> bool:
    """La passe a-t-elle été lancée avec `--strict` ? Gardé dans son état : la reprise compte les échecs de lecture
    de la même façon (sans, une reprise ne change pas le code de sortie de la passe)."""
    return bool((passe["options"] or {}).get("strict", False))


def _recette_de_la_passe(
    passe: dict[str, Any], *, en_plus: Iterable[str] = (), dire: bool = False
) -> tuple[Recette, str]:
    """La recette de la passe, avec son périmètre : les hôtes de `--hote` gardés dans l'état de la passe (et ceux de
    `en_plus`, demandés à cette reprise). Une reprise garde donc le même périmètre."""
    chemin = Path(passe["chemin_recette"])
    godmode = _passe_en_godmode(passe)  # une passe lancée en godmode se relit comme elle a été lancée
    if chemin.is_file():
        recette, texte = _lire_recette(chemin, sans_autorisation=godmode)
    else:
        print(f"Recette d'origine absente ({chemin}) : copie gardée au début de la passe.", flush=True)
        texte = passe["texte_recette"]
        recette = lire_texte(texte, source="copie de la passe", sans_autorisation=godmode)
    gardes = tuple((passe["options"] or {}).get("hotes_en_plus", ()))
    if dire and (gardes or tuple(en_plus)):
        print(
            "Périmètre de la reprise : les hôtes de la recette, plus ceux de --hote : "
            f"{', '.join(dict.fromkeys([*gardes, *en_plus]))}.",
            flush=True,
        )
    return recette_elargie(recette, [*gardes, *en_plus]), texte


def _hotes_de_la_passe(passe: dict[str, Any], nouveaux: Iterable[str] = ()) -> tuple[str, ...]:
    """Les hôtes ajoutés par `--hote` : ceux gardés dans la passe, puis ceux de cette reprise."""
    return tuple(dict.fromkeys([*(passe["options"] or {}).get("hotes_en_plus", ()), *nouveaux]))


def _defis_de_la_passe(passe: dict[str, Any], recette: Recette) -> ReglageDefis:
    """Le réglage des défis de la passe (gardé dans son état), sinon celui de la recette (passe plus ancienne)."""
    gardee = (passe["options"] or {}).get("defis")
    return ReglageDefis.depuis_dict(gardee) if gardee else defis_effectifs(recette)


def _reprendre(args: argparse.Namespace, reglages: Reglages) -> int:
    dossier, passe = _passe_de(args)
    if (passe["options"] or {}).get("partagee"):
        return _reprendre_partage(args, reglages, dossier, passe)
    if args.identites is not None:
        raise RefusParcours(
            f"--identites : la passe {passe['numero']} n'est pas partagée entre identités (lancée sans `--identites`)"
        )
    _sans_identites(args)
    if _passe_en_godmode(passe):
        reglages = reglages_ouverts(reglages)
    nouveaux = _hotes_de_la_ligne(args)
    recette, texte = _recette_de_la_passe(passe, en_plus=nouveaux, dire=True)
    nom_garde = str(passe["moteur"]["nom"] or "http")  # un état d'avant ne nomme pas son moteur
    nom_moteur = {"rapide": "http"}.get(nom_garde, nom_garde)
    defis = _defis_de_la_passe(passe, recette)
    moteur = construire_moteur(nom_moteur, recette, reglages, identite_de_la_passe(passe), defis)  # même identité
    parcours = Parcours(
        recette, texte, passe["chemin_recette"], moteur, dossier,
        Options(
            defis=defis, hotes_en_plus=_hotes_de_la_passe(passe, nouveaux), memoire=not args.sans_memoire,
            sensible=args.sensible, cerveau=args.cerveau, godmode=_passe_en_godmode(passe),
            strict=_passe_en_strict(passe),
        ),
        options_reprise=_options_reprise(args),
    )  # fmt: skip
    parcours.verifier_avant_reprendre(maintenant=args.maintenant, recette_modifiee=args.recette_modifiee)
    bilan = parcours.reprendre(
        maintenant=args.maintenant, recette_modifiee=args.recette_modifiee, pages_max=args.pages_max
    )
    return _code(bilan)


def _robots_de_la_passe(passe: dict[str, Any]) -> list[dict[str, Any]]:
    """Par origine : lu (date), pris dans le cache (âge) ou absent, et par quelle sortie (proxy robots ou direct)."""
    lignes = []
    for origine, r in (passe["robots"] or {}).items():
        if not r.get("respecte", True):
            lignes.append({"origine": origine, "etat": "ignoré (sans --robots)", **_lecture_robots(r)})
            continue
        lignes.append({"origine": origine, "etat": r.get("etat"), "statut": r.get("statut"), **_lecture_robots(r)})
    return lignes


def _lecture_robots(r: dict[str, Any]) -> dict[str, Any]:
    return {k: r.get(k) for k in ("lecture", "lu_le", "age_s", "sortie")}


def donnees_etat(dossier: Path, passe: dict[str, Any], *, avec_pages: bool = False) -> dict[str, Any]:
    """Tout ce que `wisp recolte etat` dit d'une récolte, en données (`--json` l'écrit tel quel)."""
    etat = Etat(dossier / "etat.sqlite3")
    try:
        numero = passe["numero"]
        base = etat.passe_de_base(numero)
        donnees: dict[str, Any] = {
            "recette": passe["recette"],
            "dossier": str(dossier),
            "passe": numero,
            "statut": passe["statut"],
            "debut": passe["debut"],
            "fin": passe["fin"],
            "tourne": Verrou(dossier / "verrou").pris(),
            "moteur": (passe["moteur"] or {}).get("nom"),
            "defis": (passe["options"] or {}).get("defis"),
            "pages": etat.compteurs(numero),
            "pages_par_type": etat.faites_par_type(numero),
            "enregistrements": etat.nb_enregistrements(),
            "alertes_lecture": etat.alertes_lecture(numero),
            "hotes_en_plus": list((passe["options"] or {}).get("hotes_en_plus", ())),
            "hors_site_hotes": etat.hors_site_par_hote(numero),
            "robots": _robots_de_la_passe(passe),
            "arret": passe["arret"],
            "escalade": [e["detail"] for e in etat.evenements(numero) if e["genre"] == "escalade"],
            "pauses_humaines": [
                e["detail"]
                for e in etat.evenements(numero)
                if e["genre"] == "defi_attente_humaine" and e["detail"].get("phase") == "fin"
            ],
            "passe_de_base": base,
            "incrementale": None,
            "pages_par_niveau": None,
            "lectures_par_niveau": None,
        }
        # Moteur `auto` : les comptes par cran sont au compte rendu `resume.json` de la passe (écrit à sa fin).
        fichier_resume = dossier / f"passe-{numero:03d}" / "resume.json"
        if fichier_resume.is_file():
            escalade = json.loads(fichier_resume.read_text(encoding="utf-8")).get("escalade") or {}
            donnees["pages_par_niveau"] = escalade.get("pages_par_niveau")
            donnees["lectures_par_niveau"] = escalade.get("lectures_par_niveau")
        if numero > base and not (passe["options"] or {}).get("tout_refaire"):
            relues = etat.pages_relues(numero, base)
            lues = donnees["pages"]["lues"]
            donnees["incrementale"] = {
                "lues": lues,
                "relues": relues,
                "neuves": lues - relues,
                "evitees": donnees["pages"]["evitees"],
                "non_modifiees": etat.pages_non_modifiees(numero)[0],
                "octets_evites": etat.pages_non_modifiees(numero)[1],
            }
        if (passe["options"] or {}).get("partagee"):
            pages = etat.pages_par_identite(numero)
            tenues = etat.en_cours_par_identite(numero)
            a_faire, en_cours = etat.pages_restantes(numero)
            decrites = gestionnaire.decrire_identites(etat, numero, passe["options"])
            donnees["partage"] = {
                "file": {"a_faire": a_faire, "en_cours": en_cours},
                "identites": [
                    {
                        "nom": i["nom"],
                        "etat": (lire_etat(i["nom"]) or {}).get("etat", "inconnue"),
                        "lues": pages.get(i["nom"], {}).get("lues", 0),
                        "echecs": pages.get(i["nom"], {}).get("echecs", 0),
                        "en_cours": tenues.get(i["nom"], 0),
                        "visites": i["visites"],
                        "derniere_visite": i["derniere_visite"],
                        "proxy": i["proxy"],
                        "travaille": gestionnaire.travailleur_vivant(dossier, i["nom"]),
                        **{
                            cle: decrites["identites"][i["nom"]][cle]
                            for cle in ("usure", "origine", "remplace", "remplacee_par")
                        },
                    }
                    for i in etat.identites(numero)
                ],
                "renouvellement": decrites["renouvellement"],
            }
        if avec_pages:
            donnees["journal_pages"] = etat.lignes_pages(numero)
    finally:
        etat.fermer()
    return donnees


def _dire_robots(r: dict[str, Any]) -> str:
    """Une ligne : `lu le … (sortie)`, `cache de N min (sortie)`, `absent` ou `non lu` ; `ignoré` sans `--robots`."""
    if r["lecture"] is None:
        return str(r["etat"])  # passe d'avant le lecteur à part, ou robots ignoré sans lecture
    quand = f"lu le {r['lu_le']}" if r["lecture"] == "réseau" else f"cache de {(r['age_s'] or 0) // 60} min"
    etat = {
        "absent": "absent (tout est permis), ",
        "inaccessible": "inaccessible, ",
        "non lu": "non lu (page de vérification), ",
    }.get(str(r["etat"]), "")
    return f"{etat}{quand} · sortie : {r['sortie']}"


def _etat(args: argparse.Namespace, reglages: Reglages) -> int:
    dossier, passe = _passe_de(args)
    d = donnees_etat(dossier, passe, avec_pages=args.pages)
    if args.json:
        print(json.dumps(d, ensure_ascii=True, indent=2, default=str))  # ASCII : jamais de contrôle brut au terminal
        return OK
    c = d["pages"]
    par_type = ", ".join(f"{n} {t}" for t, n in d["pages_par_type"].items())
    enregistrements = ", ".join(f"{n} {nom}" for nom, n in d["enregistrements"].items()) or "aucun"
    print(f"Récolte {d['recette']} · dossier {d['dossier']}")
    print(
        f"passe {d['passe']} · {d['statut']} · début {d['debut']}"
        + (f" · fin {d['fin']}" if d["fin"] else "")
        + (" · une passe tourne en ce moment (verrou pris)" if d["tourne"] else "")
    )
    print(
        f"  {pages_faites(c['faites'])} ({par_type or 'aucune'}), {c['a_faire']} à faire, "
        f"{c['echecs']} échec(s) de lecture (dont {c['anormales']} anormale(s), {c['introuvables']} introuvable(s), "
        f"{c['fins']} fin(s) déclarée(s) par la recette), "
        f"{c['interdites_robots']} interdite(s) par robots.txt, {c['hors_site']} lien(s) hors site"
    )
    if d["incrementale"]:
        i = d["incrementale"]
        print(
            f"  incrémentale : {i['lues']} lue(s) ({i['relues']} relue(s), {i['neuves']} neuve(s)), "
            f"{i['evitees']} évitée(s) car déjà lues"
        )
        print(f"  cache : {i['non_modifiees']} page(s) non modifiée(s) (304), ~{i['octets_evites']} octet(s) évité(s)")
    print(f"  enregistrements : {enregistrements}")
    for r in d["robots"]:
        print(nettoyer(f"  robots.txt {r['origine']} : {_dire_robots(r)}"))
    if d["defis"]:
        g = d["defis"]
        suite = f", pause humaine {g['attente_humain_s']:g} s au plus" if g["humain"] and not g["resoudre"] else ""
        print(f"  défis : clic automatique {'oui' if g['resoudre'] else 'non'}{suite}")
    for montee in d["escalade"]:
        print(nettoyer(f"  escalade : {montee['de']} → {montee['vers']} sur {montee['adresse']} ({montee['motif']})"))
    for cle, libelle in (("pages_par_niveau", "pages rendues par cran"), ("lectures_par_niveau", "lectures par cran")):
        if d[cle]:
            print(f"  {libelle} : " + ", ".join(f"{cran} {n}" for cran, n in d[cle].items()))
    for pause in d["pauses_humaines"]:
        issue = "levée" if pause["levee"] else "non levée"
        print(nettoyer(f"  pause humaine sur {pause['adresse']} : {issue} après {pause['attente_s']:g} s"))
    for ligne in lignes_alertes(d["alertes_lecture"]):
        print(f"  {ligne}")
    if d["hotes_en_plus"]:
        print(nettoyer(f"  hôtes ajoutés par --hote : {', '.join(d['hotes_en_plus'])}"))
    for ligne in lignes_hors_site(d["hors_site_hotes"]):
        print(nettoyer(f"  {ligne}"))
    if d["arret"]:
        a = d["arret"]
        print(nettoyer(f"  arrêt : signe d'alerte ({a['detail']}) sur {a['adresse']} à {a['quand']}"))
    if "partage" in d:
        _etat_partage(d["partage"])
    if args.pages:
        print("\nJournal des pages (n°, heure, statut, type, durées, enregistrements, liens neufs, décision) :")
        for ligne in d["journal_pages"]:
            print(
                nettoyer(
                    f"{ligne['rang_lecture']:>5} {ligne['lu_le']} {ligne['statut']} {ligne['type']:<10} "
                    f"{ligne['duree_chargement_ms'] or 0:>7.0f} ms {ligne['duree_totale_ms'] or 0:>7.0f} ms "
                    f"{ligne['enregistrements']:>3} enreg. {ligne['liens_neufs']:>3} liens {ligne['decision']:<11} "
                    f"{ligne['adresse']}"
                )
            )
    return OK


def _etat_partage(partage: dict[str, Any]) -> None:
    """Récolte partagée : chaque identité (son état, ses pages, ses visites) et la file commune."""
    print(f"  identités : {len(partage['identites'])}")
    for i in partage["identites"]:
        ligne = (
            f"    {i['nom']} · {i['etat']} · {i['lues']} lue(s), {i['echecs']} échec(s), {i['en_cours']} en cours · "
            f"{i['visites']} visite(s)"
        )
        derniere = i["derniere_visite"]
        if derniere:
            ligne += f", dernière le {derniere['debut']} ({derniere['statut']}, {derniere['pages']} page(s))"
        if i["proxy"]:
            ligne += f" · proxy {i['proxy']}"
        if i["usure"]:
            ligne += f" · usure {i['usure']['score']:g}"
        if i["remplace"]:
            ligne += f" · neuve (remplace {i['remplace']})"
        if i["remplacee_par"]:
            ligne += f" · remplacée par {i['remplacee_par']}"
        if i["travaille"]:
            ligne += " · en visite en ce moment"
        print(nettoyer(ligne))
    r = partage["renouvellement"]
    if r["max"] is not None:
        print(
            f"  renouvellement : {r['utilise']} sur {r['max']} · créées {', '.join(r['creees']) or 'aucune'} · "
            f"retirées {', '.join(r['retirees']) or 'aucune'} · bannies {', '.join(r['bannies']) or 'aucune'}"
        )
        for refus in r["refus"]:
            print(nettoyer(f"    {refus['ancienne']} non remplacée : {refus['motif']}"))
    print(f"  file : {partage['file']['a_faire']} à faire, {partage['file']['en_cours']} en cours")


def _essayer(args: argparse.Namespace, reglages: Reglages) -> int:
    _dire_sensible(_identifiant_sensible(args), ecrit=False)
    recette, _ = _lire_recette(Path(args.recette))
    recette = recette_elargie(recette, _hotes_de_la_ligne(args))
    defis = _defis_de_la_ligne(args, recette)
    moteur = construire_moteur(args.moteur or recette.moteur, recette, reglages, defis=defis)
    essai = essayer(
        recette, moteur, args.adresse, type_page=args.type, tranche=_tranche(args.tranche),
        respecter_robots=args.robots, lecteur_robots=_lecteur_de_la_ligne(args, recette),
    )  # fmt: skip
    return _afficher_essai(essai)


def _afficher_essai(essai: Essai) -> int:
    """Ce qu'une recette trouve dans une page : enregistrements, liens, alertes (`essayer` et `recette proposer`)."""
    print(nettoyer(f"Page {essai.adresse_finale} · statut {essai.statut or '(aucun)'} · type {essai.type}"))
    if essai.resultat is None:
        raison = "aucune réponse" if essai.statut is None else f"statut {essai.statut} (hors 2xx)"
        _err(f"Page non lue : {raison}.")
        return ALERTE
    resultat = essai.resultat
    if not resultat.conforme:
        _err(nettoyer(f"Page non conforme au type « {essai.type} » : {'; '.join(resultat.alertes)}"))
        return ALERTE
    print(f"Enregistrements ({len(resultat.enregistrements)}) :")
    for e in resultat.enregistrements:
        print(
            nettoyer(
                f"  {e.collection} {list(e.cle)}"
                + (f" · relocalisés : {', '.join(e.relocalises)}" if e.relocalises else "")
            )
        )
        for nom, valeur in e.donnees.items():
            print(nettoyer(f"    {nom}: {valeur!r}"[:200]))
    print(f"Liens à suivre ({len(resultat.liens)}) :")
    for lien in resultat.liens[:20]:
        print(nettoyer(f"  {lien.type:<10} {lien.adresse}"))
    if len(resultat.liens) > 20:
        print(f"  … et {len(resultat.liens) - 20} autres")
    for alerte in resultat.alertes:
        print(nettoyer(f"Alerte : {alerte}"))
    return OK


# ═══ Recette proposée par un modèle local ══════════════════════════════════════════════════════


def _lire_pour_proposer(
    moteur: Moteur, adresses: list[str], respecter_robots: bool, lecteur: LecteurRobots
) -> list[str]:
    """Le HTML de chaque adresse (même hôte). Avec `--robots` : un robots.txt par origine, lu par le lecteur à part
    (jamais par le moteur) avant que le moteur ne s'ouvre ; puis une requête par page."""
    if respecter_robots:
        for adresse in adresses:
            chemin = urlsplit(adresse)
            robots = lecteur.lire(adresse).robots(lecteur.agent)  # un robots.txt par origine (cache compris)
            if robots.etat == "non lu":  # une page à la place du fichier : rien n'est lu, donc rien n'est permis
                raise RefusParcours(
                    f"robots.txt non lu (page de vérification, statut {robots.statut}) : {adresse} "
                    "(sans `--robots`, robots.txt est ignoré)"
                )
            if robots.etat == "inaccessible" or not robots.permis(
                chemin.path + (f"?{chemin.query}" if chemin.query else "")
            ):
                raise RefusParcours(
                    f"robots.txt ne permet pas cette page : {adresse} (sans `--robots`, robots.txt est ignoré)"
                )
    moteur.ouvrir()
    try:
        pages: list[str] = []
        for adresse in adresses:
            reponse = moteur.lire(adresse)
            if reponse.statut is None or not 200 <= reponse.statut < 300:
                raise RefusParcours(f"page non lue : {adresse} (statut {reponse.statut or 'aucune réponse'})")
            pages.append(reponse.html)
        return pages
    finally:
        moteur.fermer()


def _proposer(args: argparse.Namespace, reglages: Reglages) -> int:
    adresses = [args.adresse] + ([args.fiche] if args.fiche else [])
    for adresse in adresses:
        morceaux = urlsplit(adresse)
        if morceaux.scheme not in ("http", "https") or not morceaux.hostname or "'" in adresse or "\n" in adresse:
            raise RefusParcours(f"adresse http(s) complète attendue, reçu « {nettoyer(adresse)} »")
    en_plus = _hotes_de_la_ligne(args)
    perimetre = [*hotes_du_site(args.adresse), *en_plus]
    if args.fiche and not correspond(urlsplit(args.fiche).hostname or "", perimetre):
        raise RefusParcours(
            "la page fiche doit être sur le même hôte que la page de liste, ou l'un de ses sous-domaines "
            "(`--hote` pour un autre hôte)"
        )
    try:
        client = ClientOpenAI(args.point, args.modele)  # refuse tout autre serveur que la machine, avant tout réseau
    except PointRefuse as erreur:
        raise RefusParcours(str(erreur)) from erreur
    sortie = Path(args.sortie) if args.sortie else None
    if sortie is not None and sortie.exists() and not args.ecraser:
        raise RefusParcours(f"{sortie} existe déjà (`--ecraser` pour le remplacer)")
    _dire_sensible(_identifiant_sensible(args), ecrit=False)
    recette_profil = _recette_de_profil(args.adresse, en_plus)
    moteur = construire_moteur(args.moteur, recette_profil, reglages)
    pages = _lire_pour_proposer(moteur, adresses, args.robots, _lecteur_de_la_ligne(args, recette_profil))
    signes = signes_js(pages[0])
    if signes.probable:
        _err(
            f"Attention : la page semble écrite par JavaScript ({', '.join(signes.signes)}) : "
            "essayer `--moteur navigateur`."
        )
    try:
        brouillon = proposer(
            args.adresse,
            pages[0],
            pages[1] if args.fiche else None,
            client=client,
            url_fiche=args.fiche,
            moteur=args.moteur,
            hotes_en_plus=en_plus,
        )
    except RecetteLLMEchec as erreur:
        _err(f"Aucun brouillon : {_lignes_nettoyees(str(erreur))}")
        return ALERTE
    except ErreurLLM as erreur:
        _err(f"Modèle local : {_lignes_nettoyees(str(erreur))}")
        return ALERTE
    if sortie is None:
        sortie = outputs() / "recettes-proposees" / f"{brouillon.recette.nom}.yaml"
    sortie.parent.mkdir(parents=True, exist_ok=True)
    sortie.write_text(brouillon.texte, encoding="utf-8")
    print(f"Brouillon écrit : {sortie}")
    print(
        f"Modèle {args.modele} : {brouillon.appels} appel(s), {brouillon.jetons} jetons de réponse, "
        f"{brouillon.duree_s:.1f} s. À relire, `autorisation` à remplir, avant de récolter."
    )
    for motif in brouillon.refus:
        print(nettoyer(f"Première réponse refusée : {motif}"))
    for alerte in brouillon.alertes:
        print(nettoyer(f"Alerte du contrôle : {alerte}"))
    code = _afficher_essai(essayer(brouillon.recette, None, args.adresse, type_page="liste", html=pages[0]))
    if args.fiche:
        print()
        code = max(
            code, _afficher_essai(essayer(brouillon.recette, None, args.fiche, type_page="fiche", html=pages[1]))
        )
    return code


# ═══ Notation contre une vérité ════════════════════════════════════════════════════════════════


def _cles_par_collection(recette: Recette) -> dict[str, list[str]]:
    """Les champs qui font la clé de chaque collection de la recette."""
    cles: dict[str, list[str]] = {}
    for page in recette.pages.values():
        for regle in page.enregistrements:
            cles[regle.collection] = list(regle.cle)
    return cles


def _lire_verite(chemin: Path) -> list[dict[str, Any]]:
    """Le JSON Lines de vérité : une ligne par enregistrement attendu, `collection` + les champs attendus."""
    try:
        lignes = chemin.read_text(encoding="utf-8").splitlines()
    except OSError as erreur:
        raise RefusParcours(f"vérité introuvable ou illisible : {chemin} ({erreur})") from erreur
    verite: list[dict[str, Any]] = []
    for rang, ligne in enumerate(lignes, 1):
        if not ligne.strip():
            continue
        try:
            donnees = json.loads(ligne)
        except ValueError as erreur:
            raise RefusParcours(f"vérité : ligne {rang} n'est pas du JSON ({erreur})") from erreur
        if not isinstance(donnees, dict) or not isinstance(donnees.get("collection"), str):
            raise RefusParcours(f"vérité : ligne {rang} : un objet avec une clé « collection » est attendu")
        verite.append(donnees)
    if not verite:
        raise RefusParcours(f"vérité vide : {chemin}")
    return verite


def noter_recolte(
    recoltes: dict[str, list[dict[str, Any]]], verite: list[dict[str, Any]], cles: dict[str, list[str]]
) -> dict[str, dict[str, Any]]:
    """Compare les enregistrements récoltés (par collection) à la vérité : combien d'enregistrements attendus sont
    retrouvés (par leur clé), combien de leurs champs sont exacts, combien d'enregistrements sont en trop. Un champ
    absent de la vérité n'est pas noté ; une valeur se compare telle quelle (type compris)."""
    notes: dict[str, dict[str, Any]] = {}
    for collection in sorted({v["collection"] for v in verite}):
        cle = cles.get(collection)
        if cle is None:
            raise RefusParcours(f"vérité : la collection « {collection} » n'existe pas dans la recette")
        attendus = [v for v in verite if v["collection"] == collection]
        absents = sorted({c for v in attendus for c in cle if c not in v})
        if absents:
            raise RefusParcours(f"vérité : la clé « {', '.join(absents)} » manque à des lignes de « {collection} »")
        trouves = {tuple(r.get(c) for c in cle): r for r in recoltes.get(collection, [])}
        retrouves = champs_attendus = champs_exacts = 0
        fautes: dict[str, int] = {}
        for attendu in attendus:
            recolte = trouves.get(tuple(attendu[c] for c in cle))
            champs = [c for c in attendu if c != "collection"]
            champs_attendus += len(champs)
            if recolte is None:
                continue
            retrouves += 1
            for champ in champs:
                if recolte.get(champ) == attendu[champ]:
                    champs_exacts += 1
                else:
                    fautes[champ] = fautes.get(champ, 0) + 1
        cles_attendues = {tuple(a[c] for c in cle) for a in attendus}
        notes[collection] = {
            "attendus": len(attendus),
            "retrouves": retrouves,
            "en_trop": sum(1 for k in trouves if k not in cles_attendues),
            "champs_attendus": champs_attendus,
            "champs_exacts": champs_exacts,
            "erreurs_par_champ": dict(sorted(fautes.items())),
        }
    return notes


def _noter(args: argparse.Namespace, reglages: Reglages) -> int:
    if not 0 < args.seuil <= 1:
        raise RefusParcours("--seuil : un nombre entre 0 (exclu) et 1")
    dossier, passe = _passe_de(args)
    recette, _ = _recette_de_la_passe(passe)
    verite = _lire_verite(Path(args.verite))
    etat = Etat(dossier / "etat.sqlite3")
    try:
        recoltes = {nom: etat.enregistrements(nom) for nom in etat.collections()}
    finally:
        etat.fermer()
    notes = noter_recolte(recoltes, verite, _cles_par_collection(recette))
    attendus = sum(n["attendus"] for n in notes.values())
    retrouves = sum(n["retrouves"] for n in notes.values())
    champs_attendus = sum(n["champs_attendus"] for n in notes.values())
    champs_exacts = sum(n["champs_exacts"] for n in notes.values())
    completude = retrouves / attendus
    exactitude = champs_exacts / champs_attendus if champs_attendus else None
    print(f"Notation de {passe['recette']} (passe {passe['numero']}) contre {args.verite}")
    print(f"  enregistrements {retrouves}/{attendus} ({_pourcent(completude)})")
    for nom, n in notes.items():
        print(
            f"    {nom} {n['retrouves']}/{n['attendus']} · champs {n['champs_exacts']}/{n['champs_attendus']}"
            + (f" · {n['en_trop']} en trop" if n["en_trop"] else "")
            + (f" · erreurs {n['erreurs_par_champ']}" if n["erreurs_par_champ"] else "")
        )
    if exactitude is None:
        print("  champs : rien à comparer, ce n'est pas un succès")
    else:
        print(f"  champs {champs_exacts}/{champs_attendus} ({_pourcent(exactitude)})")
    mesures = {"enregistrements": completude, "champs": exactitude or 0.0}
    sous = [nom for nom, valeur in mesures.items() if valeur < args.seuil]
    if sous:
        print(f"Sous le seuil de {args.seuil * 100:.0f} % : {', '.join(sous)}.")
        return ALERTE
    print(f"Seuil de {args.seuil * 100:.0f} % atteint sur les enregistrements et les champs.")
    return OK


def _recette_de_veille(recette: Recette) -> Recette:
    """En veille, les types de pages de départ avec `revisiter: jamais` doivent être relus à chaque cycle."""
    departs = {d.type for d in recette.depart if d.type in recette.pages}
    pages = dict(recette.pages)
    modifie = False
    for nom in departs:
        if pages[nom].revisiter == "jamais":
            pages[nom] = pages[nom].model_copy(update={"revisiter": "toujours"})
            modifie = True
    return recette.model_copy(update={"pages": pages}) if modifie else recette


def _veiller(args: argparse.Namespace, reglages: Reglages) -> int:
    chemins = [Path(c) for c in args.recettes]
    charges: list[tuple[Path, Recette, str]] = []
    for chemin in chemins:
        recette, texte = _lire_recette(chemin)
        charges.append((chemin, _recette_de_veille(recette), texte))

    toutes_locales = all(all(_est_local(h) for h in recette.hotes) for _, recette, _ in charges)
    min_intervalle = 0.0 if toutes_locales else INTERVALLE_MIN_S
    if not math.isfinite(args.intervalle) or args.intervalle < min_intervalle:
        raise RefusParcours(
            f"--intervalle : au moins {min_intervalle:g} s" + (" (site non local)" if not toutes_locales else "")
        )
    if args.cycles is not None and args.cycles < 1:
        raise RefusParcours("--cycles : au moins 1")
    if args.pages_max is not None and args.pages_max < 1:
        raise RefusParcours("--pages-max : au moins 1")

    try:
        filtres = tuple(analyser_filtre(texte) for texte in args.filtre)
    except ValueError as erreur:
        raise RefusParcours(f"--filtre : {erreur}") from erreur

    pic: FenetrePic | None = None
    if args.debut_pic is not None:
        try:
            debut = analyser_date_iso(args.debut_pic)
            pic = FenetrePic(debut=debut, duree_s=args.duree_pic, intervalle_s=args.intervalle_pic)
        except ValueError as erreur:
            raise RefusParcours(f"fenêtre de pic invalide : {erreur}") from erreur

    webhook: str | None = None
    if args.webhook is not None:
        try:
            webhook = verifier_url_webhook(args.webhook)
        except ValueError as erreur:
            raise RefusParcours(f"--webhook : {erreur}") from erreur

    def dossier_de(recette: Recette) -> Path:
        if args.sortie and len(charges) > 1:
            return Path(args.sortie) / recette.nom
        return _dossier(args, recette.nom)

    if len(charges) == 1:
        journal = dossier_de(charges[0][1]) / "veille.jsonl"
    elif args.sortie:
        journal = Path(args.sortie) / "veille.jsonl"
    else:
        journal = outputs() / "recoltes" / "veille" / "veille.jsonl"

    # Vérifie chaque recette (autorisation, verrou, état) avant toute requête réseau.
    for chemin, recette, texte in charges:
        nom_moteur = args.moteur or recette.moteur
        moteur_test = construire_moteur(nom_moteur, recette, reglages)
        options_test = Options(
            pages_max=args.pages_max,
            respecter_robots=args.robots,
            sans_cache=args.sans_cache,
        )
        parcours_test = Parcours(recette, texte, str(chemin.resolve()), moteur_test, dossier_de(recette), options_test)
        parcours_test.verifier_avant_lancer()

    par_chemin = {chemin: (recette, texte) for chemin, recette, texte in charges}

    def executer_passe(chemin: Path) -> ResultatPasse:
        recette, texte = par_chemin[chemin]
        nom_moteur = args.moteur or recette.moteur
        moteur = construire_moteur(nom_moteur, recette, reglages)
        options = Options(
            pages_max=args.pages_max,
            respecter_robots=args.robots,
            sans_cache=args.sans_cache,
            # Chaque cycle est une passe neuve : une passe d'avant `limitee` (plafond atteint) ne bloque pas le suivant.
            nouvelle_passe=True,
        )
        parcours = Parcours(recette, texte, str(chemin.resolve()), moteur, dossier_de(recette), options)
        bilan = parcours.lancer()
        return ResultatPasse(
            recette=recette.nom,
            code=_code(bilan),
            statut=bilan.statut,
            passe=bilan.passe,
            dossier_passe=bilan.dossier_passe,
            arret=bilan.arret,
        )

    def sur_alerte(alerte: Alerte) -> None:
        notifier_terminal(alerte)
        if not args.sans_notif:
            notifier_macos(alerte)
        if webhook is not None:
            notifier_webhook(alerte, webhook)
        if args.ouvrir:
            ouvrir_lien(alerte.enregistrement)

    config = ConfigurationVeille(
        intervalle_s=args.intervalle,
        pic=pic,
        filtres=filtres,
        cycles_max=args.cycles,
        alerter_au_depart=args.alerter_au_depart,
        arreter_au_trouve=args.arreter_au_trouve,
        arreter_sur_alerte_site=not args.continuer_sur_alerte,
        jitter=0.0 if toutes_locales and args.intervalle == 0 else 0.15,
        journal=journal,
    )
    bilan_veille = veiller(chemins, executer_passe, config, sur_alerte=sur_alerte)
    print(
        f"Veille terminée ({bilan_veille.arret}) : {bilan_veille.cycles} cycle(s), "
        f"{bilan_veille.passes} passe(s), {bilan_veille.alertes} alerte(s). Journal : {journal}",
        flush=True,
    )
    return ALERTE if bilan_veille.arret == "alerte_site" else OK


# ═══ Ligne de commande ═════════════════════════════════════════════════════════════════════════

EPILOGUE = """codes de sortie :
  0  tout s'est bien passé (récolte terminée ou limitée, état affiché, page lue, notation réussie)
  1  alerte ou arrêt : récolte arrêtée ou interrompue (l'état est gardé : `wisp recolte reprendre <nom>`),
     page non lue, notation sous le seuil, erreur inattendue
  2  erreur d'usage, refusée avant toute requête (option, recette, autorisation, robots.txt, verrou, récolte inconnue)
"""


def _formatter(prog: str) -> argparse.HelpFormatter:
    return argparse.RawDescriptionHelpFormatter(prog, max_help_position=34, width=110)


def _ajouter_sortie(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--sortie",
        metavar="DOSSIER",
        help="dossier de la récolte (défaut : outputs/recoltes/<nom> à la racine du dépôt)",
    )


def _ajouter_defis(parser: argparse.ArgumentParser, *, humain: bool = True) -> None:
    groupe = parser.add_argument_group("défis (la recette fixe la valeur de départ ; le clic est vrai par défaut)")
    groupe.add_argument(
        "--defis", choices=("oui", "non"), help="oui : le moteur clique la case d'un défi ; non : jamais"
    )
    groupe.add_argument("--sans-defis", action="store_true", help="comme --defis non")
    if humain:
        groupe.add_argument(
            "--humain",
            action="store_true",
            help="avec --defis non et une fenêtre visible : pause, une personne résout le défi, la récolte reprend",
        )
        groupe.add_argument(
            "--attente-humain", type=float, metavar="S", help="durée maximale de la pause, en secondes (300 par défaut)"
        )


def _ajouter_robots(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--robots",
        action="store_true",
        help="respecter robots.txt : pages interdites et `Crawl-delay` strict (chaque requête vers l'hôte, dès la "
        "première). Sans cette option, robots.txt est ignoré, comme Scrapling et Crawl4AI ; le ralentissement "
        "sur 429, 503 et `Retry-After` reste toujours actif. La recette peut le demander : `robots: {respecter: true}`",
    )


def _ajouter_proxy_robots(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--proxy-robots",
        metavar="http://HOTE:PORT",
        help="la sortie réseau de la lecture de robots.txt (jamais le proxy d'une identité) ; sans lui, la lecture "
        "sort directement, par la même adresse IP que la récolte. Remplace `robots.proxy` de la recette",
    )
    parser.add_argument(
        "--user-agent-robots",
        metavar="TEXTE",
        help="l'en-tête User-Agent de la lecture de robots.txt ; sans lui, celui de httpx (`python-httpx/<version>`), "
        "sans rien de propre à Wisp. Remplace `robots.user_agent` de la recette",
    )


def _ajouter_magasin_ca(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--cafile",
        metavar="FICHIER",
        help="le magasin de CA de la vérification TLS du cran HTTP et du lecteur de robots.txt (fichier PEM) ; sans "
        "lui, `WISP_CAFILE`, sinon celui du venv (`certifi`). La vérification n'est jamais coupée : un fichier absent, "
        "illisible ou sans certificat est refusé avant toute requête. L'emporte sur `cafile` de la recette",
    )


def _ajouter_lecture_robots(parser: argparse.ArgumentParser) -> None:
    """Le lecteur de robots.txt à part (profil, essai, brouillon) : sa sortie et son cache."""
    _ajouter_proxy_robots(parser)
    parser.add_argument(
        "--sans-cache",
        action="store_true",
        help="relire robots.txt même s'il est en cache sur disque (`robots.cache_h` heures)",
    )


def _lecteur_de_la_ligne(
    args: argparse.Namespace,
    recette: Recette,
    *,
    session: Callable[[], Any] | None = None,
    compteur: Any | None = None,
) -> LecteurRobots:
    """Le lecteur de robots.txt d'une commande qui n'ouvre pas de passe (profil, essai, brouillon). Refus (code 2) si
    son proxy est celui d'une identité ou de `WISP_PROXY`."""
    proxy = getattr(args, "proxy_robots", None)
    try:
        refuser_proxy_d_identite(proxy or recette.robots.proxy, [os.environ.get("WISP_PROXY")])
        return lecteur_de_recette(
            recette,
            cafile=getattr(args, "cafile", None),
            proxy=proxy,
            user_agent=getattr(args, "user_agent_robots", None),
            sans_cache=getattr(args, "sans_cache", False),
            session=session,
            compteur=compteur,
        )
    except (ProxyInvalide, ValueError) as erreur:
        raise RefusParcours(str(erreur)) from None


def _ajouter_memoire(parser: argparse.ArgumentParser, *, source: bool = True) -> None:
    """La mémoire des sites (`docs/memoire.md`) : active par défaut, elle note chaque tentative sans rien changer."""
    parser.add_argument(
        "--sans-memoire",
        action="store_true",
        help="ne rien lire ni écrire dans la mémoire des sites (outputs/memoire/)",
    )
    if source:
        parser.add_argument(
            "--source",
            choices=SOURCES_MEMOIRE,
            help="provenance des épisodes notés (sinon : synthetique pour un hôte local, reel ailleurs)",
        )
    if source:
        parser.add_argument(
            "--exploration",
            type=float,
            metavar="EPSILON",
            help="collecte avec exploration journalisée (0 à 0,3) ; refusée hors faux site, laboratoire local et "
            "sites de experiences/sites-autorises.yaml",
        )
        parser.add_argument(
            "--sans-modele", action="store_true", help="aucun modèle appris, même actif : règles fixes et de mémoire"
        )
    regles = parser.add_mutually_exclusive_group()
    regles.add_argument(
        "--cerveau",
        dest="cerveau",
        action="store_const",
        const=True,
        help="règles de mémoire actives : cran de départ et ralentissement tirés des faits (l'emporte sur la recette)",
    )
    regles.add_argument(
        "--sans-cerveau",
        dest="cerveau",
        action="store_const",
        const=False,
        help="règles de mémoire coupées, même si la recette dit `cerveau: true`",
    )


def _ajouter_sensible(parser: argparse.ArgumentParser) -> None:
    """Mission sensible (`docs/memoire.md`) : rien n'est écrit dans la mémoire partagée, qui n'est que lue."""
    parser.add_argument(
        "--sensible",
        nargs="?",
        const="",
        metavar="NOM",
        help="mission sensible : mémoire à part (outputs/memoire/sensible/<NOM>.sqlite3, nom tiré au hasard sans NOM), "
        "la mémoire partagée n'est que lue",
    )


def _identifiant_sensible(args: argparse.Namespace) -> str | None:
    """L'identifiant de la mission sensible de la commande : None sans `--sensible`, le nom donné, ou un nom tiré."""
    valeur = getattr(args, "sensible", None)
    if valeur is None:
        return None
    if valeur == "":
        return memoire_des_sites.identifiant_sensible()
    if not NOM_SENSIBLE.fullmatch(valeur):
        raise RefusParcours("--sensible : un nom court en minuscules, chiffres, - et _ (64 caractères au plus)")
    return valeur


def _dire_sensible(identifiant: str | None, ecrit: bool = True) -> None:
    if identifiant is None:
        return
    if ecrit:
        chemin = memoire_des_sites.chemins(identifiant).privee
        print(f"Mission sensible « {identifiant} » : épisodes dans {chemin}, la mémoire partagée n'est que lue.",
              flush=True)  # fmt: skip
    else:
        _err(f"Mission sensible « {identifiant} » : cette commande n'écrit rien dans la mémoire des sites.")


def _ajouter_hote(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--hote",
        action="append",
        default=[],
        metavar="NOM",
        help="un hôte de plus pour cette commande (`exemple.fr` ou `*.exemple.fr` : tous ses sous-domaines) ; "
        "répétable ; le fichier de la recette n'est pas modifié",
    )


def _ajouter_rythme(parser: argparse.ArgumentParser) -> None:
    groupe = parser.add_argument_group("rythme et renouvellement des identités (avec --identites seulement)")
    groupe.add_argument("--pages-visite", type=int, metavar="N", help="pages par visite (défaut : l'ordonnanceur)")
    groupe.add_argument("--ecart", type=float, metavar="MIN", help="écart entre deux visites, en minutes")
    groupe.add_argument("--plage", metavar="A-B", help="plage horaire des visites, ex. 8-23 ; 0-24 : à toute heure")
    groupe.add_argument(
        "--renouveler",
        type=int,
        metavar="N",
        help="remplacer une identité bannie ou retirée par une neuve, N fois au plus par récolte (0 : jamais ; "
        "clé `renouvellement` de la recette)",
    )
    groupe.add_argument(
        "--seuil-usure",
        type=float,
        metavar="S",
        help="score d'usure à partir duquel une identité est retirée avant d'être bannie (100 par défaut)",
    )


def construire_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="wisp",
        formatter_class=_formatter,
        description="Wisp : moteur d'acquisition de données furtif et adaptatif.\n\n"
        'Une seule commande, de la demande à la recette et à la récolte :  wisp "<demande>" <adresse>\n'
        '  wisp "prix, ville, surface et lien de chaque annonce" https://exemple.fr/annonces\n'
        "  Options : --essai (s'arrêter à la recette et aux 5 premières lignes), --oui, --autorisation TEXTE, "
        '--navigateur,\n  --nom, --pages-max, --sortie. Toutes les options : wisp "<demande>" <adresse> --help.',
        epilog=EPILOGUE,
    )
    parser.add_argument("--version", action="version", version=f"wisp {__version__}")
    groupes = parser.add_subparsers(dest="groupe", metavar="<groupe>", required=True)
    profil = groupes.add_parser(
        "profiler",
        formatter_class=_formatter,
        help="le profil d'un site avant de le récolter",
        description="Lit UNE adresse en lecture seule (au plus 3 requêtes : robots.txt, la page, un sitemap annoncé) "
        "et dit à quoi on a affaire : robots.txt, fournisseur, verdict du détecteur, JSON embarqué, signes de JS, "
        "puis une recommandation : api, http, json, navigateur ou arret. Jamais de contournement : aucun clic "
        "(sauf l'unique --cliquer demandé), aucun nouvel essai après un refus ; si robots.txt interdit l'adresse, la "
        "page n'est pas demandée. Rend toujours 0 quand le profil est établi (la recommandation est dans la sortie).",
        epilog=EPILOGUE,
    )
    profil.add_argument("adresse", metavar="URL", help="l'adresse à profiler")
    profil.add_argument("--json", action="store_true", help="écrire le profil en JSON")
    _ajouter_robots(profil)
    _ajouter_magasin_ca(profil)
    profil.add_argument(
        "--navigateur",
        action="store_true",
        help="lire aussi la page rendue par le navigateur (une requête de plus), la comparer à la lecture HTTP et "
        "relever les réponses JSON que la page reçoit (appels fetch et XHR du même hôte)",
    )
    profil.add_argument(
        "--cliquer",
        metavar="SÉLECTEUR",
        help="avec --navigateur : UN clic sur cet élément de la page elle-même (lien, bouton ; jamais un défi ni un "
        "cadre d'un autre site), puis le relevé des réponses JSON qui suivent",
    )
    profil.add_argument(
        "--champs",
        metavar="CHAMP,CHAMP",
        help="avec --navigateur : les champs que la récolte attend (prix,surface,ville…) ; quand la page appelle "
        "plusieurs API, la recommandation va à celle qui en porte le plus (puis à la plus riche, pas à la plus grosse)",
    )
    profil.add_argument(
        "--plan",
        action="store_true",
        help="ajouter le plan de méthodes d'acquisition (M1 à M9, du moins cher au plus cher, avec la raison de chaque "
        "rang) ; aucune requête de plus. `--champs prix:nombre,ville,lien:lien` donne les types (`?` : facultatif)",
    )
    profil.add_argument(
        "--essayer",
        action="store_true",
        help="essayer chaque méthode du plan sur un échantillon (quelques pages, bornées) et garder la première dont "
        "la complétude atteint le seuil ; demande --champs ; lit des pages de plus, sous robots.txt ; journal dans "
        "outputs/plan/<hôte>/essai.json. Le POST n'est rejoué que tel que le navigateur l'a relevé",
    )
    _ajouter_lecture_robots(profil)
    _ajouter_sensible(profil)
    recette = groupes.add_parser(
        "recette",
        formatter_class=_formatter,
        help="faire écrire un brouillon de recette par un modèle local",
        description="Écrit un BROUILLON de recette avec un modèle local : un appel par site, aucun par page.",
        epilog=EPILOGUE,
    )
    proposition = recette.add_subparsers(dest="action", metavar="<action>", required=True).add_parser(
        "proposer",
        formatter_class=_formatter,
        help="proposer une recette pour un site à partir d'une page de liste (et d'une fiche)",
        description="Lit UNE page de liste (et UNE fiche avec --fiche) du site, demande au modèle local seulement des "
        "sélecteurs (un appel, jamais d'autre serveur que la machine), construit la recette (l'hôte est celui de "
        "l'adresse, jamais celui du modèle ; rythme courtois ; `autorisation` à remplir par un humain), la contrôle "
        "contre les pages lues et l'écrit en brouillon. Montre ce que `recolte essayer` en tire. Rien n'est récolté.",
        epilog=EPILOGUE,
    )
    proposition.add_argument("adresse", metavar="URL", help="une page de liste du site")
    proposition.add_argument("--fiche", metavar="URL", help="une page fiche du même site (les données s'y lisent)")
    proposition.add_argument(
        "--sortie",
        metavar="FICHIER.yaml",
        help="où écrire le brouillon (défaut : outputs/recettes-proposees/<nom>.yaml)",
    )
    proposition.add_argument("--ecraser", action="store_true", help="remplacer le fichier de sortie s'il existe")
    _ajouter_hote(proposition)
    proposition.add_argument(
        "--modele", default=MODELE_DEFAUT, metavar="NOM", help=f"identifiant du modèle ({MODELE_DEFAUT})"
    )
    proposition.add_argument(
        "--point",
        default=POINT_DEFAUT,
        metavar="URL",
        help=f"serveur compatible OpenAI, sur la machine ({POINT_DEFAUT})",
    )
    proposition.add_argument(
        "--moteur", choices=MOTEURS, default="http", help="moteur qui lit les pages (http par défaut)"
    )
    _ajouter_robots(proposition)
    _ajouter_magasin_ca(proposition)
    _ajouter_lecture_robots(proposition)
    _ajouter_sensible(proposition)
    recolte = groupes.add_parser(
        "recolte",
        formatter_class=_formatter,
        help="récolter un site à partir d'une recette",
        description="Récolter un site à partir d'une recette YAML (format : docs/recettes.md).",
        epilog=EPILOGUE,
    )
    actions = recolte.add_subparsers(dest="action", metavar="<action>", required=True)

    lancer = actions.add_parser(
        "lancer",
        formatter_class=_formatter,
        help="lancer une récolte",
        description="Lance une passe neuve. Les refus (recette, autorisation, robots.txt, verrou) viennent avant "
        "toute requête (code 2).",
        epilog=EPILOGUE,
    )
    lancer.add_argument("recette", metavar="RECETTE.yaml", help="la recette du site")
    lancer.add_argument(
        "--moteur", choices=MOTEURS, help="http (rapide), navigateur (Chrome) ou auto (monte d'un cran sur blocage)"
    )
    lancer.add_argument(
        "--identite", metavar="NOM", help="une identité persistante : le même profil Chrome d'une passe à l'autre"
    )
    lancer.add_argument(
        "--identites", metavar="a,b,c", help="plusieurs identités se partagent la récolte (moteur navigateur)"
    )
    lancer.add_argument(
        "--lecture-humaine",
        action="store_true",
        help="séjour humain dans chaque page (durée dispersée, souris courbe, défilements) ; plus lent, off par défaut",
    )
    _ajouter_defis(lancer)
    _ajouter_hote(lancer)
    _ajouter_rythme(lancer)
    lancer.add_argument("--pages-max", type=int, metavar="N", help="s'arrêter après N pages lues (échecs compris)")
    lancer.add_argument(
        "--tranche", action="append", default=[], metavar="NOM=VALEUR", help="valeur d'une variable de la recette"
    )
    lancer.add_argument("--sans", default="", metavar="TYPE,TYPE", help="types de page à ne pas suivre")
    lancer.add_argument(
        "--tout-refaire", action="store_true", help="repartir de zéro : efface les enregistrements connus"
    )
    _ajouter_robots(lancer)
    _ajouter_magasin_ca(lancer)
    lancer.add_argument(
        "--godmode",
        action="store_true",
        help="DANGER, off par défaut : lève les garde-fous configurables (robots.txt même demandé par la "
        "recette, ligne `autorisation` exigée, périmètre, rythme, plafonds de débit et de volume, abandons mous de la "
        "sentinelle). Garde les lignes dures : aucun solveur de CAPTCHA ni forge de jeton, arrêt sur un vrai "
        "défi, un refus ou un bannissement. Ne donne aucun droit : cible à vous ou autorisée. Gardé dans la passe",
    )
    lancer.add_argument(
        "--sans-cache",
        action="store_true",
        help="ne pas demander « inchangée ? » au serveur (ETag, Last-Modified) : toute page relue est retéléchargée ; "
        "robots.txt est relu aussi (sinon il reste en cache sur disque, `robots.cache_h` heures)",
    )
    _ajouter_proxy_robots(lancer)
    _ajouter_memoire(lancer)
    lancer.add_argument(
        "--strict",
        action="store_true",
        help="rendre le code de sortie non nul (1) quand une page attendue n'a rien rendu (échec de lecture, "
        "`echecs.jsonl`), même si la passe est terminée ; off par défaut",
    )
    from .generations import GENERATIONS

    lancer.add_argument(
        "--generation",
        choices=sorted(GENERATIONS),
        help="une génération de Wisp d'un seul réglage (remplace --moteur, --sans-memoire, --cerveau, --sans-modele "
        "et --exploration ; table dans docs/decision.md)",
    )
    _ajouter_sensible(lancer)
    _ajouter_sortie(lancer)

    reprendre = actions.add_parser(
        "reprendre",
        formatter_class=_formatter,
        help="continuer la dernière passe (coupée, arrêtée ou limitée)",
        description="Continue la dernière passe avec ses options de départ (moteur, identité, défis).",
        epilog=EPILOGUE,
    )
    reprendre.add_argument("nom", help="le nom de la récolte (le `nom` de la recette)")
    reprendre.add_argument(
        "--maintenant", action="store_true", help="sans attendre la fin du délai qui suit une alerte"
    )
    reprendre.add_argument(
        "--recette-modifiee", action="store_true", help="accepter une recette changée depuis le début de la passe"
    )
    reprendre.add_argument("--pages-max", type=int, metavar="N", help="lire N pages de plus, puis s'arrêter")
    reprendre.add_argument(
        "--identites", metavar="a,b,c", help="récolte partagée : d'autres identités (les bannies sont écartées)"
    )
    _ajouter_hote(reprendre)
    _ajouter_rythme(reprendre)
    _ajouter_memoire(reprendre, source=False)
    _ajouter_sensible(reprendre)
    _ajouter_sortie(reprendre)

    etat = actions.add_parser(
        "etat",
        formatter_class=_formatter,
        help="décrire une récolte",
        description="Décrit la dernière passe d'une récolte : pages, enregistrements, alertes, arrêt, escalade.",
        epilog=EPILOGUE,
    )
    etat.add_argument("nom", help="le nom de la récolte")
    etat.add_argument("--json", action="store_true", help="écrire l'état en JSON")
    etat.add_argument("--pages", action="store_true", help="ajouter le journal des pages")
    _ajouter_sortie(etat)

    essai = actions.add_parser(
        "essayer",
        formatter_class=_formatter,
        help="lire une page pour voir ce que la recette y trouve",
        description="Lit UNE page et montre ses enregistrements et ses liens. N'écrit rien.",
        epilog=EPILOGUE,
    )
    essai.add_argument("recette", metavar="RECETTE.yaml")
    essai.add_argument("adresse", help="l'adresse de la page")
    essai.add_argument("--moteur", choices=MOTEURS)
    essai.add_argument(
        "--type", metavar="TYPE", help="imposer le type de page (sinon : celui dont le motif correspond)"
    )
    essai.add_argument("--tranche", action="append", default=[], metavar="NOM=VALEUR")
    _ajouter_robots(essai)
    _ajouter_magasin_ca(essai)
    _ajouter_lecture_robots(essai)
    _ajouter_hote(essai)
    _ajouter_defis(essai, humain=False)
    _ajouter_sensible(essai)

    noter = actions.add_parser(
        "noter",
        formatter_class=_formatter,
        help="comparer une récolte à une vérité connue",
        description="Compare les enregistrements d'une récolte à un fichier de vérité (JSON Lines, une ligne par "
        'enregistrement attendu : {"collection": "annonces", "reference": "A-001", "prix": 245000}). Les '
        "enregistrements se retrouvent par la clé de la recette ; les champs écrits dans la vérité sont comparés tels "
        "quels.",
        epilog=EPILOGUE,
    )
    noter.add_argument("nom", help="le nom de la récolte")
    noter.add_argument("--verite", required=True, metavar="FICHIER.jsonl", help="le fichier de vérité")
    noter.add_argument("--seuil", type=float, default=1.0, metavar="X", help="taux à atteindre, de 0 à 1 (défaut : 1)")
    _ajouter_sortie(noter)

    veille = actions.add_parser(
        "veiller",
        formatter_class=_formatter,
        help="surveiller une ou plusieurs recettes et alerter sur nouveauté",
        description="Relance périodiquement une ou plusieurs recettes, filtre les nouveautés et alerte "
        "(terminal, notification macOS, webhook, ouverture du lien).",
        epilog=EPILOGUE,
    )
    veille.add_argument("recettes", nargs="+", metavar="RECETTE.yaml", help="une ou plusieurs recettes à surveiller")
    veille.add_argument(
        "--intervalle",
        type=float,
        default=INTERVALLE_DEFAUT_S,
        metavar="S",
        help=f"secondes entre deux cycles (défaut : {INTERVALLE_DEFAUT_S:g}, min {INTERVALLE_MIN_S:g} hors local)",
    )
    veille.add_argument("--debut-pic", metavar="AAAA-MM-JJTHH:MM", help="date/heure ISO de début de fenêtre de pic")
    veille.add_argument(
        "--duree-pic",
        type=float,
        default=900.0,
        metavar="S",
        help="durée de la fenêtre de pic en secondes (défaut : 900)",
    )
    veille.add_argument(
        "--intervalle-pic",
        type=float,
        default=15.0,
        metavar="S",
        help="intervalle en secondes pendant la fenêtre de pic (défaut : 15)",
    )
    veille.add_argument(
        "--filtre",
        action="append",
        default=[],
        metavar="CHAMP<OP>VALEUR",
        help="filtre sur les nouveautés (=, !=, ~=, <=, >=, <, >) ; répétable (ET logique)",
    )
    veille.add_argument("--cycles", type=int, default=None, metavar="N", help="s'arrêter après N cycles")
    veille.add_argument(
        "--alerter-au-depart", action="store_true", help="alerter aussi dès le premier cycle de référence"
    )
    veille.add_argument("--arreter-au-trouve", action="store_true", help="s'arrêter dès qu'une alerte est émise")
    veille.add_argument(
        "--continuer-sur-alerte",
        action="store_true",
        help="continuer avec délai de repli si une passe s'arrête en alerte ou erreur",
    )
    veille.add_argument("--sans-notif", action="store_true", help="désactiver les notifications locales macOS")
    veille.add_argument("--webhook", metavar="URL", help="envoyer chaque alerte vers un webhook HTTP(S) ou Discord")
    veille.add_argument("--ouvrir", action="store_true", help="ouvrir le lien de chaque alerte dans le navigateur")
    veille.add_argument("--moteur", choices=MOTEURS, help="forcer le moteur (http, navigateur, auto)")
    veille.add_argument("--pages-max", type=int, metavar="N", help="limiter chaque passe à N pages")
    _ajouter_robots(veille)
    _ajouter_magasin_ca(veille)
    veille.add_argument(
        "--sans-cache",
        action="store_true",
        help="ne pas envoyer d'en-têtes conditionnels (ETag, Last-Modified) pendant la veille",
    )
    _ajouter_sortie(veille)

    _ajouter_groupe_memoire(groupes)
    _ajouter_groupe_modele(groupes)
    _ajouter_groupe_mission(groupes)
    return parser


def _action_de_mission(args: argparse.Namespace) -> int:
    """Le groupe `wisp mission` : 0 succès, 2 mission invalide ou introuvable. Aucune requête ici."""
    try:
        if args.action == "creer":
            mission = missions.creer(
                args.objectif,
                args.adresse,
                autorisation=args.autorisation,
                nom=args.nom,
                intervalle_s=args.intervalle,
                pages_max=args.pages_max,
                robots=not args.sans_robots,
                sources=args.sources,
                repli=args.repli,
            )
            print(missions.resume(mission), end="")
            return 0
        if args.action == "lister":
            liste = missions.lister()
            if args.json:
                print(_json([mission.en_dict() for mission in liste]))
            else:
                for mission in liste:
                    print(f"{mission.nom:24} {mission.etat:10} {mission.adresse}  {mission.objectif}")
            return 0
        mission = missions.charger(args.nom)
        if args.action == "voir":
            print(_json(mission.en_dict()) if args.json else missions.resume(mission), end="")
            return 0
        return missions.lancer(mission, a_blanc=args.a_blanc)
    except missions.MissionInvalide as erreur:
        print(f"mission : {erreur}", file=sys.stderr)
        return 2


def _ajouter_filtres_memoire(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--source", action="append", choices=SOURCES_MEMOIRE, help="source des épisodes (répétable)")
    parser.add_argument("--hote", action="append", metavar="HÔTE", help="un hôte (répétable)")
    parser.add_argument("--depuis", metavar="AAAA-MM-JJ", help="épisodes à partir de cette date (heure locale)")
    parser.add_argument("--jusqu-a", dest="jusqu_a", metavar="AAAA-MM-JJ", help="épisodes jusqu'à cette date")
    parser.add_argument("--mission", action="append", metavar="NOM", help="une mission (répétable)")


def _ajouter_groupe_mission(groupes: Any) -> None:
    mission = groupes.add_parser(
        "mission",
        formatter_class=_formatter,
        help="créer, lister et lancer une mission (objectif durable, cible autorisée)",
        description="Une mission garde l'objectif (données, cible, rythme) hors du dépôt et le rend lisible. Elle ne "
        "donne aucun droit : l'autorisation est obligatoire, et le lancement passe par la même garde que "
        '`wisp "<demande>"`. Dossier : $WISP_MISSIONS, sinon $XDG_STATE_HOME/wisp/missions, sinon '
        "~/.local/state/wisp/missions. Aucune requête à la création. Codes : 0 succès, 2 mission invalide.",
        epilog=EPILOGUE,
    )
    actions = mission.add_subparsers(dest="action", metavar="<action>", required=True)
    creer = actions.add_parser("creer", formatter_class=_formatter, help="écrire une mission")
    creer.add_argument("objectif", metavar='"<demande>"', help="ce qu'on veut lire (champs, entité)")
    creer.add_argument("adresse", metavar="URL", help="la cible, autorisée")
    creer.add_argument("--nom", help="nom de la mission (défaut : l'hôte)")
    creer.add_argument("--autorisation", required=True, metavar="TEXTE", help="de quel droit cette cible est lue")
    creer.add_argument("--intervalle", type=float, default=3600.0, metavar="S", help="secondes entre deux passes")
    creer.add_argument("--pages-max", type=int, metavar="N", help="pages au plus par passe")
    creer.add_argument("--sans-robots", action="store_true", help="ne pas respecter robots.txt")
    creer.add_argument("--sources", type=Path, metavar="FICHIER", help="plan multi-source (YAML)")
    creer.add_argument("--repli", metavar="TEXTE", help="route de repli si la cible bloque")
    lister = actions.add_parser("lister", formatter_class=_formatter, help="les missions écrites")
    lister.add_argument("--json", action="store_true", help="écrire en JSON")
    voir = actions.add_parser("voir", formatter_class=_formatter, help="une mission en détail")
    voir.add_argument("nom", metavar="NOM")
    voir.add_argument("--json", action="store_true", help="écrire en JSON")
    lancer = actions.add_parser("lancer", formatter_class=_formatter, help="lancer une passe de la mission")
    lancer.add_argument("nom", metavar="NOM")
    lancer.add_argument("--a-blanc", action="store_true", help="afficher la commande, ne rien lancer")


def _ajouter_groupe_memoire(groupes: Any) -> None:
    memoire = groupes.add_parser(
        "memoire",
        formatter_class=_formatter,
        help="lire, contrôler, figer, oublier et exporter la mémoire des sites",
        description="La mémoire des sites (docs/memoire.md) : un épisode par tentative. Aucune requête réseau. Codes "
        "de sortie : 0 succès, 2 entrée invalide.",
        epilog=EPILOGUE,
    )
    actions = memoire.add_subparsers(dest="action", metavar="<action>", required=True)
    voir = actions.add_parser(
        "voir", formatter_class=_formatter, help="les faits, effectifs et la dernière dérive d'un hôte"
    )
    voir.add_argument("hote", metavar="HÔTE")
    voir.add_argument("--json", action="store_true", help="écrire en JSON")
    qualite = actions.add_parser(
        "qualite", formatter_class=_formatter, help="le rapport de qualité (défauts, incomplets, dérive)"
    )
    qualite.add_argument("--json", action="store_true", help="écrire en JSON")
    _ajouter_filtres_memoire(qualite)
    geler = actions.add_parser(
        "geler",
        formatter_class=_formatter,
        help="figer des épisodes dans un instantané (jamais réécrit à la main)",
        description="Fige les épisodes choisis dans outputs/memoire/instantanes/<nom>/ (épisodes triés, manifeste, "
        "empreinte SHA-256). Refuse un nom existant et tout épisode d'une mission sensible. Les trajectoires "
        "incomplètes sont exclues, sauf --avec-incompletes.",
    )
    geler.add_argument("nom", metavar="NOM")
    geler.add_argument("--avec-incompletes", action="store_true", help="garder les trajectoires incomplètes")
    _ajouter_filtres_memoire(geler)
    oublier = actions.add_parser(
        "oublier",
        formatter_class=_formatter,
        help="retirer un hôte ou une mission de la base et de chaque instantané",
    )
    portee = oublier.add_mutually_exclusive_group(required=True)
    portee.add_argument("--hote", metavar="HÔTE")
    portee.add_argument("--mission", metavar="NOM")
    oublier.add_argument("--json", action="store_true", help="écrire le bilan en JSON")
    methodes = actions.add_parser(
        "methodes",
        formatter_class=_formatter,
        help='lister les méthodes gagnantes gardées par les commandes `wisp "<demande>" <adresse>`',
        description="Les méthodes gardées après une commande réussie (docs/memoire.md, « La mémoire des méthodes ») : "
        "par site, forme d'adresse et champs demandés. Aucune requête réseau ; ni la recette ni les signatures ne "
        "sont affichées. Dossier : $WISP_METHODES, sinon ~/.local/state/wisp/methodes.",
    )
    methodes.add_argument("hote", metavar="HÔTE", nargs="?", help="ne montrer que ce site")
    methodes.add_argument("--json", action="store_true", help="écrire en JSON")
    oublier_methodes = actions.add_parser(
        "oublier-methodes",
        formatter_class=_formatter,
        help="oublier les méthodes gardées d'un site",
        description="Retire les méthodes gardées d'un site (toutes ses formes d'adresse), ou d'une seule avec --cle. "
        "La commande suivante refait le plan complet. N'efface rien d'autre (ni la mémoire des sites, ni les "
        "recettes).",
    )
    oublier_methodes.add_argument("hote", metavar="HÔTE")
    oublier_methodes.add_argument("--cle", metavar="EMPREINTE", help="une seule méthode (la clé de `methodes`)")
    oublier_methodes.add_argument("--json", action="store_true", help="écrire le bilan en JSON")
    exporter = actions.add_parser(
        "exporter",
        formatter_class=_formatter,
        help="exporter des épisodes ou des trajectoires en JSON Lines",
        description="Exporte en JSON Lines la mémoire partagée (sans aucune passe sensible) ou un instantané. "
        "`sequences` : une trajectoire par identité, hôte et passe, épisodes ordonnés par `sequence`, avec debut, "
        "fin, incomplete, version_schema, version_observation. --sensible <identifiant> : la mémoire privée de "
        "cette mission seulement.",
    )
    exporter.add_argument("--instantane", metavar="NOM", help="exporter cet instantané")
    exporter.add_argument("--format", choices=commandes_memoire.FORMATS, default="episodes")
    exporter.add_argument("--sortie", metavar="FICHIER.jsonl", help="écrire dans ce fichier (défaut : la sortie)")
    exporter.add_argument("--sensible", metavar="IDENTIFIANT", help="la mémoire privée de cette mission sensible")
    importer = actions.add_parser(
        "importer",
        formatter_class=_formatter,
        help="importer des épisodes d'un laboratoire (JSON Lines) dans la partition banc",
        description="Importe un fichier JSON Lines au format de `wisp memoire exporter`. Refuse le réel, les missions "
        "sensibles et les épisodes invalides ; ignore les doublons ; n'ouvre aucune connexion.",
    )
    importer.add_argument("fichier", metavar="FICHIER.jsonl")
    importer.add_argument("--source", choices=("labo", "synthetique", "rejeu"), default="labo")
    juger = actions.add_parser(
        "juger",
        formatter_class=_formatter,
        help="juger les témoins de fréquence (entraînement sur un instantané, évaluation sur un autre)",
        description="Entraîne les témoins de fréquence (globale, par hôte) sur le premier instantané et les juge sur "
        "le second (docs/ia/objectifs-et-metriques.md). Refuse deux instantanés qui partagent un hôte ou une période.",
    )
    juger.add_argument("entrainement", metavar="INSTANTANÉ_ENTRAÎNEMENT")
    juger.add_argument("evaluation", metavar="INSTANTANÉ_ÉVALUATION")
    juger.add_argument("--json", action="store_true", help="écrire en JSON")


def _ajouter_groupe_modele(groupes: Any) -> None:
    modele = groupes.add_parser(
        "modele",
        formatter_class=_formatter,
        help="entraîner, lister et rétablir les modèles de décision",
        description="Les modèles de décision (docs/decision.md). Aucune requête réseau. Un modèle entraîné est un "
        "candidat : il n'est jamais actif sans évaluation et activation explicite. Codes de sortie : 0 succès, "
        "2 entrée invalide.",
        epilog=EPILOGUE,
    )
    actions = modele.add_subparsers(dest="action", metavar="<action>", required=True)
    entrainer = actions.add_parser(
        "entrainer", formatter_class=_formatter, help="entraîner un candidat sur un instantané gelé"
    )
    entrainer.add_argument("--instantane", required=True, metavar="NOM", help="l'instantané d'entraînement")
    entrainer.add_argument("--nom", default="decision-bandit", metavar="NOM")
    entrainer.add_argument("--graine", type=int, default=1)
    entrainer.add_argument(
        "--jour-de-coupure", type=int, default=None, metavar="J", help="n'entraîner que sur les jours avant J (banc)"
    )
    evaluer = actions.add_parser(
        "evaluer",
        formatter_class=_formatter,
        help="évaluer un candidat sur un instantané d'évaluation (hôtes et période absents de l'entraînement)",
        description="Recalcule C1, C3, C4, C5, C6, C7 et C9 (docs/ia/objectifs-et-metriques-v2.md), écrit "
        "rapport.json à côté du manifeste et affiche le verdict. Code 0 même si le verdict est « echoue ».",
    )
    evaluer.add_argument("nom")
    evaluer.add_argument("version")
    evaluer.add_argument("--instantane-eval", required=True, metavar="NOM")
    evaluer.add_argument("--graines", default="1-5", metavar="A-B", help="graines du rejeu (défaut : 1-5)")
    evaluer.add_argument("--pages", type=int, default=40, help="pages par passe du rejeu (défaut : 40)")
    evaluer.add_argument("--monde", type=int, default=1, help="graine du monde simulé des hôtes du banc (défaut : 1)")
    evaluer.add_argument("--json", action="store_true", help="écrire en JSON")
    activer = actions.add_parser(
        "activer",
        formatter_class=_formatter,
        help="rendre une version active (refusé sans rapport « passe » pour ces poids)",
    )
    activer.add_argument("nom")
    activer.add_argument("version")
    lister = actions.add_parser("lister", formatter_class=_formatter, help="les versions, leur statut et leur verdict")
    lister.add_argument("nom", nargs="?", default="decision-bandit")
    lister.add_argument("--json", action="store_true", help="écrire en JSON")
    revenir = actions.add_parser("revenir", formatter_class=_formatter, help="rétablir la version active précédente")
    revenir.add_argument("nom", nargs="?", default="decision-bandit")


GROUPES = ("profiler", "recette", "recolte", "memoire", "modele", "mission")  # un test garde cette liste d'accord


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


def main(argv: Sequence[str] | None = None) -> int:
    ligne = list(sys.argv[1:] if argv is None else argv)
    if ligne and not ligne[0].startswith("-") and ligne[0] not in GROUPES:
        args = construire_parser_demande().parse_args(ligne)
        return _executer_protege(lambda: _demande(args, charger()))
    args = construire_parser().parse_args(ligne)
    return executer(args, charger())


if __name__ == "__main__":
    sys.exit(main())
