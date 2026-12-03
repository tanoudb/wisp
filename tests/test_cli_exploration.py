"""`--exploration` : refusée avant toute requête hors hôte d'expérience, acceptée sur le faux site."""

from __future__ import annotations

from pathlib import Path

import pytest
from site_factice import SiteFactice

from wisp import cli


@pytest.fixture
def site():
    with SiteFactice(annonces=6, par_page=3) as s:
        yield s


def _lancer(tmp_path: Path, texte: str, *options: str) -> int:
    recette = tmp_path / "recette.yaml"
    recette.write_text(texte, encoding="utf-8")
    return cli.main(["recolte", "lancer", str(recette), "--sortie", str(tmp_path / "sortie"), *options])


def test_option_exploration_refusee_sur_un_hote_public(tmp_path, site, capsys) -> None:
    texte = site.recette(extra="autorisation: accord écrit de Exemple SA le 01/01/2026\n").replace(
        "127.0.0.1", "exemple.fr"
    )
    code = _lancer(tmp_path, texte, "--exploration", "0.1")
    assert code == 2
    assert "n'est pas un hôte d'expérience" in capsys.readouterr().err
    assert not (tmp_path / "sortie").exists()  # aucune requête partie, rien d'écrit


def test_exploration_hors_borne_refusee(tmp_path, site) -> None:
    assert _lancer(tmp_path, site.recette(), "--exploration", "0.9") == 2
    assert _lancer(tmp_path, site.recette(), "--exploration", "-0.1") == 2


def test_exploration_acceptee_sur_le_faux_site(tmp_path, site) -> None:
    assert _lancer(tmp_path, site.recette(), "--exploration", "0.1", "--pages-max", "2") in (0, 3)
