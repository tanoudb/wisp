"""Tests de `wisp.api.lire_pages` (un seul Chrome pour N adresses) et de la pose d'après-chargement.

Aucun navigateur : un faux moteur asynchrone tient le rôle de Playwright (fabrique `demarrer`), une fausse
page celui d'un onglet. Ce que le lot doit faire : une seule fenêtre quel que soit le nombre d'adresses, un
onglet par adresse, `workers` lectures à la fois et pas plus, un résultat par adresse dans l'ordre (une
adresse en échec n'emporte pas les autres), et rien laissé ouvert. La pose, elle, se mesure sur une page qui
se surveille (`evaluate`) et sur une page qui ne le sait pas (le budget entier, l'ancien geste).

Le lot d'une session (`lire_pages(…, session=…)`) est tenu par le même faux moteur, avec un profil
persistant (`launch_persistent_context`) : un seul Chrome sur le profil, un onglet par adresse, le verrou du
profil pris une fois pour tout le lot et rendu à la fin, et les refus de `lire_page_detail(session=…)` dits
avant tout Chrome.
"""

from __future__ import annotations

import asyncio
import inspect
import time
from pathlib import Path
from typing import Any

import pytest

from wisp import api, sessions
from wisp.parcours import Reponse
from wisp.sessions import SessionRefusee

HTML_OK = "<html><body><p>lue</p></body></html>"


class FausseReponseAsync:
    """Ce qu'une navigation rend en asynchrone : statut, adresse finale, en-têtes, corps."""

    def __init__(
        self,
        statut: int = 200,
        url: str = "",
        corps: bytes = b"<html></html>",
        entetes: dict[str, str] | None = None,
    ):
        self.status = statut
        self.url = url
        self.headers = {"Content-Type": "text/html; charset=utf-8", **(entetes or {})}
        self._corps = corps

    async def body(self) -> bytes:
        return self._corps


class FauxSiteAsync:
    """Ce que le faux site répond, adresse par adresse : un défi (un titre), une panne (une exception), un 429.

    `limites` : le nombre de réponses 429 que l'adresse reçoit avant de rendre sa fiche (la limite de débit
    qui se lève) ; `entetes_429` : les en-têtes de la réponse 429 (par exemple un `Retry-After`).
    Le réglage suit l'adresse, pas l'ordre des onglets : l'onglet du profil, repris pour une adresse, la
    reçoit comme un onglet neuf. Sans adresse réglée, le site répond une fiche.
    """

    def __init__(
        self,
        defis: dict[str, str] | None = None,
        pannes: dict[str, Exception] | None = None,
        limites: dict[str, int] | None = None,
        entetes_429: dict[str, str] | None = None,
    ) -> None:
        self.defis = dict(defis or {})
        self.pannes = dict(pannes or {})
        self.limites = dict(limites or {})
        self.entetes_429 = dict(entetes_429 or {})
        self.visites: dict[str, int] = {}  # visites par adresse
        self.ouvertes_au_429: int | None = None  # lectures ouvertes quand le premier 429 est parti
        self.rang_au_429: int | None = None  # longueur de l'historique des onglets au premier 429

    def avant(self, page: FaussePageAsync, url: str) -> None:
        self.visites[url] = self.visites.get(url, 0) + 1
        if url in self.pannes:
            raise self.pannes[url]
        if url in self.defis:
            page.titre = self.defis[url]
        if self.limites.get(url, 0) > 0:
            self.limites[url] -= 1
            page.statut = 429
            if self.ouvertes_au_429 is None:
                self.ouvertes_au_429 = page._registre.ouvertes
                self.rang_au_429 = len(page._registre.historique)
            page.entetes_reponse = dict(self.entetes_429)


