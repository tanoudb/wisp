"""Écrit `docs/essais/generations-<date>.md` depuis les JSON de `generations_banc.py mesurer` (jamais retouché à la main).

    uv run python scripts/generations_rapport.py

Les verdicts suivent la règle écrite d'avance (`docs/ia/objectifs-et-metriques-v5.md`) : gain mesurable si l'IC 95 % de
l'écart apparié de J est entièrement au-dessus de 0.
"""

# ruff: noqa: E501

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import _c3_commun as c  # noqa: E402
import generations_banc as gb  # noqa: E402

NOMS = {
    "http": "Wisp HTTP",
    "navigateur": "Wisp navigateur",
    "auto-regles": "Auto, règles fixes",
    "auto-memoire": "Auto, mémoire",
    "auto-bandit": "Auto, bandit",
    "hasard": "Politique aléatoire",
    "oracle": "Oracle exact",
}
SELECTEURS = {
    n: f"`--generation {n}`" for n in ("http", "navigateur", "auto-regles", "auto-memoire", "auto-bandit", "hasard")
}
SELECTEURS["oracle"] = "(théorique, hors de Wisp)"


def charger_resultats() -> list[dict]:
    chemins = [c.SORTIE / f"c5-{g}.json" for g in gb.GRAINES]
    manquants = [str(p) for p in chemins if not p.is_file()]
    if manquants:
        raise SystemExit(f"résultats manquants : {manquants}")
    return [json.loads(p.read_text(encoding="utf-8")) for p in chemins]


def fusion(resultats: list[dict], monde: str, politique: str, hotes: set[str] | None = None) -> dict:
    blocs = c.fusionner([r["mondes"][monde]["blocs"][politique] for r in resultats])
    return {h: v for h, v in blocs.items() if hotes is None or h in hotes}


def iv(t: tuple[float, float, float], d: int = 5, pct: bool = False) -> str:
    f = (lambda x: f"{100 * x:.{d}f} %") if pct else (lambda x: f"{x:.{d}f}")
    return f"{f(t[0])} [{f(t[1])} ; {f(t[2])}]".replace(".", ",")


def diagnostics(res, monde: str) -> list[str]:
    """Hors protocole : le bandit décide aussi du rythme et du retrait ; l'oracle, lui, ne décide que du cran."""
    noms = {
        "auto-memoire": "Auto, mémoire",
        "diag-bandit-cran-seul": "Cran du bandit, rythme et retrait par règles",
        "diag-memoire-cran-bandit-reste": "Cran par règles de mémoire, rythme et retrait du bandit",
        "auto-bandit": "Auto, bandit (complet)",
        "diag-oracle-cran-bandit-reste": "Cran de l'oracle, rythme et retrait du bandit",
    }
    lignes = [
        "| Variante | Exactitude | Coût des requêtes (s par page) | Temps écoulé (s par page) | Récompense J |",
        "|---|---|---|---|---|",
    ]
    for k, nom in noms.items():
        b = fusion(res, monde, k)
        lignes.append(
            f"| {nom} | {iv(c.rapport_somme(b, 'recoltees'), 4, True)} | {iv(c.rapport_somme(b, 'secondes'), 4)} | {iv(c.rapport_somme(b, 'secondes_ecoulees'), 4)} | {iv(c.rapport_somme(b, 'rec_complete'))} |"
        )
    lignes += ["", "| Écart de J | Valeur | Verdict |", "|---|---|---|"]
    paires = (
        ("diag-bandit-cran-seul", "auto-memoire", "le cran du bandit, seul, contre Auto mémoire"),
        (
            "diag-memoire-cran-bandit-reste",
            "auto-memoire",
            "le rythme et le retrait du bandit, seuls, contre Auto mémoire",
        ),
        (
            "auto-bandit",
            "diag-memoire-cran-bandit-reste",
            "le cran du bandit contre celui des règles de mémoire (rythme et retrait du bandit)",
        ),
        (
            "diag-oracle-cran-bandit-reste",
            "auto-bandit",
            "ce qui reste à gagner sur le cran (oracle de cran contre bandit)",
        ),
    )
    for a, b, texte in paires:
        e = c.ecart_somme(fusion(res, monde, a), fusion(res, monde, b), "rec_complete")
        lignes.append(f"| {texte} | {iv(e)} | {verdict(e)} |")
    return lignes


