"""La recette fabriquée sur des pages réelles enregistrées : une liste (`etiquettes`) ne sert jamais de clé."""

from pathlib import Path

import pytest

from wisp.demande import comprendre
from wisp.fabrique import fabriquer
from wisp.parcours import Reponse
from wisp.plan import Etape, Methode

PAGES = Path(__file__).parent / "pages_reelles"


def _lire_depuis(fichier):
    html = (PAGES / fichier).read_text(encoding="utf-8")

    def lire(adresse):
        return Reponse(200, adresse, html, 1.0)

    return lire


def _fabriquer(etape, fichier, demande="texte, auteur et étiquettes de chaque citation"):
    d = comprendre(demande)
    return fabriquer(
        etape,
        d.champs,
        adresse=etape.adresse,
        nom="t",
        collection=d.collection,
        autorisation="test",
        lire=_lire_depuis(fichier),
    )


def test_quotes_html_la_liste_n_est_pas_la_cle():
    f = _fabriquer(Etape(1, Methode.M6, "x", adresse="https://quotes.toscrape.com/"), "quotes-liste.html")
    assert "etiquettes" not in f.recette.pages["liste"].enregistrements[0].cle
    assert f.completude >= 0.9 and f.reperes["etiquettes"].tous


def test_quotes_js_json_embarque_objet_et_liste():
    etape = Etape(1, Methode.M4, "x", adresse="https://quotes.toscrape.com/js/", bloc="variable:data")
    f = _fabriquer(etape, "quotes-js.html")
    assert f.completude >= 0.9
    assert "author.name" in f.texte and "tags[*]" in f.texte


@pytest.mark.parametrize("fichier", ["oscars-annee.json"])
def test_une_reponse_json_n_est_pas_lue_comme_une_page(fichier):
    from wisp.plan import _racine

    assert _racine(_lire_depuis(fichier)("https://x/")) is None
