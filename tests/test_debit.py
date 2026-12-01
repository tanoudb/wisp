"""Débit adaptatif : `Retry-After`, backoff par hôte, retour progressif au rythme normal, plancher du rythme furtif.

Horloge, horloge murale et sommeil sont simulés : un test qui « attend » 30 secondes dure quelques millisecondes.
"""

from __future__ import annotations

import random
from email.utils import formatdate

import pytest

from wisp.rythme import PRUDENT, Cadence, DebitHote, Rythme, lire_retry_after

MURALE0 = 1_800_000_000.0  # un instant mural entier, pour que la date HTTP (à la seconde) tombe juste


class Horloge:
    """Une seule horloge simulée : le temps monotone et le temps mural avancent ensemble, `dormir` les fait avancer."""

    def __init__(self):
        self.t = 1000.0
        self.pauses: list[float] = []

    def __call__(self):
        return self.t

    def murale(self):
        return MURALE0 + (self.t - 1000.0)

    def dormir(self, secondes):
        self.pauses.append(secondes)
        self.t += secondes


def debit(h, **options):
    return DebitHote(horloge=h, horloge_murale=h.murale, alea=random.Random(3), **options)


# --- Lecture de Retry-After ---------------------------------------------------------------------


@pytest.mark.parametrize(
    ("valeur", "attendu"),
    [("30", 30.0), (" 120 ", 120.0), ("1.5", 1.5), ("0", 0.0), ("-5", 0.0)],
)
def test_retry_after_en_secondes_jamais_negatif(valeur, attendu):
    assert lire_retry_after(valeur, MURALE0) == attendu


def test_retry_after_en_date_http_est_le_temps_qui_reste():
    assert lire_retry_after(formatdate(MURALE0 + 45, usegmt=True), MURALE0) == pytest.approx(45)


def test_retry_after_en_date_deja_passee_vaut_zero():
    assert lire_retry_after(formatdate(MURALE0 - 600, usegmt=True), MURALE0) == 0.0


def test_retry_after_en_date_sans_fuseau_est_lu_en_utc():
    sans_fuseau = formatdate(MURALE0 + 20, usegmt=True).replace(" GMT", "")
    assert lire_retry_after(sans_fuseau, MURALE0) == pytest.approx(20)


@pytest.mark.parametrize("valeur", [None, "", "   ", "bientôt", "nan", "inf", "Wed, 99 Foo 2026 25:61:61 GMT"])
def test_retry_after_illisible_est_ignore(valeur):
    assert lire_retry_after(valeur, MURALE0) is None


# --- État par hôte ------------------------------------------------------------------------------


def test_sans_signal_de_blocage_aucune_attente_et_la_latence_est_un_etat():
    h = Horloge()
    d = debit(h)
    for duree in (0.2, 0.2, 0.2):
        assert d.attente("exemple.fr") == 0.0
        d.noter("exemple.fr", 200, {}, duree)
    assert d.attente("exemple.fr") == 0.0
    etat = d.etat("exemple.fr")
    assert etat.blocages == 0 and etat.latence_s == pytest.approx(0.2)


def test_la_latence_est_glissante():
    h = Horloge()
    d = debit(h)
    d.noter("a", 200, {}, 1.0)
    d.noter("a", 200, {}, 3.0)
    assert 1.0 < d.etat("a").latence_s < 3.0


def test_les_hotes_ont_chacun_leur_etat():
    h = Horloge()
    d = debit(h)
    d.noter("a", 429, {"retry-after": "30"}, 0.1)
    assert d.attente("a") >= 30 and d.attente("b") == 0.0
    assert d.etat("a").blocages == 1 and d.etat("b").blocages == 0
    assert d.attente("A") >= 30  # l'hôte se compare sans casse


def test_un_429_avec_retry_after_en_secondes_interdit_toute_requete_avant_l_echeance():
    h = Horloge()
    d = debit(h)
    penalite = d.noter("a", 429, {"retry-after": "30"}, 0.1)
    assert penalite.attente_s >= 30 and penalite.retry_after_s == 30.0
    h.t += 12
    assert d.attente("a") >= 18 - 1e-9  # il reste au moins 18 s : jamais de requête avant l'échéance
    h.t += 18 + 1e-6
    assert d.attente("a") >= 0.0
    d.attendre("a", h.dormir)
    assert d.attente("a") == 0.0


