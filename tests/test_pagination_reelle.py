"""La pagination et le chargement par lots sur des pages réelles enregistrées (`scripts/enregistrer_pages_reelles.py`) :
l'API de quotes.toscrape.com, les avis (bouton « Load More ») et les témoignages (défilement) de web-scraping.dev.
Aucun réseau."""

from __future__ import annotations

import json
from pathlib import Path

from parsel import Selector

from wisp.fabrique import _bouton_de_chargement
from wisp.pagination import reconnaitre
from wisp.recettes import extraire, lire_texte

PAGES = Path(__file__).parent / "pages_reelles"
API = "https://quotes.toscrape.com/api/quotes?page={}"

RECETTE = """recette: 1
nom: quotes-api
autorisation: test
hotes: [quotes.toscrape.com]
depart: [{url: 'https://quotes.toscrape.com/api/quotes?page=1', type: api}]
pages:
  api:
    url: '^/api/quotes\\?page=\\d+$'
    reponse: json
    enregistrements:
      - collection: citations
        cle: texte
        json: {bloc: reponse, elements: "quotes[*]"}
        champs: {texte: {json: text}, auteur: {json: author.name}, etiquettes: {json: "tags[*]", tous: true}}
    suivre:
      - {suite: {parametre: page, tant_que: has_next}, vers: api}
"""


def test_la_pagination_de_l_api_des_citations_est_reconnue():
    corps = (PAGES / "quotes-api-page1.json").read_text(encoding="utf-8")
    suivi = reconnaitre(API.format(1), json.loads(corps), 10)
    assert suivi is not None
    assert suivi.regle == {"suite": {"parametre": "page", "tant_que": "has_next"}}


def test_la_suite_va_de_la_page_1_a_la_page_2_et_s_arrete_a_la_page_10():
    recette = lire_texte(RECETTE)
    premiere = (PAGES / "quotes-api-page1.json").read_text(encoding="utf-8")
    derniere = (PAGES / "quotes-api-page10.json").read_text(encoding="utf-8")
    debut = extraire(recette, premiere, API.format(1), "api")
    fin = extraire(recette, derniere, API.format(10), "api")
    assert len(debut.enregistrements) == 10 and [lien.adresse for lien in debut.liens] == [API.format(2)]
    assert len(fin.enregistrements) == 10 and fin.liens == []
    assert json.loads(derniere)["has_next"] is False


def test_le_bouton_load_more_des_avis_est_reconnu():
    html = (PAGES / "web-scraping-dev-avis.html").read_text(encoding="utf-8")
    assert _bouton_de_chargement(Selector(text=html).root) == ("button#page-load-more", "Load More")


def test_la_page_des_temoignages_n_a_pas_de_bouton_et_n_a_que_le_premier_lot():
    html = (PAGES / "web-scraping-dev-temoignages.html").read_text(encoding="utf-8")
    page = Selector(text=html)
    assert _bouton_de_chargement(page.root) is None
    assert len(page.css("div.testimonial")) == 10  # 60 en tout : les autres arrivent en défilant


def test_les_temoignages_a_un_seul_texte_sont_reconnus_comme_blocs_repetes():
    """Chaque témoignage n'a qu'un texte (la note est un dessin) : le groupe de blocs à un seul champ passe quand le
    groupe à plusieurs champs ne donne pas le champ demandé."""
    from wisp.demande import comprendre
    from wisp.fabrique import fabriquer
    from wisp.parcours import Reponse
    from wisp.plan import Etape, Methode

    html = (PAGES / "web-scraping-dev-temoignages.html").read_text(encoding="utf-8")
    adresse = "https://web-scraping.dev/testimonials"
    demande = comprendre("texte de chaque témoignage")
    rendu = lambda a: Reponse(200, a, html, 1.0)  # noqa: E731
    fab = fabriquer(
        Etape(1, Methode.M7, "page rendue", adresse=adresse),
        demande.champs,
        adresse=adresse,
        nom="temoignages",
        collection=demande.collection,
        autorisation="test",
        lire=rendu,
        rendu=rendu,
    )
    regle = fab.recette.pages["liste"].enregistrements[0]
    assert regle.similaires == "div.testimonial" and fab.completude >= 0.9
