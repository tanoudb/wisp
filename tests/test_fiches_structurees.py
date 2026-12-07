"""Les données structurées d'une fiche (schema.org) comme source de champs, et la valeur identique partout rejetée.

Origine : les essais réels du 07/12/2026. Chaque fiche d'un site d'annonces portait `Product.name = « Foncia »` (le
nom du site) et un intertitre « Caractéristiques de l'immeuble » : lus comme « titre » de chaque annonce, des valeurs
pleines mais fausses. Les pages de ces tests sont des extraits réduits et inventés (aucune page de tiers).
"""

from __future__ import annotations

import json
import re

import pytest
from parsel import Selector

from wisp import cli, pages_gardees
from wisp.fiches_structurees import Structure, chercher, lire, prefere
from wisp.json_embarque import ErreurChemin, analyser_chemin, evaluer
from wisp.pages_gardees import Gardeur
from wisp.plan import lire_champs
from wisp.qualite import SpecChamp
from wisp.reperage import Repere, Vide, corps_de, reperer

HOTE = "https://annonces.exemple.test"
VILLES = [("Rivière", "12", 47), ("Colline", "34", 88), ("Plaine", "56", 52), ("Vallée", "78", 120)]


def _fiche(i: int, *, type_: str = "Apartment", intertitre: str = "Caractéristiques de l'immeuble") -> str:
    ville, cp, surface = VILLES[i % len(VILLES)]
    nom = f"À vendre {type_} {surface} m² - {ville} {cp}000"
    bien = {
        "@context": "https://schema.org",
        "@type": type_.lower(),
        "name": nom,
        "floorSize": {"@type": "QuantitativeValue", "value": surface, "unitCode": "MTK"},
        "address": {"@type": "PostalAddress", "addressLocality": ville, "postalCode": f"{cp}000"},
    }
    site = {"@context": "http://schema.org/", "@type": "Product", "name": "Exemple Immo", "description": "Le réseau"}
    fil = {"@type": "BreadcrumbList", "itemListElement": []}
    scripts = "".join(
        f'<script type="application/ld+json">{json.dumps(o, ensure_ascii=False)}</script>' for o in (bien, fil, site)
    )
    return (
        f"<html><head><title>Annonce {i}</title>{scripts}</head><body><nav><a href='/'>Accueil</a></nav>"
        f"<main><h1 class='section-title'>{nom}</h1><h3 class='features-title'>{intertitre}</h3>"
        f"<p class='texte'>Un bien à {ville}.</p></main><footer>Exemple Immo</footer></body></html>"
    )


def _champs(texte: str = "titre, surface, ville, lien") -> list[SpecChamp]:
    return lire_champs(texte)


# ── Le chemin `[@type=Nom]` ───────────────────────────────────────────────────────────────────────────────────────────


def test_le_chemin_de_type_garde_les_objets_de_ce_type_sans_tenir_compte_de_la_casse():
    valeur = [{"@type": "Product", "name": "Site"}, {"@type": "apartment", "name": "Bien"}, [{"@type": "House"}]]
    assert evaluer(valeur, "[@type=Apartment].name") == ["Bien"]
    assert evaluer(valeur, "[@type=apartment|house]") == [valeur[1], valeur[2][0]]
    assert evaluer({"@graph": [{"@type": "https://schema.org/Apartment", "name": "G"}]}, "[@type=Apartment].name") == [
        "G"
    ]
    assert evaluer(
        [{"@graph": [{"@type": "https://schema.org/Apartment", "name": "G"}]}], "[@type=Apartment].name"
    ) == ["G"]


def test_un_chemin_de_type_mal_ecrit_est_refuse():
    with pytest.raises(ErreurChemin):
        analyser_chemin("[@type=Apart ment]")
    with pytest.raises(ErreurChemin):
        analyser_chemin("[@genre=Apartment]")


# ── La recherche de la source sur plusieurs fiches ────────────────────────────────────────────────────────────────────


