"""`sans_recette.typer` lit les dates de billetterie (carte `t_7a41b168`, page viagogo gardée du 17/12).

Avant : `typer("05 May 2027 - 09 May 2027")` et `typer("Sat, 12 Jun 2027 • 19:00")` rendaient `[]` (`_RE_DATE_FR`
n'acceptait qu'un jour, un mois français et une année, rien d'autre) — sur la page gardée de viagogo, 0 cellule sur
50 qui matchent `reperage._DATE` était typée « date ». Après : 50/50. Le motif de `_DATE` n'est pas touché.

Décisions : pour une plage (`05 May 2027 - 09 May 2027`), la date gardée est **le début** (`2027-05-05`) ; pour une
année absente (`18 Dec`), aucune année n'est devinée : valeur `--MM-JJ` (date ISO 8601 sans année) ; l'heure après `•`
n'entre pas dans la date. Un mois nommé seul (« 3 chambres », « mai 2027 ») n'est pas une date.
"""

from __future__ import annotations

import pytest
from parsel import Selector

from wisp import reperage, sans_recette
from wisp.sans_recette import Typage, cellules, typer


@pytest.mark.parametrize(
    ("texte", "attendu"),
    [
        ("12 mai 2027", "2027-05-12"),
        ("1er mai 2027", "2027-05-01"),
        ("12 février 2027", "2027-02-12"),
        ("05 May 2027", "2027-05-05"),
        ("05 May 2027 - 09 May 2027", "2027-05-05"),  # la plage garde le début
        ("Sat, 12 Jun 2027 • 19:00", "2027-06-12"),
        ("Thu, 14 Jan 2027 • 20:00", "2027-01-14"),
        ("march 5, 2027", "2027-03-05"),
        ("December 3, 2027", "2027-12-03"),
        ("18 Dec", "--12-18"),  # sans année : aucune année devinée
        ("18 Dec - 28 Dec", "--12-18"),
        ("Fri, 02 Apr • 18:00", "--04-02"),
        ("17 Dec - 20 Feb 2027", "--12-17"),  # l'année de la fin ne remplit pas le début
        ("19 Dec - 16 Mar 2027", "--12-19"),
        ("29 février", "--02-29"),  # 2000 est bissextile
    ],
)
def test_les_formes_anglaises_et_en_plage_sont_typees_date(texte: str, attendu: str):
    assert typer(texte) == [Typage("date_publication", attendu)]


@pytest.mark.parametrize(
    "texte",
    [
        "3 chambres",
        "chambres 3",
        "mai 2027",  # un mois et une année, sans jour
        "2027 mai",
        "3 événements près de chez vous",
        "31 avril 2027",  # une date impossible
        "31 avril",
        "Suivi",
        "-48% cette semaine",
        "0",
    ],
)
def test_un_mois_seul_ou_une_date_impossible_n_est_pas_type(texte: str):
    assert [t for t in typer(texte) if t.kind == "date_publication"] == []


def test_les_exemples_de_la_carte():
    assert typer("12 mai 2027") == [Typage("date_publication", "2027-05-12")]
    assert typer("05 May 2027 - 09 May 2027") == [Typage("date_publication", "2027-05-05")]
    assert typer("Sat, 12 Jun 2027 • 19:00") == [Typage("date_publication", "2027-06-12")]
    assert typer("18 Dec") == [Typage("date_publication", "--12-18")]


def _page(valeur: str) -> str:
    return (
        "<html><body>"
        + "".join(
            f'<div class="carte group" data-date="{valeur}"><div class="corps">'
            f"<h3>Artiste {i}</h3><p>3 événements près de chez vous</p></div>"
            f'<a href="/Billets/Artiste-{i}">billets</a></div>'
            for i in range(4)
        )
        + "</body></html>"
    )


def test_un_attribut_data_date_en_anglais_est_une_cellule_typee():
    racine = Selector(text=_page("05 May 2027 - 09 May 2027")).root
    cellules_lues = cellules(racine)
    attr = [c for c in cellules_lues if c.chemin.endswith("@data-date")]
    assert len(attr) == 4
    assert typer(attr[0].texte) == [Typage("date_publication", "2027-05-05")]


@pytest.mark.parametrize(
    ("valeur", "attendu"),
    [
        ("2027-05-05", "2027-05-05"),  # ISO : déjà lu avant, inchangé
        ("05 May 2027 - 09 May 2027", "2027-05-05"),
        ("Sat, 12 Jun 2027 • 19:00", "2027-06-12"),
        ("18 Dec - 28 Dec", "--12-18"),
    ],
)
def test_une_page_a_data_date_lit_sa_date(valeur: str, attendu: str):
    resultat = sans_recette.Extracteur(None).extraire_liste(_page(valeur))
    assert [ligne.get("date_publication") for ligne in resultat.enregistrements] == [attendu] * 4


def test_les_dates_des_cartes_sont_typees_comme_reperage():
    dates = ["05 May 2027 - 09 May 2027", "Sat, 12 Jun 2027 • 19:00", "18 Dec - 28 Dec", "Fri, 02 Apr • 18:00"]
    html = (
        "<html><body>"
        + "".join(
            f'<div class="carte group"><div class="corps"><h3>Artiste {i}</h3><p>{d}</p></div></div>'
            for i, d in enumerate(dates)
        )
        + "</body></html>"
    )
    assert all(reperage._DATE.match(d) for d in dates)
    assert all(typer(d) for d in dates)
    resultat = sans_recette.Extracteur(None).extraire_liste(html)
    assert [ligne["date_publication"] for ligne in resultat.enregistrements] == [
        "2027-05-05",
        "2027-06-12",
        "--12-18",
        "--04-02",
    ]
