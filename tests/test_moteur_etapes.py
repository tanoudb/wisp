"""Tests des durées d'étape du moteur (`wisp.moteur`) : une fermeture lente du moteur dit son étape.

Mesuré le 14/12/2026 par `core` (carte `t_876a0710`) : quinze pages sur trois Chrome paient **99,9 s** alors que leur
borne est **60 s** — deux ou trois `nav.close()` de 30 s (borne de Playwright, la page étant déjà lue) et, en identité,
des `contexte.close()` sans aucune borne. Le moteur ne disait rien. Ce que ces tests tiennent : chaque étape d'une
lecture (`goto`, `interaction`, `défis`, `statut`) et d'une fermeture (`fermeture_navigateur`, `fermeture_contexte`,
`fermeture_pilote`) est chronométrée et rendue (`ResultatNavigation.etapes_ms`, `fermetures_ms` de la session), une
étape lente est dite au journal (`wisp.moteur`) avec la pile qui l'a attendue, et une fermeture qui n'en finit pas est
annoncée pendant qu'elle attend. Aucun navigateur : les faux Playwright et les fausses pages prennent le temps qu'on
leur donne.
"""

from __future__ import annotations

import time
import types

import pytest

from wisp import moteur
from wisp.base import ResultatNavigation
from wisp.moteur import Chrono, DriverWisp
from wisp.parcours import MoteurDriver, Reponse

URL = "http://127.0.0.1:1/fiche"


def test_le_moteur_expose_ses_seuils() -> None:
    """Les seuils mesurés sont ceux du code : 3 s par étape, 12 s pour une lecture entière (interaction comprise)."""
    assert moteur.SEUIL_ETAPE_S == 3.0
    assert moteur.SEUIL_LECTURE_S == 12.0  # une lecture du moteur dure ~7–9 s avec l'interaction


class _PageDouble:
    """Un onglet factice : son adresse, son contenu, aucun Chrome. `retards` donne la durée de chaque étape."""

    def __init__(self, retards: dict[str, float] | None = None) -> None:
        self.retards = dict(retards or {})
        self.url = URL

    def _attendre(self, etape: str) -> None:
        time.sleep(self.retards.get(etape, 0.0))

    def evaluate(self, _script: str):
        return ""

    def content(self) -> str:
        self._attendre("lecture")
        return "<html></html>"

    def wait_for_timeout(self, ms: int) -> None:
        time.sleep(ms / 1000)


def _moteur(options: dict | None = None, *, page: _PageDouble | None = None) -> DriverWisp:
    """Un moteur sans navigateur : `navigate` lit la fausse page, `_resoudre_defis` ne trouve aucun défi."""
    opts = {"interaction_post_page": False, "resoudre_defis": False}
    opts.update(options or {})
    pilote = DriverWisp(("127.0.0.1",), opts)
    pilote._page = page if page is not None else _PageDouble()
    pilote.mesures.details["defis_resolus"] = []
    return pilote


def _navigation_lente(pilote: DriverWisp, retards: dict[str, float]) -> None:
    """`_naviguer_avec_essais` du moteur : la page arrive après la durée de `goto` (aucun réseau)."""

    def naviguer(url: str, _attente) -> types.SimpleNamespace:
        time.sleep(retards.get("goto", 0.0))
        return types.SimpleNamespace(status=200)

    pilote._naviguer_avec_essais = naviguer


def test_une_navigation_rend_ses_etapes(monkeypatch) -> None:
    """`ResultatNavigation.etapes_ms` nomme les étapes : un projet voit où la page a attendu."""
    pilote = _moteur()
    _navigation_lente(pilote, {"goto": 0.02})

    resultat = pilote.navigate(URL)

    assert isinstance(resultat, ResultatNavigation)
    assert list(resultat.etapes_ms)[0] == "goto"
    assert resultat.etapes_ms["goto"] >= 20  # la navigation qui a pris 0,02 s est nommée `goto`
    assert resultat.duration_ms >= 20  # la durée de la navigation ne change pas de sens
    assert "statut" in resultat.etapes_ms  # la dernière étape est marquée, même vide de geste
    assert pilote.mesures.details["lecture_ms"] == resultat.etapes_ms  # rendues aussi avec les mesures


