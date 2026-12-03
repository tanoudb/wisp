"""Calibre le simulateur sur des mesures réelles : écrit la table versionnée et le document de calibration.

    uv run python scripts/calibrer_simulateur.py --banc-1 <base lancement 35> --banc-2 <base lancement 45> \\
        --memoire <sites.sqlite3 de l'essai réel> --resumes <dossier des résumés de passe>

Sources (toutes lues en lecture seule, `mode=ro`) :
- les bases du banc du labo (lancements 35 et 45 ; la seconde contient la première, vérifié par les jetons de session) ;
- la mémoire de Wisp de l'essai réel du 02/12 (épisodes réels) et les `resume.json` des passes.
Seuls des nombres sortent d'ici : aucun nom d'hôte, aucune adresse, aucun contenu de page. Aucun réseau.
Écrit `src/wisp/ia/calibration_simulateur.json` (lu par le simulateur) et `docs/essais/calibration-simulateur-<date>.md`.
"""

# ruff: noqa: E501 — tableaux de rapport

from __future__ import annotations

import argparse
import json
import random
import sqlite3
import statistics
import sys
from collections import defaultdict
from datetime import date
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE / "src"))

from wisp.ia.calibration import ANCIENNE, CHEMIN_TABLE  # noqa: E402
from wisp.ia.metriques import wilson  # noqa: E402

GRAINE_BOOTSTRAP = 20261203
TIRAGES = 2000
PAGES_VITRINE = 21  # une récolte complète de la vitrine : 21 pages
MOTEUR_DU_CRAN = {"http": "rapide", "navigateur": "navigateur"}
NIVEAUX = ("01", "02", "03", "04", "05", "06", "06scorr", "endurance")
SANS_DEFI = ("01", "02", "03")
PROTEGES = ("04", "05", "06", "06scorr", "endurance")
RATIO_IDENTITE = ANCIENNE.secondes["navigateur-identite"] / ANCIENNE.secondes["navigateur"]


def _ouvrir(chemin: str) -> sqlite3.Connection:
    return sqlite3.connect(f"file:{chemin}?mode=ro", uri=True)


def mediane_ic(valeurs: list[float]) -> tuple[float, float, float]:
    """Médiane et intervalle de bootstrap à 95 % (rééchantillonnage des passages, 2 000 tirages, graine fixée)."""
    rng = random.Random(f"calibration:{GRAINE_BOOTSTRAP}")
    tirees = sorted(statistics.median(rng.choices(valeurs, k=len(valeurs))) for _ in range(TIRAGES))
    return statistics.median(valeurs), tirees[int(0.025 * TIRAGES)], tirees[int(0.975 * TIRAGES) - 1]


def lire_banc(chemin_1: str, chemin_2: str) -> tuple[list[dict], dict]:
    """Les passages de Wisp du banc : un dict par passage, et les contrôles de la lecture."""
    c1, c2 = _ouvrir(chemin_1), _ouvrir(chemin_2)
    jetons_1 = {r[0] for r in c1.execute("select session_token from runs")}
    jetons_2 = {r[0] for r in c2.execute("select session_token from runs")}
    controle = {"passages_lancement_35": len(jetons_1), "passages_lancement_45": len(jetons_2),
                "lancement_35_inclus_dans_45": jetons_1 <= jetons_2}  # fmt: skip
    evenements: dict[str, dict[str, int]] = defaultdict(lambda: {"emis": 0, "bloque": 0})
    for jeton, decision in c2.execute(
        "select session_token, decision from decisions where decision in ('emis', 'bloque')"
    ):
        evenements[jeton][decision] += 1
    serveur: dict[str, int] = defaultdict(int)
    for jeton, n in c2.execute(  # requêtes vues par le serveur, hors télémétrie du labo
        "select session_token, count(*) from observations_http where source = 'frontal' and path != '/lab/collecte' group by 1"
    ):
        serveur[jeton] = n
    requete = """select json_extract(e.configuration, '$.moteur'), r.protection, r.issue, r.duration_ms, r.drapeaux,
                        m.cpu_time_ms, m.memory_usage, r.session_token, r.is_warmup
                 from runs r join engines e on e.id = r.engine_id left join metrics m on m.run_id = r.id
                 where e.name = 'wisp'"""
    passages = []
    for moteur, niveau, issue, duree, drapeaux, cpu, memoire, jeton, chauffe in c2.execute(requete):
        banc = (json.loads(drapeaux).get("details_scenario") or {}).get("banc") or {}
        cout = banc.get("cout") or {}
        passages.append({
            "moteur": moteur, "niveau": niveau, "issue": issue, "duree_ms": duree, "cpu_ms": cpu, "memoire_mo": memoire,
            "pages": cout.get("requetes") or 0, "octets": cout.get("octets") or 0, "defis": evenements[jeton]["emis"],
            "refus": evenements[jeton]["bloque"], "requetes_serveur": serveur[jeton], "chauffe": bool(chauffe),
            "lancement": 35 if jeton in jetons_1 else 45,
        })  # fmt: skip
    controle["passages_wisp"] = len(passages)
    return [p for p in passages if not p["chauffe"]], controle


