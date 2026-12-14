"""Banc du régime rapide (protocole `docs/ia/objectifs-et-metriques-v6.md`) : vitesse et défis/403, avant/après.

Mesure, pour **un** plafond par défaut non mesuré, les deux chiffres que la conduite exige (`docs/regles.md`) :
la vitesse (pages par seconde, secondes par page) et le taux de défis / de 403 (défis et 403 divisés par les
pages demandées). Le témoin (`temoin`) est mesuré avec les plafonds d'aujourd'hui ; `plafond N` rejoue le même
jeu avec le seul changement du plafond N, appliqué dans le processus (aucun fichier touché par la mesure).

    uv run python scripts/mesure_regime_rapide.py temoin
    uv run python scripts/mesure_regime_rapide.py plafond 1
    uv run python scripts/mesure_regime_rapide.py rapport

Le jeu est écrit d'avance et ne change pas d'un bras à l'autre :

- **60 hôtes** `hote-1200.localhost` à `hote-1259.localhost`, tirés sur l'empreinte du gel C5
  (`generer_hotes_apres_gel`, fournisseur indépendant) — C5 a lu jusqu'à 1059 ;
- **3 jours** (le changement de règle des hôtes tombe au jour 3 : les trois jours mesurés gardent la règle du
  jour 0, la même pour les deux bras) ;
- **40 pages par passe et par hôte**, tirées par les **graines 801 à 808** (un huitième des hôtes par graine),
  parmi les pages que l'hôte peut rendre sans refus permanent (`navigateur-identite` écarté : un visiteur pas
  encore connu y resterait en 403 quel que soit le plafond) ;
- **appariement par hôte** (jamais par page), **bootstrap par hôte** (2 000 tirages, graine 20261213), verdict
  écrit d'avance dans le protocole v6.

Le faux site du banc (`tests/site_factice.py`, structure `catalogue`) sert chaque page ; ses hôtes simulés
portent les règles (`wisp.ia.banc`). Aucun site réel, aucune donnée inventée, aucun CAPTCHA contourné, aucun
compte réel : les hôtes et les pages sont ceux du banc.

Ce que la mesure note, page par page (journal du faux site) : la réponse servie (statut), si la page n'était
qu'une coquille JavaScript (**défi** : un cran plus lourd doit la rendre), un **403**, ou une limite (429, 401,
5xx : dite à part, hors du verdict). La vitesse est la durée réelle de la passe par page demandée.
"""

from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import importlib
import json
import os
import random
import statistics
import sys
import time
from pathlib import Path
from typing import Any

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(RACINE / "tests"))  # `outils_navigateurs`, `site_factice` : le banc des tests

from outils_navigateurs import poser_cache_navigateurs  # noqa: E402

# ── Le jeu, écrit d'avance (protocole v6, § « Budget identique ») ──────────────────────────────────────────────
HOTES_TEST = (1200, 1259)
NOMBRE_HOTES = 60
JOURS = 3
PAGES_PAR_PASSE = 40
GRAINES = tuple(range(801, 809))
GEL = RACINE / "docs" / "essais" / "gel-c5-2026-12-03.json"  # l'empreinte des hôtes du jeu (C5)
GRAINE_BOOTSTRAP = 20261213
TIRAGES_BOOTSTRAP = 2_000
SEUIL_POINTS = 1.0  # « n'augmente pas de plus de 1 point » (défis, 403, exactitude), protocole v6
DATE = dt.date.today().isoformat()
SORTIE = RACINE / "outputs" / "regime-rapide" / DATE
RAPPORT = RACINE / "docs" / "essais" / f"regime-rapide-{DATE}.md"

# ── Les plafonds mesurés (protocole v6, § « Les sept plafonds ») ──────────────────────────────────────────────
# Numéro → (nom, module.attribut, valeur d'aujourd'hui, valeur mesurée). Les plafonds 3, 6 et 7 ne sont pas des
# constantes (fenêtre de Chrome gardée, escalade muette, pose aveugle) : mesurés par une carte à part.
PLAFONDS: dict[int, tuple[str, str, int, int]] = {
    1: ("concurrence par transport", "wisp.fabrique.CONCURRENCE_AUTO", 6, 12),
    4: ("lecture d'avance", "wisp.parcours.LECTURE_AVANCE_MAX", 4, 8),
    5: ("sitemap", "wisp.parcours.SITEMAP_FACTEUR_PAGES", 10, 20),
}
PLAFOND_API = 2  # fiches M9 en parallèle : `api.lire_pages(workers=…)`, `api.TRAVAUX_DEFAUT` 4 → 8

