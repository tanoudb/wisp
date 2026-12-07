"""Partie 1 du tour 4 : la donnée structurée d'un champ passe avant le repérage HTML, champ par champ, et une liste de
liens n'est pas la valeur d'un champ.

Origine : l'essai réel iad du 07/12/2026 (la ville lue était le bloc « Villes à proximité » : sept liens vers d'autres
recherches). Les pages sont des extraits réduits et inventés (aucune page de tiers).
"""

from __future__ import annotations

import json

from parsel import Selector

from wisp.demande import comprendre
from wisp.fiches_structurees import chercher, prefere
from wisp.liste_fiches import blocs_et_lien, lignes, repartir
from wisp.plan import lire_champs
from wisp.reperage import Repere, Vide, corps_de, reperer

BASE = "https://annonces.exemple.test"
LIEUX = [("Rivière", 97, 314800), ("Colline", 165, 399000), ("Plaine", 52, 120500), ("Vallée", 88, 210000)]
PROCHES = "".join(
    f'<li><a href="/annonces/{v.lower()}-69000/vente/maison">Maison à vendre {v} (69000)</a></li>'
    for v in ("Ancy", "Bessenay", "Chevinay", "Arbresle")
)


def _fiche(i: int, *, structuree: bool = True, ville_dans_html: bool = True) -> str:
    ville, surface, prix = LIEUX[i]
    bien = {
        "@context": "https://schema.org",
        "@type": "House",
        "name": f"Maison {surface} m² {ville}",
        "address": {"@type": "PostalAddress", "addressLocality": ville.upper()},
        "floorSize": {"@type": "QuantitativeValue", "value": surface},
        "offers": {"@type": "Offer", "price": prix},
    }
    script = f'<script type="application/ld+json">{json.dumps(bien, ensure_ascii=False)}</script>' if structuree else ""
    ville_html = f'<p class="ville-fiche">{ville}</p>' if ville_dans_html else ""
    return (
        f"<html><head><title>Vente maison à {ville} ({i})</title>{script}</head><body>"
        f"<main><h1>Maison {surface} m² {ville}</h1>{ville_html}<p class='prix'>{prix} €</p>"
        f"<p class='surface'>{surface} m²</p></main>"
        f"<aside><ol class='villes-proches'>{PROCHES}</ol></aside></body></html>"
    )


def _liste() -> str:
    cartes = "".join(
        f'<article class="carte"><a class="lien" href="/annonce/{i}"><h2>Maison {s} m² {v}</h2></a>'
        f'<span class="prix">{p} €</span><span class="surface">{s} m²</span></article>'
        for i, (v, s, p) in enumerate(LIEUX)
    )
    return f"<html><body><main>{cartes}</main></body></html>"


def _racine(html: str):
    return Selector(text=html).root


# ── La donnée structurée d'un champ passe avant le HTML ──────────────────────────────────────────────────────────────


def test_la_source_structuree_lit_ses_champs_meme_quand_le_html_en_lit_autant():
    htmls = [_fiche(i) for i in range(4)]
    structure = chercher(htmls, lire_champs("ville, surface, lien"))
    assert structure is not None and set(structure.chemins) == {"ville", "surface"}
    assert prefere(structure)  # plus de comparaison avec le nombre de champs du HTML : champ par champ
    assert not prefere(None)


def test_une_fiche_avec_donnees_structurees_et_liens_proches_donne_la_bonne_ville_en_m9():
    champs = comprendre("prix, surface, ville et lien").champs
    liste = _racine(_liste())
    blocs, lien = blocs_et_lien(liste)
    htmls = [_fiche(i) for i in range(4)]
    deux = repartir(champs, blocs, lien, [_racine(h) for h in htmls], htmls=htmls)
    assert deux.structure is not None and deux.ou["ville"] == "structure"
    fiches = [(_racine(h), f"{BASE}/annonce/{i}") for i, h in enumerate(htmls)]
    lues = lignes(deux, [(liste, BASE + "/")], fiches, htmls=htmls)
    assert [ligne["ville"] for ligne in lues] == ["RIVIÈRE", "COLLINE", "PLAINE", "VALLÉE"]
    assert [ligne["surface"] for ligne in lues] == [97, 165, 52, 88]
    assert all("à vendre" not in str(ligne["ville"]) for ligne in lues)


