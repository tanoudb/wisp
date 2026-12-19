"""Le bandeau de cookies « cookie-compliance-banner » (`defis.bandeau_cookies`) : détection et refus du
consentement, sur une page factice (aucun navigateur, aucun réseau).

Le chemin figé est celui mesuré le 19/12/2026 sur Viagogo : « Gérer les préférences » dans le bandeau, puis
« Tout rejeter » dans le dialogue « Centre de confidentialité ». Jamais « Tout autoriser » (ni dans le bandeau
ni dans le dialogue), jamais « Confirmer les choix », jamais un bouton du site hors du bandeau ou du dialogue,
même avec le même libellé.

Les tests marqués `integration` ouvrent un petit site local dans un vrai Chrome : le bandeau y intercepte le
clic d'un bouton du site (TimeoutError de Playwright), le refus le referme, puis le clic du bouton passe.
"""

from __future__ import annotations

import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

import pytest

from wisp.defis import bandeau_cookies
from wisp.moteur import DriverWisp
from wisp.parcours.moteurs import MoteurDriver

BANDEAU = bandeau_cookies.SELECTEUR_BANDEAU
DIALOGUE = bandeau_cookies.SELECTEUR_DIALOGUE


# ── La page factice : le bandeau, son dialogue et les boutons du site ────────────────────────────────


class Bouton:
    """Un bouton de la page factice : compte ses clics et fait son action."""

    def __init__(self, texte: str, testid: str | None = None, visible: bool = True, action=None):
        self.texte = texte
        self.testid = testid
        self.visible = visible
        self.action = action
        self.cliques = 0

    def is_visible(self) -> bool:
        return self.visible

    def bounding_box(self):
        return {"x": 0.0, "y": 0.0, "width": 20.0, "height": 20.0}

    def click(self, timeout: float | None = None) -> None:
        self.cliques += 1
        if self.action is not None:
            self.action()


class Selecteur:
    """Un `page.locator(selecteur)` factice : `.count()` et `.first`, sur les seuls boutons de la portée."""

    def __init__(self, page: Page, selecteur: str):
        self._elements = page._correspondants(selecteur)

    def count(self) -> int:
        return len(self._elements)

    @property
    def first(self):
        if not self._elements:
            return Bouton("(absent)", visible=False)
        return self._elements[0]


class Page:
    """Une page factice : le bandeau, ou son dialogue « Centre de confidentialité », ou le site seul.

    Les boutons du site (hors bandeau et hors dialogue) portent les mêmes libellés (« Gérer les
    préférences », « Tout rejeter ») : le module ne doit jamais les chercher ni les cliquer.
    """

    def __init__(
        self,
        *,
        bandeau: bool = True,
        dialogue: bool = False,
        avec_gerer: bool = True,
        gerer_ouvre: bool = True,
        rejeter_ferme: bool = True,
    ):
        self.bandeau = bandeau
        self.dialogue = dialogue
        self._gerer_ouvre = gerer_ouvre
        self._rejeter_ferme = rejeter_ferme
        self.attentes = 0
        self.repondus: list[str] = []
        self.selecteurs_hors_portee: list[str] = []

        self.autoriser_bandeau = Bouton(
            "Tout autoriser",
            testid="cookie-compliance-allow-all-button",
            action=lambda: self.repondus.append("tout_autoriser_bandeau"),
        )
        self.bandeau_boutons = [self.autoriser_bandeau]
        if avec_gerer:
            self.bandeau_boutons.insert(0, Bouton("Gérer les préférences", action=self._gerer))
        self.rejeter = Bouton("Tout rejeter", action=self._rejeter)
        self.autoriser_dialogue = Bouton(
            "Tout autoriser",
            testid="cookie-banner-allow-all-button",
            action=lambda: self.repondus.append("tout_autoriser_dialogue"),
        )
        self.confirmer = Bouton("Confirmer les choix", action=lambda: self.repondus.append("confirmer"))
        self.dialogue_boutons = [self.rejeter, self.autoriser_dialogue, self.confirmer]
        self.boutons_du_site = [
            Bouton("Gérer les préférences", action=lambda: self.repondus.append("site_gerer")),
            Bouton("Tout rejeter", action=lambda: self.repondus.append("site_rejeter")),
            Bouton("Page suivante", action=lambda: self.repondus.append("site_page_suivante")),
        ]

    def _gerer(self) -> None:
        self.repondus.append("gerer")
        if self._gerer_ouvre:
            self.bandeau = False
            self.dialogue = True

    def _rejeter(self) -> None:
        self.repondus.append("tout_rejeter")
        if self._rejeter_ferme:
            self.dialogue = False

    def _correspondants(self, selecteur: str):
        if selecteur == BANDEAU:
            return [1] if self.bandeau else []
        if selecteur == DIALOGUE:
            return [1] if self.dialogue else []
        if selecteur.startswith(BANDEAU):
            if not self.bandeau:
                return []
            elements = list(self.bandeau_boutons)
        elif selecteur.startswith(DIALOGUE):
            if not self.dialogue:
                return []
            elements = list(self.dialogue_boutons)
        else:  # jamais : un sélecteur hors bandeau et hors dialogue n'a aucun bouton
            self.selecteurs_hors_portee.append(selecteur)
            return []
        texte = re.search(r':has-text\("([^"]+)"\)', selecteur)
        if texte:
            elements = [e for e in elements if texte.group(1).lower() in e.texte.lower()]
        exclu = re.search(r':not\(\[data-testid="([^"]+)"\]\)', selecteur)
        if exclu:
            elements = [e for e in elements if e.testid != exclu.group(1)]
        return elements

    def locator(self, selecteur: str) -> Selecteur:
        return Selecteur(self, selecteur)

    def wait_for_timeout(self, ms: float) -> None:
        self.attentes += 1
        time.sleep(ms / 1000)

    def wait_for_load_state(self, state: str, timeout: float = 0) -> None:
        self.attentes += 1


