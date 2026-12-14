"""`--generation` : un seul réglage par génération, équivalent exact des options séparées, refus clairs."""

from __future__ import annotations

import argparse
import re
from pathlib import Path

import pytest
from site_factice import SiteFactice

from wisp import cli
from wisp.cli.recolte import lancer
from wisp.generations import GENERATIONS, conflits
from wisp.parcours import Parcours, RefusParcours

RACINE = Path(__file__).resolve().parent.parent

# Ce que chaque génération doit régler : (moteur, mémoire lue et écrite, règles de mémoire, modèle appris, exploration).
ATTENDU = {
    "http": ("http", False, False, False, None),
    "navigateur": ("navigateur", False, False, False, None),
    "auto-regles": ("auto", False, False, False, None),
    "auto-memoire": ("auto", True, True, False, None),
    "auto-bandit": ("auto", True, True, True, None),
    "hasard": ("auto", True, False, False, 1.0),
}


def _vide(**surcharges) -> argparse.Namespace:
    base = dict(generation=None, moteur=None, sans_memoire=False, sans_modele=False, cerveau=None, exploration=None)
    base.update(surcharges)
    return argparse.Namespace(**base)


def test_la_table_est_celle_du_cahier() -> None:
    assert set(GENERATIONS) == set(ATTENDU)
    for nom, (moteur, memoire, cerveau, modele, exploration) in ATTENDU.items():
        g = GENERATIONS[nom]
        assert (g.moteur, g.memoire, g.cerveau, g.modele, g.exploration) == (
            moteur,
            memoire,
            cerveau,
            modele,
            exploration,
        )


def test_le_guide_dit_la_meme_chose_que_la_table() -> None:
    """Chaque ligne du guide `docs/decision.md` porte le nom, puis les options équivalentes écrites par le code."""
    guide = (RACINE / "docs" / "decision.md").read_text(encoding="utf-8")
    for nom, g in GENERATIONS.items():
        assert re.search(rf"\| `--generation {re.escape(nom)}` \| `{re.escape(g.options())}` \|", guide), nom


@pytest.mark.parametrize("nom", sorted(ATTENDU))
def test_les_options_equivalentes_donnent_la_meme_passe(nom, monkeypatch) -> None:
    """`--generation X` et les options écrites à la main règlent exactement les mêmes champs."""
    monkeypatch.setattr("wisp.ia.chargeur.charger_decideur", lambda **_: object())  # un modèle actif quelconque
    moteur, memoire, cerveau, modele, exploration = ATTENDU[nom]
    args = _vide(generation=nom)
    hasard = lancer._appliquer_generation(args)
    assert (args.moteur, not args.sans_memoire, bool(args.cerveau), not args.sans_modele, args.exploration) == (
        moteur, memoire, cerveau, modele, exploration,
    )  # fmt: skip
    assert hasard is (nom == "hasard")
    # la ligne écrite à la main, relue par l'analyseur de la vraie commande, donne les mêmes champs
    ligne = GENERATIONS[nom].options().split()
    a = cli.construire_parser().parse_args(["recolte", "lancer", "r.yaml", *ligne])
    assert (a.moteur, not a.sans_memoire, not a.sans_modele) == (moteur, memoire, modele)
    assert bool(a.cerveau) is cerveau


def test_generation_et_options_separees_se_refusent() -> None:
    assert conflits(_vide(moteur="http")) == ["--moteur"]
    assert conflits(_vide(sans_modele=True, cerveau=True)) == ["--sans-modele", "--cerveau"]
    with pytest.raises(RefusParcours, match="remplace --moteur"):
        lancer._appliquer_generation(_vide(generation="http", moteur="auto"))


def test_le_bandit_sans_modele_actif_est_refuse(monkeypatch) -> None:
    monkeypatch.setattr("wisp.ia.chargeur.charger_decideur", lambda **_: None)
    with pytest.raises(RefusParcours, match="modèle actif"):
        lancer._appliquer_generation(_vide(generation="auto-bandit"))


def _lancer(tmp_path: Path, texte: str, *options: str) -> int:
    recette = tmp_path / "recette.yaml"
    recette.write_text(texte, encoding="utf-8")
    return cli.main(["recolte", "lancer", str(recette), "--sortie", str(tmp_path / "sortie"), *options])


@pytest.fixture
def site():
    with SiteFactice(annonces=6, par_page=3) as s:
        yield s


def test_le_hasard_est_refuse_sur_un_hote_public(tmp_path, site, capsys) -> None:
    texte = site.recette(extra="autorisation: accord écrit de Exemple SA le 01/01/2026\n").replace(
        "127.0.0.1", "exemple.fr"
    )
    assert _lancer(tmp_path, texte, "--generation", "hasard") == 2
    assert "n'est pas un hôte d'expérience" in capsys.readouterr().err
    assert not (tmp_path / "sortie").exists()


def test_exploration_a_1_reste_refusee_sans_generation(tmp_path, site) -> None:
    assert _lancer(tmp_path, site.recette(), "--exploration", "1") == 2


def test_le_hasard_tourne_sur_le_faux_site_avec_epsilon_1(tmp_path, site, monkeypatch) -> None:
    vus = []
    executer = Parcours._executer

    def espion(self, *args, **kwargs):
        vus.append((self.options.exploration, self.options.sans_modele, self.options.memoire))
        return executer(self, *args, **kwargs)

    monkeypatch.setattr(Parcours, "_executer", espion)
    code = _lancer(tmp_path, site.recette(), "--generation", "hasard", "--pages-max", "2")
    assert code in (0, 3)
    assert vus and vus[0] == (1.0, True, True)