def test_sans_donnees_structurees_le_reperage_html_lit_toujours_la_ville():
    champs = comprendre("surface, ville et lien").champs
    liste = _racine(_liste())
    blocs, lien = blocs_et_lien(liste)
    htmls = [_fiche(i, structuree=False) for i in range(4)]
    deux = repartir(champs, blocs, lien, [_racine(h) for h in htmls], htmls=htmls)
    assert deux.structure is None
    assert deux.ou["ville"] == "fiche"
    fiches = [(_racine(h), f"{BASE}/annonce/{i}") for i, h in enumerate(htmls)]
    lues = lignes(deux, [(liste, BASE + "/")], fiches, htmls=htmls)
    assert [ligne["ville"] for ligne in lues] == ["Rivière", "Colline", "Plaine", "Vallée"]


def test_le_html_ne_sert_qu_aux_champs_que_la_structure_ne_donne_pas():
    champs = comprendre("surface, ville, description et lien").champs
    htmls = [
        _fiche(i, ville_dans_html=False).replace("</main>", f"<p class='description'>Bien {i}</p></main>")
        for i in range(4)
    ]
    liste = _racine(_liste())
    blocs, lien = blocs_et_lien(liste)
    deux = repartir(champs, blocs, lien, [_racine(h) for h in htmls], htmls=htmls)
    assert deux.ou["ville"] == "structure" and deux.ou["surface"] == "structure"
    assert deux.ou["description"] == "fiche"  # la structure ne la donne pas : le repérage HTML
    fiches = [(_racine(h), f"{BASE}/annonce/{i}") for i, h in enumerate(htmls)]
    lues = lignes(deux, [(liste, BASE + "/")], fiches, htmls=htmls)
    assert lues[2]["description"] == "Bien 2" and lues[2]["ville"] == "PLAINE"


# ── Une liste de liens n'est pas la valeur d'un champ ────────────────────────────────────────────────────────────────


def test_un_element_a_plusieurs_liens_differents_n_est_pas_une_ville():
    htmls = [_fiche(i, structuree=False, ville_dans_html=False) for i in range(4)]
    repere = reperer([corps_de(_racine(h)) for h in htmls], [lire_champs("ville")[0]], fiche=True)["ville"]
    assert isinstance(repere, Vide), repere
    assert "liste de liens" in repere.raison


def test_un_element_a_un_seul_lien_reste_une_valeur():
    html = "<html><body><main><h1>Maison</h1><p class='ville'><a href='/v/lyon'>Lyon</a></p></main></body></html>"
    html2 = html.replace("Lyon", "Nice").replace("lyon", "nice")
    html3 = html.replace("Lyon", "Metz").replace("lyon", "metz")
    repere = reperer([corps_de(_racine(h)) for h in (html, html2, html3)], [lire_champs("ville")[0]], fiche=True)[
        "ville"
    ]
    assert isinstance(repere, Repere), repere


def test_une_carte_dont_l_element_a_plusieurs_liens_differents_est_refusee():
    cartes = "".join(
        f"<article class='carte'><h2>Maison {i}</h2><div class='ville'>"
        f"<a href='/a/{i}'>Ville {i}</a> <a href='/b/{i}'>Autre {i}</a></div>"
        f"<span class='prix'>{i}00 €</span></article>"
        for i in range(1, 5)
    )
    blocs, _ = blocs_et_lien(_racine(f"<html><body><main>{cartes}</main></body></html>"))
    repere = reperer(blocs, [lire_champs("ville")[0]])["ville"]
    assert isinstance(repere, Vide) and "liste de liens" in repere.raison


def test_des_liens_qui_portent_chacun_l_indice_du_champ_sont_une_valeur_legitime():
    """Une marque faite de plusieurs liens, chacun `itemprop="brand"` : la page dit elle-même que c'est la marque."""

    def fiche(a: str, b: str) -> str:
        return (
            "<html><body><main><h1>Produit</h1><p class='f'><span class='champ'>"
            f'<a itemprop="brand" href="/m/{a}">{a}</a>, <a itemprop="brand" href="/m/{b}">{b}</a>'
            "</span></p></main></body></html>"
        )

    pages = [fiche("Alpha", "Beta"), fiche("Gamma", "Delta"), fiche("Sigma", "Omega")]
    repere = reperer([corps_de(_racine(h)) for h in pages], [lire_champs("marque")[0]], fiche=True)["marque"]
    assert isinstance(repere, Repere), repere
