"""Les trois points de décision branchés derrière les gardes (faux crans, aucun réseau, aucun navigateur)."""

from __future__ import annotations

import json
import time

import pytest
from outils_memoire import episode  # noqa: F401  (fabrique partagée des tests de la mémoire)
from test_escalade import BLOCAGE_CLOUDFLARE, BONNE, COQUILLE, Cran, auto
from test_usure import RYTHME_VITE, visite_factice

from wisp import identite as ident
from wisp.gardes import cran_permis, multiplicateur_permis, retrait_final
from wisp.gestionnaire import vie_d_une_identite
from wisp.ia.decision import ACTIONS_RYTHME, Decision, decision_deterministe
from wisp.ia.exploration import Exploration
from wisp.memoire import base
from wisp.memoire.ecrivain import Ecrivain
from wisp.memoire.producteur import Producteur

CRANS = ("rapide", "navigateur", "navigateur-identite")
HOTE = "http://hote-001.localhost/a"
INTERDIT = (403, BLOCAGE_CLOUDFLARE)  # un `bloque` signé : il monte toujours (plafond 6)


class DecideurFixe:
    """Un faux décideur : choisit toujours `action` au point `cran` ; garde ce qu'on lui a demandé."""

    nom, version = "faux", "1"

    def __init__(self, action: str, *, politique="bandit-reference", propension=0.8) -> None:
        self.action, self.politique, self.propension = action, politique, propension
        self.appels: list[tuple[str, tuple, bool]] = []

    def decider(self, point, contexte, possibles, faits=None, *, exploration_permise=False):
        self.appels.append((point, tuple(possibles), exploration_permise))
        if point != "cran":
            return None
        autres = [c for c in possibles if c != self.action]
        reste = (1.0 - self.propension) / len(autres) if autres else 0.0
        distribution = {str(c): (self.propension if c == self.action else reste) for c in possibles}
        if not autres:
            distribution[self.action] = 1.0
        return Decision(
            "cran", self.action, tuple(possibles), self.politique, "bandit-reference@1",
            distribution[self.action], distribution, {},
        )  # fmt: skip


def _producteur(tmp_path):
    ecrivain = Ecrivain(tmp_path / "m.sqlite3")
    return ecrivain, Producteur(ecrivain, "essai", "passe-1", "synthetique", "abc", "sha256:00")


def _episodes(tmp_path):
    return sorted(base.lire_episodes(base.ouvrir(tmp_path / "m.sqlite3")), key=lambda e: e.horodatage)


# ── Les gardes pures ────────────────────────────────────────────────────────────────────────────
def test_cran_permis_refuse_un_cran_sous_le_niveau() -> None:
    assert cran_permis("navigateur", CRANS[1:], CRANS, 1)
    assert not cran_permis("rapide", CRANS, CRANS, 1)  # sous le niveau atteint
    assert not cran_permis("navigateur", CRANS[:1], CRANS, 0)  # hors des crans permis


def test_multiplicateur_jamais_sous_un_ni_nan() -> None:
    assert multiplicateur_permis(0.5) == 1.0 and multiplicateur_permis(float("nan")) == 1.0
    assert multiplicateur_permis("x") == 1.0 and multiplicateur_permis(None) == 1.0
    assert multiplicateur_permis(9.0) == 4.0 and multiplicateur_permis(float("inf")) == 4.0
    assert multiplicateur_permis(2.0) == 2.0


def test_multiplicateur_max_egal_a_celui_de_la_memoire() -> None:
    from wisp.gardes import MULTIPLICATEUR_MAX
    from wisp.memoire.regles import MULTIPLICATEUR_MAX as DES_REGLES

    assert MULTIPLICATEUR_MAX == DES_REGLES == max(ACTIONS_RYTHME)


def test_retrait_final_ne_peut_qu_avancer() -> None:
    assert retrait_final(True, False) is True  # la règle dit retirer, le modèle « garder » : retirée
    assert retrait_final(False, True) is True  # le modèle avance le retrait
    assert retrait_final(True, None) is True
    assert retrait_final(False, False) is False and retrait_final(False, None) is False


