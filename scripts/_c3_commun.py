"""Outils communs des mesures de la consolidation C3 (protocole : `docs/ia/objectifs-et-metriques-v4.md`).

Rien ici ne change le modèle : ce sont des fonctions de mesure (entraînements déterministes, décideurs hybrides, décomposition
d'une page, bootstrap par hôtes). Aucun réseau.
"""

# ruff: noqa: E501

from __future__ import annotations

import hashlib
import json
import os
import random
import sys
import zlib
from collections import defaultdict
from dataclasses import dataclass, replace
from pathlib import Path

import numpy as np

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE / "src"))

from wisp.ia.ablations import FrequenceHoteActionDecideur, Hasard, RegleFixe, RegleMemoire  # noqa: E402
from wisp.ia.banc import (  # noqa: E402
    PAR_REQUETE,
    PAR_SECONDE,
    HoteSimule,
    Periode,
    Simulateur,
    generer_hotes,
    generer_hotes_apres_gel,
)
from wisp.ia.bandit import BanditReference  # noqa: E402
from wisp.ia.calibration import charger  # noqa: E402
from wisp.ia.collecte import DEBUT_EPOQUE, Passe, collecter, faits_de_l_historique, jouer_passe  # noqa: E402
from wisp.ia.contexte import GROUPES, ContexteV1  # noqa: E402
from wisp.ia.exploration import Exploration  # noqa: E402
from wisp.ia.jeux import echantillons_cran, echantillons_decisions, jour_de  # noqa: E402
from wisp.memoire.schema import CRANS  # noqa: E402

# Une mesure refaite écrit dans de NOUVEAUX fichiers : `WISP_DATE_MESURE` (nom du gel et du rapport) et
# `WISP_SORTIE_MESURE` (JSON bruts et modèles entraînés, dont le cache est relu tel quel) les écartent des existants.
DATE = os.environ.get("WISP_DATE_MESURE", "2026-12-03")
GRAINES = tuple(range(601, 609))
PAGES, EPSILON = 40, 0.15
JOURS_ENTRAINEMENT, JOURS_EVALUATION = range(0, 3), range(3, 6)
HOTES_TEST = (305, 60)  # (premier, nombre) : questions 1, 2, 3, 4, 6 et contrôles de la 7
HOTES_Q5 = (400, 60)
HOTES_Q7 = (500, 150)
NOMBRES_COURBE = (0, 10, 50, 100, 500, 1000, 5000, 10000)
FAMILLES = ("legere", "standard", "lourde")
GEL = RACINE / "docs" / "essais" / f"gel-c3-{DATE}.json"
SORTIE = Path(os.environ.get("WISP_SORTIE_MESURE") or RACINE / "outputs" / "essais")
GRAINE_BOOTSTRAP, TIRAGES = 20261203, 2000
SEUIL_SE_VALENT, SEUIL_COMPTE = 0.001, 0.005
CLASSES = ("unique", "se_valent", "compte_peu", "compte")
# définitions de la récompense : (poids requête, poids seconde) ; `premiere` est à part
DEFINITIONS = {
    "complete": (PAR_REQUETE, PAR_SECONDE),
    "succes": (0.0, 0.0),
    "requetes": (PAR_REQUETE, 0.0),
    "temps": (0.0, PAR_SECONDE),
}
TOUTES_DEFINITIONS = (*DEFINITIONS, "premiere")


# ── Entraînements déterministes (le gel les empreinte) ─────────────────────────────────────────────────────────
def _modele(groupes, cran, rythme, retrait, g) -> BanditReference:
    contexte = ContexteV1(groupes=groupes)
    m = BanditReference(contexte, g)
    m.entrainer(cran, rythme=rythme, retrait=retrait)
    return m


def _revectoriser(echantillons, contexte: ContexteV1):
    return [replace(e, contexte=contexte.vectoriser(e.observation_contexte)) for e in echantillons]


