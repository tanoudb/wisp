"""Brique multi-sources, hors ligne : sources factices, horloge factice, aucun réseau."""

from __future__ import annotations

import pytest

from wisp.sources import (
    BudgetVolume,
    Observation,
    Protection,
    SourceCandidate,
    choisir_source,
    recouper,
    selectionner,
)

API = SourceCandidate(
    "api-ouverte", "api.exemple.test", Protection.OUVERTE, cout=1.0, champs=frozenset({"prix", "ville"})
)
AGREGATEUR = SourceCandidate(
    "agregateur", "agregateur.exemple.test", Protection.LEGERE, cout=2.0, champs=frozenset({"prix", "ville", "lien"})
)
FORTERESSE = SourceCandidate(
    "forteresse",
    "forteresse.exemple.test",
    Protection.FORTERESSE,
    cout=1.0,
    champs=frozenset({"prix", "ville", "lien"}),
)


class Horloge:
    def __init__(self) -> None:
        self.t = 0.0

    def __call__(self) -> float:
        return self.t


# ── sélecteur ─────────────────────────────────────────────────────────────────────────────────
def test_le_selecteur_prefere_la_moins_protegee():
    assert [s.nom for s in selectionner([FORTERESSE, AGREGATEUR, API])] == ["api-ouverte", "agregateur", "forteresse"]


def test_a_protection_egale_le_moins_cher_puis_le_nom():
    a = SourceCandidate("b", "b.test", Protection.LEGERE, cout=1.0)
    b = SourceCandidate("a", "a.test", Protection.LEGERE, cout=1.0)
    c = SourceCandidate("c", "c.test", Protection.LEGERE, cout=0.5)
    assert [s.nom for s in selectionner([a, b, c])] == ["c", "a", "b"]


def test_le_selecteur_ecarte_une_source_qui_ne_couvre_pas_les_champs_demandes():
    assert [s.nom for s in selectionner([API, AGREGATEUR, FORTERESSE], champs={"lien"})] == ["agregateur", "forteresse"]


def test_le_selecteur_ecarte_les_exclues_et_ne_modifie_pas_l_entree():
    entree = [FORTERESSE, API]
    assert [s.nom for s in selectionner(entree, exclues={"api-ouverte"})] == ["forteresse"]
    assert entree == [FORTERESSE, API]


def test_une_source_sans_champs_declares_couvre_tout():
    libre = SourceCandidate("libre", "libre.test", Protection.OUVERTE)
    assert selectionner([libre], champs={"x"}) == [libre]


def test_un_cout_negatif_ou_un_nom_vide_est_refuse():
    with pytest.raises(ValueError):
        SourceCandidate("x", "x.test", Protection.OUVERTE, cout=-1)
    with pytest.raises(ValueError):
        SourceCandidate("", "x.test", Protection.OUVERTE)


# ── budget ────────────────────────────────────────────────────────────────────────────────────
def test_le_budget_continue_sous_le_seuil_et_bascule_a_l_approche_du_plafond():
    h = Horloge()
    b = BudgetVolume({"api.exemple.test": 10}, fenetre_s=60, marge=0.8, horloge=h)
    for _ in range(7):
        b.enregistrer("api.exemple.test")
    assert b.decision("api.exemple.test") == "continuer"
    b.enregistrer("api.exemple.test")  # 8 sur 10 : seuil atteint
    assert b.decision("api.exemple.test") == "basculer"
    assert b.restant("api.exemple.test") == 2


def test_le_budget_repart_quand_la_fenetre_est_ecoulee():
    h = Horloge()
    b = BudgetVolume({"s.test": 5}, fenetre_s=60, marge=1.0, horloge=h)
    for _ in range(5):
        b.enregistrer("s.test")
    assert b.decision("s.test") == "basculer"
    h.t = 61
    assert b.decision("s.test") == "continuer"
    assert b.restant("s.test") == 5


def test_un_hote_sans_plafond_n_est_jamais_limite():
    b = BudgetVolume({}, fenetre_s=60, horloge=Horloge())
    b.enregistrer("x.test", 1000)
    assert b.decision("x.test") == "continuer"


def test_le_plafond_par_adresse_est_compte_a_part():
    b = BudgetVolume({"s.test": 100}, fenetre_s=60, marge=1.0, plafond_par_ip=3, horloge=Horloge())
    for _ in range(3):
        b.enregistrer("s.test", ip="10.0.0.1")
    assert b.decision("s.test", ip="10.0.0.1") == "basculer"
    assert b.decision("s.test", ip="10.0.0.2") == "continuer"


def test_une_demande_qui_depasserait_le_plafond_fait_basculer():
    b = BudgetVolume({"s.test": 10}, fenetre_s=60, marge=1.0, horloge=Horloge())
    b.enregistrer("s.test", 8)
    assert b.decision("s.test", demande=3) == "basculer"
    assert b.decision("s.test", demande=2) == "continuer"


def test_budget_refuse_les_parametres_absurdes():
    with pytest.raises(ValueError):
        BudgetVolume({"s.test": 0}, fenetre_s=60)
    with pytest.raises(ValueError):
        BudgetVolume({}, fenetre_s=0)
    with pytest.raises(ValueError):
        BudgetVolume({}, fenetre_s=60, marge=1.5)


