"""Le chargement par lots d'une page rendue : défilement infini et bouton « voir plus » (`chargement` d'un type).
La boucle (`chargement.charger_la_suite`) est jouée sur une fausse page ; le format est contrôlé à la lecture."""

from __future__ import annotations

import pytest

from wisp.chargement import charger_la_suite
from wisp.recettes import RecetteInvalide, lire_texte


class FaussePage:
    """Une page qui livre `lot` éléments de plus à chaque défilement ou clic, jusqu'à `total` ; `retard` : nombre
    d'interrogations avant que le lot n'apparaisse (la page est lente) ; `vide` : les lots n'arrivent jamais."""

    def __init__(self, depart=10, lot=10, total=100, retard=0, vide=False, bouton=True):
        self.n, self.lot, self.total, self.retard, self.vide = depart, lot, total, retard, vide
        self.bouton, self.en_attente, self.temps, self.actions = bouton, None, 0.0, 0

    def compter(self, selecteur):
        if self.en_attente is not None:
            self.en_attente -= 1
            if self.en_attente < 0:
                self.n = min(self.total, self.n + self.lot)
                self.en_attente = None
        return self.n

    def _declencher(self):
        self.actions += 1
        if not self.vide and self.n < self.total:
            self.en_attente = self.retard

    def defiler_vers_le_bas(self):
        self._declencher()

    def cliquer(self, selecteur):
        if not self.bouton or self.n >= self.total:
            return False
        self._declencher()
        return True

    def attendre(self, secondes):
        self.temps += secondes


def regle(**kw):
    texte = (
        "recette: 1\nnom: x\nhotes: [localhost]\nmoteur: navigateur\ndepart: [{url: 'http://localhost/', type: l}]\n"
    )
    texte += (
        "pages:\n  l:\n    url: '^/'\n    requis: '.q'\n    chargement: {"
        + ", ".join(f"{k}: {v}" for k, v in kw.items())
        + "}\n"
    )
    return lire_texte(texte).pages["l"].chargement


def jouer(page, **kw):
    return charger_la_suite(page, regle(**kw), ".q", horloge=lambda: page.temps)


def test_le_defilement_va_jusqu_au_bout_de_la_liste():
    page = FaussePage()
    bilan = jouer(page, defiler="true")
    assert (bilan.elements, bilan.lots) == (100, 9)
    assert "plus d'élément nouveau" in bilan.raison


def test_une_page_lente_est_attendue():
    page = FaussePage(retard=4)
    assert jouer(page, defiler="true").elements == 100


def test_le_bouton_est_clique_jusqu_a_ce_qu_il_disparaisse():
    page = FaussePage()
    bilan = jouer(page, cliquer="'button.plus'")
    assert bilan.elements == 100 and "bouton" in bilan.raison


def test_un_bouton_absent_des_le_depart_ne_charge_rien():
    bilan = jouer(FaussePage(bouton=False), cliquer="'button.plus'")
    assert (bilan.elements, bilan.lots) == (10, 0) and "bouton" in bilan.raison


def test_des_lots_qui_n_arrivent_jamais_arretent_apres_deux_essais():
    page = FaussePage(vide=True)
    bilan = jouer(page, defiler="true")
    assert (bilan.elements, bilan.lots) == (10, 0)
    assert page.actions == 2
    assert "plus d'élément nouveau" in bilan.raison


def test_une_liste_sans_fin_est_bornee_en_lots():
    page = FaussePage(total=10**9)
    bilan = jouer(page, defiler="true", lots_max=7)
    assert bilan.lots == 7 and bilan.elements == 80 and "lots_max" in bilan.raison


def test_une_liste_sans_fin_est_bornee_en_temps():
    page = FaussePage(total=10**9, retard=3)
    bilan = jouer(page, defiler="true", secondes_max=20, lots_max=1000)
    assert "secondes_max" in bilan.raison and bilan.lots < 1000
    assert page.temps <= 20 + 10  # une dernière attente au plus


# ── le format ──────────────────────────────────────────────────────────────────────────────────────────────────

ENTETE = "recette: 1\nnom: x\nhotes: [localhost]\ndepart: [{url: 'http://localhost/', type: l}]\n"


def lire(page: str, moteur: str = "navigateur"):
    return lire_texte(f"{ENTETE}moteur: {moteur}\npages:\n  l:\n    url: '^/'\n{page}")


def test_defiler_et_cliquer_ensemble_sont_refuses():
    with pytest.raises(RecetteInvalide) as erreur:
        lire("    requis: .q\n    chargement: {defiler: true, cliquer: 'button'}\n")
    assert "un seul" in str(erreur.value)


def test_ni_defiler_ni_cliquer_est_refuse():
    with pytest.raises(RecetteInvalide):
        lire("    requis: .q\n    chargement: {lots_max: 5}\n")


def test_sans_element_ni_requis_le_chargement_ne_sait_pas_compter():
    with pytest.raises(RecetteInvalide) as erreur:
        lire("    chargement: {defiler: true}\n")
    assert "element" in str(erreur.value)


def test_l_element_compte_peut_etre_donne_sans_requis():
    recette = lire("    chargement: {defiler: true, element: '.q'}\n")
    assert recette.pages["l"].chargement.element == ".q"


@pytest.mark.parametrize("moteur", ["http", "auto"])
def test_le_chargement_demande_le_moteur_navigateur(moteur):
    with pytest.raises(RecetteInvalide) as erreur:
        lire("    requis: .q\n    chargement: {defiler: true}\n", moteur)
    assert "navigateur" in str(erreur.value)


@pytest.mark.parametrize("borne", ["lots_max: 0", "lots_max: 5000", "secondes_max: 1", "secondes_max: 9999"])
def test_les_bornes_hors_plage_sont_refusees(borne):
    with pytest.raises(RecetteInvalide):
        lire(f"    requis: .q\n    chargement: {{defiler: true, {borne}}}\n")


def test_un_chargement_sur_une_reponse_json_est_refuse():
    with pytest.raises(RecetteInvalide):
        lire("    reponse: json\n    chargement: {defiler: true, element: '.q'}\n")


def test_la_borne_de_profondeur_est_optionnelle_et_non_negative():
    from wisp.recettes import Bornes

    assert Bornes().profondeur is None
    assert Bornes(profondeur=0).profondeur == 0
    with pytest.raises(ValueError):
        Bornes(profondeur=-1)