@dataclass
class Donnees:
    """Les collectes d'entraînement d'une graine (faites une fois) et leurs échantillons."""

    graine: int
    train60: object
    train150: object
    train_ind: object
    hotes150: list

    @classmethod
    def faire(cls, g: int) -> Donnees:
        hotes150 = generer_hotes(1, 150, premier=0)
        ind = generer_hotes_apres_gel("entrainement-c3-independant", 60, premier=0, fournisseur="independant")
        return cls(
            g,
            collecter(hotes150[:60], JOURS_ENTRAINEMENT, pages=PAGES, epsilon=EPSILON, graine=g),
            collecter(hotes150, JOURS_ENTRAINEMENT, pages=PAGES, epsilon=EPSILON, graine=g),
            collecter(ind, JOURS_ENTRAINEMENT, pages=PAGES, epsilon=EPSILON, graine=g),
            hotes150,
        )


def _entrainer_sur(episodes, decisions, groupes, g, *, garder=None, nom_sous_echantillon="") -> BanditReference:
    """Un bandit sur ces épisodes ; `garder` : fraction/effectif à garder (sous-échantillon déterministe)."""
    contexte = ContexteV1(groupes=groupes)
    cran = echantillons_cran(episodes, contexte)
    ryt = echantillons_decisions(decisions, contexte, "rythme")
    ret = echantillons_decisions(decisions, contexte, "retrait")
    if garder is not None:
        rng = random.Random(f"sous-echantillon:{g}:{nom_sous_echantillon}:{garder}")
        n = min(garder, len(cran))
        part = n / len(cran) if cran else 0.0
        cran = rng.sample(cran, n)
        ryt = rng.sample(ryt, int(round(part * len(ryt))))
        ret = rng.sample(ret, int(round(part * len(ret))))
    return _modele(groupes, cran, ryt, ret, g)


def entrainer_tous(d: Donnees) -> dict[str, BanditReference]:
    """Tous les modèles de la consolidation, pour une graine. Déterministe : mêmes poids à chaque appel."""
    g = d.graine
    tous = tuple(GROUPES)
    m: dict[str, BanditReference] = {}
    ep, de = d.train60.episodes, d.train60.decisions
    m["principal:complet"] = _entrainer_sur(ep, de, tous, g)
    for retire in tous:
        m[f"principal:sans_{retire}"] = _entrainer_sur(ep, de, tuple(x for x in tous if x != retire), g)
    m["principal:sans_tout"] = _entrainer_sur(ep, de, (), g)
    for n in NOMBRES_COURBE:
        if n == 0:
            m["courbe:0"] = BanditReference(ContexteV1(), g)
        else:
            m[f"courbe:{n}"] = _entrainer_sur(
                d.train150.episodes, d.train150.decisions, tous, g, garder=n, nom_sous_echantillon="courbe"
            )
    famille_de = {h.nom: h.famille for h in d.hotes150}
    for fam in FAMILLES:
        eps = [e for e in d.train150.episodes if famille_de[e.hote] != fam]
        decs = [x for x in d.train150.decisions if famille_de[x.hote] != fam]
        m[f"famille:absente_{fam}"] = _entrainer_sur(eps, decs, tous, g)
        n_cran = len(echantillons_cran(eps, ContexteV1()))
        m[f"famille:controle_{fam}"] = _entrainer_sur(
            d.train150.episodes, d.train150.decisions, tous, g, garder=n_cran, nom_sous_echantillon=f"controle-{fam}"
        )
    m["monde:independant"] = _entrainer_sur(d.train_ind.episodes, d.train_ind.decisions, tous, g)
    m["permute:etiquettes"] = _modele_permute(d, g)
    return m


def _modele_permute(d: Donnees, g: int) -> BanditReference:
    """Le même entraînement que `principal:complet` avec les issues du point `cran` permutées au hasard : la tête ne peut rien apprendre."""
    contexte = ContexteV1()
    cran = echantillons_cran(d.train60.episodes, contexte)
    rng = random.Random(f"permutation:{g}")
    issues = [e.issue for e in cran]
    rng.shuffle(issues)
    cran = [replace(e, issue=i) for e, i in zip(cran, issues, strict=True)]
    return _modele(
        tuple(GROUPES),
        cran,
        echantillons_decisions(d.train60.decisions, contexte, "rythme"),
        echantillons_decisions(d.train60.decisions, contexte, "retrait"),
        g,
    )


def empreintes(modeles: dict[str, BanditReference]) -> dict[str, str]:
    return {k: v.empreinte_poids() for k, v in modeles.items()}


def empreinte_commune(poids: dict) -> str:
    return "sha256:" + hashlib.sha256(json.dumps(poids, sort_keys=True).encode("utf-8")).hexdigest()