def test_une_etape_lente_est_dite_avec_sa_pile(monkeypatch, caplog) -> None:
    """Une étape au-delà du seuil laisse une trace nommée, avec la pile : c'est la demande de la carte."""
    monkeypatch.setattr(moteur, "SEUIL_ETAPE_S", 0.005)  # 5 ms : la fausse navigation attend 20 ms
    pilote = _moteur()
    _navigation_lente(pilote, {"goto": 0.02})

    with caplog.at_level("WARNING", logger="wisp.moteur"):
        pilote.navigate(URL)

    messages = [enregistrement.getMessage() for enregistrement in caplog.records]
    assert any("étape goto de" in message for message in messages)  # l'étape est nommée
    lentes = [message for message in messages if "étape" in message]
    assert lentes and all("pile :" in message and "File " in message for message in lentes)


def test_une_interaction_longue_est_notee_sans_etre_annoncee(monkeypatch, caplog) -> None:
    """L'interaction humaine attend exprès (2,8 à 7,2 s) : notée, jamais annoncée comme une lenteur."""
    monkeypatch.setattr(moteur, "SEUIL_ETAPE_S", 0.005)

    def interagir() -> None:
        time.sleep(0.02)  # l'interaction d'une page, réduite à 20 ms

    pilote = _moteur({"interaction_post_page": True})
    _navigation_lente(pilote, {})
    pilote._interaction_selon_lecture = interagir

    with caplog.at_level("WARNING", logger="wisp.moteur"):
        resultat = pilote.navigate(URL)

    assert resultat.etapes_ms["interaction"] >= 20  # la durée reste notée
    messages = [enregistrement.getMessage() for enregistrement in caplog.records]
    assert not any("interaction" in message for message in messages)  # mais rien n'est dit


def test_une_lecture_entiere_lente_est_dite(monkeypatch, caplog) -> None:
    """Une lecture entière au-delà de `SEUIL_LECTURE_S` est dite avec le détail de ses étapes."""
    monkeypatch.setattr(moteur, "SEUIL_LECTURE_S", 0.0)  # toute lecture est lente : rien à attendre 12 s
    pilote = _moteur()
    _navigation_lente(pilote, {})

    with caplog.at_level("WARNING", logger="wisp.moteur"):
        pilote.navigate(URL)

    (enregistrement,) = [r for r in caplog.records if "lecture lente de" in r.getMessage()]
    assert URL in enregistrement.getMessage() and "goto" in enregistrement.getMessage()


def test_un_chrome_qui_ne_sort_pas_est_annonce_pendant_qu_il_attend(monkeypatch, caplog) -> None:
    """La fermeture qui n'en finit pas est dite pendant qu'elle attend : plus 30 s muettes (mesuré le 14/12)."""
    monkeypatch.setattr(moteur, "SEUIL_ETAPE_S", 0.01)  # 10 ms : la fausse fermeture attend 80 ms
    chrono = Chrono()

    def fermeture_lente() -> None:
        time.sleep(0.08)  # le navigateur qui ne sort pas : `nav.close()` attend, puis rend la main

    with caplog.at_level("WARNING", logger="wisp.moteur"):
        moteur._en_fermant("du navigateur", fermeture_lente, chrono, "fermeture_navigateur")

    messages = [r.getMessage() for r in caplog.records if r.levelname == "WARNING"]
    assert any("fermeture du navigateur toujours en cours" in message for message in messages)
    assert sum("toujours en cours" in message for message in messages) == 1  # pas deux fois
    assert chrono.etapes_ms["fermeture_navigateur"] >= 80  # la durée est mesurée, pas supposée


def test_une_fermeture_qui_sort_ne_dit_rien(caplog) -> None:
    """Une fermeture de 70–101 ms (le repos mesuré) ne remplit pas le journal : la mesure ne coûte rien."""
    chrono = Chrono()

    with caplog.at_level("WARNING", logger="wisp.moteur"):
        moteur._en_fermant("du navigateur", lambda: None, chrono, "fermeture_navigateur")

    assert not [r for r in caplog.records if r.levelname == "WARNING"]
    assert chrono.etapes_ms["fermeture_navigateur"] >= 0  # la durée est notée, même vite