def lire_reel(chemin_memoire: str, dossier_resumes: Path) -> dict:
    """L'essai réel : épisodes de lecture rapide (nombres seulement) et résumés de passe."""
    c = _ouvrir(chemin_memoire)
    lignes = c.execute(
        "select action, cout_ms, cout_octets, cout_requetes, issue, motif, hote from episodes_reel where tentative = 1"
    ).fetchall()
    hotes = {h: i for i, h in enumerate(sorted({r[6] for r in lignes}))}  # hôtes rendus anonymes : A, B, C…
    resume = {"passes": 0, "pages": 0, "blocages": 0, "duree_s": [], "latence_ms": []}
    for f in sorted(dossier_resumes.glob("recolte-*/passe-001/resume.json")):
        d = json.loads(f.read_text(encoding="utf-8"))
        resume["passes"] += 1
        resume["pages"] += d["pages"]["faites"]
        for h in d["debit"].values():
            resume["blocages"] += h["blocages_total"]
            resume["latence_ms"].append(h["latence_ms"])
        debut, fin = (date.fromisoformat(d[k][:10]) for k in ("debut", "fin"))
        assert debut == fin
        from datetime import datetime

        resume["duree_s"].append(
            (datetime.fromisoformat(d["fin"]) - datetime.fromisoformat(d["debut"])).total_seconds()
        )
    return {"episodes": [{"cran": r[0], "ms": r[1], "octets": r[2], "requetes": r[3], "issue": r[4], "motif": r[5],
                          "hote": "ABCDEFGH"[hotes[r[6]]]} for r in lignes], "resume": resume}  # fmt: skip