def test_un_429_avec_retry_after_en_date_interdit_toute_requete_avant_l_echeance():
    h = Horloge()
    d = debit(h)
    penalite = d.noter("a", 429, {"Retry-After": formatdate(h.murale() + 30, usegmt=True)}, 0.1)
    assert penalite.retry_after_s == pytest.approx(30) and penalite.attente_s >= 30
    d.attendre("a", h.dormir)
    assert sum(h.pauses) >= 30


def test_la_gigue_ne_fait_qu_ajouter_au_retry_after():
    for graine in range(30):
        h = Horloge()
        d = DebitHote(horloge=h, horloge_murale=h.murale, alea=random.Random(graine))
        assert d.noter("a", 429, {"retry-after": "30"}, 0.1).attente_s >= 30


def test_backoff_croissant_sur_des_blocages_consecutifs_sans_retry_after():
    h = Horloge()
    d = debit(h, base_s=2.0, plafond_s=1000.0)
    attentes = [d.noter("a", 429, {}, 0.1).attente_s for _ in range(5)]
    for n, a in enumerate(attentes):  # base × 2^n, plus une gigue d'au plus 25 %
        assert 2.0 * 2**n <= a <= 2.0 * 2**n * 1.25 + 1e-9
    assert attentes == sorted(attentes) and d.etat("a").blocages == 5


def test_le_backoff_est_plafonne_mais_pas_le_retry_after():
    h = Horloge()
    d = debit(h, base_s=2.0, plafond_s=20.0)
    attentes = [d.noter("a", 503, {}, 0.1).attente_s for _ in range(10)]
    assert max(attentes) <= 20.0 * 1.25 + 1e-9
    assert d.noter("a", 429, {"retry-after": "100"}, 0.1).attente_s >= 100  # le serveur a parlé : on obéit


def test_un_retry_after_trop_long_est_signale_sans_etre_raccourci():
    h = Horloge()
    d = debit(h, attente_max_s=600.0)
    p = d.noter("a", 429, {"retry-after": "7200"}, 0.1)
    assert p.attente_s >= 7200 and p.trop_longue is True
    assert d.noter("b", 429, {"retry-after": "30"}, 0.1).trop_longue is False


def test_un_verdict_limite_ou_bloque_compte_comme_un_blocage_meme_en_200():
    h = Horloge()
    d = debit(h)
    assert d.noter("a", 200, {}, 0.1, verdict="limite").attente_s > 0
    assert d.noter("b", 200, {}, 0.1, verdict="bloque").attente_s > 0
    assert d.noter("c", 200, {}, 0.1, verdict="defi") is None  # un défi n'est pas une affaire de débit
    assert d.noter("d", 200, {}, 0.1, verdict="ok") is None


def test_retour_progressif_au_rythme_normal_apres_des_succes():
    h = Horloge()
    d = debit(h, base_s=4.0, plafond_s=1000.0)
    for _ in range(3):
        d.noter("a", 429, {}, 0.1)
    h.t += 10_000  # les échéances sont passées : il ne reste que l'espacement de prudence
    ecarts = []
    for _ in range(8):
        ecarts.append(d.etat("a").ecart_s)
        d.noter("a", 200, {}, 0.1)
    assert ecarts[0] > 0 and ecarts == sorted(ecarts, reverse=True)
    assert ecarts[0] > ecarts[3] > 0 or ecarts[3] == 0  # il décroît franchement, par paliers
    h.t += 100
    assert d.etat("a").ecart_s == 0.0 and d.etat("a").blocages == 0
    assert d.attente("a") == 0.0


def test_un_succes_remet_le_compteur_de_blocages_consecutifs_a_zero():
    h = Horloge()
    d = debit(h, base_s=2.0)
    d.noter("a", 429, {}, 0.1)
    d.noter("a", 429, {}, 0.1)
    d.noter("a", 200, {}, 0.1)
    assert d.etat("a").blocages == 0
    assert d.noter("a", 429, {}, 0.1).attente_s <= 2.0 * 1.25 + 1e-9  # le backoff repart de la base


