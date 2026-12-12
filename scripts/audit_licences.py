"""Inventaire des dépendances du cœur de Wisp et de leur licence, refus des copyleft forts.

    uv run python scripts/audit_licences.py        # tableau lisible ; code 1 si une dépendance du cœur est interdite
    uv run python scripts/audit_licences.py --sortie docs/licences.md
    uv run python scripts/audit_licences.py --strict        # échoue aussi sur « à vérifier »
    uv run python scripts/audit_licences.py --json

Le cœur = `[project].dependencies` de `pyproject.toml` (pas les extras `ia`/`dev`). Politique : MIT, BSD, Apache-2.0,
PSF, ISC et domaine public passent ; AGPL et GPL sont refusées dans le cœur ; LGPL, MPL et les licences inconnues sont
« à vérifier » (jamais fusionnées sans lecture du fichier LICENSE). Aucun réseau : les métadonnées viennent de
l'environnement installé.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import tomllib
from dataclasses import asdict, dataclass
from importlib import metadata
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
PYPROJECT = RACINE / "pyproject.toml"

OK = "ok"
INTERDITE = "interdite"
A_VERIFIER = "a_verifier"

_PERMISSIVES = (
    "mit",
    "bsd",
    "apache",
    "psf",
    "python software foundation",
    "isc",
    "unlicense",
    "cc0",
    "public domain",
)
_COPyleft_faible = ("lgpl", "lesser general public", "mozilla public", "mpl")
_COPYLEFT_FORT = ("agpl", "affero", "gpl", "general public license")
# Les cas où le texte de licence est trop bavard pour être classé sans le fichier LICENSE.
_TEXTE_LONG = 200


@dataclass(frozen=True)
class Ligne:
    paquet: str
    version: str | None
    licence: str
    statut: str
    source: str


def _normaliser(nom: str) -> str:
    return re.sub(r"[-_.]+", "-", nom).strip().lower()


def classifier(texte: str) -> str:
    """`ok`, `interdite` ou `a_verifier` pour un texte de licence (expression SPDX, nom ou texte de fichier)."""
    bas = " ".join(texte.split()).lower()
    if not bas:
        return A_VERIFIER
    if any(mot in bas for mot in ("agpl", "affero")):
        return INTERDITE
    if any(mot in bas for mot in _COPyleft_faible):
        return A_VERIFIER
    if any(mot in bas for mot in _COPYLEFT_FORT):
        return INTERDITE
    if any(mot in bas for mot in _PERMISSIVES):
        return OK
    if len(bas) > _TEXTE_LONG:  # un pavé de licence sans nom reconnu : on ne devine pas
        return A_VERIFIER
    return A_VERIFIER


def _licence_de(distribution: metadata.Distribution) -> tuple[str, str]:
    """(texte de licence, d'où il vient) pour une distribution installée."""
    expression = distribution.metadata.get("License-Expression") or ""
    if expression.strip():
        return expression.strip(), "License-Expression"
    classificateurs = [
        c.split("::")[-1].strip()
        for c in (distribution.metadata.get_all("Classifier") or [])
        if c.startswith("License ::")
    ]
    if classificateurs:
        return " / ".join(sorted(set(classificateurs))), "Classifier"
    licence = distribution.metadata.get("License") or ""
    if licence.strip():
        return " ".join(licence.split()), "License"
    return "", "aucune"


def depuis_pyproject(chemin: Path = PYPROJECT) -> list[str]:
    """Les noms des dépendances du cœur, normalisés."""
    donnees = tomllib.loads(chemin.read_text(encoding="utf-8"))
    dependances = donnees.get("project", {}).get("dependencies", [])
    noms = []
    for exigence in dependances:
        trouve = re.match(r"[A-Za-z0-9][A-Za-z0-9_.-]*", str(exigence))
        if trouve:
            noms.append(_normaliser(trouve.group(0)))
    return noms


def inventorier(paquets: list[str]) -> list[Ligne]:
    """Une ligne par paquet du cœur : version, licence, statut. Un paquet non installé est « à vérifier »."""
    lignes = []
    for paquet in paquets:
        try:
            distribution = metadata.distribution(paquet)
        except metadata.PackageNotFoundError:
            lignes.append(Ligne(paquet, None, "", A_VERIFIER, "non installé"))
            continue
        texte, source = _licence_de(distribution)
        lignes.append(Ligne(paquet, distribution.version, texte, classifier(texte), source))
    return lignes


def code_de_sortie(lignes: list[Ligne], strict: bool = False) -> int:
    if any(ligne.statut == INTERDITE for ligne in lignes):
        return 1
    if strict and any(ligne.statut != OK for ligne in lignes):
        return 1
    return 0


def rapport(lignes: list[Ligne]) -> str:
    entetes = ("Paquet", "Version", "Licence", "Statut", "Source")
    rangs = [(ligne.paquet, ligne.version or "—", ligne.licence or "—", ligne.statut, ligne.source) for ligne in lignes]
    largeurs = [max(len(str(v)) for v in (entetes[i], *(rang[i] for rang in rangs))) for i in range(len(entetes))]

    def ligne_tableau(valeurs: tuple[str, ...]) -> str:
        return "| " + " | ".join(str(v).ljust(largeur) for v, largeur in zip(valeurs, largeurs, strict=True)) + " |"

    sortie = [
        "# Licences du cœur de Wisp",
        "",
        ligne_tableau(entetes),
        "|" + "|".join("-" * (largeur + 2) for largeur in largeurs) + "|",
    ]
    sortie += [ligne_tableau(rang) for rang in rangs]
    interdites = [ligne.paquet for ligne in lignes if ligne.statut == INTERDITE]
    a_verifier = [ligne.paquet for ligne in lignes if ligne.statut == A_VERIFIER]
    sortie += [
        "",
        f"Interdites (AGPL/GPL) : {', '.join(interdites) or 'aucune'}.",
        f"À vérifier : {', '.join(a_verifier) or 'aucune'}.",
        "",
        "Politique : MIT/BSD/Apache/PSF/ISC/domaine public acceptés ; AGPL/GPL refusées dans le cœur ; "
        "LGPL/MPL/inconnue à vérifier dans le fichier LICENSE du dépôt avant fusion.",
    ]
    return "\n".join(sortie) + "\n"


def construire_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Inventaire des licences des dépendances du cœur (aucun réseau).")
    parser.add_argument("--sortie", type=Path, default=None, help="écrire le rapport ici (Markdown)")
    parser.add_argument("--json", action="store_true", help="sortir l'inventaire en JSON")
    parser.add_argument("--strict", action="store_true", help="échouer aussi sur une licence « à vérifier »")
    parser.add_argument("--pyproject", type=Path, default=PYPROJECT, help="le pyproject à lire")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = construire_parser().parse_args(argv)
    try:
        lignes = inventorier(depuis_pyproject(args.pyproject))
    except (OSError, tomllib.TOMLDecodeError) as erreur:
        print(f"pyproject illisible : {erreur}", file=sys.stderr)
        return 2
    if args.json:
        texte = json.dumps([asdict(ligne) for ligne in lignes], ensure_ascii=False, indent=2) + "\n"
    else:
        texte = rapport(lignes)
    if args.sortie is not None:
        args.sortie.write_text(texte, encoding="utf-8")
        print(f"Inventaire : {args.sortie}")
    else:
        print(texte, end="")
    return code_de_sortie(lignes, args.strict)


if __name__ == "__main__":
    raise SystemExit(main())
