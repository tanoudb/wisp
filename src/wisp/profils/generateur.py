"""Génération de profils navigateur réalistes et cohérents.

Chaque profil est un ensemble de propriétés qui doivent être cohérentes entre elles :
le GPU annoncé correspond à l'OS et au nombre de cœurs, la résolution au type de machine,
les fonts à l'OS, la mémoire au GPU, etc. Un détecteur qui corrèle ces signaux ne doit
trouver aucune incohérence.
"""

from __future__ import annotations

import hashlib
import random
import subprocess
import sys
from dataclasses import dataclass

# ── Machines réalistes (OS + GPU + cœurs + mémoire + écran) ───────────


@dataclass(frozen=True)
class ProfilMachine:
    """Configuration matérielle cohérente d'une vraie machine."""

    os: str
    os_versions: list[str]
    gpu_vendor: str
    gpu_renderer: str
    hw_concurrency: int
    device_memory: int
    resolutions: list[tuple[int, int, float]]


MACHINES: list[ProfilMachine] = [
    # ── macOS ─────────────────────────────────────────────────────────
    ProfilMachine(
        "macos",
        ["14.4.1", "14.6.0", "15.0.0", "15.1.0"],
        "Google Inc. (Apple)",
        "ANGLE (Apple, ANGLE Metal Renderer: Apple M1, Unspecified Version)",
        8,
        8,
        [(1440, 900, 2.0), (1920, 1080, 2.0), (2560, 1440, 2.0)],
    ),
    ProfilMachine(
        "macos",
        ["14.4.1", "14.6.0", "15.0.0", "15.1.0"],
        "Google Inc. (Apple)",
        "ANGLE (Apple, ANGLE Metal Renderer: Apple M1 Pro, Unspecified Version)",
        10,
        8,
        [(1512, 982, 2.0), (1728, 1117, 2.0), (1920, 1080, 2.0), (2560, 1440, 2.0)],
    ),
    ProfilMachine(
        "macos",
        ["14.6.0", "15.0.0", "15.1.0"],
        "Google Inc. (Apple)",
        "ANGLE (Apple, ANGLE Metal Renderer: Apple M2, Unspecified Version)",
        8,
        8,
        [(1440, 900, 2.0), (1512, 982, 2.0), (1920, 1080, 2.0)],
    ),
    ProfilMachine(
        "macos",
        ["14.6.0", "15.0.0", "15.1.0"],
        "Google Inc. (Apple)",
        "ANGLE (Apple, ANGLE Metal Renderer: Apple M2 Pro, Unspecified Version)",
        12,
        8,
        [(1512, 982, 2.0), (1728, 1117, 2.0), (2560, 1440, 2.0)],
    ),
    ProfilMachine(
        "macos",
        ["14.6.0", "15.0.0", "15.1.0"],
        "Google Inc. (Apple)",
        "ANGLE (Apple, ANGLE Metal Renderer: Apple M3, Unspecified Version)",
        8,
        8,
        [(1512, 982, 2.0), (1728, 1117, 2.0), (1920, 1080, 2.0)],
    ),
    ProfilMachine(
        "macos",
        ["15.0.0", "15.1.0"],
        "Google Inc. (Apple)",
        "ANGLE (Apple, ANGLE Metal Renderer: Apple M3 Pro, Unspecified Version)",
        12,
        8,
        [(1512, 982, 2.0), (1728, 1117, 2.0), (2560, 1440, 2.0)],
    ),
    ProfilMachine(
        "macos",
        ["15.0.0", "15.1.0"],
        "Google Inc. (Apple)",
        "ANGLE (Apple, ANGLE Metal Renderer: Apple M4, Unspecified Version)",
        10,
        8,
        [(1512, 982, 2.0), (1728, 1117, 2.0), (2560, 1440, 2.0)],
    ),
    ProfilMachine(
        "macos",
        ["15.1.0"],
        "Google Inc. (Apple)",
        "ANGLE (Apple, ANGLE Metal Renderer: Apple M5 Pro, Unspecified Version)",
        18,
        8,
        [(1512, 982, 2.0), (1728, 1117, 2.0), (2560, 1440, 2.0)],
    ),
    # ── Windows — desktop NVIDIA ──────────────────────────────────────
    ProfilMachine(
        "windows",
        ["10.0"],
        "Google Inc. (NVIDIA)",
        "ANGLE (NVIDIA, NVIDIA GeForce RTX 3060 Direct3D11 vs_5_0 ps_5_0, D3D11)",
        8,
        8,
        [(1920, 1080, 1.0), (1920, 1080, 1.25), (2560, 1440, 1.0)],
    ),
    ProfilMachine(
        "windows",
        ["10.0"],
        "Google Inc. (NVIDIA)",
        "ANGLE (NVIDIA, NVIDIA GeForce RTX 3070 Direct3D11 vs_5_0 ps_5_0, D3D11)",
        8,
        8,
        [(1920, 1080, 1.0), (2560, 1440, 1.0), (2560, 1440, 1.25)],
    ),
    ProfilMachine(
        "windows",
        ["10.0"],
        "Google Inc. (NVIDIA)",
        "ANGLE (NVIDIA, NVIDIA GeForce RTX 4060 Direct3D11 vs_5_0 ps_5_0, D3D11)",
        16,
        8,
        [(1920, 1080, 1.0), (2560, 1440, 1.0), (2560, 1440, 1.25)],
    ),
    ProfilMachine(
        "windows",
        ["10.0"],
        "Google Inc. (NVIDIA)",
        "ANGLE (NVIDIA, NVIDIA GeForce RTX 4070 Direct3D11 vs_5_0 ps_5_0, D3D11)",
        16,
        8,
        [(2560, 1440, 1.0), (2560, 1440, 1.25), (3840, 2160, 1.5)],
    ),
    # ── Windows — desktop AMD ─────────────────────────────────────────
    ProfilMachine(
        "windows",
        ["10.0"],
        "Google Inc. (AMD)",
        "ANGLE (AMD, AMD Radeon RX 7600 Direct3D11 vs_5_0 ps_5_0, D3D11)",
        8,
        8,
        [(1920, 1080, 1.0), (2560, 1440, 1.0)],
    ),
    # ── Windows — laptop Intel ────────────────────────────────────────
    ProfilMachine(
        "windows",
        ["10.0"],
        "Google Inc. (Intel)",
        "ANGLE (Intel, Intel(R) UHD Graphics 770 Direct3D11 vs_5_0 ps_5_0, D3D11)",
        8,
        8,
        [(1920, 1080, 1.0), (1920, 1080, 1.25)],
    ),
    ProfilMachine(
        "windows",
        ["10.0"],
        "Google Inc. (Intel)",
        "ANGLE (Intel, Intel(R) Iris(R) Xe Graphics Direct3D11 vs_5_0 ps_5_0, D3D11)",
        4,
        4,
        [(1366, 768, 1.0), (1536, 864, 1.25), (1920, 1080, 1.0)],
    ),
    # ── Linux — serveur / desktop ────────────────────────────────────
    # Intel intégré
    ProfilMachine(
        "linux",
        ["x86_64"],
        "Mesa",
        "Mesa Intel(R) UHD Graphics 630 (CFL GT2)",
        8,
        8,
        [(1920, 1080, 1.0), (2560, 1440, 1.0)],
    ),
    ProfilMachine(
        "linux", ["x86_64"], "Mesa", "Mesa Intel(R) Xe Graphics (TGL GT2)", 8, 8, [(1920, 1080, 1.0), (2560, 1440, 1.0)]
    ),
    ProfilMachine(
        "linux",
        ["x86_64"],
        "Mesa",
        "Mesa Intel(R) UHD Graphics 770 (ADL-S GT1)",
        8,
        8,
        [(1920, 1080, 1.0), (2560, 1440, 1.0)],
    ),
    # NVIDIA dédié
    ProfilMachine(
        "linux",
        ["x86_64"],
        "Google Inc. (NVIDIA)",
        "ANGLE (NVIDIA, NVIDIA GeForce RTX 3060/PCIe/SSE2, OpenGL 4.6.0)",
        16,
        8,
        [(1920, 1080, 1.0), (2560, 1440, 1.0), (3840, 2160, 2.0)],
    ),
    ProfilMachine(
        "linux",
        ["x86_64"],
        "Google Inc. (NVIDIA)",
        "ANGLE (NVIDIA, NVIDIA GeForce RTX 4070/PCIe/SSE2, OpenGL 4.6.0)",
        16,
        16,
        [(2560, 1440, 1.0), (3840, 2160, 1.5)],
    ),
    ProfilMachine(
        "linux",
        ["x86_64"],
        "Google Inc. (NVIDIA)",
        "ANGLE (NVIDIA, NVIDIA Tesla T4/PCIe/SSE2, OpenGL 4.6.0)",
        8,
        8,
        [(1920, 1080, 1.0)],
    ),
    # AMD dédié
    ProfilMachine(
        "linux",
        ["x86_64"],
        "Mesa",
        "Mesa AMD Radeon RX 6700 XT (navi22, LLVM 17.0.6, DRM 3.57)",
        16,
        8,
        [(1920, 1080, 1.0), (2560, 1440, 1.0)],
    ),
    ProfilMachine(
        "linux",
        ["x86_64"],
        "Mesa",
        "Mesa AMD Radeon Pro W6800 (navi21, LLVM 17.0.6, DRM 3.57)",
        16,
        16,
        [(2560, 1440, 1.0), (3840, 2160, 1.5)],
    ),
]

