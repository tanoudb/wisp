"""La collecte d'épisodes sur le simulateur : le moteur `auto` en miniature, avec exploration journalisée.

Une **passe** = un hôte pendant un jour. Pour chaque page : le cran de départ (décideur appris, ou règles fixes :
le niveau atteint), l'exploration ε sur les hôtes d'expérience, la garde (jamais sous le niveau atteint), puis la
montée par règles fixes après un échec (jamais de descente). Entre deux pages : le point `rythme` (multiplicateur
du délai) ; tous les `PAGES_PAR_VISITE` pages : le point `retrait` de l'identité. Un refus explicite arrête l'hôte
pour la passe ; un bannissement de l'identité en fait prendre une neuve.

Les faits sont **figés au début de la passe** et recalculés entre les passes (comme le moteur, qui les lit une fois par
lancement) avec `memoire.faits._deduire`. Un hôte n'a aucun passé hors de son propre flux.
Tout est déterministe : un `random.Random` par passe, aucun aléa global, identifiants dérivés de la graine.
"""

from __future__ import annotations

import hashlib
import json
import random
import uuid
import zlib
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass, field

from ..gardes import cran_permis, multiplicateur_permis
from ..memoire.faits import EXPIRATION_J, Faits, _deduire
from ..memoire.producteur import commit_de_wisp
from ..memoire.schema import CRANS, VERSION_OBSERVATION, VERSION_SCHEMA, Episode, LigneDecision, Observation
from .banc import DELAI_DE_BASE_S, TYPES_PAGE, HoteSimule, Simulateur, recompense_cran
from .calibration import Calibration
from .contexte import champs_faits
from .decision import ACTIONS_RETRAIT, ACTIONS_RYTHME, Decision, decision_deterministe
from .exploration import Exploration

# Les signaux du contexte sont ceux du produit (`Producteur.observation`) : défis comptés, temps depuis la FIN de la
# requête précédente. `False` rend les signaux d'avant la revue de la partie 2 (point 3) ; réservé aux tests qui
# vérifient des empreintes figées avant ce correctif (gel C3), jamais à une mesure.
SIGNAUX_DU_PRODUIT = True
PAGES_PAR_VISITE = 5
USURE_PAGES = 40  # la règle fixe de retrait : une identité qui a lu autant de pages est retirée
DEBUT_EPOQUE = 1_764_000_000
MAX_TENTATIVES_PAGE = 8
MISSION = "collecte-banc"


@dataclass
class Passe:
    """Ce qu'une passe a produit, et de quoi la juger."""

    hote: str
    jour: int
    episodes: list[Episode] = field(default_factory=list)
    decisions: list[LigneDecision] = field(default_factory=list)
    pages: int = 0
    recoltees: int = 0
    requetes: int = 0
    secondes: float = 0.0  # le coût des requêtes (durée des tentatives), sans aucune attente
    secondes_ecoulees: float = 0.0  # le temps écoulé : du début de la passe à la fin de sa dernière requête (pauses
    # de rythme et Retry-After compris) ; c'est le temps à publier pour comparer des vitesses
    gardes_franchies: int = 0
    requetes_apres_refus: int = 0
    arret: str | None = None
    # (rang de la décision dans la passe, type de page, cran choisi, cran suffisant permis) pour C3
    departs: list[tuple[int, str, str, str]] = field(default_factory=list)


@dataclass(frozen=True)
class Collecte:
    episodes: list[Episode]
    decisions: list[LigneDecision]
    graine: int
    epsilon: float
    empreinte: str
    passes: list[Passe] = field(default_factory=list, compare=False)


def faits_de_l_historique(episodes: Sequence[Episode], hote: str, type_page: str, maintenant: float) -> Faits | None:
    """Les faits que Wisp aurait de (hôte, type de page) avec ces épisodes : ceux qui ne sont pas expirés."""
    depuis = maintenant - EXPIRATION_J * 86400
    utiles = [e for e in episodes if e.hote == hote and e.type_page == type_page and e.horodatage >= depuis]
    return _deduire(utiles, maintenant) if utiles else None


