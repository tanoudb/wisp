"""Tests des durées d'étape de la façade (`wisp.api`) : une lecture lente dit OÙ elle a attendu.

Mesuré le 14/12/2026 par `produit` : une lecture Chrome de la façade prend parfois ~31 s au lieu de 1,6 s, et
réussit — sans qu'aucune trace ne dise où sont passées les 30 s. Ce que ces tests tiennent : chaque étape d'une
lecture est chronométrée et rendue avec la `Reponse` (`etapes_ms`), une étape lente est dite au journal
(`wisp.api`) avec la pile qui l'a attendue, et une lecture entière lente y est dite avec son détail. Aucun
navigateur : une fausse page prend le temps qu'on lui donne (`retards`), un faux Playwright lance sans Chrome.
"""

from __future__ import annotations

import asyncio
import inspect
import time
import types

import pytest

from tests.test_api_lot import FauxDemarreur, Registre
from tests.test_canal_navigateur import FauxPilote, PageFixe
from wisp import api
from wisp.parcours import Reponse

URL = "https://exemple.fr/fiche"


class FausseReponse:
    """Ce que la navigation rend : statut, adresse, en-têtes et corps (les octets du serveur)."""

    status = 200
    url = URL
    headers = {"Content-Type": "text/html; charset=utf-8"}

    def body(self) -> bytes:
        return b"<html><body><p>lue</p></body></html>"


class FaussePage:
    """Un onglet : chaque étape dure ce que `retards` lui donne, en secondes (aucun navigateur).

    Les étapes nommées sont celles que la façade marque : `goto` (la navigation), `chargement` (le
    `wait_for_load_state`), `lecture` (le `content` de la page) ; une page ne se surveille pas (`evaluate` absent),
    donc la pose reçoit son budget en une attente aveugle (`wait_for_timeout`).
    """

    def __init__(self, retards: dict[str, float] | None = None) -> None:
        self.retards = dict(retards or {})
        self.url = URL
        self.ferme = False
        self.poses: list[int] = []

    def _attendre(self, etape: str) -> None:
        time.sleep(self.retards.get(etape, 0.0))

    def goto(self, url: str, timeout: int = 0):
        self._attendre("goto")
        self.url = url
        return FausseReponse()

    def on(self, _evenement: str, _ecouteur) -> None:
        pass

    def title(self) -> str:
        return "Fiche"

    def content(self) -> str:
        self._attendre("lecture")
        return "<html><body><p>lue</p></body></html>"

    def inner_text(self, _selecteur: str) -> str:
        self._attendre("lecture")
        return "lue"

    def wait_for_timeout(self, ms: int) -> None:
        self.poses.append(ms)
        time.sleep(ms / 1000)

    def wait_for_load_state(self, *_a, **_k) -> None:
        self._attendre("chargement")

    def close(self) -> None:
        self.ferme = True


def _lire(page: FaussePage, **options) -> Reponse:
    """Une lecture de la fausse page, sans pose (le budget de 1,5 s n'a rien à faire dans un test)."""
    options.setdefault("delai_pose_s", 0)
    return api._lire_detail(page, URL, 5, False, **options)


def test_la_facade_expose_ses_seuils() -> None:
    assert {"SEUIL_ETAPE_S", "SEUIL_LECTURE_S", "ATTENTES_REGLEES"} <= set(api.__all__)
    assert api.SEUIL_ETAPE_S == 3.0 and api.SEUIL_LECTURE_S == 5.0  # la lecture lente mesurée dure 5 s et plus
    # Les attentes réglées par l'appelant : une vérification Cloudflare a son propre délai (`delai_defi_s`).
    assert api.ATTENTES_REGLEES == {"défi", "attente", "pose"}


def test_aucun_parametre_nouveau_dans_les_gestes_publics() -> None:
    """La mesure ne se règle pas par un paramètre : elle ne change pas ce que les projets appellent."""
    attendus = set(inspect.signature(api.lire_page).parameters)
    assert set(inspect.signature(api.lire_page_detail).parameters) == attendus
    assert "chrono" not in attendus  # le chronomètre est interne, jamais un réglage de projet


def test_une_reponse_construite_a_la_main_n_a_pas_d_etapes() -> None:
    """Un moteur, une recette ou un projet qui construit une `Reponse` n'a pas d'étapes : rien d'inventé."""
    assert Reponse(200, URL, "<html>lue</html>", 1.0, None, {}, b"lue").etapes_ms == {}


