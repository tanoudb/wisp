"""Consolidation C5 : les générations de Wisp à budget identique (protocole : `docs/ia/objectifs-et-metriques-v5.md`).

    uv run python scripts/generations_banc.py geler            # entraîne, écrit `docs/essais/gel-c5-<date>.json` (à commiter avant la suite)
    uv run python scripts/generations_banc.py mesurer --graine 701-704
    uv run python scripts/generations_banc.py mesurer --graine 705-708
    uv run python scripts/generations_banc.py rapport          # écrit `docs/essais/generations-<date>.md` (jamais retouché à la main)

Un JSON par graine sous `outputs/essais/`. Aucun réseau. Outils de mesure : `scripts/_c3_commun.py`.
"""

# ruff: noqa: E501

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import _c3_commun as c  # noqa: E402

from wisp.ia.ablations import Hasard, RegleFixe, RegleMemoire, rejouer  # noqa: E402
from wisp.ia.banc import generer_hotes_apres_gel  # noqa: E402
from wisp.ia.bandit import BanditReference  # noqa: E402
from wisp.ia.calibration import CHEMIN_TABLE, charger  # noqa: E402
from wisp.ia.collecte import collecter  # noqa: E402
from wisp.ia.contexte import GROUPES, ContexteV1  # noqa: E402
from wisp.ia.decision import decision_deterministe  # noqa: E402
from wisp.ia.jeux import echantillons_cran  # noqa: E402
from wisp.memoire.producteur import commit_de_wisp  # noqa: E402
from wisp.memoire.schema import CRANS  # noqa: E402

DATE = c.DATE  # `WISP_DATE_MESURE` : une mesure refaite écrit dans de nouveaux fichiers (voir `_c3_commun`)
GRAINES = tuple(range(701, 709))
HOTES_TEST = (1000, 60)  # (premier, nombre)
ETIQUETTE_ENTRAINEMENT = "entrainement-c5"
PAGES, EPSILON, REDESCENTE = 40, 0.15, 0.2
JOURS_ENTRAINEMENT, JOURS_EVALUATION = range(0, 3), range(3, 6)
FAMILLES = c.FAMILLES
GEL = c.RACINE / "docs" / "essais" / f"gel-c5-{DATE}.json"
RAPPORT = c.RACINE / "docs" / "essais" / f"generations-{DATE}.md"
MODELES = c.SORTIE / "modeles-c5"
MONDES = {"standard": 0.0, "redescente": REDESCENTE}
CHAINE = ("http", "navigateur", "auto-regles", "auto-memoire", "auto-bandit")
REPERES = ("hasard", "oracle")
GENERATIONS = (*CHAINE, *REPERES)
CLES = (
    "pages", "recoltees", "requetes", "secondes", "secondes_ecoulees", "rec_complete", "regret_complete", "depart_suffisant",
    "n_unique", "n_se_valent", "n_compte_peu", "n_compte",
)  # fmt: skip
# Graines et hôtes déjà lus par les mesures précédentes : on n'y touche jamais.
GRAINES_LUES = [(1, 5), (11, 25), (75, 104), (101, 105), (201, 205), (301, 305), (401, 405), (501, 505), (601, 608)]
HOTES_LUS = [(0, 194), (210, 264), (305, 364), (400, 459), (500, 649)]


def controler() -> None:
    assert min(GRAINES) > 700, "graines au-delà de 700 seulement"
    assert not any(a <= g <= b for g in GRAINES for a, b in GRAINES_LUES)
    debut, n = HOTES_TEST
    assert debut > 649 and not any(a <= h <= b for h in range(debut, debut + n) for a, b in HOTES_LUS)


# ── Les décideurs des générations ──────────────────────────────────────────────────────────────────────────────
class Fixe:
    """Un moteur qui n'a qu'un cran (Wisp HTTP, Wisp navigateur) : part toujours de ce cran ; la montée est coupée à part."""

    version = "1"

    def __init__(self, cran: str) -> None:
        self.nom, self._cran = f"fixe-{cran}", cran

    def decider(self, point, contexte, possibles, faits=None, *, exploration_permise=False):
        if point != "cran" or self._cran not in possibles:
            return None
        return decision_deterministe("cran", self._cran, possibles, {}, politique=self.nom, version_politique="1")


def faire_hasard(g: int) -> Hasard:
    """Le témoin « hasard » = la génération de la ligne de commande (`--generation hasard`) : le cran et le rythme sont
    tirés au hasard ; le retrait d'identité ne l'est pas (il n'existe qu'en récolte partagée, que le produit refuse
    avec l'exploration) : les règles fixes s'y appliquent."""
    return Hasard(g, points=("cran", "rythme"))


