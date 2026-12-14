"""Le bandit contextuel de référence : une tête par action et par point de décision, échantillonnage de Thompson.

- `cran` : une tête **multinomiale** par cran (régression logistique softmax sur `ISSUES`, ridge, Newton diagonal) ; le
  score d'un cran est le `J_attendu` des objectifs v2 (réussite − coût en requêtes − coût en secondes).
- `rythme` et `retrait` : une tête **linéaire** par action (ridge, forme fermée) qui prédit la récompense mesurée.
- NumPy ne sert qu'à l'**entraînement** (import paresseux). La décision est en Python pur : les poids sont du JSON,
  aucun pickle. Les poids sont tirés dans une loi normale à variance diagonale (approximation de Laplace) ; comme la
  variance
  est diagonale, le tirage porte directement sur le **logit** de chaque classe, de moyenne `w·x` et de variance
  `Σ var·x²` : même loi que de tirer tous les poids, pour une fraction du coût (budget : 5 ms).
- Sans permission d'explorer, la décision est **déterministe** (meilleur score moyen, propension 1,0, aucun tirage).
  Avec permission, la distribution est la fréquence de `TIRAGES_PROPENSION` tirages de Thompson (graine dérivée du
  contexte : reproductible), puis l'action est tirée dans cette distribution : la propension est exacte.
- Une action avec moins de `MIN_ECHANTILLONS` exemples n'est jamais proposée : sans tête assez entraînée, `None`
  (le moteur applique ses règles fixes).
"""

from __future__ import annotations

import hashlib
import json
import math
import random
from collections.abc import Callable, Mapping, Sequence
from typing import Any

from ..memoire.faits import Faits
from ..memoire.schema import CONTEXTE_DECISION, CRANS, ISSUES, Observation
from .banc import REPRISES_APRES_ECHEC
from .contexte import VERSION_CONTEXTE, ContexteV1, contexte_de
from .decision import ACTIONS_RETRAIT, ACTIONS_RYTHME, Decision, decision_deterministe
from .jeux import EchantillonCran, EchantillonDecision

VERSION_ARCHITECTURE = "bandit-logistique-thompson-1"
LAMBDA = 1.0
TIRAGES_PROPENSION = 64
ITERATIONS = 50
MIN_ECHANTILLONS = 30
PAR_REQUETE = 0.01
PAR_SECONDE = 0.001
POLITIQUE = "bandit-reference"


class VersionInconnue(ValueError):
    """Des poids d'une architecture ou d'une version de contexte que ce code ne connaît pas."""


def _softmax(z: Sequence[float]) -> list[float]:
    m = max(z)
    e = [math.exp(v - m) for v in z]
    s = sum(e)
    return [v / s for v in e]


def _produit(w: Sequence[float], x: Sequence[float]) -> float:
    return sum(a * b for a, b in zip(w, x, strict=True))


class TeteLogistique:
    """Une tête multinomiale : `poids` (classes × dimension) et `variance` diagonale (même forme)."""

    def __init__(self, classes: Sequence[str], poids: list[list[float]], variance: list[list[float]]) -> None:
        self.classes = tuple(classes)
        self.poids = poids
        self.variance = variance

    def logits(self, x: Sequence[float]) -> list[float]:
        return [_produit(w, x) for w in self.poids]

    def probas(self, x: Sequence[float]) -> dict[str, float]:
        return dict(zip(self.classes, _softmax(self.logits(x)), strict=True))

    def loi_des_logits(self, x: Sequence[float]) -> tuple[list[float], list[float]]:
        carre = [v * v for v in x]
        return self.logits(x), [math.sqrt(_produit(v, carre)) for v in self.variance]

    def echantillonner(self, x: Sequence[float], rng: random.Random) -> dict[str, float]:
        moyennes, ecarts = self.loi_des_logits(x)
        return dict(
            zip(self.classes, _softmax([rng.gauss(m, s) for m, s in zip(moyennes, ecarts, strict=True)]), strict=True)
        )

    def en_dict(self) -> dict[str, Any]:
        return {"type": "logistique", "classes": list(self.classes), "poids": self.poids, "variance": self.variance}

    @classmethod
    def de_dict(cls, d: Mapping[str, Any]) -> TeteLogistique:
        return cls(d["classes"], d["poids"], d["variance"])