def test_les_etapes_d_une_lecture_sont_nommees_et_rendues() -> None:
    page = FaussePage(retards={"goto": 0.02})
    detail = _lire(page)

    assert list(detail.etapes_ms) == [
        "préparation",
        "goto",
        "défi",
        "chargement",
        "attente",
        "indice",
        "pose",
        "état",
        "lecture",
    ]
    assert detail.etapes_ms["goto"] >= 20  # la navigation qui a pris 0,02 s est nommée `goto`
    assert detail.etapes_ms["goto"] > detail.etapes_ms["préparation"]  # le temps se lit par étape, pas au total
    assert detail.etapes_ms["pose"] < api.DELAI_POSE_S_DEFAUT * 1000  # `delai_pose_s=0` : aucune pose
    assert detail.html == "<html><body><p>lue</p></body></html>"  # la réponse reste la même, octet pour octet
    assert detail.duree_ms >= 20  # la durée de la `Reponse` ne change pas


@pytest.mark.budget
def test_une_etape_lente_est_dite_au_journal_avec_sa_pile(monkeypatch, caplog) -> None:
    """Une étape au-delà du seuil laisse une trace nommée, avec la pile : c'est la demande de la carte."""
    monkeypatch.setattr(api, "SEUIL_ETAPE_S", 0.005)  # 5 ms : la fausse page attend 20 ms
    page = FaussePage(retards={"goto": 0.02})

    with caplog.at_level("WARNING", logger="wisp.api"):
        _lire(page)

    messages = [
        enregistrement.getMessage() for enregistrement in caplog.records if enregistrement.levelname == "WARNING"
    ]
    assert len(messages) == 1 and "étape goto de" in messages[0]  # l'étape est nommée, pas « une lecture a pris »
    assert "pile :" in messages[0] and "File " in messages[0]  # la pile dit où elle a attendu


def test_une_lecture_sous_le_seuil_ne_dit_rien(monkeypatch, caplog) -> None:
    """Une lecture de 1,6 s ne remplit pas le journal : la mesure ne coûte rien aux projets."""
    page = FaussePage()

    with caplog.at_level("WARNING", logger="wisp.api"):
        _lire(page)

    assert not [enregistrement for enregistrement in caplog.records if enregistrement.levelname == "WARNING"]


def test_les_attentes_reglees_ne_franchissent_pas_les_seuils(monkeypatch, caplog) -> None:
    """`défi`, `attente`, `pose` ont leur délai (`delai_defi_s`…) : leur durée ne dit pas « lecture lente » (18/12)."""
    monkeypatch.setattr(api, "SEUIL_ETAPE_S", 0.01)  # 10 ms : chaque attente réglée attend 20 ms
    monkeypatch.setattr(api, "SEUIL_LECTURE_S", 0.01)
    chrono = api._Chrono()
    chrono.marquer("lancement")
    for nom in ("défi", "attente", "pose"):
        time.sleep(0.02)
        chrono.marquer(nom)

    with caplog.at_level("WARNING", logger="wisp.api"):
        api._journaliser_lecture(URL, chrono)

    assert not [r for r in caplog.records if r.levelname == "WARNING"]  # aucune étape, aucune lecture dite
    assert {"défi", "attente", "pose"} <= set(chrono.etapes_ms)  # la durée reste mesurée et rendue
    assert all(chrono.etapes_ms[nom] >= 20 for nom in ("défi", "attente", "pose"))
    assert chrono.lenteur_ms < 10 < chrono.total_ms  # la lenteur ne compte que ce qui est hors attentes réglées


def test_la_lecture_lente_hors_attentes_dit_le_total_et_le_detail(monkeypatch, caplog) -> None:
    """Une lecture lente hors attentes est dite (l'attente ne l'excuse pas), avec le total et le détail des étapes."""
    monkeypatch.setattr(api, "SEUIL_LECTURE_S", 0.01)  # 10 ms : `goto` attend 20 ms
    chrono = api._Chrono()
    chrono.marquer("lancement")
    time.sleep(0.02)
    chrono.marquer("goto")
    time.sleep(0.01)
    chrono.marquer("défi")

    with caplog.at_level("WARNING", logger="wisp.api"):
        api._journaliser_lecture(URL, chrono)

    (enregistrement,) = [r for r in caplog.records if r.levelname == "WARNING"]
    message = enregistrement.getMessage()
    assert "lecture lente de" in message and "hors attentes réglées" in message
    assert f"{chrono.lenteur_ms:.0f} ms hors attentes réglées" in message  # le total n'est pas le temps jugé
    assert f"{chrono.total_ms:.0f} ms au total" in message
    assert "(lancement " in message and "goto " in message and "défi " in message  # le détail dit les étapes
    assert chrono.etapes_ms["défi"] >= 10  # l'attente réglée reste mesurée, hors de la lenteur
    assert chrono.lenteur_ms < chrono.total_ms  # le défi reste dans le total, hors de la lenteur