# ── choix = sélecteur + budget ────────────────────────────────────────────────────────────────
def test_choisir_prend_la_premiere_source_tant_que_son_budget_le_permet():
    b = BudgetVolume({API.hote: 10, AGREGATEUR.hote: 10}, fenetre_s=60, horloge=Horloge())
    choix = choisir_source(selectionner([FORTERESSE, AGREGATEUR, API]), b)
    assert choix.source == API and choix.bascule is False


def test_choisir_bascule_vers_la_suivante_quand_le_plafond_approche():
    b = BudgetVolume({API.hote: 10, AGREGATEUR.hote: 10}, fenetre_s=60, marge=0.8, horloge=Horloge())
    b.enregistrer(API.hote, 8)
    choix = choisir_source(selectionner([API, AGREGATEUR, FORTERESSE]), b)
    assert choix.source == AGREGATEUR
    assert choix.bascule is True
    assert "api-ouverte" in choix.raison


def test_choisir_ne_pousse_pas_le_volume_quand_toutes_les_sources_sont_a_leur_seuil():
    b = BudgetVolume({API.hote: 4, AGREGATEUR.hote: 4}, fenetre_s=60, marge=0.5, horloge=Horloge())
    b.enregistrer(API.hote, 2)
    b.enregistrer(AGREGATEUR.hote, 2)
    choix = choisir_source(selectionner([API, AGREGATEUR]), b)
    assert choix.source is None
    assert choix.bascule is True


def test_choisir_sans_aucune_source_dit_pourquoi():
    choix = choisir_source([], BudgetVolume({}, fenetre_s=60))
    assert choix.source is None and "aucune source" in choix.raison


# ── recoupement ───────────────────────────────────────────────────────────────────────────────
def test_deux_sources_d_accord_donnent_une_valeur():
    f = recouper("a1", {"prix": [Observation("api", 250000), Observation("agregateur", 250000)]})
    c = f.champs["prix"]
    assert (c.statut, c.valeur) == ("accord", 250000)
    assert {o.source for o in c.origines} == {"api", "agregateur"}
    assert f.divergences == ()


def test_l_accord_ignore_la_casse_et_les_espaces_mais_garde_la_premiere_forme():
    f = recouper("a1", {"ville": [Observation("api", "Lyon"), Observation("agregateur", "  lyon ")]})
    assert f.champs["ville"].statut == "accord"
    assert f.champs["ville"].valeur == "Lyon"


def test_deux_sources_en_desaccord_donnent_une_divergence_sans_valeur_inventee():
    f = recouper("a1", {"prix": [Observation("api", 250000), Observation("agregateur", 260000)]})
    c = f.champs["prix"]
    assert c.statut == "divergence"
    assert c.valeur is None
    assert {(o.source, o.valeur) for o in c.origines} == {("api", 250000), ("agregateur", 260000)}
    assert f.divergences == ("prix",)


def test_la_majorite_stricte_l_emporte_et_le_dissident_est_signale():
    obs = [Observation("a", 100), Observation("b", 100), Observation("c", 120)]
    c = recouper("x", {"prix": obs}).champs["prix"]
    assert (c.statut, c.valeur) == ("majorite", 100)
    assert [(o.source, o.valeur) for o in c.dissidents] == [("c", 120)]


def test_une_egalite_sans_majorite_reste_une_divergence():
    obs = [Observation("a", 1), Observation("b", 1), Observation("c", 2), Observation("d", 2)]
    c = recouper("x", {"prix": obs}).champs["prix"]
    assert c.statut == "divergence" and c.valeur is None


def test_une_seule_source_est_dite_unique_pas_confirmee():
    c = recouper("x", {"prix": [Observation("a", 5)]}).champs["prix"]
    assert (c.statut, c.valeur) == ("unique", 5)


def test_les_valeurs_vides_ne_comptent_pas_et_un_champ_vide_partout_est_absent():
    f = recouper(
        "x",
        {
            "prix": [Observation("a", None), Observation("b", "")],
            "ville": [Observation("a", None), Observation("b", "Nice")],
        },
    )
    assert f.champs["prix"].statut == "absent" and f.champs["prix"].valeur is None
    assert f.champs["ville"].statut == "unique" and f.champs["ville"].valeur == "Nice"


def test_zero_n_est_pas_vide():
    c = recouper("x", {"prix": [Observation("a", 0), Observation("b", 0)]}).champs["prix"]
    assert (c.statut, c.valeur) == ("accord", 0)


def test_recouper_une_source_ne_compte_qu_une_fois_par_champ():
    c = recouper("x", {"prix": [Observation("a", 1), Observation("a", 2)]}).champs["prix"]
    assert c.statut == "divergence"  # une même source qui se contredit ne fait pas majorité


def test_recouper_des_entites_regroupe_par_cle_et_garde_l_ordre():
    from wisp.sources import recouper_entites

    par_source = {
        "api": [{"id": "1", "prix": 10}, {"id": "2", "prix": 20}],
        "agregateur": [{"id": "2", "prix": 21}, {"id": "3", "prix": 30}],
    }
    res = recouper_entites(par_source, cle="id")
    assert [e.cle for e in res] == ["1", "2", "3"]
    assert res[0].champs["prix"].statut == "unique"
    assert res[1].champs["prix"].statut == "divergence"
    assert res[1].divergences == ("prix",)
    assert "id" not in res[1].champs
