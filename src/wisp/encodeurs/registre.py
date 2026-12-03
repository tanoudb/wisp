"""Registre versionné des composants entraînés (encodeurs, modèles) : des manifestes, jamais écrasés.

Rangement : `<racine>/<type>/<nom>/<version>/manifeste.json` (racine conseillée : `outputs/modeles/`). Une version
enregistrée ne se réécrit jamais. Une seule version active par composant (`<racine>/<type>/<nom>/active.json`, avec
la pile des versions activées avant elle) ; `revenir` rétablit la précédente. Aucun poids, aucun calcul ici : le
registre ne range que ce qu'on lui donne.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

TYPES_COMPOSANT = ("encodeur", "modele")
NOM_VALIDE = re.compile(r"[a-z0-9][a-z0-9_.-]{0,63}")


class RegistreRefuse(ValueError):
    """Écraser une version, un type ou un nom invalide, activer une version absente, revenir sans précédente."""


def _verifier(type_composant: str, nom: str, version: str | None = None) -> None:
    if type_composant not in TYPES_COMPOSANT:
        raise RegistreRefuse(f"type de composant inconnu : {type_composant!r} ({', '.join(TYPES_COMPOSANT)})")
    for quoi, valeur in (("nom", nom), ("version", version)):
        if valeur is None and quoi == "version":
            continue
        if not isinstance(valeur, str) or not NOM_VALIDE.fullmatch(valeur) or ".." in valeur:
            raise RegistreRefuse(f"{quoi} invalide : {valeur!r} (minuscules, chiffres, ., - et _)")


def _ecrire(chemin: Path, donnees: Any) -> None:
    temporaire = chemin.with_name(chemin.name + ".tmp")
    temporaire.write_text(json.dumps(donnees, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    temporaire.replace(chemin)


def _etat(racine: Path, type_composant: str, nom: str) -> dict[str, Any]:
    chemin = racine / type_composant / nom / "active.json"
    if not chemin.is_file():
        return {"active": None, "precedentes": [], "retirees": []}
    return {"retirees": [], **json.loads(chemin.read_text(encoding="utf-8"))}


def enregistrer(racine: Path, type_composant: str, manifeste: dict, fichiers: Mapping[str, Any] | None = None) -> Path:
    """Range le manifeste (il porte `nom` et `version`) et, à côté, les `fichiers` JSON demandés (les poids d'un
    modèle) ; refuse d'écraser une version déjà enregistrée."""
    nom, version = manifeste.get("nom"), manifeste.get("version")
    _verifier(type_composant, nom, version)  # type: ignore[arg-type]
    dossier = Path(racine) / type_composant / nom / version  # type: ignore[operator]
    if dossier.exists():
        raise RegistreRefuse(f"{type_composant} {nom} version {version} : déjà enregistré, jamais écrasé")
    dossier.mkdir(parents=True)
    chemin = dossier / "manifeste.json"
    for nom_fichier, contenu in (fichiers or {}).items():
        _ecrire(dossier / nom_fichier, contenu)
    _ecrire(chemin, manifeste)
    return chemin


def dossier_de(racine: Path, type_composant: str, nom: str, version: str) -> Path:
    _verifier(type_composant, nom, version)
    return Path(racine) / type_composant / nom / version


def version_active(racine: Path, type_composant: str, nom: str) -> str | None:
    _verifier(type_composant, nom)
    return _etat(Path(racine), type_composant, nom)["active"]


def ecrire_rapport(racine: Path, type_composant: str, nom: str, version: str, rapport: dict) -> Path:
    """Le rapport d'évaluation d'une version (`rapport.json` à côté du manifeste, qui reste immuable)."""
    dossier = dossier_de(racine, type_composant, nom, version)
    if not (dossier / "manifeste.json").is_file():
        raise RegistreRefuse(f"{type_composant} {nom} version {version} : jamais enregistré")
    _ecrire(dossier / "rapport.json", rapport)
    return dossier / "rapport.json"


def lire_rapport(racine: Path, type_composant: str, nom: str, version: str) -> dict | None:
    chemin = dossier_de(racine, type_composant, nom, version) / "rapport.json"
    return json.loads(chemin.read_text(encoding="utf-8")) if chemin.is_file() else None


def activer(racine: Path, type_composant: str, nom: str, version: str) -> None:
    """Rend `version` active (la seule) ; la version active d'avant est gardée pour `revenir`."""
    _verifier(type_composant, nom, version)
    if not (Path(racine) / type_composant / nom / version / "manifeste.json").is_file():
        raise RegistreRefuse(f"{type_composant} {nom} version {version} : jamais enregistré")
    etat = _etat(Path(racine), type_composant, nom)
    if etat["active"] == version:
        return
    if etat["active"] is not None:
        etat["precedentes"].append(etat["active"])
    etat["active"] = version
    _ecrire(Path(racine) / type_composant / nom / "active.json", etat)


def revenir(racine: Path, type_composant: str, nom: str) -> str:
    """Rétablit la version active précédente et la rend."""
    _verifier(type_composant, nom)
    etat = _etat(Path(racine), type_composant, nom)
    if not etat["precedentes"]:
        raise RegistreRefuse(f"{type_composant} {nom} : aucune version précédente à rétablir")
    etat["retirees"].append(etat["active"])
    etat["active"] = etat["precedentes"].pop()
    _ecrire(Path(racine) / type_composant / nom / "active.json", etat)
    return etat["active"]


def lister(racine: Path, type_composant: str, nom: str) -> list[dict]:
    """Les manifestes du composant, triés par version (ordre naturel des nombres), chacun avec `active`, `statut`
    (`actif`, `candidat`, `retire`) et `verdict` du rapport (`passe`, `echoue`, ou None sans rapport)."""
    _verifier(type_composant, nom)
    dossier = Path(racine) / type_composant / nom
    etat = _etat(Path(racine), type_composant, nom)
    active = etat["active"]
    sortis = {*etat["precedentes"], *etat["retirees"]}
    manifestes = []
    for chemin in dossier.glob("*/manifeste.json") if dossier.is_dir() else []:
        donnees = json.loads(chemin.read_text(encoding="utf-8"))
        version = donnees.get("version")
        rapport = chemin.with_name("rapport.json")
        verdict = json.loads(rapport.read_text(encoding="utf-8")).get("verdict") if rapport.is_file() else None
        statut = "actif" if version == active else "retire" if version in sortis else "candidat"
        manifestes.append({**donnees, "active": version == active, "statut": statut, "verdict": verdict})

    def cle(m: dict) -> tuple:
        return tuple(int(p) if p.isdigit() else p for p in re.split(r"(\d+)", str(m.get("version"))))

    return sorted(manifestes, key=cle)