def test_l_indice_de_suite_est_lu_hors_du_budget_de_pose(monkeypatch, caplog) -> None:
    """L'indice de suite est lu par `page.content()` avant la pose : étape `indice`, hors du budget de pose."""

    class PageLente(FaussePage):
        def content(self) -> str:
            self._attendre("indice")
            return "<html><body><p>lue</p></body></html>"

    monkeypatch.setattr(api, "SEUIL_ETAPE_S", 0.005)  # 5 ms : la lecture du contenu attend 20 ms
    page = PageLente(retards={"indice": 0.02})

    with caplog.at_level("WARNING", logger="wisp.api"):
        detail = _lire(page)

    assert detail.etapes_ms["indice"] >= 20  # la lecture du contenu est nommée à part (`indice`)
    assert detail.etapes_ms["pose"] < 5  # `delai_pose_s=0` : la pose n'attend pas la lecture de l'indice
    messages = [r.getMessage() for r in caplog.records if r.levelname == "WARNING"]
    assert any("étape indice" in message for message in messages)  # elle est jugée par le seuil, pas exemptée


def test_une_lecture_lente_est_dite_avec_le_detail_des_etapes(monkeypatch, caplog) -> None:
    """Une lecture entière lente est dite au journal même sans `debug` : c'est la trace de la prochaine ~31 s."""
    monkeypatch.setattr(api, "SEUIL_LECTURE_S", 0.0)  # toute lecture est lente : rien à attendre 5 s
    chrono = api._Chrono()
    chrono.marquer("lancement")
    chrono.marquer("goto")

    with caplog.at_level("WARNING", logger="wisp.api"):
        api._journaliser_lecture(URL, chrono)

    (enregistrement,) = [r for r in caplog.records if r.levelname == "WARNING"]
    assert URL in enregistrement.getMessage()
    assert "lancement" in enregistrement.getMessage() and "goto" in enregistrement.getMessage()
    assert "lecture lente de" in enregistrement.getMessage()


def test_le_detail_de_chaque_lecture_est_ecrit_en_debug(caplog) -> None:
    """Le détail de chaque lecture est écrit au journal en `debug` : un projet peut tout voir, sans le payer."""
    chrono = api._Chrono()
    chrono.marquer("lancement")
    chrono.marquer("goto")

    with caplog.at_level("DEBUG", logger="wisp.api"):
        api._journaliser_lecture(URL, chrono)

    (enregistrement,) = [r for r in caplog.records if r.levelname == "DEBUG"]
    assert "lancement" in enregistrement.getMessage() and "goto" in enregistrement.getMessage()
    assert URL in enregistrement.getMessage()
    # Sous le seuil de lecture, le détail est en `debug` seul : aucun avertissement pour une lecture de 1,6 s.
    assert not [r for r in caplog.records if r.levelname == "WARNING"]


def test_le_lancement_et_la_fermeture_sont_chronometres(monkeypatch) -> None:
    """Le lancement, l'onglet et la fermeture sont chronométrés par la façade, pas seulement la page."""
    lancements: list[dict] = []
    monkeypatch.setattr("patchright.sync_api.sync_playwright", lambda: FauxPilote(lancements))

    detail = api.lire_page_detail(URL, delai_defi_s=1, delai_pose_s=0)

    etapes = list(detail.etapes_ms)
    assert etapes[:2] == ["lancement", "onglet"]  # ce que seul l'appelant qui lance le navigateur connaît
    assert etapes[-1] == "fermeture"
    assert {"goto", "défi", "état", "lecture"} <= set(etapes)
    assert detail.etapes_ms["fermeture"] >= 0
    assert lancements  # le faux Playwright a bien été lancé, sans Chrome