def lire_gel() -> dict:
    if not GEL.is_file():
        raise SystemExit("Pas de gel : `geler` d'abord, puis le commiter, avant de tirer les hôtes de test.")
    gel = json.loads(GEL.read_text(encoding="utf-8"))
    if empreinte_commune(gel["poids"]) != gel["empreinte_commune"]:
        raise SystemExit("Le fichier de gel a été modifié : l'empreinte commune ne correspond plus aux poids.")
    return gel


def verifier_gel(gel: dict, g: int, modeles: dict[str, BanditReference]) -> None:
    attendu = gel["poids"][str(g)]
    obtenu = empreintes(modeles)
    if obtenu != attendu:
        faux = sorted(k for k in attendu if obtenu.get(k) != attendu[k])
        raise SystemExit(
            f"graine {g} : les poids ne sont pas ceux du gel ({faux[:3]}…) : le modèle évalué n'est pas le modèle gelé."
        )


def hotes_de(gel: dict, lot: tuple[int, int], fournisseur: str = "independant") -> list[HoteSimule]:
    return generer_hotes_apres_gel(gel["empreinte_commune"], lot[1], premier=lot[0], fournisseur=fournisseur)


# ── Les décideurs : hybrides par point, témoins ────────────────────────────────────────────────────────────────
class Mixte:
    """Un décideur par point de décision (`None` : le moteur applique ses règles fixes). Outil de mesure : décompose
    l'effet d'un composant en remplaçant le décideur d'un seul point."""

    version = "1"

    def __init__(self, nom: str, cran=None, rythme=None, retrait=None) -> None:
        self.nom = nom
        self._p = {"cran": cran, "rythme": rythme, "retrait": retrait}

    def decider(self, point, contexte, possibles, faits=None, *, exploration_permise=False):
        d = self._p.get(point)
        return (
            None if d is None else d.decider(point, contexte, possibles, faits, exploration_permise=exploration_permise)
        )

    def observer(self, hote, action, recompense):
        for d in {id(x): x for x in self._p.values() if x is not None}.values():
            obs = getattr(d, "observer", None)
            if obs is not None:
                obs(hote, action, recompense)


def sans_contexte(
    complet: BanditReference, sans_tout: BanditReference, *, cran=(), rythme=False, retrait=False
) -> BanditReference:
    """Le modèle complet dont certaines têtes sont remplacées par la tête de même action entraînée **sans aucun signal**
    (le biais seul : la fréquence moyenne de l'action). `cran` : liste de crans ; `rythme` / `retrait` : tous ou aucun."""
    a, b = complet.en_dict(), sans_tout.en_dict()
    for c in cran:
        if c in b["cran"]:
            a["cran"][c] = b["cran"][c]
    if rythme:
        a["rythme"] = b["rythme"]
    if retrait:
        a["retrait"] = b["retrait"]
    return BanditReference.de_dict(a)


def prealable_frequence(cran_echantillons) -> dict[str, float]:
    sortie = {}
    for a in CRANS:
        choisis = [e.recompense for e in cran_echantillons if e.action == a]
        sortie[a] = sum(choisis) / len(choisis) if choisis else 0.0
    return sortie


def politiques_principales(m: dict[str, BanditReference], cran_echantillons, g: int) -> dict:
    """Toutes les politiques évaluées pour les questions 1 à 3 (le rejeu ne change aucune d'elles)."""
    complet, tout = m["principal:complet"], m["principal:sans_tout"]
    memoire = RegleMemoire()
    p = {
        "complet": complet,
        "hasard": Hasard(g),
        "regles_fixes": RegleFixe(),
        "regles_memoire": memoire,
        "frequence_hote_action": FrequenceHoteActionDecideur(prealable_frequence(cran_echantillons)),
        "sans_memoire": m["principal:sans_memoire"],
        "sans_etat_hote": m["principal:sans_etat_hote"],
        "sans_fournisseur": m["principal:sans_fournisseur"],
        "sans_page": m["principal:sans_page"],
        "sans_tout": tout,
        # hybrides par point
        "cran_bandit_seul": Mixte("cran_bandit_seul", cran=complet),
        "cran_fixe": Mixte("cran_fixe", rythme=complet, retrait=complet),
        "rythme_fixe": Mixte("rythme_fixe", cran=complet, retrait=complet),
        "retrait_fixe": Mixte("retrait_fixe", cran=complet, rythme=complet),
        "cran_hasard": Mixte("cran_hasard", cran=Hasard(g), rythme=complet, retrait=complet),
        "autres_hasard": Mixte("autres_hasard", cran=complet, rythme=Hasard(g + 1000), retrait=Hasard(g + 2000)),
        "cran_memoire_reste_bandit": Mixte("cran_memoire_reste_bandit", cran=memoire, rythme=complet, retrait=complet),
        "cran_bandit_rythme_memoire": Mixte("cran_bandit_rythme_memoire", cran=complet, rythme=memoire),
        # blocs de paramètres remplacés par une tête sans signal
        "bloc_cran_sans_signal": sans_contexte(complet, tout, cran=CRANS),
        "bloc_rythme_sans_signal": sans_contexte(complet, tout, rythme=True),
        "bloc_retrait_sans_signal": sans_contexte(complet, tout, retrait=True),
    }
    for c in CRANS:
        p[f"tete_{c}_sans_signal"] = sans_contexte(complet, tout, cran=(c,))
    return p


