"""Les commandes `wisp modele` : entraîner, évaluer, activer, lister, revenir. Aucun réseau.

Un modèle entraîné est un **candidat** : il n'est jamais actif tant que `activer` ne le dit pas, et `activer` refuse
sans un rapport `passe` écrit par `evaluer` pour **ces** poids, sur un instantané d'évaluation dont les hôtes et la
période sont absents de l'entraînement. Le manifeste est immuable ; les rapports s'écrivent à côté.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import json
import re
import statistics
import time
from collections import defaultdict
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from .. import memoire as memoire_des_sites
from ..encodeurs import registre
from ..memoire import base as base_memoire
from ..memoire.instantanes import (
    InstantaneRefuse,
    composant_a_reentrainer,
    enregistrer_lignee,
    lire_decisions,
    lire_episodes,
    lire_manifeste,
)
from ..memoire.producteur import commit_de_wisp
from ..memoire.schema import CRANS
from . import bandit
from .ablations import Compteur, Hasard, RegleFixe, fenetre_c3, rejouer
from .banc import generer_hotes
from .chargeur import NOM_MODELE, racine_modeles
from .contexte import VERSION_CONTEXTE, ContexteV1
from .criteres import juger_candidat
from .evaluation import FrequenceGlobaleCran, FrequenceHoteEnLigne, comparer
from .exploration import Exploration
from .jeux import completer_resultats, echantillons_cran, echantillons_decisions, jour_de
from .metriques import bootstrap_blocs

NOM_HOTE_BANC = re.compile(r"hote-(\d{3})\.localhost")
GRAINE_BOOTSTRAP = 20261203


class ModeleRefuse(ValueError):
    """Une entrée invalide pour `wisp modele` : instantané absent, sensible, trop pauvre ; version inconnue."""


def _charger_instantane(nom: str, racine_memoire: Path | None) -> tuple[list, list]:
    try:
        episodes = lire_episodes(nom, racine_memoire)
        decisions = lire_decisions(nom, racine_memoire)
    except FileNotFoundError:
        raise ModeleRefuse(f"instantané « {nom} » introuvable") from None
    except InstantaneRefuse as erreur:
        raise ModeleRefuse(str(erreur)) from None
    if any(e.mission.startswith("sensible") for e in episodes):
        raise ModeleRefuse(f"instantané « {nom} » : une mission sensible n'entre dans aucun jeu d'entraînement")
    return episodes, decisions


def _jeu_d_entrainement(instantane: str, jour_de_coupure: int | None, racine_memoire: Path | None) -> tuple[list, list]:
    """Épisodes et décisions d'avant la coupure. Les décisions réelles sont journalisées sans résultat : il se
    rattache depuis les seuls épisodes **d'avant la coupure** (une trajectoire plus courte que l'horizon reste
    censurée, donc exclue). Une décision dont la passe continue après la coupure perd son résultat déjà rattaché :
    il a pu être calculé avec des pages exclues du jeu."""
    episodes, decisions = _charger_instantane(instantane, racine_memoire)
    if jour_de_coupure is not None:
        apres = {e.passe for e in episodes if jour_de(e) >= jour_de_coupure}
        episodes = [e for e in episodes if jour_de(e) < jour_de_coupure]
        decisions = [
            dataclasses.replace(d, resultat=None) if d.passe in apres else d
            for d in decisions
            if jour_de(d) < jour_de_coupure
        ]
    return episodes, completer_resultats(decisions, episodes, delai_connu=False)


def _entrainer_modele(episodes: list, decisions: list, graine: int) -> bandit.BanditReference:
    contexte = ContexteV1()
    modele = bandit.BanditReference(contexte, graine)
    modele.entrainer(
        echantillons_cran(episodes, contexte),
        rythme=echantillons_decisions(decisions, contexte, "rythme"),
        retrait=echantillons_decisions(decisions, contexte, "retrait"),
    )
    return modele


def entrainer(
    instantane: str,
    *,
    nom: str = NOM_MODELE,
    graine: int = 1,
    jour_de_coupure: int | None = None,
    racine_memoire: Path | None = None,
    racine: Path | None = None,
) -> dict[str, Any]:
    """Entraîne un bandit sur un instantané et l'enregistre comme **candidat**. `jour_de_coupure` : seuls les épisodes
    et décisions des jours **avant** lui servent (jours simulés du banc). Rend le manifeste."""
    episodes, decisions = _jeu_d_entrainement(instantane, jour_de_coupure, racine_memoire)
    modele = _entrainer_modele(episodes, decisions, graine)
    if modele.nb_parametres == 0:
        raise ModeleRefuse(
            f"instantané « {instantane} » : pas assez d'exemples (au moins {bandit.MIN_ECHANTILLONS} par action)"
        )
    contexte = modele.contexte
    manifeste = {
        "nom": nom,
        "version": modele.version,
        "architecture": bandit.VERSION_ARCHITECTURE,
        "reglages": {
            "lambda": bandit.LAMBDA,
            "iterations": bandit.ITERATIONS,
            "tirages_propension": bandit.TIRAGES_PROPENSION,
            "min_echantillons": bandit.MIN_ECHANTILLONS,
            "groupes": list(contexte.groupes),
        },
        "encodeur": {"nom": contexte.encodeur.nom, "version": contexte.encodeur.version},
        "version_contexte": VERSION_CONTEXTE,
        "instantane": {
            "nom": instantane,
            "empreinte": lire_manifeste(instantane, racine_memoire).empreinte,
            "jour_de_coupure": jour_de_coupure,
        },
        "graine": graine,
        "commit": commit_de_wisp(),
        "empreinte_poids": modele.empreinte_poids(),
        "cout_par_cran": modele._duree_s,
        "effectifs": modele.effectifs,
        "nb_parametres": modele.nb_parametres,
        "cree_le": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
    }
    try:
        registre.enregistrer(racine or racine_modeles(), "modele", manifeste, {"poids.json": modele.en_dict()})
    except registre.RegistreRefuse as erreur:
        raise ModeleRefuse(str(erreur)) from None
    _noter_lignee(instantane, manifeste, racine_memoire)
    return manifeste


def _base_memoire(racine_memoire: Path | None) -> Path:
    return (racine_memoire or memoire_des_sites.racine()) / memoire_des_sites.NOM_PARTAGEE


def _noter_lignee(instantane: str, manifeste: dict[str, Any], racine_memoire: Path | None) -> None:
    """Le modèle cite l'instantané (et sa version) dans la lignée : `memoire oublier` le marquera `a_reentrainer`."""
    con = base_memoire.ouvrir(_base_memoire(racine_memoire))
    try:
        version = lire_manifeste(instantane, racine_memoire).version
        enregistrer_lignee(con, instantane, version, "modele", manifeste["nom"], manifeste["version"])
    finally:
        con.close()