CHROME_VERSIONS = [
    ("129", "129.0.6668.100"),
    ("130", "130.0.6723.116"),
    ("131", "131.0.6778.85"),
    ("132", "132.0.6834.57"),
    ("133", "133.0.6943.53"),
    ("134", "134.0.6998.35"),
]

LOCALES: list[tuple[str, str, str]] = [
    ("fr-FR", "fr-FR,fr;q=0.9,en-US;q=0.8,en;q=0.7", "Europe/Paris"),
    ("en-US", "en-US,en;q=0.9", "America/New_York"),
    ("en-US", "en-US,en;q=0.9", "America/Chicago"),
    ("en-US", "en-US,en;q=0.9", "America/Los_Angeles"),
    ("en-GB", "en-GB,en;q=0.9,en-US;q=0.8", "Europe/London"),
    ("de-DE", "de-DE,de;q=0.9,en-US;q=0.8,en;q=0.7", "Europe/Berlin"),
    ("es-ES", "es-ES,es;q=0.9,en-US;q=0.8,en;q=0.7", "Europe/Madrid"),
]

FONTS_PAR_OS: dict[str, list[str]] = {
    "macos": [
        "Arial",
        "Helvetica",
        "Helvetica Neue",
        "Times New Roman",
        "Courier New",
        "Georgia",
        "Verdana",
        "Trebuchet MS",
        "Lucida Grande",
        "Menlo",
        "Monaco",
        "SF Pro",
        "SF Mono",
        "Futura",
        "Optima",
        "Palatino",
        "American Typewriter",
        "Avenir",
        "Avenir Next",
        "Gill Sans",
    ],
    "windows": [
        "Arial",
        "Helvetica",
        "Times New Roman",
        "Courier New",
        "Georgia",
        "Verdana",
        "Trebuchet MS",
        "Tahoma",
        "Segoe UI",
        "Calibri",
        "Cambria",
        "Consolas",
        "Lucida Console",
        "Impact",
        "Comic Sans MS",
        "Candara",
        "Constantia",
        "Corbel",
        "Franklin Gothic Medium",
    ],
    "linux": [
        "Arial",
        "Helvetica",
        "Times New Roman",
        "Courier New",
        "DejaVu Sans",
        "DejaVu Serif",
        "DejaVu Sans Mono",
        "Liberation Sans",
        "Liberation Serif",
        "Liberation Mono",
        "Noto Sans",
        "Noto Serif",
        "Ubuntu",
        "Ubuntu Mono",
    ],
}