def test_close_note_la_fermeture_du_navigateur_et_du_pilote(monkeypatch) -> None:
    """`DriverWisp.close()` nomme et rend `fermeture_navigateur` et `fermeture_pilote` : plus de fermeture muette."""
    monkeypatch.setattr(moteur, "SEUIL_ETAPE_S", 0.005)
    pilote = _moteur()

    def fermeture_lente() -> None:
        time.sleep(0.02)  # `nav.close()` attend 20 ms (30 s mesurées sous charge)

    pilote._navigateur = types.SimpleNamespace(close=fermeture_lente)
    pilote._pw = types.SimpleNamespace(stop=fermeture_lente)

    pilote.close()

    fermetures = pilote.mesures.details["fermetures_ms"]
    assert fermetures["fermeture_navigateur"] >= 20
    assert fermetures["fermeture_pilote"] >= 20
    assert pilote._navigateur is None and pilote._pw is None  # la fermeture reste la même, sans reste


def test_close_session_note_la_fermeture_du_contexte(monkeypatch) -> None:
    """`close_session()` nomme `fermeture_contexte` : `contexte.close()` n'a, lui, aucune borne (plus de 120 s)."""
    monkeypatch.setattr(moteur, "SEUIL_ETAPE_S", 0.005)
    pilote = _moteur()

    def fermeture_lente() -> None:
        time.sleep(0.02)

    pilote._contexte = types.SimpleNamespace(close=fermeture_lente)

    pilote.close_session()

    assert pilote.mesures.details["fermetures_ms"]["fermeture_contexte"] >= 20
    assert pilote._contexte is None


def test_les_etapes_de_l_ouverture_sont_rendues_avec_la_session(monkeypatch) -> None:
    """L'ouverture est chronométrée elle aussi (`lancement`, `navigateur`) : un Chrome lent à sortir est nommé."""
    chromium = types.SimpleNamespace(
        launch=lambda **_options: types.SimpleNamespace(version="faux", close=lambda: None),
    )
    pw = types.SimpleNamespace(chromium=chromium, stop=lambda: None)
    monkeypatch.setattr("patchright.sync_api.sync_playwright", lambda: types.SimpleNamespace(start=lambda: pw))
    pilote = DriverWisp(("*",), {"interaction_post_page": False, "resoudre_defis": False, "identite_native": True})

    pilote.open()

    assert list(pilote._etapes_ouverture)[:2] == ["profil", "lancement"]
    assert {"lancement", "navigateur"} <= set(pilote._etapes_ouverture)
    assert pilote._etapes_ouverture["navigateur"] >= 0
    pilote.close()


def test_le_moteur_sans_navigateur_ne_cache_plus_la_fermeture(monkeypatch, caplog) -> None:
    """La veille de la fermeture est celle du fil principal : la pile dit la fermeture qui attend, pas le test."""
    monkeypatch.setattr(moteur, "SEUIL_ETAPE_S", 0.005)
    chrono = Chrono()

    with caplog.at_level("WARNING", logger="wisp.moteur"):
        moteur._en_fermant("du contexte", lambda: time.sleep(0.02), chrono, "fermeture_contexte")

    (enregistrement,) = [r for r in caplog.records if r.levelname == "WARNING"]
    assert "test_moteur_etapes.py" in enregistrement.getMessage()


def test_une_reponse_du_parcours_garde_les_etapes_du_moteur() -> None:
    """`MoteurDriver.lire` rend les étapes du moteur dans la `Reponse` : un projet les lit sans Chrome."""

    class Pilote:
        def verifier(self, _url: str) -> None:
            pass

        def navigate(self, url: str) -> ResultatNavigation:
            return ResultatNavigation(200, url, 12.5, {"goto": 12.5})

        def etat_page(self):
            return 200, URL, {"content-type": "text/html; charset=utf-8"}

        def dom(self) -> str:
            return "<html></html>"

        def ressources_de_la_page(self):
            return 0, 0

    reponse = MoteurDriver(Pilote(), "navigateur").lire(URL)

    assert isinstance(reponse, Reponse)
    assert reponse.etapes_ms == {"goto": 12.5}
    assert reponse.duree_ms == 12.5  # la durée de la page ne change pas


@pytest.mark.parametrize("nom", ["_Chrono", "_journaliser_lecture", "_pile_de_la_lecture"])
def test_la_mesure_du_moteur_est_interne(nom: str) -> None:
    """La mesure ne se règle pas par un paramètre public : `api._Chrono` a son équivalent moteur, pas un réglage."""
    assert not hasattr(DriverWisp, nom)
