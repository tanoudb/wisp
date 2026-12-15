"""Banc du régime rapide, protocole v7 (`docs/ia/objectifs-et-metriques-v7.md`) : plafonds 4 et 5.

Le protocole v7 a été écrit et commité avant toute mesure. Deux jeux, sur les mêmes 60 hôtes de test (1200 à 1259,
gel C5), 3 jours, 40 pages par passe et par hôte, graines 801 à 808, appariement par hôte et bootstrap 2000 tirages
(graine 20261213) :

- **jeu A — suite devinée** (plafond 4, `parcours.LECTURE_AVANCE_MAX` 4 → 8) : la recette d'un hôte part d'une seule
  page de sa chaîne (`liste`, `fiche` ou `zone`, le premier type rendu en HTTP simple au jour 0) et ne suit que le lien
  `a.suivante` ; les 39 pages suivantes s'obtiennent par la lecture d'avance ;
- **jeu B — sitemap** (plafond 5, `parcours.SITEMAP_FACTEUR_PAGES` 10 → 20) : la recette part du sitemap de l'hôte
  (`/sm/suite-<type>-<debut>.xml`) qui liste d'abord ses 40 pages, puis 960 adresses de remplissage (1 000 en tout) ;
  aucune règle `suivre` : les 40 pages se lisent dans l'ordre du sitemap.

Le faux site (`tests/site_factice.py`, structure `suivie`) ajoute **0,25 s de latence par page** sur chaque hôte
simulé : une passe complète dure plus d'une seconde (leçon du plafond 1).

    uv run python scripts/mesure_regime_v7.py temoin A
    uv run python scripts/mesure_regime_v7.py plafond 4
    uv run python scripts/mesure_regime_v7.py temoin B
    uv run python scripts/mesure_regime_v7.py plafond 5
    uv run python scripts/mesure_regime_v7.py rapport

Le rapport v7 s'écrit à part (`docs/essais/regime-rapide-v7-<date>.md`) : le rapport v6 du jour
(`regime-rapide-<date>.md`, banc `scripts/mesure_regime_rapide.py`) garde ses propres lignes.

Aucun site réel, aucune donnée inventée, aucun CAPTCHA contourné, aucun compte réel.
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
sys.path.insert(0, str(RACINE / "tests"))

from outils_navigateurs import poser_cache_navigateurs  # noqa: E402

# ── Le jeu, écrit d'avance (protocole v7, § « Le jeu v7 ») ────────────────────────────────────────────────────
HOTES_TEST = (1200, 1259)
NOMBRE_HOTES = 60
JOURS = 3
PAGES_PAR_PASSE = 40
GRAINES = tuple(range(801, 809))
GEL = RACINE / "docs" / "essais" / "gel-c5-2026-12-03.json"
GRAINE_BOOTSTRAP = 20261213
TIRAGES_BOOTSTRAP = 2_000
SEUIL_POINTS = 1.0
LATENCE_PAGE = 0.25  # secondes par page des hôtes simulés (`tests/site_factice.py`)
ELEMENTS_RC = 80  # listes, fiches et zones du faux site (`suivie`, `rc_par_page` 1 → 80 de chaque)
RC_PAR_PAGE = 1
CONCURRENCE = 8  # `concurrence` de la recette (moteur http, largeur 8)
MOTEUR = "http"
DATE = dt.date.today().isoformat()
SORTIE = RACINE / "outputs" / "regime-rapide" / DATE / "v7"
RAPPORT = RACINE / "docs" / "essais" / f"regime-rapide-v7-{DATE}.md"

# Les types de page de la chaîne, dans l'ordre du choix (protocole v7) : le premier rendu en HTTP simple au jour 0.
TYPES_CHAINE = ("liste", "fiche", "zone")
MOTIFS = {
    "liste": r"^/rc/liste\?page=\d+$",
    "fiche": r"^/rc/fiche/\d+$",
    "zone": r"^/rc/zone/\d+$",
}
REQUIS = {"liste": ".lien", "fiche": ".annonce", "zone": ".annonce"}

# Plafond → (nom, cible, aujourd'hui, demain, jeu). Un seul plafond change par bras.
PLAFONDS: dict[int, tuple[str, str, int, int, str]] = {
    4: ("lecture d'avance", "wisp.parcours.LECTURE_AVANCE_MAX", 4, 8, "A"),
    5: ("sitemap", "wisp.parcours.SITEMAP_FACTEUR_PAGES", 10, 20, "B"),
}
JEUX = {"A": "suite devinée", "B": "sitemap"}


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


def type_de_la_chaine(hote: Any) -> str:
    """Le premier type de page rendu en HTTP simple (règle `rapide` au jour 0), dans l'ordre liste, fiche, zone."""
    regles = hote.regles_au_jour(0).regles
    for type_page in TYPES_CHAINE:
        if regles[type_page] == "rapide":
            return type_page
    raise SystemExit(f"Hôte {hote.nom} : aucun type de page rapide au jour 0")


