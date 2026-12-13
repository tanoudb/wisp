"""Le clic sur la case Turnstile se fait dans la frame du widget (jamais au centre de l'iframe).

Le widget du défi est un iframe géré par Playwright : `query_selector('iframe')` ne le voit
pas toujours, et le centre de l'iframe tombe sur le texte, pas sur la case. Mesuré sur
`https://nopecha.com/demo/turnstile` : le clic au centre restait sans effet, le clic sur
l'`input` de la frame rend « Succès ! ».
"""

from __future__ import annotations

from wisp.defis import cloudflare


class _CaseDouble:
    def __init__(self, clics: list[str]) -> None:
        self._clics = clics
        self._clic = False

    def count(self) -> int:
        return 1

    def is_visible(self) -> bool:
        return True

    def bounding_box(self) -> dict:
        return {"x": 200.0, "y": 112.0, "width": 30.0, "height": 30.0}

    def click(self, timeout=None) -> None:
        self._clic = True
        self._clics.append("case")


class _LocatorDouble:
    def __init__(self, case: _CaseDouble) -> None:
        self.first = case


class _FrameDouble:
    url = "https://challenges.cloudflare.com/cdn-cgi/challenge-platform/h/b/turnstile/f/av0/"

    def __init__(self, clics: list[str], texte: str = "") -> None:
        self._clics = clics
        self._texte = texte
        self._case = _CaseDouble(clics)

    def locator(self, selecteur: str) -> _LocatorDouble:
        return _LocatorDouble(self._case)

    def evaluate(self, script: str):
        return self._texte


class _SourisDouble:
    def __init__(self) -> None:
        self.points: list[tuple[float, float]] = []

    def deplacer_vers(self, x: float, y: float) -> None:
        self.points.append((x, y))


class _PageDouble:
    def __init__(self, frames: list, clics: list[str]) -> None:
        self.frames = frames
        self.clics = clics

    def title(self) -> str:
        return "NopeCHA - Turnstile Demo"

    def query_selector(self, selecteur: str):
        return None

    def evaluate(self, script: str):
        return "Cloudflare Turnstile\nMore info"

    @property
    def mouse(self):
        page = self

        class _Mouse:
            def click(self, x: float, y: float) -> None:
                page.clics.append(f"page:{x:.0f}:{y:.0f}")

        return _Mouse()


def test_le_clic_se_fait_sur_la_case_de_la_frame() -> None:
    clics: list[str] = []
    page = _PageDouble([_FrameDouble(clics)], clics)
    assert cloudflare._cliquer_case(page) is True
    assert clics == ["case"]


def test_la_case_validee_rend_la_page_resolue() -> None:
    clics: list[str] = []
    frame = _FrameDouble(clics, texte="☑ Succès !")
    page = _PageDouble([frame], clics)
    assert cloudflare._succes_dans_les_frames(page) is True
    assert cloudflare.est_page_defi(page) is False


def test_une_page_sans_case_retombe_sur_l_iframe_du_dom() -> None:
    clics: list[str] = []

    class _IframeDouble:
        def bounding_box(self) -> dict:
            return {"x": 10.0, "y": 20.0, "width": 100.0, "height": 40.0}

    class _PageAvecIframe(_PageDouble):
        def query_selector(self, selecteur: str):
            return _IframeDouble()

        def title(self) -> str:
            return "Just a moment..."

    page = _PageAvecIframe([], clics)
    assert cloudflare._cliquer_case(page) is True
    assert len(page.clics) == 1 and page.clics[0].startswith("page:")