WEBGL_EXTENSIONS = [
    "ANGLE_instanced_arrays",
    "EXT_blend_minmax",
    "EXT_color_buffer_half_float",
    "EXT_disjoint_timer_query",
    "EXT_float_blend",
    "EXT_frag_depth",
    "EXT_shader_texture_lod",
    "EXT_texture_compression_bptc",
    "EXT_texture_compression_rgtc",
    "EXT_texture_filter_anisotropic",
    "EXT_sRGB",
    "KHR_parallel_shader_compile",
    "OES_element_index_uint",
    "OES_fbo_render_mipmap",
    "OES_standard_derivatives",
    "OES_texture_float",
    "OES_texture_float_linear",
    "OES_texture_half_float",
    "OES_texture_half_float_linear",
    "OES_vertex_array_object",
    "WEBGL_color_buffer_float",
    "WEBGL_compressed_texture_s3tc",
    "WEBGL_compressed_texture_s3tc_srgb",
    "WEBGL_debug_renderer_info",
    "WEBGL_debug_shaders",
    "WEBGL_depth_texture",
    "WEBGL_draw_buffers",
    "WEBGL_lose_context",
    "WEBGL_multi_draw",
]


# Jeton de plateforme d'un UA de Chrome réel : sur Mac, la version de macOS est figée à `10_15_7` (réduction d'UA)
# quelle que soit la vraie version, qui passe par UA-CH `platformVersion` (`os_version`) ; sous Linux, Chrome écrit
# l'architecture. Un Windows garde sa version (`Windows NT 10.0; Win64; x64`), lue dans le profil.
# Windows : la version de `Windows NT` est figée (`10.0`) depuis Chrome 110, comme le jeton du Mac ; le profil
# y met la sienne (`os_version`), l'identité native sans interface prend celui-ci.
JETONS_PLATEFORME = {
    "macos": "Macintosh; Intel Mac OS X 10_15_7",
    "linux": "X11; Linux x86_64",
    "windows": "Windows NT 10.0; Win64; x64",
}


