"""Bilan d'objectif d'un lot de récoltes : taux de réussite, causes d'échec, routes de repli.

    uv run python scripts/bilan_objectif.py outputs/godmode-banc
    uv run python scripts/bilan_objectif.py <lot> --seuil 0.95 --repli scripts/routes_repli.yaml --sortie bilan.md

`<lot>` est un dossier de récoltes : un sous-dossier par cible, avec un `resume.json` (directement, ou sous
`passe-NNN/`, ou sous `sortie/passe-NNN/`, le format du banc). Aucun accès au réseau, rien n'est relancé.

Chaque cible est classée :

- `reussi` : aucune alerte d'arrêt, qualité non bloquée, au moins une ligne lue ;
- `bloque` : arrêt sur `statut`, `defi` ou `blocage` (un refus ou un défi) ;
- `defaut` : arrêt d'une autre nature, qualité bloquée, aucune ligne, ou `resume.json` illisible ;
- `absent` : aucun `resume.json`.

Le taux est `reussi / cibles`. C'est un **bilan de passe** (la récolte s'est-elle bien déroulée ?), pas une conformité
aux valeurs attendues : celle-ci se juge avec `scripts/accepter_lot.py`, sur les pages gardées.

Une route de repli par cible bloquée se déclare dans un YAML `{cible: "API officielle …"}` (`--repli`).
`--exiger-replis` fait échouer le bilan si une cible bloquée n'en a pas. `--seuil` le fait échouer sous le taux demandé.
Code de sortie : 0 si le bilan tient, 1 sinon, 2 pour une erreur d'usage.
"""

from __future__ import annotations

import argparse
import datetime
import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

CLASSES = ("reussi", "bloque", "defaut", "absent")
SIGNES_DE_BLOCAGE = frozenset({"statut", "defi", "blocage"})
FOURNISSEURS = (
    "cloudflare",
    "akamai",
    "datadome",
    "perimeterx",
    "imperva",
    "awswaf",
    "kasada",
    "sucuri",
    "cloudfront",
)
_PROVIDER_ENTRE_CROCHETS = re.compile(r"\[([a-z0-9_-]+)\]")


@dataclass(frozen=True)
class Cible:
    nom: str
    dossier: Path
    classe: str
    pages: int = 0
    lignes: int = 0
    completude: float | None = None
    qualite: str | None = None
    cause: str | None = None
    nature: str | None = None
    fournisseur: str | None = None
    godmode: bool = False
    repli: str | None = None
    note: str | None = None


