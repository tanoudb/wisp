"""Banc du régime rapide pour les plafonds 3, 6 et 7 (protocole `docs/ia/objectifs-et-metriques-v6.md`).

Écrit **avant** toute mesure : le jeu, les unités appariées, les métriques et la règle de verdict (celle du
protocole v6, inchangée : « gardé » = gain de vitesse ET sans perte ; « annulé » = perte démontrée ou vitesse
en baisse ; sinon « non démontré »). Un seul changement par mesure, appliqué dans le processus par
`plafond_change` (aucun fichier touché par la mesure). Le témoin est la conduite d'aujourd'hui.

Jeux, bornés à l'avance (chaque page de navigateur coûte 12 à 23 s d'interaction humaine) :

- **Plafond 3 — Chrome chaud** (`CHROME_CHAUD` de `wisp.cli.recolte.veiller`, 60 hôtes 1200-1259 tirés sur le
  gel C5, graines 801 à 808 du protocole v6) : 6 hôtes du jeu dont la règle `fiche` n'est pas
  `navigateur-identite` (`hote-1201`, `1202`, `1203`, `1207`, `1212`, `1213`) ; pour chacun, **une commande**
  `wisp recolte veiller --cycles 2 --intervalle 0 --moteur navigateur --pages-max 1 --sans-notif` : deux passes
  d'affilée, une fiche `/rc/fiche/1` par passe dans un Chrome (`fiche navigateur` = coquille JavaScript sur les
  hôtes `standard`, HTML simple sur les hôtes `legere`), même recette dans les deux bras. Unité appariée = un
  hôte (une commande, deux passes). Mesures : nombre de lancements réels de Chrome (et leur temps), durée de la
  commande, pages lues (vitesse = 2 pages / durée), défis (coquilles JavaScript servies, même part dans les deux
  bras), 403, exactitude (pages `faites` / 2 d'après `resume.json` des deux passes).

- **Plafond 6 — 403 muet** (`SANS_MONTEE_403_MUET` de `wisp.blocage`) : faux site local qui rend, selon le
  chemin, 200 avec `.annonce`, **403 muet** (corps « Interdit » sans signature, aucun en-tête de WAF), **403
  avec signe de WAF** (en-tête `cf-ray`), et un **défi factice** (403 `cf-mitigated: challenge`, page de
  vérification dont le script pose un cookie `passe=oui` puis recharge ; aucun CAPTCHA réel, aucun service
  tiers). 16 hôtes du jeu 1200 à 1215 (un chemin par hôte, 4 hôtes par type), lus par `MoteurAuto` avec ses
  crans `rapide` et `navigateur` (stealthplex absent du poste le 15/12), `attendu_de=[".annonce"]`. Unité
  appariée = un hôte. Mesures : nombre de montées, temps de montée (secondes), durée de la lecture, vitesse
  (1 page / durée), défis vus (verdict `defi` à la première lecture : 4 hôtes), 403 (8 hôtes), exactitude
  (hôtes dont la page rendue porte `.annonce` : 8 : 4 `ok` + 4 `defi`).

- **Plafond 7 — pose aveugle ~1,5 s** (`POSE_SEULEMENT_SANS_SUITE` de `wisp.api`) : faux site local de pages
  de liste, 40 pages par passe et par hôte (`/rc/liste?page=1..20` : pages statiques, lien `a.suivante` sur
  1 à 19, aucune sur la 20ᵉ ; `/rc/liste-async?page=1..20` : coquille dont le contenu et `a.suivante` sont
  écrits par `setTimeout` à 300 ms, donc **aucun indice de suite dans la réponse**). 6 hôtes du jeu 1200 à 1205,
  2 répétitions par hôte = 12 unités appariées ; chaque passe appelle `api.lire_pages(urls, workers=8)`
  (plafond 2 gardé) sur les 40 pages, un Chrome par passe. Mesures : durée de la passe, vitesse (40 pages /
  durée), défis (coquilles JavaScript servies : 20 par passe, même part dans les deux bras), 403 (0), exactitude
  (pages dont le HTML rendu porte `class="lien"` : 40 attendues).

Témoins et plafonds :

    uv run python scripts/mesure_regime_rapide_plafonds.py temoin 3
    uv run python scripts/mesure_regime_rapide_plafonds.py plafond 3
    uv run python scripts/mesure_regime_rapide_plafonds.py temoin 6
    uv run python scripts/mesure_regime_rapide_plafonds.py plafond 6
    uv run python scripts/mesure_regime_rapide_plafonds.py temoin 7
    uv run python scripts/mesure_regime_rapide_plafonds.py plafond 7
    uv run python scripts/mesure_regime_rapide_plafonds.py rapport

Aucune page réelle, aucun site distant, aucun compte, aucun CAPTCHA contourné, aucun `.env` lu. Sorties sous
`outputs/regime-rapide-plafonds/<date>/` ; rapport daté sous `docs/essais/regime-rapide-plafonds-<date>.md`.
"""

