"""Injection des scripts de furtivité vue du monde principal : le marqueur demandé, et la furtivité gardée.

Aucun réseau : le moteur ouvre une page d'un faux site local. `page.evaluate` de Patchright 1.64.4 lit le
monde **isolé** de la page (`isolated_context=True` par défaut) : une propriété de `window` posée par un
script d'init n'y existe pas. Ces tests lisent donc le monde principal (`isolated_context=False`), celui que
lisent les scripts du site — la même lecture que `scripts/mesure_injection_furtivite.py`.

Ce qui est prouvé : les scripts **s'exécutent** dans le monde principal (langues du profil, plugins, canvas),
`window.__WISP_PROFIL__` y est présent quand l'essai le demande (`marqueur: true`, diagnostic seulement), et
il reste absent sans l'option (une récolte ne laisse aucun marqueur au site).
"""

from __future__ import annotations

import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from wisp.furtivite.patches import scripts_furtivite
from wisp.moteur import DriverWisp
from wisp.profils.generateur import ProfilNavigateur, generer_profil


class _Serveur(BaseHTTPRequestHandler):
    def log_message(self, *a, **k):  # silence
        pass

    def do_GET(self):  # noqa: N802
        corps = b"<html><body><h1>faux site</h1></body></html>"
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        self.wfile.write(corps)


# Ce qu'un script de page lirait : les marqueurs, et ce que les scripts de furtivité changent.
SONDE = """
(() => {
  const marqueur = (nom) => {
    try {
      return {type: typeof window[nom], dans: nom in window};
    } catch (e) {
      return {type: 'erreur', dans: null};
    }
  };
  const canvas = document.createElement('canvas');
  const ctx = canvas.getContext('2d');
  if (ctx) { ctx.font = '14px Arial'; ctx.fillText('furtivité', 2, 10); }
  return {
    profil: marqueur('__WISP_PROFIL__'),
    natif: marqueur('__WISP_NATIF__'),
    langues: navigator.languages,
    plugins: navigator.plugins.length,
    canvas: ctx ? canvas.toDataURL().length : null,
    webdriver: navigator.webdriver,
    ecran: [screen.width, screen.height],
  };
})()
"""


def _observer(options: dict) -> tuple[dict, dict, ProfilNavigateur | None]:
    """Ouvre une page du moteur sur le faux site : (monde principal, monde isolé, profil)."""
    serveur = ThreadingHTTPServer(("127.0.0.1", 0), _Serveur)
    threading.Thread(target=serveur.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{serveur.server_port}"
    pilote = DriverWisp(("127.0.0.1",), options)
    try:
        pilote.open()
        pilote.start_session()
        pilote._page.goto(f"{base}/page", wait_until="load", timeout=60_000)
        principal = pilote._page.evaluate(SONDE, isolated_context=False)
        isole = pilote._page.evaluate(SONDE)
        profil = pilote._profil
    finally:
        pilote.close()
        serveur.shutdown()
    return principal, isole, profil


def _langues_du_profil(profil: ProfilNavigateur) -> list[str]:
    """`navigator.languages` tel que `navigateur.js` le compose : la locale, puis sa base."""
    primaire = profil.locale.replace("_", "-")
    base = primaire.split("-")[0]
    return [primaire] if primaire == base else [primaire, base]


@pytest.mark.integration
@pytest.mark.parametrize("options", [{"headless": True}, {"headless": False}])
def test_le_marqueur_est_dans_le_monde_principal(options: dict):
    """`marqueur: true` : le profil est là dans le monde principal, et pas dans le monde isolé."""
    principal, isole, profil = _observer({**options, "marqueur": True})
    assert profil is not None
    assert principal["profil"]["dans"] is True, "le marqueur manque dans le monde principal"
    assert principal["profil"]["type"] == "object"
    assert isole["profil"]["dans"] is False, "le monde isolé ne voit pas les propriétés du monde principal"
    assert isole["profil"]["type"] == "undefined"


@pytest.mark.integration
@pytest.mark.parametrize("options", [{"headless": True}, {"headless": False}])
def test_les_scripts_changent_le_monde_principal(options: dict):
    """La preuve de l'injection ne dépend pas du marqueur : langues, plugins et canvas du profil."""
    principal, isole, profil = _observer(options)
    assert profil is not None
    assert principal["langues"] == _langues_du_profil(profil)
    assert principal["plugins"] == 4, "les plugins du profil manquent"
    assert principal["webdriver"] is False
    assert principal["ecran"] == [profil.screen_width, profil.screen_height]
    # Le monde isolé lit ce que le navigateur donne nu : les langues de l'en-tête (4, qualités comprises
    # par Chrome) et les plugins du Chromium ; le monde principal, celles du profil.
    assert len(isole["langues"]) > len(principal["langues"])
    assert isole["langues"][:1] == principal["langues"][:1]
    assert isole["plugins"] == 5


@pytest.mark.integration
@pytest.mark.parametrize("options", [{"headless": True}, {"headless": False}])
def test_sans_marqueur_aucun_monde_ne_lit_le_profil(options: dict):
    """Sans `marqueur`, la page ne trouve aucun marqueur du moteur : la furtivité reste ce qu'elle était."""
    principal, isole, _ = _observer(options)
    assert principal["profil"]["dans"] is False
    assert principal["profil"]["type"] == "undefined"
    assert principal["natif"]["dans"] is False
    assert isole["profil"]["dans"] is False


def test_le_marqueur_repasse_apres_le_menage_de_automation_js():
    """Le script du marqueur est le dernier : il repose ce que `automation.js` supprime juste avant."""
    profil = generer_profil("macos")
    sans = scripts_furtivite(profil)
    avec = scripts_furtivite(profil, marqueur=True)
    assert len(avec) == len(sans) + 1
    assert avec[-1] == sans[0], "le dernier script doit reposer le profil du premier"
    assert "window.__WISP_PROFIL__" in avec[-1]
    assert "delete window.__WISP_PROFIL__" in avec[-2], "automation.js doit rester juste avant"
