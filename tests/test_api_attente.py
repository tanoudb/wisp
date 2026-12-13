"""Tests de l'attente avant le rendu (`wisp.api`) : `selecteur_attendu`, `texte_attendu`, `reseau_au_repos`.

Aucun navigateur : une fausse page tient le rôle de l'onglet, comme dans `test_api_detail.py`. Ce que la
façade doit rendre : le contenu une fois prêt (jamais « chargement… »), et `AttenteDepassee` quand ce qui était
attendu n'arrive pas dans `delai_attente_s` — la page n'est alors jamais rendue à moitié.
"""

from __future__ import annotations

import inspect
import time
from typing import Any

import pytest

from wisp import api
from wisp.parcours import Reponse

# Le texte que la page rend avant que React ne remplisse son conteneur, et celui qu'elle rend après.
CHARGE = "chargement…"
PRET = "données prêtes"


class FausseReponse:
    def __init__(self, statut=200, url="https://exemple.fr/spa", corps=b"<html></html>"):
        self.status = statut
        self.url = url
        self.headers = {"Content-Type": "text/html; charset=utf-8"}
        self._corps = corps

    def body(self) -> bytes:
        return self._corps


class FaussePage:
    """Un onglet qui se remplit après coup : le sélecteur apparaît, le texte arrive, le réseau se repose.

    `selecteurs` : ce qui est monté tout de suite ; `selecteur_apres_attente` : ce qui apparaît pendant
    `wait_for_selector` ; `texte_final` : le texte que la page rend une fois remplie (les deux valent None quand
    la page ne se remplit jamais, la mesure du dépassement). `retard_s` : le temps que prend le sélecteur à
    apparaître (la mesure du budget épuisé par une étape).
    """

    def __init__(
        self,
        reponse=None,
        titre="Fiche",
        url="https://exemple.fr/spa",
        texte=CHARGE,
        selecteurs=(),
        selecteur_apres_attente=None,
        texte_final=PRET,
        reseau_au_repos=True,
        retard_s=0.0,
    ):
        self._reponse = reponse if reponse is not None else FausseReponse(url=url)
        self.titre = titre
        self.url = url
        self._texte = texte
        self.selecteurs: set[str] = set(selecteurs)
        self.selecteur_apres_attente = selecteur_apres_attente
        self.texte_final = texte_final
        self.reseau_au_repos = reseau_au_repos
        self.retard_s = retard_s
        self.lu = False
        self.poses: list[int] = []
        self.selecteurs_attendus: list[tuple[str, int]] = []
        self.textes_attendus: list[tuple[str | None, int]] = []
        self.etats_attendus: list[tuple[str, int]] = []

    def goto(self, url: str, timeout: int = 0):
        self.url = url
        return self._reponse

    def on(self, _evenement: str, _ecouteur) -> None:  # aucune sous-ressource : pas de défi ici
        pass

    def title(self) -> str:
        return self.titre

    def wait_for_timeout(self, ms: int) -> None:
        self.poses.append(ms)

    def wait_for_load_state(self, etat: str = "load", timeout: int = 0) -> None:
        self.etats_attendus.append((etat, timeout))
        if etat == "networkidle" and not self.reseau_au_repos:
            raise TimeoutError(f"Timeout {timeout}ms exceeded (networkidle)")

    def wait_for_selector(self, selecteur: str, timeout: int = 0):
        self.selecteurs_attendus.append((selecteur, timeout))
        if self.retard_s:
            time.sleep(self.retard_s)
        if selecteur in self.selecteurs:
            return object()
        if selecteur == self.selecteur_apres_attente:
            self.selecteurs.add(selecteur)
            return object()
        raise TimeoutError(f"Timeout {timeout}ms exceeded (wait_for_selector {selecteur!r})")

    def wait_for_function(self, _expression: str, arg: str | None = None, timeout: int = 0):
        self.textes_attendus.append((arg, timeout))
        if self.texte_final is not None and arg is not None and arg in self.texte_final:
            self._texte = self.texte_final
            return None
        raise TimeoutError(f"Timeout {timeout}ms exceeded (wait_for_function {arg!r})")

    def content(self) -> str:
        self.lu = True
        return "<html><body>" + self._texte + "</body></html>"

    def inner_text(self, _sel: str) -> str:
        self.lu = True
        return self._texte