from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import importlib
import json
import os
import statistics
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(RACINE / "tests"))

from mesure_regime_rapide import hotes_du_jeu, verdict  # noqa: E402
from outils_navigateurs import poser_cache_navigateurs  # noqa: E402

DATE = dt.date.today().isoformat()
SORTIE = RACINE / "outputs" / "regime-rapide-plafonds" / DATE
RAPPORT = RACINE / "docs" / "essais" / f"regime-rapide-plafonds-{DATE}.md"

# ── Plafond 3 ─────────────────────────────────────────────────────────────────────────────────────────
HOTES_3 = (1201, 1202, 1203, 1207, 1212, 1213)
CYCLES_3 = 2
PAGES_3 = 1  # par passe

# ── Plafond 6 ─────────────────────────────────────────────────────────────────────────────────────────
HOTES_6 = tuple(range(1200, 1216))
TYPES_6 = ("ok", "muet", "waf", "defi")
PAGE_6 = '<html><body><article class="annonce">T2 Lyon 100 000 €</article></body></html>'
ATTENTE_6 = (
    "<html><head><title>Vérification</title></head><body><p>Vérification en cours.</p><script>"
    "setTimeout(function(){document.cookie='passe=oui; path=/';location.reload();},300);</script></body></html>"
)
REFUS_6 = "<html><body><h1>Interdit</h1></body></html>"

# ── Plafond 7 ─────────────────────────────────────────────────────────────────────────────────────────
HOTES_7 = tuple(range(1200, 1206))
REPETITIONS_7 = 2
LISTES_PAR_PASSE = 20  # pages statiques + 20 pages asynchrones = 40 par passe
PAGES_7 = 40


# ── Réglage du plafond (le seul changement du bras) ───────────────────────────────────────────────────
TOUCHES: dict[int, tuple[str, str]] = {
    3: ("wisp.cli.recolte.veiller", "CHROME_CHAUD"),
    6: ("wisp.blocage", "SANS_MONTEE_403_MUET"),
    7: ("wisp.api", "POSE_SEULEMENT_SANS_SUITE"),
}


@contextlib.contextmanager
def plafond_change(numero: int | None):
    """Applique le seul changement du plafond `numero` dans le processus (aucun fichier touché) ; rendu à la sortie."""
    if numero is None:
        yield
        return
    module_nom, attribut = TOUCHES[numero]
    module = importlib.import_module(module_nom)
    actuelle = getattr(module, attribut)
    if actuelle is not False:
        raise SystemExit(
            f"{module_nom}.{attribut} vaut {actuelle!r} et non False : le protocole ne décrit plus le code"
        )
    setattr(module, attribut, True)
    try:
        yield
    finally:
        setattr(module, attribut, actuelle)


# ── Compteur de lancements de Chrome (temps de lancement) ─────────────────────────────────────────────
@contextlib.contextmanager
def compter_les_lancements():
    """Compte les lancements RÉELS de Chrome (`DriverWisp.open` quand aucun navigateur n'est encore ouvert)."""
    from wisp import moteur as module

    compteur = {"lancements": 0, "lancement_s": 0.0}
    origine = module.DriverWisp.open

    def open_(self: Any) -> None:
        lance = self._navigateur is None
        debut = time.monotonic()
        origine(self)
        if lance:
            compteur["lancements"] += 1
            compteur["lancement_s"] += time.monotonic() - debut

    module.DriverWisp.open = open_  # type: ignore[method-assign]
    try:
        yield compteur
    finally:
        module.DriverWisp.open = origine  # type: ignore[method-assign]


def _parametres_locaux(dossier: Path) -> dict[str, str | None]:
    variables = {
        "WISP_OUTPUTS": str(dossier / "sorties"),
        "WISP_MEMOIRE": str(dossier / "memoire"),
        "WISP_CACHE_ROBOTS": str(dossier / "robots"),
        "WISP_METHODES": str(dossier / "methodes"),
    }
    anciennes = {nom: os.environ.get(nom) for nom in variables}
    os.environ.update(variables)
    return anciennes


def _rendre_environ(anciennes: dict[str, str | None]) -> None:
    for nom, valeur in anciennes.items():
        if valeur is None:
            os.environ.pop(nom, None)
        else:
            os.environ[nom] = valeur


