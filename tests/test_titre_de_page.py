"""Le titre de la page (`<title>` sous `<head>`, `og:title`) ne prend pas les `<title>` d'icônes SVG (Viagogo, 18/12).

Sur la page de billets gardée `E-162353257`, `reperage._titre_de_page` lisait `racine.iter("title")` : chaque icône
`<svg><title>eye open</title></svg>` ajoutait « eye open » au titre de la page, et « eye open » s'accordait alors avec
lui (`_accord_avec_le_titre` = 1,0). Seul un `<title>` dont le parent est `<head>` est le titre de la page.
"""

from __future__ import annotations

from parsel import Selector

from wisp.reperage import _accord_avec_le_titre, _titre_de_page, corps_de

PAGE = (
    "<html><head><title>Billets U2 Estadio GNP Seguros | Tue 23 Feb 2027 - viagogo</title>"
    '<meta property="og:title" content="Billets U2 Estadio GNP Seguros"></head>'
    "<body><svg><title>eye open</title></svg><p>Section NA 18</p></body></html>"
)


def test_les_titres_d_icones_svg_ne_sont_pas_le_titre_de_la_page() -> None:
    titre = _titre_de_page(corps_de(Selector(text=PAGE).root))
    assert "eye open" not in titre
    assert "billets u2 estadio gnp seguros" in titre
    assert "tue 23 feb 2027 - viagogo" in titre


def test_une_valeur_d_icone_ne_s_accorde_pas_avec_le_titre() -> None:
    titre = _titre_de_page(corps_de(Selector(text=PAGE).root))
    assert _accord_avec_le_titre(["eye open"], [titre]) == 0.0
    assert _accord_avec_le_titre(["Section NA 18"], [titre]) == 0.0
    assert _accord_avec_le_titre(["viagogo"], [titre]) == 1.0


def test_sans_title_dans_head_le_titre_de_la_page_est_vide() -> None:
    corps = corps_de(Selector(text="<html><body><svg><title>eye open</title></svg></body></html>").root)
    assert _titre_de_page(corps) == ""
