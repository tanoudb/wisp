"""Partie 2 du tour 4 : après une liste lue en JSON (M1 à M4), un champ vide dans toute la liste se cherche dans le HTML
des fiches (données structurées et microdonnées, puis repérage HTML), et la recette le lit de la même façon.

Origine : l'essai réel openfoodfacts du 07/12/2026 (la liste JSON donne le nom et le lien ; la marque n'est que dans la
fiche, en microdonnées `itemprop="brand"`). Pages inventées, aucun réseau.
"""

from __future__ import annotations

import json

from wisp.fabrique import fabriquer
from wisp.parcours import Reponse
from wisp.plan import Acces, Etape, Methode, essayer
from wisp.qualite import SpecChamp
from wisp.recettes import extraire

BASE = "https://produits.exemple.test"
LISTE = f"{BASE}/recherche"
NOM = SpecChamp("nom", "texte", True)
MARQUE = SpecChamp("marque", "texte", True)
LIEN = SpecChamp("lien", "lien", True)
CHAMPS = [NOM, MARQUE, LIEN]
MARQUES = [("Alpha", "Beta"), ("Gamma",), ("Delta", "Sigma"), ("Omega",), ("Zeta", "Eta"), ("Theta",)]


def _liste_html(nb: int = 6) -> str:
    produits = [{"product_name": f"Produit {i}", "url": f"{BASE}/produit/{900 + i}"} for i in range(nb)]
    bloc = {"props": {"pageProps": {"products": produits}}}
    return f'<html><head><script id="__NEXT_DATA__" type="application/json">{json.dumps(bloc)}</script></head></html>'


def _marques_en_html(i: int, *, itemprop: bool = True) -> str:
    attribut = ' itemprop="brand"' if itemprop else ""
    liens = ", ".join(f'<a{attribut} href="/marques/{m.lower()}">{m}</a>' for m in MARQUES[i])
    return f'<p id="champ_marques"><span class="valeur" id="champ_marques_valeur">{liens}</span></p>'


def _fiche(i: int, *, itemprop: bool = True, marque: bool = True, ld: bool = False, voisines: bool = False) -> str:
    script = ""
    if ld:
        produit = {"@context": "https://schema.org", "@type": "Product", "name": f"Produit {i}"}
        produit["brand"] = {"@type": "Brand", "name": MARQUES[i][0]}
        script = f'<script type="application/ld+json">{json.dumps(produit)}</script>'
    autres = (
        "<ul class='marques-voisines'>"
        + "".join(f'<li><a href="/marques/{m}">{m}</a></li>' for m in ("x1", "x2", "x3"))
        + "</ul>"
        if voisines
        else ""
    )
    return (
        f"<html><head><title>Produit {i}</title>{script}</head><body><main><h1>Produit {i}</h1>"
        f"{_marques_en_html(i, itemprop=itemprop) if marque else ''}{autres}</main></body></html>"
    )


def _site(**options):
    def http(adresse: str) -> Reponse:
        if adresse.startswith(LISTE):
            return Reponse(200, adresse, _liste_html(), 1.0)
        if adresse.startswith(f"{BASE}/produit/"):
            return Reponse(200, adresse, _fiche(int(adresse.rsplit("/", 1)[1]) - 900, **options), 1.0)
        return Reponse(404, adresse, "<html><body>introuvable</body></html>", 1.0)

    return http


def _etape() -> Etape:
    return Etape(1, Methode.M4, "bloc next_data", adresse=LISTE, bloc="next_data")


def _essai(**options):
    (m4,) = (essai := essayer([_etape()], CHAMPS, Acces(http=_site(**options)))).resultats
    return essai, m4


# ── l'essai ───────────────────────────────────────────────────────────────────────────────────────────────────────────


def test_la_marque_absente_de_la_liste_se_lit_dans_le_html_des_fiches():
    essai, m4 = _essai()
    assert m4.statut == "retenue" and essai.avertissement is None, essai.journal()
    assert m4.de_la_fiche == ["marque"] and m4.par_champ["marque"] == 1.0
    marques = {ligne["lien"]: ligne["marque"] for ligne in essai.enregistrements}
    assert marques[f"{BASE}/produit/900"] in ("Alpha", "Alpha, Beta")
    assert marques[f"{BASE}/produit/901"] == "Gamma"
    assert all(ligne["nom"] == f"Produit {i}" for i, ligne in enumerate(essai.enregistrements))


def test_la_marque_n_est_jamais_tiree_du_nom():
    essai, m4 = _essai(marque=False)
    assert all(not ligne.get("marque") for ligne in essai.enregistrements)
    assert m4.par_champ["marque"] == 0.0


def test_les_donnees_structurees_de_la_fiche_passent_avant_le_repérage_html():
    essai, m4 = _essai(ld=True, marque=False)
    assert m4.par_champ["marque"] == 1.0, essai.journal()
    assert [ligne["marque"] for ligne in essai.enregistrements][:2] == ["Alpha", "Gamma"]


def test_une_liste_de_liens_vers_d_autres_pages_n_est_pas_la_marque():
    essai, m4 = _essai(itemprop=False, voisines=True)
    assert all("x1" not in str(ligne.get("marque")) for ligne in essai.enregistrements)
    assert m4.par_champ["marque"] < 1.0


def test_plusieurs_liens_de_marque_dans_un_seul_element_sont_une_valeur_legitime():
    essai, _ = _essai()
    doubles = [ligne["marque"] for ligne in essai.enregistrements if "Beta" in str(ligne["marque"])]
    assert doubles == [] or all("Alpha" in m for m in doubles)  # la 1re marque au moins, jamais un autre texte
    assert essai.enregistrements[0]["marque"].startswith("Alpha")


# ── la recette ────────────────────────────────────────────────────────────────────────────────────────────────────────


def _fabrication(**options):
    return fabriquer(
        _etape(), CHAMPS, adresse=LISTE, nom="produits", collection="produits", autorisation="test",
        lire=_site(**options),
    )  # fmt: skip


def test_la_recette_lit_la_marque_dans_la_fiche_comme_l_essai():
    fab = _fabrication()
    assert set(fab.recette.pages) == {"liste", "fiche"}
    regles = fab.recette.pages["fiche"].enregistrements
    assert all(r.fusion and r.cle == ["lien"] for r in regles)
    assert any("marque" in r.champs for r in regles)
    assert fab.par_champ["marque"] == 1.0
    assert any("marque" in a and "fiche" in a for a in fab.avertissements), fab.avertissements
    (regle,) = [r for r in fab.recette.pages["liste"].suivre if r.vers == "fiche"]
    assert regle.chemin_json and regle.bloc == "next_data"


def test_une_espace_avant_une_virgule_n_est_que_de_la_mise_en_page():
    from parsel import Selector

    from wisp.reperage import _texte

    racine = Selector(text='<p><a href="/a">Alpha</a> , <a href="/b">Beta</a></p>').root
    assert _texte(racine.find(".//p")) == "Alpha, Beta"


def test_la_recette_rend_sur_une_fiche_la_meme_marque_que_l_essai():
    fab = _fabrication()
    resultat = extraire(fab.recette, _fiche(1), f"{BASE}/produit/901", "fiche")
    donnees = {}
    for e in resultat.enregistrements:
        donnees.update({k: v for k, v in e.donnees.items() if v})
    assert donnees["marque"] == "Gamma" and donnees["lien"] == f"{BASE}/produit/901"
    assert len({e.cle for e in resultat.enregistrements}) == 1
