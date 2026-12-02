"""Faits dérivés et règles de mémoire : cran de départ et ralentissement, actifs seulement sur demande."""

from __future__ import annotations

import random

from outils_memoire import episode
from test_escalade import BONNE, COQUILLE, TEXTE, Cran, auto, recette

from wisp.memoire import base
from wisp.memoire.faits import Faits, faits
from wisp.memoire.regles import VERSIONS_POLITIQUE, cran_de_depart, multiplicateur_rythme
from wisp.memoire.schema import valider
from wisp.parcours import Options, Parcours
from wisp.rythme import Cadence, Rythme

JOUR = 86400.0
MAINTENANT = 1_800_000_000.0


def lot(con, **commun):
    """Une page `p` de exemple.test : `rapide` rend une coquille (vide), `navigateur` réussit."""
    adresse = "0" * 16
    base.inserer(
        con,
        [
            episode(type_page="p", action="rapide", issue="vide", adresse_hachee=adresse, tentative=1, **commun),
            episode(type_page="p", action="navigateur", issue="ok", adresse_hachee=adresse, tentative=2, **commun),
        ],
    )


def test_faits_deduits_des_episodes(tmp_path):
    con = base.ouvrir(tmp_path / "m.sqlite3")
    lot(con, horodatage=MAINTENANT - JOUR)
    f = faits(con, None, "exemple.test", "p", "sha256:00", MAINTENANT)
    assert f.cran_qui_suffit == "navigateur" and f.crans_perdants == frozenset({"rapide"})
    assert round(f.age_j, 3) == 1.0 and f.limites_recentes == 0


def test_fait_expire_ignore(tmp_path):
    con = base.ouvrir(tmp_path / "m.sqlite3")
    lot(con, horodatage=MAINTENANT - 31 * JOUR)
    assert faits(con, None, "exemple.test", "p", "sha256:00", MAINTENANT) is None
    assert faits(con, None, "exemple.test", "p", "sha256:00", MAINTENANT, expiration_j=60) is not None


def test_recette_changee_ignore_les_faits(tmp_path):
    con = base.ouvrir(tmp_path / "m.sqlite3")
    lot(con, horodatage=MAINTENANT)
    assert faits(con, None, "exemple.test", "p", "sha256:autre", MAINTENANT) is None
    assert faits(con, None, "exemple.test", "autre-type", "sha256:00", MAINTENANT) is None


def test_privee_prime_sur_partagee(tmp_path):
    partagee = base.ouvrir(tmp_path / "partagee.sqlite3")
    lot(partagee, horodatage=MAINTENANT)
    privee = base.ouvrir(tmp_path / "privee.sqlite3")
    base.inserer(privee, [episode(type_page="p", action="rapide", issue="ok", horodatage=MAINTENANT)])
    assert faits(partagee, privee, "exemple.test", "p", "sha256:00", MAINTENANT).cran_qui_suffit == "rapide"
    vide = base.ouvrir(tmp_path / "vide.sqlite3")
    assert faits(partagee, vide, "exemple.test", "p", "sha256:00", MAINTENANT).cran_qui_suffit == "navigateur"


def test_cran_avec_identite_sans_identite_retombe_sur_navigateur():
    f = Faits("navigateur-identite", frozenset({"rapide"}), 0, 0, 0.0)
    assert cran_de_depart(f, ["rapide", "navigateur", "navigateur-identite"]) == "navigateur-identite"
    assert cran_de_depart(f, ["rapide", "navigateur"]) == "navigateur"
    assert cran_de_depart(None, ["rapide"]) is None
    assert cran_de_depart(Faits(None, frozenset(), 0, 0, 0.0), ["rapide"]) is None


def test_multiplicateur_jamais_sous_1():
    assert multiplicateur_rythme(None) == 1.0
    assert multiplicateur_rythme(Faits("rapide", frozenset(), -5, -5, 0.0)) == 1.0
    assert multiplicateur_rythme(Faits("rapide", frozenset(), 2, 0, 0.0)) == 2.0
    assert multiplicateur_rythme(Faits("rapide", frozenset(), 50, 50, 0.0)) == 4.0
    dormis: list[float] = []
    cadence = Cadence(Rythme(), random.Random(1), lambda: 0.0, dormis.append)
    cadence.attendre()  # première page : aucune attente
    cadence.attendre(crawl_delay=2.0)
    cadence.multiplicateur = 3.0
    cadence.attendre(crawl_delay=2.0)
    cadence.multiplicateur = 0.5  # une valeur sous 1 n'est jamais appliquée : le délai n'est pas raccourci
    cadence.attendre(crawl_delay=2.0)
    assert dormis == [2.0, 6.0, 2.0]