# ── Détection et refus, sur la page factice ────────────────────────────────────────────────────────


def test_est_banniere_voit_le_bandeau_ou_son_dialogue():
    assert bandeau_cookies.est_banniere(Page(bandeau=True))
    assert bandeau_cookies.est_banniere(Page(bandeau=False, dialogue=True))
    assert not bandeau_cookies.est_banniere(Page(bandeau=False))
    assert not bandeau_cookies.est_banniere(SimpleNamespace())  # page sans locator : jamais une erreur


def test_refuser_clique_gerer_puis_tout_rejeter_dans_le_dialogue():
    page = Page()
    assert bandeau_cookies.refuser(page) is True
    assert page.repondus == ["gerer", "tout_rejeter"]
    assert page.rejeter.cliques == 1
    assert page.autoriser_bandeau.cliques == 0 and page.autoriser_dialogue.cliques == 0
    assert page.confirmer.cliques == 0
    assert page.selecteurs_hors_portee == []


def test_refuser_depuis_le_dialogue_deja_ouvert_clique_tout_rejeter():
    page = Page(bandeau=False, dialogue=True)
    assert bandeau_cookies.refuser(page) is True
    assert page.repondus == ["tout_rejeter"]
    assert page.autoriser_dialogue.cliques == 0
    assert page.selecteurs_hors_portee == []


def test_refuser_rend_faux_sans_bandeau_ni_dialogue():
    page = Page(bandeau=False)
    assert bandeau_cookies.refuser(page) is False
    assert page.repondus == []
    assert page.selecteurs_hors_portee == []


def test_le_bouton_du_site_hors_bandeau_n_est_jamais_clique():
    # Sans bandeau, un bouton du site porte le même libellé « Gérer les préférences » : aucun clic.
    page = Page(bandeau=False)
    assert bandeau_cookies.refuser(page) is False
    assert all(b.cliques == 0 for b in page.boutons_du_site)
    assert page.selecteurs_hors_portee == []


def test_sans_bouton_gerer_dans_le_bandeau_aucun_clic():
    page = Page(avec_gerer=False)
    assert bandeau_cookies.refuser(page) is False
    assert page.autoriser_bandeau.cliques == 0  # jamais « Tout autoriser »
    assert page.repondus == []
    assert page.selecteurs_hors_portee == []


def test_le_dialogue_qui_n_apparait_pas_rend_faux():
    page = Page(gerer_ouvre=False)
    assert bandeau_cookies.refuser(page, timeout=0.1) is False
    assert page.repondus == ["gerer"]
    assert page.autoriser_bandeau.cliques == 0


def test_le_dialogue_qui_ne_se_referme_pas_rend_faux():
    page = Page(rejeter_ferme=False)
    assert bandeau_cookies.refuser(page, timeout=0.1) is False
    assert page.repondus == ["gerer", "tout_rejeter"]
    assert page.autoriser_dialogue.cliques == 0


