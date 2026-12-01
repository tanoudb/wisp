"""`python -m wisp` : la même commande que `wisp`."""

import sys

from .cli import main

sys.exit(main())