def test_les_champs_se_lisent_dans_l_objet_du_bien_et_pas_dans_le_nom_du_site():
    htmls = [_fiche(0), _fiche(1), _fiche(2, type_="House"), _fiche(3, type_="House")]
    structure = chercher(htmls, _champs())
    assert structure is not None and structure.bloc == "ld+json"
    # la règle vise la famille du logement : l'appartement et la maison en font partie, comme leurs autres sous-types
    assert {"apartment", "house"} <= {t.casefold() for t in structure.type.split("|")}
    assert structure.famille == "Logement"
    assert structure.chemins == {"titre": "name", "surface": "floorSize.value", "ville": "address.addressLocality"}
    assert lire(htmls[2], structure) == {
        "titre": "À vendre House 52 m² - Plaine 56000",
        "surface": 52,
        "ville": "Plaine",
    }


def test_une_valeur_identique_dans_toutes_les_fiches_est_rejetee_avec_son_motif():
    structure = chercher([_fiche(0), _fiche(1), _fiche(2)], _champs("titre, lien"))
    assert structure is not None
    assert structure.chemins == {"titre": "name"}  # `Product.name` (« Exemple Immo » partout) n'est pas retenu
    assert any("Exemple Immo" in r and "intertitre" in r for r in structure.rejets)


def test_deux_fiches_ne_prouvent_pas_qu_une_valeur_est_constante():
    """Sous FICHES_MIN fiches la règle ne s'applique pas : deux fiches du même site peuvent bien avoir le même titre."""
    seul = '<script type="application/ld+json">{"@type": "Product", "name": "Exemple Immo"}</script>'
    structure = chercher([seul, seul], _champs("titre, lien"))
    assert structure is not None and structure.chemins == {"titre": "name"}


def test_un_chemin_qui_manque_sur_la_plupart_des_fiches_n_est_pas_ecrit():
    htmls = [_fiche(0), "<html><body>vide</body></html>", "<html><body>vide</body></html>"]
    assert chercher(htmls, _champs()) is None


def test_la_source_structuree_lit_ses_champs_sans_comparer_le_nombre_de_champs_du_html():
    structure = Structure("ld+json", "apartment", {"titre": "name", "ville": "address.addressLocality"})
    assert prefere(structure)  # champ par champ (tour 4) : à égalité, ce n'est plus le HTML qui l'emporte
    assert not prefere(None)
    assert not prefere(Structure("ld+json", "apartment", {}))


# ── La valeur constante dans le repérage HTML des fiches ──────────────────────────────────────────────────────────────


def _corps(htmls: list[str]) -> list:
    return [corps_de(Selector(text=h).root) for h in htmls]


def test_un_intertitre_identique_dans_toutes_les_fiches_n_est_pas_le_titre():
    htmls = [_fiche(i) for i in range(3)]
    titre = reperer(_corps(htmls), [SpecChamp("titre", "texte")], fiche=True)["titre"]
    assert isinstance(titre, Repere) and "features-title" not in titre.css  # le titre varie : l'intertitre est écarté
    assert any("À vendre" in e for e in titre.exemples)


def test_sans_autre_candidat_le_titre_reste_vide_et_le_motif_est_dit():
    pages = [
        f"<html><body><main><h3 class='features-title'>Caractéristiques de l'immeuble</h3><p>Bien {i}</p></main>"
        "</body></html>"
        for i in range(3)
    ]
    titre = reperer(_corps(pages), [SpecChamp("titre", "texte")], fiche=True)["titre"]
    assert isinstance(titre, Vide)
    assert "sur chacune des 3 fiches" in titre.raison and "intertitre" in titre.raison


def test_la_meme_page_donnee_trois_fois_ne_prouve_rien():
    page = _fiche(0)
    titre = reperer(_corps([page, page, page]), [SpecChamp("titre", "texte")], fiche=True)["titre"]
    assert isinstance(titre, Repere)  # trois copies : aucune valeur n'est « identique dans toutes les fiches »


