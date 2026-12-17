"""Le repérage déterministe des champs, sur des pages réelles des sites d'entraînement enregistrées dans
`tests/pages_reelles/` (aucun réseau) : des pages où le nom du champ n'est écrit nulle part (`price_color`)."""

from pathlib import Path

import pytest
from parsel import Selector

from wisp.demande import comprendre
from wisp.reperage import SEUIL_CONFIANCE, Repere, Vide, blocs_repetes, lire_bloc, reperer

PAGES = Path(__file__).parent / "pages_reelles"
BASE = {
    "books": "https://books.toscrape.com/index.html",
    "quotes": "https://quotes.toscrape.com/",
    "pays": "https://www.scrapethissite.com/pages/simple/",
    "wsd": "https://web-scraping.dev/products",
}


def page(nom):
    return Selector(text=(PAGES / nom).read_text(encoding="utf-8")).root


def lignes(fichier, base, demande):
    blocs = blocs_repetes(page(fichier))
    champs = comprendre(demande).champs
    reperes = reperer(blocs, champs)
    return blocs, reperes, [{n: lire_bloc(b, r, base) for n, r in reperes.items()} for b in blocs]


def test_books_titre_prix_lien_note_sans_que_la_page_porte_leur_nom():
    blocs, reperes, rows = lignes("books-liste.html", BASE["books"], "titre, prix, lien et note de chaque livre")
    assert len(blocs) == 20
    assert all(isinstance(r, Repere) for r in reperes.values()), reperes
    assert rows[0] == {
        "titre": "A Light in the Attic",  # l'attribut title, pas le texte coupé « A Light in the ... »
        "prix": 51.77,
        "lien": "https://books.toscrape.com/catalogue/a-light-in-the-attic_1000/index.html",
        "note": 3,
    }
    assert all(r["prix"] and r["titre"] and r["lien"] and r["note"] for r in rows)
    assert len({r["lien"] for r in rows}) == 20
    assert reperes["prix"].css.endswith("p.price_color") and reperes["prix"].decimale == "point"
    assert reperes["titre"].attribut == "title"
    for r in reperes.values():
        assert r.score >= SEUIL_CONFIANCE and r.raison


def test_quotes_texte_auteur_etiquettes():
    _, reperes, rows = lignes("quotes-liste.html", BASE["quotes"], "texte, auteur et étiquettes de chaque citation")
    assert rows[0]["auteur"] == "Albert Einstein"
    assert rows[0]["texte"].startswith("“The world as we have created it")
    assert rows[0]["etiquettes"] == ["change", "deep-thoughts", "thinking", "world"]
    assert reperes["etiquettes"].tous


def test_pays_nom_capitale_population_surface():
    blocs, _, rows = lignes("pays-liste.html", BASE["pays"], "nom, capitale, population et superficie de chaque pays")
    assert len(blocs) == 250
    assert rows[0] == {"nom": "Andorra", "capitale": "Andorra la Vella", "population": 84000, "surface": 468.0}
    assert all(r["nom"] and r["capitale"] and r["population"] is not None for r in rows)


def test_web_scraping_dev_titre_prix_lien_image():
    blocs, reperes, rows = lignes("web-scraping-dev-produits.html", BASE["wsd"], "titre, prix, lien et image")
    assert len(blocs) == 5
    assert rows[0] == {
        "titre": "Box of Chocolate Candy",
        "prix": 24.99,
        "lien": "https://web-scraping.dev/product/1",
        "image": "https://web-scraping.dev/assets/products/orange-chocolate-box-medium-1.webp",
    }
    assert all(isinstance(r, Repere) for r in reperes.values())


def test_un_champ_introuvable_reste_vide_et_le_dit():
    _, reperes, rows = lignes(
        "quotes-liste.html", BASE["quotes"], "texte, prix, orientation et lien de chaque citation"
    )
    for nom in ("prix", "orientation", "lien"):
        assert isinstance(reperes[nom], Vide), (nom, reperes[nom])
        assert reperes[nom].raison
    assert all(r["prix"] is None and r["orientation"] is None and r["lien"] is None for r in rows)
    assert isinstance(reperes["texte"], Repere)


def test_un_prix_sans_nom_mais_avec_une_monnaie_est_lu():
    def prix(i):
        return f"{250000 + i * 1000:,}".replace(",", " ")

    html = (
        "<ul>"
        + "".join(
            f"<li><a href='/a/{i}'>Appartement {i}</a><b>{prix(i)} €</b><i>{40 + i} m²</i></li>" for i in range(6)
        )
        + "</ul>"
    )
    racine = Selector(text=html).root
    blocs = blocs_repetes(racine)
    champs = comprendre("prix, surface et lien").champs
    reperes = reperer(blocs, champs)
    assert [lire_bloc(blocs[0], reperes[n], "https://x.fr/") for n in ("prix", "surface", "lien")] == [
        250000,
        40.0,
        "https://x.fr/a/0",
    ]