def faire_oracle():
    """Le départ qui rapporte le plus (valeur sans bruit, `valeur_depart`), à égalité le moins cher."""
    cal = charger()

    def oracle(hote, type_page, jour, possibles):
        s = CRANS.index(hote.regles_au_jour(jour).regles[type_page])
        return max(possibles, key=lambda k: (c.valeur_depart(CRANS.index(k), s, cal, "complete"), -CRANS.index(k)))

    return oracle


def politiques(m: dict[str, BanditReference], g: int, monde: str) -> dict[str, tuple[object, dict]]:
    """Nom → (décideur, réglages du rejeu). Mêmes pour tous : mêmes hôtes, mêmes jours, mêmes pages."""
    p: dict[str, tuple[object, dict]] = {
        "http": (Fixe("rapide"), {"montee": False}),
        "navigateur": (Fixe("navigateur"), {"montee": False}),
        "auto-regles": (RegleFixe(), {}),
        "auto-memoire": (RegleMemoire(), {}),
        "auto-bandit": (m["complet"], {}),
        "hasard": (faire_hasard(g), {}),
        "oracle": (None, {"oracle": faire_oracle()}),
    }
    # Diagnostics ajoutés après la première lecture (hors protocole) : où le bandit gagne-t-il, sur le cran ou ailleurs ?
    complet = m["complet"]
    p["diag-bandit-cran-seul"] = (c.Mixte("cran_bandit_seul", cran=complet), {})
    p["diag-memoire-cran-bandit-reste"] = (
        c.Mixte("cran_memoire_reste_bandit", cran=RegleMemoire(), rythme=complet, retrait=complet),
        {},
    )
    p["diag-oracle-cran-bandit-reste"] = (
        c.Mixte("oracle_cran_reste_bandit", rythme=complet, retrait=complet),
        {"oracle": faire_oracle()},
    )
    for f in FAMILLES:
        p[f"bandit-absente-{f}"] = (m[f"absente_{f}"], {})
        p[f"bandit-controle-{f}"] = (m[f"controle_{f}"], {})
    if monde == "redescente":
        p["bandit-redescente"] = (m["redescente"], {})
    return p


# ── Entraînement (déterministe) et gel ─────────────────────────────────────────────────────────────────────────
def entrainer(g: int) -> dict[str, BanditReference]:
    hotes150 = generer_hotes_apres_gel(ETIQUETTE_ENTRAINEMENT, 150, premier=0)
    hotes60 = hotes150[:60]
    t60 = collecter(hotes60, JOURS_ENTRAINEMENT, pages=PAGES, epsilon=EPSILON, graine=g)
    t150 = collecter(hotes150, JOURS_ENTRAINEMENT, pages=PAGES, epsilon=EPSILON, graine=g)
    tred = collecter(hotes60, JOURS_ENTRAINEMENT, pages=PAGES, epsilon=EPSILON, graine=g, redescente=REDESCENTE)
    tous = tuple(GROUPES)
    m = {
        "complet": c._entrainer_sur(t60.episodes, t60.decisions, tous, g),
        "redescente": c._entrainer_sur(tred.episodes, tred.decisions, tous, g),
    }
    famille_de = {h.nom: h.famille for h in hotes150}
    for fam in FAMILLES:
        eps = [e for e in t150.episodes if famille_de[e.hote] != fam]
        decs = [x for x in t150.decisions if famille_de[x.hote] != fam]
        m[f"absente_{fam}"] = c._entrainer_sur(eps, decs, tous, g)
        n_cran = len(echantillons_cran(eps, ContexteV1()))
        m[f"controle_{fam}"] = c._entrainer_sur(
            t150.episodes, t150.decisions, tous, g, garder=n_cran, nom_sous_echantillon=f"c5-controle-{fam}"
        )
    return m


def modeles_de(g: int) -> dict[str, BanditReference]:
    chemin = MODELES / f"{g}.json"
    if chemin.is_file():
        return {k: BanditReference.de_dict(v) for k, v in json.loads(chemin.read_text(encoding="utf-8")).items()}
    m = entrainer(g)
    chemin.parent.mkdir(parents=True, exist_ok=True)
    chemin.write_text(json.dumps({k: v.en_dict() for k, v in m.items()}), encoding="utf-8")
    return m


