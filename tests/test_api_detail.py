"""Tests de `wisp.api.lire_page_detail` : de quoi décider, pas seulement de quoi parser.

Aucun navigateur : une fausse page tient le rôle de l'onglet, une fausse réponse celui de la navigation.
Ce que la façade doit rendre : le statut (404 compris), les en-têtes, l'adresse finale (redirections suivies)
et les octets du serveur — le DOM que le navigateur rend ne les remplace pas.
"""

from __future__ import annotations

import inspect

import pytest

from wisp import api
from wisp.parcours import Reponse

# La page servie (voir `outils/sondes-wisp/sondes.py`) : le parseur déplace le <a> hors du <table>.
BRUT = (
    '<!doctype html><html><head><meta charset="utf-8"><title>Fiche</title></head><body>'
    '<p>avant</p><table id="t" border="1"><a href="/x">lien hors cellule</a><tr><td>cellule</td></tr></table>'
    "<p>après</p></body></html>"
).encode()
DOM = (
    "<html><head><title>Fiche</title></head><body>"
    '<p>avant</p><table id="t" border="1"><tbody><tr><td>cellule</td></tr></tbody></table>'
    "<p>après</p></body></html>"
)


class FausseReponse:
    """Ce que la navigation rend : statut, adresse finale, en-têtes et corps (octets du serveur)."""

    def __init__(self, statut=200, url="https://exemple.fr/fiche", entetes=None, corps=BRUT, corps_casse=False):
        self.status = statut
        self.url = url
        self.headers = dict(entetes if entetes is not None else {"Content-Type": "text/html; charset=utf-8"})
        self._corps = corps
        self._corps_casse = corps_casse

    def body(self) -> bytes:
        if self._corps_casse:
            raise RuntimeError("corps non livrable (navigation remplacée)")
        return self._corps


class FaussePage:
    """Un onglet : `goto` mène à la réponse, `content()` rend le DOM, `title()` dit le défi."""

    def __init__(self, reponse=None, titre="Fiche", url="https://exemple.fr/fiche", texte="cellule"):
        self._reponse = reponse
        self.titre = titre
        self.url = url
        self._texte = texte
        self.attendus: list[int] = []
        self.lu = False

    def goto(self, url: str, timeout: int = 0):
        self.url = url if self._reponse is None else self._reponse.url
        return self._reponse

    def title(self) -> str:
        return self.titre

    def wait_for_timeout(self, ms: int) -> None:
        self.attendus.append(ms)

    def wait_for_load_state(self, *_a, **_k) -> None:
        pass

    def content(self) -> str:
        self.lu = True
        return DOM

    def inner_text(self, _sel: str) -> str:
        self.lu = True
        return self._texte


def test_la_facade_expose_le_detail_et_le_type() -> None:
    assert {"lire_page", "lire_page_detail", "Reponse"} <= set(api.__all__)
    from wisp.api import Reponse as TypeExpose

    assert TypeExpose is Reponse
    assert api.lire_page_detail.__annotations__["return"] == "Reponse"
    assert inspect.signature(api.lire_page_detail).return_annotation == "Reponse"


def test_les_deux_gestes_ont_les_memes_parametres() -> None:
    attendus = set(inspect.signature(api.lire_page).parameters)
    assert set(inspect.signature(api.lire_page_detail).parameters) == attendus


def test_un_404_est_visible_avec_ses_entetes() -> None:
    page = FaussePage(
        FausseReponse(
            404,
            url="https://exemple.fr/absente",
            corps=b"introuvable",
            entetes={"Content-Type": "text/plain; charset=utf-8"},
        )
    )
    detail = api._lire_detail(page, "https://exemple.fr/absente", 5, False)
    assert isinstance(detail, Reponse)
    assert detail.statut == 404
    assert detail.adresse_finale == "https://exemple.fr/absente"
    assert detail.entetes["content-type"] == "text/plain; charset=utf-8"
    assert detail.corps == b"introuvable"
    assert detail.html == DOM  # la page telle que le navigateur la rend
    assert detail.tronque is False and detail.location is None


def test_les_octets_sont_ceux_du_serveur_et_le_dom_les_normalise() -> None:
    page = FaussePage(FausseReponse())
    detail = api._lire_detail(page, "https://exemple.fr/fiche", 5, False)
    assert detail.corps == BRUT  # octets servis, tels quels
    assert '<a href="/x">lien hors cellule</a>' in detail.corps.decode()
    assert detail.html == DOM  # le parseur a déplacé le <a> hors du <table>
    assert '<a href="/x"' not in detail.html


def test_l_adresse_finale_suit_les_redirections() -> None:
    page = FaussePage(FausseReponse(url="https://exemple.fr/fiche-definitive"))
    detail = api._lire_detail(page, "https://exemple.fr/ancienne", 5, False)
    assert detail.adresse_finale == "https://exemple.fr/fiche-definitive"
    assert detail.entetes.get("location") is None  # la redirection a été suivie


def test_une_redirection_non_suivie_rend_sa_destination() -> None:
    page = FaussePage(FausseReponse(302, entetes={"Location": "/ailleurs"}, corps=b""))
    detail = api._lire_detail(page, "https://exemple.fr/part", 5, False)
    assert detail.statut == 302 and detail.location == "/ailleurs"


def test_sans_reponse_de_navigation_le_statut_reste_inconnu() -> None:
    page = FaussePage(None, url="https://exemple.fr/meme-document")
    detail = api._lire_detail(page, "https://exemple.fr/meme-document", 5, False)
    assert detail.statut is None and detail.corps is None and detail.entetes == {}
    assert detail.adresse_finale == "https://exemple.fr/meme-document" and detail.html == DOM


def test_corps_non_livrable_ne_cache_pas_le_statut() -> None:
    page = FaussePage(FausseReponse(200, corps_casse=True))
    detail = api._lire_detail(page, "https://exemple.fr/fiche", 5, False)
    assert detail.statut == 200 and detail.corps is None and detail.html == DOM


def test_rendu_rend_le_texte_visible_comme_lire_page() -> None:
    page = FaussePage(FausseReponse(), texte="données prêtes")
    detail = api._lire_detail(page, "https://exemple.fr/fiche", 5, True)
    assert detail.html == "données prêtes" and detail.corps == BRUT


def test_le_defi_non_passe_leve_et_ne_lit_aucune_page() -> None:
    page = FaussePage(FausseReponse(), titre="Un instant…")
    with pytest.raises(RuntimeError) as erreur:
        api._lire_detail(page, "https://exemple.fr/fiche", 1, False)
    assert "Défi non passé" in str(erreur.value) and page.lu is False


def test_lire_page_rend_le_contenu_du_detail(monkeypatch) -> None:
    rendue = Reponse(404, "https://exemple.fr/absente", "<html>introuvable</html>", 12.0, None, {}, b"introuvable")

    def faux_detail(_url, **_options):
        return rendue

    monkeypatch.setattr(api, "lire_page_detail", faux_detail)
    assert api.lire_page("https://exemple.fr/absente") == "<html>introuvable</html>"
    assert isinstance(api.lire_page("https://exemple.fr/absente"), str)


def test_la_duree_est_mesuree() -> None:
    page = FaussePage(FausseReponse())
    detail = api._lire_detail(page, "https://exemple.fr/fiche", 5, False)
    assert detail.duree_ms >= 0.0 and isinstance(detail.duree_ms, float)
    assert page.attendus == [1500]  # la page a eu son temps de pose
