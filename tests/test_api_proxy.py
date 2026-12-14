"""Tests du proxy injoignable (`wisp.api`) : l'erreur nomme le proxy, jamais le « Call log » de Playwright.

Aucun navigateur : une fausse page lève l'erreur que Playwright lève (`Page.goto: net::ERR_PROXY_…` suivi de
son « Call log »), une fausse page asynchrone la même. Ce que la façade doit rendre : `ProxyInjoignable`, court
et en français, qui nomme le proxy et le code ; une page qui ne répond pas, elle, garde son erreur d'origine —
la façade ne l'habille jamais en « proxy injoignable ».
"""

from __future__ import annotations

import asyncio

import pytest

from tests.test_api_lot import FauxDemarreur, Registre
from wisp import api
from wisp.parcours import Reponse

PROXY = "http://127.0.0.1:1"
CODE = "net::ERR_PROXY_CONNECTION_FAILED"
# Ce que Playwright lève vraiment : le code, l'adresse de la page, puis le « Call log » interne.
ERREUR_BRUTE = (
    f"Page.goto: {CODE} at http://127.0.0.1:1/\n"
    'Call log:\n  - navigating to "http://127.0.0.1:1/", waiting until "load"\n'
)


class ErreurPlaywright(Exception):
    """L'erreur que `page.goto` lève : la façade n'en garde que le code proxy."""


class FaussePage:
    """Un onglet dont `goto` lève l'erreur de Playwright ; `on` note les demandes (aucune ici)."""

    def __init__(self, erreur: Exception):
        self.erreur = erreur
        self.url = ""
        self.ferme = False

    def goto(self, url: str, timeout: int = 0):
        raise self.erreur

    def on(self, evenement: str, ecouteur) -> None:
        pass

    def close(self) -> None:
        self.ferme = True


class FaussePageAsync:
    """Un onglet asynchrone dont `goto` lève l'erreur de Playwright ; le reste suit `FaussePage`."""

    def __init__(self, erreur: Exception):
        self.erreur = erreur
        self.url = ""
        self.ferme = False

    async def goto(self, url: str, timeout: int = 0):
        raise self.erreur

    def on(self, evenement: str, ecouteur) -> None:
        pass

    async def close(self) -> None:
        self.ferme = True


def test_un_proxy_injoignable_leve_une_erreur_courte_qui_le_nomme() -> None:
    page = FaussePage(ErreurPlaywright(ERREUR_BRUTE))

    with pytest.raises(api.ProxyInjoignable) as erreur:
        api._lire_detail(page, "http://127.0.0.1:1/", 5, False, proxy=PROXY)

    assert str(erreur.value) == f"proxy {PROXY} joint impossible ({CODE})"
    assert "Call log" not in str(erreur.value) and "at http" not in str(erreur.value)
    assert isinstance(erreur.value, RuntimeError)  # un projet qui attrapait RuntimeError le fait encore
    assert erreur.value.__cause__ is page.erreur  # l'erreur d'origine reste dans la trace


def test_la_version_asynchrone_traduit_de_la_meme_facon() -> None:
    page = FaussePageAsync(ErreurPlaywright(ERREUR_BRUTE))

    with pytest.raises(api.ProxyInjoignable) as erreur:
        asyncio.run(api._lire_detail_async(page, "http://127.0.0.1:1/", 5, False, proxy=PROXY))

    assert str(erreur.value) == f"proxy {PROXY} joint impossible ({CODE})"
    assert "Call log" not in str(erreur.value)


def test_sans_proxy_connu_le_message_le_dit_sans_inventer_d_adresse() -> None:
    page = FaussePage(ErreurPlaywright(ERREUR_BRUTE))

    with pytest.raises(api.ProxyInjoignable) as erreur:
        api._lire_detail(page, "http://127.0.0.1:1/", 5, False)

    assert str(erreur.value) == f"proxy joint impossible ({CODE})"


def test_un_echec_de_page_n_est_pas_un_proxy_injoignable() -> None:
    """Une page qui ne répond pas garde son erreur : la façade ne l'habille pas en « proxy injoignable »."""
    panne = ErreurPlaywright("Page.goto: net::ERR_NAME_NOT_RESOLVED at https://exemple.fr/\nCall log:\n…")
    page = FaussePage(panne)

    with pytest.raises(ErreurPlaywright) as erreur:
        api._lire_detail(page, "https://exemple.fr/", 5, False, proxy=PROXY)

    assert erreur.value is panne
    assert not isinstance(erreur.value, api.ProxyInjoignable)


def test_le_lot_rend_le_proxy_injoignable_a_sa_place() -> None:
    urls = ["https://exemple.fr/a", "https://exemple.fr/b"]
    registre = Registre()
    demarreur = FauxDemarreur(registre, [{}, {"echec": ErreurPlaywright(ERREUR_BRUTE)}])

    resultats = asyncio.run(api._lire_en_lot(urls, demarrer=demarreur, workers=1, proxy=PROXY))

    assert isinstance(resultats[0], Reponse)  # l'autre adresse est lue quand même
    assert isinstance(resultats[1], api.ProxyInjoignable)
    assert str(resultats[1]) == f"proxy {PROXY} joint impossible ({CODE})"
    assert registre.ouvertes == 0  # rien n'est laissé ouvert


def test_le_proxy_de_la_session_est_nomme(monkeypatch, tmp_path) -> None:
    """La session lit avec le proxy de son profil : c'est lui que l'erreur nomme."""
    captures: dict[str, object] = {}

    class SessionOuverte:
        class Contexte:
            def new_page(self):
                return FaussePage(ErreurPlaywright(ERREUR_BRUTE))

        contexte = Contexte()

    def faux_detail(page, url, delai_defi_s, rendu, **options):
        captures.update(options)
        return Reponse(200, url, "", 0.0)

    monkeypatch.setattr(api.sessions, "dossier_session", lambda nom: tmp_path)
    monkeypatch.setattr(api.sessions, "lire_notes", lambda dossier: {"proxy": PROXY})
    monkeypatch.setattr(api.sessions, "verifier_ou_noter_site", lambda dossier, hote: None)
    monkeypatch.setattr(api.sessions, "session_ouverte", lambda nom: SessionOuverte())
    monkeypatch.setattr(api, "_lire_detail", faux_detail)

    api._lire_en_session("site", "https://exemple.fr/", None, "chrome", 5, False)

    assert captures["proxy"] == PROXY


def test_l_erreur_est_exposee_avec_les_autres() -> None:
    assert {"ProxyInjoignable", "DefiNonPasse", "AttenteDepassee"} <= set(api.__all__)