def calculer(passages: list[dict], reel: dict) -> dict:
    """Toutes les mesures de la table, avec leurs intervalles."""
    sortie: dict = {"crans": {}, "niveaux": {}, "reel": {}}
    # ── Coûts par page des passages complets (21 pages lues, extraction réussie) ───────────────────────────
    for moteur, cran in MOTEUR_DU_CRAN.items():
        complets = [
            p
            for p in passages
            if p["moteur"] == moteur and p["pages"] == PAGES_VITRINE and p["issue"] == "extraction_reussie"
        ]
        s = mediane_ic([p["duree_ms"] / 1000 / PAGES_VITRINE for p in complets])
        cpu = mediane_ic([p["cpu_ms"] / PAGES_VITRINE for p in complets if p["cpu_ms"] is not None])
        mem = mediane_ic([p["memoire_mo"] for p in complets if p["memoire_mo"] is not None])
        octets = mediane_ic([p["octets"] / PAGES_VITRINE for p in complets])
        serveur = mediane_ic([p["requetes_serveur"] / PAGES_VITRINE for p in complets])
        sortie["crans"][cran] = {"banc": {"passages": len(complets), "secondes_par_page": s, "cpu_ms_par_page": cpu,
                                          "memoire_pic_mo": mem, "octets_par_page": octets, "requetes_serveur_par_page": serveur}}  # fmt: skip
    # ── Taux de défi et de refus selon le niveau de protection ────────────────────────────────────────────
    for moteur, cran in MOTEUR_DU_CRAN.items():
        for niveau in NIVEAUX:
            ps = [p for p in passages if p["moteur"] == moteur and p["niveau"] == niveau]
            if not ps:
                continue
            n = len(ps)
            defi_non_valide = sum(p["issue"] == "challenge_non_valide" for p in ps)
            bloque = sum(p["issue"] == "bloque" for p in ps)
            reussi = sum(p["issue"] == "extraction_reussie" for p in ps)
            sortie["niveaux"][f"{cran}|{niveau}"] = {
                "passages": n, "reussis": reussi, "defi_non_valide": defi_non_valide, "bloques": bloque,
                "autres": n - reussi - defi_non_valide - bloque,
                "wilson_defi_non_valide": wilson(defi_non_valide, n), "wilson_reussi": wilson(reussi, n),
                "defis_emis_par_passage": statistics.fmean(p["defis"] for p in ps),
                "refus_par_passage": statistics.fmean(p["refus"] for p in ps),
                "secondes_par_page": statistics.median(p["duree_ms"] / 1000 / PAGES_VITRINE for p in ps if p["pages"] == PAGES_VITRINE) if any(p["pages"] == PAGES_VITRINE for p in ps) else None,
                "secondes_du_passage": statistics.median(p["duree_ms"] / 1000 for p in ps),
            }  # fmt: skip
    # Part des tentatives `rapide` qui obtiennent un défi sur les niveaux protégés
    http_proteges = [p for p in passages if p["moteur"] == "http" and p["niveau"] in PROTEGES]
    defis = sum(p["issue"] == "challenge_non_valide" for p in http_proteges)
    sortie["defi_si_rapide_insuffisant"] = {
        "k": defis,
        "n": len(http_proteges),
        "wilson": wilson(defis, len(http_proteges)),
    }
    http_libres = [p for p in passages if p["moteur"] == "http" and p["niveau"] in SANS_DEFI]
    sortie["rapide_sans_defi"] = {
        "k": sum(p["issue"] == "extraction_reussie" for p in http_libres),
        "n": len(http_libres),
    }
    nav_non_identite = [
        p for p in passages if p["moteur"] == "navigateur" and p["niveau"] in ("01", "02", "03", "04", "05")
    ]
    sortie["navigateur_echecs_sans_monde_partage"] = {
        "k": sum(p["issue"] != "extraction_reussie" for p in nav_non_identite),
        "n": len(nav_non_identite),
    }
    nav_partage = [p for p in passages if p["moteur"] == "navigateur" and p["niveau"] in ("06", "endurance")]
    sortie["navigateur_echecs_monde_partage"] = {
        "k": sum(p["issue"] != "extraction_reussie" for p in nav_partage),
        "n": len(nav_partage),
    }
    # ── L'essai réel ─────────────────────────────────────────────────────────────────────────────────────
    eps = [e for e in reel["episodes"] if e["cran"] == "rapide"]
    ms = [e["ms"] for e in eps]
    par_hote = defaultdict(list)
    for e in eps:
        par_hote[e["hote"]].append(e["ms"])
    sortie["reel"] = {
        "episodes": len(eps), "hotes": len(par_hote), "issues_ok": sum(e["issue"] == "ok" for e in eps),
        "secondes": tuple(x / 1000 for x in mediane_ic(ms)), "secondes_moyenne": statistics.fmean(ms) / 1000,
        "secondes_par_hote": {h: statistics.median(v) / 1000 for h, v in sorted(par_hote.items())},
        "octets": mediane_ic([e["octets"] for e in eps]), "octets_moyenne": statistics.fmean(e["octets"] for e in eps),
        "requetes": statistics.fmean(e["requetes"] for e in eps),
        "limites_ou_refus": sum(e["issue"] in ("bloque", "limite", "defi") for e in eps),
        "wilson_limites_ou_refus": wilson(sum(e["issue"] in ("bloque", "limite", "defi") for e in eps), len(eps)),
        "resume": {"passes": reel["resume"]["passes"], "pages": reel["resume"]["pages"], "blocages": reel["resume"]["blocages"],
                   "duree_passe_s": (min(reel["resume"]["duree_s"]), max(reel["resume"]["duree_s"])),
                   "latence_ms": (min(reel["resume"]["latence_ms"]), max(reel["resume"]["latence_ms"]))},
    }  # fmt: skip
    return sortie


