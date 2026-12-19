"""Mission : l'objectif durable d'une récolte (données, cible, rythme), avant de le lancer.

Une mission est ce qu'on veut obtenir (« titre, prix et lien de chaque annonce »), où, à quel rythme et avec quel
droit. Elle est écrite dans un YAML relisible, hors du dépôt (`$WISP_MISSIONS`, sinon
`$XDG_STATE_HOME/wisp/missions`, sinon `~/.local/state/wisp/missions`), et ne contient **aucune** autorisation
implicite : le texte d'autorisation est obligatoire, et le lancement passe par la même garde que `wisp "<demande>"`.

Ce module ne fait aucune requête. Il crée, lit, liste et marque une mission, et rend la commande qui la lancerait
(`commande`). Le lancement lui-même est un sous-processus de la commande wisp : aucun état n'est écrit à la main.
"""

from __future__ import annotations

import dataclasses
import os
import re
import shlex
import subprocess
import sys
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import yaml

from .demande import comprendre
from .reglages import RACINE

ETATS = ("planifiee", "en_cours", "bloquee", "terminee")
NOM_VALIDE = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
INTERVALLE_DEFAUT_S = 3600.0


class MissionInvalide(ValueError):
    """Une mission mal écrite : le message dit quoi corriger."""


class MissionExistante(MissionInvalide):
    """Le nom est déjà pris : on ne l'écrase pas."""


class MissionIntrouvable(MissionInvalide):
    """Aucune mission de ce nom."""


class MissionIllisible(MissionInvalide):
    """Le fichier existe mais ne se relit pas."""


@dataclass(frozen=True)
class ChampMission:
    nom: str
    type: str = "texte"
    obligatoire: bool = True


@dataclass(frozen=True)
class Mission:
    nom: str
    objectif: str
    adresse: str
    autorisation: str
    champs: tuple[ChampMission, ...]
    collection: str
    intervalle_s: float = INTERVALLE_DEFAUT_S
    pages_max: int | None = None
    robots: bool = True
    sources: str | None = None
    repli: str | None = None
    creee_le: str = ""
    etat: str = "planifiee"
    derniere_execution: str | None = None

    def en_dict(self) -> dict[str, Any]:
        return asdict(self)


def dossier() -> Path:
    """Le dossier des missions (hors du dépôt, pour qu'un `git pull` ne les touche jamais)."""
    if valeur := os.environ.get("WISP_MISSIONS"):
        return Path(valeur)
    base = os.environ.get("XDG_STATE_HOME")
    racine = Path(base) if base else Path.home() / ".local" / "state"
    return racine / "wisp" / "missions"


def chemin_de(nom: str) -> Path:
    if not NOM_VALIDE.match(nom):
        raise MissionInvalide(f"nom de mission invalide : {nom!r} (minuscules, chiffres et tirets)")
    return dossier() / f"{nom}.yaml"


def _horodatage() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _nom_par_defaut(adresse: str) -> str:
    hote = (urlsplit(adresse).hostname or "mission").removeprefix("www.").lower()
    return re.sub(r"[^a-z0-9]+", "-", hote).strip("-")[:60] or "mission"


def _valider(objectif: str, adresse: str, autorisation: str, intervalle_s: float, pages_max: int | None) -> None:
    if not objectif.strip():
        raise MissionInvalide("l'objectif ne peut pas être vide")
    morceaux = urlsplit(adresse)
    if morceaux.scheme not in ("http", "https") or not morceaux.hostname:
        raise MissionInvalide(f"adresse invalide : {adresse!r} (http ou https, avec un hôte)")
    if not autorisation.strip():
        raise MissionInvalide("l'autorisation est obligatoire : dites de quel droit cette cible est lue")
    if not (isinstance(intervalle_s, (int, float)) and intervalle_s == intervalle_s and intervalle_s > 0):
        raise MissionInvalide("intervalle_s : un nombre fini et positif")
    if pages_max is not None and (isinstance(pages_max, bool) or not isinstance(pages_max, int) or pages_max < 1):
        raise MissionInvalide("pages_max : un entier positif")