def _resume_de(dossier: Path) -> tuple[dict[str, Any] | None, Path | None]:
    """Le `resume.json` le plus récent d'une cible (formats direct, `passe-NNN/`, `sortie/passe-NNN/`), ou None."""
    candidats = [
        dossier / "resume.json",
        dossier / "sortie" / "resume.json",
        *(dossier.glob("passe-*/resume.json")),
        *(dossier.glob("sortie/passe-*/resume.json")),
    ]
    trouves = [c for c in candidats if c.is_file()]
    if not trouves:
        return None, None
    chemin = max(trouves, key=lambda c: c.stat().st_mtime)
    try:
        donnees = json.loads(chemin.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None, chemin
    return (donnees if isinstance(donnees, dict) else None), chemin


def _lignes(qualite: dict[str, Any]) -> int:
    collections = qualite.get("collections")
    if not isinstance(collections, dict):
        return 0
    total = 0
    for collection in collections.values():
        n = collection.get("lignes") if isinstance(collection, dict) else None
        total += n if isinstance(n, int) and not isinstance(n, bool) and n > 0 else 0
    return total


def _completude(qualite: dict[str, Any]) -> float | None:
    """La plus faible complétude des collections : une collection mal lue fait baisser le bilan."""
    collections = qualite.get("collections")
    if not isinstance(collections, dict):
        return None
    valeurs = [
        c["completude_globale"]
        for c in collections.values()
        if isinstance(c, dict) and isinstance(c.get("completude_globale"), (int, float))
    ]
    return min(valeurs) if valeurs else None


def _fournisseur(resume: dict[str, Any], detail: str, adresse_arret: str | None) -> str | None:
    """Le fournisseur du blocage, pas celui d'une montée quelconque de la passe : le verdict final, la montée qui
    porte l'adresse de l'arrêt, puis le texte de l'arrêt. Une passe réussie n'a pas de fournisseur de blocage."""
    escalade = resume.get("escalade")
    if isinstance(escalade, dict):
        dernier = escalade.get("dernier_verdict")
        if isinstance(dernier, dict) and dernier.get("fournisseur"):
            return str(dernier["fournisseur"])
        for montee in escalade.get("montees") or []:
            if not isinstance(montee, dict) or not montee.get("fournisseur"):
                continue
            if adresse_arret is None or montee.get("adresse") == adresse_arret:
                return str(montee["fournisseur"])
    trouve = _PROVIDER_ENTRE_CROCHETS.search(detail)
    if trouve is not None:
        return trouve.group(1)
    bas = detail.lower()
    return next((f for f in FOURNISSEURS if f in bas), None)


def _nature(signe: str | None, detail: str) -> str | None:
    if signe == "defi" or "défi" in detail.lower():
        return "defi"
    if signe in ("statut", "blocage"):
        return "refus"
    return None


def lire_cible(dossier: Path, replis: dict[str, str] | None = None) -> Cible:
    resume, chemin = _resume_de(dossier)
    if resume is None:
        note = f"{chemin} illisible" if chemin is not None else "aucun resume.json"
        return Cible(dossier.name, dossier, "absent", note=note, repli=(replis or {}).get(dossier.name))

    arret = resume.get("arret") if isinstance(resume.get("arret"), dict) else {}
    detail = str(arret.get("detail") or "")
    signe = str(arret["signe"]) if arret.get("signe") else None
    qualite = resume.get("qualite") if isinstance(resume.get("qualite"), dict) else {}
    verdict_qualite = str(qualite.get("verdict") or "").strip() or None
    pages = resume.get("pages") if isinstance(resume.get("pages"), dict) else {}
    faites = pages.get("faites")
    lignes = _lignes(qualite)

    if arret:
        classe = "bloque" if signe in SIGNES_DE_BLOCAGE else "defaut"
    elif (verdict_qualite or "").upper() == "BLOQUÉ":
        classe = "defaut"
    elif lignes > 0:
        classe = "reussi"
    else:
        classe = "defaut"

    return Cible(
        nom=dossier.name,
        dossier=dossier,
        classe=classe,
        pages=faites if isinstance(faites, int) and faites > 0 else 0,
        lignes=lignes,
        completude=_completude(qualite),
        qualite=verdict_qualite,
        cause=detail or None,
        nature=_nature(signe, detail),
        fournisseur=_fournisseur(resume, detail, str(arret.get("adresse") or "") or None),
        godmode=bool(resume.get("godmode")),
        repli=(replis or {}).get(dossier.name),
    )


def lire_lot(dossier: Path, replis: dict[str, str] | None = None) -> list[Cible]:
    cibles = [lire_cible(d, replis) for d in sorted(dossier.iterdir()) if d.is_dir()]
    if not cibles:
        raise ValueError(f"aucune cible dans {dossier}")
    return cibles


def taux(cibles: list[Cible]) -> float:
    return sum(1 for c in cibles if c.classe == "reussi") / len(cibles) if cibles else 0.0


def _cellule(valeur: Any) -> str:
    return "—" if valeur in (None, "") else str(valeur)


def rapport(cibles: list[Cible], dossier: Path, seuil: float | None = None) -> str:
    reussis = sum(1 for c in cibles if c.classe == "reussi")
    bloques = [c for c in cibles if c.classe == "bloque"]
    par_classe = {classe: sum(1 for c in cibles if c.classe == classe) for classe in CLASSES}
    lignes = [
        f"# Bilan d'objectif — {dossier.name}",
        "",
        f"Le {datetime.date.today().isoformat()} · {len(cibles)} cible(s) · seuil : "
        + (f"{seuil:.0%}" if seuil is not None else "aucun"),
        "",
        f"**Taux de réussite : {taux(cibles):.0%}** ({reussis}/{len(cibles)}) — "
        f"{par_classe['bloque']} bloquée(s), {par_classe['defaut']} défaut(s), {par_classe['absent']} absente(s).",
        "",
        "| cible | classe | pages | lignes | complétude | qualité | cause | fournisseur | repli |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for c in cibles:
        lignes.append(
            f"| {c.nom} | {c.classe} | {c.pages} | {c.lignes} | "
            f"{'—' if c.completude is None else f'{c.completude:.0%}'} | {_cellule(c.qualite)} | "
            f"{_cellule(c.cause)} | {_cellule(c.fournisseur)} | {_cellule(c.repli)} |"
        )

    sans_repli = [c for c in bloques if not c.repli]
    lignes += ["", "## Cibles bloquées sans route de repli"]
    if sans_repli:
        for c in sans_repli:
            fournisseur = f", {c.fournisseur}" if c.fournisseur else ""
            lignes.append(f"- **{c.nom}** ({c.nature or 'blocage'}{fournisseur}) : {c.cause or 'cause non lue'}")
    else:
        lignes.append("Aucune." if bloques else "Aucune cible bloquée.")

    if bloques:
        lignes += ["", "## Ce que dit le lot"]
        par_fournisseur: dict[str, int] = {}
        for c in bloques:
            cle = c.fournisseur or "sans fournisseur reconnu"
            par_fournisseur[cle] = par_fournisseur.get(cle, 0) + 1
        lignes.append(
            "Blocages par fournisseur : "
            + ", ".join(f"{nom} ×{n}" for nom, n in sorted(par_fournisseur.items(), key=lambda e: -e[1]))
        )
    if any(c.godmode for c in cibles):
        lignes += [
            "",
            "> Lot joué en `--godmode` : robots.txt, ligne d'autorisation, rythme et plafonds levés. Ce n'est pas la "
            "mesure de l'objectif (cibles autorisées, réglages normaux) : c'est un bilan de robustesse.",
        ]
    return "\n".join(lignes) + "\n"


def en_json(cibles: list[Cible], dossier: Path) -> dict[str, Any]:
    return {
        "lot": str(dossier),
        "cibles": len(cibles),
        "taux": round(taux(cibles), 4),
        "par_classe": {classe: sum(1 for c in cibles if c.classe == classe) for classe in CLASSES},
        "detail": [
            {
                "nom": c.nom,
                "classe": c.classe,
                "pages": c.pages,
                "lignes": c.lignes,
                "completude": c.completude,
                "qualite": c.qualite,
                "cause": c.cause,
                "nature": c.nature,
                "fournisseur": c.fournisseur,
                "godmode": c.godmode,
                "repli": c.repli,
                "note": c.note,
            }
            for c in cibles
        ],
    }


def _replis(chemin: Path | None) -> dict[str, str]:
    if chemin is None:
        return {}
    donnees = yaml.safe_load(chemin.read_text(encoding="utf-8")) or {}
    if not isinstance(donnees, dict):
        raise ValueError(f"{chemin} : un dictionnaire {{cible: route}} attendu")
    return {str(cle): str(valeur) for cle, valeur in donnees.items()}


def construire_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Bilan d'objectif d'un lot de récoltes (aucun réseau).")
    parser.add_argument("lot", type=Path, help="dossier avec un sous-dossier par cible")
    parser.add_argument("--seuil", type=float, default=None, help="taux minimal (0 à 1) ; échec en dessous")
    parser.add_argument("--repli", type=Path, default=None, help="YAML {cible: route de repli}")
    parser.add_argument("--exiger-replis", action="store_true", help="échouer si une cible bloquée n'a pas de repli")
    parser.add_argument("--sortie", type=Path, default=None, help="écrire le bilan ici (Markdown)")
    parser.add_argument("--json", action="store_true", help="sortir le bilan en JSON")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = construire_parser()
    args = parser.parse_args(argv)
    if not args.lot.is_dir():
        parser.error(f"{args.lot} n'est pas un dossier")
    if args.seuil is not None and not 0 <= args.seuil <= 1:
        parser.error("--seuil doit être entre 0 et 1")
    try:
        cibles = lire_lot(args.lot, _replis(args.repli))
    except (ValueError, OSError) as erreur:
        parser.error(str(erreur))
    if args.json:
        texte = json.dumps(en_json(cibles, args.lot), ensure_ascii=False, indent=2) + "\n"
    else:
        texte = rapport(cibles, args.lot, args.seuil)
    if args.sortie is not None:
        args.sortie.write_text(texte, encoding="utf-8")
        print(f"Bilan : {args.sortie}")
    else:
        print(texte, end="")

    echoue = False
    if args.seuil is not None and taux(cibles) < args.seuil:
        print(f"ÉCHEC : {taux(cibles):.0%} < {args.seuil:.0%}", file=sys.stderr)
        echoue = True
    if args.exiger_replis and any(c.classe == "bloque" and not c.repli for c in cibles):
        print("ÉCHEC : une cible bloquée n'a pas de route de repli", file=sys.stderr)
        echoue = True
    return 1 if echoue else 0


if __name__ == "__main__":
    raise SystemExit(main())