def test_un_prix_absent_du_html_dit_qu_aucun_symbole_monetaire_n_y_est():
    """Relevé sur une fiche de billetweb (17/12) : aucun `€`, aucun `price`, aucun `offers`. Un `$` dans un script
    (jQuery) ou « Europe/Paris » dans le texte visible ne fait pas un prix ; une page qui en porte un garde la raison
    ordinaire."""
    html = (
        "<ul>"
        + "".join(f"<li><h3>Concert {i}</h3><a href='/c/{i}'>voir</a><p>Le {i} à la salle.</p></li>" for i in range(5))
        + "</ul>"
        + "<script>var x = $(this).attr('href') + '$1'; var tz = 'Europe/Paris';</script>"
    )
    reperes = reperer(blocs_repetes(Selector(text=html).root), comprendre("titre, prix et lien").champs)
    assert isinstance(reperes["prix"], Vide)
    assert (
        "aucun symbole monétaire" in reperes["prix"].raison
        and "le prix n'est pas dans le HTML" in reperes["prix"].raison
    )
    avec = html.replace("<p>Le ", "<p>20 € — le ")
    autres = reperer(blocs_repetes(Selector(text=avec).root), comprendre("titre, prix et lien").champs)
    assert "aucun symbole monétaire" not in getattr(autres["prix"], "raison", "")


def test_deux_prix_aussi_probables_ne_sont_pas_departages():
    html = (
        "<div>"
        + "".join(
            f"<div class='carte'><h2>Objet {i}</h2><span>{10 + i},00 €</span><span>{20 + i},00 €</span></div>"
            for i in range(5)
        )
        + "</div>"
    )
    blocs = blocs_repetes(Selector(text=html).root)
    reperes = reperer(blocs, comprendre("titre et prix").champs)
    assert isinstance(reperes["prix"], Vide) and "ambigu" in reperes["prix"].raison
    assert isinstance(reperes["titre"], Repere)


@pytest.mark.parametrize("classe", ["old-price", "prix-barre", "was_price"])
def test_un_prix_barre_n_est_pas_le_prix(classe):
    html = (
        "<div>"
        + "".join(
            f"<div class='carte'><h2>Objet {i}</h2><s class='{classe}'>{30 + i},00 €</s>"
            f"<b class='price'>{10 + i},00 €</b></div>"
            for i in range(5)
        )
        + "</div>"
    )
    blocs = blocs_repetes(Selector(text=html).root)
    reperes = reperer(blocs, comprendre("titre et prix").champs)
    assert lire_bloc(blocs[0], reperes["prix"], "https://x.fr/") == 10


def test_les_blocs_d_une_meme_page_ne_sont_cherches_qu_une_fois(monkeypatch):
    """Le repérage, l'essai et la fabrique relisent la même page : les blocs répétés de cette page sont trouvés une fois
    (la recherche note des milliers de groupes candidats)."""
    from wisp import reperage

    appels = []
    vrai = reperage._groupes_notes
    monkeypatch.setattr(reperage, "_groupes_notes", lambda racine, mini: appels.append(1) or vrai(racine, mini))
    html = "<div>" + "".join(f"<div class='c'><h3>Objet {i}</h3><b>{i},00 €</b></div>" for i in range(5)) + "</div>"
    racine = Selector(text=html).root
    premiers = blocs_repetes(racine)
    assert blocs_repetes(racine) == premiers and len(appels) == 1
    assert blocs_repetes(Selector(text=html).root) and len(appels) == 2  # une autre page : une autre recherche


@pytest.mark.budget
def test_les_blocs_sortent_dans_l_ordre_du_document_et_le_tri_ne_croit_pas_comme_le_carre_du_nombre_de_blocs():
    """Une liste de 6 000 blocs (une page de 250 pays en fait déjà 250 × tout le document) : l'ordre du document est
    relevé en un seul parcours. Chercher chaque bloc dans le document coûtait des millions de lectures."""
    import time

    html = (
        "<html><body><div id='liste'>"
        + "".join(f"<div class='carte'><h3>Objet {i}</h3><span class='prix'>{i},00 €</span></div>" for i in range(6000))
        + "</div></body></html>"
    )
    debut = time.perf_counter()
    blocs = blocs_repetes(Selector(text=html).root)
    duree = time.perf_counter() - debut
    assert [b.xpath("string(h3)") for b in blocs] == [f"Objet {i}" for i in range(6000)]
    assert duree < 2.0, f"{duree:.1f} s pour 6 000 blocs"
