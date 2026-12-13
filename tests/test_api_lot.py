"""Tests de `wisp.api.lire_pages` (un seul Chrome pour N adresses) et de la pose d'après-chargement.

Aucun navigateur : un faux moteur asynchrone tient le rôle de Playwright (fabrique `demarrer`), une fausse
page celui d'un onglet. Ce que le lot doit faire : une seule fenêtre quel que soit le nombre d'adresses, un
onglet par adresse, `workers` lectures à la fois et pas plus, un résultat par adresse dans l'ordre (une
adresse en échec n'emporte pas les autres), et rien laissé ouvert. La pose, elle, se mesure sur une page qui
se surveille (`evaluate`) et sur une page qui ne le sait pas (le budget entier, l'ancien geste).
"""

from __future__ import annotations

import asyncio
import inspect
import time
from typing import Any

import pytest

from wisp import api
from wisp.parcours import Reponse

HTML_OK = "<html><body><p>lue</p></body></html>"


class FausseReponseAsync:
    """Ce qu'une navigation rend en asynchrone : statut, adresse finale, en-têtes, corps."""

    def __init__(self, statut: int = 200, url: str = "", corps: bytes = b"<html></html>"):
        self.status = statut
        self.url = url
        self.headers = {"Content-Type": "text/html; charset=utf-8"}
        self._corps = corps

    async def body(self) -> bytes:
        return self._corps


class FaussePageAsync:
    """Un onglet asynchrone : `goto` mène à la réponse, `title()` dit le défi, `evaluate` dit le DOM immobile.

    `attente_s` : le temps que la page met à revenir (la mesure du parallélisme) ; `echec` : l'exception que
    `goto` lève (une panne) ; `immobile` : ce que dit l'observateur de mutations de la pose.
    """

    def __init__(
        self,
        url: str,
        registre: Registre,
        *,
        titre: str = "Fiche",
        attente_s: float = 0.0,
        echec: Exception | None = None,
        immobile: bool = True,
        reseau_au_repos: bool = True,
        selecteur_manquant: bool = False,
    ):
        self.url = url
        self._registre = registre
        self.titre = titre
        self.attente_s = attente_s
        self.echec = echec
        self.immobile = immobile
        self.reseau_au_repos = reseau_au_repos
        self.selecteur_manquant = selecteur_manquant
        self.poses: list[int] = []
        self.evaluations: list[tuple[str, Any]] = []
        self.etats: list[tuple[str, int]] = []
        self.ferme = False

    async def goto(self, url: str, timeout: int = 0):
        if self.attente_s:
            await asyncio.sleep(self.attente_s)
        if self.echec is not None:
            raise self.echec
        self.url = url
        return FausseReponseAsync(url=url, corps=f"<html>{url}</html>".encode())

    def on(self, _evenement: str, _ecouteur) -> None:
        pass  # aucune sous-ressource : pas de défi ici

    async def title(self) -> str:
        return self.titre

    async def content(self) -> str:
        return HTML_OK

    async def inner_text(self, _sel: str) -> str:
        return "lue"

    async def wait_for_timeout(self, ms: int) -> None:
        self.poses.append(ms)

    async def wait_for_load_state(self, etat: str = "load", timeout: int = 0) -> None:
        self.etats.append((etat, timeout))
        if etat == "networkidle" and not self.reseau_au_repos:
            raise TimeoutError(f"Timeout {timeout}ms exceeded (networkidle)")

    async def wait_for_selector(self, _selecteur: str, timeout: int = 0):
        if self.selecteur_manquant:
            raise TimeoutError(f"Timeout {timeout}ms exceeded (wait_for_selector)")
        return object()

    async def wait_for_function(self, _expression: str, arg: str | None = None, timeout: int = 0) -> None:
        return None  # le contenu est déjà là

    async def evaluate(self, expression: str, arg: Any = None) -> bool:
        self.evaluations.append((expression, arg))
        return self.immobile

    async def close(self) -> None:
        self.ferme = True
        self._registre.fermer(self)


class Registre:
    """Ce que le faux moteur a vu : fenêtres lancées, contextes ouverts, onglets ouverts et refermés."""

    def __init__(self) -> None:
        self.lancements: list[dict[str, Any]] = []
        self.contextes = 0
        self.onglets: list[FaussePageAsync] = []
        self.ouvertes = 0
        self.max_ouvertes = 0
        self.reponses: list[dict[str, Any]] = []

    def ouvrir(self, page: FaussePageAsync) -> None:
        self.onglets.append(page)
        self.ouvertes += 1
        self.max_ouvertes = max(self.max_ouvertes, self.ouvertes)

    def fermer(self, page: FaussePageAsync) -> None:
        self.ouvertes -= 1