def creer(
    objectif: str,
    adresse: str,
    *,
    autorisation: str,
    nom: str | None = None,
    intervalle_s: float = INTERVALLE_DEFAUT_S,
    pages_max: int | None = None,
    robots: bool = True,
    sources: Path | None = None,
    repli: str | None = None,
) -> Mission:
    """Crée et écrit une mission ; refuse un nom déjà pris, une cible sans droit, un objectif vide."""
    _valider(objectif, adresse, autorisation, intervalle_s, pages_max)
    try:
        demande = comprendre(objectif)
    except ValueError as erreur:
        raise MissionInvalide(f"objectif : {erreur}") from erreur
    if sources is not None and not sources.is_file():
        raise MissionInvalide(f"sources : {sources} n'existe pas")
    nom = nom or _nom_par_defaut(adresse)
    destination = chemin_de(nom)
    if destination.exists():
        raise MissionExistante(f"la mission {nom!r} existe déjà ({destination}) : choisissez --nom")
    mission = Mission(
        nom=nom,
        objectif=" ".join(objectif.split()),
        adresse=adresse,
        autorisation=" ".join(autorisation.split()),
        champs=tuple(ChampMission(c.nom, c.type, c.obligatoire) for c in demande.champs),
        collection=demande.collection,
        intervalle_s=float(intervalle_s),
        pages_max=pages_max,
        robots=robots,
        sources=str(sources.resolve()) if sources is not None else None,
        repli=" ".join(repli.split()) if repli else None,
        creee_le=_horodatage(),
    )
    enregistrer(mission)
    return mission


def enregistrer(mission: Mission) -> Path:
    """Écrit la mission (atomique) ; crée le dossier au besoin."""
    destination = chemin_de(mission.nom)
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporaire = destination.with_suffix(".tmp")
    temporaire.write_text(yaml.safe_dump(mission.en_dict(), allow_unicode=True, sort_keys=False), encoding="utf-8")
    temporaire.replace(destination)
    return destination


def _depuis_dict(donnees: Any, nom_fichier: str) -> Mission:
    if not isinstance(donnees, dict):
        raise MissionIllisible(f"{nom_fichier} : un dictionnaire attendu")
    try:
        champs = tuple(ChampMission(**champ) for champ in donnees.get("champs", []))
        mission = Mission(
            nom=str(donnees["nom"]),
            objectif=str(donnees["objectif"]),
            adresse=str(donnees["adresse"]),
            autorisation=str(donnees["autorisation"]),
            champs=champs,
            collection=str(donnees.get("collection", "enregistrements")),
            intervalle_s=float(donnees.get("intervalle_s", INTERVALLE_DEFAUT_S)),
            pages_max=donnees.get("pages_max"),
            robots=bool(donnees.get("robots", True)),
            sources=donnees.get("sources"),
            repli=donnees.get("repli"),
            creee_le=str(donnees.get("creee_le") or ""),
            etat=str(donnees.get("etat", "planifiee")),
            derniere_execution=donnees.get("derniere_execution"),
        )
    except (KeyError, TypeError, ValueError) as erreur:
        raise MissionIllisible(f"{nom_fichier} : mission illisible ({erreur})") from erreur
    _valider(mission.objectif, mission.adresse, mission.autorisation, mission.intervalle_s, mission.pages_max)
    if mission.etat not in ETATS:
        raise MissionIllisible(f"{nom_fichier} : état inconnu {mission.etat!r} (attendu : {', '.join(ETATS)})")
    return mission


