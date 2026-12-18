"""Le groupe `wisp profiler` : le profil d'un site avant de le récolter (`docs/plan.md`).

`_profiler` lit UNE adresse en lecture seule (au plus 3 requêtes : robots.txt, la page, un sitemap annoncé), affiche
le profil, puis le plan de méthodes (`--plan`) et l'essai de chaque méthode sur un échantillon (`--essayer`) ;
`_ecrire_journal_essai` écrit `outputs/plan/<hôte>/essai.json`. `_ajouter_groupe_profiler` décrit la commande
(`--json`, `--navigateur`, `--cliquer`, `--champs`, `--plan`, `--essayer`).
"""

from __future__ import annotations

import argparse
import json
import re
from dataclasses import asdict
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from ..navigateur import MoteurNavigateur
from ..parcours import nettoyer
from ..plan import Acces, dresser_plan, lire_champs, sous_garde, texte_du_plan
from ..plan import essayer as essayer_plan
from ..profil import AGENT as AGENT_PROFIL
from ..profil import chemin_et_requete, profiler
from ..profil import texte as profil_texte
from ..rapide import MoteurRapide
from ..reglages import Reglages, outputs
from . import moteurs
from .commun import (
    OK,
    USAGE,
    _dire_sensible,
    _err,
    _identifiant_sensible,
    _recette_de_profil,
)
from .options import (
    EPILOGUE,
    _ajouter_lecture_robots,
    _ajouter_magasin_ca,
    _ajouter_robots,
    _ajouter_sensible,
    _formatter,
)


def _ajouter_groupe_profiler(groupes: Any) -> None:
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
    lecteur = moteurs._lecteur_de_la_ligne(args, recette)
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
                    post=lambda url, corps: http.lire(url, corps_post="" if corps == "" else json.loads(corps)),
                    post_entetes=lambda url, corps, entetes: http.lire(
                        url, corps_post="" if corps == "" else json.loads(corps), entetes=entetes
                    ),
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