# ── Le cran de départ ───────────────────────────────────────────────────────────────────────────
def test_un_decideur_qui_propose_un_cran_sous_le_niveau_est_ignore() -> None:
    rapide, nav = Cran("rapide", [INTERDIT]), Cran("navigateur", [(200, BONNE)])
    moteur = auto(rapide, nav)
    decideur = DecideurFixe("rapide")
    moteur.brancher_decideur(decideur, None)
    moteur.ouvrir()
    moteur.lire(HOTE)  # rapide refusé : monte au navigateur
    assert moteur.lire(HOTE).statut == 200
    assert len(rapide.lectures) == 1  # la 2ᵉ page n'est pas retournée au cran refusé
    assert decideur.appels[1][1] == ("navigateur",)  # les gardes n'ont donné que les crans ≥ niveau


def test_la_decision_est_journalisee_avec_la_version(tmp_path) -> None:
    ecrivain, producteur = _producteur(tmp_path)
    rapide, nav = Cran("rapide", [(200, BONNE)]), Cran("navigateur", [(200, BONNE)])
    moteur = auto(rapide, nav)
    moteur.brancher_memoire(producteur)
    moteur.brancher_decideur(DecideurFixe("navigateur", propension=0.8), None)
    moteur.ouvrir()
    moteur.lire(HOTE)
    assert ecrivain.fermer().perdus == 0
    (e,) = _episodes(tmp_path)
    assert (e.politique, e.version_politique, e.action) == ("bandit-reference", "bandit-reference@1", "navigateur")
    assert e.propension == 0.8 and e.distribution == {"rapide": pytest.approx(0.2), "navigateur": 0.8}
    assert not rapide.lectures and nav.lectures  # le cran voulu a lu


def test_sans_decideur_le_comportement_est_celui_de_la_partie_1(tmp_path) -> None:
    def jouer(avec_branchement: bool):
        sous = tmp_path / str(avec_branchement)
        sous.mkdir()
        ecrivain, producteur = _producteur(sous)
        moteur = auto(Cran("rapide", [INTERDIT]), Cran("navigateur", [(200, BONNE)]))
        moteur.brancher_memoire(producteur)
        if avec_branchement:
            moteur.brancher_decideur(None, None, None)
        moteur.ouvrir()
        moteur.lire(HOTE)
        ecrivain.fermer()
        return [
            (e.action, e.issue, e.politique, e.version_politique, e.propension, e.distribution) for e in _episodes(sous)
        ]

    assert jouer(True) == jouer(False)


class CranFerme(Cran):
    """Un cran qui ne s'ouvre pas ; `sonde` : il le dit avant (sans effet), sinon on ne le découvre qu'à l'ouverture."""

    def __init__(self, nom, *, sonde: bool) -> None:
        super().__init__(nom, [(200, BONNE)])
        self.sonde = sonde

    def indisponible(self):
        return "absent" if self.sonde else None

    def ouvrir(self):
        from wisp.parcours import RefusParcours

        raise RefusParcours("moteur navigateur indisponible")


def test_un_cran_connu_indisponible_est_exclu_avant_le_tirage(tmp_path) -> None:
    """La sonde (sans effet) le dit avant : la propension journalisée est celle de la politique réellement appliquée
    (rapide à 1, pas 0,9)."""
    sonde = True
    ecrivain, producteur = _producteur(tmp_path)
    decideur = DecideurFixe("navigateur", propension=0.9)
    moteur = auto(Cran("rapide", [(200, BONNE)]), CranFerme("navigateur", sonde=sonde))
    moteur.brancher_memoire(producteur)
    moteur.brancher_decideur(decideur, None)
    moteur.ouvrir()
    assert moteur.lire(HOTE).statut == 200
    ecrivain.fermer()
    (e,) = _episodes(tmp_path)
    assert (e.action, e.propension, e.distribution["rapide"], e.distribution.get("navigateur", 0.0)) == (
        "rapide", 1.0, 1.0, 0.0,
    )  # fmt: skip
    assert decideur.appels[-1][1] == ("rapide",)  # le dernier tirage ne portait que sur ce qui s'ouvre
    assert len(decideur.appels) == 1