def debut_de_la_fenetre(hote: Any, rang: int) -> int:
    """Le début `s` de la fenêtre de 40 pages de cet hôte (graines 801 à 808, un huitième des hôtes par graine)."""
    graine = GRAINES[rang % len(GRAINES)]
    rng = random.Random(f"regime-rapide-v7:{graine}:{hote.nom}")
    return rng.randint(1, ELEMENTS_RC - PAGES_PAR_PASSE + 1)


def adresse_de(racine: str, type_page: str, rang: int) -> str:
    if type_page == "liste":
        return f"{racine}/rc/liste?page={rang}"
    return f"{racine}/rc/{type_page}/{rang}"


def chemin_de(type_page: str, rang: int) -> str:
    if type_page == "liste":
        return f"/rc/liste?page={rang}"
    return f"/rc/{type_page}/{rang}"


def pages_de_la_fenetre(type_page: str, debut: int) -> list[str]:
    """Les 40 chemins attendus de la fenêtre de cet hôte (s à s + 39), dans l'ordre de la chaîne."""
    return [chemin_de(type_page, debut + i) for i in range(PAGES_PAR_PASSE)]


def _bloc_type(type_page: str, suivre: bool) -> str:
    lignes = [
        f"  {type_page}:",
        f"    url: '{MOTIFS[type_page]}'",
        f'    requis: "{REQUIS[type_page]}"',
    ]
    if suivre:
        lignes += ["    suivre:", f'      - {{liens: "a.suivante", vers: {type_page}}}']
    return "\n".join(lignes)


def recette_du_jeu(hote: Any, port: int, jeu: str, type_page: str, debut: int) -> str:
    """La recette d'un hôte pour le jeu `jeu` (A : suite devinée ; B : sitemap)."""
    racine = f"http://{hote.nom}:{port}"
    if jeu == "A":
        depart = f"{{url: '{adresse_de(racine, type_page, debut)}', type: {type_page}}}"
    else:
        depart = f"{{sitemap: '{racine}/sm/suite-{type_page}-{debut}.xml', type: {type_page}}}"
    blocs = "\n".join(_bloc_type(t, suivre=(jeu == "A" and t == type_page)) for t in TYPES_CHAINE)
    return f"""recette: 1
nom: regime-rapide-v7-{jeu.lower()}-{hote.nom.split(".")[0]}
hotes: [{hote.nom}]
depart: [{depart}]
rythme: libre
moteur: {MOTEUR}
concurrence: {CONCURRENCE}
pages:
{blocs}
"""