def test_l_attente_est_dans_les_deux_gestes() -> None:
    attendus = {"selecteur_attendu", "texte_attendu", "reseau_au_repos", "delai_attente_s"}
    for geste in (api.lire_page, api.lire_page_detail, api._lire_detail):
        assert attendus <= set(inspect.signature(geste).parameters)
    assert inspect.signature(api.lire_page).parameters["delai_attente_s"].default == 30.0
    assert api.DELAI_ATTENTE_S_DEFAUT == 30.0
    assert {"AttenteDepassee", "DELAI_ATTENTE_S_DEFAUT"} <= set(api.__all__)
    assert issubclass(api.AttenteDepassee, RuntimeError)  # un projet qui attrapait RuntimeError continue


def test_sans_attente_la_page_se_rend_a_l_instant() -> None:
    page = FaussePage()
    detail = api._lire_detail(page, "https://exemple.fr/spa", 5, True)
    assert detail.html == CHARGE  # la course, mesurée : rien n'attend le contenu
    assert page.selecteurs_attendus == [] and page.textes_attendus == []
    # La pose d'après-chargement seule : une page simulée ne se surveille pas (`evaluate` absent), elle reçoit
    # donc le budget entier — à la mesure près, la pose précédente de 1,5 s.
    assert page.poses == pytest.approx([1500], abs=50)


def test_le_texte_attendu_rend_le_contenu_fini() -> None:
    page = FaussePage()
    detail = api._lire_detail(page, "https://exemple.fr/spa", 5, True, texte_attendu=PRET, delai_attente_s=10)
    assert detail.html == PRET  # plus « chargement… », le contenu une fois prêt
    ((texte, delai_ms),) = page.textes_attendus
    assert texte == PRET and 9_000 <= delai_ms <= 10_000  # le budget entier, à la mesure près
    assert page.poses == pytest.approx([1500], abs=50)
    assert isinstance(detail, Reponse)


def test_le_texte_manquant_leve_attente_depassee() -> None:
    page = FaussePage(texte_final=None)  # la page ne se remplit jamais
    with pytest.raises(api.AttenteDepassee) as erreur:
        api._lire_detail(page, "https://exemple.fr/spa", 5, True, texte_attendu=PRET, delai_attente_s=0.5)
    assert "texte" in str(erreur.value) and PRET in str(erreur.value)
    assert "https://exemple.fr/spa" in str(erreur.value) and "0.5 s" in str(erreur.value)
    assert page.poses == []  # aucune page rendue : ni la pose d'après-chargement, ni le contenu


def test_le_selecteur_attendu_est_attendu() -> None:
    page = FaussePage(selecteur_apres_attente="#contenu", selecteurs=())
    detail = api._lire_detail(page, "https://exemple.fr/spa", 5, True, selecteur_attendu="#contenu", delai_attente_s=10)
    ((selecteur, delai_ms),) = page.selecteurs_attendus
    assert selecteur == "#contenu" and 9_000 <= delai_ms <= 10_000
    assert detail.html == CHARGE  # le conteneur est monté, son contenu arrive : d'où `texte_attendu` aussi
    assert page.lu is True
    assert page.poses == pytest.approx([1500], abs=50)


def test_le_selecteur_manquant_leve_attente_depassee() -> None:
    page = FaussePage(selecteur_apres_attente=None)
    with pytest.raises(api.AttenteDepassee) as erreur:
        api._lire_detail(page, "https://exemple.fr/spa", 5, True, selecteur_attendu="#contenu", delai_attente_s=3)
    assert "sélecteur '#contenu'" in str(erreur.value) and "3 s" in str(erreur.value)
    assert page.poses == []  # la pose d'après-chargement n'a pas eu lieu


