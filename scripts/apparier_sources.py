"""Apparie deux sources sans clé commune par les champs déclarés, et écrit les paires et les doutes (aucun réseau).

    uv run python scripts/apparier_sources.py --gauche a=sortie/a/items.jsonl --droite b=sortie/b/items.jsonl \
        --regles appariement.yaml --identifiant ref --sortie outputs/appariement

Chaque source est un fichier JSONL ou un dossier de récolte (il cherche `items.jsonl`, puis `passe-*/items.jsonl`),
comme `scripts/fusionner_sources.py`. La ligne d'identifiant (`--identifiant`, défaut `lien`) nomme l'entité ; une
ligne sans identifiant ou un identifiant en double est refusé.

Le fichier `--regles` (YAML) dit tout ce que l'opérateur décide — seuil, avance, blocage, champs comparés, poids,
tolérance — et rien n'est donné en dur dans le code. La lecture de ce YAML est partagée avec
`scripts/fusionner_sources.py --apparier` : `wisp.appariement.lire_config` (même format, jamais recopié) :

    seuil: 0.7               # dans ]0 ; 1]
    avance: 0.1               # un appariement doit battre tout rival de ce score
    blocage: code_postal      # facultatif : seules les lignes de même bloc sont comparées
    regles:
      - champ: adresse
        genre: adresse
        poids: 2.0
        obligatoire: true
      - champ: surface
        genre: nombre
        poids: 1.0
        tolerance: 1.0

Sorties : `appariement.jsonl` (paires retenues), `doutes.jsonl` (candidats ambigus, avec leur raison) et `rapport.md`.
Code de sortie : 0, 1 avec `--echec-sur-doute` s'il y a un doute, 2 pour un usage faux.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE / "src"))

from wisp.appariement import (  # noqa: E402
    Appariement,
    AppariementInvalide,
    Config,
    apparier,
    lire_config,
)


class SourceIllisible(ValueError):
    """Une source absente, vide ou mal écrite : le message dit laquelle."""


@dataclass(frozen=True)
class Lignes:
    nom: str
    lignes: dict[str, dict[str, Any]]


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


def _identifiant(valeur: Any) -> str | None:
    if valeur is None or isinstance(valeur, bool):
        return None
    if isinstance(valeur, (str, int)):
        texte = str(valeur).strip()
        return texte or None
    return None


def lire_lignes(nom: str, chemin: Path, identifiant: str) -> Lignes:
    if not nom.strip():
        raise SourceIllisible("un nom de source ne peut pas être vide")
    if not identifiant.strip():
        raise SourceIllisible("`--identifiant` doit nommer un champ")
    brutes = _jsonl(_fichier_de(chemin))
    if not brutes:
        raise SourceIllisible(f"{chemin} : aucune ligne")
    lignes: dict[str, dict[str, Any]] = {}
    for numero, ligne in enumerate(brutes, start=1):
        cle = _identifiant(ligne.get(identifiant))
        if cle is None:
            raise SourceIllisible(f"{chemin}:{numero} : identifiant {identifiant!r} absent ou vide")
        if cle in lignes:
            raise SourceIllisible(f"{chemin}:{numero} : identifiant {cle!r} donné deux fois")
        lignes[cle] = ligne
    return Lignes(nom, lignes)


def _durree(valeur: float) -> str:
    return f"{valeur:.3f}".replace(".", ",")


def _regles_lisibles(config: Config) -> str:
    morceaux = []
    for r in config.regles:
        details = [r.genre, f"poids {r.poids:.1f}".replace(".", ",")]
        if r.genre == "nombre":
            details.append(f"tolérance {r.tolerance:g}".replace(".", ","))
        if r.obligatoire:
            details.append("obligatoire")
        morceaux.append(f"{r.champ} ({', '.join(details)})")
    return " · ".join(morceaux)


def rapport(resultat: Appariement, gauche: Lignes, droite: Lignes, config: Config) -> str:
    lignes = [
        "# Appariement de sources sans clé commune",
        "",
        f"- gauche : {gauche.nom} ({len(gauche.lignes)} ligne(s))",
        f"- droite : {droite.nom} ({len(droite.lignes)} ligne(s))",
        f"- règles : {_regles_lisibles(config)}",
        f"- seuil : {_durree(config.seuil)} · avance : {_durree(config.avance)}"
        + (f" · blocage : {config.blocage}" if config.blocage else ""),
        "",
        "| | nombre |",
        "|---|---|",
        f"| paires retenues | {len(resultat.paires)} |",
        f"| doutes | {len(resultat.doutes)} |",
        f"| gauche sans paire | {len(resultat.gauche_sans_paire)} |",
        f"| droite sans paire | {len(resultat.droite_sans_paire)} |",
        f"| paires évaluées | {resultat.compares} |",
    ]
    if resultat.paires:
        lignes += ["", "## Paires", ""]
        for p in resultat.paires:
            detail = []
            if p.identiques:
                detail.append(f"identiques : {', '.join(p.identiques)}")
            if p.differents:
                detail.append(f"différents : {', '.join(p.differents)}")
            lignes.append(
                f"- `{p.gauche}` ↔ `{p.droite}` (score {_durree(p.score)}"
                + (f", {' · '.join(detail)}" if detail else "")
                + ")"
            )
    if resultat.doutes:
        lignes += ["", "## Doutes (jamais appariés)", ""]
        for d in resultat.doutes:
            lignes.append(f"- `{d.gauche}` ↔ `{d.droite}` (score {_durree(d.score)}) : {d.raison}")
    return "\n".join(lignes) + "\n"


def construire_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Apparie deux sources sans clé commune par leurs champs déclarés (aucun réseau)."
    )
    parser.add_argument("--gauche", required=True, metavar="NOM=CHEMIN", help="source de gauche (fichier ou dossier)")
    parser.add_argument("--droite", required=True, metavar="NOM=CHEMIN", help="source de droite (fichier ou dossier)")
    parser.add_argument("--regles", type=Path, required=True, help="YAML : seuil, avance, blocage, regles")
    parser.add_argument(
        "--identifiant", default="lien", help="champ qui nomme l'entité dans chaque source (défaut : lien)"
    )
    parser.add_argument(
        "--sortie", type=Path, required=True, help="dossier où écrire appariement.jsonl, doutes.jsonl et rapport.md"
    )
    parser.add_argument("--echec-sur-doute", action="store_true", help="code 1 s'il existe un doute")
    return parser


def _source(nom_chemin: str, cote: str, identifiant: str) -> Lignes:
    nom, egal, chemin = nom_chemin.partition("=")
    if not egal or not nom.strip() or not chemin.strip():
        raise SourceIllisible(f"--{cote} {nom_chemin!r} : la forme attendue est NOM=CHEMIN")
    return lire_lignes(nom, Path(chemin), identifiant)


def main(argv: list[str] | None = None) -> int:
    parser = construire_parser()
    args = parser.parse_args(argv)
    try:
        gauche = _source(args.gauche, "gauche", args.identifiant)
        droite = _source(args.droite, "droite", args.identifiant)
        config = lire_config(args.regles)
        resultat = apparier(
            gauche.lignes,
            droite.lignes,
            config.regles,
            seuil=config.seuil,
            avance=config.avance,
            blocage=config.blocage,
        )
    except (SourceIllisible, AppariementInvalide) as erreur:
        parser.error(str(erreur))
    args.sortie.mkdir(parents=True, exist_ok=True)
    (args.sortie / "appariement.jsonl").write_text(
        "".join(
            json.dumps(
                {
                    "gauche": p.gauche,
                    "droite": p.droite,
                    "score": round(p.score, 6),
                    "identiques": list(p.identiques),
                    "differents": list(p.differents),
                },
                ensure_ascii=False,
            )
            + "\n"
            for p in resultat.paires
        ),
        encoding="utf-8",
    )
    (args.sortie / "doutes.jsonl").write_text(
        "".join(
            json.dumps(
                {"gauche": d.gauche, "droite": d.droite, "score": round(d.score, 6), "raison": d.raison},
                ensure_ascii=False,
            )
            + "\n"
            for d in resultat.doutes
        ),
        encoding="utf-8",
    )
    texte = rapport(resultat, gauche, droite, config)
    (args.sortie / "rapport.md").write_text(texte, encoding="utf-8")
    print(texte, end="")
    if args.echec_sur_doute and resultat.doutes:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
