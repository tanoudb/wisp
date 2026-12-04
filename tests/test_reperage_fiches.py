"""Le repérage sur des fiches : un champ qui n'a pas de classe mais un **libellé** à côté (`<th>UPC</th><td>…</td>`,
la ligne d'un tableau de caractéristiques, un titre « Product Description » suivi de son paragraphe). Pages réelles
enregistrées (aucun réseau). Le libellé compte comme un indice de nom, jamais plus fort qu'une classe ou un
`itemprop`."""

from pathlib import Path

from parsel import Selector

from wisp.demande import comprendre
from wisp.reperage import Repere, Vide, corps_de, lire_bloc, reperer

PAGES = Path(__file__).parent / "pages_reelles"
BOOKS = "https://books.toscrape.com/catalogue/a-light-in-the-attic_1000/index.html"
WSD = "https://web-scraping.dev/product/1"


def fiches(fichier, demande, n=3):
    """Les repères trouvés sur `n` exemplaires de la fiche (le repérage veut plusieurs pages de même forme)."""
    racines = [Selector(text=(PAGES / fichier).read_text(encoding="utf-8")).root for _ in range(n)]
    corps = [corps_de(r) for r in racines]
    return corps, reperer(corps, comprendre(demande).champs, fiche=True)


def test_books_l_upc_est_lu_par_son_libelle_et_la_description_par_son_titre():
    corps, reperes = fiches("books-fiche.html", "titre, prix, upc, stock et description")
    assert all(isinstance(r, Repere) for r in reperes.values()), reperes
    assert lire_bloc(corps[0], reperes["reference"], BOOKS) == "a897fe39b1053632"
    assert "libellé" in reperes["reference"].raison and "UPC" in reperes["reference"].raison
    assert lire_bloc(corps[0], reperes["description"], BOOKS).startswith("It's hard to imagine a world")
    assert "libellé" in reperes["description"].raison
    assert lire_bloc(corps[0], reperes["titre"], BOOKS) == "A Light in the Attic"
    assert lire_bloc(corps[0], reperes["prix"], BOOKS) == 51.77


def test_web_scraping_dev_la_marque_est_la_valeur_a_cote_du_libelle_brand():
    corps, reperes = fiches("web-scraping-dev-fiche.html", "titre, prix, marque et description")
    assert isinstance(reperes["marque"], Repere), reperes["marque"]
    assert lire_bloc(corps[0], reperes["marque"], WSD) == "ChocoDelight"
    assert lire_bloc(corps[0], reperes["description"], WSD).startswith("Indulge your sweet tooth")


def test_un_libelle_ne_vaut_que_pour_son_champ():
    """« upc » ne désigne ni la ligne « Tax » ni la ligne « Price (incl. tax) » : seule la ligne UPC est lue."""
    corps, reperes = fiches("books-fiche.html", "upc")
    assert lire_bloc(corps[0], reperes["reference"], BOOKS) == "a897fe39b1053632"


def test_un_libelle_absent_laisse_le_champ_vide_et_le_dit():
    """Pas de ligne « Orientation » dans la fiche : le champ reste vide, la raison est dite, rien n'est deviné."""
    _, reperes = fiches("books-fiche.html", "orientation")
    assert isinstance(reperes["orientation"], Vide) and "aucun élément" in reperes["orientation"].raison


def test_un_libelle_long_n_est_pas_un_libelle():
    """Un paragraphe qui contient le mot « description » n'est pas le libellé d'une valeur : trop long."""
    page = (
        "<html><body>"
        + "".join(
            "<div><p>Voici une très longue phrase qui parle de la description de la maison et de son jardin, "
            "sans être un libellé.</p><p>Maison " + str(i) + "</p></div>"
            for i in range(3)
        )
        + "</body></html>"
    )
    corps = [corps_de(Selector(text=page).root) for _ in range(3)]
    reperes = reperer(corps, comprendre("description").champs, fiche=True)
    assert isinstance(reperes["description"], Vide), reperes["description"]


def test_le_titre_d_une_fiche_est_celui_que_la_page_annonce_dans_son_title():
    """Deux titres de même niveau portent « title » dans leur classe (le produit, puis « Reviews ») : celui que le
    `<title>` de la page reprend est le titre de la fiche."""
    corps, reperes = fiches("web-scraping-dev-fiche.html", "titre")
    assert lire_bloc(corps[0], reperes["titre"], WSD) == "Box of Chocolate Candy"
