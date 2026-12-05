"""Brouillon : lance un faux site marchand du banc et affiche la sortie de la commande."""

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tests"))
from banc_marchands import SITES, ServeurMarchand  # noqa: E402

from wisp import cli  # noqa: E402

nom = sys.argv[1]
with ServeurMarchand(SITES[nom]) as serveur:
    code = cli.main([serveur.site.demande, f"{serveur.racine}{serveur.site.depart}", "--sortie", tempfile.mkdtemp(prefix=f"voir-{nom}-")])
    print("CODE", code)
