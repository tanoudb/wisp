"""Viagogo (17/12/2026) : un squelette de chargement n'est pas un élément de la liste, et une date de billetterie
(plage, jour de la semaine, heure après le point médian, sans l'année) est lue.

Mesuré sur la page réelle `https://www.viagogo.fr/` gardée le 17/12 (structure inventée ici, aucun réseau) :
`blocs_pour_champs` rendait **68** blocs dont 28 squelettes (`div` vides sous un ancêtre `aria-hidden="true"`) :
68 lignes (28 vides), `titre` 40/68 = 59 %, `date` 0 %, `prix` 0 %, `lieu` 0 % — 15 % de complétude. Après :
**40** blocs (les cartes), `titre` 40/40, `date` 40/40 (les dates de la page : « 05 May 2027 - 09 May 2027 »,
« Fri, 02 Apr • 18:00 », « 18 Dec - 28 Dec » — que `_DATE` ne lisait pas).

Un mois s'écrit en toutes lettres (français ou anglais) : « 3 chambres » n'est pas une date.
"""

from __future__ import annotations

import pytest
from parsel import Selector

from wisp.plan import lire_champs
from wisp.reperage import _DATE, Repere, blocs_pour_champs, lignes_de_pages

BASE = "https://www.viagogo.fr/"
CHAMPS = "titre, date"
CLASSES = "carte group"


def carte(titre: str, date: str) -> str:
    return (
        f'<div class="{CLASSES}"><div class="corps">'
        f'<img src="https://exemple.test/{titre}.jpg" alt="{titre}"/>'
        f"<h3>{titre}</h3><p>{date}</p><p>3 événements près de chez vous</p></div>"
        f'<a href="/Billets/{titre}">billets</a></div>'
    )


def squelette() -> str:
    """Un squelette de chargement : des `div` à largeur, aucun texte, sous un ancêtre `aria-hidden="true"`."""
    return (
        f'<div class="{CLASSES}"><div class="ligne" style="width: 70%"></div>'
        f'<div class="ligne" style="width: 50%"></div></div>'
    )


def page(*blocs: str) -> object:
    return Selector(text=f"<html><body><main>{''.join(blocs)}</main></body></html>").root


DATES = ["05 May 2027 - 09 May 2027", "Fri, 02 Apr • 18:00", "23 Apr 2027 - 24 Apr 2027", "18 Dec - 28 Dec"]


def test_un_squelette_sous_un_ancetre_masque_n_est_pas_un_element():
    racine = page(
        *[carte(f"Artiste {i}", DATE) for i, DATE in enumerate(DATES)],
        f'<div aria-hidden="true">{squelette()}{squelette()}</div>',
    )
    champs = lire_champs(CHAMPS)
    blocs, _ = blocs_pour_champs(racine, champs)
    assert len(blocs) == 4  # les 4 cartes, pas les 2 squelettes
    lignes, reperes, fiche = lignes_de_pages([(racine, BASE)], champs)
    assert not fiche
    assert len(lignes) == 4
    assert all(ligne["titre"] and ligne["date"] for ligne in lignes)


def test_un_bloc_sans_contenu_ne_compte_pas_dans_le_groupe():
    """Sans ancêtre masqué non plus : un bloc sans aucune cellule n'est pas un élément de la liste."""
    racine = page(*[carte(f"Artiste {i}", DATE) for i, DATE in enumerate(DATES)], squelette())
    blocs, _ = blocs_pour_champs(racine, lire_champs(CHAMPS))
    assert len(blocs) == 4


def test_les_dates_d_une_carte_de_billetterie_sont_lues():
    racine = page(*[carte(f"Artiste {i}", DATE) for i, DATE in enumerate(DATES)])
    champs = lire_champs(CHAMPS)
    lignes, reperes, _ = lignes_de_pages([(racine, BASE)], champs)
    assert isinstance(reperes["date"], Repere), reperes["date"]
    assert [ligne["date"] for ligne in lignes] == DATES
    assert [ligne["titre"] for ligne in lignes] == [f"Artiste {i}" for i in range(4)]


@pytest.mark.parametrize(
    "texte",
    [
        "04/05/2027",
        "2026-12-17",
        "2026-12-17T00:00:00Z",
        "12 mai 2027",
        "05 May 2027 - 09 May 2027",
        "18 Dec - 28 Dec",
        "17 Dec - 20 Feb 2027",
        "Fri, 02 Apr • 18:00",
        "Sat, 12 Jun 2027 • 19:00",
        "Thu, 14 Jan 2027 • 20:00",
        "12 février 2027",
        "march 5, 2027",
    ],
)
def test_la_forme_d_une_date_de_billetterie_est_reconnue(texte):
    assert _DATE.match(texte), texte


@pytest.mark.parametrize(
    "texte",
    ["3 chambres", "3 événements près de chez vous", "Suivi", "Suivre", "0", "-48% cette semaine", "12,50 €"],
)
def test_un_mot_ou_un_nombre_n_est_pas_une_date(texte):
    assert not _DATE.match(texte), texte