def charger(nom: str) -> Mission:
    chemin = chemin_de(nom)
    if not chemin.is_file():
        raise MissionIntrouvable(f"aucune mission {nom!r} dans {dossier()}")
    try:
        donnees = yaml.safe_load(chemin.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as erreur:
        raise MissionIllisible(f"{chemin} : {erreur}") from erreur
    return _depuis_dict(donnees, str(chemin))


def lister() -> list[Mission]:
    """Les missions valides, triées par nom ; un fichier illisible est nommé, jamais ignoré en silence."""
    if not dossier().is_dir():
        return []
    missions = []
    for chemin in sorted(dossier().glob("*.yaml")):
        mission = charger(chemin.stem)
        if mission.nom != chemin.stem:
            raise MissionIllisible(f"{chemin} : le nom du fichier ne correspond pas au nom de la mission")
        missions.append(mission)
    return missions


def marquer(nom: str, etat: str, quand: str | None = None) -> Mission:
    """Change l'état d'une mission et garde l'heure de la dernière exécution."""
    if etat not in ETATS:
        raise MissionInvalide(f"état inconnu {etat!r} (attendu : {', '.join(ETATS)})")
    mission = charger(nom)
    marquee = dataclasses.replace(mission, etat=etat, derniere_execution=quand or _horodatage())
    enregistrer(marquee)
    return marquee


def commande(mission: Mission, sortie: Path | None = None) -> list[str]:
    """La commande qui lancerait la mission, sans rien exécuter.

    Avec `sources`, c'est le lanceur multi-source ; sinon la commande `wisp "<demande>" <adresse>`. Dans les deux cas,
    la garde d'autorisation de Wisp s'applique : la mission ne donne aucun droit."""
    destination = sortie or (dossier() / mission.nom / "recolte")
    if mission.sources:
        return [
            sys.executable,
            str(RACINE / "scripts" / "recolter_sources.py"),
            mission.sources,
            "--sortie",
            str(destination),
        ]
    return [
        sys.executable,
        "-m",
        "wisp.cli",
        mission.objectif,
        mission.adresse,
        "--autorisation",
        mission.autorisation,
        "--nom",
        mission.nom,
        "--sortie",
        str(destination),
        *(["--pages-max", str(mission.pages_max)] if mission.pages_max is not None else []),
        *(["--robots"] if mission.robots else []),
    ]


def lancer(mission: Mission, *, a_blanc: bool = False, commande_lancee: list[str] | None = None) -> int:
    """Lance la mission (une passe) et note son état ; `a_blanc=True` affiche la commande sans rien exécuter."""
    appel = commande_lancee or commande(mission)
    if a_blanc:
        print(" ".join(shlex.quote(morceau) for morceau in appel))
        return 0
    marquer(mission.nom, "en_cours")
    try:
        fini = subprocess.run(appel, check=False)  # noqa: S603 — la commande est construite ici, pas par une page
        code = fini.returncode
    except OSError as erreur:
        print(f"lancement impossible : {erreur}", file=sys.stderr)
        marquer(mission.nom, "bloquee")
        return 1
    marquer(mission.nom, "terminee" if code == 0 else "bloquee")
    return code


def resume(mission: Mission) -> str:
    """La mission en quelques lignes, pour l'écran."""
    champs = ", ".join(f"{c.nom} ({c.type})" for c in mission.champs) or "aucun"
    lignes = [
        f"Mission     {mission.nom} [{mission.etat}]",
        f"Objectif    {mission.objectif}",
        f"Cible       {mission.adresse}",
        f"Champs      {champs}",
        f"Rythme      toutes les {mission.intervalle_s:g} s"
        + (f", {mission.pages_max} page(s) au plus" if mission.pages_max else "")
        + (", robots.txt respecté" if mission.robots else ""),
        f"Authorisée  {mission.autorisation}",
    ]
    if mission.sources:
        lignes.append(f"Sources     {mission.sources}")
    if mission.repli:
        lignes.append(f"Repli       {mission.repli}")
    lignes.append(f"Créée le    {mission.creee_le or '—'}")
    if mission.derniere_execution:
        lignes.append(f"Dernière    {mission.derniere_execution}")
    forme = _forme_de_la_mission(mission)
    if forme:
        lignes.append(f"Forme      {forme}")
    return "\n".join(lignes) + "\n"


def _forme_de_la_mission(mission: Mission) -> str:
    """La forme du site de la mission (celle que le catalogue range) et l'état du catalogue pour elle.

    La mission écrit son journal (`essai.json`) : la forme y est. Le catalogue est partagé par toutes les
    missions : une méthode apprise sur un site sert à une mission sur un site de la même forme.
    """
    import json

    try:  # module de la session hors board, pas encore suivi par git (19/12/2026) : Wisp s'importe sans lui
        from .catalogue import Catalogue
    except ImportError:
        Catalogue = None  # type: ignore[assignment,misc]

    journal = dossier() / mission.nom / "recolte" / "essai.json"
    forme = ""
    if journal.is_file():
        try:
            donnees = json.loads(journal.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            donnees = {}
        lu = donnees.get("forme") or {}
        cle = str(lu.get("cle") or "")
        if cle:
            lecture = lu.get("lecture") or "?"
            forme = f"{cle} ({lecture})"
    if Catalogue is None:
        # sans catalogue, la forme lue au journal reste dite ; l'état du catalogue n'est pas deviné
        return forme
    entrees = [e for e in Catalogue().lister() if not forme or e.cle.forme == forme.split(" ")[0]]
    if entrees:
        sites = sum(len(e.sites) for e in entrees)
        forme += f" — {len(entrees)} méthode(s) au catalogue pour {sites} site(s)"
    elif forme:
        forme += " — aucune méthode au catalogue pour cette forme"
    return forme