def test_les_erreurs_serveur_ne_touchent_ni_le_compteur_ni_l_espacement():
    h = Horloge()
    d = debit(h)
    for statut in (500, 502, 504):
        assert d.noter("a", statut, {}, 0.1) is None
    assert d.etat("a").blocages == 0 and d.attente("a") == 0.0


def test_le_bilan_decrit_chaque_hote():
    h = Horloge()
    d = debit(h)
    d.noter("a", 429, {"retry-after": "30"}, 0.5)
    bilan = d.bilan()
    assert set(bilan) == {"a"}
    assert bilan["a"]["blocages_consecutifs"] == 1 and bilan["a"]["retry_after_s"] == 30.0
    assert bilan["a"]["blocages_total"] == 1 and bilan["a"]["latence_ms"] == pytest.approx(500)


# --- Branchement sur la cadence : jamais sous le plancher du rythme --------------------------------


def test_la_cadence_attend_l_echeance_du_serveur_avant_la_page_suivante():
    h = Horloge()
    c = Cadence(Rythme(), random.Random(1), h, h.dormir, murale=h.murale)
    c.attendre(hote="a")
    c.debit.noter("a", 429, {"retry-after": "30"}, 0.1)
    h.t += 5
    c.attendre(hote="a")
    assert sum(h.pauses) >= 25 - 1e-9  # il restait 25 s sur les 30


def test_sans_blocage_la_cadence_est_exactement_celle_d_avant():
    avec, sans = Horloge(), Horloge()
    c1 = Cadence(PRUDENT, random.Random(7), avec, avec.dormir, murale=avec.murale)
    c2 = Cadence(PRUDENT, random.Random(7), sans, sans.dormir)
    for _ in range(60):
        c1.attendre(hote="exemple.fr")
        c1.debit.noter("exemple.fr", 200, {}, 0.4)
        c2.attendre()
    assert avec.pauses == sans.pauses


def test_apres_un_blocage_on_ne_descend_jamais_sous_le_plancher_du_rythme_furtif():
    h = Horloge()
    c = Cadence(PRUDENT, random.Random(7), h, h.dormir, murale=h.murale)
    departs = []
    for i in range(80):
        c.attendre(hote="exemple.fr")
        departs.append(h.t)
        c.debit.noter("exemple.fr", 429 if i % 9 == 0 else 200, {}, 0.3)
    ecarts = [b - a for a, b in zip(departs, departs[1:], strict=False)]
    assert min(ecarts) >= PRUDENT.delai_s[0] - 1e-9  # jamais sous le minimum du rythme furtif
    assert max(ecarts) > 3 * PRUDENT.delai_s[1]  # et les blocages ont bien rallongé certains écarts


def test_retour_au_rythme_normal_dans_la_cadence():
    h = Horloge()
    c = Cadence(Rythme(), random.Random(1), h, h.dormir, murale=h.murale)  # libre : plancher nul
    c.attendre(hote="a")
    c.debit.noter("a", 429, {}, 0.1)
    c.debit.noter("a", 429, {}, 0.1)
    attentes = []
    for _ in range(10):
        attentes.append(c.attendre(hote="a"))
        c.debit.noter("a", 200, {}, 0.1)
    assert attentes[0] > 0 and attentes[-1] == 0.0
    assert attentes == sorted(attentes, reverse=True)


def test_l_attente_d_un_hote_est_bornee_meme_pour_un_retry_after_d_un_jour():
    h = Horloge()
    d = debit(h, attente_max_s=600.0)
    d.noter("a", 429, {"retry-after": "86400"}, 0.1)
    assert d.attente("a") <= 600.0


@pytest.mark.parametrize("valeur", ["inf", "nan", "1e308", "86401", "999999999"])
def test_retry_after_au_dela_d_un_jour_ou_non_fini_est_ignore(valeur):
    assert lire_retry_after(valeur, MURALE0) is None


def test_retry_after_d_un_jour_exactement_est_garde():
    assert lire_retry_after("86400", MURALE0) == 86400.0