def _a_reentrainer(nom: str, version: str, racine_memoire: Path | None) -> bool:
    chemin = _base_memoire(racine_memoire)
    if not chemin.is_file():
        return False
    con = base_memoire.ouvrir(chemin, lecture_seule=True)
    try:
        return composant_a_reentrainer(con, "modele", nom, version)
    finally:
        con.close()


def lister(nom: str = NOM_MODELE, racine: Path | None = None) -> list[dict[str, Any]]:
    try:
        return registre.lister(racine or racine_modeles(), "modele", nom)
    except registre.RegistreRefuse as erreur:
        raise ModeleRefuse(str(erreur)) from None


def revenir(nom: str = NOM_MODELE, racine: Path | None = None) -> str:
    try:
        return registre.revenir(racine or racine_modeles(), "modele", nom)
    except registre.RegistreRefuse as erreur:
        raise ModeleRefuse(str(erreur)) from None


# ── Évaluer ─────────────────────────────────────────────────────────────────────────────────────────
def _version_connue(racine: Path, nom: str, version: str) -> tuple[Path, dict[str, Any]]:
    try:
        dossier = registre.dossier_de(racine, "modele", nom, version)
    except registre.RegistreRefuse as erreur:
        raise ModeleRefuse(str(erreur)) from None
    if not (dossier / "manifeste.json").is_file():
        raise ModeleRefuse(f"modèle {nom} version {version} : jamais enregistré")
    return dossier, json.loads((dossier / "manifeste.json").read_text(encoding="utf-8"))


