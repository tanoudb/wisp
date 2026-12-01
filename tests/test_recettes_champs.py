"""Lecture des champs d'une recette : formats numériques, correspondance, adresse de la page (sans réseau)."""

import pytest

from wisp.recettes import RecetteInvalide, extraire, lire_texte

ADRESSE = "http://127.0.0.1:8765/fiche/12?a=1&b=2#haut"

MODELE = """
recette: 1
nom: essai
hotes: [127.0.0.1]
depart: [{{url: 'http://127.0.0.1:8765/fiche/12', type: fiche}}]
pages:
  fiche:
    url: '^/fiche/\\d+'
    enregistrements:
      - collection: fiches
        cle: ref
        champs:
          ref: ".ref"
          valeur: {champ}
"""


def lire_champ(champ: str, html: str = "<p class='ref'>R1</p><p class='v' data-n='x'>x</p>"):
    recette = lire_texte(MODELE.format(champ=champ))
    resultat = extraire(recette, html, ADRESSE, "fiche")
    assert resultat.enregistrements, resultat.alertes
    return resultat.enregistrements[0].donnees["valeur"], resultat.alertes


def nombre(texte: str, options: str = "", format: str = "nombre"):
    html = f"<p class='ref'>R1</p><p class='v'>{texte}</p>"
    return lire_champ(f"{{css: '.v', format: {format}{options}}}", html)


# --- Point 1 : nombre à point décimal ------------------------------------------------------------


@pytest.mark.parametrize(
    ("texte", "attendu"),
    [
        ("£51.77", 51.77),
        ("51.77", 51.77),
        ("1,234.56", 1234.56),
        ("$1,200", 1200.0),
        ("1.234", 1.234),
        ("EUR 12", 12.0),
    ],
)
def test_decimale_point_lit_le_point_comme_virgule_decimale(texte, attendu):
    valeur, alertes = nombre(texte, ", decimale: point")
    assert valeur == attendu
    assert alertes == []


def test_decimale_virgule_par_defaut_inchange():
    assert nombre("1.234")[0] == 1234.0
    assert nombre("1 234,5 €")[0] == 1234.5
    assert nombre("51,77")[0] == 51.77


@pytest.mark.parametrize(("texte", "attendu"), [("£51,77", 51.77), ("12 €", 12.0), ("EUR 12", 12.0)])
def test_symbole_colle_avant_ou_apres_ignore_en_nombre(texte, attendu):
    assert nombre(texte) == (attendu, [])


@pytest.mark.parametrize(("texte", "attendu"), [("£1 200", 1200), ("$1,200", 1200), ("12 €", 12), ("EUR 12", 12)])
def test_symbole_colle_avant_ou_apres_ignore_en_entier(texte, attendu):
    options = ", decimale: point" if "," in texte else ""
    assert nombre(texte, options, format="entier") == (attendu, [])


@pytest.mark.parametrize("texte", ["1,23", "1.2.3", "1e3", "abc", "1,234,56", "12.5.0"])
def test_decimale_point_ambigu_ou_illisible_vide_et_alerte(texte):
    valeur, alertes = nombre(texte, ", decimale: point")
    assert valeur is None
    assert len(alertes) == 1


def test_decimale_sans_format_numerique_refusee():
    with pytest.raises(RecetteInvalide, match="decimale"):
        lire_texte(MODELE.format(champ="{css: '.v', decimale: point}"))
    with pytest.raises(RecetteInvalide, match="decimale"):
        lire_texte(MODELE.format(champ="{css: '.v', format: duree_ms, decimale: point}"))
