"""Wisp — moteur d'acquisition de données furtif et adaptatif.

`import wisp` ne charge pas le moteur : `DriverWisp` est importé au premier usage (`wisp.DriverWisp`), pour qu'un
programme qui n'embarque que les réglages (`wisp.reglages`) ou les seuils livrés n'ait besoin d'aucun paquet tiers
(patchright, parsel…). `from wisp import DriverWisp` continue de marcher.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:  # pour les lecteurs de types seulement : rien n'est importé à l'exécution
    from .moteur import DriverWisp

__all__ = ["DriverWisp", "__version__"]
__version__ = "0.2.0"


def __getattr__(nom: str) -> Any:
    """`DriverWisp` au premier usage : `import wisp` seul ne lance pas Patchright."""
    if nom == "DriverWisp":
        from .moteur import DriverWisp

        return DriverWisp
    raise AttributeError(f"module {__name__!r} n'a pas d'attribut {nom!r}")