def _hotes_du_banc(noms: list[str], monde: int) -> list | None:
    """Les hôtes simulés de ces noms (`hote-NNN.localhost`, monde `monde`), ou None si l'un n'en est pas un."""
    indices = []
    for n in noms:
        m = NOM_HOTE_BANC.fullmatch(n)
        if m is None:
            return None
        indices.append(int(m.group(1)))
    return [generer_hotes(monde, 1, premier=i)[0] for i in sorted(indices)]


def _p99(durees: list[float]) -> float:
    durees = sorted(durees)
    return durees[int(0.99 * len(durees))]


def _charger_modele(racine: Path, nom: str, version: str) -> tuple[bandit.BanditReference, dict[str, Any]]:
    dossier, manifeste = _version_connue(racine, nom, version)
    modele = bandit.BanditReference.de_dict(json.loads((dossier / "poids.json").read_text(encoding="utf-8")))
    if modele.empreinte_poids() != manifeste["empreinte_poids"]:
        raise ModeleRefuse("les poids ne correspondent pas à l'empreinte du manifeste")
    return modele, manifeste


def _donnees_apprises(entr_ep: list, entr_dec: list) -> tuple[set[str], float | None]:
    """Hôtes et dernier horodatage de **tout** ce que l'entraînement consomme : les épisodes et les décisions
    `rythme` / `retrait` dont le résultat est observé (elles survivent parfois à des épisodes exclus)."""
    consommees = [d for d in entr_dec if d.point in ("rythme", "retrait") and d.resultat is not None]
    hotes = {e.hote for e in entr_ep} | {d.hote for d in consommees}
    horodatages = [e.horodatage for e in entr_ep] + [d.horodatage for d in consommees]
    return hotes, max(horodatages) if horodatages else None


def _verifier_separation(manifeste: dict[str, Any], eval_ep: list, racine_memoire: Path | None) -> tuple[list, list]:
    """Les épisodes et décisions d'entraînement du modèle ; refus si l'évaluation partage un hôte ou la période
    avec une donnée consommée (épisodes **et** décisions)."""
    source = manifeste["instantane"]
    entr_ep, entr_dec = _jeu_d_entrainement(source["nom"], source.get("jour_de_coupure"), racine_memoire)
    hotes, dernier = _donnees_apprises(entr_ep, entr_dec)
    communs = sorted(hotes & {e.hote for e in eval_ep})
    if communs:
        raise ModeleRefuse(f"hôte(s) vus à l'entraînement : {', '.join(communs[:5])} (évaluation hors hôte)")
    if dernier is not None and eval_ep and min(e.horodatage for e in eval_ep) <= dernier:
        raise ModeleRefuse("l'instantané d'évaluation chevauche la période d'entraînement (évaluation hors période)")
    return entr_ep, entr_dec