# ── La décomposition d'une page ────────────────────────────────────────────────────────────────────────────────
def cout_tentative(cran: str, cal, wr: float, ws: float) -> float:
    return wr * cal.requetes[cran] + ws * int(cal.secondes[cran] * 1000) / 1000


def valeur_depart(c: int, s: int, cal, definition: str) -> float:
    """`V(c)` de la section 3 du protocole : valeur sans bruit d'un départ au cran d'indice `c`, `s` = indice du cran suffisant."""
    if definition == "premiere":
        return 1.0 if c >= s else 0.0
    wr, ws = DEFINITIONS[definition]
    if c >= s:
        return 1.0 - cout_tentative(CRANS[c], cal, wr, ws)
    return 1.0 - sum(cout_tentative(CRANS[k], cal, wr, ws) for k in range(c, s + 1))


def classe_enjeu(enjeu: float, nb_departs: int) -> str:
    if nb_departs <= 1:
        return "unique"
    if enjeu < SEUIL_SE_VALENT:
        return "se_valent"
    return "compte_peu" if enjeu < SEUIL_COMPTE else "compte"


def blocs_de(passes: list[Passe], hotes: list[HoteSimule], cal=None) -> dict[str, dict[str, float]]:
    """Par hôte : les sommes qui permettent tous les calculs de la question 1 (et leurs intervalles par bootstrap)."""
    cal = cal or charger()
    par_nom = {h.nom: h for h in hotes}
    blocs: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    for p in passes:
        b = blocs[p.hote]
        host = par_nom[p.hote]
        b["secondes_ecoulees"] += p.secondes_ecoulees  # temps écoulé complet, à part de `secondes` (coût des requêtes)
        pages: dict[str, list] = {}
        for e in p.episodes:
            pages.setdefault(e.adresse_hachee, []).append(e)
        for eps in pages.values():
            first = eps[0]
            idx = CRANS.index
            niveau, depart = idx(first.actions_possibles[0]), idx(first.action)
            s = idx(host.regles_au_jour(jour_de(first)).regles[first.type_page])
            s_perm = max(s, niveau)
            departs = range(niveau, len(CRANS))
            ok = any(e.issue == "ok" for e in eps)
            b["pages"] += 1
            b["recoltees"] += ok
            b["requetes"] += sum(e.cout_requetes for e in eps)
            b["secondes"] += sum(e.cout_ms for e in eps) / 1000
            b["depart_suffisant"] += depart == s_perm
            b["limites"] += sum(e.issue == "limite" for e in eps)
            b["bannissements"] += sum(e.motif == "bannissement" for e in eps)
            b["refus"] += sum(e.motif == "refus_explicite" for e in eps)
            b["tentatives"] += len(eps)
            for dfn in TOUTES_DEFINITIONS:
                if dfn == "premiere":
                    reel = 1.0 if first.issue == "ok" else 0.0
                else:
                    wr, ws = DEFINITIONS[dfn]
                    reel = (1.0 if ok else 0.0) - sum(e.cout_requetes * wr + e.cout_ms / 1000 * ws for e in eps)
                valeurs = [valeur_depart(c, s, cal, dfn) for c in departs]
                b[f"rec_{dfn}"] += reel
                b[f"regret_{dfn}"] += max(valeurs) - valeur_depart(depart, s, cal, dfn)
                b[f"enjeu_{dfn}"] += max(valeurs) - min(valeurs)
            vals = [valeur_depart(c, s, cal, "complete") for c in departs]
            classe = classe_enjeu(max(vals) - min(vals), len(vals))
            b[f"n_{classe}"] += 1
            b[f"regret_{classe}"] += max(vals) - valeur_depart(depart, s, cal, "complete")
            b[f"suffisant_{classe}"] += depart == s_perm
            # Hypothèse analytique (rien n'est simulé) : si les trois départs étaient permis à chaque page (le niveau ne
            # montant plus pour toute la passe), ce que l'oracle aurait de marge sur les règles fixes et sur le hasard.
            tout = [valeur_depart(k, s, cal, "complete") for k in range(len(CRANS))]
            b["hyp_regret_regles_fixes"] += max(tout) - tout[0]
            b["hyp_regret_hasard"] += max(tout) - sum(tout) / len(tout)
            b["hyp_n_compte"] += (max(tout) - min(tout)) >= SEUIL_COMPTE
            wr, ws = DEFINITIONS["complete"]
            for i, e in enumerate(eps):
                c = e.cout_requetes * wr + e.cout_ms / 1000 * ws
                if i == 0:
                    b["cout_depart"] += c
                elif idx(e.action) > idx(eps[i - 1].action):
                    b["cout_montee"] += c
                else:
                    b["cout_reprise"] += c
            b["perte_non_recoltee"] += 0.0 if ok else 1.0
    return {h: dict(v) for h, v in blocs.items()}


