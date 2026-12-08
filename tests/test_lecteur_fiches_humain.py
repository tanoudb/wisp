"""La lecture des fiches derrière un défi suit un plan de lecture humaine (`lecture.PlanDeLecture`) au lieu d'une pause
plate : durées variées mais bornées, lecture légère ou complète, une fiche revue de temps en temps. Hors ligne (hôte
local, rejeu) rien n'attend et le plan n'est jamais consulté. Aucun navigateur : lectures factices."""

from __future__ import annotations

import random

from wisp.lecture import LectureHumaine, PlanDeLecture
from wisp.pages_lues import (
    INTERACTION_COMPLETE_S,
    INTERACTION_LEGERE_S,
    LECTURE_DES_FICHES,
    PAUSE_ENTRE_FICHES_S,
    LecteurDeFiches,
    PagesLues,
    plan_des_fiches,
)
from wisp.parcours import Reponse


class Chrome:
    """Une lecture factice : note chaque adresse demandée et si la lecture était légère."""

    def __init__(self, statuts: dict[str, int] | None = None) -> None:
        self.vues: list[tuple[str, bool | None]] = []
        self.statuts = statuts or {}

    def simple(self, adresse: str) -> Reponse:
        self.vues.append((adresse, None))
        return Reponse(self.statuts.get(adresse, 200), adresse, "<html>x</html>", 1.0)

    def selon(self, adresse: str, legere: bool) -> Reponse:
        self.vues.append((adresse, legere))
        return Reponse(self.statuts.get(adresse, 200), adresse, "<html>x</html>", 1.0)


def lecteur(chrome: Chrome, dormies: list[float], *, graine: int = 1, avec_pause: bool = True, **en_plus):
    return LecteurDeFiches(
        chrome.simple,
        PagesLues(),
        avec_pause=avec_pause,
        dormir=dormies.append,
        lire_selon=chrome.selon,
        plan=PlanDeLecture(LECTURE_DES_FICHES, random.Random(graine)),
        **en_plus,
    )


def lire_six(fiche: LecteurDeFiches) -> None:
    for n in range(6):
        fiche(f"http://x.test/f/{n}")


def test_les_durees_entre_fiches_sont_variees_et_bornees():
    minimum, maximum = PAUSE_ENTRE_FICHES_S
    for graine in range(1, 31):
        dormies: list[float] = []
        fiche = lecteur(Chrome(), dormies, graine=graine)
        lire_six(fiche)
        assert len(dormies) == 5 == len(fiche.pauses)  # une avant chaque fiche après la première
        assert all(0 <= p <= maximum for p in dormies), dormies  # jamais plus que le plafond de l'ancienne pause
        assert len({round(p, 3) for p in dormies}) > 1, dormies  # pas toutes égales
    # une seule graine suffit déjà à montrer la dispersion : sur 30 graines, les durées couvrent une vraie plage
    toutes: list[float] = []
    for graine in range(1, 31):
        dormies = []
        lire_six(lecteur(Chrome(), dormies, graine=graine))
        toutes += dormies
    assert max(toutes) - min(toutes) > 2.0 and min(toutes) < minimum + 2.0


def test_six_fiches_tiennent_dans_les_120_secondes_de_l_essai():
    for graine in range(1, 101):
        dormies: list[float] = []
        lire_six(lecteur(Chrome(), dormies, graine=graine))
        assert sum(dormies) + 6 * INTERACTION_COMPLETE_S < 120


def test_meme_graine_memes_durees_et_memes_lectures():
    a, b = Chrome(), Chrome()
    da: list[float] = []
    db: list[float] = []
    lire_six(lecteur(a, da, graine=7))
    lire_six(lecteur(b, db, graine=7))
    assert da == db and a.vues == b.vues
    autre: list[float] = []
    lire_six(lecteur(Chrome(), autre, graine=8))
    assert autre != da


def test_plan_par_defaut_tire_sa_graine_de_l_hote():
    """Sans plan donné, la graine vient de l'hôte : deux lecteurs du même site font les mêmes attentes."""
    attentes = []
    for _ in range(2):
        dormies: list[float] = []
        fiche = LecteurDeFiches(Chrome().simple, PagesLues(), avec_pause=True, dormir=dormies.append, graine="x.test")
        lire_six(fiche)
        attentes.append(dormies)
    assert attentes[0] == attentes[1]
    assert plan_des_fiches("x.test").duree_suivante() == plan_des_fiches("x.test").duree_suivante()


def test_la_lecture_est_legere_ou_complete_selon_le_plan():
    chrome = Chrome()
    fiche = lecteur(chrome, [], graine=3)
    lire_six(fiche)
    drapeaux = [legere for _, legere in chrome.vues]
    assert set(drapeaux) == {True, False}  # le plan mélange les deux


