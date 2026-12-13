"""L'exploration est bornée : propension exacte, jamais hors hôte d'expérience, arrêtée par un refus."""

from __future__ import annotations

import pytest
from outils_memoire import episode

from wisp.ia.decision import decision_deterministe
from wisp.ia.exploration import (
    EPSILON_MAX,
    ExperienceRefusee,
    Exploration,
    charger_sites_autorises,
    chemin_par_defaut,
    hote_d_experience,
)
from wisp.memoire.schema import valider

CRANS = ("rapide", "navigateur", "navigateur-identite")


def _base(action: str = "navigateur"):
    return decision_deterministe("cran", action, CRANS, {}, politique="regles-fixes", version_politique="1")


def test_propension_exacte_et_somme_un() -> None:
    explo = Exploration(0.2, 1, {})
    possibles = ("a", "b", "c", "d")
    base = decision_deterministe("rythme", "a", possibles, {}, politique="regles-fixes", version_politique="1")
    d = explo.choisir("rythme", "hote-001.localhost", base, possibles)
    assert d is not None
    assert d.distribution["a"] == pytest.approx(0.85, abs=1e-12)
    assert all(d.distribution[c] == pytest.approx(0.05, abs=1e-12) for c in "bcd")
    assert sum(d.distribution.values()) == pytest.approx(1.0, abs=1e-9)
    assert d.propension == d.distribution[str(d.action)]


def test_un_episode_construit_avec_ces_valeurs_est_valide() -> None:
    d = Exploration(0.15, 3, {}).choisir("cran", "hote-001.localhost", _base(), CRANS)
    assert d is not None
    e = episode(
        politique=d.politique, version_politique=d.version_politique, action=d.action,
        actions_possibles=d.possibles, propension=d.propension, distribution=d.distribution,
    )  # fmt: skip
    assert valider(e) == []


def test_frequences_empiriques_proches_des_propensions() -> None:
    explo = Exploration(0.3, 7, {})
    compte = dict.fromkeys(CRANS, 0)
    for _ in range(20_000):
        d = explo.choisir("cran", "127.0.0.1", _base("rapide"), CRANS)
        compte[d.action] += 1
    attendu = {"rapide": 0.7 + 0.1, "navigateur": 0.1, "navigateur-identite": 0.1}
    for c in CRANS:
        assert abs(compte[c] / 20_000 - attendu[c]) < 0.01


def test_aucune_exploration_hors_hote_d_experience() -> None:
    explo = Exploration(0.3, 1, {})
    base = _base()
    assert all(explo.choisir("cran", "exemple.fr", base, CRANS) is base for _ in range(200))
    assert explo.explorations() == 0 and not explo.permise("exemple.fr")


def test_hote_localhost_et_sous_domaines_sont_des_hotes_d_experience() -> None:
    for h in ("127.0.0.1", "localhost", "::1", "hote-001.localhost", "A.B.LOCALHOST"):
        assert hote_d_experience(h, {})
    assert not hote_d_experience("localhost.exemple.fr", {})
    assert hote_d_experience("exemple.fr", {"exemple.fr": "accord"})


def test_ligne_sans_autorisation_refusee(tmp_path) -> None:
    f = tmp_path / "s.yaml"
    f.write_text("sites:\n  - hote: exemple.fr\n    autorisation: ''\n", encoding="utf-8")
    with pytest.raises(ExperienceRefusee):
        charger_sites_autorises(f)
    f.write_text("sites:\n  - hote: exemple.fr\n    autorisation: accord du 03/12\n", encoding="utf-8")
    assert charger_sites_autorises(f) == {"exemple.fr": "accord du 03/12"}


def test_la_liste_du_depot_est_vide() -> None:
    assert charger_sites_autorises(chemin_par_defaut()) == {}


def test_epsilon_hors_borne_refuse() -> None:
    for eps in (-0.1, EPSILON_MAX + 0.01):
        with pytest.raises(ExperienceRefusee):
            Exploration(eps, 1, {})


def test_hote_arrete_ne_rejoue_plus() -> None:
    explo = Exploration(0.3, 1, {})
    base = _base()
    assert explo.choisir("cran", "hote-001.localhost", base, CRANS) is not base
    explo.hote_arrete("hote-001.localhost")
    assert all(explo.choisir("cran", "hote-001.localhost", base, CRANS) is base for _ in range(50))
    assert explo.choisir("cran", "hote-002.localhost", base, CRANS) is not base


def test_base_non_deterministe_est_melangee_sans_perdre_de_masse() -> None:
    from wisp.ia.decision import Decision

    base = Decision("cran", "rapide", CRANS, "bandit-reference", "b@1", 0.6,
                    {"rapide": 0.6, "navigateur": 0.4, "navigateur-identite": 0.0}, {})  # fmt: skip
    d = Exploration(0.3, 2, {}).choisir("cran", "localhost", base, CRANS)
    assert d.distribution["navigateur-identite"] == pytest.approx(0.1)
    assert d.distribution["rapide"] == pytest.approx(0.7 * 0.6 + 0.1)
