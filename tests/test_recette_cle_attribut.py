"""La clé d'une recette écrite à la main peut être un champ lu par `css` + `attribut` (Viagogo, page de
billets `E-162353257`, 18/12/2026) : deux billets de même section et de même prix (`titre`, `prix`) restent
deux lignes quand la clé est `data-listing-id` (`cle: [identifiant]`), la seule empreinte des champs obligatoires
en comptait un doublon. Sans réseau : `extraire` lit un HTML donné."""

from __future__ import annotations

from wisp import qualite
from wisp.recettes import extraire, lire_texte

ADRESSE = "https://exemple.test/Billets-de-concert/U2-Billets/E-162353257"

RECETTE = """
recette: 1
nom: essai
hotes: [exemple.test]
depart: [{url: 'https://exemple.test/Billets-de-concert/U2-Billets/E-162353257', type: fiche}]
pages:
  fiche:
    url: '^/Billets-de-concert/U2-Billets/E-162353257$'
    enregistrements:
      - collection: billets
        cle: [identifiant]
        similaires: 'a.ensemble_listingCard__root'
        champs:
          titre: {css: 'h3.section'}
          date: {css: 'time'}
          prix: {css: 'div.prix', format: nombre}
          lieu: {css: '.salle'}
          identifiant: {css: 'a.ensemble_listingCard__root', attribut: data-listing-id}
"""

# Deux billets de la même section (« Section NA 18 ») au même prix (91 €), deux identifiants distincts.
HTML = """
<html><body>
<a class="ensemble_listingCard__root" data-listing-id="15175131250" aria-label="Section NA 18, Rangée 19, 91 €">
  <h3 class="section">Section NA 18</h3>
  <div class="prix">91 €</div>
</a>
<a class="ensemble_listingCard__root" data-listing-id="15206049229" aria-label="Section NA 18, Rangée 21, 91 €">
  <h3 class="section">Section NA 18</h3>
  <div class="prix">91 €</div>
</a>
</body></html>
"""


def _lire():
    recette = lire_texte(RECETTE)
    resultat = extraire(recette, HTML, ADRESSE, "fiche")
    assert resultat.conforme and not resultat.alertes
    return recette, resultat


def test_la_cle_par_attribut_distingue_deux_billets_de_meme_section_et_de_meme_prix():
    """`identifiant` lit `data-listing-id` de la carte ; la clé `[identifiant]` garde les deux lignes."""
    recette, resultat = _lire()
    assert [e.cle for e in resultat.enregistrements] == [("15175131250",), ("15206049229",)]
    assert [e.donnees["identifiant"] for e in resultat.enregistrements] == ["15175131250", "15206049229"]
    assert [e.donnees["titre"] for e in resultat.enregistrements] == ["Section NA 18", "Section NA 18"]
    assert [e.donnees["prix"] for e in resultat.enregistrements] == [91.0, 91.0]
    assert [e.donnees["date"] for e in resultat.enregistrements] == [None, None]
    assert [e.donnees["lieu"] for e in resultat.enregistrements] == [None, None]

    specs = qualite.specs_de_recette(recette)
    assert specs["billets"].cle == ("identifiant",)
    controle = qualite.controler(
        {"billets": [e.donnees for e in resultat.enregistrements]}, specs, hotes=("exemple.test",)
    )
    chiffres = controle.chiffres["billets"]
    assert (chiffres["lignes"], chiffres["doublons"], chiffres["retenues"]) == (2, 0, 2)
    assert chiffres["completude"] == {"titre": 1.0, "date": 0.0, "prix": 1.0, "lieu": 0.0, "identifiant": 1.0}


def test_sans_la_cle_l_empreinte_des_champs_obligatoires_compte_un_doublon():
    """Avant la clé : sans `identifiant`, l'empreinte `titre, date, prix, lieu` est la même pour les deux billets."""
    recette, resultat = _lire()
    champs = [c for c in qualite.specs_de_recette(recette)["billets"].champs if c.nom != "identifiant"]
    sans_cle = qualite.SpecCollection(champs, ())
    controle = qualite.controler(
        {"billets": [e.donnees for e in resultat.enregistrements]}, {"billets": sans_cle}, hotes=("exemple.test",)
    )
    assert controle.chiffres["billets"]["doublons"] == 1
    assert controle.chiffres["billets"]["retenues"] == 1


def test_un_identifiant_vide_laisse_la_ligne_de_cote_avec_une_alerte():
    """Une valeur de clé vide : l'enregistrement n'est pas lu, l'alerte dit le champ de la clé."""
    recette = lire_texte(RECETTE)
    html = HTML.replace('data-listing-id="15206049229"', "")
    resultat = extraire(recette, html, ADRESSE, "fiche")
    assert [e.cle for e in resultat.enregistrements] == [("15175131250",)]
    assert any("clé « identifiant » sans valeur" in alerte for alerte in resultat.alertes)
