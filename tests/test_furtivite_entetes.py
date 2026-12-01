"""Furtivité JS/CDP : plus de « HeadlessChrome » sur le réseau, `x-client-data` vers Google, WebGPU sans carte."""

from __future__ import annotations

import base64
import json
import shutil
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from wisp.furtivite import entetes
from wisp.furtivite.patches import SCRIPTS_DIR
from wisp.moteur import DriverWisp
from wisp.profils.generateur import generer_profil


@pytest.fixture
def profil():
    return generer_profil(os="linux")


# ── 1. HeadlessChrome ──────────────────────────────────────────────────


def test_nettoyer_en_tetes_couvre_ua_et_tous_les_client_hints():
    brut = {
        "user-agent": "Mozilla/5.0 HeadlessChrome/156.0.8078.4 Safari/537.36",
        "sec-ch-ua": '"HeadlessChrome";v="156", "Chromium";v="156"',
        "Sec-CH-UA-Full-Version-List": '"HeadlessChrome";v="156.0.8078.4"',
        "accept": "*/*",
    }
    propre = entetes.nettoyer_en_tetes(brut)
    assert not entetes.contient_headless(propre)
    assert propre["accept"] == "*/*"
    assert "HeadlessChrome" in brut["user-agent"]  # l'entrée n'est pas modifiée


def test_les_parametres_cdp_ne_portent_aucune_marque_headless(profil):
    p = entetes.parametres_ua_cdp(profil)
    assert "Headless" not in json.dumps(p)
    meta = p["userAgentMetadata"]
    assert {b["brand"] for b in meta["brands"]} == {"Not:A-Brand", "Chromium", "Google Chrome"}
    reelles = [b for b in meta["fullVersionList"] if not b["brand"].startswith("Not")]
    assert reelles and all(b["version"] == profil.chrome_full for b in reelles)
    assert meta["platform"] == "Linux" and meta["mobile"] is False
    assert p["userAgent"] == profil.user_agent


def test_le_lancement_impose_l_ua_du_profil(profil):
    assert entetes.argument_user_agent(profil) == f"--user-agent={profil.user_agent}"
    assert "Headless" not in entetes.argument_user_agent(profil)


# Banc réel (un Chromium sans interface, un petit serveur local) : redirection + envoi à la fermeture de la page.
class _Serveur(BaseHTTPRequestHandler):
    vues: list[dict[str, str]] = []

    def log_message(self, *a):  # silence
        pass

    def do_GET(self):  # noqa: N802
        type(self).vues.append({"chemin": self.path, **{k.lower(): v for k, v in self.headers.items()}})
        if self.path == "/saut":
            self.send_response(302)
            self.send_header("Location", "/fin")
            self.end_headers()
            return
        corps = b"""<html><body>ok<script>
        addEventListener('pagehide', () => navigator.sendBeacon('/balise', 'x'));
        </script></body></html>"""
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        self.wfile.write(corps)

    do_POST = do_GET  # noqa: N815