class SiteMesure:
    """Le faux site du banc (structure `suivie`, latence 0,25 s), avec le journal de ce qu'il a servi."""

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
                        "chemin": chemin + (f"?{requete}" if requete else ""),
                        "statut": int(statut),
                        "coquille": 'id="racine"' in corps,  # page écrite par JavaScript : un cran plus lourd
                        "instant": time.monotonic(),
                    }
                )
                return reponse

        self._site = Mesure(
            rc_structure="suivie",
            rc_elements=ELEMENTS_RC,
            rc_par_page=RC_PAR_PAGE,
            hotes_simules=hotes,
            latence_page=LATENCE_PAGE,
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


def _porteurs(nom: str) -> list[tuple[Any, Any]]:
    """Les modules déjà chargés de `wisp` qui portent `nom` dans leurs globals : `from … import` en fait une copie
    dans chaque module ; tous doivent changer pour que le changement vaille dans le processus."""
    porteurs: list[tuple[Any, Any]] = []
    for module in list(sys.modules.values()):
        if module is None or not getattr(module, "__name__", "").startswith("wisp"):
            continue
        if nom in getattr(module, "__dict__", {}):
            porteurs.append((module, module.__dict__[nom]))
    return porteurs


@contextlib.contextmanager
def plafond_change(numero: int | None):
    """Applique le seul changement du plafond `numero` (aucun autre réglage ne bouge) ; rendu à la sortie."""
    if numero is None:
        yield
        return
    if numero not in PLAFONDS:
        raise SystemExit(f"Plafond {numero} : mesuré par une autre carte (voir PLAFONDS)")
    _nom, cible, aujourdhui, demain, _jeu = PLAFONDS[numero]
    module_nom, attribut = cible.rsplit(".", 1)
    module = importlib.import_module(module_nom)
    actuelle = getattr(module, attribut)
    if actuelle != aujourdhui:
        raise SystemExit(f"{cible} vaut {actuelle} et non {aujourdhui} : le protocole (v7) ne décrit plus le code")
    changees = _porteurs(attribut)
    if not changees:
        raise SystemExit(f"{cible} : aucun module chargé ne porte {attribut}")
    for porteur, _valeur in changees:
        setattr(porteur, attribut, demain)
    try:
        yield
    finally:
        for porteur, valeur in _porteurs(attribut):
            setattr(porteur, attribut, aujourdhui)
            assert valeur == demain, (porteur, valeur)
        for porteur, valeur in changees:
            setattr(porteur, attribut, valeur)


def mesurer(
    numero: int | None,
    jeu: str,
    dossier: Path,
    premier: int = HOTES_TEST[0],
    nombre: int = NOMBRE_HOTES,
    jours: int = JOURS,
) -> dict[str, Any]:
    """Une passe de mesure complète d'un jeu : 60 hôtes × 3 jours × 40 pages, avec ou sans le plafond `numero`."""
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
        with plafond_change(numero), SiteMesure(hotes) as site:
            chaines = {h.nom: type_de_la_chaine(h) for h in hotes}
            debuts = {h.nom: debut_de_la_fenetre(h, rang) for rang, h in enumerate(hotes)}
            for h in hotes:
                texte = recette_du_jeu(h, site.port, jeu, chaines[h.nom], debuts[h.nom])
                (recettes / f"{h.nom}.yaml").write_text(texte, "utf-8")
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
                            MOTEUR,
                            "--pages-max",
                            str(PAGES_PAR_PASSE),
                            "--sortie",
                            str(sortie),
                        ]
                    )
                    duree = time.monotonic() - debut
                    tranche = site.journal[avant:]
                    attendues = pages_de_la_fenetre(chaines[h.nom], debuts[h.nom])
                    resultats.append(_bilan(h.nom, jour, code, duree, tranche, attendues))
                    dernier = resultats[-1]
                    print(
                        f"  {jeu} · jour {jour} · hôte {rang + 1}/{len(hotes)} · {dernier['demandees']} pages · "
                        f"{dernier['duree_s']:.1f} s · {dernier['refus_403']} 403 · {dernier['limites']} limites · "
                        f"exactitude {dernier['contenues']}/{dernier['attendues']} · "
                        f"total {time.monotonic() - debout:.0f} s",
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
        "jeu": jeu,
        "jeu_nom": JEUX[jeu],
        "plafond": numero,
        "nom": (PLAFONDS[numero][0] if numero is not None else f"témoin (plafonds d'aujourd'hui, jeu {jeu})"),
        "changement": (
            {"cible": PLAFONDS[numero][1], "aujourdhui": PLAFONDS[numero][2], "demain": PLAFONDS[numero][3]}
            if numero is not None
            else None
        ),
        "hotes": [h.nom for h in hotes],
        "chaines": chaines,
        "jours": jours,
        "pages_par_passe": PAGES_PAR_PASSE,
        "graines": list(GRAINES),
        "latence_page": LATENCE_PAGE,
        "concurrence": CONCURRENCE,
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
    attendues: list[str],
) -> dict[str, Any]:
    """Ce qu'une passe a donné : durée, pages demandées, défis, 403, limites, exactitude."""
    attendues_set = set(attendues)
    lues = {e["chemin"] for e in tranche if e["statut"] == 200 and not e["coquille"]}
    return {
        "hote": hote,
        "jour": jour,
        "code": code,
        "duree_s": round(duree, 3),
        "demandees": len({e["chemin"] for e in tranche}),
        "requetes": len(tranche),
        "defis": sum(1 for e in tranche if e["coquille"]),
        "refus_403": sum(1 for e in tranche if e["statut"] == 403),
        "limites": sum(1 for e in tranche if e["statut"] in (429, 503, 401)),
        "contenues": len(lues & attendues_set),
        "attendues": len(attendues_set),
    }