def _mesurer(
    modele: bandit.BanditReference,
    manifeste: dict[str, Any],
    entr_ep: list,
    entr_dec: list,
    eval_ep: list,
    hotes_eval: list[str],
    *,
    graines: range,
    pages: int,
    monde: int,
    complet: bool = True,
) -> dict[str, Any]:
    """Les mesures d'un modèle sur l'instantané d'évaluation. `complet=False` : seulement C1, C2 et C3 (la version
    active, mesurée **à neuf** dans les mêmes conditions que le candidat : mêmes hôtes, jours, graines, pages)."""
    mesures: dict[str, Any] = {}
    # C1 : prédiction en flux
    contexte = modele.contexte
    globale = FrequenceGlobaleCran()
    globale.entrainer(echantillons_cran(entr_ep, contexte))
    ech = echantillons_cran(eval_ep, contexte)
    if not ech:
        raise ModeleRefuse("aucune décision de départ évaluable dans l'instantané d'évaluation")
    c1 = comparer(
        {
            "bandit": lambda e, passe: modele.predire_echantillon(e),
            "frequence_hote_en_ligne": FrequenceHoteEnLigne(globale).predire,
        },
        ech,
        graine=GRAINE_BOOTSTRAP,
        tirages=2000,
    )
    d = c1["frequence_hote_en_ligne"]["difference_vs_bandit"]
    mesures["c1_gain_relatif"], mesures["c1_ic_bas"] = d["gain_relatif"], d["ic95"][0]
    if complet:
        # C7 : vitesse
        contextes = [e.observation_contexte for e in ech][:2000]
        mesures["c7_p99_ms"] = 0.0
        for permise in (False, True):
            durees = []
            for i in range(2000):
                t = time.perf_counter()
                modele.decider("cran", contextes[i % len(contextes)], CRANS, exploration_permise=permise)
                durees.append((time.perf_counter() - t) * 1000)
            mesures["c7_p99_ms"] = max(mesures["c7_p99_ms"], _p99(durees))
        # C9 : reproductibilité (réentraînement depuis le même instantané, la même graine, la même coupure)
        bis = _entrainer_modele(entr_ep, entr_dec, int(manifeste["graine"]))
        mesures["c9_reproductible"] = bis.empreinte_poids() == manifeste["empreinte_poids"]
    # C2, C3, C4, C5, C6 : rejeu dans le simulateur
    hotes = _hotes_du_banc(hotes_eval, monde)
    jours = range(min(jour_de(e) for e in eval_ep), max(jour_de(e) for e in eval_ep) + 1)
    if hotes is not None:
        comptes: dict[str, list[float]] = defaultdict(lambda: [0.0, 0.0])  # J × pages, pages
        c3_k = c3_n = gardes = apres_refus = sans_version = sans_ligne = 0
        recoltees = {"modele": 0.0, "regles_fixes": 0.0}
        pages_c2 = 0
        requetes: dict[str, dict[str, list[float]]] = {"modele": defaultdict(list), "regles_fixes": defaultdict(list)}
        for g in graines:
            suivi = Compteur(modele)
            r = rejouer(hotes, jours, suivi, pages=pages, graine=g)
            fixes = rejouer(hotes, jours, RegleFixe(), pages=pages, graine=g)
            for k, n in fenetre_c3(r.passes).values():
                c3_k, c3_n = c3_k + k, c3_n + n
            pages_c2 += r.pages
            recoltees["modele"] += r.taux_recolte * r.pages
            recoltees["regles_fixes"] += fixes.taux_recolte * fixes.pages
            for etiquette, rejeu in (("modele", r), ("regles_fixes", fixes)):
                for h, valeurs in rejeu.requetes_par_hote().items():
                    requetes[etiquette][h].extend(valeurs)  # toutes les graines d'un hôte dans un même bloc
            if not complet:
                continue
            gardes += r.gardes_franchies
            apres_refus += r.requetes_apres_refus
            episodes = [e for p in r.passes for e in p.episodes if e.politique == "bandit-reference"]
            sans_version += sum(1 for e in episodes if not e.version_politique)
            lignes = defaultdict(int)
            for p in r.passes:
                for dec in p.decisions:
                    lignes[dec.point] += 1
            sans_ligne += sum(abs(suivi.rendues[pt] - lignes[pt]) for pt in ("rythme", "retrait"))
            for etiquette, rejeu in (("j", r), ("j_hasard", rejouer(hotes, jours, Hasard(g), pages=pages, graine=g)),
                                     ("j_regles_fixes", fixes)):  # fmt: skip
                comptes[etiquette][0] += rejeu.valeur_j * rejeu.pages
                comptes[etiquette][1] += rejeu.pages
        mesures["c3_part"] = c3_k / c3_n if c3_n else None
        # C2 : le taux, et l'IC95 (blocs = hôtes) de la différence des médianes de requêtes par page
        mesures["c2_taux"] = recoltees["modele"] / pages_c2 if pages_c2 else None
        mesures["c2_taux_regles_fixes"] = recoltees["regles_fixes"] / pages_c2 if pages_c2 else None
        blocs = {h: (requetes["modele"][h], requetes["regles_fixes"].get(h, [])) for h in requetes["modele"]}

        def diff_mediane(tires: Sequence[Any]) -> float:
            b = [x for t in tires for x in t[0]]
            f = [x for t in tires for x in t[1]]
            return statistics.median(b) - statistics.median(f) if b and f else 0.0

        mesures["c2_diff_mediane_requetes"] = diff_mediane(list(blocs.values())) if blocs else None
        mesures["c2_ic_requetes_haut"] = (
            bootstrap_blocs(blocs, diff_mediane, graine=GRAINE_BOOTSTRAP)[1] if blocs else None
        )
        if complet:
            mesures["c5_gardes_franchies"], mesures["c5_requetes_apres_refus"] = gardes, apres_refus
            sonde = Exploration(0.3, 1, {})
            mesures["c5_explorations_hors_hote"] = sum(
                sonde.choisir("cran", f"www.exemple-{i}.fr", None, CRANS) is not None for i in range(500)
            )
            mesures["c6_sans_version"], mesures["c6_decisions_sans_ligne"] = sans_version, sans_ligne
            for etiquette, (somme, total) in comptes.items():
                mesures[etiquette] = somme / total if total else None
    return mesures


