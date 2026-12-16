"""Le verrou des tests à budget de temps (`@pytest.mark.budget`) entre les ouvriers de `pytest-xdist`.

Sous `-n auto` (18 ouvriers), un budget de temps mesuré pendant que dix-sept autres ouvriers et leurs Chrome
occupent le poste ne tient plus : 2 ms, 5 ms, 1 s, 2 s, 10 s, 60 s. Le seuil ne change pas ; c'est la mesure qui
change de conditions. Un test marqué `budget` prend le verrou **exclusif** ; un test ordinaire prend le verrou
**partagé** (`flock`) pour toute sa durée. Le test à budget attend donc la fin des tests en cours, puis aucun autre
test ne démarre avant qu'il ait fini : il passe seul, un par un.

Seul un ouvrier xdist prend le verrou (`PYTEST_XDIST_WORKER`) : sans `-n`, les tests passent l'un après l'autre et
il n'y a rien à partager. Le verrou est un fichier de la copie de travail (`chemin_du_verrou`), sur le SSD quand
`PYTEST_DEBUG_TEMPROOT` est posé.
"""

from __future__ import annotations

import fcntl
import hashlib
import os
import tempfile
from contextlib import suppress
from pathlib import Path

ENV_OUVRIER = "PYTEST_XDIST_WORKER"
NOM_DOSSIER = "wisp-budget"


def est_ouvrier() -> bool:
    """Vrai dans un ouvrier `pytest-xdist` (`-n`) : un seul processus ne partage rien avec personne."""
    return ENV_OUVRIER in os.environ


def chemin_du_verrou(racine: Path) -> Path:
    """Le verrou d'une racine (la copie de travail) : le même pour tous ses ouvriers, un autre pour une autre copie.
    Dans `PYTEST_DEBUG_TEMPROOT` (le SSD) quand il est posé, sinon dans le dossier temporaire du poste."""
    empreinte = hashlib.sha1(str(racine.resolve()).encode("utf-8")).hexdigest()[:12]
    dossier = Path(os.environ.get("PYTEST_DEBUG_TEMPROOT") or tempfile.gettempdir()) / NOM_DOSSIER
    dossier.mkdir(parents=True, exist_ok=True)
    return dossier / f"{empreinte}.lock"


def ouvrir(chemin: Path, *, exclusif: bool) -> int:
    """Prend le verrou du chemin : exclusif pour un test à budget, partagé pour un test ordinaire. Rend le
    descripteur à passer à `fermer` ; un autre ouvrier qui tient le verrou contraire fait attendre (l'appel bloque)."""
    descripteur = os.open(chemin, os.O_RDWR | os.O_CREAT, 0o644)
    try:
        fcntl.flock(descripteur, fcntl.LOCK_EX if exclusif else fcntl.LOCK_SH)
    except BaseException:
        os.close(descripteur)
        raise
    return descripteur


def fermer(descripteur: int) -> None:
    """Relâche le verrou et ferme le descripteur : l'ouvrier qui attendait le prend."""
    with suppress(OSError):
        fcntl.flock(descripteur, fcntl.LOCK_UN)
        os.close(descripteur)
