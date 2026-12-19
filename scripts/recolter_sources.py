"""Lance plusieurs sources déclarées, avec ordre, budget et repli, puis recoupe ce qu'elles ont rendu.

    uv run python scripts/recolter_sources.py sources.yaml --sortie outputs/multi
    uv run python scripts/recolter_sources.py sources.yaml --a-blanc          # ordre et commandes, rien n'est lancé
    uv run python scripts/recolter_sources.py sources.yaml --premiere        # s'arrêter à la première source réussie
    uv run python scripts/recolter_sources.py sources.yaml --sortie outputs/multi --budget outputs/multi/budget.json

Chaque source porte une recette (`recette:`) et un hôte (`hote:`), déjà autorisés. Le plan est celui de
`wisp.multisource` (protection déclarée, coût, champs, plafond). Une source qui répond par un code non nul, ou qui
n'écrit pas de `items.jsonl`, est un échec : on passe à la suivante, sans insister. Les données des sources retenues
sont recoupées par `scripts/fusionner_sources.py` (accord, majorité, divergence, aucune valeur inventée).

`--budget CHEMIN.json` : le budget de volume (requêtes par hôte dans la fenêtre du plan) se garde d'une passe à
l'autre. Le fichier est relu au début (les événements encore dans la fenêtre, à l'horloge d'aujourd'hui ; absent = un
budget neuf) puis écrit à la fin (écriture atomique). Les plafonds, la fenêtre et la marge restent ceux du plan
d'aujourd'hui. Un fichier illisible n'est jamais ignoré en silence : message et code 1, rien n'est essayé. `--a-blanc`
ni ne lit ni n'écrit le budget (aucune requête).

`--commande` sert aux tests et aux installations : par défaut `python -m wisp.cli`. Aucun réseau n'est fait par ce
script lui-même : ce sont les récoltes qui en font, sous leur propre autorisation.
"""

from __future__ import annotations

import argparse
import json
import shlex
import subprocess
import sys
import time
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE / "scripts"))

import fusionner_sources as fusion  # noqa: E402

from wisp.multisource import (  # noqa: E402
    PlanSources,
    ResultatSource,
    charger,
    decrire,
    executer,
    sources_retenues,
)
from wisp.sources import (  # noqa: E402
    BudgetIllisible,
    BudgetVolume,
    charger_budget,
    sauver_budget,
    selectionner,
)

DELAI_S = 900.0


def budget_du_plan(plan: PlanSources) -> BudgetVolume:
    """Un budget neuf avec les plafonds, la fenêtre et la marge du plan, à l'horloge murale (les passes séparées
    partagent la même : jamais `time.monotonic`, qui repart à chaque démarrage)."""
    plafonds = {s.hote: s.plafond for s in plan.sources if s.plafond is not None}
    return BudgetVolume(plafonds, plan.fenetre_s, plan.marge, horloge=time.time)


def commande_de(commande: list[str], source, sortie: Path) -> list[str]:
    """La commande d'une source : `recolte lancer` sa recette, dans son dossier."""
    return [
        *commande,
        "recolte",
        "lancer",
        str(source.recette),
        "--sortie",
        str(sortie / source.nom),
        "--nom",
        source.nom,
    ]


def _passe(dossier: Path) -> Path | None:
    passes = sorted(dossier.glob("passe-*")) if dossier.is_dir() else []
    return max(passes, key=lambda p: p.stat().st_mtime) if passes else None


def _requetes(passe: Path | None) -> int:
    if passe is None:
        return 0
    resume = passe / "resume.json"
    if not resume.is_file():
        return 0
    try:
        pages = json.loads(resume.read_text(encoding="utf-8")).get("pages") or {}
        faites = pages.get("faites")
        return faites if isinstance(faites, int) and faites > 0 else 0
    except (OSError, ValueError):
        return 0


def _donnees(passe: Path | None) -> Path | None:
    if passe is None:
        return None
    fichier = passe / "items.jsonl"
    if fichier.is_file():
        return fichier
    autres = sorted(p for p in passe.glob("*.jsonl") if p.name != "nouveautes.jsonl")
    return autres[0] if autres else None


def lancer_reel(commande: list[str], sortie: Path):
    """Le lanceur d'une source : sous-processus `wisp recolte lancer`, puis lecture du `resume.json` et des données."""

    def lancer(source) -> ResultatSource:
        dossier = sortie / source.nom
        dossier.mkdir(parents=True, exist_ok=True)
        avant = {p.name for p in dossier.glob("passe-*")}
        appel = commande_de(commande, source, sortie)
        try:
            fini = subprocess.run(  # noqa: S603 — la commande est celle de l'utilisateur, arguments construits
                appel, capture_output=True, text=True, timeout=DELAI_S, check=False
            )
        except subprocess.TimeoutExpired:
            return ResultatSource(source.nom, 1, 0, None, f"délai de {DELAI_S:g} s dépassé")
        # La passe de CETTE récolte, jamais une passe d'avant restée dans le dossier.
        nouvelles = [p for p in dossier.glob("passe-*") if p.name not in avant]
        passe = max(nouvelles, key=lambda p: p.stat().st_mtime) if nouvelles else None
        donnees = _donnees(passe)
        if fini.returncode == 0 and donnees is not None:
            return ResultatSource(source.nom, 0, _requetes(passe), donnees, "")
        fin = [ligne for ligne in (fini.stderr or fini.stdout or "").splitlines() if ligne.strip()]
        message = fin[-1][:200] if fin else f"code {fini.returncode}"
        return ResultatSource(source.nom, fini.returncode, _requetes(passe), None, message)

    return lancer


