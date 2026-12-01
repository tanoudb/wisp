"""Cohérence de l'UA (profil réécrit) et cohérence des workers (fuite `hasInconsistentWorkerValues`).

Un vrai Chrome récent sur Mac fige l'UA à `Mac OS X 10_15_7` et réduit la version à `Chrome/<major>.0.0.0`
(relevé sur un Chrome natif : `Chrome/158.0.0.0`). La version annoncée doit suivre le Chromium réellement
lancé (p. ex. 156) ; la vraie version de l'OS passe par UA-CH `platformVersion`. Les workers (dédié, partagé) doivent
rendre les MÊMES valeurs que la page (languages, userAgentData…).
"""

from __future__ import annotations

import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from wisp.furtivite import entetes
from wisp.furtivite.patches import SCRIPTS_DIR, script_profil
from wisp.profils import coherence
from wisp.profils.generateur import generer_profil

# ── UA figé + réduit (comme un vrai Chrome) ────────────────────────────


def test_ua_macos_figee_10_15_7():
    p = generer_profil(os="macos")
    assert "Mac OS X 10_15_7)" in p.user_agent, p.user_agent
    for faux in ("15_1", "14_6", "15_0", "14_4_1"):
        assert faux not in p.user_agent


def test_ua_version_chrome_reduite():
    """UA → Chrome/<major>.0.0.0 (réduction UA), jamais le build complet."""
    for os_ in ("macos", "windows", "linux"):
        p = generer_profil(os=os_)
        m = re.search(r"Chrome/(\d+)\.0\.0\.0 Safari/537\.36", p.user_agent)
        assert m, p.user_agent
        assert m.group(1) == p.chrome_major
        assert p.chrome_full not in p.user_agent  # le build complet reste hors de l'UA


def test_platform_version_macos_dotted_et_reelle():
    """UA-CH platformVersion = vraie version macOS, en notation pointée (pas `15_1`)."""
    p = generer_profil(os="macos")
    assert re.match(r"^\d+\.\d+\.\d+$", p.os_version), p.os_version
    meta = entetes.parametres_ua_cdp(p)["userAgentMetadata"]
    assert meta["platformVersion"] == p.os_version


def test_full_version_list_porte_le_build_complet():
    """Le build complet reste dans sec-ch-ua-full-version-list (comme un vrai Chrome)."""
    p = generer_profil(os="macos")
    meta = entetes.parametres_ua_cdp(p)["userAgentMetadata"]
    reelles = [b for b in meta["fullVersionList"] if not b["brand"].startswith("Not")]
    assert reelles and all(b["version"] == p.chrome_full for b in reelles)


# ── Réconciliation avec le Chromium réellement lancé ───────────────────


def test_reconcilier_chrome_aligne_ua_et_hints():
    p = generer_profil(os="macos")
    p.reconcilier_chrome("156", "156.0.8078.4")
    assert p.chrome_major == "156"
    assert p.chrome_full == "156.0.8078.4"
    assert "Chrome/156.0.0.0 Safari/537.36" in p.user_agent
    assert '"Chromium";v="156"' in p.sec_ch_ua
    assert '"Google Chrome";v="156"' in p.sec_ch_ua
    # Toujours cohérent (aucune erreur)
    erreurs = [a for a in coherence.valider(p) if a.severite == "erreur"]
    assert not erreurs, erreurs


def test_version_depuis_sortie_chromium():
    from wisp.moteur import version_chromium_depuis_sortie as v

    assert v("Google Chrome for Testing 156.0.8078.4") == ("156", "156.0.8078.4")
    assert v("Chromium 131.0.6778.85\n") == ("131", "131.0.6778.85")
    assert v("rien") is None


# ── Le profil injecté porte de quoi aligner les workers ────────────────


def test_script_profil_porte_les_donnees_ua_ch():
    p = generer_profil(os="macos")
    p.reconcilier_chrome("156", "156.0.8078.4")
    js = script_profil(p)
    assert '"locale"' in js
    assert '"ua_brands"' in js and '"ua_full_version_list"' in js
    assert '"ua_platform_version"' in js
    assert "156.0.8078.4" in js  # fullVersionList
    assert "Google Chrome" in js  # marque nettoyée


def test_workers_js_pose_languages_et_useragentdata():
    source = (SCRIPTS_DIR / "workers.js").read_text(encoding="utf-8")
    # Le prologue des workers doit désormais poser languages / language…
    assert "languages" in source and "language" in source
    assert "locale" in source
    # … et les marques userAgentData (pour que le SharedWorker ne révèle plus le Chromium réel).
    assert "ua_brands" in source
    assert "getHighEntropyValues" in source


# ── Preuve en navigateur réel : un worker rend les mêmes valeurs ───────


class _PageWorker(BaseHTTPRequestHandler):
    def log_message(self, *a):  # silence
        pass

    def do_GET(self):  # noqa: N802
        if self.path.startswith("/w.js"):
            corps = (
                b"self.onmessage = () => {"
                b"  const n = self.navigator;"
                b"  self.postMessage({userAgent:n.userAgent, languages:n.languages, language:n.language,"
                b"    platform:n.platform, hardwareConcurrency:n.hardwareConcurrency,"
                b"    brands:(n.userAgentData&&n.userAgentData.brands)||null});"
                b"};"
            )
            ctype = "application/javascript"
        else:
            corps = (
                b"<!doctype html><html><body><pre id='r' data-pret='0'></pre><script>"
                b"const w = new Worker(new URL('/w.js', location.href).href);"
                b"w.onmessage = (e) => {"
                b"  const n = navigator;"
                b"  const main = {userAgent:n.userAgent, languages:n.languages, language:n.language,"
                b"    platform:n.platform, hardwareConcurrency:n.hardwareConcurrency,"
                b"    brands:(n.userAgentData&&n.userAgentData.brands)||null};"
                b"  const el = document.getElementById('r');"
                b"  el.textContent = JSON.stringify({main, worker:e.data});"
                b"  el.setAttribute('data-pret','1');"
                b"};"
                b"w.postMessage('go');"
                b"</script></body></html>"
            )
            ctype = "text/html"
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.end_headers()
        self.wfile.write(corps)


@pytest.mark.integration
def test_worker_rend_les_memes_valeurs_que_la_page():
    import json

    from wisp.moteur import DriverWisp

    serveur = ThreadingHTTPServer(("127.0.0.1", 0), _PageWorker)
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
        for _ in range(20):
            time.sleep(1)
            brut = pilote._page.evaluate(lire)
            if brut:
                break
        pilote.close_session()
    finally:
        pilote.close()
        serveur.shutdown()
    assert brut, "le worker n'a pas répondu"
    d = json.loads(brut)
    main, worker = d["main"], d["worker"]
    for champ in ("userAgent", "languages", "language", "platform", "hardwareConcurrency", "brands"):
        assert worker[champ] == main[champ], f"{champ} diffère : page={main[champ]!r} worker={worker[champ]!r}"