def recolter(tmp_path, dossier, *, cerveau=None, porte="", journal=None):
    rapide = Cran("rapide", [(200, COQUILLE)])
    nav = Cran("navigateur", [(200, BONNE)])
    bilan = Parcours(
        recette(porte), TEXTE, "essai.yaml", auto(rapide, nav), tmp_path / dossier,
        Options(ignorer_robots=True, cerveau=cerveau), ecran=lambda _m: None, dormir=lambda _s: None,
        alea=random.Random(1),
    ).lancer()  # fmt: skip
    if journal is not None:
        journal.extend([("rapide", a) for a in rapide.lectures] + [("navigateur", a) for a in nav.lectures])
    return bilan


def test_cran_qui_a_suffi_choisi_au_depart(tmp_path):
    premier = recolter(tmp_path, "a")
    assert premier.resume["escalade"]["montees"][0]["de"] == "rapide"  # sans mémoire : une montée
    journal: list = []
    second = recolter(tmp_path, "b", cerveau=True, journal=journal)
    esc = second.resume["escalade"]
    assert esc["montees"] == [] and esc["departs_conseilles"][0]["vers"] == "navigateur"
    assert journal == [("navigateur", "http://exemple.test/a")]  # aucune requête au cran perdant
    assert second.resume["memoire"]["cerveau"] is True and second.resume["pages"]["faites"] == 1


def test_depart_conseille_journalise_la_politique_de_memoire(tmp_path, _memoire_isolee):
    recolter(tmp_path, "a")  # sans règles : deux tentatives aux règles fixes, qui nourrissent les faits
    recolter(tmp_path, "b", cerveau=True)
    con = base.ouvrir(_memoire_isolee / "sites.sqlite3", lecture_seule=True)
    episodes = sorted(base.lire_episodes(con), key=lambda e: e.horodatage)
    fixes, conseille = episodes[:2], episodes[2]
    assert [e.politique for e in fixes] == ["regles-fixes", "regles-fixes"]
    assert (
        conseille.politique == "regles-memoire" and conseille.version_politique == VERSIONS_POLITIQUE["regles-memoire"]
    )
    # Le cran de départ a été choisi parmi les crans disponibles à ce moment, sans descente possible.
    assert conseille.action == "navigateur" and conseille.actions_possibles == ("rapide", "navigateur")
    assert conseille.propension == 1.0 and conseille.distribution == {"rapide": 0.0, "navigateur": 1.0}
    assert all(valider(e) == [] for e in episodes)


def test_regles_actives_sans_conseil_restent_aux_regles_fixes(tmp_path, _memoire_isolee):
    recolter(tmp_path, "a", cerveau=True)  # mémoire vide : aucun fait, la main revient aux règles fixes
    con = base.ouvrir(_memoire_isolee / "sites.sqlite3", lecture_seule=True)
    assert {e.politique for e in base.lire_episodes(con)} == {"regles-fixes"}


def test_regles_inactives_sans_cerveau(tmp_path):
    sans_memoire: list = []
    recolter(tmp_path, "a", journal=sans_memoire)  # la mémoire est vide : la conduite d'aujourd'hui
    avec_memoire: list = []
    bilan = recolter(tmp_path, "b", journal=avec_memoire)  # la mémoire a des faits, mais pas de --cerveau
    assert (
        avec_memoire == sans_memoire == [("rapide", "http://exemple.test/a"), ("navigateur", "http://exemple.test/a")]
    )
    assert bilan.resume["memoire"]["cerveau"] is False and bilan.resume["escalade"]["departs_conseilles"] == []


def test_sans_cerveau_l_emporte_sur_la_recette(tmp_path):
    recolter(tmp_path, "a")
    coupe: list = []
    recolter(tmp_path, "b", cerveau=False, porte="cerveau: true", journal=coupe)
    assert coupe[0] == ("rapide", "http://exemple.test/a")
    par_la_recette: list = []
    recolter(tmp_path, "c", porte="cerveau: true", journal=par_la_recette)
    assert par_la_recette == [("navigateur", "http://exemple.test/a")]


def test_cerveau_sans_memoire_ne_lit_rien(tmp_path):
    recolter(tmp_path, "a")
    bilan = Parcours(
        recette(), TEXTE, "essai.yaml", auto(Cran("rapide", [(200, COQUILLE)]), Cran("navigateur", [(200, BONNE)])),
        tmp_path / "b", Options(ignorer_robots=True, cerveau=True, memoire=False), ecran=lambda _m: None,
        dormir=lambda _s: None,
    ).lancer()  # fmt: skip
    assert bilan.resume["memoire"]["cerveau"] is False  # --sans-memoire coupe aussi la lecture
    assert bilan.resume["escalade"]["departs_conseilles"] == []