def construire_table(m: dict, aujourdhui: str) -> dict:
    """La table lue par le simulateur : une valeur retenue par cran et par grandeur, avec sa source."""
    banc, reel = m["crans"], m["reel"]
    nav = banc["navigateur"]["banc"]
    crans = {
        "rapide": {
            "secondes": round(reel["secondes"][0], 4), "octets": int(reel["octets"][0]), "requetes": 1,
            "source": "essai réel du 02/12 (épisodes réels, lecture rapide) : médiane du coût d'une tentative",
        },
        "navigateur": {
            "secondes": round(nav["secondes_par_page"][0], 3), "octets": int(nav["octets_par_page"][0]), "requetes": 1,
            "source": "banc, Wisp navigateur, passages complets de 21 pages (lancements 35 et 45) : durée du passage ÷ 21",
        },
        "navigateur-identite": {
            "secondes": round(nav["secondes_par_page"][0] * RATIO_IDENTITE, 3), "octets": int(nav["octets_par_page"][0]), "requetes": 1,
            "source": f"NON MESURÉ : coût du navigateur mesuré × {str(round(RATIO_IDENTITE, 3)).replace('.', ',')} (rapport des anciennes valeurs 1,4 / 1,2)",
        },
    }  # fmt: skip
    return {
        "version": 1, "date": aujourdhui, "crans": crans,
        "defi_si_rapide_insuffisant": round(m["defi_si_rapide_insuffisant"]["k"] / m["defi_si_rapide_insuffisant"]["n"], 4),
        "mesures": m,
    }  # fmt: skip


def _fmt(v: float, d: int = 3) -> str:
    return f"{v:.{d}f}".replace(".", ",")


def _ic(t: tuple[float, float, float], d: int = 3) -> str:
    return f"[{_fmt(t[1], d)} ; {_fmt(t[2], d)}]"