class TeteLineaire:
    """Une tête linéaire : la récompense moyenne attendue, avec une variance diagonale sur les poids."""

    def __init__(self, poids: list[float], variance: list[float]) -> None:
        self.poids = poids
        self.variance = variance

    def moyenne(self, x: Sequence[float]) -> float:
        return _produit(self.poids, x)

    def loi(self, x: Sequence[float]) -> tuple[float, float]:
        return self.moyenne(x), math.sqrt(_produit(self.variance, [v * v for v in x]))

    def en_dict(self) -> dict[str, Any]:
        return {"type": "lineaire", "poids": self.poids, "variance": self.variance}

    @classmethod
    def de_dict(cls, d: Mapping[str, Any]) -> TeteLineaire:
        return cls(d["poids"], d["variance"])


def _entrainer_multinomiale(x: Any, y: Any, nb_classes: int) -> TeteLogistique:
    import numpy as np

    n, d = x.shape
    cible = np.zeros((n, nb_classes))
    cible[np.arange(n), y] = 1.0
    w = np.zeros((nb_classes, d))
    carre = x * x
    # Newton à borne de Böhning : la hessienne du softmax est majorée par ½·XᵀX (même matrice pour toutes les classes),
    # d'où une descente monotone, sans réglage de pas (une hessienne diagonale diverge quand les signaux sont corrélés,
    # le biais et le fournisseur par exemple).
    inverse = np.linalg.inv(0.5 * x.T @ x + LAMBDA * np.eye(d))
    for _ in range(ITERATIONS):
        z = x @ w.T
        z -= z.max(axis=1, keepdims=True)
        p = np.exp(z)
        p /= p.sum(axis=1, keepdims=True)
        pas = ((p - cible).T @ x + LAMBDA * w) @ inverse
        w -= pas
        if float(np.abs(pas).max()) < 1e-9:
            break
    z = x @ w.T
    z -= z.max(axis=1, keepdims=True)
    p = np.exp(z)
    p /= p.sum(axis=1, keepdims=True)
    variance = 1.0 / ((p * (1.0 - p)).T @ carre + LAMBDA)
    return TeteLogistique(ISSUES, w.tolist(), variance.tolist())


def _entrainer_lineaire(x: Any, y: Any) -> TeteLineaire:
    import numpy as np

    d = x.shape[1]
    w = np.linalg.solve(x.T @ x + LAMBDA * np.eye(d), x.T @ y)
    residu = float(np.mean((y - x @ w) ** 2))
    variance = max(residu, 1e-6) / ((x * x).sum(axis=0) + LAMBDA)
    return TeteLineaire(w.tolist(), variance.tolist())


