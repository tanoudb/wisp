"""Vitesse de la commande `wisp "<demande>" <adresse>` : rythmes nommés, rythme adaptatif, pages lues une seule fois.

Aucun réseau : horloge et sommeil simulés (comme `test_debit.py`)."""

from __future__ import annotations

import random

import pytest
from test_debit import Horloge

from wisp.parcours import Reponse
from wisp.plan import lectures_gardees_en_memoire
from wisp.recettes import NOMS_DE_RYTHME, RecetteInvalide, lire_texte
from wisp.rythme import (
    FACTEUR_MAX,
    FACTEUR_MIN,
    NORMAL,
    PRUDENT,
    RAPIDE,
    RYTHME_PAR_DEFAUT,
    RYTHMES_NOMMES,
    Cadence,
    DebitHote,
    Rythme,
    rythme_de,
)

BASE = """
recette: 1
nom: essai
autorisation: accord écrit de Exemple SA le 01/01/2026
hotes: [exemple.fr]
depart: [{{url: 'https://exemple.fr/a', type: p}}]
{rythme}
pages: {{p: {{url: '^/a$'}}}}
"""


def recette(rythme=""):
    return lire_texte(BASE.format(rythme=rythme))


# --- Rythmes nommés --------------------------------------------------------------------------------


def test_les_trois_rythmes_nommes_existent_et_rapide_est_le_defaut():
    assert set(RYTHMES_NOMMES) == {"prudent", "normal", "rapide"}
    assert RYTHME_PAR_DEFAUT == "rapide"
    assert set(NOMS_DE_RYTHME) == {"libre", *RYTHMES_NOMMES}  # la liste de recettes.py suit celle de rythme.py


def test_la_commande_sert_le_rythme_rapide_sans_option_et_l_ecrit_dans_la_recette():
    from pathlib import Path

    from wisp.boucle import Cible, Options, rythme_servi
    from wisp.cli import construire_parser_demande

    cible = Cible("exemple.fr", "autorisation écrite", "ligne de commande")
    parser = construire_parser_demande()
    assert parser.parse_args(["prix", "https://exemple.fr/"]).rythme == "rapide"
    assert parser.parse_args(["prix", "https://exemple.fr/", "--rythme", "normal"]).rythme == "normal"
    assert rythme_servi(cible, Options(sortie=Path("."))) == "rapide"  # c'est ce nom que la recette fabriquée porte
    assert rythme_servi(cible, Options(sortie=Path("."), rythme="normal")) == "normal"


@pytest.mark.parametrize("nom", ["prudent", "normal", "rapide"])
def test_une_recette_peut_nommer_son_rythme(nom):
    assert rythme_de(recette(f"rythme: {nom}")) == RYTHMES_NOMMES[nom]


def test_un_nom_de_rythme_inconnu_est_refuse():
    with pytest.raises(RecetteInvalide, match="libre, prudent, normal, rapide"):
        recette("rythme: turbo")


def test_les_rythmes_vont_du_plus_lent_au_plus_rapide():
    assert PRUDENT.delai_s[1] > NORMAL.delai_s[1] > RAPIDE.delai_s[1]
    assert (
        NORMAL.adaptatif and RAPIDE.adaptatif and not PRUDENT.adaptatif
    )  # `prudent` reste celui d'avant, à l'identique
    assert NORMAL.delai_s == (0.2, 0.5, 1.5)


# --- Rythme adaptatif ------------------------------------------------------------------------------


def departs(rythme, reponses, crawl_delay=None, hote="exemple.fr", duree=0.05):
    """Les instants de départ de chaque requête, quand le site répond `reponses` (statuts) en `duree` secondes."""
    h = Horloge()
    c = Cadence(rythme, random.Random(5), h, h.dormir, murale=h.murale)
    instants = []
    for statut in reponses:
        c.attendre(crawl_delay, hote=hote)
        instants.append(h.t)
        h.t += duree
        c.debit.noter(hote, statut, {}, duree)
    return instants, c


def ecarts(instants):
    return [b - a for a, b in zip(instants, instants[1:], strict=False)]