def departs_de(passes: list[Passe], hotes: list[HoteSimule]) -> dict[str, int]:
    """Le cran de départ choisi, par niveau atteint et cran suffisant : clés « niveau|suffisant|départ » (indices de `CRANS`)."""
    par_nom = {h.nom: h for h in hotes}
    compte: dict[str, int] = defaultdict(int)
    for p in passes:
        vus: set[str] = set()
        for e in p.episodes:
            if e.adresse_hachee in vus:
                continue
            vus.add(e.adresse_hachee)
            niveau = CRANS.index(e.actions_possibles[0])
            s = CRANS.index(par_nom[p.hote].regles_au_jour(jour_de(e)).regles[e.type_page])
            compte[f"{niveau}|{s}|{CRANS.index(e.action)}"] += 1
    return dict(compte)


def fusionner(tous: list[dict[str, dict[str, float]]]) -> dict[str, dict[str, float]]:
    """Additionne les blocs de plusieurs graines : un bloc par hôte (toutes ses graines)."""
    sortie: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    for blocs in tous:
        for h, v in blocs.items():
            for k, x in v.items():
                sortie[h][k] += x
    return {h: dict(v) for h, v in sortie.items()}


# ── Bootstrap par hôtes ────────────────────────────────────────────────────────────────────────────────────────
def _vecteur(blocs, hotes, cle):
    return np.array([blocs[h].get(cle, 0.0) for h in hotes], dtype=float)


def _tirages(n_hotes: int) -> np.ndarray:
    return np.random.default_rng(GRAINE_BOOTSTRAP).integers(0, n_hotes, size=(TIRAGES, n_hotes))


def rapport_somme(blocs, num: str, den: str = "pages") -> tuple[float, float, float]:
    """Le rapport Σnum/Σden et son IC95 (bootstrap par hôtes)."""
    hotes = sorted(blocs)
    n, d = _vecteur(blocs, hotes, num), _vecteur(blocs, hotes, den)
    idx = _tirages(len(hotes))
    r = n[idx].sum(axis=1) / np.maximum(d[idx].sum(axis=1), 1e-12)
    return float(n.sum() / max(d.sum(), 1e-12)), float(np.quantile(r, 0.025)), float(np.quantile(r, 0.975))


def ecart_somme(a, b, num: str, den: str = "pages") -> tuple[float, float, float]:
    """L'écart apparié (a − b) de Σnum/Σden et son IC95 (bootstrap par hôtes, mêmes hôtes dans a et b)."""
    hotes = sorted(set(a) & set(b))
    na, da = _vecteur(a, hotes, num), _vecteur(a, hotes, den)
    nb, db = _vecteur(b, hotes, num), _vecteur(b, hotes, den)
    idx = _tirages(len(hotes))
    r = na[idx].sum(axis=1) / np.maximum(da[idx].sum(axis=1), 1e-12) - nb[idx].sum(axis=1) / np.maximum(
        db[idx].sum(axis=1), 1e-12
    )
    return (
        float(na.sum() / max(da.sum(), 1e-12) - nb.sum() / max(db.sum(), 1e-12)),
        float(np.quantile(r, 0.025)),
        float(np.quantile(r, 0.975)),
    )