# ── Plafond 3 — Chrome chaud ───────────────────────────────────────────────────────────────────────────
def _site_journal_rc(hotes: list[Any], port: int) -> Any:
    """Le faux site du banc qui note chaque réponse `/rc/` (hôte, chemin, statut, coquille)."""
    from site_factice import SiteFactice

    journal: list[dict[str, Any]] = []

    class Journal(SiteFactice):  # type: ignore[misc]
        def _repondre_rc_simule(self, sim, chemin, requete, entetes_requete):  # noqa: ANN001, ANN202
            reponse = super()._repondre_rc_simule(sim, chemin, requete, entetes_requete)
            statut, _genre, corps, _entetes = reponse
            journal.append(
                {
                    "hote": sim.nom,
                    "chemin": chemin,
                    "statut": int(statut),
                    "coquille": 'id="racine"' in corps,
                }
            )
            return reponse

    site = Journal(hotes_simules=hotes, rc_structure="catalogue", rc_elements=80, rc_par_page=2, port=port)
    return site, journal


def _recette_3(hote: Any, port: int, chemin: Path) -> int:
    texte = f"""recette: 1
nom: regime-rapide-p3
moteur: navigateur
hotes: [{hote.nom}]
depart: [{{url: 'http://{hote.nom}:{port}/rc/fiche/1', type: fiche}}]
rythme: libre
pages:
  fiche:
    url: '^/rc/fiche/\\d+$'
    requis: ".annonce"
"""
    chemin.write_text(texte, encoding="utf-8")
    return 0


def mesurer_3(numero: int | None, dossier: Path) -> dict[str, Any]:
    """6 hôtes × une commande `veiller --cycles 2 --pages-max 1` : fenêtre gardée contre relancée."""
    poser_cache_navigateurs()
    from wisp import cli

    anciennes = _parametres_locaux(dossier)
    dossier.mkdir(parents=True, exist_ok=True)
    hotes = [h for h in hotes_du_jeu() if int(h.nom.split("-")[1].split(".")[0]) in HOTES_3]
    if len(hotes) != len(HOTES_3):
        raise SystemExit(f"Hôtes du plafond 3 introuvables : {[h.nom for h in hotes]}")
    resultats: list[dict[str, Any]] = []
    debut_total = time.monotonic()
    try:
        with plafond_change(numero), compter_les_lancements() as compteur:
            site, journal = _site_journal_rc(hotes, port=0)
            site.demarrer()
            try:
                for h in hotes:
                    chemin = dossier / f"{h.nom}.yaml"
                    _recette_3(h, site.port, chemin)
                    sortie = dossier / f"out-{h.nom}"
                    avant = len(journal)
                    avant_lancements = compteur["lancements"]
                    avant_lancement_s = compteur["lancement_s"]
                    debut = time.monotonic()
                    code = cli.main(
                        [
                            "recolte",
                            "veiller",
                            str(chemin),
                            "--cycles",
                            str(CYCLES_3),
                            "--intervalle",
                            "0",
                            "--moteur",
                            "navigateur",
                            "--pages-max",
                            str(PAGES_3),
                            "--sans-notif",
                            "--sortie",
                            str(sortie),
                        ]
                    )
                    duree = time.monotonic() - debut
                    tranche = journal[avant:]
                    faites = 0
                    for resume in sorted(sortie.glob("passe-*/resume.json")):
                        donnees = json.loads(resume.read_text(encoding="utf-8"))
                        faites += int((donnees.get("pages") or {}).get("faites", 0))
                    pages = sum(1 for e in tranche if e["statut"] == 200 and e["chemin"].startswith("/rc/fiche/"))
                    resultats.append(
                        {
                            "hote": h.nom,
                            "famille": h.famille,
                            "code": code,
                            "duree_s": round(duree, 3),
                            "pages": pages,
                            "attendues": CYCLES_3 * PAGES_3,
                            "faites": faites,
                            "lancements": compteur["lancements"] - avant_lancements,
                            "lancement_s": round(compteur["lancement_s"] - avant_lancement_s, 3),
                            "defis": sum(1 for e in tranche if e["coquille"]),
                            "refus_403": sum(1 for e in tranche if e["statut"] == 403),
                            "limites": sum(1 for e in tranche if e["statut"] in (429, 503, 401)),
                            "requetes": len(tranche),
                        }
                    )
                    print(
                        f"  plafond 3 · {h.nom} · {resultats[-1]['pages']} pages · "
                        f"{resultats[-1]['duree_s']:.1f} s · {resultats[-1]['lancements']} lancement(s) "
                        f"({resultats[-1]['lancement_s']:.2f} s) · total {time.monotonic() - debut_total:.0f} s",
                        flush=True,
                    )
            finally:
                site.arreter()
    finally:
        _rendre_environ(anciennes)
    par_hote = []
    for r in resultats:
        pages = r["pages"]
        demandees = pages + r["defis"] + r["refus_403"] + r["limites"]
        par_hote.append(
            {
                "hote": r["hote"],
                "pages": pages,
                "duree_s": r["duree_s"],
                "vitesse": round(pages / r["duree_s"], 4) if r["duree_s"] else 0.0,
                "secondes_par_page": round(r["duree_s"] / pages, 4) if pages else 0.0,
                "defis": r["defis"],
                "refus_403": r["refus_403"],
                "limites": r["limites"],
                "taux_defis": round(100 * r["defis"] / demandees, 3) if demandees else 0.0,
                "taux_403": round(100 * r["refus_403"] / demandees, 3) if demandees else 0.0,
                "exactitude": round(100 * r["faites"] / r["attendues"], 3) if r["attendues"] else 0.0,
                "lancements": r["lancements"],
                "lancement_s": r["lancement_s"],
            }
        )
    return {
        "date": DATE,
        "plafond": 3,
        "nom": "Chrome chaud (veiller --cycles 2)" if numero else "témoin (Chrome relancé entre deux passes)",
        "changement": {"cible": "wisp.cli.recolte.veiller.CHROME_CHAUD", "aujourdhui": False, "demain": True}
        if numero
        else None,
        "hotes": [h.nom for h in hotes],
        "cycles": CYCLES_3,
        "pages_par_passe": PAGES_3,
        "duree_s": round(time.monotonic() - debut_total, 1),
        "passes": resultats,
        "par_hote": par_hote,
    }