def agreger(passes: list[dict[str, Any]], hotes: list[str]) -> list[dict[str, Any]]:
    """Par hôte : vitesse (pages/s), secondes par page, taux de défis et de 403, exactitude (3 jours confondus)."""
    par_hote = []
    for hote in hotes:
        siennes = [p for p in passes if p["hote"] == hote]
        duree = sum(p["duree_s"] for p in siennes)
        pages = sum(p["demandees"] for p in siennes)
        requetes = sum(p["requetes"] for p in siennes)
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
                "taux_defis": round(100 * sum(p["defis"] for p in siennes) / requetes, 3) if requetes else 0.0,
                "taux_403": round(100 * sum(p["refus_403"] for p in siennes) / requetes, 3) if requetes else 0.0,
                "exactitude": round(100 * sum(p["contenues"] for p in siennes) / attendues, 3) if attendues else 0.0,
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
    """Le verdict écrit d'avance (protocole v7, § « Règle de verdict »), le même que v6."""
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


def fichier_de(jeu: str, nom: str) -> Path:
    return SORTIE / jeu / f"{nom}.json"


def charger(jeu: str, nom: str) -> dict:
    fichier = fichier_de(jeu, nom)
    if not fichier.is_file():
        raise SystemExit(f"Aucune mesure « {nom} » du jeu {jeu} : {fichier}")
    return json.loads(fichier.read_text(encoding="utf-8"))


