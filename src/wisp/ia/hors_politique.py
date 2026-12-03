"""Estimateurs hors politique de la **valeur immédiate** d'une décision `cran` sur des contextes fixes.

Ils répondent à une seule question : « sur les contextes de la collecte, quelle récompense moyenne aurait obtenue une
autre politique au point `cran` ? ». La valeur d'une politique **séquentielle** (qui change l'histoire de l'hôte) se
mesure par rejeu (`ablations.rejouer`) et n'est comparée à aucun de ces estimateurs.

- IPW `Σ w·r / n`, SNIPW `Σ w·r / Σ w`, doublement robuste (modèle de récompense **croisé par hôtes** : entraîné sur
  une moitié des hôtes, appliqué à l'autre). Rendus écrêtés (`CLIP`) **et** non écrêtés : l'écrêtage est un biais
  assumé, pas une garantie. Aucun estimateur n'est promis plus proche de la vérité qu'un autre sur un échantillon.
- **Refus** (`SupportInsuffisant`) si la politique évaluée met de la probabilité sur une action que la collecte n'a
  jamais pu tirer (distribution absente, nulle ou `None`) : jamais un chiffre faux avec aplomb.
- Intervalle à 95 % : bootstrap **en blocs d'hôtes** ; `ess` est la taille d'échantillon efficace `(Σw)² / Σw²`.
"""

from __future__ import annotations

import random
from collections import defaultdict
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass

from .banc import Simulateur, issue_des_regles, recompense_cran
from .jeux import EchantillonCran

CLIP = 20.0
Politique = Callable[[EchantillonCran], Mapping[str, float]]
ModeleRecompense = Callable[[EchantillonCran, str], float]


class SupportInsuffisant(ValueError):
    """La politique évaluée choisit une action que la collecte n'a pas de quoi pondérer."""


@dataclass(frozen=True)
class Estimation:
    valeur: float
    ic95: tuple[float, float]
    ess: float
    n: int
    poids_max: float
    ecretes: int


def _utiles(echantillons: Sequence[EchantillonCran]) -> list[EchantillonCran]:
    return [e for e in echantillons if e.distribution is not None]


def verifier_support(echantillons: Sequence[EchantillonCran], politique: Politique) -> None:
    """Lève `SupportInsuffisant` (avec le nombre de cas en cause) au premier jeu où π(a) > 0 et μ(a) ≤ 0."""
    cas = []
    for e in _utiles(echantillons):
        mu = e.distribution or {}
        for action, p in politique(e).items():
            if p > 0.0 and mu.get(str(action), 0.0) <= 0.0:
                cas.append((e.hote, str(action)))
    if cas:
        actions = sorted({a for _, a in cas})
        raise SupportInsuffisant(
            f"{len(cas)} cas sur {len(_utiles(echantillons))} : la politique évaluée choisit une action de probabilité "
            f"journalisée nulle ou absente ({', '.join(actions)}) ; aucune estimation"
        )


def _estimer(
    genre: str,
    echantillons: Sequence[EchantillonCran],
    politique: Politique,
    modele_recompense: ModeleRecompense | None,
    clip: float | None,
    graine: int,
    tirages: int,
) -> Estimation:
    utiles = _utiles(echantillons)
    if not utiles:
        raise SupportInsuffisant("aucun échantillon à distribution connue")
    if genre == "dr" and modele_recompense is None:
        raise ValueError("le doublement robuste demande un modèle de récompense")
    verifier_support(utiles, politique)
    par_hote: dict[str, list[float]] = defaultdict(lambda: [0.0, 0.0, 0.0, 0.0])  # n, Σ terme, Σ w, Σ w²
    poids_max, ecretes = 0.0, 0
    for e in utiles:
        pi = politique(e)
        mu = (e.distribution or {})[e.action]
        w = float(pi.get(e.action, 0.0)) / mu
        if clip is not None and w > clip:
            w, ecretes = clip, ecretes + 1
        poids_max = max(poids_max, w)
        if genre == "dr":
            assert modele_recompense is not None
            terme = sum(float(p) * modele_recompense(e, str(a)) for a, p in pi.items() if p > 0.0)
            terme += w * (e.recompense - modele_recompense(e, e.action))
        else:
            terme = w * e.recompense
        h = par_hote[e.hote]
        h[0] += 1
        h[1] += terme
        h[2] += w
        h[3] += w * w

    def valeur(parts: Sequence[Sequence[float]]) -> float:
        n, terme, w = (sum(p[i] for p in parts) for i in (0, 1, 2))
        diviseur = w if genre == "snipw" else n
        return terme / diviseur if diviseur else 0.0

    blocs = [par_hote[h] for h in sorted(par_hote)]
    rng = random.Random(f"hors-politique:{graine}")
    tires = sorted(valeur([rng.choice(blocs) for _ in blocs]) for _ in range(tirages))
    ic = (tires[int(0.025 * tirages)], tires[min(int(0.975 * tirages), tirages - 1)])
    somme_w, somme_w2 = sum(b[2] for b in blocs), sum(b[3] for b in blocs)
    return Estimation(
        valeur=valeur(blocs),
        ic95=ic,
        ess=somme_w * somme_w / somme_w2 if somme_w2 else 0.0,
        n=len(utiles),
        poids_max=poids_max,
        ecretes=ecretes,
    )