def verdict(ecart: tuple[float, float, float]) -> str:
    if ecart[1] > 0:
        return "gain mesurable"
    if ecart[2] < 0:
        return "perte mesurable"
    return "non démontré"


def tableau_principal(res, monde: str, hotes: set[str] | None = None) -> list[str]:
    lignes = [
        "| Génération | Réglage | Exactitude | Requêtes par page | Coût des requêtes (s simulées par page) | Temps écoulé (s simulées par page) | Récompense J | Regret contre l'oracle | Processeur | Mémoire vive |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for g in gb.GENERATIONS:
        b = fusion(res, monde, g, hotes)
        lignes.append(
            f"| {NOMS[g]} | {SELECTEURS[g]} | {iv(c.rapport_somme(b, 'recoltees'), 4, True)} | {iv(c.rapport_somme(b, 'requetes'), 4)} "
            f"| {iv(c.rapport_somme(b, 'secondes'), 4)} | {iv(c.rapport_somme(b, 'secondes_ecoulees'), 4)} | {iv(c.rapport_somme(b, 'rec_complete'))} | {iv(c.rapport_somme(b, 'regret_complete'))} "
            "| non mesuré ici | non mesuré ici |"
        )
    return lignes


def chaine(res, monde: str) -> tuple[list[str], list[str]]:
    """Le tableau des écarts apparentés et la liste des verdicts (pour comparer les mondes)."""
    lignes = [
        "| Génération contre la précédente | Écart de J | Écart d'exactitude | Écart de requêtes par page | Verdict |",
        "|---|---|---|---|---|",
    ]
    verdicts = []
    paires = [(CHAINE_PREC, g) for g, CHAINE_PREC in zip(gb.CHAINE[1:], gb.CHAINE[:-1], strict=True)]
    paires += [("hasard", "auto-bandit"), ("auto-bandit", "oracle"), ("auto-regles", "hasard")]
    for prec, g in paires:
        a, b = fusion(res, monde, g), fusion(res, monde, prec)
        dj = c.ecart_somme(a, b, "rec_complete")
        de = c.ecart_somme(a, b, "recoltees")
        dr = c.ecart_somme(a, b, "requetes")
        v = verdict(dj)
        etiquette = f"{NOMS[g]} − {NOMS[prec]}"
        if (prec, g) in paires[:4]:
            verdicts.append((g, v))
        lignes.append(f"| {etiquette} | {iv(dj)} | {iv(de, 4, True)} | {iv(dr, 4)} | {v} |")
    return lignes, verdicts


def generalisation(res, monde: str, familles: dict[str, str]) -> list[str]:
    lignes = [
        "| Famille absente de l'entraînement | Hôtes | J Auto règles | J Auto mémoire | J bandit (famille absente) | J bandit témoin (toutes familles) | J oracle | Bandit absent − mémoire | Bandit absent − témoin | Bandit absent − règles |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for f in c.FAMILLES:
        hotes = {h for h, fam in familles.items() if fam == f}
        r, m, o = (
            fusion(res, monde, "auto-regles", hotes),
            fusion(res, monde, "auto-memoire", hotes),
            fusion(res, monde, "oracle", hotes),
        )
        ba, bc = fusion(res, monde, f"bandit-absente-{f}", hotes), fusion(res, monde, f"bandit-controle-{f}", hotes)
        lignes.append(
            f"| {f} | {len(hotes)} | {iv(c.rapport_somme(r, 'rec_complete'))} | {iv(c.rapport_somme(m, 'rec_complete'))} "
            f"| {iv(c.rapport_somme(ba, 'rec_complete'))} | {iv(c.rapport_somme(bc, 'rec_complete'))} | {iv(c.rapport_somme(o, 'rec_complete'))} "
            f"| {iv(c.ecart_somme(ba, m, 'rec_complete'))} → {verdict(c.ecart_somme(ba, m, 'rec_complete'))} "
            f"| {iv(c.ecart_somme(ba, bc, 'rec_complete'))} → {verdict(c.ecart_somme(ba, bc, 'rec_complete'))} "
            f"| {iv(c.ecart_somme(ba, r, 'rec_complete'))} → {verdict(c.ecart_somme(ba, r, 'rec_complete'))} |"
        )
    return lignes


def part_sans_choix(res, monde: str) -> str:
    b = fusion(res, monde, "auto-regles")
    pages = sum(v["pages"] for v in b.values())
    part = {k: sum(v[f"n_{k}"] for v in b.values()) / pages for k in ("unique", "se_valent", "compte_peu", "compte")}
    return (
        f"{100 * part['unique']:.1f} % sans choix de cran (un seul départ permis), {100 * part['se_valent']:.1f} % où les départs se "
        f"valent, {100 * part['compte_peu']:.1f} % où le choix compte peu, {100 * part['compte']:.1f} % où il compte (enjeu ≥ 0,005)"
    ).replace(".", ",")


def main() -> int:
    res = charger_resultats()
    gel = gb.lire_gel()
    familles = res[0]["familles"]
    nombre = {f: sum(1 for x in familles.values() if x == f) for f in c.FAMILLES}
    l1, v1 = chaine(res, "standard")
    l2, v2 = chaine(res, "redescente")
    changent = [g for (g, a), (_, b) in zip(v1, v2, strict=True) if a != b]
    blocs_red = fusion(res, "redescente", "bandit-redescente")
    mem_red = fusion(res, "redescente", "auto-memoire")
    reg_red = fusion(res, "redescente", "auto-regles")
    br_m = c.ecart_somme(blocs_red, mem_red, "rec_complete")
    br_r = c.ecart_somme(blocs_red, reg_red, "rec_complete")
    br_c = c.ecart_somme(blocs_red, fusion(res, "redescente", "auto-bandit"), "rec_complete")
    sortie = [
        "# Comparaison des générations de Wisp à budget identique (consolidation C5)",
        "",
        "> Écrit par `scripts/generations_rapport.py` : ne pas retoucher à la main. Protocole écrit d'avance : "
        "`docs/ia/objectifs-et-metriques-v5.md`.",
        "",
        "## Ce qui a été mesuré",
        "",
        f"- Simulateur calibré (table versionnée, sha256 `{gel['table_de_calibration_sha256'][7:19]}…`), fournisseur tiré indépendamment de la famille.",
        f"- Budget identique : {gb.HOTES_TEST[1]} hôtes jamais vus (n° {gb.HOTES_TEST[0]} à {gb.HOTES_TEST[0] + gb.HOTES_TEST[1] - 1}, tirés depuis l'empreinte du gel `{gel['empreinte_commune'][7:19]}…`), "
        f"jours 3 à 5, {gb.PAGES} pages par passe et par hôte, {len(gb.GRAINES)} graines ({gb.GRAINES[0]} à {gb.GRAINES[-1]}), sans exploration. "
        f"Familles : {nombre['legere']} légères, {nombre['standard']} standard, {nombre['lourde']} lourdes.",
        "- Intervalles : IC 95 % par bootstrap par hôte (2 000 tirages), les graines regroupées par hôte ; les écarts sont appariés par hôte.",
        "- Récompense J = 1 si la page est récoltée, moins 0,01 par requête et 0,001 par seconde. Regret : écart au départ de l'oracle exact.",
        "- Le simulateur ne connaît ni le processeur ni la mémoire vive : « non mesuré ici » ; le banc du labo les mesurera.",
        "",
        "## 1. Les sept générations (jeu de référence, niveau qui ne redescend jamais)",
        "",
        *tableau_principal(res, "standard"),
        "",
        "### Gain de chaque génération sur la précédente",
        "",
        *l1,
        "",
        f"Part des pages selon l'enjeu du choix de départ (Auto règles fixes) : {part_sans_choix(res, 'standard')}.",
        "",
        "## 2. Généralisation",
        "",
        "**Hôtes jamais vus** : tout le jeu ci-dessus (aucun hôte de test n'a servi à entraîner le bandit).",
        "",
        "**Famille de règles absente** : le bandit évalué sur la famille f n'a vu aucun hôte de f à l'entraînement ; le témoin a vu "
        "autant d'exemples, de toutes les familles. J, sur les seuls hôtes de f.",
        "",
        *generalisation(res, "standard", familles),
        "",
        "## 3. Jeu de plus : le niveau peut redescendre pendant une passe",
        "",
        f"Avant chaque page, le niveau atteint retombe au cran le plus bas avec la probabilité {str(gb.REDESCENTE).replace('.', ',')} (flux à part). Mêmes hôtes, "
        "mêmes graines, mêmes modèles. Les jeux de C1 à C9 ne sont pas touchés.",
        "",
        f"Part des pages selon l'enjeu du choix de départ (Auto règles fixes) : {part_sans_choix(res, 'redescente')}.",
        "",
        *tableau_principal(res, "redescente"),
        "",
        *l2,
        "",
        f"Bandit entraîné dans ce monde (`bandit-redescente`) : J {iv(c.rapport_somme(blocs_red, 'rec_complete'))} ; contre Auto mémoire {iv(br_m)} → {verdict(br_m)} ; "
        f"contre Auto règles fixes {iv(br_r)} → {verdict(br_r)} ; contre le bandit entraîné dans le monde de référence {iv(br_c)} → {verdict(br_c)}.",
        "",
        "**Généralisation, même jeu :**",
        "",
        *generalisation(res, "redescente", familles),
        "",
        "**Les conclusions changent-elles ?** "
        + (
            "Oui, pour : " + ", ".join(NOMS[g] for g in changent) + " (verdict différent entre les deux jeux)."
            if changent
            else "Non : les quatre verdicts de la chaîne sont les mêmes dans les deux jeux."
        ),
        "",
        "## 4. Diagnostic, ajouté après la première lecture (hors protocole, à lire comme tel)",
        "",
        "Le bandit décide du cran, du rythme et du retrait ; l'oracle (comme Auto mémoire) ne décide que du cran. Pour savoir où "
        "le bandit gagne, on remplace un point à la fois (mêmes hôtes, mêmes graines).",
        "",
        "**Jeu de référence :**",
        "",
        *diagnostics(res, "standard"),
        "",
        "**Jeu où le niveau redescend :**",
        "",
        *diagnostics(res, "redescente"),
        "",
        "## Limites",
        "",
        "- L'« oracle exact » est l'oracle du **cran de départ** : il ne décide ni du rythme ni du retrait. Un bandit qui apprend "
        "le rythme peut donc l'égaler ou le dépasser en J sans mieux choisir le cran (section 4).",
        "- Tout est mesuré sur un simulateur dont les coûts sont calibrés sur le banc du labo et l'essai réel du client, mais dont les "
        "hôtes, les familles de règles et le niveau de protection sont **inventés** : aucun site réel, aucun vrai navigateur ici.",
        "- Processeur et mémoire vive : non mesurés (le banc du labo, avec un vrai Chrome, doit les donner).",
        "- Les passes d'une génération à l'autre ne jouent pas la même suite de pages : l'écart apparié est par hôte, pas par page, "
        "et la différence entre l'oracle et une génération peut être légèrement négative par le seul hasard du tirage des pages.",
        "- Wisp HTTP et Wisp navigateur sont modélisés comme un moteur sans montée (un seul cran, aucune reprise) ; la récolte HTTP d'une "
        "page qui exige un navigateur échoue, celle d'un navigateur coûte plus cher que nécessaire.",
        "- Le hasard tire aussi le rythme et le retrait (comme l'exploration à 1 du réglage `hasard`) ; l'oracle ne décide que du cran.",
        "- Le jeu où le niveau redescend est un jeu de plus, choisi (probabilité 0,2) avant la mesure ; ce n'est pas un modèle d'un site réel.",
        "",
    ]
    gb.RAPPORT.write_text("\n".join(sortie), encoding="utf-8")
    print(f"rapport écrit : {gb.RAPPORT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