def test_une_panne_decouverte_a_l_ouverture_n_est_jamais_journalisee_comme_choix_du_modele(tmp_path) -> None:
    """Revue 2 (constat 3) et revue 3 (point 3) : l'action journalisée est « tenter tel cran ». Un tirage dont le cran
    ne s'ouvre pas n'est ni refait, ni effacé, ni requalifié : la page est lue par le cran atteint, l'épisode garde
    l'action tirée, sa propension, sa distribution et la version du modèle ; l'échec d'ouverture fait partie de
    l'issue de cette action. Le cran est ensuite exclu des tirages suivants, dont la propension est exacte."""
    ecrivain, producteur = _producteur(tmp_path)
    decideur = DecideurFixe("navigateur", propension=0.9)
    moteur = auto(Cran("rapide", [(200, BONNE)]), CranFerme("navigateur", sonde=False))
    moteur.brancher_memoire(producteur)
    moteur.brancher_decideur(decideur, None)
    moteur.ouvrir()
    assert moteur.lire(HOTE).statut == 200
    assert len(decideur.appels) == 1  # pas de second tirage
    moteur.lire(HOTE)  # 2ᵉ page : le cran est connu indisponible
    assert ecrivain.fermer().perdus == 0
    premier, second = sorted(_episodes(tmp_path), key=lambda x: x.horodatage)
    assert (premier.action, premier.propension, premier.politique) == ("navigateur", 0.9, "bandit-reference")
    assert premier.distribution == {"rapide": pytest.approx(0.1), "navigateur": 0.9}
    assert premier.version_politique == "bandit-reference@1" and premier.issue == "ok"
    assert premier.observation_avant.explicite["cran"] == "rapide"  # lu, en fait, par le cran atteint
    assert (second.action, second.propension, second.distribution["rapide"]) == ("rapide", 1.0, 1.0)
    assert decideur.appels[-1][1] == ("rapide",)


def test_les_faits_suivent_le_cran_qui_a_lu_apres_un_repli(tmp_path) -> None:
    """Le fait « le cran qui suffit » vient du cran qui a lu la page, pas de l'action tirée mais non ouverte."""
    from wisp.memoire.faits import _deduire

    ecrivain, producteur = _producteur(tmp_path)
    moteur = auto(Cran("rapide", [(200, BONNE)]), CranFerme("navigateur", sonde=False))
    moteur.brancher_memoire(producteur)
    moteur.brancher_decideur(DecideurFixe("navigateur", propension=0.9), None)
    moteur.ouvrir()
    moteur.lire(HOTE)
    ecrivain.fermer()
    faits = _deduire(_episodes(tmp_path), time.time())
    assert faits.cran_qui_suffit == "rapide" and faits.crans_perdants == frozenset()


def test_un_cran_exclu_avant_le_tirage_ne_fait_perdre_aucun_episode(tmp_path) -> None:
    """Revue 3, défaut bloquant : le journal reçoit les possibilités effectives de la décision, pas la liste complète
    des crans (le schéma refusait une distribution sans le cran exclu, et l'écrivain éliminait l'épisode)."""
    ecrivain, producteur = _producteur(tmp_path)
    moteur = auto(Cran("rapide", [(200, BONNE)]), CranFerme("navigateur", sonde=True))
    moteur.brancher_memoire(producteur)
    moteur.brancher_decideur(DecideurFixe("rapide", propension=1.0), None)
    moteur.ouvrir()
    for _ in range(3):
        moteur.lire(HOTE)
    assert ecrivain.fermer().perdus == 0
    episodes = _episodes(tmp_path)
    assert len(episodes) == 3
    assert all(e.actions_possibles == ("rapide",) and e.distribution == {"rapide": 1.0} for e in episodes)


class DecideurQuiTire(DecideurFixe):
    """Un décideur qui TIRE l'action dans sa distribution (rapide 0,8 / navigateur 0,2), comme le fait le vrai."""

    def __init__(self, rng) -> None:
        super().__init__("rapide")
        self.rng = rng

    def decider(self, point, contexte, possibles, faits=None, *, exploration_permise=False):
        if point != "cran":
            return None
        poids = {c: (0.8 if c == "rapide" else 0.2 / (len(possibles) - 1)) for c in possibles}
        if len(possibles) == 1:
            poids = {possibles[0]: 1.0}
        action = self.rng.choices(list(poids), weights=list(poids.values()))[0]
        return Decision("cran", action, tuple(possibles), "bandit-reference", "bandit-reference@1",
                        poids[action], poids, {})  # fmt: skip


