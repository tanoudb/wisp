"""L'aller simple : la durée réelle d'une lecture de page sur ce poste, mesurée, jamais supposée.

Les tests de parallélisme (`test_lecture_avance.py`, `test_plafond_hote.py`) comparaient des durées à une latence
**nominale** en secondes absolues : sur ce poste `time.sleep(0.12)` dure 0,13 à 0,27 s selon la charge (mesuré le
13/12, Unity en batch à 410 % CPU), donc la borne tombait même sans aucun changement de code. Ils mesurent
maintenant un **aller simple** — une page lue seule sur le même faux site — et comparent à `n × aller simple` :
la borne suit le poste au lieu de le supposer.

Le client est celui du transport nu du moteur (`httpx`, `rapide.MoteurRapide._client_nu`) : une page seule, sans le
coût fixe d'une passe (CLI, état, mémoire), que les deux passes paient une fois chacune de toute façon.
"""

from __future__ import annotations

import statistics
import time

ALLER_SIMPLE_ESSAIS = 3
# Les parts d'une récolte comparées à son aller simple : `concurrence: 4` (et plus) lit plusieurs pages à la fois,
# donc bien moins de la moitié d'une récolte en série ; l'aller simple mesuré et la page que paie la récolte
# s'accordent à 2 près (le biais et le bruit de la mesure). Ces parts remplacent les bornes en secondes absolues
# (0,7 × 12 × 0,12 s tombait sous charge sans changement de code) : elles suivent le poste, elles ne le supposent pas.
PART_DU_PARALLELE = 0.55
ECART_DE_MESURE = 2.0


def aller_simple(adresse: str, essais: int = ALLER_SIMPLE_ESSAIS) -> float:
    """La médiane de `essais` lectures d'UNE page : la latence réelle du poste à cet instant (le client du transport
    nu, une connexion gardée, comme une page du moteur). Une page qui ne rend pas 200 lève : la mesure ne vaut que
    sur un site qui répond."""
    import httpx

    durees: list[float] = []
    with httpx.Client() as client:
        for _ in range(essais):
            debut = time.perf_counter()
            reponse = client.get(adresse)
            durees.append(time.perf_counter() - debut)
            assert reponse.status_code == 200, f"{adresse} : statut {reponse.status_code}"
    return statistics.median(durees)