def test_la_regle_ne_vaut_pas_pour_une_ville_commune_a_toutes_les_fiches():
    pages = [f"<html><body><main><h1>Bien {i}</h1><p class='ville'>Paris</p></main></body></html>" for i in range(3)]
    ville = reperer(_corps(pages), [SpecChamp("ville", "texte")], fiche=True)["ville"]
    assert isinstance(ville, Repere)


# ── De bout en bout, hors ligne : l'essai et la recette lisent les mêmes valeurs ──────────────────────────────────────


def _lot(tmp_path, fiches: list[str]):
    g = Gardeur(tmp_path / "pages")
    adresses = [f"{HOTE}/achat/ville-{i}/bien/00{i}.htm" for i in range(len(fiches))]
    g.noter(
        f"{HOTE}/robots.txt", moteur="robots", statut=200, type_contenu="text/plain",
        corps=f"User-agent: *\nAllow: /\nSitemap: {HOTE}/sitemap.xml\n",
    )  # fmt: skip
    orientation = "".join(f"<li><a href='/achat/region-{i}'>Région {i}</a></li>" for i in range(6))
    g.noter(
        f"{HOTE}/acheter", moteur="http", statut=200, type_contenu="text/html",
        corps=f"<html><body><h1>Acheter</h1><ul>{orientation}</ul></body></html>",
    )  # fmt: skip
    sitemap = "".join(f"<url><loc>{a}</loc></url>" for a in adresses)
    plan = f'<?xml version="1.0"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{sitemap}</urlset>'
    g.etape = "profil"
    for adresse in (f"{HOTE}/sitemap.xml",):
        g.noter(adresse, moteur="http", statut=200, type_contenu="application/xml", corps=plan)
    g.etape = "essai M5"
    g.noter(f"{HOTE}/sitemap.xml", moteur="http", statut=200, type_contenu="application/xml", corps=plan)
    for adresse, fiche in zip(adresses, fiches, strict=True):
        g.noter(adresse, moteur="http", statut=200, type_contenu="text/html", corps=fiche)
    return adresses


def test_le_rejeu_lit_titre_surface_ville_dans_les_donnees_structurees(tmp_path, capsys):
    fiches = [_fiche(i, type_="Apartment" if i < 2 else "House") for i in range(4)]
    adresses = _lot(tmp_path, fiches)
    code = cli.main(
        [
            "titre, surface, ville et lien de chaque annonce",
            f"{HOTE}/acheter",
            "--essai",
            "--oui",
            "--autorisation",
            "Essai de lecture publique (test)",
            "--sortie",
            str(tmp_path / "sortie"),
            "--rejouer-pages",
            str(tmp_path / "pages"),
        ]
    )
    sortie = capsys.readouterr()
    pages_gardees.desactiver()
    assert code == 0, sortie.out + sortie.err
    lignes = [
        json.loads(x)
        for f in sorted((tmp_path / "sortie").rglob("passe-*/*.jsonl"))
        if not f.name.startswith("nouveautes")
        for x in f.read_text().splitlines()
    ]
    par_lien = {ligne["lien"]: ligne for ligne in lignes}
    assert par_lien[adresses[0]]["titre"] == "À vendre Apartment 47 m² - Rivière 12000"
    assert par_lien[adresses[0]]["surface"] == 47 and par_lien[adresses[0]]["ville"] == "Rivière"
    assert par_lien[adresses[2]]["ville"] == "Plaine" and par_lien[adresses[2]]["surface"] == 52
    assert all(ligne["titre"] != "Exemple Immo" for ligne in lignes)
    recette = (tmp_path / "sortie" / "recette.yaml").read_text(encoding="utf-8")
    elements = re.search(r"\[@type=([\w|]+)\]", recette)
    assert elements is not None and {"apartment", "house"} <= {t.casefold() for t in elements.group(1).split("|")}
    assert "adresse_page" in recette