# Ce qu'une fenêtre de Chrome prend à l'écran hors de la page (barre de titre, onglets, adresse), par OS :
# les mêmes marges que Playwright pose autour d'un viewport (`insets` de `setWindowBounds`).
HAUTEUR_FENETRE_HORS_PAGE = {"macos": 80, "windows": 88, "linux": 85}


def jeton_plateforme(os_: str) -> str:
    """Jeton de plateforme d'un UA de Chrome pour cet OS (voir `JETONS_PLATEFORME` ; Windows dépend du profil)."""
    return JETONS_PLATEFORME[os_]


def ua_plateforme(jeton: str, version: str) -> str:
    """UA d'un Chrome de bureau : le jeton de plateforme et la version réduite (`<major>.0.0.0`)."""
    return f"Mozilla/5.0 ({jeton}) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/{version} Safari/537.36"


@dataclass
class ProfilNavigateur:
    """Profil complet et cohérent d'un navigateur simulé."""

    nom: str
    os: str
    os_version: str
    chrome_major: str
    chrome_full: str
    gpu_vendor: str
    gpu_renderer: str
    screen_width: int
    screen_height: int
    device_pixel_ratio: float
    locale: str
    accept_language: str
    timezone: str
    fonts: list[str]
    webgl_extensions: list[str]
    hardware_concurrency: int
    device_memory: int
    canvas_seed: int
    audio_seed: int
    user_agent: str = ""
    platform: str = ""
    platform_name: str = ""
    sec_ch_ua: str = ""
    sec_ch_ua_platform: str = ""
    webgpu_mode: str = "spoofie"
    webgpu_gpu: dict | None = None

    def __post_init__(self) -> None:
        if not self.user_agent:
            self.user_agent = self._construire_ua()
        if not self.platform:
            self.platform = self._plateforme()
        if not self.platform_name:
            self.platform_name = {"macos": "macOS", "windows": "Windows", "linux": "Linux"}[self.os]
        if not self.sec_ch_ua:
            self.sec_ch_ua = self._client_hints()
        if not self.sec_ch_ua_platform:
            self.sec_ch_ua_platform = self._plateforme_hints()

    def version_ua(self) -> str:
        """Version Chrome telle qu'un vrai Chrome l'écrit dans l'UA : réduite à `<major>.0.0.0` (réduction d'UA).
        Le build complet (`chrome_full`) ne vit que dans `sec-ch-ua-full-version-list` / UA-CH."""
        return f"{self.chrome_major}.0.0.0"

    def _construire_ua(self) -> str:
        if self.os == "windows":
            return ua_plateforme(f"Windows NT {self.os_version}; Win64; x64", self.version_ua())
        return ua_plateforme(jeton_plateforme(self.os), self.version_ua())

    def reconcilier_chrome(self, chrome_major: str, chrome_full: str) -> None:
        """Aligne la version Chrome annoncée (UA + client hints) sur le Chromium réellement lancé."""
        self.chrome_major = chrome_major
        self.chrome_full = chrome_full
        self.user_agent = self._construire_ua()
        self.sec_ch_ua = self._client_hints()

    def _plateforme(self) -> str:
        return {"macos": "MacIntel", "windows": "Win32", "linux": "Linux x86_64"}[self.os]

    def _client_hints(self) -> str:
        m = self.chrome_major
        return f'"Not:A-Brand";v="8", "Chromium";v="{m}", "Google Chrome";v="{m}"'

    def _plateforme_hints(self) -> str:
        return {"macos": '"macOS"', "windows": '"Windows"', "linux": '"Linux"'}[self.os]

    def viewport(self) -> dict[str, int]:
        """La zone d'affichage de la fenêtre : au plus 1920x1080, et sous l'écran du profil.

        Une fenêtre garde ses barres (titre, onglets, adresse) : sa zone d'affichage est plus courte que
        l'écran de `HAUTEUR_FENETRE_HORS_PAGE` (mesuré : 80 px sous macOS). Sans cette marge, `outerHeight`
        dépasse `screen.height` — une fenêtre plus haute que l'écran, qu'aucun Chrome réel n'affiche.
        """
        w = min(self.screen_width, 1920)
        h = min(self.screen_height - HAUTEUR_FENETRE_HORS_PAGE[self.os], 1080)
        return {"width": w, "height": max(h, 320)}

    def digest(self) -> str:
        cle = f"{self.nom}:{self.canvas_seed}:{self.audio_seed}"
        return hashlib.sha256(cle.encode()).hexdigest()[:16]

    def en_dict(self) -> dict:
        return {
            "nom": self.nom,
            "os": self.os,
            "os_version": self.os_version,
            "chrome_major": self.chrome_major,
            "chrome_full": self.chrome_full,
            "gpu_vendor": self.gpu_vendor,
            "gpu_renderer": self.gpu_renderer,
            "screen_width": self.screen_width,
            "screen_height": self.screen_height,
            "device_pixel_ratio": self.device_pixel_ratio,
            "locale": self.locale,
            "accept_language": self.accept_language,
            "timezone": self.timezone,
            "fonts": self.fonts,
            "webgl_extensions": self.webgl_extensions,
            "hardware_concurrency": self.hardware_concurrency,
            "device_memory": self.device_memory,
            "canvas_seed": self.canvas_seed,
            "audio_seed": self.audio_seed,
            "user_agent": self.user_agent,
            "platform": self.platform,
            "platform_name": self.platform_name,
            "sec_ch_ua": self.sec_ch_ua,
            "sec_ch_ua_platform": self.sec_ch_ua_platform,
            "webgpu_mode": self.webgpu_mode,
            "webgpu_gpu": self.webgpu_gpu,
        }

    @classmethod
    def de_dict(cls, d: dict) -> ProfilNavigateur:
        return cls(**d)