def ipw(
    echantillons: Sequence[EchantillonCran],
    politique: Politique,
    *,
    clip: float | None = CLIP,
    graine: int = 20261203,
    tirages: int = 1000,
) -> Estimation:
    return _estimer("ipw", echantillons, politique, None, clip, graine, tirages)


def snipw(
    echantillons: Sequence[EchantillonCran],
    politique: Politique,
    *,
    clip: float | None = CLIP,
    graine: int = 20261203,
    tirages: int = 1000,
) -> Estimation:
    return _estimer("snipw", echantillons, politique, None, clip, graine, tirages)


def doublement_robuste(
    echantillons: Sequence[EchantillonCran],
    politique: Politique,
    *,
    modele_recompense: ModeleRecompense | None = None,
    clip: float | None = CLIP,
    graine: int = 20261203,
    tirages: int = 1000,
) -> Estimation:
    modele = modele_recompense or modele_recompense_croise(echantillons, graine)
    return _estimer("dr", echantillons, politique, modele, clip, graine, tirages)


def modele_recompense_croise(echantillons: Sequence[EchantillonCran], graine: int = 20261203) -> ModeleRecompense:
    """Le modèle de récompense du doublement robuste : une régression par action, **croisée par hôtes** (le modèle qui
    prédit un échantillon n'a jamais vu son hôte). NumPy ne sert qu'ici, à l'entraînement."""
    import numpy as np

    from .bandit import _entrainer_lineaire

    hotes = sorted({e.hote for e in echantillons})
    random.Random(f"croise:{graine}").shuffle(hotes)
    moitie = {h: i % 2 for i, h in enumerate(hotes)}
    modeles: dict[tuple[int, str], list[float]] = {}
    moyennes: dict[int, float] = {}  # repli par groupe : calculé sur l'autre moitié seulement
    for groupe in (0, 1):
        autres = [e.recompense for e in echantillons if moitie[e.hote] != groupe]
        moyennes[groupe] = sum(autres) / len(autres) if autres else 0.0
    for groupe in (0, 1):
        for action in {e.action for e in echantillons}:
            choisis = [e for e in echantillons if moitie[e.hote] != groupe and e.action == action]
            if len(choisis) < 5:
                continue
            tete = _entrainer_lineaire(
                np.array([e.contexte for e in choisis], dtype=float),
                np.array([e.recompense for e in choisis], dtype=float),
            )
            modeles[(groupe, action)] = tete.poids  # appris sur l'autre moitié, appliqué à `groupe`

    def predire(e: EchantillonCran, action: str) -> float:
        groupe = moitie.get(e.hote, 0)
        poids = modeles.get((groupe, action))
        return moyennes[groupe] if poids is None else sum(a * b for a, b in zip(poids, e.contexte, strict=True))

    return predire


def valeur_immediate_vraie(sim: Simulateur, echantillons: Sequence[EchantillonCran], politique: Politique) -> float:
    """La vérité de contrôle : sur **les mêmes contextes**, l'espérance de la récompense de la politique, calculée avec
    les règles cachées du simulateur. L'état qui ne dépend pas du cran (limite, refus, bannissement : lus dans le
    motif journalisé) est conservé ; le bruit réseau est compté en espérance."""
    total = 0.0
    for e in echantillons:
        regle = sim.cran_suffisant(e.hote, e.type_page, e.jour)
        for action, p in politique(e).items():
            if p <= 0.0:
                continue
            assert sim.calibration is not None
            ms = int(sim.calibration.secondes[str(action)] * 1000)
            if e.motif in ("retry_after", "refus_explicite", "bannissement"):
                issue = "limite" if e.motif == "retry_after" else "bloque"
                r = recompense_cran(issue, 1, ms)
            else:
                issue, _ = issue_des_regles(regle, str(action))
                r = (1.0 - sim.bruit_reseau) * recompense_cran(issue, 1, ms) + sim.bruit_reseau * recompense_cran(
                    "erreur_reseau", 1, ms
                )
            total += float(p) * r
    return total / len(echantillons)


def politique_deterministe(choisir: Callable[[EchantillonCran], str]) -> Politique:
    """Une politique qui met toute sa probabilité sur le cran que `choisir(échantillon)` rend."""
    return lambda e: {a: 1.0 if a == choisir(e) else 0.0 for a in e.possibles}
