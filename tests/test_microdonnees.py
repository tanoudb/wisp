"""Le bloc `microdata` : les `itemscope` d'une page deviennent des objets comme le JSON-LD (`@type`, propriétés, objets
imbriqués), pour que les mêmes chemins schema.org lisent les deux. Chaque `itemprop` appartient à l'`itemscope` le plus
proche ; la valeur suit la balise (`meta` → content, `link`/`a` → href, `img` → src, sinon `content` puis le texte)."""

from wisp.json_embarque import evaluer, lire_bloc, valider_bloc
from wisp.microdonnees import lire_microdonnees

CARTE = """
<html><body>
<article itemscope itemtype="https://schema.org/Product">
  <a itemprop="url" href="/p/a"><h2 itemprop="name">Sac cabas</h2></a>
  <img itemprop="image" src="/media/a.jpg">
  <span itemprop="brand" itemscope itemtype="https://schema.org/Brand"><span itemprop="name">Aurore</span></span>
  <meta itemprop="gtin13" content="3760000000012">
  <div itemprop="offers" itemscope itemtype="https://schema.org/Offer">
    <meta itemprop="priceCurrency" content="EUR">
    <span itemprop="price" content="49.90">49,90 €</span>
    <link itemprop="availability" href="https://schema.org/InStock">
  </div>
  <p>Texte hors propriété</p>
</article>
</body></html>
"""


def test_un_produit_devient_un_objet_avec_ses_objets_imbriques():
    [produit] = lire_microdonnees(CARTE)
    assert produit["@type"] == "https://schema.org/Product"
    assert produit["name"] == "Sac cabas"
    assert produit["url"] == "/p/a"
    assert produit["image"] == "/media/a.jpg"
    assert produit["gtin13"] == "3760000000012"


def test_le_nom_de_la_marque_n_est_pas_le_nom_du_produit():
    avant = '<span itemprop="brand" itemscope><span itemprop="name">X</span></span><a itemprop'
    [produit] = lire_microdonnees(CARTE.replace("<a itemprop", avant))
    assert produit["name"] == "Sac cabas"
    assert evaluer(produit, "brand[*].name") == ["X", "Aurore"]


def test_l_offre_garde_son_prix_son_contenu_avant_le_texte_et_sa_disponibilite():
    [produit] = lire_microdonnees(CARTE)
    assert evaluer(produit, "offers.price") == ["49.90"]
    assert evaluer(produit, "offers.priceCurrency") == ["EUR"]
    assert evaluer(produit, "offers.availability") == ["https://schema.org/InStock"]
    assert evaluer(produit, "brand.name") == ["Aurore"]


def test_plusieurs_produits_sont_plusieurs_objets_et_un_scope_sans_itemprop_n_est_pas_une_propriete():
    page = CARTE.replace(
        "</body>", CARTE.split("<body>")[1].split("</body>")[0].replace("Sac cabas", "Lampe") + "</body>"
    )
    produits = lire_microdonnees(page)
    assert [p["name"] for p in produits] == ["Sac cabas", "Lampe"]


def test_une_valeur_repetee_est_une_liste():
    page = (
        '<div itemscope itemtype="https://schema.org/Product"><span itemprop="name">A</span>'
        '<img itemprop="image" src="/1.jpg"><img itemprop="image" src="/2.jpg"></div>'
    )
    [produit] = lire_microdonnees(page)
    assert produit["image"] == ["/1.jpg", "/2.jpg"]


def test_le_bloc_microdata_se_lit_comme_les_autres_blocs():
    assert valider_bloc("microdata") == "microdata"
    lecture = lire_bloc(CARTE, "microdata")
    assert lecture.trouve and evaluer(lecture.valeur, "[*].name") == ["Sac cabas"]
    assert not lire_bloc("<html><body><p>rien</p></body></html>", "microdata").trouve


def test_une_page_sans_microdonnees_ne_coute_rien():
    assert lire_microdonnees("<html><body><p>rien</p></body></html>") == []