def _webgpu_depuis_renderer(gpu_renderer: str) -> dict:
    """Déduit les champs GPUAdapterInfo du renderer WebGL ANGLE.

    Chrome expose le même GPU dans WebGL (via ANGLE) et dans WebGPU. Les champs WebGPU
    (vendor, architecture, device, description) sont déduits du renderer pour cohérence.
    """
    r = gpu_renderer
    if "Apple" in r:
        nom = r.split("ANGLE Metal Renderer: ")[-1].rstrip(", Unspecified Version)")
        return {"vendor": "apple", "architecture": "common-3", "device": "", "description": nom}
    if "NVIDIA" in r:
        nom = r.split("NVIDIA, ")[-1].split(" Direct3D11")[0].split(" OpenGL")[0].split("/PCIe")[0]
        return {"vendor": "nvidia", "architecture": "", "device": "", "description": nom}
    if "AMD" in r:
        if "Mesa" in r:
            nom = r.split("Mesa ")[-1].split(" (")[0]
        else:
            nom = r.split("AMD, ")[-1].split(" Direct3D11")[0]
        return {"vendor": "amd", "architecture": "", "device": "", "description": nom}
    if "Intel" in r:
        if "Mesa" in r:
            nom = r.split("Mesa ")[-1].split(" (")[0]
        else:
            nom = r.split("Intel, ")[-1].split(" Direct3D11")[0]
        return {"vendor": "intel", "architecture": "", "device": "", "description": nom}
    return {"vendor": "", "architecture": "", "device": "", "description": ""}


