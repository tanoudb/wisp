"""Les trois rouges rebrowser de l'identité réécrite : navigatorWebdriver, nativeTampering,
storagePartitioning.

Les overrides de furtivité vivent dans le MONDE de la page (Patchright évalue, lui, dans un monde isolé) : la page
écrit ses constats dans le DOM (partagé) et le test les relit.
"""

from __future__ import annotations

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from wisp import moteur as moteur_mod
from wisp.moteur import DriverWisp

# Script de page (monde principal) : relève webdriver et la présence d'un `.prototype` propre sur nos natifs.
SONDE_JS = r"""
const r = {};
r.webdriver_value = navigator.webdriver;
r.webdriver_in = ('webdriver' in navigator);
const dwd = Object.getOwnPropertyDescriptor(Navigator.prototype, 'webdriver');
r.webdriver_sur_prototype = !!(dwd && dwd.get);
r.webdriver_getter_natif = dwd && dwd.get ? /\[native code\]/.test(dwd.get.toString()) : null;
function aPrototype(obj, prop) {
  const d = Object.getOwnPropertyDescriptor(obj, prop);
  const f = d && (d.get || d.value);
  return f ? Object.prototype.hasOwnProperty.call(f, 'prototype') : null;
}
r.proto = {
  platform: aPrototype(Navigator.prototype, 'platform'),
  languages: aPrototype(Navigator.prototype, 'languages'),
  hardwareConcurrency: aPrototype(Navigator.prototype, 'hardwareConcurrency'),
  plugins: aPrototype(Navigator.prototype, 'plugins'),
  vendor: aPrototype(Navigator.prototype, 'vendor'),
  toDataURL: aPrototype(HTMLCanvasElement.prototype, 'toDataURL'),
};
try {
  r.proto.getParameter = aPrototype(WebGLRenderingContext.prototype, 'getParameter');
} catch(e) { r.proto.getParameter = null; }
// Un natif doit toujours passer /native code/ (l'Arena le vérifie ainsi).
const _descPf = Object.getOwnPropertyDescriptor(Navigator.prototype, 'platform');
r.platform_natif = /\[native code\]/.test(_descPf.get.toString());
const el = document.getElementById('r');
el.textContent = JSON.stringify(r);
el.setAttribute('data-pret', '1');
"""


class _Page(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):  # noqa: N802
        corps = (
            b"<!doctype html><html><body><pre id='r' data-pret='0'></pre><script>"
            + SONDE_JS.encode()
            + b"</script></body></html>"
        )
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        self.wfile.write(corps)