def test_un_bouton_cache_n_est_pas_clique():
    page = Page()
    for bouton in page.bandeau_boutons:
        bouton.visible = False
    assert bandeau_cookies.refuser(page) is False
    assert page.repondus == []


# ── Le faux site local : bandeau qui intercepte un bouton du site, puis clic après le refus ────────────


def _page_du_site() -> str:
    """La page du faux site : un bandeau plein écran (deux boutons), son dialogue, et deux boutons du site.

    Le bandeau porte le bouton du site « Gérer les préférences » (`#site-gerer`) : il ne doit jamais être cliqué.
    « Gérer les préférences » du bandeau retire le bandeau et ouvre le dialogue `role="dialog"` (Tout rejeter,
    Tout autoriser, Confirmer les choix). « Tout rejeter » referme le dialogue et compte `data-refus` sur
    `document.body` (l'état de la page se lit dans le DOM : l'évaluation de Playwright vit dans un autre monde).
    """
    return """<!DOCTYPE html>
<html lang="fr"><head><meta charset="utf-8"><title>Faux site — bandeau de cookies</title>
<style>
  body { margin: 0; font-family: sans-serif; }
  #contenu { padding: 20px; }
  #suivante { display: block; margin: 600px auto 20px; padding: 12px 24px; font-size: 18px; }
  [data-testid="cookie-compliance-banner"] {
    position: fixed; inset: 0; z-index: 1000; background: rgba(255, 255, 255, 0.95);
    display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 12px;
  }
  .dialogue { position: fixed; inset: 80px; z-index: 1100; background: white; border: 2px solid #333; padding: 20px; }
</style></head>
<body>
<div id="contenu">
  <h1>Événements</h1>
  <p id="etat">page 1</p>
  <button id="site-gerer">Gérer les préférences</button>
  <button id="suivante" aria-label="Page suivante">Page suivante</button>
</div>
<div data-testid="cookie-compliance-banner">
  <p>En cliquant sur "Tout autoriser", vous acceptez l'utilisation de cookies. Dans le cas contraire, nous
  n'utiliserons que les cookies strictement nécessaires.</p>
  <button data-testid="cookie-compliance-allow-all-button">Tout autoriser</button>
  <button id="gerer">Gérer les préférences</button>
</div>
<div id="dialogue"></div>
<script>
  function noter(nom) { document.body.setAttribute('data-' + nom, 'oui'); }
  function compter(nom) {
    var n = Number(document.body.getAttribute('data-' + nom) || 0) + 1;
    document.body.setAttribute('data-' + nom, String(n));
  }
  document.getElementById('site-gerer').addEventListener('click', function () { noter('site-clique'); });
  document.getElementById('suivante').addEventListener('click', function () {
    compter('clics');
    document.getElementById('etat').textContent = 'page 2';
  });
  document.querySelector('[data-testid="cookie-compliance-allow-all-button"]').addEventListener('click', function () {
    noter('autorise');
    document.querySelector('[data-testid="cookie-compliance-banner"]').remove();
  });
  document.getElementById('gerer').addEventListener('click', function () {
    compter('gerer');
    document.querySelector('[data-testid="cookie-compliance-banner"]').remove();
    ouvrir_dialogue();
  });
  function ouvrir_dialogue() {
    var d = document.createElement('div');
    d.setAttribute('role', 'dialog');
    d.setAttribute('aria-modal', 'true');
    d.className = 'dialogue';
    d.innerHTML = '<h2 data-dialog-title="true">Centre de confidentialité</h2>' +
      '<button id="d-autoriser" data-testid="cookie-banner-allow-all-button">Tout autoriser</button>' +
      '<button id="d-rejeter">Tout rejeter</button>' +
      '<button id="d-confirmer">Confirmer les choix</button>';
    document.getElementById('dialogue').appendChild(d);
    d.querySelector('#d-autoriser').addEventListener('click', function () { noter('autorise'); });
    d.querySelector('#d-rejeter').addEventListener('click', function () {
      compter('refus');
      document.getElementById('dialogue').innerHTML = '';
    });
    d.querySelector('#d-confirmer').addEventListener('click', function () { noter('confirmer'); });
  }
</script>
</body></html>"""