class CranCouteux(Cran):
    """Un faux navigateur dont la page vaut moins que celle du cran rapide (coquille vide : issue `vide`)."""

    def lire(self, adresse):
        from wisp.parcours import Reponse

        self.lectures.append(adresse)
        return Reponse(200, adresse, COQUILLE, 5.0, None, {})


def _valeurs_estimees(tmp_path, taux_de_panne: float, n: int = 3000):
    """Rejoue `n` premières pages indépendantes (une panne d'ouverture, découverte à l'ouverture seulement, avec la
    probabilité `taux_de_panne`) et rend les estimations IPW de « toujours rapide » et « toujours navigateur »
    avec leur valeur vraie : la récompense d'un cran qui lit, repli compris pour « tenter le navigateur »."""
    import random

    from wisp.ia.banc import recompense_cran
    from wisp.ia.contexte import ContexteV1
    from wisp.ia.hors_politique import ipw, politique_deterministe
    from wisp.ia.jeux import echantillons_cran

    rng = random.Random(7)
    ecrivain = Ecrivain(tmp_path / "m.sqlite3")
    for i in range(n):
        producteur = Producteur(ecrivain, "essai", f"passe-{i}", "synthetique", "abc", "sha256:00")
        nav = CranFerme("navigateur", sonde=False) if rng.random() < taux_de_panne else CranCouteux("navigateur", [])
        moteur = auto(Cran("rapide", [(200, BONNE)]), nav)
        moteur.brancher_memoire(producteur)
        moteur.brancher_decideur(DecideurQuiTire(rng), None)
        moteur.ouvrir()
        moteur.lire(f"http://hote-{i % 40:03d}.localhost/a{i}")
    assert ecrivain.fermer().perdus == 0
    ech = echantillons_cran(_episodes(tmp_path), ContexteV1())
    assert len(ech) == n
    r_rapide, r_nav = recompense_cran("ok", 1, 0), recompense_cran("vide", 1, 0)  # coût en temps négligeable ici
    assert r_nav < r_rapide - 0.5
    vraies = {"rapide": r_rapide, "navigateur": (1 - taux_de_panne) * r_nav + taux_de_panne * r_rapide}
    return {a: (ipw(ech, politique_deterministe(lambda e, a=a: a)), vraies[a]) for a in vraies}


@pytest.mark.parametrize("taux_de_panne", [0.0, 0.3, 1.0], ids=["sans-panne", "panne-30%", "panne-permanente"])
def test_ipw_sans_biais_avec_et_sans_pannes_d_ouverture(tmp_path, taux_de_panne) -> None:
    """Revue 3, point 3 : valeur vraie connue (simulateur à deux crans). L'action est « tenter tel cran » : un échec
    d'ouverture est une issue de l'action tentée. L'IPW de chaque politique constante retrouve sa valeur vraie."""
    pytest.importorskip("numpy")
    estimations = _valeurs_estimees(tmp_path, taux_de_panne)
    for action, (est, vraie) in estimations.items():
        print(
            f"panne {taux_de_panne:.0%} · toujours {action} : IPW {est.valeur:.4f} {est.ic95} contre vrai {vraie:.4f}"
        )
        # Le bruit d'échantillonnage de l'IPW (propension 0,2 pour le navigateur) est ~0,04 : on exige la valeur vraie
        # dans l'IC95 et un écart sous 0,1 ; un biais de requalification (0,3 et plus) est donc vu.
        assert est.ic95[0] <= vraie <= est.ic95[1], (action, est.valeur, vraie)
        assert abs(est.valeur - vraie) < 0.1, (action, est.valeur, vraie)


