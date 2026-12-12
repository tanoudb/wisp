"""Fusionne plusieurs sources de la même donnée : accord, majorité, valeur unique, divergence, absent.

    uv run python scripts/fusionner_sources.py --source a=sortie/a/items.jsonl --source b=sortie/b/items.jsonl
    uv run python scripts/fusionner_sources.py --source site-a=outputs/a --source site-b=outputs/b --cle lien \\
        --sortie outputs/fusion

Chaque source est un fichier JSONL ou un dossier de récolte (il cherche `items.jsonl`, puis `passe-*/items.jsonl`).
Le recoupement est celui de `wisp.sources.recouper_entites` : deux textes sont les mêmes à la casse et aux espaces près,
les nombres se comparent comme des nombres, une majorité doit être unique et stricte, une divergence ne remplit
**jamais** la valeur (elle est dite, avec les valeurs de chaque source). Aucun réseau.

Sorties : `fusion.jsonl` (une ligne par entité, `_statuts` et `_sources` en métadonnées) et `divergences.md`.
Code de sortie : 0 (même avec des divergences, qui sont un résultat), 1 avec `--echec-sur-divergence` s'il y en a,
2 pour un usage faux.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE / "src"))

from wisp.sources import Fusion, recouper_entites  # noqa: E402

STATUTS = ("accord", "majorite", "unique", "divergence", "absent")
STATUTS_LISIBLES = {
    "accord": "accord",
    "majorite": "majorité",
    "unique": "unique (une seule source)",
    "divergence": "divergence",
    "absent": "absent",
}


class SourceIllisible(ValueError):
    """Un fichier de source absent, vide ou mal écrit : le message dit lequel."""


@dataclass(frozen=True)
class Source:
    nom: str
    chemin: Path
    lignes: tuple[dict[str, Any], ...]


def _jsonl(chemin: Path) -> list[dict[str, Any]]:
    try:
        contenu = chemin.read_text(encoding="utf-8")
    except OSError as erreur:
        raise SourceIllisible(f"{chemin} : illisible ({erreur})") from erreur
    lignes = []
    for numero, ligne in enumerate(contenu.splitlines(), start=1):
        if not ligne.strip():
            continue
        try:
            donnees = json.loads(ligne)
        except ValueError as erreur:
            raise SourceIllisible(f"{chemin}:{numero} : JSON invalide ({erreur})") from erreur
        if not isinstance(donnees, dict):
            raise SourceIllisible(f"{chemin}:{numero} : une ligne doit être un objet JSON")
        lignes.append(donnees)
    return lignes


def _fichier_de(chemin: Path) -> Path:
    if chemin.is_file():
        return chemin
    if not chemin.is_dir():
        raise SourceIllisible(f"{chemin} : ni un fichier ni un dossier")
    direct = chemin / "items.jsonl"
    if direct.is_file():
        return direct
    passes = sorted(chemin.glob("passe-*/items.jsonl")) + sorted(chemin.glob("sortie/passe-*/items.jsonl"))
    if passes:
        return max(passes, key=lambda p: p.stat().st_mtime)
    raise SourceIllisible(f"{chemin} : aucun items.jsonl (ni à la racine, ni dans passe-*/)")


def lire_source(nom: str, chemin: Path) -> Source:
    if not nom.strip():
        raise SourceIllisible("un nom de source ne peut pas être vide")
    lignes = _jsonl(_fichier_de(chemin))
    if not lignes:
        raise SourceIllisible(f"{chemin} : aucune ligne")
    return Source(nom, chemin, tuple(lignes))


def lire_sources(paires: list[str]) -> list[Source]:
    """`NOM=CHEMIN` répété ; un nom en double est refusé (deux sources ne peuvent pas porter le même nom)."""
    sources = []
    vus: set[str] = set()
    for paire in paires:
        nom, egal, chemin = paire.partition("=")
        if not egal or not nom.strip() or not chemin.strip():
            raise SourceIllisible(f"--source {paire!r} : la forme attendue est NOM=CHEMIN")
        if nom in vus:
            raise SourceIllisible(f"source {nom!r} donnée deux fois")
        vus.add(nom)
        sources.append(lire_source(nom, Path(chemin)))
    if len(sources) < 2:
        raise SourceIllisible("au moins deux sources sont nécessaires pour recouper")
    return sources


def fusionner(sources: list[Source], cle: str) -> list[Fusion]:
    par_source = {source.nom: source.lignes for source in sources}
    fusions = recouper_entites(par_source, cle)
    if not fusions:
        raise SourceIllisible(f"aucune entité avec la clé {cle!r} dans les sources")
    return fusions


def _statuts(fusion: Fusion) -> dict[str, str]:
    return {nom: champ.statut for nom, champ in fusion.champs.items()}


def ligne_de(fusion: Fusion, sources: list[Source], cle: str) -> dict[str, Any]:
    """La ligne fusionnée : les valeurs résolues, puis les métadonnées `_statuts` et `_sources`."""
    ligne: dict[str, Any] = {cle: fusion.cle}
    for nom, champ in fusion.champs.items():
        ligne[nom] = champ.valeur  # None sur une divergence : jamais une valeur inventée
    ligne["_statuts"] = _statuts(fusion)
    ligne["_sources"] = sorted({o.source for champ in fusion.champs.values() for o in champ.origines})
    return ligne


def _compte(fusions: list[Fusion]) -> Counter[str]:
    compte: Counter[str] = Counter()
    for fusion in fusions:
        for champ in fusion.champs.values():
            compte[champ.statut] += 1
    return compte


def rapport(fusions: list[Fusion], sources: list[Source]) -> str:
    compte = _compte(fusions)
    avec_divergence = [fusion for fusion in fusions if fusion.divergences]
    lignes = [
        "# Fusion de sources",
        "",
        f"{len(fusions)} entité(s) · {len(sources)} source(s) : " + ", ".join(s.nom for s in sources),
        "",
        "| statut | champs |",
        "|---|---|",
        *(f"| {STATUTS_LISIBLES[s]} | {compte[s]} |" for s in STATUTS if compte[s]),
        "",
        f"**{len(avec_divergence)} entité(s) avec au moins une divergence.**",
    ]
    if avec_divergence:
        lignes += ["", "## Divergences", ""]
        for fusion in avec_divergence:
            for nom in fusion.divergences:
                champ = fusion.champs[nom]
                valeurs = " · ".join(
                    f"{observation.source} = {json.dumps(observation.valeur, ensure_ascii=False)}"
                    for observation in champ.origines
                )
                lignes.append(f"- `{fusion.cle}` · **{nom}** : {valeurs}")
    return "\n".join(lignes) + "\n"


def depuis_yaml(chemin: Path) -> list[str]:
    """Un fichier `sources: [{nom, chemin}]` (ou un dictionnaire `{nom: chemin}`) → `NOM=CHEMIN`."""
    donnees = yaml.safe_load(chemin.read_text(encoding="utf-8"))
    if isinstance(donnees, dict) and "sources" in donnees:
        entrees = donnees["sources"]
        paires = [f"{e['nom']}={e['chemin']}" for e in entrees]
    elif isinstance(donnees, dict):
        paires = [f"{nom}={chemin}" for nom, chemin in donnees.items()]
    elif isinstance(donnees, list):
        paires = [f"{e['nom']}={e['chemin']}" for e in donnees]
    else:
        raise SourceIllisible(f"{chemin} : une liste de sources attendue")
    return paires


def construire_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Recoupe plusieurs sources et écrit la fusion (aucun réseau).")
    parser.add_argument("--source", action="append", default=[], metavar="NOM=CHEMIN", help="répétable, au moins deux")
    parser.add_argument("--sources", type=Path, default=None, help="YAML de sources (alternative à --source)")
    parser.add_argument("--cle", default="lien", help="champ qui identifie l'entité (défaut : lien)")
    parser.add_argument("--sortie", type=Path, required=True, help="dossier où écrire fusion.jsonl et divergences.md")
    parser.add_argument("--echec-sur-divergence", action="store_true", help="code 1 s'il existe une divergence")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = construire_parser()
    args = parser.parse_args(argv)
    paires = list(args.source)
    if args.sources is not None:
        if paires:
            parser.error("donner --source ou --sources, pas les deux")
        try:
            paires = depuis_yaml(args.sources)
        except (OSError, KeyError, TypeError, yaml.YAMLError, SourceIllisible) as erreur:
            parser.error(str(erreur))
    if len(paires) < 2:
        parser.error("au moins deux sources (--source NOM=CHEMIN, ou --sources fichier.yaml)")
    try:
        sources = lire_sources(paires)
        fusions = fusionner(sources, args.cle)
    except SourceIllisible as erreur:
        parser.error(str(erreur))
    args.sortie.mkdir(parents=True, exist_ok=True)
    (args.sortie / "fusion.jsonl").write_text(
        "".join(json.dumps(ligne_de(f, sources, args.cle), ensure_ascii=False) + "\n" for f in fusions),
        encoding="utf-8",
    )
    texte = rapport(fusions, sources)
    (args.sortie / "divergences.md").write_text(texte, encoding="utf-8")
    print(texte, end="")
    if args.echec_sur_divergence and any(fusion.divergences for fusion in fusions):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