def test_un_lancement_lent_est_nomme(monkeypatch, caplog) -> None:
    """Si c'est le lancement qui attend, il est nommé (`lancement`) : plus d'attente silencieuse de 30 s."""
    monkeypatch.setattr(api, "SEUIL_ETAPE_S", 0.005)

    class FauxPiloteLent(FauxPilote):
        def _lancer(self, **options):
            time.sleep(0.02)  # un lancement qui attend 20 ms, là où 0,35 s est la mesure du poste
            return super()._lancer(**options)

    monkeypatch.setattr("patchright.sync_api.sync_playwright", lambda: FauxPiloteLent([]))

    with caplog.at_level("WARNING", logger="wisp.api"):
        api.lire_page_detail(URL, delai_defi_s=1, delai_pose_s=0)

    messages = [r.getMessage() for r in caplog.records if r.levelname == "WARNING"]
    assert any("étape lancement" in message for message in messages)
    assert all("File " in message for message in messages)


def test_le_lot_chronometre_chaque_onglet(monkeypatch) -> None:
    """Dans un lot, chaque adresse a ses propres étapes, plus l'onglet et sa fermeture."""
    urls = [f"https://exemple.fr/{i}" for i in range(2)]
    registre = Registre()

    resultats = asyncio.run(
        api._lire_en_lot(urls, demarrer=FauxDemarreur(registre), workers=2, delai_defi_s=1, delai_pose_s=0)
    )

    assert len(resultats) == 2 and all(isinstance(resultat, Reponse) for resultat in resultats)
    reponses = [resultat for resultat in resultats if isinstance(resultat, Reponse)]
    assert len(reponses) == 2
    for reponse in reponses:
        assert {"onglet", "goto", "fermeture de l'onglet"} <= set(reponse.etapes_ms)
        assert list(reponse.etapes_ms)[0] == "onglet"
        assert list(reponse.etapes_ms)[-1] == "fermeture de l'onglet"


def test_les_etapes_ne_changent_rien_a_la_reponse() -> None:
    """Le chronomètre mesure : il ne touche ni le statut, ni les octets, ni les en-têtes de la réponse."""
    detail = _lire(FaussePage())

    assert detail.statut == 200 and detail.adresse_finale == URL
    assert detail.corps == b"<html><body><p>lue</p></body></html>"
    assert detail.entetes == {"content-type": "text/html; charset=utf-8"}
    assert detail.location is None and detail.tronque is False
    assert isinstance(detail, Reponse) and isinstance(detail.etapes_ms, dict)


def test_la_pile_d_une_etape_ne_depend_pas_du_navigateur() -> None:
    """La pile est celle du fil de la lecture (l'API synchrone de Playwright) : elle nomme ce fichier, pas Chrome."""
    pile = api._pile_de_la_lecture()
    assert "File " in pile and "test_api_etapes.py" in pile


def test_le_chronometre_total_suit_le_dernier_marque() -> None:
    chrono = api._Chrono()
    chrono.marquer("lancement")
    time.sleep(0.02)
    chrono.marquer("goto")
    assert chrono.total_ms >= 20
    assert chrono.etapes_ms["goto"] >= 20
    assert isinstance(chrono.total_ms, float)
    assert set(chrono.etapes_ms) == {"lancement", "goto"}


def test_une_fermeture_qui_attend_est_dite_pendant_qu_elle_attend(monkeypatch, caplog) -> None:
    """La fermeture qui n'en finit pas est dite pendant qu'elle attend : plus 30 s muettes (mesuré le 14/12)."""
    monkeypatch.setattr(api, "SEUIL_ETAPE_S", 0.01)  # 10 ms : la fausse fermeture attend 80 ms

    def fermeture_lente() -> None:
        time.sleep(0.08)  # le navigateur qui ne sort pas : `nav.close()` attend, puis rend la main

    class FauxPiloteFerme(FauxPilote):
        def _lancer(self, **_options):
            return types.SimpleNamespace(new_page=PageFixe, close=fermeture_lente)

    monkeypatch.setattr("patchright.sync_api.sync_playwright", lambda: FauxPiloteFerme([]))

    with caplog.at_level("WARNING", logger="wisp.api"):
        detail = api.lire_page_detail(URL, delai_defi_s=1, delai_pose_s=0)

    messages = [r.getMessage() for r in caplog.records if r.levelname == "WARNING"]
    assert any("étape fermeture toujours en cours" in message for message in messages)  # dite à 10 ms
    assert sum("fermeture toujours en cours" in message for message in messages) == 1  # pas deux fois
    assert detail.etapes_ms["fermeture"] >= 80  # la durée de la fermeture est mesurée, pas supposée
    assert detail.duree_ms < detail.etapes_ms["fermeture"]  # la lecture, elle, n'attend pas la fermeture