# ── Plafond 6 — 403 muet ───────────────────────────────────────────────────────────────────────────────
class SiteTypes:
    """Faux site local : 200, 403 muet, 403 avec signe de WAF (en-tête `cf-ray`), défi factice à cookie."""

    def __init__(self, port: int = 0) -> None:
        journal: list[dict[str, Any]] = []
        self.journal = journal
        self._serveur = ThreadingHTTPServer(("127.0.0.1", port), self._fabrique())
        self._fil = threading.Thread(target=self._serveur.serve_forever, daemon=True)

    def _fabrique(self) -> type[BaseHTTPRequestHandler]:
        journal = self.journal

        class Gestionnaire(BaseHTTPRequestHandler):
            def log_message(self, *_args: object) -> None:
                pass

            def do_GET(self) -> None:  # noqa: N802 — nom imposé par `BaseHTTPRequestHandler`
                type_page = urlsplit(self.path).path.strip("/").split("/")[0]
                if type_page == "ok":
                    statut, corps, entetes = 200, PAGE_6, {}
                elif type_page == "muet":
                    statut, corps, entetes = 403, REFUS_6, {}
                elif type_page == "waf":
                    statut, corps, entetes = 403, REFUS_6, {"cf-ray": "abc"}
                elif type_page == "defi":
                    if "passe=oui" in (self.headers.get("Cookie") or ""):
                        statut, corps, entetes = 200, PAGE_6, {}
                    else:
                        statut, corps, entetes = 403, ATTENTE_6, {"cf-mitigated": "challenge"}
                else:
                    statut, corps, entetes = 404, "introuvable", {}
                journal.append(
                    {"hote": (self.headers.get("Host") or "").split(":")[0], "type": type_page, "statut": statut}
                )
                donnees = corps.encode("utf-8")
                self.send_response(statut)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(donnees)))
                for nom, valeur in entetes.items():
                    self.send_header(nom, valeur)
                self.end_headers()
                self.wfile.write(donnees)

        return Gestionnaire

    @property
    def port(self) -> int:
        return int(self._serveur.server_address[1])

    def demarrer(self) -> None:
        self._fil.start()

    def arreter(self) -> None:
        self._serveur.shutdown()
        self._serveur.server_close()


def _recette_6(hote: str, port: int) -> Any:
    from wisp.recettes import lire_texte

    return lire_texte(
        f"""recette: 1
nom: regime-rapide-p6
moteur: auto
hotes: [{hote}]
depart: [{{url: 'http://{hote}:{port}/ok/1', type: page}}]
pages:
  page: {{url: '^/(ok|muet|waf|defi)/', requis: '.annonce'}}
"""
    )