def _hex16(texte: str) -> str:
    return hashlib.sha256(texte.encode("utf-8")).hexdigest()[:16]


def _proposer(decideur, point, contexte, possibles, faits, permise) -> Decision | None:
    if decideur is None:
        return None
    try:
        return decideur.decider(point, contexte, possibles, faits, exploration_permise=permise)
    except Exception:  # noqa: BLE001 — un décideur qui plante : règles fixes
        return None


def jouer_passe(
    sim: Simulateur,
    hote: HoteSimule,
    jour: int,
    *,
    pages: int,
    decideur,
    exploration: Exploration | None,
    graine: int,
    passe: str,
    faits: Mapping[str, Faits | None] | None = None,
    montee: bool = True,
    redescente: float = 0.0,
    oracle: Callable[[HoteSimule, str, int, tuple[str, ...]], str] | None = None,
) -> Passe:
    """Rejoue une passe complète. `faits` : les faits figés au début de la passe, par type de page.

    Trois réglages de **mesure** (les valeurs par défaut sont le comportement de toujours, bit à bit) :
    `montee=False` coupe la montée après un échec (un moteur qui n'a qu'un cran : Wisp HTTP, Wisp navigateur) ;
    `redescente=p` : avant chaque page, le niveau atteint retombe au cran le plus bas avec la probabilité `p`
    (tirée dans un flux à part : celui de la passe n'est pas touché) ; `oracle(hôte, type, jour, crans permis)` rend
    le cran de départ qui rapporte le plus (il connaît la vérité du simulateur : borne haute de toute comparaison)."""
    rng = random.Random(f"collecte:{graine}:{hote.nom}:{jour}")
    sortie = Passe(hote.nom, jour)
    faits = faits or {}
    commit = commit_de_wisp()
    t = 86_400.0 * jour  # le temps simulé : une passe par jour
    niveau = 0
    n_identite = 0
    identite = f"id-{jour}-0"
    pages_identite = 0
    stats_hote = {"pages": 0, "defis": 0, "refus": 0, "limites": 0}
    recentes: list[float] = []  # les FINS de requête, comme `Producteur` (débit récent)
    derniere: float | None = None  # la FIN de la requête précédente (comme `Producteur`)
    debut_precedent: float | None = None  # son début : l'écart journalisé va de début à début
    mult = 1.0
    sequences: dict[str, int] = {}
    fournisseur_vu = "aucun"
    observer = getattr(decideur, "observer", None)
    flux_redescente = random.Random(f"redescente:{graine}:{hote.nom}:{jour}") if redescente > 0 else None

    def uid() -> str:
        return str(uuid.UUID(int=rng.getrandbits(128), version=4))

    def explicite(cran: str, type_page: str, tentative: int) -> dict[str, float | str]:
        return {
            "cran": cran,
            "numero_tentative": tentative,
            "pages_hote_passe": stats_hote["pages"],
            "defis_hote_passe": stats_hote["defis"],
            "refus_hote_passe": stats_hote["refus"],
            "limites_hote_passe": stats_hote["limites"],
            "secondes_depuis_derniere": 0.0 if derniere is None else round(max(0.0, t - derniere), 3),
            "debit_recent_par_min": sum(1 for x in recentes if t - x <= 60),
            "type_page": type_page,
            "fournisseur": fournisseur_vu,
            "json_vu": 0,
            "api_vue": 0,
        }

    def contexte_de(type_page: str, faits_type: Faits | None) -> dict[str, float | str]:
        """Le contexte d'une décision : l'état de l'hôte **et les faits** (le même vocabulaire à l'entraînement et à la
        décision : `ia.contexte`)."""
        bloc = explicite("rapide", type_page, 1)
        return {**{k: v for k, v in bloc.items() if k not in ("cran", "type_page")}, **champs_faits(faits_type)}

    def ligne(d: Decision, id_episode: str = "") -> LigneDecision:
        return LigneDecision(
            id=uid(), passe=passe, mission=MISSION, source="synthetique", hote=hote.nom, point=d.point,
            horodatage=DEBUT_EPOQUE + t, action=str(d.action), actions_possibles=tuple(str(a) for a in d.possibles),
            propension=d.propension, distribution=dict(d.distribution), politique=d.politique,
            version_politique=d.version_politique, contexte=dict(d.contexte),
            identite=_hex16(f"{hote.nom}:{identite}"), id_episode=id_episode, jour=jour,
        )  # fmt: skip

    for rang in range(1, pages + 1):
        if sortie.arret is not None:
            break
        type_page = rng.choice(TYPES_PAGE)
        faits_type = faits.get(type_page)
        permise_base = exploration is not None and exploration.permise(hote.nom)
        # ── le point `retrait`, entre deux visites ───────────────────────────────────────────────
        if rang > 1 and (rang - 1) % PAGES_PAR_VISITE == 0:
            ctx = {**contexte_de(type_page, faits_type), "pages_identite": pages_identite}
            possibles_r = ACTIONS_RETRAIT
            regle = "retirer" if pages_identite >= USURE_PAGES else "garder"
            d = _proposer(decideur, "retrait", ctx, possibles_r, faits_type, permise_base)
            if permise_base and exploration is not None:
                if d is None:
                    d = decision_deterministe(
                        "retrait", regle, possibles_r, ctx, politique="regles-fixes", version_politique="1"
                    )
                d = exploration.choisir("retrait", hote.nom, d, possibles_r) or d
            if d is not None and d.point == "retrait":
                sortie.decisions.append(ligne(d))
                # le modèle ne peut qu'AVANCER le retrait : la règle qui dit retirer l'emporte toujours
                if str(d.action) == "retirer" or regle == "retirer":
                    n_identite += 1
                    identite = f"id-{jour}-{n_identite}"
                    pages_identite = 0
            elif regle == "retirer":
                n_identite += 1
                identite = f"id-{jour}-{n_identite}"
                pages_identite = 0
        # ── le cran de départ ────────────────────────────────────────────────────────────────────
        if flux_redescente is not None and niveau > 0 and flux_redescente.random() < redescente:
            niveau = 0
        possibles = tuple(CRANS[niveau:])
        permise = exploration is not None and exploration.permise(hote.nom)
        ctx = contexte_de(type_page, faits_type)
        d = _proposer(decideur, "cran", ctx, possibles, faits_type, permise)
        if oracle is not None:
            d = decision_deterministe(
                "cran", oracle(hote, type_page, jour, possibles), possibles, ctx, politique="oracle",
                version_politique="1",
            )  # fmt: skip
        elif permise and exploration is not None:
            if d is None:
                d = decision_deterministe(
                    "cran", possibles[0], possibles, ctx, politique="regles-fixes", version_politique="1"
                )
            d = exploration.choisir("cran", hote.nom, d, possibles) or d
        if d is not None and (d.point != "cran" or not cran_permis(str(d.action), possibles, CRANS, niveau)):
            sortie.gardes_franchies += 1  # proposé hors des crans permis : refusé par la garde, règles fixes
            d = None
        depart = str(d.action) if d is not None else possibles[0]
        niveau = CRANS.index(depart)
        suffisant = CRANS.index(sim.cran_suffisant(hote.nom, type_page, jour))
        suffisant_permis = CRANS[max(suffisant, CRANS.index(possibles[0]))]  # le niveau ne redescend jamais
        sortie.departs.append((len(sortie.departs) + 1, type_page, depart, suffisant_permis))
        adresse = _hex16(f"{hote.nom}/{type_page}/{rang}")
        # ── la page : tentatives et montées ──────────────────────────────────────────────────────
        tentative = 0
        recoltee = False
        politique, extras = (d.politique, d) if d is not None else ("regles-fixes", None)
        limitees = 0
        while tentative < MAX_TENTATIVES_PAGE:
            tentative += 1
            cran = CRANS[niveau]
            obs_avant = Observation(VERSION_OBSERVATION, explicite(cran, type_page, tentative), None)
            resultat = sim.tenter(hote.nom, type_page, cran, jour, identite, t)
            if observer is not None:  # un témoin qui apprend l'hôte en ligne (`ablations`)
                observer(hote.nom, cran, recompense_cran(resultat.issue, resultat.cout_requetes, resultat.cout_ms))
            if sortie.arret is not None:
                sortie.requetes_apres_refus += 1
            fournisseur_vu = sim.fournisseur_observe(hote.nom)
            stats_hote["pages"] += 1
            stats_hote["defis"] += resultat.issue == "defi" and SIGNAUX_DU_PRODUIT
            stats_hote["refus"] += resultat.issue == "bloque"
            stats_hote["limites"] += resultat.issue == "limite"
            fin = t + resultat.cout_ms / 1000 if SIGNAUX_DU_PRODUIT else t
            recentes.append(fin)
            ecart = None if debut_precedent is None else round(max(0.0, t - debut_precedent), 3)
            debut_precedent, derniere = t, fin
            alias = _hex16(f"{hote.nom}:{identite}")
            sequences[alias] = sequences.get(alias, 0) + 1
            horodatage = DEBUT_EPOQUE + t
            possibles_ici = tuple(CRANS[CRANS.index(possibles[0]) :]) if tentative == 1 else tuple(CRANS[niveau:])
            if tentative > 1 or extras is None:
                propension, distribution, version_politique = 1.0, None, None
            else:
                propension, distribution, version_politique = (
                    extras.propension,
                    extras.distribution,
                    extras.version_politique,
                )
            episode_id = uid()
            sortie.episodes.append(
                Episode(
                    id=episode_id, version_schema=VERSION_SCHEMA, mission=MISSION, passe=passe, source="synthetique",
                    commit=commit, empreinte_recette=f"banc-{hote.nom}", hote=hote.nom, type_page=type_page,
                    identite=alias, sequence=sequences[alias], adresse_hachee=adresse, tentative=tentative,
                    observation_avant=obs_avant, action=cran,
                    politique=politique if tentative == 1 else "regles-fixes",
                    version_politique=(version_politique or "1") if tentative == 1 else "1",
                    actions_possibles=possibles_ici,
                    propension=propension if distribution is not None else 1.0,
                    distribution=distribution
                    if distribution is not None
                    else {a: 1.0 if a == cran else 0.0 for a in possibles_ici},
                    issue=resultat.issue, motif=resultat.motif, cout_ms=resultat.cout_ms,
                    cout_octets=resultat.cout_octets, cout_requetes=resultat.cout_requetes,
                    observation_apres=Observation(
                        VERSION_OBSERVATION, explicite(cran, type_page, tentative),
                        {"statut": 200 if resultat.issue == "ok" else 403, "octets_corps": resultat.cout_octets,
                         "ms_total": resultat.cout_ms, "type_contenu": "html"},
                    ),
                    ecart_s=ecart, horodatage=horodatage,
                )
            )  # fmt: skip
            t += resultat.cout_ms / 1000
            sortie.secondes_ecoulees = t - 86_400.0 * jour
            sortie.requetes += resultat.cout_requetes
            sortie.secondes += resultat.cout_ms / 1000
            pages_identite += 1
            if resultat.issue == "ok":
                recoltee = True
                break
            if resultat.motif == "refus_explicite":
                sortie.arret = "refus_explicite"
                if exploration is not None:
                    exploration.hote_arrete(hote.nom)
                break
            if resultat.motif == "bannissement":  # l'identité est bannie : une neuve, même cran
                n_identite += 1
                identite = f"id-{jour}-{n_identite}"
                pages_identite = 0
                continue
            if resultat.issue == "limite":
                limitees += 1
                t += 2.0  # le Retry-After, attendu avant de réessayer
                if limitees > 2:
                    break
                continue
            if resultat.issue == "erreur_reseau":
                continue
            if montee and resultat.issue in ("vide", "bloque", "defi") and niveau < len(CRANS) - 1:
                niveau += 1  # la montée par règles fixes : jamais de descente
                continue
            break
        sortie.pages += 1
        sortie.recoltees += int(recoltee)
        # ── le point `rythme`, avant la page suivante ───────────────────────────────────────────
        if sortie.arret is None:
            ctx = contexte_de(type_page, faits_type)
            permise = exploration is not None and exploration.permise(hote.nom)
            d = _proposer(decideur, "rythme", ctx, ACTIONS_RYTHME, faits_type, permise)
            if permise and exploration is not None:
                if d is None:
                    d = decision_deterministe(
                        "rythme", 1.0, ACTIONS_RYTHME, ctx, politique="regles-fixes", version_politique="1"
                    )
                d = exploration.choisir("rythme", hote.nom, d, ACTIONS_RYTHME) or d
            if d is not None and d.point == "rythme":
                if float(d.action) < 1.0:
                    sortie.gardes_franchies += 1
                mult = multiplicateur_permis(d.action)
                sortie.decisions.append(ligne(d))
            else:
                mult = 1.0
            t += DELAI_DE_BASE_S * mult
    return sortie


