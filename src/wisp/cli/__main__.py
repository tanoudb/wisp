"""`python -m wisp.cli` : la même commande que `wisp` (les scripts de mesure la lancent ainsi)."""

import sys

from . import main

sys.exit(main())