def ecrire_document(table: dict, controle: dict, chemin: Path, aujourdhui: str) -> None:
    m = table["mesures"]
    banc, reel = m["crans"], m["reel"]
    nav = banc["navigateur"]["banc"]
    old = ANCIENNE
    L: list[str] = [
        f"# Calibration du simulateur de Wisp sur des mesures réelles ({aujourdhui})", "",
        "Ce document est **écrit par** `scripts/calibrer_simulateur.py` : on ne le retouche pas à la main. Les constantes de coût du simulateur",
        "(objectifs v2, section 3 : `rapide` 0,05 s, `navigateur` 1,2 s, `navigateur-identite` 1,4 s, 1 requête) étaient posées au jugé ;",
        "elles sont remplacées par la table `src/wisp/ia/calibration_simulateur.json`, que le simulateur lit. L'ancienne valeur reste",
        "disponible (`wisp.ia.calibration.ANCIENNE`) pour comparer. `docs/ia/objectifs-et-metriques-v2.md` n'est pas retouché.", "",
        "## Sources (lecture seule, nombres seulement)", "",
        f"- **Banc du labo**, lancement 35 ({controle['passages_lancement_35']} passages) et lancement 45 ({controle['passages_lancement_45']} passages ; "
        f"le 45 contient le 35 : {'vérifié par les jetons de session' if controle['lancement_35_inclus_dans_45'] else 'NON VÉRIFIÉ'}). "
        f"On ne garde que les passages de Wisp ({controle['passages_wisp']}), hors chauffe. Base ouverte en `mode=ro`.",
        "  Un « passage » lit la vitrine du labo (21 pages) ; il est classé réussi, défi non validé, bloqué… par le labo. Le banc est local : aucune latence réseau.",
        f"- **Essai réel du client (02/12)** : {reel['episodes']} épisodes réels de lecture rapide sur {reel['hotes']} hôtes (rendus anonymes), {reel['resume']['passes']} passes,"
        f" {reel['resume']['pages']} pages ; mémoire de Wisp et `resume.json` des passes. Aucun contenu, aucun nom d'hôte copié.", "",
        "Intervalles : médiane et bootstrap à 95 % (2 000 tirages, graine 20261203) sur les passages (banc) ou les épisodes (essai réel) ; "
        "Wilson à 95 % pour les proportions. Le bootstrap des épisodes réels ignore la dépendance entre pages d'un même hôte (3 hôtes seulement) : "
        "l'intervalle est trop étroit, la dispersion entre hôtes est donnée à côté.", "",
        "## 1. Coûts par cran : ancienne valeur, valeur mesurée, écart", "",
        "| Grandeur | Cran | Ancienne valeur | Valeur retenue | Écart | Intervalle 95 % | Source |",
        "|---|---|---|---|---|---|---|",
    ]  # fmt: skip
    r_s = reel["secondes"]
    r_o = reel["octets"]
    ecart = lambda a, b: f"{100 * (b - a) / a:+.0f} %".replace(".", ",")  # noqa: E731
    id_s = table["crans"]["navigateur-identite"]["secondes"]
    L += [
        f"| Secondes par tentative | rapide | {_fmt(old.secondes['rapide'], 2)} | **{_fmt(r_s[0])}** | {ecart(old.secondes['rapide'], r_s[0])} | {_ic(r_s)} | essai réel, {reel['episodes']} épisodes ; par hôte {', '.join(_fmt(v) for v in reel['secondes_par_hote'].values())} |",
        f"| Secondes par tentative | navigateur | {_fmt(old.secondes['navigateur'], 2)} | **{_fmt(nav['secondes_par_page'][0])}** | {ecart(old.secondes['navigateur'], nav['secondes_par_page'][0])} | {_ic(nav['secondes_par_page'])} | banc, {nav['passages']} passages complets |",
        f"| Secondes par tentative | navigateur-identité | {_fmt(old.secondes['navigateur-identite'], 2)} | **{_fmt(id_s)}** (non mesuré) | {ecart(old.secondes['navigateur-identite'], id_s)} | — | extrapolé : navigateur mesuré × {_fmt(RATIO_IDENTITE)} ; aucun passage du banc ne le sépare du navigateur |",
        f"| Octets par tentative | rapide | {old.octets['rapide']} | **{int(r_o[0])}** | {ecart(old.octets['rapide'], r_o[0])} | [{int(r_o[1])} ; {int(r_o[2])}] | essai réel (moyenne {int(reel['octets_moyenne'])}) ; le banc donne {int(banc['rapide']['banc']['octets_par_page'][0])} octets par page (vitrine légère) |",
        f"| Octets par tentative | navigateur | {old.octets['navigateur']} | **{int(nav['octets_par_page'][0])}** | {ecart(old.octets['navigateur'], nav['octets_par_page'][0])} | {_ic(nav['octets_par_page'], 0)} | banc : taille du DOM rendu de la vitrine (pas des octets réseau) ; aucune mesure réelle |",
        f"| Requêtes journalisées par tentative | tous | 1 | **1** | 0 % | [{_fmt(reel['requetes'], 2)}] | Wisp en journalise une par tentative (essai réel : moyenne {_fmt(reel['requetes'], 2)} ; banc : requêtes de l'outil = pages lues) |",
        f"| Requêtes vues par le serveur, par page | rapide | 1 | {_fmt(banc['rapide']['banc']['requetes_serveur_par_page'][0], 1)} | — | {_ic(banc['rapide']['banc']['requetes_serveur_par_page'], 1)} | banc, serveur du labo (hors télémétrie du labo) — **information, non appliquée** |",
        f"| Requêtes vues par le serveur, par page | navigateur | 1 | {_fmt(nav['requetes_serveur_par_page'][0], 1)} | {ecart(1, nav['requetes_serveur_par_page'][0])} | {_ic(nav['requetes_serveur_par_page'], 1)} | banc, serveur du labo — **information, non appliquée** : la mémoire de Wisp compte 1 requête par page, quel que soit le cran |",
        f"| Processeur par page (ms) | rapide | non modélisé | {_fmt(banc['rapide']['banc']['cpu_ms_par_page'][0], 1)} | — | {_ic(banc['rapide']['banc']['cpu_ms_par_page'], 1)} | banc, passage Wisp lancé à part (comparable) |",
        f"| Processeur par page (ms) | navigateur | non modélisé | {_fmt(nav['cpu_ms_par_page'][0], 1)} | — | {_ic(nav['cpu_ms_par_page'], 1)} | banc |",
        f"| Mémoire (pic, Mo) | rapide | non modélisé | {_fmt(banc['rapide']['banc']['memoire_pic_mo'][0], 0)} | — | {_ic(banc['rapide']['banc']['memoire_pic_mo'], 0)} | banc |",
        f"| Mémoire (pic, Mo) | navigateur | non modélisé | {_fmt(nav['memoire_pic_mo'][0], 0)} | — | {_ic(nav['memoire_pic_mo'], 0)} | banc |",
        "",
        "Lecture : le simulateur sous-estimait le cran `rapide` d'un facteur "
        f"{_fmt(r_s[0] / old.secondes['rapide'], 1)} (réseau réel) et le navigateur d'un facteur {_fmt(nav['secondes_par_page'][0] / old.secondes['navigateur'], 1)}. "
        "Le rapport entre les deux crans passe de 24 à "
        f"{nav['secondes_par_page'][0] / r_s[0]:.0f} : le coût en secondes pèse 0,001 par seconde, donc l'écart de récompense entre `rapide` et `navigateur` "
        f"passe de {_fmt(0.001 * (old.secondes['navigateur'] - old.secondes['rapide']), 4)} à {_fmt(0.001 * (nav['secondes_par_page'][0] - r_s[0]), 4)} par page, "
        "toujours bien en dessous de la valeur d'une page récoltée (1,0). Les processeur et mémoire ne sont pas dans la récompense : publiés pour la suite.", "",
        "Limites : (1) le banc est local, le cran navigateur n'a donc **aucune mesure réelle** (l'essai réel ne contient que des lectures rapides) ; les secondes du navigateur ne contiennent pas de latence réseau. "
        "(2) La durée d'un passage du banc va du lancement à la fin (démarrage du navigateur compris, environ 10 s sur 165 s selon le rapport du lancement 45). "
        "(2 bis) Le coût d'une tentative du navigateur comprend le geste humain après la page (`interaction_post_page`, 2,8 à 7,2 s selon `moteur.py`), actif par défaut et dans le banc ; "
        "la mesure Chrome du faux site le désactive (rapport `decision-partie2-calibre-chrome-*.md` : 0,026 s par tentative) : ces deux chiffres ne se contredisent pas, ils ne mesurent pas la même chose. "
        "(3) `navigateur-identite` n'est pas séparé du navigateur dans le banc : sa valeur est extrapolée et le dit. "
        "(4) Les rythmes, limites de débit et bannissements du simulateur ne sont pas calibrés : aucun blocage dans l'essai réel "
        f"({reel['limites_ou_refus']} sur {reel['episodes']} épisodes ; Wilson 95 % [{_fmt(100 * reel['wilson_limites_ou_refus'][0], 1)} % ; {_fmt(100 * reel['wilson_limites_ou_refus'][1], 1)} %]) "
        f"ni dans les {reel['resume']['pages']} pages des résumés de passe ({reel['resume']['blocages']} blocage), avec {_fmt(reel['resume']['duree_passe_s'][0] / 20, 1)} à {_fmt(reel['resume']['duree_passe_s'][1] / 20, 1)} s par page de rythme.", "",
        "## 2. Reprises après un échec", "",
        "| Grandeur | Ancienne valeur | Valeur mesurée | Source |", "|---|---|---|---|",
        "| Lectures perdues avant la lecture qui réussit (`REPRISES_APRES_ECHEC`) | 2 | 1 | rapport du lancement 45, section « Coût de l'escalade » : Wisp `auto` perd 1 lecture rapide puis lit les 21 pages au navigateur (5 passages sur 5, médiane) |",
        "", "Cette constante est dans le **modèle** (`bandit.py`, score d'un cran), pas dans le simulateur : elle n'est pas modifiée ici (le modèle évalué ne change pas). L'écart est publié.", "",
        "## 3. Taux de défi et de refus selon le niveau de protection", "",
        "Niveaux du banc : 01 à 03 sans défi ; 04 défi JavaScript ; 05 défi + CAPTCHA (clés de test) ; 06 protection complète (`06` = monde où les visites s'accumulent, "
        "`06scorr` = sans détecteur de corrélation, `endurance` = un visiteur qui revient). Un passage compte une seule fois.", "",
        "| Cran | Niveau | Passages | Réussis | Défi non validé | Bloqués | Autres | Réussi, Wilson 95 % | Défis émis par passage | Refus du serveur par passage |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]  # fmt: skip
    for cle, v in m["niveaux"].items():
        cran, niveau = cle.split("|")
        L.append(
            f"| {cran} | {niveau} | {v['passages']} | {v['reussis']} | {v['defi_non_valide']} | {v['bloques']} | {v['autres']} | "
            f"[{_fmt(100 * v['wilson_reussi'][0], 0)} % ; {_fmt(100 * v['wilson_reussi'][1], 0)} %] | {_fmt(v['defis_emis_par_passage'], 1)} | {_fmt(v['refus_par_passage'], 2)} |"
        )
    d = m["defi_si_rapide_insuffisant"]
    libre = m["rapide_sans_defi"]
    ne, nm = m["navigateur_echecs_sans_monde_partage"], m["navigateur_echecs_monde_partage"]
    L += [
        "",
        f"- **Le cran `rapide` sur une page protégée (niveaux 04 à 06) obtient un défi non validé : {d['k']} passages sur {d['n']}** "
        f"(Wilson 95 % [{_fmt(100 * d['wilson'][0], 1)} % ; {_fmt(100 * d['wilson'][1], 1)} %]), jamais une page. "
        f"Aux niveaux 01 à 03 il réussit {libre['k']} fois sur {libre['n']}. Le simulateur rendait « page vide » ou « refus 4xx » : il rend maintenant « défi » "
        f"(part {_fmt(table['defi_si_rapide_insuffisant'], 2)},`defi_si_rapide_insuffisant`).",
        f"- Le navigateur franchit les niveaux 01 à 05 : {ne['n'] - ne['k']} réussites sur {ne['n']} (échec : {ne['k']}, un échec fonctionnel du banc ; "
        f"{_fmt(100 * ne['k'] / ne['n'], 1)} %, proche des 1 % de bruit réseau du simulateur, qui est conservé).",
        f"- **Écart publié, non appliqué** : au niveau 06 en monde partagé (les visites s'accumulent) et en endurance, le navigateur échoue {nm['k']} fois sur {nm['n']} "
        f"({_fmt(100 * nm['k'] / nm['n'], 0)} %, Wilson 95 % [{_fmt(100 * wilson(nm['k'], nm['n'])[0], 0)} % ; {_fmt(100 * wilson(nm['k'], nm['n'])[1], 0)} %]) ; "
        "le simulateur, lui, fait échouer le navigateur à coup sûr sur une page qui exige `navigateur-identite`. Faire correspondre le niveau 06 à cette règle est un choix de "
        "modélisation que les mesures ne tranchent pas (et qui changerait la vérité de C3) : laissé tel quel, signalé à l’équipe.",
        "- Refus explicite (401, 451) : aucun dans le banc pour Wisp, aucun dans l'essai réel : `refus_apres` reste absent des hôtes générés.",
        "",
        "## 4. La table lue par le simulateur",
        "",
        "| Cran | Secondes | Octets | Requêtes | Source |",
        "|---|---|---|---|---|",
    ]
    for cran, v in table["crans"].items():
        L.append(f"| {cran} | {_fmt(v['secondes'])} | {v['octets']} | {v['requetes']} | {v['source']} |")
    L += ["", f"`defi_si_rapide_insuffisant` = {_fmt(table['defi_si_rapide_insuffisant'], 4)} (niveaux 04 à 06 : {d['k']}/{d['n']}).", "",
          "Régénérer : `uv run python scripts/calibrer_simulateur.py` avec les chemins des sources (voir l'en-tête du script).", ""]  # fmt: skip
    chemin.write_text("\n".join(L), encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--banc-1", required=True)
    p.add_argument("--banc-2", required=True)
    p.add_argument("--memoire", required=True)
    p.add_argument("--resumes", required=True, type=Path)
    p.add_argument("--table", type=Path, default=CHEMIN_TABLE)
    p.add_argument("--document", type=Path, default=None)
    args = p.parse_args(argv)
    aujourdhui = date.today().isoformat()
    passages, controle = lire_banc(args.banc_1, args.banc_2)
    mesures = calculer(passages, lire_reel(args.memoire, args.resumes))
    table = construire_table(mesures, aujourdhui)
    args.table.write_text(json.dumps(table, indent=1, ensure_ascii=False), encoding="utf-8")
    document = args.document or RACINE / "docs" / "essais" / f"calibration-simulateur-{aujourdhui}.md"
    ecrire_document(table, controle, document, aujourdhui)
    print(json.dumps({k: v for k, v in table["crans"].items()}, ensure_ascii=False, indent=1))
    print(f"table : {args.table}\ndocument : {document}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