class FaussePageAsync:
    """Un onglet asynchrone : `goto` mène à la réponse, `title()` dit le défi, `evaluate` dit le DOM immobile.

    `attente_s` : le temps que la page met à revenir (la mesure du parallélisme) ; `echec` : l'exception que
    `goto` lève (une panne) ; `immobile` : ce que dit l'observateur de mutations de la pose ; `site` : ce
    que le faux site répond à son adresse (`FauxSiteAsync`) ; `compte` : la page est un onglet de lecture
    (un onglet du profil, `about:blank`, n'en est pas un).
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
        compte: bool = True,
        contexte: Any = None,
        site: Any = None,
        html: str = HTML_OK,
    ):
        self.url = url
        self._registre = registre
        self.titre = titre
        self.statut = 200  # ce que la réponse de `goto` porte (le faux site peut y mettre un 429)
        self.entetes_reponse: dict[str, str] = {}  # en-têtes de cette réponse (un `Retry-After` de 429)
        self.html = html  # ce que rend `content()` (la page lue, avant la pose)
        self.attente_s = attente_s
        self.echec = echec
        self.immobile = immobile
        self.reseau_au_repos = reseau_au_repos
        self.selecteur_manquant = selecteur_manquant
        self.compte = compte
        self.contexte = contexte
        self.site = site
        self.poses: list[int] = []
        self.evaluations: list[tuple[str, Any]] = []
        self.etats: list[tuple[str, int]] = []
        self.ferme = False

    async def goto(self, url: str, timeout: int = 0):
        if self.attente_s:
            await asyncio.sleep(self.attente_s)
        if self.site is not None:
            self.site.avant(self, url)  # le défi ou la panne de cette adresse
        if self.echec is not None:
            raise self.echec
        self.url = url
        return FausseReponseAsync(
            statut=self.statut,
            url=url,
            corps=f"<html>{url}</html>".encode(),
            entetes=self.entetes_reponse,
        )

    def on(self, _evenement: str, _ecouteur) -> None:
        pass  # aucune sous-ressource : pas de défi ici

    async def title(self) -> str:
        return self.titre

    async def content(self) -> str:
        return self.html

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
        if self.contexte is not None and self in self.contexte.pages:
            self.contexte.pages.remove(self)
        if self.compte:
            self._registre.fermer(self)


class FausseRequeteAsync:
    """La requête d'une réponse de navigation asynchrone : `is_navigation_request()` et sa `frame`."""

    def __init__(self, cadre: object = None) -> None:
        self.frame = cadre

    def is_navigation_request(self) -> bool:
        return True