ELEMENTS_RC = 80  # fiches et zones du faux site (`rc_elements`) : 40 catégories, de quoi 40 pages par hôte
PAR_PAGE_RC = 2  # éléments par catégorie et par page de liste


def empreinte_du_gel() -> str:
    """L'empreinte du gel C5 : elle tire les hôtes de test (aucun hôte n'est écrit à la main)."""
    gel = json.loads(GEL.read_text(encoding="utf-8"))
    empreinte = gel["empreinte_commune"]
    if not empreinte:
        raise SystemExit(f"Gel sans empreinte : {GEL}")
    return empreinte


def hotes_du_jeu(premier: int = HOTES_TEST[0], nombre: int = NOMBRE_HOTES) -> list[Any]:
    """Les hôtes de test 1200 à 1259, tirés depuis l'empreinte du gel (fournisseur indépendant)."""
    from wisp.ia.banc import generer_hotes_apres_gel

    return generer_hotes_apres_gel(empreinte_du_gel(), nombre, premier=premier, fournisseur="independant")


def pages_de_l_hote(hote: Any, rang: int) -> list[tuple[str, str]]:
    """Les 40 pages d'une passe sur cet hôte : (type de page, chemin), tirées par la graine du jeu.

    La structure du faux site est le catalogue : une page de liste, 40 catégories, 80 fiches, 80 zones. Le jeu
    ne prend que les pages que l'hôte rend **en HTTP simple** (règle `rapide` du jour 0) : une coquille
    JavaScript ou un refus d'identité coûte une page de navigateur (interaction humaine, ~12 s) que les plafonds
    mesurés (1, 4, 5) ne changent pas, et un refus d'identité arrête la passe. Les deux taux de refus restent
    mesurés par les 403 et les limites du jeu. La page de liste vient en premier : une passe commence par une
    liste, comme une récolte ordinaire.
    """
    regles = hote.regles_au_jour(0).regles
    candidates = [("liste", "/rc/liste?page=1", regles["liste"])]
    candidates += [("categorie", f"/rc/cat/{n}", regles["categorie"]) for n in range(1, ELEMENTS_RC // PAR_PAGE_RC + 1)]
    candidates += [("fiche", f"/rc/fiche/{n}", regles["fiche"]) for n in range(1, ELEMENTS_RC + 1)]
    candidates += [("zone", f"/rc/zone/{n}", regles["zone"]) for n in range(1, ELEMENTS_RC + 1)]
    candidates = [(type_page, chemin) for type_page, chemin, regle in candidates if regle == "rapide"]
    if len(candidates) < PAGES_PAR_PASSE:
        raise SystemExit(f"Hôte {hote.nom} : {len(candidates)} pages en HTTP simple (40 attendues)")
    graine = GRAINES[rang % len(GRAINES)]
    rng = random.Random(f"regime-rapide:{graine}:{hote.nom}")
    liste, autres = candidates[0], candidates[1:]
    rng.shuffle(autres)
    return [liste, *autres[: PAGES_PAR_PASSE - 1]]


def recette_du_jeu(hote: Any, port: int, pages: list[tuple[str, str]]) -> str:
    """La recette d'une passe sur un hôte : ses 40 pages en `depart`, rythme libre, aucune découverte."""
    racine = f"http://{hote.nom}:{port}"
    departs = ",\n    ".join(f"{{url: '{racine}{chemin}', type: {type_page}}}" for type_page, chemin in pages)
    return f"""recette: 1
nom: regime-rapide-{hote.nom.split(".")[0]}
hotes: [{hote.nom}]
depart: [
    {departs}
  ]
rythme: libre
pages:
  liste:
    url: '^/rc/liste\\?page=\\d+$'
    requis: ".lien"
  categorie:
    url: '^/rc/cat/\\d+$'
    requis: ".lien"
  fiche:
    url: '^/rc/fiche/\\d+$'
    requis: ".annonce"
  zone:
    url: '^/rc/zone/\\d+$'
    requis: ".annonce"
"""


class SiteMesure:
    """Le faux site du banc, avec le journal de ce qu'il a servi (hôte, chemin, statut, coquille)."""

    def __init__(self, hotes: list[Any], port: int = 0) -> None:
        from site_factice import SiteFactice  # tests/ : le faux site du banc

        self.journal: list[dict[str, Any]] = []
        journal = self.journal

        class Mesure(SiteFactice):  # type: ignore[misc]
            def _repondre_rc_simule(self, sim, chemin, requete, entetes_requete):  # noqa: ANN001, ANN202
                reponse = super()._repondre_rc_simule(sim, chemin, requete, entetes_requete)
                statut, _genre, corps, _entetes = reponse
                journal.append(
                    {
                        "hote": sim.nom,
                        "chemin": chemin,
                        "statut": int(statut),
                        "coquille": 'id="racine"' in corps,  # page écrite par JavaScript : un cran plus lourd
                        "instant": time.monotonic(),
                    }
                )
                return reponse

        self._site = Mesure(
            hotes_simules=hotes,
            rc_structure="catalogue",
            rc_elements=ELEMENTS_RC,
            rc_par_page=PAR_PAGE_RC,
            port=port,
        )
        self._site.demarrer()

    @property
    def port(self) -> int:
        return self._site.port

    def avancer_jour(self, n: int = 1) -> None:
        self._site.avancer_jour(n)

    def fermer(self) -> None:
        self._site.arreter()

    def __enter__(self) -> SiteMesure:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.fermer()


@contextlib.contextmanager
def plafond_change(numero: int | None):
    """Applique le seul changement du plafond `numero` (aucun autre réglage ne bouge) ; rendu à la sortie."""
    changees: list[tuple[Any, str, Any]] = []
    if numero is not None:
        if numero not in PLAFONDS:
            raise SystemExit(f"Plafond {numero} : mesuré par une autre carte (voir PLAFONDS)")
        _nom, cible, aujourdhui, demain = PLAFONDS[numero]
        module_nom, attribut = cible.rsplit(".", 1)
        module = importlib.import_module(module_nom)
        actuelle = getattr(module, attribut)
        if actuelle != aujourdhui:
            raise SystemExit(f"{cible} vaut {actuelle} et non {aujourdhui} : le protocole (v6) ne décrit plus le code")
        setattr(module, attribut, demain)
        changees.append((module, attribut, actuelle))
    try:
        yield
    finally:
        for module, attribut, actuelle in changees:
            setattr(module, attribut, actuelle)


def mesurer(
    numero: int | None, dossier: Path, premier: int = HOTES_TEST[0], nombre: int = NOMBRE_HOTES, jours: int = JOURS
) -> dict:
    """Une passe de mesure complète : 60 hôtes × 3 jours × 40 pages, avec ou sans le plafond `numero`."""
    poser_cache_navigateurs()
    from wisp import cli

    hotes = hotes_du_jeu(premier, nombre)
    dossier.mkdir(parents=True, exist_ok=True)
    recettes = dossier / "recettes"
    recettes.mkdir(exist_ok=True)
    sorties = dossier / "passes"
    sorties.mkdir(exist_ok=True)
    variables = {
        "WISP_OUTPUTS": str(dossier / "sorties"),
        "WISP_MEMOIRE": str(dossier / "memoire"),
        "WISP_CACHE_ROBOTS": str(dossier / "robots"),
    }
    anciennes = {nom: os.environ.get(nom) for nom in variables}
    os.environ.update(variables)
    resultats: list[dict[str, Any]] = []
    debout = time.monotonic()
    try:
        with plafond_change(numero) as _change, SiteMesure(hotes) as site:
            pages_par_hote = {h.nom: pages_de_l_hote(h, rang) for rang, h in enumerate(hotes)}
            for h in hotes:
                (recettes / f"{h.nom}.yaml").write_text(recette_du_jeu(h, site.port, pages_par_hote[h.nom]), "utf-8")
            for jour in range(jours):
                if jour:
                    site.avancer_jour()
                for rang, h in enumerate(hotes):
                    recette = recettes / f"{h.nom}.yaml"
                    sortie = sorties / f"j{jour}-{h.nom}"
                    debut = time.monotonic()
                    avant = len(site.journal)
                    code = cli.main(
                        [
                            "recolte",
                            "lancer",
                            str(recette),
                            "--moteur",
                            "auto",
                            "--pages-max",
                            str(PAGES_PAR_PASSE),
                            "--sortie",
                            str(sortie),
                        ]
                    )
                    duree = time.monotonic() - debut
                    tranche = site.journal[avant:]
                    resultats.append(_bilan(h.nom, jour, code, duree, tranche, sortie, pages_par_hote[h.nom]))
                    dernier = resultats[-1]
                    print(
                        f"  jour {jour} · hôte {rang + 1}/{len(hotes)} · {dernier['demandees']} pages · "
                        f"{dernier['duree_s']:.1f} s · {dernier['refus_403']} 403 · {dernier['limites']} limites · "
                        f"crans {','.join(dernier['crans']) or '—'} · total {time.monotonic() - debout:.0f} s",
                        flush=True,
                    )
    finally:
        for nom, valeur in anciennes.items():
            if valeur is None:
                os.environ.pop(nom, None)
            else:
                os.environ[nom] = valeur
    return {
        "date": DATE,
        "plafond": numero,
        "nom": (PLAFONDS[numero][0] if numero is not None else "témoin (plafonds d'aujourd'hui)"),
        "changement": (
            {"cible": PLAFONDS[numero][1], "aujourdhui": PLAFONDS[numero][2], "demain": PLAFONDS[numero][3]}
            if numero is not None
            else None
        ),
        "hotes": [h.nom for h in hotes],
        "jours": jours,
        "pages_par_passe": PAGES_PAR_PASSE,
        "graines": list(GRAINES),
        "duree_s": round(time.monotonic() - debout, 1),
        "passes": resultats,
        "par_hote": agreger(resultats, [h.nom for h in hotes]),
    }


def _bilan(
    hote: str,
    jour: int,
    code: int,
    duree: float,
    tranche: list[dict[str, Any]],
    sortie: Path,
    pages: list[tuple[str, str]],
) -> dict[str, Any]:
    """Ce qu'une passe a donné : durée, pages demandées, défis, 403, limites, exactitude, cran atteint."""
    attendues = {chemin for _type, chemin in pages}
    contenues = {e["chemin"] for e in tranche if e["statut"] == 200 and not e["coquille"]}
    demandees = {e["chemin"] for e in tranche}
    crans: list[str] = []
    for resume in sorted(sortie.glob("passe-*/resume.json")):
        donnees = json.loads(resume.read_text(encoding="utf-8"))
        cran = (donnees.get("escalade") or {}).get("niveau_atteint")
        if cran and cran not in crans:
            crans.append(cran)
    return {
        "hote": hote,
        "jour": jour,
        "code": code,
        "duree_s": round(duree, 3),
        "demandees": len(demandees),
        "requetes": len(tranche),
        "defis": sum(1 for e in tranche if e["coquille"]),
        "refus_403": sum(1 for e in tranche if e["statut"] == 403),
        "limites": sum(1 for e in tranche if e["statut"] in (429, 503, 401)),
        "contenues": len(contenues & attendues),
        "attendues": len(attendues),
        "crans": crans,
    }


def agreger(passes: list[dict[str, Any]], hotes: list[str]) -> list[dict[str, Any]]:
    """Par hôte : vitesse (pages/s), secondes par page, taux de défis et de 403, exactitude (3 jours confondus)."""
    par_hote = []
    for hote in hotes:
        siennes = [p for p in passes if p["hote"] == hote]
        duree = sum(p["duree_s"] for p in siennes)
        pages = sum(p["demandees"] for p in siennes)
        demandees = sum(p["requetes"] for p in siennes)
        attendues = sum(p["attendues"] for p in siennes)
        par_hote.append(
            {
                "hote": hote,
                "duree_s": round(duree, 3),
                "pages": pages,
                "vitesse": round(pages / duree, 4) if duree else 0.0,
                "secondes_par_page": round(duree / pages, 4) if pages else 0.0,
                "defis": sum(p["defis"] for p in siennes),
                "refus_403": sum(p["refus_403"] for p in siennes),
                "limites": sum(p["limites"] for p in siennes),
                "taux_defis": round(100 * sum(p["defis"] for p in siennes) / demandees, 3) if demandees else 0.0,
                "taux_403": round(100 * sum(p["refus_403"] for p in siennes) / demandees, 3) if demandees else 0.0,
                "exactitude": round(100 * sum(p["contenues"] for p in siennes) / attendues, 3) if attendues else 0.0,
                "crans": sorted({cran for p in siennes for cran in p["crans"]}),
            }
        )
    return par_hote


def _moyenne_ic(valeurs: list[float]) -> dict[str, float]:
    """La moyenne et son IC 95 % par bootstrap sur les hôtes (2 000 tirages, graine fixée)."""
    rng = random.Random(GRAINE_BOOTSTRAP)
    n = len(valeurs)
    moyennes = []
    for _ in range(TIRAGES_BOOTSTRAP):
        moyennes.append(sum(valeurs[rng.randrange(n)] for _ in range(n)) / n)
    moyennes.sort()
    return {
        "moyenne": round(statistics.fmean(valeurs), 4) if valeurs else 0.0,
        "bas": round(moyennes[int(0.025 * TIRAGES_BOOTSTRAP)], 4),
        "haut": round(moyennes[int(0.975 * TIRAGES_BOOTSTRAP) - 1], 4),
        "n": n,
    }


def verdict(temoin: dict, changement: dict) -> dict[str, Any]:
    """Le verdict écrit d'avance (protocole v6, § « Règle de verdict ») : gardé, annulé ou non démontré.

    « Gain » : l'IC 95 % de l'écart apparié de la vitesse est entièrement au-dessus de 0. « Sans perte » : les
    taux de défis et de 403 ne montent pas de plus de 1 point, et l'exactitude ne perd pas plus de 1 point (IC
    95 % de l'écart). « Gardé » : gain ET sans perte. « Annulé » : la vitesse baisse (IC entièrement
    au-dessous de 0) ou une perte est démontrée (IC entièrement au-dessus de 1 point). Sinon « non démontré » :
    le plafond reste à aujourd'hui.
    """
    temoin_hote = {h["hote"]: h for h in temoin["par_hote"]}
    change_hote = {h["hote"]: h for h in changement["par_hote"]}
    communs = [nom for nom in temoin_hote if nom in change_hote]
    if not communs:
        raise SystemExit("Aucun hôte commun aux deux bras : rien à apparier")
    ecarts = {
        "vitesse": [change_hote[h]["vitesse"] - temoin_hote[h]["vitesse"] for h in communs],
        "defis": [change_hote[h]["taux_defis"] - temoin_hote[h]["taux_defis"] for h in communs],
        "refus_403": [change_hote[h]["taux_403"] - temoin_hote[h]["taux_403"] for h in communs],
        "exactitude": [change_hote[h]["exactitude"] - temoin_hote[h]["exactitude"] for h in communs],
    }
    ic = {nom: _moyenne_ic(valeurs) for nom, valeurs in ecarts.items()}
    gain = ic["vitesse"]["bas"] > 0
    sans_perte = (
        ic["defis"]["haut"] <= SEUIL_POINTS
        and ic["refus_403"]["haut"] <= SEUIL_POINTS
        and ic["exactitude"]["bas"] >= -SEUIL_POINTS
    )
    perdue = (
        ic["defis"]["bas"] > SEUIL_POINTS
        or ic["refus_403"]["bas"] > SEUIL_POINTS
        or ic["exactitude"]["haut"] < -SEUIL_POINTS
    )
    if gain and sans_perte:
        juge = "gardé"
    elif perdue or ic["vitesse"]["haut"] < 0:
        juge = "annulé"
    else:
        juge = "non démontré"
    return {"ic": ic, "gain": gain, "sans_perte": sans_perte, "perdue": perdue, "verdict": juge}


def chemin(nom: str) -> Path:
    return SORTIE / f"{nom}.json"


def charger(nom: str) -> dict:
    fichier = chemin(nom)
    if not fichier.is_file():
        raise SystemExit(f"Aucune mesure « {nom} » : lance `temoin` d'abord ({fichier})")
    return json.loads(fichier.read_text(encoding="utf-8"))


def ecrire(donnees: dict, nom: str) -> Path:
    fichier = chemin(nom)
    fichier.parent.mkdir(parents=True, exist_ok=True)
    fichier.write_text(json.dumps(donnees, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return fichier


def commande_temoin(args: argparse.Namespace) -> int:
    donnees = mesurer(None, SORTIE / "temoin", args.premier, args.nombre, args.jours)
    fichier = ecrire(donnees, "temoin")
    print(f"Témoin écrit : {fichier} ({donnees['duree_s']} s)")
    _resumer(donnees)
    return 0


def commande_plafond(args: argparse.Namespace) -> int:
    if args.plafond not in PLAFONDS:
        raise SystemExit(f"Plafond {args.plafond} : mesuré par une autre carte (voir PLAFONDS)")
    donnees = mesurer(args.plafond, SORTIE / f"plafond-{args.plafond}", args.premier, args.nombre, args.jours)
    donnees["temoin"] = "temoin"
    fichier = ecrire(donnees, f"plafond-{args.plafond}")
    print(f"Plafond {args.plafond} écrit : {fichier} ({donnees['duree_s']} s)")
    _resumer(donnees)
    return 0


def _resumer(donnees: dict) -> None:
    par_hote = donnees["par_hote"]
    vitesse = [h["vitesse"] for h in par_hote]
    par_page = [h["secondes_par_page"] for h in par_hote]
    print(
        f"  vitesse : médiane {statistics.median(vitesse):.2f} pages/s · "
        f"secondes par page médiane {statistics.median(par_page):.3f} · "
        f"p95 {sorted(par_page)[int(0.95 * len(par_page)) - 1]:.3f}"
    )
    print(
        f"  défis {statistics.fmean([h['taux_defis'] for h in par_hote]):.2f} % · "
        f"403 {statistics.fmean([h['taux_403'] for h in par_hote]):.2f} % · "
        f"limites {statistics.fmean([h['limites'] for h in par_hote]):.1f}/hôte · "
        f"exactitude {statistics.fmean([h['exactitude'] for h in par_hote]):.1f} %"
    )


def _ligne_hote(hote: dict) -> str:
    return (
        f"| {hote['hote']} | {hote['pages']} | {hote['vitesse']:.2f} | {hote['secondes_par_page']:.3f} | "
        f"{hote['defis']} | {hote['refus_403']} | {hote['limites']} | {hote['taux_403']:.2f} % | "
        f"{hote['exactitude']:.1f} % | {','.join(hote['crans']) or '—'} |"
    )


def commande_rapport(args: argparse.Namespace) -> int:
    temoin = charger("temoin")
    lignes = [
        f"# Régime rapide — mesures du {DATE}",
        "",
        "Mesure du banc `scripts/mesure_regime_rapide.py`, protocole écrit d'avance",
        "(`docs/ia/objectifs-et-metriques-v6.md`), conduit par `docs/regles.md` (« Conduite / régime rapide »).",
        "",
        "## Jeu (écrit d'avance, le même pour tous les bras)",
        "",
        "- **60 hôtes de test** `hote-1200.localhost` à `hote-1259.localhost`, tirés sur l'empreinte du gel C5",
        f"  (`{GEL.relative_to(RACINE)}`, `generer_hotes_apres_gel`, fournisseur indépendant).",
        f"- **{JOURS} jours**, **{PAGES_PAR_PASSE} pages par passe et par hôte**, pages tirées par les graines",
        f"  {GRAINES[0]} à {GRAINES[-1]} (un huitième des hôtes par graine), **appariement par hôte**,",
        f"  IC 95 % par bootstrap (2 000 tirages, graine {GRAINE_BOOTSTRAP}).",
        "- **Pages mesurées** : celles que l'hôte rend en HTTP simple (règle `rapide` du jour 0) — 41 pages au moins",
        "  par hôte (`rc_elements` 80, catalogue). Une coquille JavaScript et un refus d'identité coûtent une page de",
        "  navigateur (interaction humaine, ~12 s) que les plafonds 1, 4 et 5 ne changent pas ; un refus d'identité",
        "  arrête en plus la passe. Ces pages-là restent hors du jeu, et les taux de 403 et de limites, eux, sont",
        "  mesurés (`bannir_apres` 30 pages par visiteur, `limite_par_fenetre` 4 ou 6 par 10 s).",
        "- **Témoin** : les plafonds d'aujourd'hui, aucun changement. **Changement** : le seul plafond du bras,",
        "  appliqué dans le processus de la mesure (aucun fichier touché par la mesure ; le code ne change qu'après",
        "  le verdict).",
        "- Mémoire des sites active et isolée par bras (aucune passe n'apprend d'un autre bras), robots.txt ignoré",
        "  (le défaut), moteur `auto`, aucun site réel, aucun CAPTCHA, aucun compte.",
        "",
        "## Résultats",
        "",
        "| plafond | changement | vitesse (pages/s) | secondes/page | défis | 403 | limites | exactitude | verdict |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    mesures = {}
    for numero in sorted(PLAFONDS):
        fichier = chemin(f"plafond-{numero}")
        if not fichier.is_file():
            lignes.append(f"| {numero} | {PLAFONDS[numero][0]} | — | — | — | — | — | — | non mesuré |")
            continue
        donnees = json.loads(fichier.read_text(encoding="utf-8"))
        juge = verdict(temoin, donnees)
        donnees["verdict"] = juge
        ecrire(donnees, f"plafond-{numero}")
        mesures[numero] = donnees
        _nom, cible, aujourdhui, demain = PLAFONDS[numero]
        vitesse = [h["vitesse"] for h in donnees["par_hote"]]
        par_page = [h["secondes_par_page"] for h in donnees["par_hote"]]
        lignes.append(
            f"| {numero} | {cible} {aujourdhui} → {demain} | "
            f"{statistics.median(vitesse):.2f} | {statistics.median(par_page):.3f} | "
            f"{statistics.fmean([h['taux_defis'] for h in donnees['par_hote']]):.2f} % | "
            f"{statistics.fmean([h['taux_403'] for h in donnees['par_hote']]):.2f} % | "
            f"{statistics.fmean([h['limites'] for h in donnees['par_hote']]):.1f} | "
            f"{statistics.fmean([h['exactitude'] for h in donnees['par_hote']]):.1f} % | "
            f"**{juge['verdict']}** |"
        )
    par_hote = temoin["par_hote"]
    lignes += [
        "",
        "## Témoin (plafonds d'aujourd'hui)",
        "",
        f"- {len(temoin['passes'])} passes ({len(temoin['hotes'])} hôtes × {temoin['jours']} jours) en "
        f"{temoin['duree_s']} s.",
        f"- Vitesse médiane {statistics.median([h['vitesse'] for h in par_hote]):.2f} pages/s ; secondes par page "
        f"médiane {statistics.median([h['secondes_par_page'] for h in par_hote]):.3f} ; "
        f"p95 {sorted(h['secondes_par_page'] for h in par_hote)[int(0.95 * len(par_hote)) - 1]:.3f}.",
        f"- Défis {statistics.fmean([h['taux_defis'] for h in par_hote]):.2f} % ; "
        f"403 {statistics.fmean([h['taux_403'] for h in par_hote]):.2f} % ; "
        f"limites {statistics.fmean([h['limites'] for h in par_hote]):.1f} par hôte ; "
        f"exactitude {statistics.fmean([h['exactitude'] for h in par_hote]):.1f} %.",
        "",
        "## Détail par plafond",
        "",
    ]
    for numero in sorted(mesures):
        donnees = mesures[numero]
        juge = donnees["verdict"]
        _nom, cible, aujourdhui, demain = PLAFONDS[numero]
        lignes += [
            f"### Plafond {numero} — {cible} {aujourdhui} → {demain}",
            "",
            f"- Écart de vitesse (changement − témoin) : {juge['ic']['vitesse']['moyenne']:+.3f} pages/s, "
            f"IC 95 % [{juge['ic']['vitesse']['bas']:+.3f} ; {juge['ic']['vitesse']['haut']:+.3f}], "
            f"{juge['ic']['vitesse']['n']} hôtes appariés.",
            f"- Écart de défis : {juge['ic']['defis']['moyenne']:+.3f} point "
            f"[{juge['ic']['defis']['bas']:+.3f} ; {juge['ic']['defis']['haut']:+.3f}] ; "
            f"403 : {juge['ic']['refus_403']['moyenne']:+.3f} point "
            f"[{juge['ic']['refus_403']['bas']:+.3f} ; {juge['ic']['refus_403']['haut']:+.3f}] ; "
            f"exactitude : {juge['ic']['exactitude']['moyenne']:+.3f} point "
            f"[{juge['ic']['exactitude']['bas']:+.3f} ; {juge['ic']['exactitude']['haut']:+.3f}].",
            f"- Verdict : **{juge['verdict']}** (gain : {juge['gain']} ; sans perte : {juge['sans_perte']} ;",
            f"  perte démontrée : {juge['perdue']}). Durée du bras : {donnees['duree_s']} s.",
            "- Suite : "
            + (
                "le plafond passe à demain et le changement est commité."
                if juge["verdict"] == "gardé"
                else "le plafond reste à aujourd'hui ; aucun changement de code."
            ),
            "",
            "| hôte | pages | pages/s | s/page | défis | 403 | limites | taux 403 | exactitude | crans |",
            "|---|---|---|---|---|---|---|---|---|---|",
            *(_ligne_hote(h) for h in donnees["par_hote"]),
            "",
        ]
    arretes = [p for p in temoin["passes"] if p["demandees"] < temoin["pages_par_passe"]]
    completes = [p for p in temoin["passes"] if p["demandees"] >= temoin["pages_par_passe"]]
    lignes += [
        "## Résolution et limites de la mesure",
        "",
        f"- **Passes arrêtées avant leurs 40 pages** (témoin) : {len(arretes)} sur {len(temoin['passes'])}",
        f"  (médiane {statistics.median([p['demandees'] for p in arretes]):.0f} pages lues) — un hôte banni au 30ᵉ",
        "  page (403 `bannissement`), et surtout les hôtes qui limitent à 4 ou 6 requêtes par 10 s : le moteur lit",
        "  6 pages à la fois, prend des 429 en rafale, et la sentinelle arrête la passe. C'est le comportement",
        "  d'aujourd'hui, pas un réglage du banc : il compte dans la vitesse et dans l'exactitude des deux bras.",
        "- **Résolution du banc** : une passe complète dure "
        + (
            f"{min(p['duree_s'] for p in completes):.2f} à {max(p['duree_s'] for p in completes):.2f} s"
            if completes
            else "—"
        )
        + " sur ce faux site local (40 pages) ;",
        "  le coût fixe d'une passe et le bruit de l'ordonnanceur y pèsent autant que la différence cherchée.",
        "  L'écart de vitesse mesure donc la capacité du faux site local (le nombre de connexions qu'il tient),",
        "  pas la latence d'un vrai réseau : une hausse de 6 à 12 connexions ne prouve rien pour un site réel, et",
        "  le plafond reste à aujourd'hui.",
        "- Les plafonds 3 (Chrome chaud), 6 (403 muet) et 7 (pose aveugle) ne sont pas des constantes : ils se",
        "  mesurent par une carte à part (leur page de navigateur coûte 12 à 23 s d'interaction humaine).",
        "- Aucune page de défi (coquille JavaScript) n'est servie sur le jeu mesuré : le taux de défis est donc",
        "  nul des deux côtés, et la garde porte sur les 403 et l'exactitude. Un défi mesuré demanderait une page de",
        "  navigateur par page (interaction humaine), que les plafonds 1, 4 et 5 ne changent pas.",
        "- Le taux de 403 vient des bannissements du faux site (30 pages par visiteur) ; le taux de limites",
        "  (`limite_par_fenetre` 4 ou 6 par 10 s) est dit à part, hors du verdict écrit d'avance.",
        "",
    ]
    RAPPORT.parent.mkdir(parents=True, exist_ok=True)
    RAPPORT.write_text("\n".join(lignes) + "\n", encoding="utf-8")
    print(f"Rapport écrit : {RAPPORT}")
    return 0


def construire_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__ or "")
    sous = parser.add_subparsers(dest="commande", required=True)
    for nom, aide in (
        ("temoin", "mesurer les plafonds d'aujourd'hui (référence)"),
        ("plafond", "mesurer un plafond levé contre le témoin"),
        ("rapport", "écrire le rapport daté depuis les mesures"),
    ):
        p = sous.add_parser(nom, help=aide)
        p.add_argument("--premier", type=int, default=HOTES_TEST[0], help="premier hôte du jeu (banc seulement)")
        p.add_argument("--nombre", type=int, default=NOMBRE_HOTES, help="nombre d'hôtes du jeu (banc seulement)")
        p.add_argument("--jours", type=int, default=JOURS, help="jours mesurés (le protocole en écrit 3 à 5)")
        p.add_argument(
            "--dossier", type=Path, default=None, help="dossier des mesures (défaut : outputs/regime-rapide/<date>)"
        )
        if nom == "plafond":
            p.add_argument("numero", type=int, help="numéro du plafond mesuré (1, 4 ou 5)")
    return parser


def main(argv: list[str] | None = None) -> int:
    global SORTIE
    args = construire_parser().parse_args(argv)
    if args.dossier is not None:
        SORTIE = Path(args.dossier)
    if args.commande == "temoin":
        return commande_temoin(args)
    if args.commande == "plafond":
        args.plafond = args.numero
        return commande_plafond(args)
    return commande_rapport(args)


if __name__ == "__main__":
    raise SystemExit(main())
