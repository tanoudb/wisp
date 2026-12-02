"""Couverture des actions sur les épisodes réels du banc (une vraie passe `auto`, un vrai Chrome), pour l'évaluation
hors ligne d'une autre politique.

Les politiques de Wisp sont déterministes : chaque épisode a une propension de 1.0 pour l'action choisie. Une autre
politique qui choisirait une action jamais tentée dans une case (hôte, type de page) n'a aucune donnée pour être
évaluée : elle est « non estimable » (un estimateur par pondération a besoin d'une propension > 0 de l'action
choisie par la politique évaluée). Le test constate cela sur des épisodes réels ; il n'estime rien.
"""

from __future__ import annotations

import pytest
from site_factice import SiteFactice

from wisp import DriverWisp, cli, navigateur
from wisp.memoire import base
from wisp.memoire.qualite import Filtres, rapport

CRANS = ("rapide", "navigateur", "navigateur-identite")


def non_estimables(couverture: dict) -> list[tuple[str, str, str]]:
    """(hôte, type de page, action) qu'une autre politique pourrait choisir sans qu'aucun épisode l'ait choisie."""
    return [
        (case["hote"], case["type_page"], action)
        for case in couverture["cases"]
        for action in CRANS
        if case["effectifs"].get(action, 0) == 0
    ]


def test_non_estimables_liste_les_actions_sans_effectif():
    couverture = {
        "cases": [
            {"hote": "h", "type_page": "fiche", "effectifs": {"rapide": 3}},
            {"hote": "h", "type_page": "liste", "effectifs": dict.fromkeys(CRANS, 1)},
        ]
    }
    assert non_estimables(couverture) == [("h", "fiche", "navigateur"), ("h", "fiche", "navigateur-identite")]


@pytest.mark.integration
def test_les_episodes_reels_du_banc_sont_deterministes_et_laissent_des_actions_non_estimables(
    tmp_path, monkeypatch, _memoire_isolee
):
    manque = DriverWisp.manque()
    if manque:
        pytest.skip(manque)
    d_origine = navigateur.options_navigateur  # sans gestes humains simulés : la couverture n'en dépend pas
    monkeypatch.setattr(
        navigateur, "options_navigateur", lambda *a, **k: {**d_origine(*a, **k), "interaction_post_page": False}
    )
    monkeypatch.setenv("WISP_HOTES_AUTORISES", "127.0.0.1")
    monkeypatch.setenv("WISP_IDENTITES", str(tmp_path / "identites"))
    with SiteFactice(rc_structure="paginee", rc_regles="standard") as site:
        recette = tmp_path / "recette.yaml"
        recette.write_text(site.recette_regles_cachees(), encoding="utf-8")
        cli.main(  # échauffement de l'identité : la zone exige un visiteur connu d'une session précédente
            ["recolte", "lancer", str(recette), "--moteur", "navigateur", "--identite", "banc", "--sortie",
             str(tmp_path / "prep"), "--sans-memoire", "--sans-cache", "--pages-max", "1"]
        )  # fmt: skip
        site.nouvelle_session()
        sortie = str(tmp_path / "s")
        code = cli.main(
            [
                "recolte",
                "lancer",
                str(recette),
                "--moteur",
                "auto",
                "--identite",
                "banc",
                "--sortie",
                sortie,
                "--sans-cache",
            ]
        )
    assert code == 0
    con = base.ouvrir(_memoire_isolee / "sites.sqlite3", lecture_seule=True)
    try:
        episodes = list(base.lire_episodes(con))
        couverture = rapport(con, Filtres()).couverture
    finally:
        con.close()
    assert episodes
    # déterministe : une propension de 1.0 et toute la masse sur l'action choisie, partout
    assert couverture["propension_min"] == 1.0
    for e in episodes:
        assert e.propension == 1.0
        assert e.distribution is None or (e.distribution[e.action] == 1.0 and sum(e.distribution.values()) == 1.0), (
            e.distribution
        )
    # chaque case a des effectifs, et au moins une action n'a jamais été choisie dans au moins une case
    assert couverture["cases"] and all(sum(c["effectifs"].values()) > 0 for c in couverture["cases"])
    manquantes = non_estimables(couverture)
    assert manquantes, "le banc couvrirait tous les crans partout : à documenter autrement"