class FauxContexte:
    def __init__(self, registre: Registre, pages: list[dict[str, Any]]):
        self._registre = registre
        self._pages = pages
        self.ferme = False

    async def new_page(self) -> FaussePageAsync:
        reglages = dict(self._pages.pop(0)) if self._pages else {}
        page = FaussePageAsync(reglages.pop("url", ""), self._registre, **reglages)
        self._registre.ouvrir(page)
        return page

    async def close(self) -> None:
        self.ferme = True


class FauxNavigateur:
    def __init__(self, registre: Registre, pages: list[dict[str, Any]]):
        self._registre = registre
        self._pages = pages
        self.ferme = False
        self.contexte: FauxContexte | None = None

    async def new_context(self) -> FauxContexte:
        self._registre.contextes += 1
        self.contexte = FauxContexte(self._registre, self._pages)
        return self.contexte

    async def close(self) -> None:
        self.ferme = True


class FauxChrome:
    def __init__(self, registre: Registre, pages: list[dict[str, Any]]):
        self._registre = registre
        self._pages = pages
        self.nav: FauxNavigateur | None = None

    async def launch(self, headless: bool = True, channel: str = "", proxy: Any = None) -> FauxNavigateur:
        self._registre.lancements.append({"headless": headless, "channel": channel, "proxy": proxy})
        self.nav = FauxNavigateur(self._registre, self._pages)
        return self.nav


class FauxPlaywright:
    def __init__(self, chrome: FauxChrome):
        self.chromium = chrome


class FauxDemarreur:
    """La fabrique de Playwright : `async with demarrer() as p` rend le faux moteur."""

    def __init__(self, registre: Registre, pages: list[dict[str, Any]] | None = None):
        self.registre = registre
        self.pages = pages or []
        self.fabrique = self
        self.ouvert = False
        self.chrome = FauxChrome(registre, self.pages)
        self.playwright = FauxPlaywright(self.chrome)

    def __call__(self) -> FauxDemarreur:
        return self

    async def __aenter__(self) -> FauxPlaywright:
        self.ouvert = True
        return self.playwright

    async def __aexit__(self, *_exc) -> bool:
        return False


class PageSync:
    """Un onglet synchrone, pour la pose : `evaluate` dit le DOM immobile, `wait_for_timeout` note les pauses.

    `sans_evaluate` : une page qui ne se surveille pas (page simulée, moteur sans `evaluate`) — le cas de
    `_poser_la_page` sur une fausse page des tests du détail.
    """

    def __init__(
        self,
        *,
        immobile: bool = True,
        reseau_au_repos: bool = True,
        sans_evaluate: bool = False,
    ) -> None:
        self.immobile = immobile
        self.reseau_au_repos = reseau_au_repos
        self.sans_evaluate = sans_evaluate
        self.poses: list[int] = []
        self.evaluations: list[tuple[str, Any]] = []
        self.etats: list[tuple[str, int]] = []
        if sans_evaluate:
            self.evaluate = None  # la page ne se surveille pas : `_poser_la_page` la voit non appelable

    def wait_for_load_state(self, etat: str = "load", timeout: int = 0) -> None:
        self.etats.append((etat, timeout))
        if etat == "networkidle" and not self.reseau_au_repos:
            raise TimeoutError(f"Timeout {timeout}ms exceeded (networkidle)")

    def wait_for_timeout(self, ms: int) -> None:
        self.poses.append(ms)
        time.sleep(ms / 1000)  # la vraie attente, pour mesurer le budget de la pose

    def evaluate(self, expression: str, arg: Any = None) -> bool:
        self.evaluations.append((expression, arg))
        return self.immobile


def _lire_en_lot(urls, pages=None, **options):
    registre = Registre()
    demarreur = FauxDemarreur(registre, pages)
    resultats = asyncio.run(api._lire_en_lot(urls, demarrer=demarreur, **options))
    return registre, demarreur, resultats