def _sonder() -> dict:
    serveur = ThreadingHTTPServer(("127.0.0.1", 0), _Page)
    threading.Thread(target=serveur.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{serveur.server_port}"
    pilote = DriverWisp(("127.0.0.1",), {"headless": True, "resoudre_defis": False})
    pilote.hotes_navigation = ("127.0.0.1",)
    brut = None
    try:
        pilote.open()
        pilote.start_session()
        pilote.navigate(f"{base}/")
        lire = (
            "() => { const el = document.getElementById('r'); "
            "return el && el.getAttribute('data-pret') === '1' ? el.textContent : null; }"
        )
        for _ in range(15):
            time.sleep(1)
            brut = pilote._page.evaluate(lire)
            if brut:
                break
        pilote.close_session()
    finally:
        pilote.close()
        serveur.shutdown()
    assert brut, "la sonde n'a rien écrit"
    return json.loads(brut)


@pytest.mark.integration
def test_webdriver_rend_false_comme_un_vrai_chrome():
    r = _sonder()
    assert r["webdriver_value"] is False  # un vrai Chrome : false, pas undefined
    assert r["webdriver_in"] is True  # présent sur le prototype
    assert r["webdriver_sur_prototype"] is True
    assert r["webdriver_getter_natif"] is True  # getter natif (l'Arena le vérifie)


@pytest.mark.integration
def test_nos_natifs_nont_pas_de_prototype_propre():
    """rebrowser `nativeTampering` : un natif C++ n'a pas de `.prototype` propre ; nos overrides non plus."""
    r = _sonder()
    assert r["platform_natif"] is True  # toujours /native code/
    for nom, valeur in r["proto"].items():
        assert valeur is False, f"{nom} a un .prototype propre (détecté par rebrowser)"


# Les constructeurs enveloppés doivent rester constructibles (`new`) : une méthode concise ne l'est pas. Régression
# Régression vue (les workers ne démarraient plus, Turnstile ne se validait plus).
CTOR_JS = r"""
const r = {};
function essai(nom, f) { try { f(); r[nom] = 'ok'; } catch(e) { r[nom] = 'ERREUR: ' + (e && e.message || e); } }
const burl = URL.createObjectURL(new Blob(['self.onmessage=()=>{}'], {type: 'application/javascript'}));
essai('Worker', () => { const w = new Worker(burl); w.terminate(); });
essai('SharedWorker', () => {
  if (typeof SharedWorker !== 'undefined') new SharedWorker(burl);
  else r.SharedWorker_absent = true;
});
essai('PerformanceObserver', () => { const p = new PerformanceObserver(() => {}); p.disconnect(); });
essai('RTCPeerConnection', () => {
  if (typeof RTCPeerConnection !== 'undefined') { const p = new RTCPeerConnection(); p.close(); }
  else r.RTCPeerConnection_absent = true;
});
essai('DateTimeFormat', () => { new Intl.DateTimeFormat('en-US'); });
essai('NumberFormat', () => { new Intl.NumberFormat('en-US'); });
r.worker_tostring_natif = /\[native code\]/.test(Worker.toString());
const el = document.getElementById('r');
el.textContent = JSON.stringify(r);
el.setAttribute('data-pret', '1');
"""


class _PageCtor(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):  # noqa: N802
        corps = (
            b"<!doctype html><html><body><pre id='r' data-pret='0'></pre><script>"
            + CTOR_JS.encode()
            + b"</script></body></html>"
        )
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        self.wfile.write(corps)


@pytest.mark.integration
def test_les_constructeurs_envelloppes_restent_constructibles():
    serveur = ThreadingHTTPServer(("127.0.0.1", 0), _PageCtor)
    threading.Thread(target=serveur.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{serveur.server_port}"
    pilote = DriverWisp(("127.0.0.1",), {"headless": True, "resoudre_defis": False})
    pilote.hotes_navigation = ("127.0.0.1",)
    brut = None
    try:
        pilote.open()
        pilote.start_session()
        pilote.navigate(f"{base}/")
        lire = (
            "() => { const el = document.getElementById('r'); "
            "return el && el.getAttribute('data-pret') === '1' ? el.textContent : null; }"
        )
        for _ in range(15):
            time.sleep(1)
            brut = pilote._page.evaluate(lire)
            if brut:
                break
        pilote.close_session()
    finally:
        pilote.close()
        serveur.shutdown()
    assert brut, "la sonde constructeurs n'a rien écrit"
    r = json.loads(brut)
    for nom in ("Worker", "SharedWorker", "PerformanceObserver", "RTCPeerConnection", "DateTimeFormat", "NumberFormat"):
        assert r.get(nom) == "ok", f"new {nom} a échoué : {r.get(nom)}"
    assert r["worker_tostring_natif"] is True  # le constructeur garde une toString native


# ── storagePartitioning : l'argument du mode natif s'applique aussi à l'identité réécrite ──


def test_identite_reecrite_recoit_le_partitionnement(monkeypatch):
    """L'argument `ARGUMENT_STOCKAGE_TIERS_PARTITIONNE` (déjà passé en identité native) est désormais passé aussi à
    l'identité réécrite."""
    import types

    appels = []

    class _FauxChromium:
        executable_path = "/bin/false"

        def launch(self, **kwargs):
            appels.append(kwargs)
            return types.SimpleNamespace(version="156.0.0.0", close=lambda: None)

    pw = types.SimpleNamespace(chromium=_FauxChromium(), stop=lambda: None)
    monkeypatch.setattr("patchright.sync_api.sync_playwright", lambda: types.SimpleNamespace(start=lambda: pw))
    monkeypatch.delenv("WISP_PROXY", raising=False)

    pilote = DriverWisp(("127.0.0.1",), {"headless": True})
    pilote.open()
    (appel,) = appels
    assert moteur_mod.ARGUMENT_STOCKAGE_TIERS_PARTITIONNE in appel["args"]


def test_configuration_declare_le_partitionnement_pour_la_reecrite(monkeypatch):
    monkeypatch.delenv("WISP_PROXY", raising=False)
    conf = DriverWisp(("127.0.0.1",), {"headless": True}).configuration()
    assert conf["stockage_tiers_partitionne"] is True
