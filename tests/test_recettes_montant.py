"""Un bloc de prix qui colle prix remisé, ancien prix et remise : `montant: premier` (option explicite de la recette).

Sans l'option, la règle de Wisp ne change pas : plusieurs montants dans le texte donnent une valeur vide et une
alerte, jamais un des deux choisi en silence."""

from __future__ import annotations

import pytest
from test_recettes_champs import MODELE, nombre

from wisp.recettes import RecetteInvalide, lire_texte

BLOC = "259,00 € 309,00 € -16%"


def test_sans_l_option_plusieurs_montants_donnent_une_valeur_vide_et_une_alerte():
    valeur, alertes = nombre(BLOC)
    assert valeur is None
    assert len(alertes) == 1


def test_montant_seul_est_le_comportement_par_defaut():
    valeur, alertes = nombre(BLOC, ", montant: seul")
    assert valeur is None
    assert len(alertes) == 1


@pytest.mark.parametrize(
    ("texte", "attendu"),
    [
        (BLOC, 259.0),
        ("1 259,00 € 1 309,00 € -16%", 1259.0),
        ("259,00 € -16%", 259.0),
        ("259,00 €309,00 €", 259.0),
        ("259,00 €", 259.0),  # un seul montant : lu comme toujours
        ("259", 259.0),
    ],
)
def test_montant_premier_lit_le_premier_montant(texte, attendu):
    valeur, alertes = nombre(texte, ", montant: premier")
    assert valeur == attendu
    assert alertes == []


def test_montant_premier_en_entier():
    valeur, alertes = nombre("259 € 309 € -16%", ", montant: premier", format="entier")
    assert (valeur, alertes) == (259, [])


def test_montant_premier_avec_point_decimal():
    valeur, alertes = nombre("£51.77 £60.00 -14%", ", montant: premier, decimale: point")
    assert (valeur, alertes) == (51.77, [])


@pytest.mark.parametrize("texte", ["259,00 309,00", "259,00 309,00 -16%", "Page 3 de 9", "-16% 259,00 €"])
def test_montant_premier_ne_devine_pas_sans_unite_apres_le_premier_montant(texte):
    # pas d'unité après le premier nombre (ou un pourcentage en tête) : valeur vide et alerte, rien de deviné
    valeur, alertes = nombre(texte, ", montant: premier")
    assert valeur is None
    assert len(alertes) == 1


def test_montant_premier_demande_un_format_numerique():
    with pytest.raises(RecetteInvalide, match="montant"):
        lire_texte(MODELE.format(champ="{css: '.v', montant: premier}"))
    with pytest.raises(RecetteInvalide, match="montant"):
        lire_texte(MODELE.format(champ="{css: '.v', format: duree_ms, montant: premier}"))


def test_montant_inconnu_refuse():
    with pytest.raises(RecetteInvalide):
        lire_texte(MODELE.format(champ="{css: '.v', format: nombre, montant: dernier}"))