class SiteBandeau:
    """Le faux site local, sur `127.0.0.1` : la page du bandeau de cookies, sans réseau extérieur."""

    def __init__(self) -> None:
        corps = _page_du_site().encode("utf-8")

        class Gestionnaire(BaseHTTPRequestHandler):
            def do_GET(self) -> None:  # noqa: N802 — nom imposé par http.server
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(corps)))
                self.end_headers()
                self.wfile.write(corps)

            def log_message(self, *_args) -> None:  # aucun bruit dans la sortie des tests
                pass

        self._serveur = ThreadingHTTPServer(("127.0.0.1", 0), Gestionnaire)
        self.port = self._serveur.server_address[1]
        threading.Thread(target=self._serveur.serve_forever, daemon=True).start()

    def adresse(self) -> str:
        return f"http://127.0.0.1:{self.port}/page"

    def arreter(self) -> None:
        self._serveur.shutdown()
        self._serveur.server_close()


@pytest.fixture
def site():
    s = SiteBandeau()
    yield s
    s.arreter()


def _refuse_navigateur() -> None:
    manque = DriverWisp.manque()
    if manque:
        pytest.skip(manque)


def _pilote(options: dict | None = None) -> DriverWisp:
    opts = {"headless": True, "interaction_post_page": False, **(options or {})}
    return DriverWisp(("127.0.0.1",), opts)


@pytest.mark.integration
def test_le_bandeau_de_cookies_intercepte_le_clic_du_bouton_du_site(site):
    """Sans refus, le clic sur « Page suivante » échoue : le bandeau intercepte le pointeur (TimeoutError)."""
    _refuse_navigateur()
    pilote = _pilote({"resoudre_defis": False})
    try:
        pilote.open()
        pilote.start_session()
        pilote._page.goto(site.adresse(), wait_until="load", timeout=60_000)
        with pytest.raises(Exception) as erreur:
            pilote._page.locator("#suivante").click(timeout=1500)
        assert "intercepts pointer events" in str(erreur.value)
        assert pilote._page.locator("body").get_attribute("data-clics") is None
        assert pilote._page.locator("body").get_attribute("data-site-clique") is None
        assert bandeau_cookies.est_banniere(pilote._page)
    finally:
        pilote.close()


@pytest.mark.integration
def test_le_refus_par_gerer_puis_tout_rejeter_referme_le_bandeau_et_debloque_le_clic(site):
    """Refus par le module : bandeau et dialogue refermés, jamais « Tout autoriser », puis le clic passe."""
    _refuse_navigateur()
    pilote = _pilote()
    try:
        pilote.open()
        pilote.start_session()
        pilote._page.goto(site.adresse(), wait_until="load", timeout=60_000)
        assert bandeau_cookies.est_banniere(pilote._page)
        assert bandeau_cookies.refuser(pilote._page) is True
        assert pilote._page.locator(BANDEAU).count() == 0
        assert pilote._page.locator(DIALOGUE).count() == 0
        corps = pilote._page.locator("body")
        assert corps.get_attribute("data-refus") == "1"
        assert corps.get_attribute("data-autorise") is None
        assert corps.get_attribute("data-site-clique") is None
        assert corps.get_attribute("data-confirmer") is None
        pilote.cliquer_une_fois("#suivante")
        assert pilote._page.locator("#etat").inner_text() == "page 2"
        assert corps.get_attribute("data-clics") == "1"
    finally:
        pilote.close()


@pytest.mark.integration
def test_le_moteur_refuse_le_bandeau_des_le_chargement_avant_tout_clic(site):
    """`MoteurDriver.lire` : `_resoudre_defis` refuse le bandeau dès la page chargée ; le clic suit."""
    _refuse_navigateur()
    pilote = _pilote()
    moteur = MoteurDriver(pilote, "navigateur")
    try:
        moteur.ouvrir()
        reponse = moteur.lire(site.adresse())
        assert reponse.statut == 200
        assert "bandeau_cookies" in pilote.mesures.details["defis_resolus"]
        assert pilote._page.locator(BANDEAU).count() == 0
        assert pilote._page.locator(DIALOGUE).count() == 0
        corps = pilote._page.locator("body")
        assert corps.get_attribute("data-refus") == "1"
        assert corps.get_attribute("data-autorise") is None
        assert corps.get_attribute("data-site-clique") is None
        assert corps.get_attribute("data-confirmer") is None
        # Le clic du bouton du site passe après le refus, sans second refus ni boucle.
        pilote.cliquer_une_fois("#suivante")
        assert "page 2" in pilote.dom()
        assert pilote.mesures.details["defis_resolus"].count("bandeau_cookies") == 1
    finally:
        moteur.fermer()