def test_un_site_qui_repond_bien_fait_descendre_le_delai_jusqu_au_plancher():
    instants, c = departs(NORMAL, [200] * 40)
    e = ecarts(instants)
    assert c.debit.facteur("exemple.fr") == FACTEUR_MIN
    fixe, _ = departs(Rythme(NORMAL.delai_s, plafond_par_seconde=NORMAL.plafond_par_seconde), [200] * 40)
    assert instants[-1] < fixe[-1]  # le même délai tiré, sans l'adaptation : plus lent
    assert min(e) >= 1 / NORMAL.plafond_par_seconde - 1e-9  # jamais plus de départs par seconde que le plafond


def test_un_429_ou_un_503_ralentit_puis_le_calme_revenu_ca_reaccelere():
    instants, c = departs(NORMAL, [200] * 10 + [429, 503] + [200] * 20)
    e = ecarts(instants)
    assert max(e[10:14]) > 2 * max(e[:9])  # après les refus, plus lent qu'avant
    assert c.debit.facteur("exemple.fr") < FACTEUR_MAX
    assert sum(e[-3:]) < sum(e[11:14])  # puis ça redescend


def test_un_temps_de_reponse_qui_monte_ralentit_sans_refus():
    h = Horloge()
    d = DebitHote(horloge=h, horloge_murale=h.murale, alea=random.Random(1))
    for _ in range(8):
        d.noter("a", 200, {}, 0.2)
    bas = d.facteur("a")
    d.noter("a", 200, {}, 1.5)  # sept fois plus lent que la moyenne, et plus d'une demi-seconde
    assert d.facteur("a") > bas
    assert d.bilan()["a"]["facteur_delai"] == pytest.approx(d.facteur("a"), abs=0.01)


def test_le_facteur_est_borne():
    h = Horloge()
    d = DebitHote(horloge=h, horloge_murale=h.murale, alea=random.Random(1))
    for _ in range(20):
        d.noter("a", 429, {}, 0.1)
    assert d.facteur("a") == FACTEUR_MAX
    for _ in range(60):
        d.noter("a", 200, {}, 0.1)
    assert d.facteur("a") == FACTEUR_MIN


def test_le_crawl_delay_passe_toujours_avant_meme_en_rapide():
    for rythme in (NORMAL, RAPIDE):
        instants, _ = departs(rythme, [200] * 15, crawl_delay=2.0)
        assert min(ecarts(instants)) >= 2.0 - 1e-9


def test_un_rythme_non_adaptatif_ne_change_pas_avec_les_reponses():
    avec, sans = Horloge(), Horloge()
    c1 = Cadence(PRUDENT, random.Random(7), avec, avec.dormir, murale=avec.murale)
    c2 = Cadence(PRUDENT, random.Random(7), sans, sans.dormir)
    for _ in range(30):
        c1.attendre(hote="exemple.fr")
        c1.debit.noter("exemple.fr", 200, {}, 0.4)
        c2.attendre()
    assert avec.pauses == sans.pauses


def test_un_hote_est_suivi_a_part():
    _, c = departs(NORMAL, [200, 429, 429])
    assert c.debit.facteur("exemple.fr") > 1
    assert c.debit.facteur("autre.fr") == 1.0
    assert Rythme().adaptatif is False  # le rythme libre n'a rien d'adaptatif


# --- Pages lues une seule fois pendant l'essai -----------------------------------------------------


def test_une_page_lue_avec_succes_n_est_pas_redemandee():
    appels = []

    def lire(adresse):
        appels.append(adresse)
        return Reponse(200, adresse, "<p>ok</p>", 10.0)

    memoire = lectures_gardees_en_memoire(lire)
    assert memoire("https://exemple.fr/a").html == "<p>ok</p>"
    assert memoire("https://exemple.fr/a").html == "<p>ok</p>"
    memoire("https://exemple.fr/b")
    assert appels == ["https://exemple.fr/a", "https://exemple.fr/b"]


def test_une_reponse_d_erreur_n_est_jamais_gardee():
    appels = []

    def lire(adresse):
        appels.append(adresse)
        return Reponse(503 if len(appels) == 1 else 200, adresse, "", 10.0)

    memoire = lectures_gardees_en_memoire(lire)
    assert memoire("https://exemple.fr/a").statut == 503
    assert memoire("https://exemple.fr/a").statut == 200
    assert len(appels) == 2