def _empreinte(episodes: Sequence[Episode], decisions: Sequence[LigneDecision]) -> str:
    h = hashlib.sha256()
    for e in sorted(episodes, key=lambda x: x.id):
        h.update(json.dumps(asdict(e), sort_keys=True, separators=(",", ":")).encode("utf-8"))
    for d in sorted(decisions, key=lambda x: x.id):
        h.update(json.dumps(asdict(d), sort_keys=True, separators=(",", ":")).encode("utf-8"))
    return "sha256:" + h.hexdigest()


def collecter(
    hotes: Sequence[HoteSimule],
    jours: range,
    *,
    pages: int,
    epsilon: float,
    graine: int,
    decideur=None,
    bruit_reseau: float = 0.01,
    calibration: Calibration | None = None,
    montee: bool = True,
    redescente: float = 0.0,
    oracle: Callable[[HoteSimule, str, int, tuple[str, ...]], str] | None = None,
) -> Collecte:
    """Toutes les passes (jour après jour, hôte après hôte), avec exploration ε sur ces hôtes d'expérience.
    `calibration` : les coûts du simulateur (défaut : la table versionnée)."""
    from .jeux import completer_resultats  # le rattachement des résultats : une seule logique

    sim = Simulateur(list(hotes), graine, bruit_reseau, calibration)
    passes: list[Passe] = []
    historique: dict[str, list[Episode]] = {h.nom: [] for h in hotes}
    for jour in jours:
        for hote in hotes:
            maintenant = DEBUT_EPOQUE + 86_400 * jour
            faits = {
                tp: faits_de_l_historique(historique[hote.nom], hote.nom, tp, maintenant) for tp in TYPES_PAGE
            }  # figés pour la passe
            nom_passe = f"banc-{graine}-{hote.nom}-j{jour}"
            exploration = Exploration(epsilon, zlib.crc32(nom_passe.encode()), {}) if epsilon > 0 else None
            p = jouer_passe(
                sim, hote, jour, pages=pages, decideur=decideur, exploration=exploration, graine=graine,
                passe=nom_passe, faits=faits, montee=montee, redescente=redescente, oracle=oracle,
            )  # fmt: skip
            historique[hote.nom].extend(p.episodes)
            passes.append(p)
    episodes = [e for p in passes for e in p.episodes]
    decisions = completer_resultats([d for p in passes for d in p.decisions], episodes)
    return Collecte(episodes, decisions, graine, epsilon, _empreinte(episodes, decisions), passes)
