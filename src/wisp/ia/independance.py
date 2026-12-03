"""Le test d'indépendance de deux variables qualitatives (khi-deux), pour vérifier qu'un jeu de test n'a pas de lien
artificiel entre le fournisseur d'un hôte et sa famille de règles.

Le seuil est fixé **avant** de regarder un résultat (`docs/ia/objectifs-et-metriques-v3.md`) : risque α = 0,01. Une
statistique **au-dessus** du seuil rejette l'indépendance. Python pur : aucun paquet de plus.
"""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Hashable, Sequence

ALPHA = 0.01
# Valeur critique du khi-deux à α = 0,01, par nombre de degrés de liberté (table classique).
SEUIL_KHI2_PAR_DDL = {1: 6.635, 2: 9.210, 3: 11.345, 4: 13.277, 5: 15.086, 6: 16.812, 7: 18.475, 8: 20.090, 9: 21.666}


def khi2_independance(paires: Sequence[tuple[Hashable, Hashable]]) -> dict[str, float | int | bool]:
    """Khi-deux, V de Cramér et information mutuelle (en nats) d'une liste de paires (a, b), avec le seuil à α = 0,01.

    `independant` est vrai quand la statistique ne dépasse pas le seuil. Les effectifs attendus sous 5 rendent le test
    peu fiable : `effectif_attendu_min` les montre."""
    n = len(paires)
    lignes = sorted({a for a, _ in paires}, key=str)
    colonnes = sorted({b for _, b in paires}, key=str)
    if n == 0 or len(lignes) < 2 or len(colonnes) < 2:
        raise ValueError("il faut des paires et au moins deux valeurs de chaque côté")
    ddl = (len(lignes) - 1) * (len(colonnes) - 1)
    if ddl not in SEUIL_KHI2_PAR_DDL:
        raise ValueError(f"pas de seuil fixé pour {ddl} degrés de liberté")
    croises = Counter(paires)
    total_a = Counter(a for a, _ in paires)
    total_b = Counter(b for _, b in paires)
    khi2 = 0.0
    information = 0.0
    attendu_min = math.inf
    for a in lignes:
        for b in colonnes:
            attendu = total_a[a] * total_b[b] / n
            attendu_min = min(attendu_min, attendu)
            observe = croises[(a, b)]
            khi2 += (observe - attendu) ** 2 / attendu
            if observe:
                information += observe / n * math.log(observe * n / (total_a[a] * total_b[b]))
    cramer = math.sqrt(khi2 / (n * (min(len(lignes), len(colonnes)) - 1)))
    seuil = SEUIL_KHI2_PAR_DDL[ddl]
    return {
        "n": n, "khi2": khi2, "ddl": ddl, "seuil": seuil, "v_cramer": cramer, "information_mutuelle_nats": information,
        "effectif_attendu_min": attendu_min, "independant": khi2 <= seuil,
    }  # fmt: skip