def lire_gel() -> dict:
    if not GEL.is_file():
        raise SystemExit("Pas de gel : `geler` d'abord, puis le commiter, avant de tirer les hôtes de test.")
    gel = json.loads(GEL.read_text(encoding="utf-8"))
    if c.empreinte_commune(gel["poids"]) != gel["empreinte_commune"]:
        raise SystemExit("Le fichier de gel a été modifié : l'empreinte commune ne correspond plus aux poids.")
    return gel


def geler(_args) -> int:
    if GEL.exists():
        print(f"Le gel existe déjà ({GEL}) : il ne se refait pas.")
        return 2
    controler()
    poids = {}
    for g in GRAINES:
        t = time.time()
        poids[str(g)] = c.empreintes(modeles_de(g))
        print(f"graine {g} : {len(poids[str(g)])} modèles ({time.time() - t:.0f} s)")
    gel = {
        "date": DATE, "commit": commit_de_wisp(), "graines": list(GRAINES), "epsilon": EPSILON, "pages": PAGES,
        "redescente": REDESCENTE, "entrainement": f"hôtes 0 à 149 de « {ETIQUETTE_ENTRAINEMENT} » (60 pour le bandit complet), jours 0 à 2",
        "hotes_test": {"premier": HOTES_TEST[0], "nombre": HOTES_TEST[1], "jours": [JOURS_EVALUATION.start, JOURS_EVALUATION.stop - 1]},
        "table_de_calibration_sha256": "sha256:" + hashlib.sha256(CHEMIN_TABLE.read_bytes()).hexdigest(),
        "poids": poids, "empreinte_commune": c.empreinte_commune(poids),
    }  # fmt: skip
    GEL.write_text(json.dumps(gel, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"gel écrit : {GEL}\nempreinte commune : {gel['empreinte_commune']}")
    return 0


# ── La mesure ──────────────────────────────────────────────────────────────────────────────────────────────────
def _graines(texte: str | None) -> list[int]:
    if not texte:
        return list(GRAINES)
    debut, _, fin = texte.partition("-")
    voulues = range(int(debut), int(fin or debut) + 1)
    hors = [g for g in voulues if g not in GRAINES]
    if hors:
        raise SystemExit(f"graines hors de {GRAINES[0]}-{GRAINES[-1]} : {hors}")
    return list(voulues)


def mesurer(args) -> int:
    gel = lire_gel()
    controler()
    hotes = generer_hotes_apres_gel(gel["empreinte_commune"], HOTES_TEST[1], premier=HOTES_TEST[0])
    for g in _graines(args.graine):
        t0 = time.time()
        m = modeles_de(g)
        if c.empreintes(m) != gel["poids"][str(g)]:
            raise SystemExit(
                f"graine {g} : les poids ne sont pas ceux du gel : le modèle évalué n'est pas le modèle gelé."
            )
        sortie = {"graine": g, "commit": commit_de_wisp(), "hotes": [h.nom for h in hotes],
                  "familles": {h.nom: h.famille for h in hotes}, "mondes": {}}  # fmt: skip
        for monde, p_desc in MONDES.items():
            blocs, resume = {}, {}
            for nom, (decideur, reglages) in politiques(m, g, monde).items():
                r = rejouer(hotes, JOURS_EVALUATION, decideur, pages=PAGES, graine=g, redescente=p_desc, **reglages)
                brut = c.blocs_de(r.passes, hotes)
                blocs[nom] = {h: {k: v.get(k, 0.0) for k in CLES} for h, v in brut.items()}
                resume[nom] = {"j": r.valeur_j, "recolte": r.taux_recolte}
            sortie["mondes"][monde] = {"blocs": blocs, "resume": resume}
        sortie["duree_s"] = time.time() - t0
        chemin = c.ecrire_json(f"c5-{g}.json", sortie)
        std = sortie["mondes"]["standard"]["resume"]
        print(
            f"graine {g} : {time.time() - t0:.0f} s ; J standard : bandit {std['auto-bandit']['j']:.5f}, mémoire {std['auto-memoire']['j']:.5f}, "
            f"règles {std['auto-regles']['j']:.5f}, oracle {std['oracle']['j']:.5f} → {chemin}"
        )
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sous = parser.add_subparsers(dest="commande", required=True)
    sous.add_parser("geler").set_defaults(fonction=geler)
    mes = sous.add_parser("mesurer")
    mes.add_argument("--graine", help="a-b (défaut : toutes)")
    mes.set_defaults(fonction=mesurer)
    args = parser.parse_args(argv)
    return args.fonction(args)


if __name__ == "__main__":
    raise SystemExit(main())
