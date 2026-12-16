"""Le carrousel « closet » de Vinted porte la même classe que les cartes du catalogue
(`NoC3Da_new-item-box__container`) : le sélecteur du bloc doit le distinguer par `data-testid`
(`product-item-id-11233772252` contre `item-8752298393`).

Origine : la passe réelle sur Vinted du 16/12/2026 (carte `t_4207b226` ; en `navigateur`, 141–142 annonces au lieu
de 96, 45–46 liens du carrousel sans `?referrer=catalog`). `similaires` est un auto-match par ressemblance : la classe
suffit, les attributs du sélecteur n'étaient pas regardés — `div.NoC3Da_new-item-box__container[data-testid^=…]`
rendait quand même les cartes du carrousel. La fabrique n'écrivait que la balise et les classes. Pages inventées,
aucun réseau.
"""

from __future__ import annotations

import json

from parsel import Selector

from wisp.analyseur import Analyseur
from wisp.fabrique import _blocs_du_selecteur, _selecteur_du_bloc, fabriquer
from wisp.parcours import Reponse
from wisp.plan import Etape, Methode
from wisp.qualite import SpecChamp
from wisp.recettes import extraire, lire_texte
from wisp.reperage import blocs_repetes

BASE = "https://boutique.exemple.test"
LISTE = f"{BASE}/catalogue?recherche=mini%20pc"
CATALOGUE = 6  # les cartes du catalogue (data-testid « product-item-id-… »)
CARROUSEL = 4  # les cartes du carrousel « closet » (data-testid « item-… »), même classe
SELECTEUR = 'div.NoC3Da_new-item-box__container[data-testid^="product-item-id-"]'


def _carte(id_annonce: int, *, catalogue: bool) -> str:
    prefixe = "product-item-id" if catalogue else "item"
    return (
        f'<div class="NoC3Da_new-item-box__container" data-testid="{prefixe}-{id_annonce}">'
        f'<a href="/annonces/{id_annonce}{"?referrer=catalogue" if catalogue else ""}">'
        f'<h2 class="titre">Mini PC {id_annonce}</h2></a><p class="prix">{id_annonce % 500} €</p></div>'
    )


def _liste_html() -> str:
    cartes = "".join(_carte(100 + i, catalogue=True) for i in range(CATALOGUE))
    carrousel = "".join(_carte(200 + i, catalogue=False) for i in range(CARROUSEL))
    return (
        '<html><head><title>Catalogue</title></head><body><main><div class="feed-grid">'
        f'<div class="feed-grid__item">{cartes}</div>'
        '<div class="feed-grid__item feed-grid__item--full-row"><div class="closet">'
        f'<div class="closet__rail"><article class="horizontal-scroll__item">{carrousel}</article></div>'
        "</div></div></div></main></body></html>"
    )


def _fiche(i: int) -> str:
    produit = {
        "@context": "https://schema.org",
        "@type": "Product",
        "name": f"Mini PC {i}",
        "offers": {"@type": "Offer", "price": float(100 + (i % 500)), "priceCurrency": "EUR"},
    }
    return (
        f'<html><head><title>Mini PC {i}</title><script type="application/ld+json">'
        f"{json.dumps(produit)}</script></head><body><main><h1>Mini PC {i}</h1></main></body></html>"
    )


def _racine(html: str):
    return Selector(text=html).root


def _http(adresse: str) -> Reponse:
    if adresse.startswith(f"{BASE}/catalogue"):
        return Reponse(200, adresse, _liste_html(), 1.0)
    if adresse.startswith(f"{BASE}/annonces/"):
        numero = int(adresse.rsplit("/", 1)[1].split("?")[0].split("-")[0])
        return Reponse(200, adresse, _fiche(numero), 1.0)
    return Reponse(404, adresse, "<html><body>introuvable</body></html>", 1.0)


def test_similaires_avec_attribut_ecarte_les_cartes_du_carrousel():
    html = _liste_html()
    analyseur = Analyseur(html)
    # Sans attribut : l'auto-match par ressemblance prend les cartes du carrousel (même classe, texte proche).
    assert len(analyseur.similaires("div.NoC3Da_new-item-box__container")) == CATALOGUE + CARROUSEL
    # L'attribut du sélecteur est une condition : seul ce qui le porte reste.
    assert len(analyseur.similaires(SELECTEUR)) == CATALOGUE
    assert len(analyseur.similaires('div[data-testid^="item-"]')) == CARROUSEL


