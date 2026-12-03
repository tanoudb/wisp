"""Le banc : règles cachées par hôte et par période, simulateur sans réseau ni aléa global."""

from __future__ import annotations

import random

from site_factice import REGLES_RC

from wisp.ia.banc import (
    FOURNISSEUR_DE_FAMILLE,
    REGLES_FAMILLE,
    TYPES_PAGE,
    HoteSimule,
    Periode,
    Simulateur,
    generer_hotes,
)


def _hote(limite=None, bannir=None) -> HoteSimule:
    regles = {"liste": "rapide", "categorie": "rapide", "fiche": "navigateur", "zone": "navigateur-identite"}
    return HoteSimule("hote-000.localhost", "standard", "cloudflare", (Periode(0, regles, limite, bannir),))


def test_regles_famille_egales_a_regles_rc() -> None:
    assert REGLES_FAMILLE == REGLES_RC


def test_generer_hotes_est_deterministe() -> None:
    assert generer_hotes(1, 10) == generer_hotes(1, 10)
    assert generer_hotes(1, 10) != generer_hotes(2, 10)
    assert generer_hotes(1, 5, premier=3) == generer_hotes(1, 8)[3:]


def test_chaque_hote_a_un_changement_de_regle_au_jour_3() -> None:
    for h in generer_hotes(3, 20):
        assert len(h.periodes) == 2 and h.periodes[1].a_partir_du_jour == 3
        assert any(h.periodes[0].regles[t] != h.periodes[1].regles[t] for t in TYPES_PAGE)
    assert all(len(h.periodes) == 1 for h in generer_hotes(3, 5, avec_changement=False))


def test_le_fournisseur_suit_la_famille_sauf_banc_decorrele() -> None:
    hotes = generer_hotes(4, 60)
    assert all(h.fournisseur == FOURNISSEUR_DE_FAMILLE[h.famille] for h in hotes)
    decorreles = generer_hotes(4, 60, fournisseur_decorrele=True)
    assert any(h.fournisseur != FOURNISSEUR_DE_FAMILLE[h.famille] for h in decorreles)


def test_un_cran_suffisant_reussit_et_un_cran_insuffisant_echoue() -> None:
    sim = Simulateur([_hote()], 1, bruit_reseau=0)
    h = "hote-000.localhost"
    # Calibré (banc, 60 passages sur 60) : le cran rapide, sur une page protégée, obtient un défi (plus une page vide).
    assert sim.tenter(h, "fiche", "rapide", 0).issue == "defi"
    t = sim.tenter(h, "zone", "navigateur", 0)
    assert (t.issue, t.motif) == ("bloque", "statut_4xx")
    assert sim.tenter(h, "liste", "navigateur-identite", 0).issue == "ok"
    assert sim.tenter(h, "fiche", "navigateur", 0).issue == "ok"


def test_limite_apres_la_fenetre() -> None:
    sim = Simulateur([_hote(limite=3)], 1, bruit_reseau=0)
    h = "hote-000.localhost"
    issues = [sim.tenter(h, "liste", "rapide", 0, t=i * 0.5).issue for i in range(5)]
    assert issues == ["ok", "ok", "ok", "limite", "limite"]


def test_ralentir_reduit_les_limites() -> None:
    def limites(delai: float) -> int:
        sim = Simulateur([_hote(limite=4)], 1, bruit_reseau=0)
        return sum(
            sim.tenter("hote-000.localhost", "liste", "rapide", 0, t=i * delai).issue == "limite" for i in range(40)
        )

    assert limites(1.0) > limites(2.0) > limites(4.0) == 0


def test_bannissement_propre_a_l_identite() -> None:
    sim = Simulateur([_hote(bannir=3)], 1, bruit_reseau=0)
    h = "hote-000.localhost"
    for _ in range(3):
        sim.tenter(h, "liste", "rapide", 0, "id-0")
    banni = sim.tenter(h, "liste", "rapide", 0, "id-0")
    assert (banni.issue, banni.motif) == ("bloque", "bannissement")
    assert sim.tenter(h, "liste", "rapide", 0, "id-1").issue == "ok"


def test_la_verite_change_avec_le_jour() -> None:
    h = generer_hotes(5, 1)[0]
    sim = Simulateur([h], 1)
    types = [t for t in TYPES_PAGE if h.periodes[0].regles[t] != h.periodes[1].regles[t]]
    assert sim.cran_suffisant(h.nom, types[0], 2) != sim.cran_suffisant(h.nom, types[0], 3)


def test_le_fournisseur_n_est_observe_qu_apres_une_tentative() -> None:
    sim = Simulateur([_hote()], 1)
    assert sim.fournisseur_observe("hote-000.localhost") == "aucun"
    sim.tenter("hote-000.localhost", "liste", "rapide", 0)
    assert sim.fournisseur_observe("hote-000.localhost") == "cloudflare"


def test_aucun_aleatoire_global() -> None:
    def issues(avant: int | None) -> list[str]:
        if avant is not None:
            random.seed(avant)
        sim = Simulateur([_hote()], 7, bruit_reseau=0.3)
        return [sim.tenter("hote-000.localhost", "liste", "rapide", 0, t=i).issue for i in range(50)]

    base = issues(None)
    assert issues(1) == base == issues(2)