def _gpu_hote() -> str | None:
    """Détecte le chipset GPU de la machine hôte (macOS uniquement)."""
    if sys.platform != "darwin":
        return None
    try:
        out = subprocess.check_output(
            ["system_profiler", "SPDisplaysDataType"],
            text=True,
            timeout=5,
        )
        for ligne in out.splitlines():
            if "Chipset Model" in ligne:
                return ligne.split(":", 1)[1].strip()
    except Exception:
        pass
    return None


def generer_profil(nom: str | None = None, os: str | None = None, rng: random.Random | None = None) -> ProfilNavigateur:
    """Génère un profil navigateur complet et cohérent.

    Tous les signaux sont corrélés via la table MACHINES : le GPU, les cœurs,
    la mémoire et la résolution d'écran correspondent à une vraie configuration.
    Sur macOS avec Metal, le GPU réel est exposé par Chrome via ANGLE — le profil
    doit correspondre au matériel réel pour éviter une incohérence GPU détectable.
    """
    r = rng or random.Random()

    # Filtrer par OS si demandé (fallback sur toutes les machines si l'OS est inconnu)
    candidates = ([m for m in MACHINES if m.os == os] or MACHINES) if os else MACHINES

    # Sur macOS, filtrer aussi par GPU réel : Chrome expose le renderer ANGLE natif
    # (Metal) et un profil M3 sur un M5 Pro réel serait incohérent.
    if os == "macos":
        gpu = _gpu_hote()
        if gpu:
            gpu_match = [m for m in candidates if gpu in m.gpu_renderer]
            if gpu_match:
                candidates = gpu_match

    machine = r.choice(candidates)

    os_version = r.choice(machine.os_versions)
    chrome_major, chrome_full = r.choice(CHROME_VERSIONS)
    screen_w, screen_h, dpr = r.choice(machine.resolutions)
    locale, accept_lang, tz = r.choice(LOCALES)
    fonts = FONTS_PAR_OS[machine.os][:]
    r.shuffle(fonts)
    canvas_seed = r.randint(0, 0x7FFFFFFF)
    audio_seed = r.randint(0, 0x7FFFFFFF)

    if nom is None:
        nom = f"profil-{hashlib.sha256(r.randbytes(16)).hexdigest()[:8]}"

    return ProfilNavigateur(
        nom=nom,
        os=machine.os,
        os_version=os_version,
        chrome_major=chrome_major,
        chrome_full=chrome_full,
        gpu_vendor=machine.gpu_vendor,
        gpu_renderer=machine.gpu_renderer,
        screen_width=screen_w,
        screen_height=screen_h,
        device_pixel_ratio=dpr,
        locale=locale,
        accept_language=accept_lang,
        timezone=tz,
        fonts=fonts,
        webgl_extensions=WEBGL_EXTENSIONS[:],
        hardware_concurrency=machine.hw_concurrency,
        device_memory=machine.device_memory,
        canvas_seed=canvas_seed,
        audio_seed=audio_seed,
        webgpu_mode="spoofie",
        webgpu_gpu=_webgpu_depuis_renderer(machine.gpu_renderer),
    )