def test_un_decideur_qui_plante_rend_la_main_aux_regles_fixes(tmp_path) -> None:
    class Plante:
        nom, version = "x", "1"

        def decider(self, *a, **k):
            raise RuntimeError("modèle cassé")

    ecrivain, producteur = _producteur(tmp_path)
    moteur = auto(Cran("rapide", [(200, BONNE)]), Cran("navigateur", [(200, BONNE)]))
    moteur.brancher_memoire(producteur)
    moteur.brancher_decideur(Plante(), None)
    moteur.ouvrir()
    assert moteur.lire(HOTE).statut == 200
    ecrivain.fermer()
    (e,) = _episodes(tmp_path)
    assert (e.politique, e.action) == ("regles-fixes", "rapide")


# ── L'exploration est arrêtée par un refus explicite, et ne sort jamais du niveau atteint ────────────
class CranParAdresse(Cran):
    """Un faux cran qui répond selon l'adresse : `refus` pour la page n° `page_du_refus`, sinon 200."""

    def __init__(self, nom, refus, page_du_refus=3):
        super().__init__(nom, [(200, BONNE)])
        self.refus, self.page_du_refus = refus, page_du_refus

    def lire(self, adresse):
        from wisp.parcours import Reponse

        self.lectures.append(adresse)
        numero = int(adresse.rsplit("/a", 1)[1])
        statut, html = self.refus if numero == self.page_du_refus else (200, BONNE)
        return Reponse(statut, adresse, html, 5.0, None, {})


@pytest.mark.parametrize(
    "refus",
    [(401, "<html>connexion requise</html>"), (403, json.dumps({"bloque_par": "bannissement"}))],
    ids=["401", "403-bannissement"],
)
def test_exploration_s_arrete_sur_refus_explicite_en_pleine_passe(tmp_path, refus) -> None:
    ecrivain, producteur = _producteur(tmp_path)
    crans = [CranParAdresse(nom, refus) for nom in CRANS]
    moteur = auto(*crans)
    exploration = Exploration(0.3, 5, {})
    moteur.brancher_memoire(producteur)
    moteur.brancher_decideur(None, None, exploration)
    moteur.ouvrir()
    hote = "hote-001.localhost"
    for i in (1, 2):
        moteur.lire(f"http://{hote}/a{i}")
    assert exploration.permise(hote)
    moteur.lire(f"http://{hote}/a3")  # le refus explicite : l'hôte est arrêté pour l'exploration, avant tout le reste
    assert not exploration.permise(hote)
    ecrivain.fermer()
    tous = _episodes(tmp_path)
    assert tous[-1].issue == "bloque" and tous[-1].motif in ("statut_4xx", "bannissement", "refus_explicite")
    for i in range(4, 40):  # un appelant qui continuerait malgré tout : plus un seul tirage d'exploration
        moteur.lire(f"http://{hote}/a{i}")
    # Jamais un cran sous le niveau atteint.
    niveau = 0
    for e in tous:
        rang = CRANS.index(e.action)
        assert rang >= niveau
        niveau = max(niveau, rang)


def test_apres_l_arret_de_l_hote_la_collecte_ne_tire_plus(tmp_path) -> None:
    ecrivain, producteur = _producteur(tmp_path)
    crans = [CranParAdresse(nom, (401, "<html>connexion</html>"), page_du_refus=1) for nom in CRANS]
    moteur = auto(*crans)
    exploration = Exploration(0.3, 5, {})
    moteur.brancher_memoire(producteur)
    moteur.brancher_decideur(None, None, exploration)
    moteur.ouvrir()
    moteur.lire("http://hote-001.localhost/a1")  # refus explicite dès la première page
    tires = exploration.explorations()
    for i in range(2, 60):
        moteur.lire(f"http://hote-001.localhost/a{i}")
    ecrivain.fermer()
    assert exploration.explorations() == tires  # aucune exploration de plus après l'arrêt
    assert all(e.politique != "collecte-eps" for e in _episodes(tmp_path)[1:])