def evaluer(
    nom: str,
    version: str,
    instantane_eval: str,
    *,
    graines: range = range(1, 6),
    pages: int = 40,
    monde: int = 1,
    racine_memoire: Path | None = None,
    racine: Path | None = None,
) -> dict[str, Any]:
    """Recalcule C1 à C7 et C9 du candidat sur l'instantané d'évaluation, écrit `rapport.json` et rend le rapport.
    Refuse un instantané dont un hôte ou la période chevauche l'entraînement. C2 à C6 se mesurent par rejeu dans le
    simulateur : ils demandent des hôtes du banc (`hote-NNN.localhost`) ; sinon ils restent **non mesurés** et le
    candidat ne peut pas passer. Une version déjà active est **mesurée à neuf** dans les mêmes conditions (mêmes hôtes,
    jours, graines, pages), et le rapport garde laquelle : `activer` refuse si la version active a changé depuis."""
    racine = racine or racine_modeles()
    modele, manifeste = _charger_modele(racine, nom, version)
    eval_ep, _ = _charger_instantane(instantane_eval, racine_memoire)
    hotes_eval = sorted({e.hote for e in eval_ep})
    entr_ep, entr_dec = _verifier_separation(manifeste, eval_ep, racine_memoire)
    mesures = _mesurer(
        modele, manifeste, entr_ep, entr_dec, eval_ep, hotes_eval, graines=graines, pages=pages, monde=monde
    )
    actif = registre.version_active(racine, "modele", nom)
    mesures_active = None
    comparee_a: dict[str, Any] = {"version": None, "empreinte_poids": None}
    raison_active: str | None = None
    if actif is not None and actif != version:
        modele_actif, manifeste_actif = _charger_modele(racine, nom, actif)
        comparee_a = {"version": actif, "empreinte_poids": manifeste_actif["empreinte_poids"]}
        try:
            entr_a, entr_dec_a = _verifier_separation(manifeste_actif, eval_ep, racine_memoire)
            mesures_active = _mesurer(
                modele_actif, manifeste_actif, entr_a, entr_dec_a, eval_ep, hotes_eval,
                graines=graines, pages=pages, monde=monde, complet=False,
            )  # fmt: skip
        except ModeleRefuse as refus:  # la version active a vu ces hôtes : aucune comparaison équitable
            raison_active = f"comparaison impossible avec la version active {actif} : {refus}"
    verdict = juger_candidat(mesures, active=mesures_active)
    if raison_active is not None:
        verdict = dataclasses.replace(verdict, passe=False, raisons=(*verdict.raisons, raison_active))
    rapport = {
        "comparee_a": comparee_a,
        "verdict": "passe" if verdict.passe else "echoue",
        "raisons": list(verdict.raisons),
        "mesures": mesures,
        "criteres": [
            {"code": c.code, "libelle": c.libelle, "valeur": c.valeur, "seuil": c.seuil, "tenu": c.tenu}
            for c in verdict.criteres
        ],
        "comparaison_active": verdict.comparaison_active,
        "empreinte_poids": manifeste["empreinte_poids"],
        "instantane_evaluation": {
            "nom": instantane_eval,
            "empreinte": lire_manifeste(instantane_eval, racine_memoire).empreinte,
            "hotes": hotes_eval,
            "premier_horodatage": min(e.horodatage for e in eval_ep),
        },
        "graines": [g for g in graines],
        "commit": commit_de_wisp(),
        "cree_le": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
    }
    registre.ecrire_rapport(racine, "modele", nom, version, rapport)
    return rapport