def test_les_attributs_du_selecteur_ne_touchent_pas_la_classe_souple():
    # Les sœurs de même forme sans la classe restent prises par `similaires` (son but) : seule une condition
    # d'attribut est stricte.
    cartes = "".join(
        f'<div class="{"carte carte--a" if i % 2 else "carte"}" data-rang="{i}"><a href="/a/{i}">Maison {i}</a></div>'
        for i in range(4)
    )
    analyseur = Analyseur(f"<html><body><main>{cartes}</main></body></html>")
    assert len(analyseur.similaires("div.carte")) == 4


def test_le_selecteur_du_bloc_ajoute_le_prefixe_de_testid():
    blocs = blocs_repetes(_racine(_liste_html()))
    assert len(blocs) == CATALOGUE + CARROUSEL
    assert _selecteur_du_bloc(blocs) == SELECTEUR
    gardes = _blocs_du_selecteur(blocs, SELECTEUR)
    assert len(gardes) == CATALOGUE
    assert all((b.get("data-testid") or "").startswith("product-item-id-") for b in gardes)


def test_un_data_testid_sans_numero_n_ajoute_aucun_attribut():
    cartes = "".join(
        f'<div class="carte" data-testid="carte"><a href="/a/{i}"><h2>Maison {i}</h2></a>'
        f'<p class="prix">{100 + i} €</p></div>'
        for i in range(4)
    )
    blocs = blocs_repetes(_racine(f"<html><body><main>{cartes}</main></body></html>"))
    assert _selecteur_du_bloc(blocs) == "div.carte"


def test_sans_attribut_tous_les_blocs_restent():
    # Un sélecteur de bloc sans attribut de testid : `_blocs_du_selecteur` rend tous les blocs.
    blocs = blocs_repetes(_racine(_liste_html()))
    assert len(_blocs_du_selecteur(blocs, "div.NoC3Da_new-item-box__container")) == CATALOGUE + CARROUSEL


def test_la_recette_m9_ne_lit_que_les_cartes_du_catalogue():
    etape = Etape(1, Methode.M9, "M9 liste puis fiches", adresse=LISTE)
    champs = [SpecChamp("titre", "texte"), SpecChamp("prix", "nombre"), SpecChamp("lien", "lien")]
    fab = fabriquer(
        etape, champs, adresse=LISTE, nom="boutique", collection="annonces", autorisation="test", lire=_http,
    )  # fmt: skip
    (regle_liste,) = fab.recette.pages["liste"].enregistrements
    assert regle_liste.similaires == SELECTEUR
    (suivre,) = [r for r in fab.recette.pages["liste"].suivre if r.vers == "fiche"]
    assert suivre.liens == f"{SELECTEUR} a"
    # Relue telle quelle sur la page (le même chemin que la récolte) : 6 lignes, aucun lien du carrousel.
    resultat = extraire(fab.recette, _liste_html(), LISTE, "liste")
    assert len(resultat.enregistrements) == CATALOGUE
    liens = [e.donnees["lien"] for e in resultat.enregistrements]
    assert all("referrer=catalogue" in lien for lien in liens), liens
    assert all("product-item-id-" in lien or "/annonces/1" in lien for lien in liens)
    assert fab.completude == 1.0, fab.avertissements


def test_sans_attribut_la_recette_lit_aussi_le_carrousel():
    # Ce que la recette livrée du 16/12 faisait : la même page, `similaires` sans attribut → 10 lignes.
    recette = lire_texte(
        "recette: 1\n"
        "nom: boutique\n"
        "autorisation: test\n"
        "hotes:\n- boutique.exemple.test\n"
        "depart:\n- url: https://boutique.exemple.test/catalogue?recherche=mini%20pc\n  type: liste\n"
        "pages:\n"
        "  liste:\n"
        "    url: ^/catalogue\\?recherche=mini%\\d+pc$\n"
        "    enregistrements:\n"
        "    - collection: annonces\n      cle: [lien]\n"
        "      similaires: div.NoC3Da_new-item-box__container\n"
        "      champs:\n        lien: {css: a, attribut: href, lien: true}\n",
        "test",
    )
    resultat = extraire(recette, _liste_html(), LISTE, "liste")
    assert len(resultat.enregistrements) == CATALOGUE + CARROUSEL