# ── Le rejeu avec oubli, hôtes personnalisés (question 5) ──────────────────────────────────────────────────────
def jouer_jours(
    hotes, jours, decideur, *, epsilon: float, graine: int, oublis: dict[str, int] | None = None, pages: int = PAGES
) -> list[Passe]:
    """Comme `collecter`, avec un oubli possible : au jour `oublis[hôte]`, la mémoire de l'hôte est effacée avant la passe
    (ce que fait `wisp memoire oublier <hôte>`)."""
    from wisp.ia.collecte import TYPES_PAGE  # noqa: PLC0415

    sim = Simulateur(list(hotes), graine, 0.01, None)
    historique: dict[str, list] = {h.nom: [] for h in hotes}
    passes = []
    for jour in jours:
        for hote in hotes:
            if oublis and oublis.get(hote.nom) == jour:
                historique[hote.nom] = []
            maintenant = DEBUT_EPOQUE + 86_400 * jour
            faits = {tp: faits_de_l_historique(historique[hote.nom], hote.nom, tp, maintenant) for tp in TYPES_PAGE}
            nom_passe = f"c3-{graine}-{hote.nom}-j{jour}"
            exploration = Exploration(epsilon, zlib.crc32(nom_passe.encode()), {}) if epsilon > 0 else None
            p = jouer_passe(
                sim,
                hote,
                jour,
                pages=pages,
                decideur=decideur,
                exploration=exploration,
                graine=graine,
                passe=nom_passe,
                faits=faits,
            )
            historique[hote.nom].extend(p.episodes)
            passes.append(p)
    return passes


def hotes_a_regles_changeantes(hotes: list[HoteSimule]) -> list[HoteSimule]:
    """Question 5 : chaque hôte change de règles au jour 4 et revient aux premières au jour 8 ; ni limite, ni bannissement, ni refus
    (le seul effet mesuré est celui du changement de règles). Quatre sortes de changement, à tour de rôle."""
    from wisp.ia.banc import REGLES_FAMILLE  # noqa: PLC0415

    paires = (("legere", "lourde"), ("lourde", "legere"), ("standard", "lourde"), ("standard", "legere"))
    sortie = []
    for i, h in enumerate(hotes):
        a, b = paires[i % 4]
        sortie.append(
            HoteSimule(h.nom, h.famille, h.fournisseur, (
                Periode(0, REGLES_FAMILLE[a]), Periode(4, REGLES_FAMILLE[b]), Periode(8, REGLES_FAMILLE[a]),
            ))
        )  # fmt: skip
    return sortie


def sorte_de_changement(i: int) -> str:
    return (
        "legere→lourde (plus cher)",
        "lourde→legere (moins cher)",
        "standard→lourde (plus cher)",
        "standard→legere (moins cher)",
    )[i % 4]


def ecrire_json(nom: str, contenu) -> Path:
    SORTIE.mkdir(parents=True, exist_ok=True)
    chemin = SORTIE / nom
    chemin.write_text(json.dumps(contenu, indent=1, default=str, ensure_ascii=False), encoding="utf-8")
    return chemin


def modeles_de(d: Donnees, gel: dict | None = None) -> dict[str, BanditReference]:
    """Les modèles d'une graine : relus du cache (poids JSON) ou entraînés ; comparés au gel s'il existe."""
    chemin = SORTIE / "modeles-c3" / f"{d.graine}.json"
    if chemin.is_file():
        brut = json.loads(chemin.read_text(encoding="utf-8"))
        m = {k: BanditReference.de_dict(v) for k, v in brut.items()}
    else:
        m = entrainer_tous(d)
        chemin.parent.mkdir(parents=True, exist_ok=True)
        chemin.write_text(json.dumps({k: v.en_dict() for k, v in m.items()}), encoding="utf-8")
    if gel is not None:
        verifier_gel(gel, d.graine, m)
    return m