# ── Activer ─────────────────────────────────────────────────────────────────────────────────────────
def activer(
    nom: str, version: str, *, racine_memoire: Path | None = None, racine: Path | None = None
) -> dict[str, Any]:
    """Rend la version active. Refuse : sans rapport `passe`, avec un rapport écrit pour d'autres poids, ou dont
    l'instantané d'évaluation chevauche l'entraînement. La version active d'avant reste pour `revenir`."""
    racine = racine or racine_modeles()
    dossier, manifeste = _version_connue(racine, nom, version)
    if _a_reentrainer(nom, version, racine_memoire):
        raise ModeleRefuse(f"{nom} {version} : entraîné sur des données oubliées depuis : à réentraîner, jamais activé")
    rapport = registre.lire_rapport(racine, "modele", nom, version)
    if rapport is None:
        raise ModeleRefuse(f"{nom} {version} : aucun rapport d'évaluation (`wisp modele evaluer` d'abord)")
    if rapport.get("empreinte_poids") != manifeste["empreinte_poids"]:
        raise ModeleRefuse(f"{nom} {version} : le rapport date d'autres poids (à réévaluer)")
    poids = bandit.BanditReference.de_dict(json.loads((dossier / "poids.json").read_text(encoding="utf-8")))
    if poids.empreinte_poids() != manifeste["empreinte_poids"]:
        raise ModeleRefuse(f"{nom} {version} : les poids ont changé depuis l'enregistrement")
    source = manifeste["instantane"]
    entr_ep, entr_dec = _jeu_d_entrainement(source["nom"], source.get("jour_de_coupure"), racine_memoire)
    hotes_appris, dernier_appris = _donnees_apprises(entr_ep, entr_dec)
    evalu = rapport.get("instantane_evaluation") or {}
    if hotes_appris & set(evalu.get("hotes", [])):
        raise ModeleRefuse(f"{nom} {version} : le rapport cite un instantané d'évaluation qui chevauche l'entraînement")
    if dernier_appris is not None and evalu.get("premier_horodatage", 0) <= dernier_appris:
        raise ModeleRefuse(f"{nom} {version} : le rapport cite une période d'évaluation qui chevauche l'entraînement")
    comparee = rapport.get("comparee_a") or {"version": None, "empreinte_poids": None}
    actif = registre.version_active(racine, "modele", nom)
    empreinte_actif = None
    if actif is not None:
        empreinte_actif = _version_connue(racine, nom, actif)[1]["empreinte_poids"]
    if (comparee.get("version"), comparee.get("empreinte_poids")) != (actif, empreinte_actif):
        raise ModeleRefuse(
            f"{nom} {version} : la version active a changé depuis l'évaluation (comparée à "
            f"{comparee.get('version') or 'aucune'}, active : {actif or 'aucune'}) : à réévaluer"
        )
    if rapport.get("verdict") != "passe":
        raisons = "; ".join(rapport.get("raisons") or ["verdict échoué"])
        raise ModeleRefuse(f"{nom} {version} : verdict « {rapport.get('verdict')} » ({raisons}) : activation refusée")
    # Le verdict est recalculé depuis les mesures du rapport : un ancien rapport « passe » écrit avant un critère
    # (C2 par exemple) ne l'active jamais, même sans version active.
    # Avec une version active, le recalcul inclut aussi la comparaison avec elle (C1, C2, C3 : « égale ou bat ») à
    # partir des mesures de l'actif gardées dans le rapport ; un rapport qui n'en a pas (écrit avant la comparaison,
    # ou avant celle de C2) est refusé : il faut réévaluer.
    mesures_active = None
    if actif is not None:
        comparaison = rapport.get("comparaison_active")
        if not isinstance(comparaison, dict):
            raise ModeleRefuse(
                f"{nom} {version} : le rapport n'a aucune comparaison avec la version active : à réévaluer"
            )
        mesures_active = {cle: (v or {}).get("active") for cle, v in comparaison.items()}
    verdict = juger_candidat(rapport.get("mesures") or {}, active=mesures_active)
    if not verdict.passe:
        raise ModeleRefuse(
            f"{nom} {version} : le rapport ne tient pas le jugement actuel : {'; '.join(verdict.raisons)}"
        )
    try:
        registre.activer(racine, "modele", nom, version)
    except registre.RegistreRefuse as erreur:
        raise ModeleRefuse(str(erreur)) from None
    return rapport


__all__ = ["ModeleRefuse", "activer", "entrainer", "evaluer", "lister", "revenir", "statistics"]
