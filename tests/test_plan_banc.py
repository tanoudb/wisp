"""Étape 2 : le banc de méthodes. Pour chaque site factice, le plan est dressé depuis le profil seul, puis essayé sur
un échantillon ; la méthode retenue doit être la méthode attendue, sans que personne ne l'ait déclarée. Le taux est
affiché."""

from __future__ import annotations

import socket

import pytest
from banc_methodes import CHAMPS, FABRIQUES, Reseau, Serveur

from wisp.plan import Essai, Methode, dresser_plan, essayer
from wisp.profil import profiler
from wisp.robots_lecteur import LecteurRobots

NOMS_CHAMPS = tuple(c.nom for c in CHAMPS)


def jouer_cas(fabrique, defis: bool = True) -> tuple[str, str, Essai, list[str], list[tuple[str, str]]]:
    with Serveur(fabrique) as serveur:
        cas = serveur.cas
        reseau = Reseau(serveur)
        try:
            profil = profiler(
                f"{serveur.racine}{cas.depart}",
                reseau.http,
                reseau.rendu if cas.avec_navigateur else None,
                observateur=reseau.observateur() if cas.avec_navigateur else None,
                lecteur_robots=LecteurRobots(["127.0.0.1"], verifier_tls=False, sans_cache=True),
                champs=NOMS_CHAMPS,
                resoudre_defis=defis,
            )
            plan = dresser_plan(profil, NOMS_CHAMPS)
            essai = essayer(plan, CHAMPS, reseau.acces())
            return cas.nom, cas.attendue, essai, [f"{e.methode}" for e in plan], list(serveur.requetes)
        finally:
            reseau.fermer()


def obtenue(essai: Essai, plan: list[str]) -> str | None:
    """La méthode retenue ; « ARRET » quand le plan est vide (le profil a dit d'arrêter : page de défi ou de refus)."""
    return "ARRET" if not plan else essai.retenue


@pytest.fixture(scope="module")
def resultats():
    """Tout le banc, une fois, avec une garde : aucune connexion hors de la boucle locale."""
    connecter = socket.socket.connect

    def seulement_local(self, adresse, *reste):
        assert str(adresse[0]) in ("127.0.0.1", "::1"), f"connexion hors de la machine : {adresse}"
        return connecter(self, adresse, *reste)

    socket.socket.connect = seulement_local
    try:
        return {cas[0]: cas for cas in (jouer_cas(f) for f in FABRIQUES)}
    finally:
        socket.socket.connect = connecter


def test_chaque_cas_du_banc_retient_la_methode_attendue(resultats):
    ecarts = [
        f"{nom} : attendue {attendue}, retenue {obtenue(essai, plan)}, plan {plan}\n  " + "\n  ".join(essai.journal())
        for nom, attendue, essai, plan, _ in resultats.values()
        if obtenue(essai, plan) != attendue
    ]
    assert not ecarts, "\n".join(ecarts)


def test_taux_de_methode_attendue_retenue(resultats, capsys):
    """Critère de l'étape 2 : au moins 90 % des cas du banc (M1 à M8 ; M9 et les pièges comptés à part)."""
    base = [r for r in resultats.values() if r[1] != "M9" and not r[0].startswith("piege_")]
    tous = list(resultats.values())

    def taux(lot):
        bons = sum(1 for _, attendue, essai, plan, _ in lot if obtenue(essai, plan) == attendue)
        return bons, len(lot), bons / len(lot)

    b1, n1, t1 = taux(base)
    b2, n2, t2 = taux(tous)
    with capsys.disabled():
        print(f"\nBANC DES MÉTHODES : M1 à M8 {b1}/{n1} = {t1:.1%} ; avec M9 et les pièges {b2}/{n2} = {t2:.1%}")
        for nom, attendue, essai, plan, _ in resultats.values():
            print(
                f"  {nom:38s} attendue {attendue}  retenue {obtenue(essai, plan)}  "
                f"plan {'>'.join(plan)}  {essai.pages} pages"
            )
    assert t1 >= 0.90 and t2 >= 0.90


def test_chaque_methode_de_m1_a_m9_est_couverte_par_le_banc(resultats):
    """Une page de défi est lue par M7 puis M8 (D-137) : toutes les méthodes sont de nouveau des résultats du banc."""
    assert {attendue for _, attendue, *_ in resultats.values()} >= {m.value for m in Methode}


def test_un_defi_s_arrete_avec_defis_non():
    fabrique = next(f for f in FABRIQUES if f("http://x:1").attendue == "M8")
    nom, attendue, essai, plan, _ = jouer_cas(fabrique, defis=False)
    assert plan == [] and obtenue(essai, plan) == "ARRET"


def test_la_completude_vient_du_module_de_qualite(resultats):
    """Chaque méthode essayée porte une complétude par champ ; celle de la retenue passe le seuil."""
    for nom, attendue, essai, _, _ in resultats.values():
        if attendue == "ARRET":
            continue
        retenue = next(r for r in essai.resultats if r.statut == "retenue")
        assert retenue.completude is not None and retenue.completude >= 0.9, nom
        assert set(retenue.par_champ) == set(NOMS_CHAMPS), nom


def test_aucune_methode_plus_chere_n_est_essayee_apres_la_premiere_qui_passe(resultats):
    for nom, _, essai, _, _ in resultats.values():
        apres = False
        for r in essai.resultats:
            if apres:
                assert r.statut == "non essayée", (nom, r.methode)
            apres = apres or r.statut == "retenue"


def test_le_cout_de_l_essai_est_journalise_et_borne(resultats):
    for nom, attendue, essai, _, _ in resultats.values():
        if attendue == "ARRET":
            assert essai.pages == 0, nom
            continue
        assert 1 <= essai.pages <= 40, nom
        assert any("pages" in ligne or "page," in ligne or "page" in ligne for ligne in essai.journal()), nom
        assert essai.journal()[-1].startswith("Essai : "), nom
