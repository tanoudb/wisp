"""Configuration commune des tests : le dossier des tests est importable (`outils_*`)."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))


@pytest.fixture(autouse=True)
def _jetons_des_relais(monkeypatch):
    """Chaque relais de proxy d'identité démarré par un test inscrit son jeton (par port) dans `outils_proxy.JETONS` :
    les petits clients de test le présentent à sa place. Sans effet pour un test qui ne démarre aucun relais."""
    from outils_proxy import JETONS

    from wisp.proxy_identite import RelaisProxy

    demarrer = RelaisProxy.demarrer

    def demarrer_et_noter(self):
        port = demarrer(self)
        JETONS[port] = self.jeton
        return port

    monkeypatch.setattr(RelaisProxy, "demarrer", demarrer_et_noter)
    yield
    JETONS.clear()
