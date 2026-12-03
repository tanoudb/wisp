"""Jeux d'entraînement : faits à la date, séparation hôtes/périodes, censure, filtres déclarés."""

from __future__ import annotations

import dataclasses

import pytest
from outils_memoire import episode

from wisp.ia.banc import generer_hotes
from wisp.ia.collecte import DEBUT_EPOQUE, collecter
from wisp.ia.contexte import ContexteV1
from wisp.ia.jeux import (
    SeparationRefusee,
    construire_jeu,
    echantillons_cran,
    echantillons_decisions,
    faits_a_la_date,
    jour_de,
    separer,
    verifier_separation,
)
from wisp.memoire.instantanes import geler
from wisp.memoire.qualite import Filtres


@pytest.fixture(scope="module")
def collecte():
    return collecter(generer_hotes(1, 6), range(6), pages=30, epsilon=0.15, graine=1)


def _ep(hote: str, jour: int, passe: str, **champs):
    return episode(hote=hote, passe=passe, horodatage=DEBUT_EPOQUE + jour * 86_400 + 5, **champs)


def test_les_faits_ne_viennent_que_des_passes_anterieures() -> None:
    eps = [
        _ep("a.test", 0, "p0", action="navigateur", issue="ok"),
        _ep("a.test", 0, "p0", action="rapide", issue="bloque", tentative=2),
        _ep("a.test", 1, "p1", action="rapide", issue="ok"),
    ]
    faits = {e.passe: f for e, f in faits_a_la_date(eps)}
    assert faits["p0"] is None  # rien avant la première passe
    assert faits["p1"] is not None  # la passe 0 compte pour la passe 1


def test_les_faits_ignorent_les_episodes_d_une_passe_concurrente_posterieurs_au_debut() -> None:
    """A commence avant B mais continue après : ses épisodes tardifs sont dans le futur de B (constat 4)."""
    t0 = DEBUT_EPOQUE
    eps = [
        episode(hote="a.test", passe="A", horodatage=t0 + 0, issue="ok"),
        episode(hote="a.test", passe="B", horodatage=t0 + 10, issue="ok"),
        episode(hote="a.test", passe="A", horodatage=t0 + 20, issue="limite"),
    ]
    faits = {e.horodatage: f for e, f in faits_a_la_date(eps)}
    assert faits[t0 + 10] is not None
    assert faits[t0 + 10].limites_recentes == 0  # la « limite » de A à t=20 est dans le futur de B


def test_les_faits_d_une_passe_ignorent_ses_propres_episodes() -> None:
    eps = [_ep("a.test", 0, "p0", issue="ok"), _ep("a.test", 0, "p0", issue="ok", tentative=2)]
    assert all(f is None for _, f in faits_a_la_date(eps))


def test_echantillons_cran_seulement_le_depart_et_les_issues_connues(collecte) -> None:
    ech = echantillons_cran(collecte.episodes, ContexteV1())
    departs = [e for e in collecte.episodes if e.tentative == 1 and e.issue is not None]
    assert len(ech) == len(departs) > 0
    assert all(len(x.contexte) == ContexteV1().dimension for x in ech)
    assert all(x.propension > 0 for x in ech)


def test_la_separation_refuse_un_hote_commun_et_une_periode_chevauchante() -> None:
    a = [_ep("a.test", 0, "p0")]
    b = [_ep("a.test", 3, "p1")]
    with pytest.raises(SeparationRefusee, match="hôte"):
        verifier_separation(a, b, 2)
    with pytest.raises(SeparationRefusee, match="périodes"):
        verifier_separation([_ep("a.test", 3, "p")], [_ep("b.test", 4, "q")], 2)


def test_separer_donne_des_jeux_disjoints_par_hote_et_par_jour(collecte) -> None:
    hotes = sorted({e.hote for e in collecte.episodes})
    jeu = separer(collecte.episodes, hotes_evaluation=hotes[:2], jour_de_coupure=3)
    assert not jeu.hotes_entrainement & jeu.hotes_evaluation
    assert all(jour_de(e) < 3 for e in jeu.entrainement) and all(jour_de(e) >= 3 for e in jeu.evaluation)
    assert jeu.entrainement and jeu.evaluation


def test_separer_refuse_une_liste_d_entrainement_qui_contient_un_hote_d_evaluation(collecte) -> None:
    hotes = sorted({e.hote for e in collecte.episodes})
    with pytest.raises(SeparationRefusee):
        separer(collecte.episodes, hotes_evaluation=hotes[:2], jour_de_coupure=3, hotes_entrainement=hotes[:3])


def test_les_trajectoires_censurees_sont_exclues(collecte) -> None:
    decisions = [d for d in collecte.decisions if d.point == "rythme"]
    cens = [dataclasses.replace(d, resultat=None) for d in decisions]
    assert echantillons_decisions(cens, ContexteV1(), "rythme") == []
    assert len(echantillons_decisions(decisions, ContexteV1(), "rythme")) == sum(
        d.resultat is not None for d in decisions
    )


def test_construire_jeu_refuse_le_sensible_et_le_melange_non_declare(tmp_path) -> None:
    from wisp.memoire import base

    con = base.ouvrir(tmp_path / "m.sqlite3")
    base.inserer(con, [episode(source="reel", hote="r.test"), episode(source="synthetique", hote="s.test")])
    geler(con, "melange", Filtres(), avec_incompletes=True, racine=tmp_path)
    with pytest.raises(ValueError, match="mélangés"):
        construire_jeu(tmp_path, "melange", {})
    assert len(construire_jeu(tmp_path, "melange", {"melange_reel_banc": True})) == 2
