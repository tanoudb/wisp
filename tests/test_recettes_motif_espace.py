"""Défaut 9 (recettes) de l'étude réelle : une valeur qu'un `motif` laisse avec une espace en bout (`"230000 "`) se
convertit en nombre : l'espace est retirée avant la conversion."""

from __future__ import annotations

import pytest
from test_recettes_champs import lire_champ


@pytest.mark.parametrize("format", ["nombre", "entier"])
def test_un_motif_qui_laisse_une_espace_finale_se_convertit(format):
    html = "<p class='ref'>R1</p><p class='v'>Prix 230000 € TTC</p>"
    valeur, alertes = lire_champ(f"{{css: '.v', motif: 'Prix (\\d+ )', format: {format}}}", html)
    assert valeur == 230000 and alertes == []


def test_un_motif_qui_laisse_une_espace_en_texte_garde_la_valeur_nettoyee():
    html = "<p class='ref'>R1</p><p class='v'>Prix 230000 € TTC</p>"
    valeur, _ = lire_champ("{css: '.v', motif: 'Prix (\\d+ )'}", html)
    assert valeur == "230000"