class BanditReference:
    """Implémente `Decideur`. `entrainer` (NumPy) puis `decider` (Python pur) ; `en_dict` / `de_dict` : JSON."""

    nom = POLITIQUE

    def __init__(self, contexte: ContexteV1 | None = None, graine: int = 0) -> None:
        self.contexte = contexte or ContexteV1()
        self.graine = graine
        self._cran: dict[str, TeteLogistique] = {}
        self._rythme: dict[str, TeteLineaire] = {}
        self._retrait: dict[str, TeteLineaire] = {}
        self._effectifs: dict[str, int] = {}
        self._duree_s: dict[str, float] = {}

    # ── entraînement ────────────────────────────────────────────────────────────────────────────────
    def entrainer(
        self,
        echantillons: Sequence[EchantillonCran],
        *,
        rythme: Sequence[EchantillonDecision] = (),
        retrait: Sequence[EchantillonDecision] = (),
    ) -> None:
        import numpy as np

        self._cran, self._rythme, self._retrait, self._effectifs, self._duree_s = {}, {}, {}, {}, {}
        index = {issue: i for i, issue in enumerate(ISSUES)}
        for cran in CRANS:
            choisis = [e for e in echantillons if e.action == cran]
            self._effectifs[f"cran:{cran}"] = len(choisis)
            if len(choisis) < MIN_ECHANTILLONS:
                continue
            x = np.array([e.contexte for e in choisis], dtype=float)
            y = np.array([index[e.issue] for e in choisis])
            self._cran[cran] = _entrainer_multinomiale(x, y, len(ISSUES))
            self._duree_s[cran] = sum(e.cout_ms for e in choisis) / len(choisis) / 1000.0
        for point, source, tetes, actions in (
            ("rythme", rythme, self._rythme, ACTIONS_RYTHME),
            ("retrait", retrait, self._retrait, ACTIONS_RETRAIT),
        ):
            for action in actions:
                choisis = [e for e in source if e.action == str(action)]
                self._effectifs[f"{point}:{action}"] = len(choisis)
                if len(choisis) < MIN_ECHANTILLONS:
                    continue
                x = np.array([e.contexte for e in choisis], dtype=float)
                y = np.array([e.recompense for e in choisis], dtype=float)
                tetes[str(action)] = _entrainer_lineaire(x, y)

    # ── prédiction et décision (Python pur) ─────────────────────────────────────────────────────────
    @property
    def nb_parametres(self) -> int:
        total = sum(len(t.poids) * len(t.poids[0]) for t in self._cran.values())
        return total + sum(len(t.poids) for t in (*self._rythme.values(), *self._retrait.values()))

    @property
    def effectifs(self) -> dict[str, int]:
        return dict(self._effectifs)

    def predire(self, observation: Observation, faits: Faits | None, cran: str) -> dict[str, float]:
        """La distribution des issues d'un cran (moyenne des poids) ; uniforme si le cran n'a pas de tête."""
        tete = self._cran.get(cran)
        if tete is None:
            return {i: 1.0 / len(ISSUES) for i in ISSUES}
        return tete.probas(self.contexte.vectoriser(contexte_de(observation, faits)))

    def predire_echantillon(self, e: EchantillonCran) -> dict[str, float]:
        """Comme `predire`, sur un échantillon au contexte déjà vectorisé (le cran tenté, ses faits à la date)."""
        tete = self._cran.get(e.action)
        if tete is None:
            return {i: 1.0 / len(ISSUES) for i in ISSUES}
        return tete.probas(e.contexte)

    def _s_reprise(self) -> float:
        return sum(self._duree_s.values()) / len(self._duree_s) if self._duree_s else 0.0

    def _score_cran(self, cran: str, p: float) -> float:
        perdu = 1.0 - p
        s = self._duree_s.get(cran, 0.0)
        return p - PAR_REQUETE * (1.0 + perdu * REPRISES_APRES_ECHEC) - PAR_SECONDE * (s + perdu * self._s_reprise())

    def _lois(
        self, point: str, x: list[float], candidats: Sequence[Any]
    ) -> dict[str, tuple[float, Callable[[random.Random], float]]]:
        """Pour chaque action : le score moyen, et un tirage de Thompson du score."""
        sortie: dict[str, tuple[float, Callable[[random.Random], float]]] = {}
        for a in candidats:
            cle = str(a)
            # Un tirage de Thompson par action : le logit de chaque classe (cran), ou la loi du rythme et du retrait.
            tirage: Callable[[random.Random], float]
            if point == "cran":
                tete = self._cran[cle]
                moyennes, ecarts = tete.loi_des_logits(x)
                ok = [tete.classes.index(i) for i in ("ok", "304")]
                moyenne = self._score_cran(cle, sum(_softmax(moyennes)[i] for i in ok))

                def tirage_cran(rng, cle=cle, tete=tete, moyennes=moyennes, ecarts=ecarts, ok=ok):
                    p = _softmax([rng.gauss(m, s) for m, s in zip(moyennes, ecarts, strict=True)])
                    return self._score_cran(cle, sum(p[i] for i in ok))

                tirage = tirage_cran

            else:
                lineaire = (self._rythme if point == "rythme" else self._retrait)[cle]
                moyenne, ecart = lineaire.loi(x)

                def tirage_valeur(rng, moyenne=moyenne, ecart=ecart):
                    return rng.gauss(moyenne, ecart)

                tirage = tirage_valeur

            sortie[cle] = (moyenne, tirage)
        return sortie

    def _entraine(self, point: str, action: Any) -> bool:
        tetes = {"cran": self._cran, "rythme": self._rythme, "retrait": self._retrait}.get(point, {})
        return str(action) in tetes

    def decider(
        self,
        point: str,
        contexte: Mapping[str, float | str],
        possibles: Sequence,
        faits: Faits | None = None,
        *,
        exploration_permise: bool = False,
    ) -> Decision | None:
        possibles = tuple(possibles)
        candidats = [a for a in possibles if self._entraine(point, a)]
        if not candidats:
            return None
        if point != "cran" and len(candidats) < len(possibles):
            return None  # rythme et retrait : une action sans tête (trop peu d'exemples) ne se compare à rien
        x = self.contexte.vectoriser(contexte)
        ctx = {k: v for k, v in contexte.items() if k in CONTEXTE_DECISION}
        lois = self._lois(point, x, candidats)
        version = f"{POLITIQUE}@{self.version}"
        meilleur = max(candidats, key=lambda a: round(lois[str(a)][0], 12))  # égalité : le premier de `possibles`
        if not exploration_permise:
            return decision_deterministe(
                point, meilleur, possibles, ctx, politique=POLITIQUE, version_politique=version
            )
        graine = f"{self.graine}:{point}:{json.dumps([round(v, 9) for v in x])}:{[str(a) for a in possibles]}"
        rng = random.Random(graine)
        victoires = dict.fromkeys((str(a) for a in possibles), 0)
        for _ in range(TIRAGES_PROPENSION):
            gagnant = max(candidats, key=lambda a: lois[str(a)][1](rng))
            victoires[str(gagnant)] += 1
        distribution = {c: v / TIRAGES_PROPENSION for c, v in victoires.items()}
        u, cumul, action = rng.random(), 0.0, meilleur
        for a in candidats:
            cumul += distribution[str(a)]
            if u < cumul:
                action = a
                break
        if distribution[str(action)] <= 0.0:
            action = next(a for a in candidats if distribution[str(a)] > 0.0)
        return Decision(
            point=point,
            action=action,
            possibles=possibles,
            politique=POLITIQUE,
            version_politique=version,
            propension=distribution[str(action)],
            distribution=distribution,
            contexte=ctx,
        )

    # ── sérialisation (JSON, aucun pickle) ─────────────────────────────────────────────────────────
    def en_dict(self) -> dict[str, Any]:
        return {
            "architecture": VERSION_ARCHITECTURE,
            "version_contexte": VERSION_CONTEXTE,
            "groupes": list(self.contexte.groupes),
            "graine": self.graine,
            "effectifs": self._effectifs,
            "duree_s": self._duree_s,
            "cran": {c: t.en_dict() for c, t in self._cran.items()},
            "rythme": {a: t.en_dict() for a, t in self._rythme.items()},
            "retrait": {a: t.en_dict() for a, t in self._retrait.items()},
        }

    @classmethod
    def de_dict(cls, d: Mapping[str, Any]) -> BanditReference:
        if d.get("architecture") != VERSION_ARCHITECTURE:
            raise VersionInconnue(f"architecture inconnue : {d.get('architecture')!r}")
        if d.get("version_contexte") != VERSION_CONTEXTE:
            raise VersionInconnue(f"version du contexte inconnue : {d.get('version_contexte')!r}")
        modele = cls(ContexteV1(groupes=tuple(d["groupes"])), int(d["graine"]))
        modele._effectifs = {k: int(v) for k, v in d["effectifs"].items()}
        modele._duree_s = {k: float(v) for k, v in d["duree_s"].items()}
        modele._cran = {c: TeteLogistique.de_dict(t) for c, t in d["cran"].items()}
        modele._rythme = {a: TeteLineaire.de_dict(t) for a, t in d["rythme"].items()}
        modele._retrait = {a: TeteLineaire.de_dict(t) for a, t in d["retrait"].items()}
        return modele

    def empreinte_poids(self) -> str:
        brut = json.dumps(self.en_dict(), sort_keys=True, separators=(",", ":"))
        return "sha256:" + hashlib.sha256(brut.encode()).hexdigest()

    @property
    def version(self) -> str:
        return self.empreinte_poids()[7:19]