def mesurer_6(numero: int | None, dossier: Path) -> dict[str, Any]:
    """16 hôtes (4 par type) lus par `MoteurAuto` : la montée sur un 403 muet est-elle coupée ?"""
    poser_cache_navigateurs()
    from wisp.blocage import contenu_attendu_present  # le même jugement du `requis` que `juger` (sélecteur CSS)
    from wisp.escalade import MoteurAuto
    from wisp.navigateur import MoteurNavigateur
    from wisp.rapide import MoteurRapide
    from wisp.reglages import Reglages

    anciennes = _parametres_locaux(dossier)
    resultats: list[dict[str, Any]] = []
    debut_total = time.monotonic()
    reglages = Reglages(hotes_autorises=("*",))
    try:
        with plafond_change(numero), compter_les_lancements() as compteur:
            site = SiteTypes()
            site.demarrer()
            try:
                for rang, numero_hote in enumerate(HOTES_6):
                    hote = f"hote-{numero_hote}.localhost"
                    type_page = TYPES_6[rang % len(TYPES_6)]
                    recette = _recette_6(hote, site.port)

                    def rapide(recette: Any = recette) -> MoteurRapide:
                        return MoteurRapide(reglages.hotes_autorises, tuple(recette.hotes))

                    moteur = MoteurAuto(
                        [
                            ("rapide", rapide),
                            ("navigateur", lambda recette=recette: MoteurNavigateur.depuis(recette, reglages)),
                        ],
                        attendu_de=lambda _adresse: [".annonce"],
                        type_de=lambda _adresse: "page",
                        niveau_par_type=False,
                    )
                    avant_lancements = compteur["lancements"]
                    avant_lancement_s = compteur["lancement_s"]
                    avant_journal = len(site.journal)
                    debut = time.monotonic()
                    moteur.ouvrir()
                    statut: int | None = None
                    erreur: str | None = None
                    html = ""
                    try:
                        reponse = moteur.lire(f"http://{hote}:{site.port}/{type_page}/1")
                        statut = reponse.statut
                        html = reponse.html or ""
                    except Exception as exc:  # noqa: BLE001 — une panne est notée, jamais perdue
                        erreur = f"{type(exc).__name__}: {exc}"
                    finally:
                        duree = time.monotonic() - debut
                        moteur.fermer()
                    bilan = moteur.bilan_escalade()
                    tranche = site.journal[avant_journal:]
                    verdicts = [m.get("verdict") for m in bilan.get("montees", [])]
                    resultats.append(
                        {
                            "hote": hote,
                            "type": type_page,
                            "duree_s": round(duree, 3),
                            "statut": statut,
                            "erreur": erreur,
                            "contenu": contenu_attendu_present(statut, html, ".annonce"),
                            "montees": len(bilan.get("montees", [])),
                            "niveau": bilan.get("niveau_atteint"),
                            "defi_vu": "defi" in verdicts,
                            "lancements": compteur["lancements"] - avant_lancements,
                            "lancement_s": round(compteur["lancement_s"] - avant_lancement_s, 3),
                            "requetes": len(tranche),
                        }
                    )
                    print(
                        f"  plafond 6 · {hote} · {type_page} · statut {statut} · "
                        f"{resultats[-1]['duree_s']:.2f} s · montées {resultats[-1]['montees']} · "
                        f"total {time.monotonic() - debut_total:.0f} s",
                        flush=True,
                    )
            finally:
                site.arreter()
    finally:
        _rendre_environ(anciennes)
    par_hote = []
    for r in resultats:
        par_hote.append(
            {
                "hote": r["hote"],
                "pages": 1,
                "duree_s": r["duree_s"],
                "vitesse": round(1 / r["duree_s"], 4) if r["duree_s"] else 0.0,
                "secondes_par_page": r["duree_s"],
                "defis": 1 if r["defi_vu"] else 0,
                "refus_403": 1 if r["statut"] == 403 else 0,
                "limites": 0,
                "taux_defis": 100.0 if r["defi_vu"] else 0.0,
                "taux_403": 100.0 if r["statut"] == 403 else 0.0,
                "exactitude": 100.0 if r["contenu"] else 0.0,
                "montees": r["montees"],
            }
        )
    return {
        "date": DATE,
        "plafond": 6,
        "nom": "403 muet sans montée" if numero else "témoin (403 muet : montée rapide → navigateur)",
        "changement": {"cible": "wisp.blocage.SANS_MONTEE_403_MUET", "aujourdhui": False, "demain": True}
        if numero
        else None,
        "hotes": [h for h in (r["hote"] for r in resultats)],
        "types": list(TYPES_6),
        "duree_s": round(time.monotonic() - debut_total, 1),
        "passes": resultats,
        "par_hote": par_hote,
    }