def test_une_page_lue_a_fond_ne_s_ajoute_pas_a_son_attente():
    """Une fiche lue en entier a déjà pris son interaction : le plan ne redemande que le reste de sa durée."""
    dormies: list[float] = []

    class Plan(PlanDeLecture):
        def __init__(self) -> None:
            super().__init__(LECTURE_DES_FICHES, random.Random(0))
            self.durees = iter([4.0, 6.0, 8.0])

        def duree_suivante(self) -> float:
            return next(self.durees)

        def action(self, feuilles_lues: int, restant: int | None):
            return None

    chrome = Chrome()
    fiche = LecteurDeFiches(
        chrome.simple, PagesLues(), avec_pause=True, dormir=dormies.append, lire_selon=chrome.selon, plan=Plan()
    )
    for n in range(3):
        fiche(f"http://x.test/f/{n}")
    assert [legere for _, legere in chrome.vues] == [True, False, False]
    # fiche 0 (4 s, légère) : reste 4 - 2,8 ; fiche 1 (6 s, complète) : reste 0 ; fiche 2 : rien après
    assert dormies == [4.0 - INTERACTION_LEGERE_S, 0.0]


def test_une_fiche_deja_lue_est_revue_de_temps_en_temps_sans_changer_les_lignes():
    class Plan(PlanDeLecture):
        def __init__(self) -> None:
            super().__init__(LectureHumaine(duree_s=(3.0, 5.0, 8.0)), random.Random(0))

        def action(self, feuilles_lues: int, restant: int | None):
            return "revoir" if feuilles_lues == 3 else None

    chrome = Chrome()
    pages = PagesLues()
    fiche = LecteurDeFiches(
        chrome.simple, pages, avec_pause=True, dormir=lambda _s: None, lire_selon=chrome.selon, plan=Plan()
    )
    reponses = [fiche(f"http://x.test/f/{n}") for n in range(5)]
    adresses = [a for a, _ in chrome.vues]
    assert len(adresses) == 6 and adresses[:3] == [f"http://x.test/f/{n}" for n in range(3)]
    assert adresses[3] in adresses[:2]  # une fiche déjà lue, autre que la dernière, rouverte
    assert [r.adresse_finale for r in reponses] == [f"http://x.test/f/{n}" for n in range(5)]
    assert fiche.revues == [adresses[3]]


def test_une_seule_fiche_revue_par_lecture():
    class Plan(PlanDeLecture):
        def __init__(self) -> None:
            super().__init__(LectureHumaine(duree_s=(3.0, 5.0, 8.0)), random.Random(0))

        def action(self, feuilles_lues: int, restant: int | None):
            return "revoir" if feuilles_lues > 1 else None

    chrome = Chrome()
    fiche = LecteurDeFiches(
        chrome.simple, PagesLues(), avec_pause=True, dormir=lambda _s: None, lire_selon=chrome.selon, plan=Plan()
    )
    for n in range(6):
        fiche(f"http://x.test/f/{n}")
    assert len(fiche.revues) == 1 and len(chrome.vues) == 7


def test_un_refus_a_la_relecture_arrete_la_lecture_sans_ouvrir_de_nouvelle_fiche():
    class Plan(PlanDeLecture):
        def __init__(self) -> None:
            super().__init__(LectureHumaine(duree_s=(3.0, 5.0, 8.0)), random.Random(0))

        def action(self, feuilles_lues: int, restant: int | None):
            return "revoir" if feuilles_lues == 3 else None

    class Refuse(Chrome):
        def selon(self, adresse: str, legere: bool) -> Reponse:
            self.vues.append((adresse, legere))
            deja = [a for a, _ in self.vues].count(adresse)
            return Reponse(403 if deja > 1 else 200, adresse, "defi", 1.0)

    chrome = Refuse()
    fiche = LecteurDeFiches(
        chrome.simple, PagesLues(), avec_pause=True, dormir=lambda _s: None, lire_selon=chrome.selon, plan=Plan()
    )
    for n in range(3):
        fiche(f"http://x.test/f/{n}")
    ouvertes = len(chrome.vues)
    refus = fiche("http://x.test/f/3")
    assert refus.statut == 403 and len(chrome.vues) == ouvertes + 1  # la relecture seule : f/3 n'est pas ouverte
    assert "http://x.test/f/3" not in [a for a, _ in chrome.vues]


def test_hors_ligne_rien_n_attend_et_le_plan_n_est_jamais_consulte():
    class Interdit(PlanDeLecture):
        def duree_suivante(self) -> float:
            raise AssertionError("plan consulté hors ligne")

        def action(self, feuilles_lues: int, restant: int | None):
            raise AssertionError("plan consulté hors ligne")

    chrome = Chrome()
    dormies: list[float] = []
    fiche = LecteurDeFiches(
        chrome.simple,
        PagesLues(),
        avec_pause=False,
        dormir=dormies.append,
        lire_selon=chrome.selon,
        plan=Interdit(LECTURE_DES_FICHES),
    )
    lire_six(fiche)
    assert dormies == [] and fiche.pauses == [] and fiche.revues == []
    assert [a for a, _ in chrome.vues] == [f"http://x.test/f/{n}" for n in range(6)]
    assert all(legere is None for _, legere in chrome.vues)  # lecture simple, comme avant : mêmes lignes
