"""Configuration commune des tests : le dossier des tests est importable (`outils_*`)."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))

# Le Chromium de Patchright est installé sur le SSD (le disque interne est presque plein) : la variable est posée
# pour toute la passe (suite complète, `-m integration`, chaque ouvrier de `pytest-xdist`, et les processus lancés
# par un test, qui l'héritent). Aucun SSD : rien n'est posé, Patchright garde son cache habituel.
import budget_exclusif  # noqa: E402
from outils_navigateurs import poser_cache_navigateurs  # noqa: E402

poser_cache_navigateurs()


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


@pytest.fixture(autouse=True)
def _cache_robots_isole(monkeypatch, tmp_path_factory):
    """Le cache de robots.txt (`outputs/robots/`) est partagé entre commandes : chaque test a le sien, vide, pour qu'un
    test ne profite jamais de la lecture d'un autre."""
    from wisp import robots_lecteur

    dossier = tmp_path_factory.mktemp("cache-robots")
    monkeypatch.setattr(robots_lecteur, "DOSSIER_CACHE", dossier)
    monkeypatch.setenv(
        "WISP_CACHE_ROBOTS", str(dossier)
    )  # les processus lancés par un test (identités, CLI) l'héritent


@pytest.fixture(autouse=True)
def _memoire_isolee(monkeypatch, tmp_path_factory):
    """La mémoire des sites (`outputs/memoire/`) est active par défaut : chaque test a la sienne, vide, et les
    processus qu'il lance l'héritent (`WISP_MEMOIRE`). Jamais d'écriture dans la mémoire du dépôt."""
    dossier = tmp_path_factory.mktemp("memoire")
    monkeypatch.setenv("WISP_MEMOIRE", str(dossier))
    return dossier


@pytest.fixture(autouse=True)
def _modeles_isoles(monkeypatch, tmp_path_factory):
    """Le registre des modèles (`outputs/modeles/`) : chaque test a le sien, vide. Jamais de modèle actif hérité."""
    dossier = tmp_path_factory.mktemp("modeles")
    monkeypatch.setenv("WISP_MODELES", str(dossier))
    return dossier


@pytest.fixture(autouse=True)
def _methodes_gardees_isolees(monkeypatch, tmp_path_factory):
    """Les méthodes gardées (`~/.local/state/wisp/methodes`, étape 8) : chaque test a les siennes, vides. Jamais de
    méthode lue ou écrite dans le dossier de l'utilisateur, jamais de variable du poste."""
    dossier = tmp_path_factory.mktemp("methodes")
    monkeypatch.setenv("WISP_METHODES", str(dossier))
    monkeypatch.delenv("XDG_STATE_HOME", raising=False)
    return dossier


@pytest.fixture(autouse=True)
def _missions_isolees(monkeypatch, tmp_path_factory):
    """Les missions (`~/.local/state/wisp/missions`) : chaque test a les siennes, vides. Jamais dans le dossier de
    l'utilisateur, jamais de mission héritée d'un autre test."""
    dossier = tmp_path_factory.mktemp("missions")
    monkeypatch.setenv("WISP_MISSIONS", str(dossier))
    return dossier


@pytest.fixture(autouse=True)
def _proxy_isole(monkeypatch):
    """Le transport rapide honore le proxy de l'environnement (`proxy_environnement`) : chaque test part **sans**
    proxy, sinon le proxy du poste (ou d'un `HTTP_PROXY` resté d'un autre essai) changerait la sortie d'un test.
    Un test qui éprouve le proxy les pose lui-même (`monkeypatch.setenv`)."""
    for variable in (
        "WISP_PROXY",
        "HTTP_PROXY",
        "HTTPS_PROXY",
        "ALL_PROXY",
        "http_proxy",
        "https_proxy",
        "all_proxy",
        "NO_PROXY",
        "no_proxy",
    ):
        monkeypatch.delenv(variable, raising=False)


@pytest.fixture(autouse=True)
def _cache_machine_isole(monkeypatch, tmp_path_factory):
    """La version de Chrome et la langue de la machine sont gardées sur disque (`entetes_locaux`) : chaque test a son
    cache, vide. Jamais d'écriture dans `outputs/cache/` du dépôt."""
    monkeypatch.setenv("WISP_CACHE_MACHINE", str(tmp_path_factory.mktemp("cache-machine")))


@pytest.hookimpl(tryfirst=True)
def pytest_runtest_setup(item):
    """Un test à budget de temps (`@pytest.mark.budget`) garde son seuil : sous `-n`, il prend le verrou exclusif
    (`budget_exclusif`) et passe seul, un par un ; un test ordinaire tient le verrou partagé pendant sa durée."""
    if not budget_exclusif.est_ouvrier():
        return
    budget = item.get_closest_marker("budget") is not None
    item._verrou_budget = budget_exclusif.ouvrir(
        budget_exclusif.chemin_du_verrou(item.config.rootpath), exclusif=budget
    )


@pytest.hookimpl(trylast=True)
def pytest_runtest_teardown(item):
    """Relâche le verrou pris par `pytest_runtest_setup` (le test a fini, ou son démarrage a échoué)."""
    descripteur = getattr(item, "_verrou_budget", None)
    if descripteur is not None:
        budget_exclusif.fermer(descripteur)
        item._verrou_budget = None