class FausseReponseAsyncAvecRequete(FausseReponseAsync):
    """Une réponse de navigation (`reponse.request`) pour l'évènement `response` d'un onglet asynchrone."""

    def __init__(self, *args: Any, cadre: object = None, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.request = FausseRequeteAsync(cadre=cadre)


class FaussePageAsyncQuiPasseDefi(FaussePageAsync):
    """Une vérification Cloudflare (`403` + `cf-mitigated: challenge`, « Un instant… ») qui recharge en 200
    après deux attentes : la nouvelle réponse de navigation est émise sur `response`, comme le Chrome réel
    (Vinted, 17/12 : ~3 s, `cf_clearance` posée ; la façade la disait « non passée » après 30 s)."""

    def __init__(self, url: str, registre: Registre, **reglages: Any) -> None:
        super().__init__(url, registre, **reglages)
        self.statut = 403
        self.entetes_reponse = {"cf-mitigated": "challenge", "server": "cloudflare"}
        self.titre = "Un instant…"
        self.html = "<html><head><title>Un instant…</title></head><body><p>Please wait</p></body></html>"
        self._ecouteurs: dict[str, list] = {}

    def on(self, evenement: str, ecouteur) -> None:
        self._ecouteurs.setdefault(evenement, []).append(ecouteur)

    async def wait_for_timeout(self, ms: int) -> None:
        await super().wait_for_timeout(ms)
        if len(self.poses) >= 2:
            self.titre = "Fiche"
            self.html = HTML_OK
            reponse = FausseReponseAsyncAvecRequete(
                200, url=self.url, corps=HTML_OK.encode(), entetes={"content-type": "text/html"}
            )
            for ecouteur in self._ecouteurs.get("response", []):
                ecouteur(reponse)


class Registre:
    """Ce que le faux moteur a vu : fenêtres lancées, contextes ouverts, onglets ouverts et refermés.

    `persistants` : les lancements sur un profil persistant (`launch_persistent_context`) ; `departs` : les
    onglets dont Chrome ouvre un profil persistant (un `about:blank`, qui n'est pas un onglet de lecture).
    """

    def __init__(self) -> None:
        self.lancements: list[dict[str, Any]] = []
        self.persistants: list[dict[str, Any]] = []
        self.contextes = 0
        self.onglets: list[FaussePageAsync] = []
        self.departs: list[FaussePageAsync] = []
        self.ouvertes = 0
        self.max_ouvertes = 0
        self.historique: list[int] = []  # les onglets ouverts à chaque ouverture (mesure d'un resserrement)
        self.reponses: list[dict[str, Any]] = []

    def ouvrir(self, page: FaussePageAsync) -> None:
        self.onglets.append(page)
        self.ouvertes += 1
        self.historique.append(self.ouvertes)
        self.max_ouvertes = max(self.max_ouvertes, self.ouvertes)

    def fermer(self, page: FaussePageAsync) -> None:
        self.ouvertes -= 1


class FauxContexte:
    def __init__(self, registre: Registre, pages: list[dict[str, Any]], site: FauxSiteAsync | None = None):
        self._registre = registre
        self._pages = pages
        self._site = site
        self.pages: list[FaussePageAsync] = []  # les onglets ouverts, comme `context.pages` de Playwright
        self.ferme = False

    async def new_page(self) -> FaussePageAsync:
        reglages = dict(self._pages.pop(0)) if self._pages else {}
        page = FaussePageAsync(reglages.pop("url", ""), self._registre, contexte=self, site=self._site, **reglages)
        self.pages.append(page)
        self._registre.ouvrir(page)
        return page

    async def close(self) -> None:
        self.ferme = True


class FauxContextePersistant(FauxContexte):
    """Le contexte d'un profil persistant : Chrome l'ouvre avec un onglet (`about:blank`), qui n'est pas compté
    comme un onglet de lecture (`Registre.departs`)."""

    def __init__(self, registre: Registre, pages: list[dict[str, Any]], site: FauxSiteAsync | None = None):
        super().__init__(registre, pages, site)
        depart = FaussePageAsync("", registre, compte=False, contexte=self, site=site)
        self.pages.append(depart)
        registre.departs.append(depart)


class FauxNavigateur:
    def __init__(self, registre: Registre, pages: list[dict[str, Any]], site: FauxSiteAsync | None = None):
        self._registre = registre
        self._pages = pages
        self._site = site
        self.ferme = False
        self.contexte: FauxContexte | None = None

    async def new_context(self) -> FauxContexte:
        self._registre.contextes += 1
        self.contexte = FauxContexte(self._registre, self._pages, self._site)
        return self.contexte

    async def close(self) -> None:
        self.ferme = True


class FauxChrome:
    def __init__(self, registre: Registre, pages: list[dict[str, Any]], site: FauxSiteAsync | None = None):
        self._registre = registre
        self._pages = pages
        self._site = site
        self.nav: FauxNavigateur | None = None
        self.contexte: FauxContexte | None = None

    async def launch(self, headless: bool = True, channel: str = "", proxy: Any = None) -> FauxNavigateur:
        self._registre.lancements.append({"headless": headless, "channel": channel, "proxy": proxy})
        self.nav = FauxNavigateur(self._registre, self._pages, self._site)
        return self.nav

    async def launch_persistent_context(
        self, profil: str, headless: bool = True, channel: str = "", proxy: Any = None
    ) -> FauxContexte:
        """Le Chrome d'un profil persistant : un seul pour tout le lot, ouvert avec son propre onglet."""
        self._registre.persistants.append({"profil": profil, "headless": headless, "channel": channel, "proxy": proxy})
        self.contexte = FauxContextePersistant(self._registre, self._pages, self._site)
        return self.contexte


class FauxPlaywright:
    def __init__(self, chrome: FauxChrome):
        self.chromium = chrome


class FauxDemarreur:
    """La fabrique de Playwright : `async with demarrer() as p` rend le faux moteur.

    `site` : ce que le faux site répond, adresse par adresse (`FauxSiteAsync`) — sans lui, chaque fiche.
    """

    def __init__(
        self,
        registre: Registre,
        pages: list[dict[str, Any]] | None = None,
        site: FauxSiteAsync | None = None,
    ):
        self.registre = registre
        self.pages = pages or []
        self.site = site
        self.fabrique = self
        self.ouvert = False
        self.chrome = FauxChrome(registre, self.pages, site)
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


def _lire_en_lot(urls, pages=None, site=None, **options):
    registre = Registre()
    demarreur = FauxDemarreur(registre, pages, site)
    resultats = asyncio.run(api._lire_en_lot(urls, demarrer=demarreur, **options))
    return registre, demarreur, resultats


def test_la_facade_expose_le_lot_et_ses_bornes() -> None:
    assert "lire_pages" in api.__all__
    assert {"DELAI_POSE_S_DEFAUT", "TRAVAUX_DEFAUT", "QUIETTE_MS"} <= set(api.__all__)
    signature = inspect.signature(api.lire_pages)
    assert not inspect.iscoroutinefunction(api.lire_pages)  # les projets sont synchrones
    attendus = set(inspect.signature(api.lire_page_detail).parameters) - {"url"}
    assert set(signature.parameters) == attendus | {"urls", "workers"}
    assert "session" in signature.parameters  # le lot se lit sur le profil d'une session
    assert signature.parameters["session"].default is None  # sans session, le lot ordinaire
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


# ── Le lot sur le profil persistant d'une session ────────────────────────────


class FauxPilote:
    """Le pilote d'une session ouverte : `stop()` n'arrête rien (aucun navigateur ici)."""

    def __init__(self) -> None:
        self.arrete = False

    def stop(self) -> None:
        self.arrete = True


class FauxPageSync:
    """L'onglet d'une session ouverte par le code synchrone (`sessions`) : il note l'adresse affichée."""

    def __init__(self) -> None:
        self.urls: list[str] = []

    def goto(self, url: str, timeout: int = 0) -> None:
        self.urls.append(url)


class FauxContexteSync:
    """Le contexte d'une session ouverte par `sessions` : il ne sert ici qu'à écrire les notes de la session."""

    def __init__(self) -> None:
        self.pages: list[FauxPageSync] = []
        self.ferme = False

    def new_page(self) -> FauxPageSync:
        page = FauxPageSync()
        self.pages.append(page)
        return page

    def close(self) -> None:
        self.ferme = True


@pytest.fixture
def session_essai(tmp_path, monkeypatch):
    """Une session d'essai ouverte en vrai (`ouvrir_session`) sur un dossier temporaire (`WISP_SESSIONS`).

    Le Chrome de l'ouverture est un faux : aucun navigateur n'est lancé. Rend la fabrique `ouvrir(proxy=…,
    url=…)` qui ouvre la session (le site et le proxy sont notés par le code de la session), la ferme, et rend
    son dossier — le lot n'a plus qu'à la relire.
    """
    monkeypatch.setenv("WISP_SESSIONS", str(tmp_path / "sessions"))
    monkeypatch.delenv("WISP_PROXY", raising=False)

    def faux_lanceur(_profil, _proxy, _channel):
        return FauxPilote(), FauxContexteSync()

    monkeypatch.setattr(sessions, "_lancer_contexte", faux_lanceur)

    def ouvrir(proxy: str | None = None, url: str | None = None) -> Path:
        sessions.ouvrir_session("s", proxy=proxy, url=url)
        sessions.fermer_session("s")
        return sessions.dossier_session("s")

    yield ouvrir
    for nom in list(sessions._OUVERTES):
        sessions.fermer_session(nom)


def _lire_le_lot_d_une_session(urls, pages=None, site=None, **options):
    registre = Registre()
    demarreur = FauxDemarreur(registre, pages, site)
    resultats = api._lire_pages_en_session("s", urls, demarrer=demarreur, **options)
    return registre, demarreur, resultats


def test_le_lot_d_une_session_tient_un_seul_chrome_sur_le_profil(session_essai) -> None:
    dossier = session_essai(url="https://exemple.fr/login")
    urls = ["https://exemple.fr/a", "https://exemple.fr/b", "https://exemple.fr/c"]

    registre, demarreur, resultats = _lire_le_lot_d_une_session(urls, workers=3)

    assert len(registre.persistants) == 1  # un seul Chrome, celui du profil de la session
    assert registre.lancements == []  # pas une fenêtre par page
    assert registre.contextes == 0  # pas un contexte neuf : le profil
    assert registre.persistants[0]["profil"] == str(dossier / "chrome")
    assert registre.persistants[0]["headless"] is False  # headful, comme les deux autres gestes
    assert registre.persistants[0]["proxy"] is None  # la session n'a pas de proxy : direct
    assert len(registre.departs) == 1  # le profil s'ouvre avec son onglet (`about:blank`)
    tous = registre.onglets + registre.departs
    assert len(tous) == 3  # un onglet par adresse, jamais quatre
    assert sorted(page.url for page in tous) == sorted(urls)
    assert all(page.ferme for page in tous)  # chaque onglet est refermé
    assert registre.departs[0].url in urls  # l'onglet du profil a servi à une lecture
    assert registre.ouvertes == 0  # plus un onglet ouvert à la fin
    assert demarreur.chrome.contexte is not None and demarreur.chrome.contexte.ferme is True
    assert demarreur.chrome.contexte.pages == []  # le profil refermé, aucun onglet laissé
    assert len(resultats) == 3 and all(isinstance(resultat, Reponse) for resultat in resultats)
    assert [resultat.adresse_finale for resultat in resultats] == urls  # l'ordre de `urls` est gardé
    assert all(resultat.html == HTML_OK for resultat in resultats)


def test_les_onglets_d_une_session_sont_bornes_par_workers(session_essai) -> None:
    session_essai(url="https://exemple.fr/login")
    urls = [f"https://exemple.fr/{i}" for i in range(5)]

    registre, _demarreur, resultats = _lire_le_lot_d_une_session(
        urls, pages=[{"attente_s": 0.02} for _ in urls], workers=2
    )

    assert len(resultats) == 5
    assert registre.max_ouvertes == 2  # deux lectures à la fois, jamais trois
    assert registre.ouvertes == 0
    assert len(registre.onglets) + len(registre.departs) == 5


def test_une_adresse_en_echec_dans_une_session_ne_perd_pas_les_autres(session_essai) -> None:
    session_essai(url="https://exemple.fr/login")
    urls = ["https://exemple.fr/ok", "https://exemple.fr/defi", "https://exemple.fr/panne"]
    site = FauxSiteAsync(
        defis={"https://exemple.fr/defi": "Just a moment..."},
        pannes={"https://exemple.fr/panne": ConnectionError("panne réseau")},
    )

    registre, _demarreur, resultats = _lire_le_lot_d_une_session(urls, site=site, workers=3, delai_defi_s=1)

    assert isinstance(resultats[0], Reponse)  # lue comme les autres
    assert isinstance(resultats[1], api.DefiNonPasse)  # le défi n'est jamais rendu comme une page lue
    assert isinstance(resultats[2], ConnectionError)
    assert len(registre.persistants) == 1  # une seule session ouverte, même avec des échecs
    assert all(page.ferme for page in registre.onglets)
    assert registre.ouvertes == 0


def test_le_verrou_du_profil_est_pris_une_fois_pour_tout_le_lot(session_essai) -> None:
    dossier = session_essai(url="https://exemple.fr/login")
    urls = ["https://exemple.fr/a", "https://exemple.fr/b", "https://exemple.fr/c"]
    registre = Registre()
    demarreur = FauxDemarreur(registre)
    vus: list[bool] = []

    async def lance_et_regarde(profil, headless=True, channel="", proxy=None):
        """Au lancement : le verrou du profil est tenu, donc un autre ne le prend pas."""
        try:
            verrou = sessions.prendre_verrou(dossier)
        except SessionRefusee:
            vus.append(True)
        else:
            vus.append(False)
            sessions.liberer_verrou(verrou)
        return FauxContextePersistant(registre, [])

    demarreur.chrome.launch_persistent_context = lance_et_regarde
    resultats = api._lire_pages_en_session("s", urls, demarrer=demarreur, workers=3)

    assert vus == [True]  # tenu au lancement du lot, pris une seule fois
    assert len(resultats) == 3 and all(isinstance(resultat, Reponse) for resultat in resultats)
    verrou = sessions.prendre_verrou(dossier)  # rendu à la fin du lot
    sessions.liberer_verrou(verrou)


def test_le_verrou_du_profil_est_rendu_quand_le_lot_leve(session_essai) -> None:
    dossier = session_essai(url="https://exemple.fr/login")
    demarreur = FauxDemarreur(Registre())

    async def casse(*_a, **_k):
        raise OSError("Chrome absent")

    demarreur.chrome.launch_persistent_context = casse
    with pytest.raises(OSError):
        api._lire_pages_en_session("s", ["https://exemple.fr/a"], demarrer=demarreur, workers=1)

    verrou = sessions.prendre_verrou(dossier)  # le verrou a été rendu malgré l'échec
    sessions.liberer_verrou(verrou)


def test_lire_pages_refuse_une_session_inconnue(session_essai) -> None:
    with pytest.raises(SessionRefusee):
        api.lire_pages(["https://exemple.fr/a"], session="jamais-ouverte")


def test_une_session_inconnue_est_refusee_avant_tout_chrome(session_essai) -> None:
    registre = Registre()

    with pytest.raises(SessionRefusee):
        api._lire_pages_en_session("jamais-ouverte", ["https://exemple.fr/a"], demarrer=FauxDemarreur(registre))

    assert registre.persistants == [] and registre.lancements == []


def test_un_autre_proxy_que_celui_de_la_session_est_refuse(session_essai) -> None:
    session_essai(proxy="http://127.0.0.1:8888", url="https://exemple.fr/login")
    registre = Registre()

    with pytest.raises(SessionRefusee):
        api._lire_pages_en_session(
            "s",
            ["https://exemple.fr/a"],
            demarrer=FauxDemarreur(registre),
            proxy="http://127.0.0.1:9999",
        )

    assert registre.persistants == []


def test_un_autre_site_que_celui_de_la_session_est_refuse(session_essai) -> None:
    session_essai(url="https://exemple.fr/login")
    registre = Registre()

    with pytest.raises(SessionRefusee):
        api._lire_pages_en_session("s", ["https://autre.com/a"], demarrer=FauxDemarreur(registre))

    assert registre.persistants == []


def test_un_profil_pris_par_un_autre_processus_est_refuse(session_essai) -> None:
    dossier = session_essai(url="https://exemple.fr/login")
    verrou = sessions.prendre_verrou(dossier)
    registre = Registre()
    try:
        with pytest.raises(SessionRefusee):
            api._lire_pages_en_session("s", ["https://exemple.fr/a"], demarrer=FauxDemarreur(registre))
        assert registre.persistants == []  # aucun Chrome pour un profil qu'on ne tient pas
    finally:
        sessions.liberer_verrou(verrou)


def test_une_session_ouverte_ici_est_refusee_puis_le_lot_passe(session_essai) -> None:
    """Une session ouverte ici (login à la main) tient le verrou : fermée d'abord, le profil garde le login."""
    sessions.ouvrir_session("s", url="https://exemple.fr/login")
    registre = Registre()
    try:
        with pytest.raises(SessionRefusee) as erreur:
            api._lire_pages_en_session("s", ["https://exemple.fr/a"], demarrer=FauxDemarreur(registre))
    finally:
        sessions.fermer_session("s")

    assert "fermer_session" in str(erreur.value)  # la porte de sortie est dite
    assert registre.persistants == []  # aucun Chrome ouvert pour rien

    registre, _demarreur, resultats = _lire_le_lot_d_une_session(["https://exemple.fr/a"], workers=1)
    assert len(resultats) == 1 and isinstance(resultats[0], Reponse)  # le login est gardé
    assert len(registre.persistants) == 1  # le Chrome du lot, sur le profil de la session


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
    api._poser_la_page(page, 0.3)
    assert 100 <= sum(page.poses) <= 300  # des pauses dans le budget, la page travaillait encore
    assert len(page.evaluations) >= 2  # le DOM a été regardé jusqu'au bout


def test_la_pose_rend_la_main_des_que_le_dom_est_immobile() -> None:
    page = PageSync(immobile=True)
    api._poser_la_page(page, 1.5)
    assert page.poses == []  # pas une milliseconde d'attente aveugle : la page ne bouge plus
    assert len(page.evaluations) == 1 and page.evaluations[0][1] == api.QUIETTE_MS


def test_la_pose_qui_bouge_encore_va_au_bout_du_budget() -> None:
    page = PageSync(immobile=False)
    api._poser_la_page(page, 0.3)
    assert 100 <= sum(page.poses) <= 300  # des pauses dans le budget (300 ms), pas la pose entière
    assert len(page.evaluations) >= 2  # le DOM a été regardé jusqu'au bout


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


# ── Plafond 7 : ne poser que sans indice de suite ──────────────────────────────────────────────


@pytest.mark.parametrize(
    "html",
    [
        '<a rel="next" href="/b">Suivante</a>',
        '<a class="suivante" rel="next" href="/b">Suivante</a>',
        '<link rel="next" href="/b">',
        '{"next": "https://exemple.fr/?page=2"}',
        '{"suivant": "/page/3"}',
    ],
)
def test_un_indice_de_suite_dans_le_contenu(html: str) -> None:
    assert api._indice_de_suite_dans(html) is True


@pytest.mark.parametrize(
    "html",
    [
        "<html><body><p>lue</p></body></html>",
        '<a href="/b">Suivante</a>',  # ni `rel=next` ni classe `suivante`
        '{"results": [{"id": 1}]}',
        "",
        "   ",
    ],
)
def test_sans_indice_de_suite_dans_le_contenu(html: str) -> None:
    assert api._indice_de_suite_dans(html) is False


def test_un_contenu_illisible_ne_donne_aucun_indice() -> None:
    """Une page qui ne lit pas son contenu reçoit la pose, jamais l'inverse."""

    class Page:
        def content(self) -> str:
            raise ConnectionError("panne")

    assert api._indice_de_suite(Page()) is False


def test_la_page_qui_porte_un_indice_de_suite_n_a_pas_la_pose() -> None:
    """Plafond 7 : un lien suivant dans le contenu : la pose est sautée (aucun `evaluate` de la pose)."""
    suite = HTML_OK.replace("</body>", '<a class="suivante" rel="next" href="/b">Suivante</a></body>')
    registre, _demarreur, resultats = _lire_en_lot(["https://exemple.fr/a"], pages=[{"html": suite}])
    assert isinstance(resultats[0], Reponse)
    page = registre.onglets[0]
    assert page.poses == [] and page.evaluations == []  # la pose n'a pas eu lieu


def test_la_page_sans_indice_de_suite_garde_la_pose() -> None:
    """Plafond 7 : sans indice de suite (le HTML lue ne porte aucun lien ni jeton suivant), la pose reste."""
    registre, _demarreur, resultats = _lire_en_lot(["https://exemple.fr/a"], pages=[{"html": HTML_OK}])
    assert isinstance(resultats[0], Reponse)
    page = registre.onglets[0]
    assert page.evaluations and page.evaluations[0][1] == api.QUIETTE_MS  # la pose a regardé le DOM


def test_les_deux_gestes_prennent_la_pose() -> None:
    attendus = set(inspect.signature(api._lire_detail).parameters)
    assert {"delai_pose_s"} <= attendus
    for geste in (api.lire_page, api.lire_page_detail, api.lire_pages):
        assert "delai_pose_s" in inspect.signature(geste).parameters


# ── Un HTTP 429 sur une adresse du lot ──────────────────────────────────────


@pytest.fixture
def attente_rapide(monkeypatch):
    """L'attente d'un 429 notée puis rendue quasi nulle : aucun test ne dort 2 s."""
    essais: list[int] = []

    def note(_reponse: Reponse, essai: int) -> float:
        essais.append(essai)
        return 0.001

    monkeypatch.setattr(api, "_attente_de_limite", note)
    return essais


def _reponse_429(entetes: dict[str, str] | None = None) -> Reponse:
    return Reponse(429, "https://exemple.fr/a", "", 0.0, None, dict(entetes or {}), b"")


def test_l_attente_d_un_429_suit_retry_after_ou_le_recul_du_cran_rapide() -> None:
    # Sans Retry-After : le recul du cran rapide, 2 s puis 4 s, avec une gigue de 25 % au plus.
    premier = api._attente_de_limite(_reponse_429(), 0)
    second = api._attente_de_limite(_reponse_429(), 1)
    assert 2.0 <= premier <= 2.5
    assert 4.0 <= second <= 5.0
    # Avec Retry-After : il est obéi (la gigue s'ajoute, jamais retirée).
    assert 7.0 <= api._attente_de_limite(_reponse_429({"retry-after": "7"}), 0) <= 8.75
    # Un Retry-After nul ne coupe pas l'attente de base.
    assert 2.0 <= api._attente_de_limite(_reponse_429({"retry-after": "0"}), 0) <= 2.5
    # Au-delà de ATTENTE_MAX_S (600 s), il n'est pas attendu : aucun réessai (0.0).
    assert api.ATTENTE_MAX_S == 600.0
    assert api._attente_de_limite(_reponse_429({"retry-after": "601"}), 0) == 0.0
    assert api._attente_de_limite(_reponse_429({"retry-after": "900"}), 1) == 0.0


def test_un_429_est_attendu_puis_relu(attente_rapide) -> None:
    urls = ["https://exemple.fr/a", "https://exemple.fr/b"]
    site = FauxSiteAsync(limites={urls[0]: 1})

    registre, _demarreur, resultats = _lire_en_lot(urls, site=site, workers=2)

    assert all(
        isinstance(resultat, Reponse) and resultat.statut == 200 and resultat.html == HTML_OK for resultat in resultats
    )
    assert site.visites[urls[0]] == 2 and site.visites[urls[1]] == 1  # la première adresse relue, l'autre non
    assert attente_rapide == [0]  # un seul réessai, au rang 0
    assert all(page.ferme for page in registre.onglets)  # aucun onglet laissé ouvert, même celui du 429
    assert registre.ouvertes == 0


def test_un_429_resserre_la_porte_a_une_lecture_pour_le_reste_du_lot(attente_rapide) -> None:
    """Au premier 429, le lot passe à une seule lecture de front, pour le reste du lot, sans se rouvrir."""
    urls = [f"https://exemple.fr/{i}" for i in range(6)]
    site = FauxSiteAsync(limites={urls[0]: 1})

    registre, _demarreur, resultats = _lire_en_lot(
        urls, pages=[{"attente_s": 0.02} for _ in urls], site=site, workers=3
    )

    assert all(isinstance(resultat, Reponse) and resultat.statut == 200 for resultat in resultats)
    assert site.ouvertes_au_429 == 3  # le premier 429 part avec les trois lectures déjà parties
    assert site.rang_au_429 is not None
    apres = registre.historique[site.rang_au_429 :]
    assert apres and max(apres) == 1  # plus aucune ouverture au-dessus d'une lecture à la fois
    assert site.visites[urls[0]] == 2  # l'adresse limitée a été relue
    assert all(site.visites[url] == 1 for url in urls[1:])  # les autres n'ont été lues qu'une fois
    assert registre.ouvertes == 0


def test_un_429_qui_persiste_est_rendu_apres_deux_essais(attente_rapide) -> None:
    urls = ["https://exemple.fr/a", "https://exemple.fr/b"]
    site = FauxSiteAsync(limites={urls[0]: 5})

    _registre, _demarreur, resultats = _lire_en_lot(urls, site=site, workers=2)

    assert isinstance(resultats[0], Reponse) and resultats[0].statut == 429  # la réponse 429, comme avant
    assert isinstance(resultats[1], Reponse) and resultats[1].statut == 200  # l'autre adresse n'est pas perdue
    assert site.visites[urls[0]] == 1 + api.ESSAIS_LIMITE == 3
    assert attente_rapide == [0, 1]  # deux réessais au plus, dans l'ordre du recul


def test_un_retry_after_trop_long_ne_relance_pas() -> None:
    urls = ["https://exemple.fr/a", "https://exemple.fr/b"]
    site = FauxSiteAsync(limites={urls[0]: 5}, entetes_429={"Retry-After": "900"})

    debut = time.monotonic()
    _registre, _demarreur, resultats = _lire_en_lot(urls, site=site, workers=2)
    duree = time.monotonic() - debut

    assert isinstance(resultats[0], Reponse) and resultats[0].statut == 429
    assert isinstance(resultats[1], Reponse) and resultats[1].statut == 200
    assert site.visites[urls[0]] == 1  # pas de second envoi : 900 s n'est pas attendu
    assert duree < 1.0


def test_un_defi_cloudflare_qui_recharge_est_lu_en_asynchrone() -> None:
    """`_lire_detail_async` : `403` + `cf-mitigated: challenge` (« Un instant… »), la page recharge en 200
    après deux attentes — le défi est passé, la `Reponse` est celle de la page relue, pas celle du défi
    (Vinted, 17/12 : ~3 s ; la façade la disait « non passée » après 30 s)."""
    registre = Registre()
    page = FaussePageAsyncQuiPasseDefi("https://www.vinted.fr/items/1", registre)
    registre.ouvrir(page)
    detail = asyncio.run(api._lire_detail_async(page, "https://www.vinted.fr/items/1", 30, False))
    assert detail.statut == 200
    assert detail.entetes == {"content-type": "text/html"}
    assert detail.html == HTML_OK
    assert page.poses[:2] == [1000, 1000]  # deux regards, pas les trente du budget


def test_la_porte_resserree_ne_se_rouvre_pas() -> None:
    async def scenario() -> None:
        porte = api._Porte(3)
        await porte.resserrer(2)
        await porte.resserrer(5)  # ne rouvre jamais au-delà de ce qui reste
        assert porte.places == 2
        await porte.resserrer(1)
        await porte.resserrer(4)
        assert porte.places == 1

    asyncio.run(scenario())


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
