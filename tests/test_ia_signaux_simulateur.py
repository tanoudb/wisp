"""Revue de la partie 2, point 3 : les signaux du simulateur sont ceux que le produit calcule."""

from __future__ import annotations

import dataclasses

from wisp.ia import calibration
from wisp.ia.banc import HoteSimule, Periode, Simulateur
from wisp.ia.collecte import jouer_passe

REGLES = {"liste": "navigateur", "categorie": "navigateur", "fiche": "navigateur", "zone": "navigateur"}


class Espion:
    """Un décideur qui ne décide rien et garde le contexte reçu à chaque point `cran`."""

    def __init__(self) -> None:
        self.contextes: list[dict] = []

    def decider(self, point, contexte, possibles, faits=None, *, exploration_permise=False):
        if point == "cran":
            self.contextes.append(dict(contexte))
        return None


def _passe(pages: int):
    hote = HoteSimule("hote-000.localhost", "standard", "cloudflare", (Periode(0, REGLES),))
    cal = dataclasses.replace(calibration.charger(), defi_si_rapide_insuffisant=1.0)
    sim = Simulateur([hote], 1, bruit_reseau=0, calibration=cal)
    espion = Espion()
    passe = jouer_passe(sim, hote, 0, pages=pages, decideur=espion, exploration=None, graine=1, passe="p")
    return passe, espion, cal


def test_un_defi_est_compte_dans_le_contexte_de_la_page_suivante() -> None:
    """Après un défi puis une lecture navigateur, `defis_hote_passe` vaut 1 (il restait à 0)."""
    passe, espion, _ = _passe(2)
    assert [e.issue for e in passe.episodes] == ["defi", "ok", "ok"]  # page 1 : défi puis navigateur ; page 2 : direct
    assert espion.contextes[0]["defis_hote_passe"] == 0
    assert espion.contextes[1]["defis_hote_passe"] == 1


def test_le_temps_depuis_la_derniere_requete_se_mesure_depuis_sa_fin() -> None:
    """Une pause d'une seconde après la page 1 donne 1,0 s (et non la durée de la page + la pause)."""
    passe, espion, _ = _passe(2)
    assert espion.contextes[1]["secondes_depuis_derniere"] == 1.0
    # le `ecart_s` journalisé reste l'écart entre deux débuts, comme dans le producteur réel
    dernier_de_la_page_1, premier_de_la_page_2 = passe.episodes[1], passe.episodes[2]
    assert premier_de_la_page_2.ecart_s == round((premier_de_la_page_2.horodatage - dernier_de_la_page_1.horodatage), 3)