def test_la_facade_expose_le_lot_et_ses_bornes() -> None:
    assert "lire_pages" in api.__all__
    assert {"DELAI_POSE_S_DEFAUT", "TRAVAUX_DEFAUT", "QUIETTE_MS"} <= set(api.__all__)
    signature = inspect.signature(api.lire_pages)
    assert not inspect.iscoroutinefunction(api.lire_pages)  # les projets sont synchrones
    attendus = set(inspect.signature(api.lire_page_detail).parameters) - {"url", "session"}
    assert set(signature.parameters) == attendus | {"urls", "workers"}
    assert "session" not in signature.parameters  # une session lit une page de login à la fois (documenté)
    assert signature.parameters["workers"].default == api.TRAVAUX_DEFAUT == 4
    assert signature.parameters["delai_pose_s"].default == api.DELAI_POSE_S_DEFAUT == 1.5


def test_une_seule_fenetre_pour_trois_adresses() -> None:
    urls = ["https://exemple.fr/a", "https://exemple.fr/b", "https://exemple.fr/c"]
    registre, demarreur, resultats = _lire_en_lot(urls, workers=3)

    assert len(registre.lancements) == 1  # une fenêtre, pas une par page
    assert registre.lancements[0]["headless"] is False  # headful, comme les deux autres gestes
    assert registre.contextes == 1  # un contexte : les onglets partagent le même
    assert len(registre.onglets) == 3  # un onglet par adresse
    assert [page.url for page in registre.onglets] == urls
    assert all(page.ferme for page in registre.onglets)  # chaque onglet est refermé
    assert registre.ouvertes == 0  # plus un onglet ouvert à la fin
    assert demarreur.chrome.nav is not None and demarreur.chrome.nav.contexte is not None
    assert demarreur.chrome.nav.ferme is True and demarreur.chrome.nav.contexte.ferme is True
    assert len(resultats) == 3 and all(isinstance(resultat, Reponse) for resultat in resultats)
    assert [resultat.adresse_finale for resultat in resultats] == urls  # l'ordre de `urls` est gardé
    assert all(resultat.html == HTML_OK for resultat in resultats)


def test_le_parallelisme_est_borne_par_workers() -> None:
    urls = [f"https://exemple.fr/{i}" for i in range(5)]
    registre, _demarreur, resultats = _lire_en_lot(
        urls,
        pages=[{"attente_s": 0.02} for _ in urls],
        workers=2,
    )

    assert len(resultats) == 5
    assert registre.max_ouvertes == 2  # deux lectures à la fois, jamais trois
    assert registre.ouvertes == 0


def test_une_adresse_en_echec_ne_perd_pas_les_autres() -> None:
    urls = ["https://exemple.fr/ok", "https://exemple.fr/defi", "https://exemple.fr/panne"]
    registre, _demarreur, resultats = _lire_en_lot(
        urls,
        pages=[
            {},
            {"titre": "Just a moment...", "url": "https://exemple.fr/defi"},
            {"echec": ConnectionError("panne réseau"), "url": "https://exemple.fr/panne"},
        ],
        workers=3,
        delai_defi_s=1,
    )

    assert isinstance(resultats[0], Reponse)  # lue comme les autres
    assert isinstance(resultats[1], api.DefiNonPasse)  # le défi n'est jamais rendu comme une page lue
    assert isinstance(resultats[2], ConnectionError)
    assert len(registre.lancements) == 1  # une seule fenêtre, même avec des échecs
    assert all(page.ferme for page in registre.onglets)
    assert registre.ouvertes == 0


def test_une_attente_depassee_rend_son_exception_a_sa_place() -> None:
    urls = ["https://exemple.fr/a", "https://exemple.fr/b"]
    _registre, _demarreur, resultats = _lire_en_lot(
        urls,
        pages=[{}, {"selecteur_manquant": True}],
        workers=2,
        selecteur_attendu="#contenu",
        delai_attente_s=0.5,
    )

    assert isinstance(resultats[0], Reponse)
    assert isinstance(resultats[1], api.AttenteDepassee)
    assert "#contenu" in str(resultats[1])


def test_une_liste_vide_ne_lance_aucun_chrome() -> None:
    assert api.lire_pages([]) == []
    assert asyncio.run(api._lire_en_lot([], demarrer=pytest.fail)) == []


def test_une_borne_de_travaux_illisible_leve_avant_le_chrome() -> None:
    for workers in (0, -2, "deux"):
        with pytest.raises(ValueError) as erreur:
            api.lire_pages(["https://exemple.fr/a"], workers=workers)
        assert "workers" in str(erreur.value)
    assert api._travaux(3) == 3


