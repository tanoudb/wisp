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


def test_exploration_et_sans_modele_sont_gardes_puis_repris(tmp_path, site, monkeypatch) -> None:
    """Constat 5 : les options de la partie 2 sont écrites dans l'état de la passe et rétablies à la reprise."""
    from wisp.etat import Etat
    from wisp.parcours import Parcours

    code = _lancer(tmp_path, site.recette(), "--exploration", "0.1", "--sans-modele", "--pages-max", "2")
    assert code in (0, 3)
    etat = Etat(tmp_path / "sortie" / "etat.sqlite3")
    passe = etat.derniere_passe()
    etat.fermer()
    assert passe["options"]["exploration"] == 0.1 and passe["options"]["sans_modele"] is True
    vus = []
    executer = Parcours._executer

    def espion(self, *args, **kwargs):
        vus.append((self.options.exploration, self.options.sans_modele))
        return executer(self, *args, **kwargs)

    monkeypatch.setattr(Parcours, "_executer", espion)
    cli.main(["recolte", "reprendre", passe["recette"], "--sortie", str(tmp_path / "sortie"), "--pages-max", "2"])
    assert vus == [(0.1, True)]


def test_sans_modele_est_transmis_a_la_recolte_partagee(tmp_path, site, monkeypatch) -> None:
    """Constat 5 : `--sans-modele` suit aux visites d'une récolte partagée (les identités reçoivent ces options)."""
    from wisp import gestionnaire
    from wisp.parcours import Parcours

    vus = []
    monkeypatch.setattr(gestionnaire, "controler_identites", lambda *a, **k: ([], []))
    monkeypatch.setattr(Parcours, "ouvrir_passe_partagee", lambda self, *a, **k: None)
    from wisp.cli.recolte import partagee

    monkeypatch.setattr(partagee, "_faire_vivre", lambda modele, *a, **k: vus.append(modele.options.sans_modele) or 0)
    recette = tmp_path / "recette.yaml"
    recette.write_text(site.recette(), encoding="utf-8")
    cli.main([
        "recolte", "lancer", str(recette), "--sortie", str(tmp_path / "s"), "--moteur", "navigateur",
        "--identites", "a,b", "--sans-modele",
    ])  # fmt: skip
    assert vus == [True]
