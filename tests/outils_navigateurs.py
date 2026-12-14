"""Où les tests trouvent le Chromium de Patchright : sur le SSD quand il y est déjà installé.

Le disque interne est presque plein : les navigateurs de Patchright vivent sur le SSD, dans
`<volume>/ecosysteme-hermes/cache/ms-playwright` (l'espace de l'écosystème). Le volume se nomme
« /Volumes/ssd 1 to » — **avec une espace finale** — donc on le trouve par un motif (`ssd*`) et jamais en
l'écrivant à la main : une affectation littérale du chemin perdrait cette espace.

`poser_cache_navigateurs()` est appelée à l'import de `tests/conftest.py` : la variable
`PLAYWRIGHT_BROWSERS_PATH` est posée pour la passe entière (suite complète, `-m integration`, chaque ouvrier de
`pytest-xdist`, et les processus lancés par un test, qui l'héritent). Elle n'écrase jamais une variable déjà
posée : un appelant qui choisit son cache garde le sien. Sur un poste sans SSD, ou dans un conteneur, rien n'est
posé : Patchright garde son cache habituel.
"""

from __future__ import annotations

import os
from collections.abc import MutableMapping
from pathlib import Path

# Le parent commun des volumes montés, et le sous-dossier de l'écosystème (hors du dépôt : `cache/` y est ignoré).
RACINE_VOLUMES = Path("/Volumes")
SOUS_DOSSIER = Path("ecosysteme-hermes") / "cache" / "ms-playwright"
VARIABLE = "PLAYWRIGHT_BROWSERS_PATH"


def cache_navigateurs_ssd(racine: Path = RACINE_VOLUMES) -> Path | None:
    """Le dossier des navigateurs de Patchright sur un volume `ssd*`, s'il existe ; `None` sinon (autre poste,
    conteneur, SSD débranché : Patchright garde alors son cache habituel)."""
    for volume in sorted(racine.glob("ssd*")):
        dossier = volume / SOUS_DOSSIER
        if dossier.is_dir():
            return dossier
    return None


def poser_cache_navigateurs(
    environ: MutableMapping[str, str] = os.environ, racine: Path = RACINE_VOLUMES
) -> Path | None:
    """Pose `PLAYWRIGHT_BROWSERS_PATH` sur le cache du SSD quand il existe, sans écraser une variable déjà posée.

    Rend le dossier trouvé (celui que la variable désigne, ou `None` quand il n'y a pas de SSD)."""
    dossier = cache_navigateurs_ssd(racine)
    if dossier is not None:
        environ.setdefault(VARIABLE, str(dossier))
    return dossier