def test_une_exploration_hors_hote_d_experience_ne_tire_jamais(tmp_path) -> None:
    ecrivain, producteur = _producteur(tmp_path)
    moteur = auto(Cran("rapide", [(200, BONNE)]), Cran("navigateur", [(200, BONNE)]))
    exploration = Exploration(0.3, 5, {})
    decideur = DecideurFixe("rapide", propension=1.0)
    moteur.brancher_memoire(producteur)
    moteur.brancher_decideur(decideur, None, exploration)
    moteur.ouvrir()
    for i in range(30):
        moteur.lire(f"http://exemple.test/a{i}")
    ecrivain.fermer()
    assert all(e.politique == "bandit-reference" for e in _episodes(tmp_path))
    assert exploration.explorations() == 0
    assert all(permise is False for _, _, permise in decideur.appels)  # le modèle n'a reçu aucune permission


# ── Le rythme et le retrait ─────────────────────────────────────────────────────────────────────
def test_le_multiplicateur_decide_ne_raccourcit_jamais_le_delai() -> None:
    from types import SimpleNamespace

    from wisp.parcours import Parcours

    class Rythme05:
        nom, version = "x", "1"

        def decider(self, point, contexte, possibles, faits=None, *, exploration_permise=False):
            return decision_deterministe(point, 1.0, possibles, {}, politique="bandit-reference", version_politique="1")

    parcours = Parcours.__new__(Parcours)
    parcours._decideur, parcours._exploration, parcours._memoire = Rythme05(), None, None
    parcours.options = SimpleNamespace(cerveau=True, memoire=True)
    parcours.recette = SimpleNamespace(cerveau=None)
    # Un décideur qui propose 0,5 : la garde ramène à 1 ; la valeur rendue n'est jamais sous 1.
    assert multiplicateur_permis(0.5) >= 1.0
    assert parcours._decider_le_rythme("http://hote-001.localhost/a", 1.5) == 1.0


def test_decideur_retrait_oui_retire_avant_le_seuil(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("WISP_IDENTITES", str(tmp_path / "identites"))
    ident.ouvrir("ident-a").liberer()
    journal: list[int] = []
    fin = vie_d_une_identite(
        "ident-a", 1, visite_factice("ident-a", journal), RYTHME_VITE, seuil_usure=100.0, dormir=time.sleep,
        attente_file_s=0.01, decideur_retrait=lambda donnees: len(journal) >= 1,
    )  # fmt: skip
    assert fin == "retiree" and journal == [5]  # la règle (seuil 100) ne dit rien : le modèle a avancé le retrait
    donnees = json.loads((tmp_path / "identites" / "ident-a" / "identite.json").read_text(encoding="utf-8"))
    assert donnees["etat"] == "retiree" and "retrait anticipé" in donnees["raison"]


def test_decideur_retrait_non_ne_retarde_pas_la_regle(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("WISP_IDENTITES", str(tmp_path / "identites"))
    ident.ouvrir("ident-a").liberer()
    journal: list[int] = []
    fin = vie_d_une_identite(
        "ident-a", 1, visite_factice("ident-a", journal), RYTHME_VITE, seuil_usure=1.0, dormir=time.sleep,
        attente_file_s=0.01, decideur_retrait=lambda donnees: False,
    )  # fmt: skip
    assert fin == "retiree" and journal == [5, 5]  # comme sans modèle (test_usure)


def test_le_rythme_recoit_le_meme_contexte_que_le_cran_et_l_entrainement() -> None:
    """Constat 7 : les faits de mémoire sont fondus dans le contexte (comme au point `cran`), pas seulement à côté."""
    from types import SimpleNamespace

    from wisp.memoire.faits import Faits
    from wisp.parcours import Parcours

    vus: list[dict] = []

    class Espion:
        nom, version = "x", "1"

        def decider(self, point, contexte, possibles, faits=None, *, exploration_permise=False):
            vus.append(dict(contexte))
            return None

    parcours = Parcours.__new__(Parcours)
    parcours._decideur, parcours._exploration, parcours._memoire = Espion(), None, None
    parcours.options = SimpleNamespace(cerveau=True, memoire=True)
    parcours.recette = SimpleNamespace(cerveau=True)
    parcours._faits_de = lambda adresse: Faits("navigateur", frozenset({"rapide"}), 2, 0, 1.5)
    assert parcours._decider_le_rythme("http://hote-001.localhost/a", 1.0) == 1.0
    assert vus[0]["cran_qui_suffit"] == "navigateur" and vus[0]["limites_recentes"] == 2