def ecrire(donnees: dict, jeu: str, nom: str) -> Path:
    fichier = fichier_de(jeu, nom)
    fichier.parent.mkdir(parents=True, exist_ok=True)
    fichier.write_text(json.dumps(donnees, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return fichier


def commande_temoin(args: argparse.Namespace) -> int:
    donnees = mesurer(None, args.jeu, SORTIE / args.jeu / "temoin", args.premier, args.nombre, args.jours)
    fichier = ecrire(donnees, args.jeu, "temoin")
    print(f"Témoin {args.jeu} écrit : {fichier} ({donnees['duree_s']} s)")
    _resumer(donnees)
    return 0


def commande_plafond(args: argparse.Namespace) -> int:
    if args.plafond not in PLAFONDS:
        raise SystemExit(f"Plafond {args.plafond} : mesuré par une autre carte (voir PLAFONDS)")
    jeu = PLAFONDS[args.plafond][4]
    dossier = SORTIE / jeu / f"plafond-{args.plafond}"
    donnees = mesurer(args.plafond, jeu, dossier, args.premier, args.nombre, args.jours)
    donnees["temoin"] = "temoin"
    fichier = ecrire(donnees, jeu, f"plafond-{args.plafond}")
    print(f"Plafond {args.plafond} (jeu {jeu}) écrit : {fichier} ({donnees['duree_s']} s)")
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
        f"{hote['exactitude']:.1f} % |"
    )


def commande_rapport(args: argparse.Namespace) -> int:
    temoins = {}
    for jeu in ("A", "B"):
        if fichier_de(jeu, "temoin").is_file():
            temoins[jeu] = charger(jeu, "temoin")
    lignes = [
        f"# Régime rapide — mesures du {DATE} (protocole v7)",
        "",
        "Mesure du banc `scripts/mesure_regime_v7.py`, protocole écrit d'avance",
        "(`docs/ia/objectifs-et-metriques-v7.md`), conduit par `docs/regles.md` (« Conduite / régime rapide »).",
        "",
        "## Jeu (écrit d'avance, le même pour les deux jeux et tous les bras)",
        "",
        "- **60 hôtes de test** `hote-1200.localhost` à `hote-1259.localhost`, tirés sur l'empreinte du gel C5",
        f"  (`{GEL.relative_to(RACINE)}`, `generer_hotes_apres_gel`, fournisseur indépendant).",
        f"- **{JOURS} jours**, **{PAGES_PAR_PASSE} pages par passe et par hôte**, `--pages-max {PAGES_PAR_PASSE}`,",
        f"  fenêtre de 40 pages tirée par les graines {GRAINES[0]} à {GRAINES[-1]} (un huitième des hôtes par graine),",
        f"  **appariement par hôte**, IC 95 % par bootstrap (2 000 tirages, graine {GRAINE_BOOTSTRAP}).",
        f"- **Faux site** : structure `suivie` ({ELEMENTS_RC} listes, fiches et zones, lien `a.suivante` vers la",
        f"  page de même type qui suit), **latence par page {LATENCE_PAGE} s** sur chaque hôte simulé,",
        f"  moteur `{MOTEUR}`, `concurrence {CONCURRENCE}`, rythme `libre`, `robots.txt` ignoré,",
        "  mémoire des sites isolée par bras.",
        "- **Chaque hôte** : sa chaîne est le premier type rendu en HTTP simple au jour 0 (`liste`, `fiche`, `zone`).",
        "- **Jeu A (suite devinée, plafond 4)** : la recette part de la seule page `s` de la chaîne et ne suit que le",
        "  lien `a.suivante` ; les 39 pages suivantes s'obtiennent par la lecture d'avance (`LECTURE_AVANCE_MAX`",
        "  pages d'avance, 4 contre 7 à largeur 8).",
        "- **Jeu B (sitemap, plafond 5)** : la recette part du sitemap de l'hôte (`/sm/suite-<type>-<debut>.xml` : les",
        "  40 pages de la chaîne, puis 960 adresses de remplissage, 1 000 en tout), sans règle `suivre` ; la borne de",
        "  mise en file vaut `SITEMAP_FACTEUR_PAGES × 40` = 400 contre 800.",
        "- **Témoin** : les plafonds d'aujourd'hui, aucun changement ; **changement** : le seul plafond du bras,",
        "  appliqué dans le processus de la mesure (aucun fichier touché par la mesure).",
        "",
        "## Résultats",
        "",
        "| plafond | jeu | changement | vitesse | s/page | défis | 403 | limites | exactitude | verdict |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    mesures: dict[int, dict[str, Any]] = {}
    for numero in sorted(PLAFONDS):
        _nom, cible, aujourdhui, demain, jeu = PLAFONDS[numero]
        fichier = fichier_de(jeu, f"plafond-{numero}")
        if not fichier.is_file() or jeu not in temoins:
            lignes.append(
                f"| {numero} | {jeu} | {cible} {aujourdhui} → {demain} | — | — | — | — | — | — | non mesuré |"
            )
            continue
        donnees = charger(jeu, f"plafond-{numero}")
        juge = verdict(temoins[jeu], donnees)
        donnees["verdict"] = juge
        ecrire(donnees, jeu, f"plafond-{numero}")
        mesures[numero] = donnees
        vitesse = [h["vitesse"] for h in donnees["par_hote"]]
        par_page = [h["secondes_par_page"] for h in donnees["par_hote"]]
        lignes.append(
            f"| {numero} | {jeu} | {cible} {aujourdhui} → {demain} | "
            f"{statistics.median(vitesse):.2f} | {statistics.median(par_page):.3f} | "
            f"{statistics.fmean([h['taux_defis'] for h in donnees['par_hote']]):.2f} % | "
            f"{statistics.fmean([h['taux_403'] for h in donnees['par_hote']]):.2f} % | "
            f"{statistics.fmean([h['limites'] for h in donnees['par_hote']]):.1f} | "
            f"{statistics.fmean([h['exactitude'] for h in donnees['par_hote']]):.1f} % | "
            f"**{juge['verdict']}** |"
        )
    lignes += ["", "## Témoins (plafonds d'aujourd'hui)", ""]
    for jeu in ("A", "B"):
        t = temoins.get(jeu)
        if t is None:
            lignes += [f"### Jeu {jeu} — {JEUX[jeu]}", "", "- Non mesuré.", ""]
            continue
        par_hote = t["par_hote"]
        lignes += [
            f"### Jeu {jeu} — {JEUX[jeu]}",
            "",
            f"- {len(t['passes'])} passes ({len(t['hotes'])} hôtes × {t['jours']} jours) en {t['duree_s']} s.",
            f"- Vitesse médiane {statistics.median([h['vitesse'] for h in par_hote]):.2f} pages/s ; secondes par page "
            f"médiane {statistics.median([h['secondes_par_page'] for h in par_hote]):.3f} ; "
            f"p95 {sorted(h['secondes_par_page'] for h in par_hote)[int(0.95 * len(par_hote)) - 1]:.3f}.",
            f"- Défis {statistics.fmean([h['taux_defis'] for h in par_hote]):.2f} % ; "
            f"403 {statistics.fmean([h['taux_403'] for h in par_hote]):.2f} % ; "
            f"limites {statistics.fmean([h['limites'] for h in par_hote]):.1f} par hôte ; "
            f"exactitude {statistics.fmean([h['exactitude'] for h in par_hote]):.1f} %.",
            "",
        ]
    lig: list[str] = ["", "## Détail par plafond", ""]
    for numero in sorted(mesures):
        donnees = mesures[numero]
        jeu = donnees["jeu"]
        juge = donnees["verdict"]
        _nom, cible, aujourdhui, demain, _jeu = PLAFONDS[numero]
        lig += [
            f"### Plafond {numero} — {cible} {aujourdhui} → {demain} (jeu {jeu}, {JEUX[jeu]})",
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
            f"- Verdict : **{juge['verdict']}** (gain : {juge['gain']} ; sans perte : {juge['sans_perte']} ; "
            f"perte démontrée : {juge['perdue']}). Durée du bras : {donnees['duree_s']} s.",
            "- Suite : "
            + (
                "le plafond passe à demain et le changement est commité."
                if juge["verdict"] == "gardé"
                else "le plafond reste à aujourd'hui ; aucun changement de code."
            ),
            "",
            "| hôte | pages | pages/s | s/page | défis | 403 | limites | taux 403 | exactitude |",
            "|---|---|---|---|---|---|---|---|---|",
            *(_ligne_hote(h) for h in donnees["par_hote"]),
            "",
        ]
    par_hote = temoins["A"]["par_hote"] if "A" in temoins else []
    if par_hote:
        lig += [
            "## Témoin du jeu A — détail par hôte",
            "",
            "| hôte | pages | pages/s | s/page | défis | 403 | limites | taux 403 | exactitude |",
            "|---|---|---|---|---|---|---|---|---|",
            *(_ligne_hote(h) for h in par_hote),
            "",
        ]
    RAPPORT.parent.mkdir(parents=True, exist_ok=True)
    RAPPORT.write_text("\n".join(lignes + lig) + "\n", encoding="utf-8")
    print(f"Rapport écrit : {RAPPORT}")
    return 0


def construire_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__ or "")
    sous = parser.add_subparsers(dest="commande", required=True)
    for nom, aide in (
        ("temoin", "mesurer les plafonds d'aujourd'hui d'un jeu (A ou B)"),
        ("plafond", "mesurer un plafond levé contre le témoin de son jeu"),
        ("rapport", "écrire le rapport daté depuis les mesures"),
    ):
        p = sous.add_parser(nom, help=aide)
        if nom == "temoin":
            p.add_argument("jeu", choices=("A", "B"), help="jeu mesuré (A : suite devinée ; B : sitemap)")
        if nom == "plafond":
            p.add_argument("numero", type=int, help="numéro du plafond mesuré (4 ou 5)")
        p.add_argument("--premier", type=int, default=HOTES_TEST[0], help="premier hôte du jeu (banc seulement)")
        p.add_argument("--nombre", type=int, default=NOMBRE_HOTES, help="nombre d'hôtes du jeu (banc seulement)")
        p.add_argument("--jours", type=int, default=JOURS, help="jours mesurés (le protocole en écrit 3)")
        p.add_argument("--dossier", type=Path, default=None, help="dossier des mesures")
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