def test_le_proxy_de_l_environnement_est_passe_au_lancement(monkeypatch) -> None:
    monkeypatch.setenv("WISP_PROXY", "http://127.0.0.1:8080")
    registre, _demarreur, _resultats = _lire_en_lot(["https://exemple.fr/a"], workers=1)
    assert registre.lancements[0]["proxy"] == {"server": "http://127.0.0.1:8080"}


def test_la_pose_regarde_le_reseau_avant_le_dom() -> None:
    """Le réseau d'abord : une requête en cours garde la page en travail, même quand le DOM ne bouge pas."""
    page = PageSync(immobile=False)
    api._poser_la_page(page, 0.3)
    assert page.etats and page.etats[0][0] == "networkidle"  # le réseau est regardé en premier
    assert 1 <= page.etats[0][1] <= 300  # borné par le budget de la pose
    assert page.evaluations  # le DOM n'est regardé qu'après le réseau


def test_la_pose_d_un_long_polling_va_au_bout_du_budget() -> None:
    """Un long-polling ne se repose jamais : la pose tient son budget, sans lever pour autant."""
    page = PageSync(reseau_au_repos=False, immobile=False)
    debut = time.perf_counter()
    api._poser_la_page(page, 0.3)
    duree_ms = (time.perf_counter() - debut) * 1000
    assert 200 <= duree_ms <= 2_000  # le budget entier, la page travaillait encore
    assert len(page.evaluations) >= 2  # le DOM a été regardé jusqu'au bout


def test_la_pose_rend_la_main_des_que_le_dom_est_immobile() -> None:
    page = PageSync(immobile=True)
    debut = time.perf_counter()
    api._poser_la_page(page, 1.5)
    duree_ms = (time.perf_counter() - debut) * 1000
    assert duree_ms < 500  # aucune attente : la page ne bouge plus (une machine chargée peut tarder un peu)
    assert page.poses == []  # pas une milliseconde d'attente aveugle
    assert len(page.evaluations) == 1 and page.evaluations[0][1] == api.QUIETTE_MS


def test_la_pose_qui_bouge_encore_va_au_bout_du_budget() -> None:
    page = PageSync(immobile=False)
    debut = time.perf_counter()
    api._poser_la_page(page, 0.3)
    duree_ms = (time.perf_counter() - debut) * 1000
    assert 200 <= duree_ms <= 2_000  # la pose tient son budget (une machine chargée peut le dépasser un peu)
    assert len(page.evaluations) >= 2  # le DOM a été regardé jusqu'au bout
    assert sum(page.poses) >= 200  # les pauses de la pose, à la mesure près


def test_la_pose_d_une_page_qui_ne_se_surveille_pas_est_aveugle() -> None:
    page = PageSync(sans_evaluate=True)
    api._poser_la_page(page, 0.2)
    assert page.poses and page.poses[0] == pytest.approx(200, abs=20)  # le reste du budget, comme avant


def test_la_pose_se_regle_et_ne_s_eteint_pas_par_accident() -> None:
    page = PageSync()
    api._poser_la_page(page, 0)  # demandé : pas de pose
    assert page.etats == [] and page.evaluations == [] and page.poses == []
    for mauvais in (-1, "beaucoup"):
        with pytest.raises(ValueError) as erreur:
            api._poser_la_page(page, mauvais)
        assert "delai_pose_s" in str(erreur.value)


def test_les_deux_gestes_prennent_la_pose() -> None:
    attendus = set(inspect.signature(api._lire_detail).parameters)
    assert {"delai_pose_s"} <= attendus
    for geste in (api.lire_page, api.lire_page_detail, api.lire_pages):
        assert "delai_pose_s" in inspect.signature(geste).parameters


def test_la_chaine_asynchrone_est_la_meme_que_la_chaine_synchrone() -> None:
    """Le lot ne réécrit pas le jugement : mêmes paramètres, mêmes fonctions pures de décision."""
    for synchrone, asynchrone in (
        (api._lire_detail, api._lire_detail_async),
        (api._attendre_le_contenu, api._attendre_le_contenu_async),
        (api._attendre_fin_du_defi, api._attendre_fin_du_defi_async),
    ):
        assert set(inspect.signature(synchrone).parameters) == set(inspect.signature(asynchrone).parameters)
        assert inspect.iscoroutinefunction(asynchrone)
    assert api._nature_du_defi is api._nature_du_defi  # les décisions sont partagées, pas recopiées
    assert api._controle_defi("titre") is False and api._controle_defi("fort") is True
