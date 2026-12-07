"""Tour 5, partie 1, de bout en bout hors ligne : une liste d'appartements d'un même programme puis des maisons.

La recette doit lire la surface et la ville des maisons (`SingleFamilyResidence`), couvrir de son motif d'adresse toutes
les formes de lien de la liste, et n'afficher aucun repérage HTML pour un champ que la donnée structurée lit (le bloc
« Villes à proximité » ne s'écrit nulle part). Pages : extraits réduits et inventés, aucune page de tiers.
"""

from __future__ import annotations

import json
import re

import yaml

from wisp import cli, pages_gardees
from wisp.pages_gardees import Gardeur

HOTE = "https://annonces.exemple.test"
PROCHES = "".join(
    f'<li><a href="/annonces/{v}-69000/vente/maison">Maison à vendre {v} (69000)</a></li>'
    for v in ("ancy", "bessenay", "chevinay", "arbresle")
)
# (chemin, type schema.org, ville, surface, prix) : trois lots d'un programme, deux maisons, trois lots encore
BIENS = [
    ("/annonce/appartement-vente-3-pieces-rivage-61m2/r2175588-18", "Apartment", "RIVAGE", 61, 315000),
    ("/annonce/appartement-vente-3-pieces-rivage-63m2/r2175588-16", "Apartment", "RIVAGE", 63, 312000),
    ("/annonce/appartement-vente-3-pieces-rivage-60m2/r2175588-17", "Apartment", "RIVAGE", 60, 313000),
    ("/annonce/maison-vente-4-pieces-colline-110m2/r2175164", "SingleFamilyResidence", "Colline", 110, 200000),
    ("/annonce/maison-vente-3-pieces-plaine-61m2/r2175430", "SingleFamilyResidence", "Plaine", 61, 155000),
    ("/annonce/appartement-vente-3-pieces-rivage-59m2/r2175588-15", "Apartment", "RIVAGE", 59, 311000),
    ("/annonce/appartement-vente-3-pieces-rivage-58m2/r2175588-14", "Apartment", "RIVAGE", 58, 310000),
    ("/annonce/maison-vente-5-pieces-vallee-95m2/r2175999", "SingleFamilyResidence", "Vallée", 95, 250000),
]


def _fiche(i: int) -> str:
    chemin, type_, ville, surface, prix = BIENS[i]
    objets = [
        {"@type": "RealEstateAgent", "name": "Agence", "address": {"addressLocality": "Agenceville"}},
        {
            "@type": type_,
            "name": f"Bien {i}",
            "floorSize": {"@type": "QuantitativeValue", "value": surface},
            "address": {"@type": "PostalAddress", "addressLocality": ville},
        },
        {"@type": "BreadcrumbList", "itemListElement": []},
    ]
    corps = json.dumps({"@context": "https://schema.org", "@graph": objets}, ensure_ascii=False)
    return (
        f'<html><head><title>Bien {i}</title><script type="application/ld+json">{corps}</script></head><body><main>'
        f"<h1>Bien {i}</h1><dl><dt class='etiquette'>Prix de vente</dt><dd>{prix} €</dd></dl></main>"
        f"<div><p class='bloc'>Villes à proximité</p><ol>{PROCHES}</ol></div></body></html>"
    )


def _lot(tmp_path):
    g = Gardeur(tmp_path / "pages")
    g.noter(
        f"{HOTE}/robots.txt", moteur="robots", statut=200, type_contenu="text/plain", corps="User-agent: *\nAllow: /\n"
    )
    cartes = "".join(
        f'<article class="carte"><a class="lien" href="{c}"><h2>Bien {i}</h2></a>'
        f'<span class="prix">{p} €</span></article>'
        for i, (c, _, _, _, p) in enumerate(BIENS)
    )
    g.noter(
        f"{HOTE}/annonces/vente", moteur="http", statut=200, type_contenu="text/html",
        corps=f"<html><body><main>{cartes}</main></body></html>",
    )  # fmt: skip
    g.etape = "essai M9"
    for i, (chemin, *_) in enumerate(BIENS):
        g.noter(HOTE + chemin, moteur="http", statut=200, type_contenu="text/html", corps=_fiche(i))


def _jouer(tmp_path, capsys):
    _lot(tmp_path)
    code = cli.main(
        [
            "prix, surface, ville et lien de chaque annonce",
            f"{HOTE}/annonces/vente",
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
    return code, sortie.out + sortie.err


def _lignes(tmp_path):
    return {
        ligne["lien"]: ligne
        for f in sorted((tmp_path / "sortie").rglob("passe-*/*.jsonl"))
        if not f.name.startswith("nouveautes")
        for x in f.read_text().splitlines()
        if (ligne := json.loads(x))
    }


def test_les_maisons_sont_lues_avec_leur_surface_et_leur_ville(tmp_path, capsys):
    code, texte = _jouer(tmp_path, capsys)
    assert code == 0, texte
    lignes = _lignes(tmp_path)
    maison = lignes[HOTE + BIENS[3][0]]
    assert maison["surface"] == 110 and maison["ville"] == "Colline" and maison["prix"] == 200000
    appart = lignes[HOTE + BIENS[0][0]]
    assert appart["surface"] == 61 and appart["ville"] == "RIVAGE"
    assert all("à vendre" not in str(ligne.get("ville", "")) for ligne in lignes.values())


def test_le_motif_de_la_recette_couvre_toutes_les_formes_de_la_liste(tmp_path, capsys):
    code, texte = _jouer(tmp_path, capsys)
    assert code == 0, texte
    recette = yaml.safe_load((tmp_path / "sortie" / "recette.yaml").read_text(encoding="utf-8"))
    motif = re.compile(recette["pages"]["fiche"]["url"])
    for chemin, *_ in BIENS:
        assert motif.match(chemin), chemin
    assert "rivage" not in motif.pattern  # pas le nom du programme vu à l'essai
    assert "journal" not in texte or "hors du motif" not in texte


def test_le_faux_plein_n_est_ni_dans_la_recette_ni_dans_le_journal(tmp_path, capsys):
    code, texte = _jouer(tmp_path, capsys)
    assert code == 0, texte
    recette = (tmp_path / "sortie" / "recette.yaml").read_text(encoding="utf-8")
    assert "Villes à proximité" not in recette and "Villes à proximité" not in texte
    assert "repérage : « ville »" not in texte  # lue par la donnée structurée, pas par le HTML
    assert "elements: '[@type=" in recette or 'elements: "[@type=' in recette


def test_l_essai_lit_une_fiche_de_chaque_forme_dans_l_ordre(tmp_path, capsys):
    code, _ = _jouer(tmp_path, capsys)
    assert code == 0
    essai = json.loads((tmp_path / "sortie" / "essai.json").read_text(encoding="utf-8"))
    retenue = next(m for m in essai["essai"]["methodes"] if m["statut"] == "retenue")
    assert retenue["methode"] == "M9"
