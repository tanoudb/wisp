"""Le groupe de blocs qui porte les champs peut être plus bas que les six premiers candidats.

Mesuré sur la page d'événements Viagogo du 17/12 (page gardée hors dépôt, SSD,
`ecosysteme-hermes/cache/viagogo-evenement-2026-12-17/`) :
`blocs_pour_champs` essayait les **six** premiers groupes candidats par score (des conteneurs de mise en page et des
groupes qui partagent une classe générique : ils ne lisaient rien ou qu'un titre) et s'arrêtait là : le groupe des 9
cartes d'événement
(`li`, `a` — rang 9 derrière les conteneurs) n'était jamais essayé, et la date (`time @datetime`, 9/9) restait
vide (« date 0% »). La page d'accueil, elle, n'a pas bougé (40 cartes, `titre` 100 %, `date` 100 %).
"""

from __future__ import annotations

from parsel import Selector

from wisp.plan import lire_champs
from wisp.reperage import (
    GROUPES_ESSAYES,
    Repere,
    Vide,
    _groupes_notes,
    blocs_pour_champs,
    lire_bloc,
    reperer,
)

CHAMPS = "titre,date,prix:nombre,lieu"


def page_synthetique(conteneurs: int = 4, sections: int = 8, cellules: int = 15) -> str:
    """Une page qui a la forme de la page d'événements : des conteneurs de mise en page (des sections sans titre,
    qui pèsent lourd par leur nombre de cellules), puis 9 cartes d'événement (`li > a`, `time @datetime`, `h3`) et
    6 vignettes d'artiste qui partagent la classe `commun` des cartes (même classe générique que les cartes :
    viagogo, `bway-jTBMCa …`) et portent un `h3` mais aucune date."""
    blocs = "".join(
        '<section class="bloc">' + "".join(f"<p>texte {i} {j}</p>" for j in range(cellules)) + "</section>"
        for i in range(sections)
    )
    conteneurs_html = "".join(f'<div class="panneau">{blocs}</div>' for _ in range(conteneurs))
    cartes = "".join(
        f'<li class="item"><a class="commun carte" href="/e/{i}">'
        f'<time datetime="2027-05-0{i + 1}T19:30:00">mai {i + 1}</time>'
        f'<div class="corps"><h3 class="titre">U2 à Paris {i}</h3>'
        f'<div class="sous"><span>19:30</span><span>Salle {i}</span></div></div></a></li>'
        for i in range(9)
    )
    artistes = "".join(
        f'<a class="commun artiste" href="/a/{i}"><h3 class="titre">Artiste {i}</h3><span>Suivre</span></a>'
        for i in range(6)
    )
    return (
        f"<html><body><div class='page'>{conteneurs_html}"
        f"<div class='liste'><ul class='grille'>{cartes}</ul>{artistes}</div>"
        f"<footer><p>Mentions</p></footer></div></body></html>"
    )


def _lus(groupe, champs) -> int:
    return sum(isinstance(r, Repere) for r in reperer(groupe, champs).values())


def test_le_groupe_des_cartes_est_essaye_au_dela_des_six_premiers(monkeypatch):
    """Le groupe des cartes (rang 7 ici) est essayé : 9 blocs, `titre` et `date` lus ; les six premiers groupes
    candidats sont des conteneurs de mise en page qui ne lisent rien."""
    racine = Selector(text=page_synthetique()).root
    champs = lire_champs(CHAMPS)
    notes = _groupes_notes(racine, 1)
    rangs = [(round(score, 1), len(groupe), _lus(groupe, champs)) for score, _total, groupe in notes[:8]]
    assert all(lus == 0 for _score, _n, lus in rangs[:6]), rangs
    assert any(lus == 2 for _score, _n, lus in rangs[6:]), rangs

    blocs, signature = blocs_pour_champs(racine, champs)
    assert len(blocs) == 9
    assert signature is not None
    reperes = reperer(blocs, champs)
    assert isinstance(reperes["titre"], Repere) and isinstance(reperes["date"], Repere), reperes
    assert lire_bloc(blocs[1], reperes["date"], "https://exemple.test/") == "2027-05-02T19:30:00"


def test_six_groupes_candidats_ne_suffisaient_pas(monkeypatch):
    """Sur la même page avec l'ancienne borne (6 groupes), le groupe des cartes n'est jamais essayé : les blocs
    restent les sections des conteneurs et aucun champ n'est lu."""
    racine = Selector(text=page_synthetique()).root
    champs = lire_champs(CHAMPS)
    monkeypatch.setattr("wisp.reperage.GROUPES_ESSAYES", 6)
    blocs, signature = blocs_pour_champs(racine, champs)
    assert signature is None
    assert len(blocs) == 32  # les sections des quatre conteneurs, pas les cartes
    reperes = reperer(blocs, champs)
    assert all(isinstance(r, Vide) for r in reperes.values()), reperes


def test_la_borne_des_groupes_essayes_est_douze():
    assert GROUPES_ESSAYES == 12
