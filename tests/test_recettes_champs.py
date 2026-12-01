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


# --- Point 2 : correspondance --------------------------------------------------------------------

NOTE = "<p class='ref'>R1</p><p class='note One'>x</p><p class='v' data-c='{valeur}'>x</p>"
TABLE = "{One: 1, Two: 2, Three: 3}"


def avec_correspondance(valeur: str, options: str = ""):
    html = NOTE.format(valeur=valeur)
    champ = f"{{css: '.v', attribut: data-c, correspondance: {TABLE}{options}}}"
    return lire_champ(champ, html)


def test_correspondance_traduit_le_texte_lu():
    assert avec_correspondance("Two") == (2, [])


def test_correspondance_s_applique_apres_le_motif():
    html = "<p class='ref'>R1</p><p class='v' data-c='star-rating Three'>x</p>"
    champ = f"{{css: '.v', attribut: data-c, motif: 'star-rating (\\w+)', correspondance: {TABLE}}}"
    assert lire_champ(champ, html) == (3, [])


def test_correspondance_puis_format_prend_la_valeur_en_texte():
    assert avec_correspondance("Two", ", format: entier") == (2, [])
    valeur, alertes = lire_champ(
        "{css: '.v', attribut: data-c, correspondance: {A: '1,5', B: 7}, format: nombre}",
        "<p class='ref'>R1</p><p class='v' data-c='A'>x</p>",
    )
    assert (valeur, alertes) == (1.5, [])


def test_correspondance_sans_format_garde_la_valeur_yaml():
    valeur, _ = lire_champ(
        "{css: '.v', attribut: data-c, correspondance: {A: oui_texte, B: 7}}",
        "<p class='ref'>R1</p><p class='v' data-c='A'>x</p>",
    )
    assert valeur == "oui_texte"


def test_correspondance_texte_inconnu_vide_et_alerte():
    valeur, alertes = avec_correspondance("Six")
    assert valeur is None
    assert len(alertes) == 1
    assert "Six" in alertes[0]


def test_correspondance_valeur_non_lisible_par_le_format_vide_et_alerte():
    valeur, alertes = lire_champ(
        "{css: '.v', attribut: data-c, correspondance: {A: trois}, format: entier}",
        "<p class='ref'>R1</p><p class='v' data-c='A'>x</p>",
    )
    assert valeur is None
    assert len(alertes) == 1


@pytest.mark.parametrize("autre", ["tous: true", "present: true", "adresse: '^(.*)$'"])
def test_correspondance_refusee_avec_tous_present_adresse(autre):
    css = "" if autre.startswith("adresse") else "css: '.v', "
    with pytest.raises(RecetteInvalide, match="correspondance ne se combine pas"):
        lire_texte(MODELE.format(champ=f"{{{css}{autre}, correspondance: {{A: 1}}}}"))


def test_correspondance_vide_ou_a_valeur_composee_refusee():
    with pytest.raises(RecetteInvalide, match="correspondance vide"):
        lire_texte(MODELE.format(champ="{css: '.v', correspondance: {}}"))
    with pytest.raises(RecetteInvalide, match="correspondance : la valeur de"):
        lire_texte(MODELE.format(champ="{css: '.v', correspondance: {A: [1, 2]}}"))


# --- Point 3 : adresse complète de la page -------------------------------------------------------


def test_adresse_page_rend_l_adresse_absolue_sans_fragment():
    valeur, alertes = lire_champ("{adresse_page: true}")
    assert valeur == "http://127.0.0.1:8765/fiche/12?a=1&b=2"
    assert alertes == []


def test_adresse_page_garde_adresse_inchange_chemin_seul():
    valeur, _ = lire_champ("{adresse: '^(.*)$'}")
    assert valeur == "/fiche/12?a=1&b=2"


@pytest.mark.parametrize("autre", ["css: '.v'", "adresse: '^(.*)$'", "format: texte", "motif: '(.*)'", "tous: true"])
def test_adresse_page_exclusive_de_toute_autre_cle(autre):
    with pytest.raises(RecetteInvalide, match="adresse_page ne se combine pas"):
        lire_texte(MODELE.format(champ=f"{{adresse_page: true, {autre}}}"))


# --- Signe moins typographique et texte devant le nombre ------------------------------------------


@pytest.mark.parametrize(
    ("texte", "format", "attendu"),
    [
        ("−12", "entier", -12),
        ("−5,5 %", "nombre", -5.5),
        ("–12", "entier", -12),
        ("‒12", "entier", -12),
    ],
)
def test_signe_moins_typographique_lu_comme_un_moins(texte, format, attendu):
    assert nombre(texte, format=format) == (attendu, [])


@pytest.mark.parametrize("texte", ["Page 3", "x12", "abcd 12", "eur 12", "− 3 200 €"])
@pytest.mark.parametrize("format", ["entier", "nombre"])
def test_texte_devant_le_nombre_vide_et_alerte(texte, format):
    valeur, alertes = nombre(texte, format=format)
    assert valeur is None
    assert len(alertes) == 1


def test_symbole_monetaire_et_code_de_trois_lettres_toujours_lus():
    assert nombre("£51.77", ", decimale: point") == (51.77, [])
    assert nombre("€ 12", format="entier") == (12, [])
    assert nombre("CHF 12", format="entier") == (12, [])


# --- Nombres hostiles écrits en texte ---------------------------------------------------------------------


@pytest.mark.parametrize(("format", "chiffres"), [("nombre", 400), ("entier", 5000), ("entier", 31), ("nombre", 31)])
def test_trop_de_chiffres_vide_le_champ_avec_une_alerte_sans_perdre_la_page(format, chiffres):
    html = f"<p class='ref'>R1</p><p class='v'>{'9' * chiffres}</p>"
    valeur, alertes = lire_champ(f"{{css: '.v', format: {format}}}", html)
    assert valeur is None
    assert len(alertes) == 1


@pytest.mark.parametrize("format", ["entier", "nombre"])
def test_trente_chiffres_restent_lus(format):
    valeur, alertes = nombre("1" * 30, format=format)
    assert valeur == (int("1" * 30) if format == "entier" else float("1" * 30))
    assert alertes == []


@pytest.mark.parametrize("format", ["entier", "nombre"])
def test_chaine_json_de_milliers_de_chiffres_vide_le_champ(format):
    recette = lire_texte(
        MODELE_JSON.format(format=format),
    )
    html = '<html><script>var d = [{"ref": "R1", "surface": "' + "1" * 5000 + '"}];</script></html>'
    resultat = extraire(recette, html, ADRESSE, "fiche")
    assert resultat.enregistrements[0].donnees["surface"] is None
    assert len(resultat.alertes) == 1


MODELE_JSON = """
recette: 1
nom: essai
hotes: [127.0.0.1]
depart: [{{url: 'http://127.0.0.1:8765/fiche', type: fiche}}]
pages:
  fiche:
    url: '^/fiche'
    enregistrements:
      - collection: biens
        cle: ref
        json: {{bloc: "variable:d", elements: "[*]"}}
        champs:
          ref: {{json: "ref"}}
          surface: {{json: "surface", format: {format}}}
"""