def _ordonne(plan: PlanSources):
    par_nom = {s.nom: s for s in plan.sources}
    return [par_nom[candidat.nom] for candidat in selectionner((s.candidate() for s in plan.sources), plan.champs)]


def executer_plan(
    plan: PlanSources,
    commande: list[str],
    sortie: Path,
    *,
    premiere: bool = False,
    budget: BudgetVolume | None = None,
) -> int:
    """Le plan complet : essais, puis fusion des sources retenues. Rend le code de sortie.

    `budget` : le budget de volume des sources (celui du fichier `--budget`, ou un neuf du plan) ; `None` : un
    budget neuf du plan, gardé en mémoire seulement.
    """
    donnees: dict[str, Path] = {}
    lancer_une = lancer_reel(commande, sortie)

    def lancer(source) -> ResultatSource:
        resultat = lancer_une(source)
        if resultat.donnees is not None:
            donnees[source.nom] = resultat.donnees
        return resultat

    bilan = executer(plan, lancer, budget=budget, toutes=not premiere)
    for ligne in decrire(bilan):
        print(ligne)
    if not bilan.retenues:
        return 1
    retenues = sources_retenues(plan, bilan)
    if len(retenues) < 2:
        print(f"Une seule source retenue ({retenues[0].nom}) : rien à recouper.")
        return 0
    try:
        sources = fusion.lire_sources([f"{s.nom}={donnees[s.nom]}" for s in retenues])
        fusions = fusion.fusionner(sources, plan.cle)
    except fusion.SourceIllisible as erreur:
        print(f"Fusion impossible : {erreur}", file=sys.stderr)
        return 1
    dossier_fusion = sortie / "fusion"
    dossier_fusion.mkdir(parents=True, exist_ok=True)
    (dossier_fusion / "fusion.jsonl").write_text(
        "".join(json.dumps(fusion.ligne_de(f, sources, plan.cle), ensure_ascii=False) + "\n" for f in fusions),
        encoding="utf-8",
    )
    texte = fusion.rapport(fusions, sources)
    (dossier_fusion / "divergences.md").write_text(texte, encoding="utf-8")
    print(texte, end="")
    return 0


def construire_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Récolte plusieurs sources d'un plan, avec budget, repli et recoupement."
    )
    parser.add_argument("plan", type=Path, help="YAML du plan de sources")
    parser.add_argument("--sortie", type=Path, required=True, help="dossier des récoltes et de la fusion")
    parser.add_argument("--premiere", action="store_true", help="s'arrêter à la première source réussie")
    parser.add_argument("--a-blanc", action="store_true", help="afficher l'ordre et les commandes, ne rien lancer")
    parser.add_argument(
        "--budget",
        type=Path,
        metavar="FICHIER.json",
        help="garder le budget de volume d'une passe à l'autre dans ce fichier JSON (relu au début, écrit à la fin)",
    )
    parser.add_argument(
        "--commande",
        default=f"{shlex.quote(sys.executable)} -m wisp.cli",
        help="commande wisp (défaut : python -m wisp.cli)",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = construire_parser()
    args = parser.parse_args(argv)
    try:
        plan = charger(args.plan)
    except (OSError, ValueError) as erreur:
        parser.error(str(erreur))
    commande = shlex.split(args.commande)
    if args.a_blanc:
        for source in _ordonne(plan):
            print(" ".join(commande_de(commande, source, args.sortie)))
        return 0
    if args.budget is None:
        return executer_plan(plan, commande, args.sortie, premiere=args.premiere)
    budget = budget_du_plan(plan)
    try:
        repris = charger_budget(args.budget, budget)
    except BudgetIllisible as erreur:
        print(f"Budget illisible : {erreur}", file=sys.stderr)
        return 1
    if repris:
        print(f"Budget relu : {repris} événement(s) encore dans la fenêtre.")
    code = 1
    try:
        code = executer_plan(plan, commande, args.sortie, premiere=args.premiere, budget=budget)
    finally:
        try:
            sauver_budget(args.budget, budget)
        except OSError as erreur:
            print(f"Budget non écrit : {erreur}", file=sys.stderr)
            code = code or 1
    return code


if __name__ == "__main__":
    raise SystemExit(main())
