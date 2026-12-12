"""Les solveurs de défi optionnels (`wisp.solveurs`) : interface, sélection clé-gated, adaptateurs paresseux.

Aucun réseau, aucun service réel : les paquets `sursolver` et `capsolver` sont simulés ou déclarés absents.
La règle testée : sans nom et sans clé, aucun solveur n'est construit ; sans le paquet, un échec nommé.
"""

from __future__ import annotations

import builtins
import sys
from types import SimpleNamespace

from wisp.defis.descripteur import DeFi, TypeDeFi
from wisp.solveurs import NOMS, Resolution, solveur_pour
from wisp.solveurs.capsolver import CapSolverSolveur, _extraire, _tache
from wisp.solveurs.sursolver import SurSolverSolveur

DATADOME = DeFi(
    TypeDeFi.DATADOME_SLIDER,
    "datadome",
    url="https://exemple.test/a",
    captcha_url="https://captcha-datadome.test/slide",
)
TURNSTILE = DeFi(TypeDeFi.TURNSTILE, "cloudflare", url="https://exemple.test/a", sitekey="pk-publique")


# ── Sélection (clé-gated) ──────────────────────────────────────────────


def test_sans_nom_ni_cle_aucun_solveur() -> None:
    assert solveur_pour(None, None) is None


def test_sans_cle_aucun_solveur() -> None:
    assert solveur_pour("sursolver", None) is None
    assert solveur_pour("sursolver", "") is None


def test_sans_nom_aucun_solveur() -> None:
    assert solveur_pour(None, "cle") is None


def test_un_nom_inconnu_ne_construit_rien() -> None:
    assert solveur_pour("pas-un-solveur", "cle") is None


def test_les_noms_connus_sont_declares() -> None:
    assert set(NOMS) == {"sursolver", "capsolver"}


def test_solveur_pour_construit_l_adaptateur_demande() -> None:
    sur = solveur_pour("sursolver", "cle")
    assert sur is not None and sur.nom == "sursolver"
    cap = solveur_pour("capsolver", "cle")
    assert cap is not None and cap.nom == "capsolver"


# ── Adaptateur SurSolver (paquet simulé) ───────────────────────────────


def _sursolver_factice(monkeypatch, reponse):
    class FakeSurSolver:
        def __init__(self, cle):
            self.cle = cle

        def solve(self, tache):
            assert tache.get("websiteURL") == "https://exemple.test/a"
            return SimpleNamespace(solution=reponse)

    monkeypatch.setitem(sys.modules, "sursolver", SimpleNamespace(SurSolver=FakeSurSolver))


def test_sursolver_datadome_rend_le_cookie(monkeypatch) -> None:
    _sursolver_factice(monkeypatch, {"datadome": "dd-cookie-de-session"})
    resolution = SurSolverSolveur("cle").resoudre(DATADOME)
    assert resolution == Resolution(True, cookie="dd-cookie-de-session")


def test_sursolver_turnstile_rend_le_jeton(monkeypatch) -> None:
    _sursolver_factice(monkeypatch, {"token": "jeton-turnstile"})
    resolution = SurSolverSolveur("cle").resoudre(TURNSTILE)
    assert resolution == Resolution(True, jeton="jeton-turnstile")


def test_sursolver_type_non_suivi(monkeypatch) -> None:
    _sursolver_factice(monkeypatch, {"token": "x"})
    akamai = DeFi(TypeDeFi.AKAMAI, "akamai")
    assert _tache(akamai) is None
    assert SurSolverSolveur("cle").resoudre(akamai) == Resolution(False, cause="type_non_suivi")


def test_sursolver_paquet_absent(monkeypatch) -> None:
    origine = builtins.__import__

    def sans_sursolver(name, *args, **kwargs):
        if name == "sursolver":
            raise ImportError("absent pour le test")
        return origine(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", sans_sursolver)
    assert SurSolverSolveur("cle").resoudre(DATADOME) == Resolution(False, cause="paquet_absent")


def test_sursolver_refus_du_service(monkeypatch) -> None:
    class Refuse:
        def __init__(self, cle):
            pass

        def solve(self, tache):
            raise RuntimeError("quota épuisé")

    monkeypatch.setitem(sys.modules, "sursolver", SimpleNamespace(SurSolver=Refuse))
    resolution = SurSolverSolveur("cle").resoudre(TURNSTILE)
    assert resolution.reussie is False and resolution.cause == "refuse: RuntimeError"


# ── Adaptateur CapSolver (extraction pure + paquet simulé) ─────────────


def test_capsolver_extraire_datadome() -> None:
    assert _extraire(DATADOME, {"solution": {"datadome": "dd"}}) == Resolution(True, cookie="dd")


def test_capsolver_extraire_jeton() -> None:
    assert _extraire(TURNSTILE, {"solution": "jeton"}) == Resolution(True, jeton="jeton")
    assert _extraire(TURNSTILE, {"token": "jeton2"}) == Resolution(True, jeton="jeton2")


def test_capsolver_extraire_vide() -> None:
    assert _extraire(TURNSTILE, {}) == Resolution(False, cause="solution_vide")


def test_capsolver_paquet_absent(monkeypatch) -> None:
    origine = builtins.__import__

    def sans_capsolver(name, *args, **kwargs):
        if name == "capsolver":
            raise ImportError("absent pour le test")
        return origine(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", sans_capsolver)
    assert CapSolverSolveur("cle").resoudre(DATADOME) == Resolution(False, cause="paquet_absent")


# ── Compte rendu sans secret ───────────────────────────────────────────


def test_resolution_en_dict_ne_porte_pas_le_jeton_ni_le_cookie() -> None:
    reussie = Resolution(True, jeton="jeton-secret", cookie="cookie-secret")
    d = reussie.en_dict()
    assert d == {"reussie": True, "jeton": True, "cookie": True, "cause": ""}