# ── Plafond 7 — pose aveugle ───────────────────────────────────────────────────────────────────────────
class SiteListes:
    """Faux site local de listes : 20 pages statiques (lien `a.suivante` sauf la 20ᵉ) et 20 pages différées."""

    def _page_statique(self, numero: int) -> str:
        liens = "".join(f'<li class="lien"><a href="/rc/fiche/{i}">Fiche {i}</a></li>' for i in range(1, 6))
        suivante = (
            f'<a class="suivante" rel="next" href="/rc/liste?page={numero + 1}">Suivante</a>'
            if numero < LISTES_PAR_PASSE
            else ""
        )
        return f"<html><body><h1>Liste {numero}</h1><ul>{liens}</ul>{suivante}</body></html>"

    def _page_differee(self, numero: int) -> str:
        liens = "".join(f'<li class="lien"><a href="/rc/fiche/{i}">Fiche {i}</a></li>' for i in range(1, 6))
        suivante = (
            f'<a class="suivante" rel="next" href="/rc/liste?page={numero + 1}">Suivante</a>'
            if numero < LISTES_PAR_PASSE
            else ""
        )
        interieur = f"<h1>Liste {numero}</h1><ul>{liens}</ul>{suivante}"
        texte = json.dumps(interieur).replace("</", "<\\/")
        return (
            '<html><head><title>Liste</title></head><body><div id="racine"></div><script>'
            f"setTimeout(function(){{document.getElementById('racine').innerHTML = {texte};}}, 300);"
            "</script></body></html>"
        )

    def __init__(self, port: int = 0) -> None:
        self.journal: list[dict[str, Any]] = []
        journal = self.journal

        class Gestionnaire(BaseHTTPRequestHandler):
            def log_message(self, *_args: object) -> None:
                pass

            def do_GET(self) -> None:  # noqa: N802
                morceaux = urlsplit(self.path)
                numero = int((parse_qs(morceaux.query).get("page") or ["1"])[0] or 1)
                if morceaux.path == "/rc/liste":
                    corps = self._parent._page_statique(numero)  # type: ignore[attr-defined]
                    coquille = False
                elif morceaux.path == "/rc/liste-async":
                    corps = self._parent._page_differee(numero)  # type: ignore[attr-defined]
                    coquille = True
                else:
                    corps = "<html><body>Introuvable</body></html>"
                    coquille = False
                    numero = 0
                journal.append(
                    {
                        "hote": (self.headers.get("Host") or "").split(":")[0],
                        "chemin": self.path,
                        "numero": numero,
                        "coquille": coquille,
                        "statut": 200,
                    }
                )
                donnees = corps.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(donnees)))
                self.end_headers()
                self.wfile.write(donnees)

        Gestionnaire._parent = self  # type: ignore[attr-defined]
        self._serveur = ThreadingHTTPServer(("127.0.0.1", port), Gestionnaire)
        self._fil = threading.Thread(target=self._serveur.serve_forever, daemon=True)

    @property
    def port(self) -> int:
        return int(self._serveur.server_address[1])

    def demarrer(self) -> None:
        self._fil.start()

    def arreter(self) -> None:
        self._serveur.shutdown()
        self._serveur.server_close()


def mesurer_7(numero: int | None, dossier: Path) -> dict[str, Any]:
    """6 hôtes × 2 répétitions × 40 pages de liste, lus par `api.lire_pages(workers=8)`."""
    poser_cache_navigateurs()
    from wisp import api

    anciennes = _parametres_locaux(dossier)
    resultats: list[dict[str, Any]] = []
    debut_total = time.monotonic()
    try:
        with plafond_change(numero):
            site = SiteListes()
            site.demarrer()
            try:
                for rep in range(REPETITIONS_7):
                    for numero_hote in HOTES_7:
                        hote = f"hote-{numero_hote}.localhost"
                        urls = [
                            f"http://{hote}:{site.port}/rc/liste?page={n}" for n in range(1, LISTES_PAR_PASSE + 1)
                        ] + [
                            f"http://{hote}:{site.port}/rc/liste-async?page={n}" for n in range(1, LISTES_PAR_PASSE + 1)
                        ]
                        avant = len(site.journal)
                        debut = time.monotonic()
                        resultats_api = api.lire_pages(urls, workers=8, channel="chrome")
                        duree = time.monotonic() - debut
                        tranche = site.journal[avant:]
                        contenues = 0
                        erreurs = 0
                        for reponse in resultats_api:
                            if isinstance(reponse, Exception):
                                erreurs += 1
                                continue
                            if reponse.statut == 200 and 'class="lien"' in (reponse.html or ""):
                                contenues += 1
                        resultats.append(
                            {
                                "hote": f"{hote}-r{rep}",
                                "hote_base": hote,
                                "rep": rep,
                                "duree_s": round(duree, 3),
                                "pages": PAGES_7,
                                "contenues": contenues,
                                "erreurs": erreurs,
                                "defis": sum(1 for e in tranche if e["coquille"]),
                                "refus_403": sum(1 for e in tranche if e["statut"] == 403),
                                "limites": sum(1 for e in tranche if e["statut"] in (429, 503, 401)),
                                "requetes": len(tranche),
                            }
                        )
                        print(
                            f"  plafond 7 · {resultats[-1]['hote']} · {contenues}/40 · "
                            f"{resultats[-1]['duree_s']:.2f} s · défis {resultats[-1]['defis']} · "
                            f"total {time.monotonic() - debut_total:.0f} s",
                            flush=True,
                        )
            finally:
                site.arreter()
    finally:
        _rendre_environ(anciennes)
    par_hote = []
    for r in resultats:
        par_hote.append(
            {
                "hote": r["hote"],
                "pages": r["pages"],
                "duree_s": r["duree_s"],
                "vitesse": round(r["pages"] / r["duree_s"], 4) if r["duree_s"] else 0.0,
                "secondes_par_page": round(r["duree_s"] / r["pages"], 4) if r["pages"] else 0.0,
                "defis": r["defis"],
                "refus_403": r["refus_403"],
                "limites": r["limites"],
                "taux_defis": round(100 * r["defis"] / r["pages"], 3) if r["pages"] else 0.0,
                "taux_403": round(100 * r["refus_403"] / r["pages"], 3) if r["pages"] else 0.0,
                "exactitude": round(100 * r["contenues"] / r["pages"], 3) if r["pages"] else 0.0,
            }
        )
    return {
        "date": DATE,
        "plafond": 7,
        "nom": "pose seulement sans indice de suite" if numero else "témoin (pose ~1,5 s sur chaque page)",
        "changement": {"cible": "wisp.api.POSE_SEULEMENT_SANS_SUITE", "aujourdhui": False, "demain": True}
        if numero
        else None,
        "hotes": [h["hote"] for h in resultats],
        "duree_s": round(time.monotonic() - debut_total, 1),
        "passes": resultats,
        "par_hote": par_hote,
    }


