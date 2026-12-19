"""`wisp recolte veiller <recette…>` : relancer des recettes et alerter sur nouveauté (`wisp.veille`).

`_veiller` vérifie chaque recette avant toute requête (autorisation, verrou, état), lance une passe par cycle, filtre
les nouveautés (`--filtre`), tient la fenêtre de pic et alerte (terminal, macOS, webhook, ouverture) ; une passe en
alerte suit `--continuer-sur-alerte`. `_recette_de_veille` force `revisiter: toujours` sur les pages de départ.
`--heures-calmes HH:MM-HH:MM` : la plage où aucune passe n'est lancée — la veille attend la fin de la plage
(`veille.est_en_heures_calmes`, `fin_des_heures_calmes`), réveillée par SIGTERM ; une ligne `calme` au journal.
La santé (`sante.json`, à côté du journal) est écrite par `veiller()` à chaque passe ; un fichier existant et
illisible est refusé avant toute page (`RefusParcours` code 2) ; relue par `wisp recolte etat <nom> --sante`.
"""

from __future__ import annotations

import argparse
import math
from pathlib import Path
from typing import Any

from ...parcours import (
    Options,
    Parcours,
    RefusParcours,
)
from ...recettes import Recette, _est_local
from ...reglages import Reglages, outputs
from ...veille import (
    FICHIER_SANTE,
    INTERVALLE_DEFAUT_S,
    INTERVALLE_MIN_S,
    Alerte,
    ConfigurationVeille,
    FenetrePic,
    HeuresCalmes,
    ResultatPasse,
    SanteIllisible,
    analyser_date_iso,
    analyser_filtre,
    analyser_heures_calmes,
    notifier_macos,
    notifier_terminal,
    notifier_webhook,
    ouvrir_lien,
    veiller,
    verifier_url_webhook,
)
from .. import moteurs
from ..commun import (
    ALERTE,
    MOTEURS,
    OK,
    _code,
    _dossier,
    _lire_recette,
)
from ..options import (
    EPILOGUE,
    _ajouter_magasin_ca,
    _ajouter_robots,
    _ajouter_sortie,
    _formatter,
)

# Plafond 3 (protocole v6) : Chrome chaud, une seule fenêtre réutilisée entre les passes d'une même commande
# (`wisp recolte veiller --cycles N`) ; la fenêtre se ferme à la fin de la commande. Mesuré le 15/12/2026
# (`scripts/mesure_regime_rapide_plafonds.py`, rapport `docs/essais/regime-rapide-plafonds-2026-12-15.md`) :
# +0,023 page/s (IC 95 % [+0,015 ; +0,031]), défis/403/exactitude inchangés → gardé.
CHROME_CHAUD = True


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

    heures_calmes: HeuresCalmes | None = None
    if args.heures_calmes is not None:
        try:
            heures_calmes = analyser_heures_calmes(args.heures_calmes)
        except ValueError as erreur:
            raise RefusParcours(f"--heures-calmes : {erreur}") from erreur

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
    sante = journal.parent / FICHIER_SANTE  # relue par `veiller()` : un fichier illisible est refusé avant toute page

    # Vérifie chaque recette (autorisation, verrou, état) avant toute requête réseau.
    for chemin, recette, texte in charges:
        nom_moteur = args.moteur or recette.moteur
        moteur_test = moteurs.construire_moteur(nom_moteur, recette, reglages)
        options_test = Options(
            pages_max=args.pages_max,
            respecter_robots=args.robots,
            sans_cache=args.sans_cache,
        )
        parcours_test = Parcours(recette, texte, str(chemin.resolve()), moteur_test, dossier_de(recette), options_test)
        parcours_test.verifier_avant_lancer()

    par_chemin = {chemin: (recette, texte) for chemin, recette, texte in charges}
    # Chrome chaud : un moteur par (recette, nom de moteur), réutilisé d'un cycle à l'autre ; la fenêtre se
    # ferme à la fin de la commande. Aucun partage pour `http` (aucune fenêtre à garder).
    partages: dict[tuple[Path, str], Any] = {}

    def moteur_partage(chemin: Path, nom_moteur: str, recette: Recette) -> Any:
        if not CHROME_CHAUD or nom_moteur == "http":
            return None
        cle = (chemin, nom_moteur)
        if cle not in partages:
            partages[cle] = moteurs.construire_moteur(nom_moteur, recette, reglages)
        return partages[cle]

    def executer_passe(chemin: Path) -> ResultatPasse:
        recette, texte = par_chemin[chemin]
        nom_moteur = args.moteur or recette.moteur
        partage = moteur_partage(chemin, nom_moteur, recette)
        moteur = partage if partage is not None else moteurs.construire_moteur(nom_moteur, recette, reglages)
        options = Options(
            pages_max=args.pages_max,
            respecter_robots=args.robots,
            sans_cache=args.sans_cache,
            # Chaque cycle est une passe neuve : une passe d'avant `limitee` (plafond atteint) ne bloque pas le suivant.
            nouvelle_passe=True,
        )
        parcours = Parcours(recette, texte, str(chemin.resolve()), moteur, dossier_de(recette), options)
        bilan = parcours.lancer(fermer_moteur=partage is None)
        return ResultatPasse(
            recette=recette.nom,
            code=_code(bilan),
            statut=bilan.statut,
            passe=bilan.passe,
            dossier_passe=bilan.dossier_passe,
            arret=bilan.arret,
        )

    def fermer_les_partages() -> None:
        for moteur in partages.values():
            moteur.fermer()
        partages.clear()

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
        heures_calmes=heures_calmes,
        sante=sante,
    )
    try:
        bilan_veille = veiller(chemins, executer_passe, config, sur_alerte=sur_alerte)
    except SanteIllisible as erreur:  # santé illisible : refus avant toute page (aucune requête)
        raise RefusParcours(f"santé illisible : {erreur}") from erreur
    finally:
        fermer_les_partages()
    print(
        f"Veille terminée ({bilan_veille.arret}) : {bilan_veille.cycles} cycle(s), "
        f"{bilan_veille.passes} passe(s), {bilan_veille.alertes} alerte(s)"
        + (f", {bilan_veille.calmes} attente(s) en heures calmes" if bilan_veille.calmes else "")
        + f". Journal : {journal}",
        flush=True,
    )
    return ALERTE if bilan_veille.arret == "alerte_site" else OK


def _ajouter_veiller(actions: Any) -> None:  # `add_subparsers()` : un sous-parser par action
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
        "--heures-calmes",
        metavar="HH:MM-HH:MM",
        help="plage calme, à l'heure murale (début inclus, fin exclue ; une fin plus petite traverse minuit) : "
        "aucune passe n'y est lancée, la veille attend la fin de la plage (SIGTERM la réveille)",
    )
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
