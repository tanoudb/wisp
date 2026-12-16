"""Audit du 05/12/2026, lot 3.2 : le repérage d'une page lourde (un site d'annonces : près de 1 Mo, `lxml` à 100 % de
processeur pendant 196 s dans `xmlXPathRunEval`). La page est construite en local d'après la trace
(`tests/pages_lourdes.py` : blocs répétés, imbrication profonde, dizaines d'éléments par bloc).

Critère : l'analyse complète (blocs, puis repérage de chaque champ) prend moins de 2 s et lit les mêmes champs que sur
une page légère de même forme."""

from __future__ import annotations

import time

import pytest
from pages_lourdes import page_lourde
from parsel import Selector

from wisp.plan import lire_champs
from wisp.reperage import Repere, blocs_pour_champs, lire_bloc, reperer

CHAMPS = "titre,prix:nombre,ville,lien:lien"
BUDGET_S = 2.0


def _analyser(html: str):
    racine = Selector(text=html).root
    champs = lire_champs(CHAMPS)
    debut = time.perf_counter()
    blocs, _ = blocs_pour_champs(racine, champs)
    reperes = reperer(blocs, champs)
    return blocs, reperes, time.perf_counter() - debut


@pytest.mark.budget
def test_une_page_de_pres_d_un_mo_est_analysee_en_moins_de_2_secondes():
    html = page_lourde(cartes=12, vignettes=100, profondeur=60, lignes=200)
    assert len(html) > 1_000_000  # le poids de la page de la trace
    blocs, reperes, secondes = _analyser(html)
    assert len(blocs) == 12
    assert all(isinstance(r, Repere) for r in reperes.values()), reperes
    assert secondes < BUDGET_S, f"analyse en {secondes:.1f} s (budget {BUDGET_S} s)"


def test_les_champs_lus_sont_ceux_de_la_page_legere():
    _, legers, _ = _analyser(page_lourde(cartes=12, vignettes=20, profondeur=4, lignes=2))
    _, lourds, _ = _analyser(page_lourde(cartes=12, vignettes=100, profondeur=60, lignes=200))
    assert {k: v.css for k, v in lourds.items()} == {k: v.css for k, v in legers.items()}


def test_le_compte_de_cellules_en_un_parcours_est_celui_de_cellules():
    """`reperage._compter_cellules` (un parcours de l'arbre) donne, pour chaque élément, `len(cellules(el))`."""
    from pathlib import Path

    from wisp.reperage import _compter_cellules
    from wisp.sans_recette import cellules

    pages = [page_lourde(cartes=5, vignettes=10, profondeur=6, lignes=4)]
    pages += [
        p.read_text(encoding="utf-8") for p in sorted((Path(__file__).parent / "pages_reelles").glob("*.html"))[:6]
    ]
    pages.append(
        "<html><body><div hidden><p>caché 12</p></div><ul><li data-id='123'>Prix : 12 €<a href='/x/456'>v</a></li>"
        "<li style='display:none'>non</li><li>Surface 45 m²</li></ul><!-- c --></body></html>"
    )
    for html in pages:
        racine = Selector(text=html).root
        compte, vivants = _compter_cellules(racine)
        for el in vivants:
            if isinstance(el.tag, str):
                assert compte[id(el)] == len(cellules(el)), (el.tag, el.get("class"))


def test_la_valeur_lue_dans_un_bloc_profond_est_la_bonne():
    html = page_lourde(cartes=12, vignettes=100, profondeur=60, lignes=200)
    blocs, reperes, _ = _analyser(html)
    prix = lire_bloc(blocs[3], reperes["prix"], "https://exemple.test/")
    assert prix == 150000 + 3 * 1337
    assert lire_bloc(blocs[3], reperes["lien"], "https://exemple.test/") == "https://exemple.test/annonce/3"