def test_le_reseau_au_repos_est_attendu() -> None:
    page = FaussePage()
    api._lire_detail(page, "https://exemple.fr/spa", 5, False, reseau_au_repos=True, delai_attente_s=10)
    assert ("domcontentloaded", 10_000) in page.etats_attendus  # le chargement d'abord, le repos ensuite
    # Deux « networkidle » : celui de la pose d'après-chargement (son propre budget, 1,5 s), puis celui de
    # l'attente demandée — c'est le plus large qui doit avoir le budget de `delai_attente_s`.
    delais = [delai for etat, delai in page.etats_attendus if etat == "networkidle"]
    assert len(delais) == 2 and 9_000 <= max(delais) <= 10_000


def test_le_reseau_jamais_au_repos_leve_attente_depassee() -> None:
    page = FaussePage(reseau_au_repos=False)  # une page en long-polling : le réseau ne se repose jamais
    with pytest.raises(api.AttenteDepassee) as erreur:
        api._lire_detail(page, "https://exemple.fr/spa", 5, False, reseau_au_repos=True, delai_attente_s=2)
    assert "networkidle" in str(erreur.value) and "2 s" in str(erreur.value)


def test_le_delai_est_commun_aux_trois_gestes() -> None:
    """Ce qui reste du budget borne le geste suivant : le texte n'a pas le délai entier après le sélecteur."""
    page = FaussePage(selecteurs=("#contenu",), retard_s=0.2)
    page_wait = api._lire_detail(
        page,
        "https://exemple.fr/spa",
        5,
        True,
        selecteur_attendu="#contenu",
        texte_attendu=PRET,
        delai_attente_s=10,
    )
    assert page_wait.html == PRET
    delai_texte = page.textes_attendus[0][1]
    assert 0 < delai_texte < 10_000  # le budget du sélecteur a été déduit


def test_un_budget_epuise_par_le_selecteur_leve_attente_depassee() -> None:
    page = FaussePage(selecteurs=("#contenu",), retard_s=0.05)
    with pytest.raises(api.AttenteDepassee) as erreur:
        api._lire_detail(
            page,
            "https://exemple.fr/spa",
            5,
            True,
            selecteur_attendu="#contenu",
            texte_attendu=PRET,
            delai_attente_s=0.02,
        )
    assert "texte" in str(erreur.value)  # le texte n'a pas eu son tour : le budget était pris
    assert page.textes_attendus == [] and page.poses == []


def test_un_delai_d_attente_invalide_leve_value_error() -> None:
    page = FaussePage()
    for delai in (0.0, -1.0):
        with pytest.raises(ValueError) as erreur:
            api._lire_detail(page, "https://exemple.fr/spa", 5, True, texte_attendu=PRET, delai_attente_s=delai)
        assert "delai_attente_s" in str(erreur.value)
    mauvais: Any = {"delai_attente_s": "deux"}  # une faute de frappe ne passe pas en silence
    with pytest.raises(ValueError) as erreur:
        api._lire_detail(page, "https://exemple.fr/spa", 5, True, texte_attendu=PRET, **mauvais)
    assert "delai_attente_s" in str(erreur.value) and "deux" in str(erreur.value)
    assert page.textes_attendus == [] and page.poses == []


def test_une_page_de_verification_n_attend_pas_son_contenu() -> None:
    page = FaussePage(titre="Un instant…")
    with pytest.raises(api.DefiNonPasse):
        api._lire_detail(page, "https://exemple.fr/spa", 1, True, texte_attendu=PRET, delai_attente_s=10)
    assert page.textes_attendus == []  # le défi d'abord : aucune attente de contenu sur une vérification


def test_lire_page_transmet_l_attente(monkeypatch) -> None:
    vus: list[dict] = []

    def faux_detail(_url, **options):
        vus.append(options)
        return Reponse(200, "https://exemple.fr/spa", PRET, 1.0, None, {}, b"pret")

    monkeypatch.setattr(api, "lire_page_detail", faux_detail)
    assert (
        api.lire_page(
            "https://exemple.fr/spa",
            rendu=True,
            selecteur_attendu="#contenu",
            texte_attendu=PRET,
            reseau_au_repos=True,
            delai_attente_s=12,
        )
        == PRET
    )
    assert vus[0]["selecteur_attendu"] == "#contenu"
    assert vus[0]["texte_attendu"] == PRET
    assert vus[0]["reseau_au_repos"] is True
    assert vus[0]["delai_attente_s"] == 12