# ── Fichiers et rapport ───────────────────────────────────────────────────────────────────────────────
def _chemin(dossier: Path, nom: str) -> Path:
    return dossier / f"{nom}.json"


def _ecrire(dossier: Path, nom: str, donnees: dict[str, Any]) -> Path:
    dossier.mkdir(parents=True, exist_ok=True)
    fichier = _chemin(dossier, nom)
    fichier.write_text(json.dumps(donnees, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return fichier


def _charger(dossier: Path, nom: str) -> dict[str, Any] | None:
    fichier = _chemin(dossier, nom)
    return json.loads(fichier.read_text(encoding="utf-8")) if fichier.is_file() else None


def commande_mesure(numero: int, change: bool, dossier: Path, premiere: int, nombre: int, jours: int) -> int:
    del premiere, nombre, jours  # le jeu borné du protocole (plafonds 3, 6, 7) n'a pas ces paramètres
    if numero == 3:
        donnees = mesurer_3(numero if change else None, dossier / ("plafond-3" if change else "temoin-3"))
    elif numero == 6:
        donnees = mesurer_6(numero if change else None, dossier / ("plafond-6" if change else "temoin-6"))
    elif numero == 7:
        donnees = mesurer_7(numero if change else None, dossier / ("plafond-7" if change else "temoin-7"))
    else:
        raise SystemExit(f"Plafond {numero} hors de cette carte (3, 6, 7)")
    fichier = _ecrire(dossier, f"{'plafond' if change else 'temoin'}-{numero}", donnees)
    print(f"Écrit : {fichier} ({donnees['duree_s']} s)")
    return 0


def _lignes_courtes(
    numero: int, temoin: dict[str, Any], changement: dict[str, Any] | None, juge: dict | None
) -> list[str]:
    par_hote = temoin["par_hote"]
    lignes = [
        f"- Vitesse médiane du témoin : {statistics.median(h['vitesse'] for h in par_hote):.2f} pages/s ; "
        f"défis {statistics.fmean(h['taux_defis'] for h in par_hote):.2f} % ; "
        f"403 {statistics.fmean(h['taux_403'] for h in par_hote):.2f} % ; "
        f"exactitude {statistics.fmean(h['exactitude'] for h in par_hote):.1f} % ; "
        f"unités appariées : {len(par_hote)}.",
    ]
    if numero == 3:
        lancements = sum(h["lancements"] for h in par_hote)
        lancement_s = sum(h["lancement_s"] for h in par_hote)
        lignes.append(
            f"- Chrome : {lancements} lancement(s) réel(s) pour {len(par_hote)} commandes, "
            f"{lancement_s:.2f} s de lancement cumulées (témoin)."
        )
    if changement is not None:
        par_ch = changement["par_hote"]
        lignes.append(
            f"- Changement : vitesse médiane {statistics.median(h['vitesse'] for h in par_ch):.2f} pages/s ; "
            f"défis {statistics.fmean(h['taux_defis'] for h in par_ch):.2f} % ; "
            f"403 {statistics.fmean(h['taux_403'] for h in par_ch):.2f} % ; "
            f"exactitude {statistics.fmean(h['exactitude'] for h in par_ch):.1f} %."
        )
        if numero == 3:
            lancements = sum(h["lancements"] for h in par_ch)
            lancement_s = sum(h["lancement_s"] for h in par_ch)
            lignes.append(
                f"- Chrome (plafond) : {lancements} lancement(s) réel(s) pour {len(par_ch)} commandes, "
                f"{lancement_s:.2f} s de lancement cumulées."
            )
    if juge is not None:
        lignes.append(
            f"- Écart de vitesse : {juge['ic']['vitesse']['moyenne']:+.3f} pages/s, IC 95 % "
            f"[{juge['ic']['vitesse']['bas']:+.3f} ; {juge['ic']['vitesse']['haut']:+.3f}] ; défis "
            f"{juge['ic']['defis']['moyenne']:+.3f} pt [{juge['ic']['defis']['bas']:+.3f} ; "
            f"{juge['ic']['defis']['haut']:+.3f}] ; 403 {juge['ic']['refus_403']['moyenne']:+.3f} pt "
            f"[{juge['ic']['refus_403']['bas']:+.3f} ; {juge['ic']['refus_403']['haut']:+.3f}] ; exactitude "
            f"{juge['ic']['exactitude']['moyenne']:+.3f} pt [{juge['ic']['exactitude']['bas']:+.3f} ; "
            f"{juge['ic']['exactitude']['haut']:+.3f}]. **Verdict : {juge['verdict']}**."
        )
    return lignes


def commande_rapport(dossier: Path) -> int:
    titres = {
        3: ("Chrome chaud", "`wisp.cli.recolte.veiller.CHROME_CHAUD` (False → True)"),
        6: ("403 muet", "`wisp.blocage.SANS_MONTEE_403_MUET` (False → True)"),
        7: ("pose aveugle ~1,5 s", "`wisp.api.POSE_SEULEMENT_SANS_SUITE` (False → True)"),
    }
    lignes = [
        f"# Régime rapide — plafonds 3, 6 et 7 : mesures du {DATE}",
        "",
        "Banc `scripts/mesure_regime_rapide_plafonds.py`, protocole écrit d'avance (docstring du script, jeu borné à",
        "l'avance : une page de navigateur coûte 12 à 23 s d'interaction humaine) ; règle de verdict inchangée du",
        "protocole v6 (`docs/ia/objectifs-et-metriques-v6.md`) : gain d'IC 95 % de vitesse au-dessus de 0 ET sans",
        "perte (défis, 403 au plus +1 point ; exactitude −1 point au plus), sinon annulé ou non démontré.",
        "",
        "Faux sites locaux seulement : aucune page réelle, aucun compte, aucun CAPTCHA contourné, aucun `.env` lu.",
        "Un seul changement par mesure, appliqué dans le processus (`plafond_change`), aucun fichier touché par la",
        "mesure ; témoin = plafonds d'aujourd'hui.",
        "",
    ]
    for numero in (3, 6, 7):
        nom, changement = titres[numero]
        temoin = _charger(dossier, f"temoin-{numero}")
        plafond = _charger(dossier, f"plafond-{numero}")
        lignes += [f"## Plafond {numero} — {nom}", "", f"- Changement mesuré : {changement}.", ""]
        if temoin is None:
            lignes += ["- Témoin manquant : rien à juger.", ""]
            continue
        juge = None
        if plafond is not None:
            juge = verdict(temoin, plafond)
            plafond["verdict"] = juge
            _ecrire(dossier, f"plafond-{numero}", plafond)
        lignes += _lignes_courtes(numero, temoin, plafond, juge)
        if plafond is not None:
            lignes += [
                "",
                f"- Durée du bras : témoin {temoin['duree_s']} s, plafond {plafond['duree_s']} s.",
                "- Suite : "
                + (
                    "le plafond passe à demain et le changement est commité."
                    if juge and juge["verdict"] == "gardé"
                    else "le plafond reste à aujourd'hui ; aucun changement de code."
                ),
            ]
        lignes.append("")
    lignes += [
        "## Limites",
        "",
        "- Le faux site local et le Chrome de ce poste mesurent leur capacité, pas la latence d'un vrai réseau ; un",
        "  gain mesuré ici ne prouve rien pour un site réel hors du protocole.",
        "- Le plafond 6 est mesuré sans `stealthplex` (absent du poste) : la chaîne est `rapide → navigateur`.",
        "- Le plafond 3 mesure 6 commandes `veiller` sur 6 hôtes du jeu (2 passes, 1 fiche par passe) : la page de",
        "  navigateur y coûte 12 à 23 s, le lancement de Chrome ~0,3 à 0,4 s ; la vitesse ne voit que ce coût.",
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
        if nom in ("temoin", "plafond"):
            p.add_argument("numero", type=int, choices=(3, 6, 7), help="numéro du plafond mesuré")
        p.add_argument("--dossier", type=Path, default=None, help="dossier des mesures")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = construire_parser().parse_args(argv)
    dossier = Path(args.dossier) if args.dossier is not None else SORTIE
    if args.commande == "temoin":
        return commande_mesure(args.numero, False, dossier, 1200, 60, 3)
    if args.commande == "plafond":
        return commande_mesure(args.numero, True, dossier, 1200, 60, 3)
    return commande_rapport(dossier)


if __name__ == "__main__":
    raise SystemExit(main())
