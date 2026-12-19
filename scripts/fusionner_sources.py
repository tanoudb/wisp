"""Fusionne plusieurs sources de la même donnée : accord, majorité, valeur unique, divergence, absent.

    uv run python scripts/fusionner_sources.py --source a=sortie/a/items.jsonl --source b=sortie/b/items.jsonl
    uv run python scripts/fusionner_sources.py --source site-a=outputs/a --source site-b=outputs/b --cle lien \\
        --sortie outputs/fusion
    uv run python scripts/fusionner_sources.py --source a=a/items.jsonl --source b=b/items.jsonl \\
        --apparier regles.yaml --prefixe apparie --sortie outputs/fusion

Chaque source est un fichier JSONL ou un dossier de récolte (il cherche `items.jsonl`, puis `passe-*/items.jsonl`).
Le recoupement est celui de `wisp.sources.recouper_entites` : deux textes sont les mêmes à la casse et aux espaces près,
les nombres se comparent comme des nombres, une majorité doit être unique et stricte, une divergence ne remplit
**jamais** la valeur (elle est dite, avec les valeurs de chaque source). Aucun réseau.

Avec `--apparier REGLES.yaml`, les sources n'ont pas de clé commune : il faut exactement deux sources. Le YAML est celui
de `scripts/apparier_sources.py` (même lecture partagée, `wisp.appariement.lire_config` : seuil, avance, blocage,
`regles:`). Les lignes de la 1re source sont appariées à celles de la 2e par `wisp.appariement.apparier` ; chaque paire
retenue reçoit une clé commune générée (`--prefixe`, défaut `apparie`, puis son rang : `apparie-0001`…), chaque ligne
sans paire (douteuse comprise) reçoit sa propre clé et reste seule, puis toutes passent à `recouper_entites` comme
aujourd'hui. Un doute n'est jamais apparié : il est dit dans `divergences.md` et dans `doutes.jsonl`.
`--echec-sur-doute` donne le code 1 s'il existe un doute. Sans `--apparier`, rien ne change.

Sorties : `fusion.jsonl` (une ligne par entité, `_statuts` et `_sources` en métadonnées), `divergences.md`, et
`doutes.jsonl` seulement avec `--apparier`.
Code de sortie : 0 (même avec des divergences, qui sont un résultat), 1 avec `--echec-sur-divergence` s'il y en a ou
`--echec-sur-doute` s'il existe un doute, 2 pour un usage faux.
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

from wisp.appariement import (  # noqa: E402
    Appariement,
    AppariementInvalide,
    Config,
    apparier,
    lire_config,
)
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


def _identifiants(source: Source) -> dict[str, dict[str, Any]]:
    """Chaque ligne nommée par sa position dans la source : `<source>:<n>` (1 à N)."""
    return {f"{source.nom}:{rang}": ligne for rang, ligne in enumerate(source.lignes, start=1)}


def apparier_les_sources(
    sources: list[Source], config: Config, cle: str, prefixe: str
) -> tuple[list[Source], Appariement]:
    """Apparie les deux sources par leurs champs, écrit une clé générée sur chaque ligne, puis rend les sources.

    Une paire retenue reçoit une clé commune ; une ligne sans paire (douteuse comprise) reçoit sa propre clé et reste
    seule. Aucune clé n'est devinée : le préfixe et le rang la donnent (`<prefixe>-NNNN`, largeur au moins 4).
    """
    gauche, droite = sources
    gauche_id = _identifiants(gauche)
    droite_id = _identifiants(droite)
    resultat = apparier(
        gauche_id,
        droite_id,
        config.regles,
        seuil=config.seuil,
        avance=config.avance,
        blocage=config.blocage,
    )
    total = len(resultat.paires) + len(resultat.gauche_sans_paire) + len(resultat.droite_sans_paire)
    largeur = max(4, len(str(total)))
    cles_g: dict[str, str] = {}
    cles_d: dict[str, str] = {}
    rang = 0
    for paire in resultat.paires:
        rang += 1
        cle_generee = f"{prefixe}-{rang:0{largeur}d}"
        cles_g[paire.gauche] = cle_generee
        cles_d[paire.droite] = cle_generee
    for ident in resultat.gauche_sans_paire:
        rang += 1
        cles_g[ident] = f"{prefixe}-{rang:0{largeur}d}"
    for ident in resultat.droite_sans_paire:
        rang += 1
        cles_d[ident] = f"{prefixe}-{rang:0{largeur}d}"
    nouvelles = [
        Source(gauche.nom, gauche.chemin, tuple({**ligne, cle: cles_g[ident]} for ident, ligne in gauche_id.items())),
        Source(droite.nom, droite.chemin, tuple({**ligne, cle: cles_d[ident]} for ident, ligne in droite_id.items())),
    ]
    return nouvelles, resultat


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


def _score_lisible(valeur: float) -> str:
    return f"{valeur:.3f}".replace(".", ",")


def rapport(fusions: list[Fusion], sources: list[Source], appariement: Appariement | None = None) -> str:
    compte = _compte(fusions)
    avec_divergence = [fusion for fusion in fusions if fusion.divergences]
    lignes = [
        "# Fusion de sources",
        "",
    ]
    if appariement is not None and len(sources) == 2:
        lignes += [
            f"{len(appariement.paires)} paire(s) appariée(s) · {len(appariement.doutes)} doute(s) · "
            f"{len(appariement.gauche_sans_paire)} ligne(s) de {sources[0].nom} sans paire · "
            f"{len(appariement.droite_sans_paire)} ligne(s) de {sources[1].nom} sans paire",
            "",
        ]
    lignes += [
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
    if appariement is not None and len(sources) == 2:
        if appariement.doutes:
            lignes += ["", "## Doutes (jamais appariés)", ""]
            for doute in appariement.doutes:
                lignes.append(
                    f"- `{doute.gauche}` ↔ `{doute.droite}` (score {_score_lisible(doute.score)}) : {doute.raison}"
                )
        if appariement.gauche_sans_paire or appariement.droite_sans_paire:
            lignes += ["", "## Lignes sans paire (gardées seules)", ""]
            for source, identifiants in (
                (sources[0], appariement.gauche_sans_paire),
                (sources[1], appariement.droite_sans_paire),
            ):
                if identifiants:
                    lignes.append(
                        f"- {source.nom} : {len(identifiants)} ligne(s) sans paire — "
                        + ", ".join(f"`{ident}`" for ident in identifiants)
                    )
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
    parser.add_argument(
        "--apparier",
        type=Path,
        default=None,
        metavar="REGLES.yaml",
        help="apparie les lignes de deux sources sans clé commune (YAML : seuil, avance, blocage, regles)",
    )
    parser.add_argument(
        "--prefixe",
        default="apparie",
        help="préfixe des clés générées avec --apparier (défaut : apparie ; clé = prefixe-NNNN)",
    )
    parser.add_argument("--echec-sur-doute", action="store_true", help="avec --apparier : code 1 s'il existe un doute")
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
    if args.apparier is not None:
        if len(paires) != 2:
            parser.error(f"--apparier demande exactement deux sources (reçu {len(paires)})")
        if not args.prefixe.strip():
            parser.error("--prefixe ne peut pas être vide")
    elif args.echec_sur_doute:
        parser.error("--echec-sur-doute demande --apparier")
    if len(paires) < 2:
        parser.error("au moins deux sources (--source NOM=CHEMIN, ou --sources fichier.yaml)")
    try:
        sources = lire_sources(paires)
        appariement: Appariement | None = None
        if args.apparier is not None:
            config = lire_config(args.apparier)
            sources, appariement = apparier_les_sources(sources, config, args.cle, args.prefixe.strip())
        fusions = fusionner(sources, args.cle)
    except (SourceIllisible, AppariementInvalide) as erreur:
        parser.error(str(erreur))
    args.sortie.mkdir(parents=True, exist_ok=True)
    (args.sortie / "fusion.jsonl").write_text(
        "".join(json.dumps(ligne_de(f, sources, args.cle), ensure_ascii=False) + "\n" for f in fusions),
        encoding="utf-8",
    )
    if appariement is not None:
        (args.sortie / "doutes.jsonl").write_text(
            "".join(
                json.dumps(
                    {"gauche": d.gauche, "droite": d.droite, "score": round(d.score, 6), "raison": d.raison},
                    ensure_ascii=False,
                )
                + "\n"
                for d in appariement.doutes
            ),
            encoding="utf-8",
        )
    texte = rapport(fusions, sources, appariement)
    (args.sortie / "divergences.md").write_text(texte, encoding="utf-8")
    print(texte, end="")
    if args.echec_sur_doute and appariement is not None and appariement.doutes:
        return 1
    if args.echec_sur_divergence and any(fusion.divergences for fusion in fusions):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