@pytest.mark.integration
def test_aucune_requete_ne_porte_headlesschrome_apres_redirection_et_fermeture():
    _Serveur.vues = []
    serveur = ThreadingHTTPServer(("127.0.0.1", 0), _Serveur)
    threading.Thread(target=serveur.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{serveur.server_port}"
    pilote = DriverWisp(("127.0.0.1",), {"headless": True, "interaction_post_page": False, "resoudre_defis": False})
    try:
        pilote.open()
        pilote.start_session()
        pilote.navigate(f"{base}/saut")  # redirection : le filtre `route` ne la voit pas (D-07)
        pilote.navigate(f"{base}/fin?autre=1")  # la page précédente se ferme et envoie sa balise
        pilote._page.wait_for_timeout(300)
        pilote.close_session()
    finally:
        pilote.close()
        serveur.shutdown()
    chemins = {v["chemin"] for v in _Serveur.vues}
    assert {"/saut", "/fin", "/balise"} <= chemins, chemins  # la redirection et la balise ont bien eu lieu
    fautives = [v for v in _Serveur.vues if any("HeadlessChrome" in val for val in v.values())]
    assert not fautives, [{k: v for k, v in f.items() if "Headless" in v or k == "chemin"} for f in fautives]


# ── 2. x-client-data ───────────────────────────────────────────────────


def test_x_client_data_est_stable_et_propre_au_profil():
    assert entetes.x_client_data(42) == entetes.x_client_data(42)
    assert entetes.x_client_data(42) != entetes.x_client_data(43)


def test_x_client_data_est_un_protobuf_de_variations_plausible():
    octets = base64.b64decode(entetes.x_client_data(12345))
    assert octets[0] == 0x08 and 0x18 in octets  # champ 1 répété puis champ 3, comme un Chrome de série


@pytest.mark.parametrize(
    "url,attendu",
    [
        ("https://www.google.com/recaptcha/api2/anchor", True),
        ("https://www.gstatic.com/recaptcha/releases/x/recaptcha__fr.js", True),
        ("https://www.recaptcha.net/recaptcha/api.js", True),
        ("https://google.com/", True),
        ("https://notgoogle.com/", False),
        ("https://google.com.evil.fr/", False),
        ("https://exemple.fr/?u=www.google.com", False),
    ],
)
def test_x_client_data_seulement_vers_google(url, attendu, profil):
    en_tetes = entetes.completer_en_tetes({"accept": "*/*"}, url, profil)
    assert ("x-client-data" in en_tetes) is attendu


def test_x_client_data_pas_ecrase_ni_sans_profil(profil):
    url = "https://www.google.com/"
    assert entetes.completer_en_tetes({"X-Client-Data": "abc"}, url, profil) == {"X-Client-Data": "abc"}
    assert "x-client-data" not in entetes.completer_en_tetes({}, url, None)


# ── 3. WebGPU ──────────────────────────────────────────────────────────

NODE = shutil.which("node")


def _executer_webgpu(avec_script: bool) -> dict:
    script = (Path(SCRIPTS_DIR) / "webgpu.js").read_text(encoding="utf-8")
    pilote = """
    globalThis.window = globalThis;
    class GPU { requestAdapter(options) { return Promise.resolve({info: {vendor: 'apple'}}); } }
    globalThis.GPU = GPU;
    const gpu = new GPU();
    Object.defineProperty(globalThis, 'navigator', {value: {gpu}, configurable: true});
    %s
    (async () => {
      const a = await navigator.gpu.requestAdapter();
      console.log(JSON.stringify({
        present: !!navigator.gpu, adapter: a, longueur: GPU.prototype.requestAdapter.length,
        nom: GPU.prototype.requestAdapter.name, own: Object.getOwnPropertyNames(gpu),
      }));
    })();
    """ % (script if avec_script else "")
    sortie = subprocess.run([NODE, "-e", pilote], capture_output=True, text=True, check=True, timeout=30)
    return json.loads(sortie.stdout)


@pytest.mark.skipif(NODE is None, reason="node absent")
def test_webgpu_present_mais_sans_adaptateur():
    sans = _executer_webgpu(False)
    assert sans["adapter"] is not None  # le banc voit bien la fuite sans le correctif
    avec = _executer_webgpu(True)
    assert avec["present"] is True and avec["adapter"] is None
    assert avec["longueur"] == 0 and avec["nom"] == "requestAdapter" and avec["own"] == []  # aucune trace sur l'objet


def test_webgpu_injecte_seulement_sans_carte(profil):
    class Contexte:
        def __init__(self):
            self.scripts = []

        def add_init_script(self, s):
            self.scripts.append(s)

    from wisp.furtivite.patches import injecter

    sans, avec = Contexte(), Contexte()
    injecter(sans, profil)
    injecter(avec, profil, webgpu_sans_adaptateur=True)
    assert (
        "requestAdapter" not in sans.scripts[0].split("webgl")[-1]
        or "GPU.prototype.requestAdapter" not in sans.scripts[0]
    )
    assert "GPU.prototype.requestAdapter" in avec.scripts[0]


# ── Canal de lancement (cause du HeadlessChrome de `sec-ch-ua`) ────────


@pytest.mark.parametrize(
    "options,attendu",
    [
        ({"headless": True}, "chromium"),  # identité réécrite sans interface : Chromium complet
        ({"headless": True, "channel": "chrome"}, "chrome"),  # un choix explicite n'est jamais changé
        ({"headless": False}, None),
        ({"headless": True, "identite_native": True}, None),  # identité native : rien n'est imposé
    ],
)
def test_canal_de_lancement(options, attendu):
    assert DriverWisp(("127.0.0.1",), options)._canal_de_lancement() == attendu


def test_le_canal_impose_est_declare_dans_la_configuration():
    assert DriverWisp(("127.0.0.1",), {"headless": True}).configuration()["canal_sans_interface"] == "chromium"
    assert "canal_sans_interface" not in DriverWisp(("127.0.0.1",), {"headless": False}).configuration()


# ── 4. Polices : le jeu déclaré fait foi ────────────────────────────────

# Banc Node : un « hôte » qui n'a que Arial, Menlo et Zapfino ; l'appareil prétendu déclare Arial, Calibri (absente de
# l'hôte) et pas Menlo/Zapfino (présentes sur l'hôte). Les largeurs viennent d'une table : chaque police a la sienne.
BANC_POLICES = Path(__file__).parent / "banc_polices.js"  # le script testé remplace /*SCRIPT*/


def _detecter_polices(avec_script: bool) -> dict:
    script = (Path(SCRIPTS_DIR) / "polices.js").read_text(encoding="utf-8")
    sortie = subprocess.run(
        [NODE, "-e", BANC_POLICES.read_text(encoding="utf-8").replace("/*SCRIPT*/", script if avec_script else "")],
        capture_output=True,
        text=True,
        check=True,
        timeout=30,
    )
    return json.loads(sortie.stdout)


@pytest.mark.skipif(NODE is None, reason="node absent")
def test_polices_le_banc_voit_l_hote_sans_le_correctif():
    sans = _detecter_polices(False)
    assert sans["Calibri"]["dom"] is False  # déclarée mais absente de l'hôte : non vue
    assert sans["Menlo"]["dom"] is True  # hors du jeu mais présente : vue


@pytest.mark.skipif(NODE is None, reason="node absent")
def test_polices_declaree_absente_mesuree_presente_et_hors_jeu_mesuree_absente():
    avec = _detecter_polices(True)
    for mesure in ("dom", "rect", "canvas", "check"):
        assert avec["Calibri"][mesure] is True, mesure  # déclarée, absente de l'hôte : présente
        assert avec["Segoe UI"][mesure] is True, mesure
        assert avec["Arial"][mesure] is True, mesure  # déclarée et présente : inchangée
    for mesure in ("dom", "rect", "canvas", "check"):
        assert avec["Menlo"][mesure] is False, mesure  # présente sur l'hôte, hors du jeu : absente
        assert avec["Zapfino"][mesure] is False, mesure
        assert avec["Inconnue"][mesure] is False, mesure


# ── 5. WebRTC : pas de fuite d'adresse en identité réécrite ─────────────


def test_webrtc_politique_selon_le_proxy():
    from wisp import moteur

    assert moteur.arguments_webrtc(avec_proxy=True) == ["--webrtc-ip-handling-policy=disable_non_proxied_udp"]
    assert moteur.arguments_webrtc(avec_proxy=False) == ["--webrtc-ip-handling-policy=default_public_interface_only"]


def test_webrtc_declare_dans_la_configuration(monkeypatch):
    monkeypatch.delenv("WISP_PROXY", raising=False)
    sans = DriverWisp(("*",), {"headless": True}).configuration()
    assert sans["webrtc_politique"].endswith("default_public_interface_only")
    monkeypatch.setenv("WISP_PROXY", "http://127.0.0.1:9")
    avec = DriverWisp(("*",), {"headless": True}).configuration()
    assert avec["webrtc_politique"].endswith("disable_non_proxied_udp")
    # identité native : aucun réglage ajouté
    assert "webrtc_politique" not in DriverWisp(("*",), {"identite_native": True}).configuration()
