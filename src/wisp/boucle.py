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

from .demande import Demande, comprendre
from .fabrique import Fabrication, Infabricable, fabriquer
from .hotes import normaliser
from .parcours import Reponse, nettoyer
from .plan import Acces, Essai, dresser_plan, essayer
from .profil import Profil, chemin_et_requete, profiler
from .recettes import _est_local
from .robots_lecteur import LecteurRobots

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


Recolter = Callable[[Path, Path, int | None], int]  # (recette, dossier de sortie, pages max) → code de sortie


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
    _dire(f"[1/6] Cible        {cible.hote} : {cible.autorisation} ({cible.origine}) ; robots.txt permet {chemin}")
    _dire(f"[2/6] Demande      {demande.texte()}")
    for ligne in demande.avertissements():
        _dire(f"                   {ligne}")

    nom = options.nom or nom_de_recette(adresse)
    options.sortie.mkdir(parents=True, exist_ok=True)
    with ouvrir() as services:
        profil = profiler(
            adresse,
            services.http,
            services.rendu,
            observateur=services.observateur,
            lire_borne=services.lire_borne,
            lecteur_robots=services.lecteur_robots,
            champs=tuple(c.nom for c in demande.champs),
        )
        plan = dresser_plan(profil, tuple(c.nom for c in demande.champs))
        _dire(f"[3/6] Profil       {_ligne_de_profil(profil)}")
        if not plan:
            return _arreter(f"le profil dit d'arrêter ({profil.raison}) : aucune méthode à essayer")
        essai = essayer(plan, demande.champs, services.acces, seuils=options.seuils)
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
                    lire=services.acces.http,
                    rendu=services.acces.rendu,
                    seuils=options.seuils,
                )
            except Infabricable as erreur:
                motif = str(erreur)
    _dire(f"[4/6] Méthodes     essai sur échantillon : {essai.pages} pages, {essai.secondes:.2f} s")
    for ligne in essai.journal()[:-1]:
        _dire(f"   {ligne}")
    journal = options.sortie / "essai.json"
    base = {"demande": texte, "champs": demande.en_texte_de_champs(), "adresse": adresse, "cible": cible.origine}
    if fabrication is None:
        _journal(journal, {**base, "essai": essai.en_dict(), "arret": motif})
        _dire(f"[5/6] Recette      non écrite : {motif}")
        return _arreter(motif or "recette non fabriquée")
    recette = options.sortie / "recette.yaml"
    recette.write_text(fabrication.texte, encoding="utf-8")
    _dire(
        f"[5/6] Recette      {recette} (méthode {fabrication.methode}, relue sur l'échantillon : "
        f"{fabrication.completude:.0%} de complétude ; à relire si tu veux, rien à remplir)"
    )
    for repere in fabrication.reperes.values():  # chaque champ lu dans la page : où, confiance, raison (relisible)
        _dire(f"                   repérage : {repere.decrire()}")
    for ligne in fabrication.avertissements:
        _dire(f"                   attention : {ligne}")
    if options.essai:
        return _essai(demande, fabrication, recette, options, recolter, journal, base, essai, debut, horloge)
    t0 = horloge()
    code = recolter(recette, options.sortie, options.pages_max)
    recolte_s = horloge() - t0
    return _fin(demande, fabrication, code, options, journal, base, essai, debut, recolte_s, horloge)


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
    code = recolter(recette, dossier, PAGES_ESSAI)
    lignes = _lignes_de(dossier, demande.collection)[:LIGNES_ESSAI]
    _dire(f"Essai : {LIGNES_ESSAI} premières lignes (récolte limitée à {PAGES_ESSAI} pages, dans {dossier})")
    for ligne in lignes:
        _dire("  " + " | ".join(f"{k} = {v}" for k, v in ligne.items() if not k.startswith("_")))
    if not lignes:
        _dire("  aucune ligne lue")
    _journal(
        journal,
        {
            **base,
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
    essai: Essai,
    debut: float,
    recolte_s: float,
    horloge: Callable[[], float],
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
    _journal(
        options.sortie / "essai.json",
        {
            **base,
            "essai": essai.en_dict(),
            "methode": fabrication.methode.value,
            "avertissements": fabrication.avertissements,
            "verdict": verdict,
            "lignes": len(lignes),
            "secondes": round(total, 2),
            "secondes_recolte": round(recolte_s, 2),
        },
    )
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
