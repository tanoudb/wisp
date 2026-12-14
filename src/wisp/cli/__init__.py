"""La commande `wisp` : un module par groupe de commandes.

- `profiler` : le profil d'un site avant de le récolter, son plan de méthodes et son essai ;
- `recette` : un brouillon de recette proposé par un modèle local (`recette proposer`) ;
- `recolte` : lancer, reprendre, décrire, essayer, noter et veiller (`recolte/`, un module par action) ;
- `memoire` : la mémoire des sites (`memoire/commandes.py`) et la mémoire des méthodes ;
- `modele` : les modèles de décision appris (`ia/commandes.py`, `encodeurs/registre.py`) ;
- `mission` : les missions gardées hors du dépôt (`mission.py`).

Autour d'eux : `demande.py` (la commande sans groupe, `wisp "<demande>" <adresse>`), `parser.py` (le parser des
groupes, `GROUPES` et `main`), `executer.py` (l'aiguillage par groupe), `options.py` (les options des parsers et la
mise en forme de l'aide), `moteurs.py` (le moteur d'une commande et son lecteur de robots.txt), `commun.py` (les
aides de plusieurs groupes).

Un branchement fin sur `wisp.parcours` (le travail) : lecture de la recette, choix du moteur, affichage, codes de
sortie :
- 0 : tout s'est bien passé (récolte terminée ou limite de pages atteinte, état affiché, page lue, notation
  réussie) ;
- 1 : alerte ou arrêt (récolte arrêtée sur un signe d'alerte, interrompue, notation sous le seuil, page non lue,
  erreur inattendue) : l'état est gardé, `wisp recolte reprendre <nom>` continue ;
- 2 : erreur d'usage, refusée avant toute requête (option inconnue ou incompatible, recette invalide ou sans
  autorisation, `robots.txt`, verrou pris, récolte introuvable, identité refusée).

Où vont les fichiers : `outputs/recoltes/<nom de la recette>/` à la racine du dépôt (`--sortie` pour un autre dossier).
Format de la recette : `docs/recettes.md`.
"""

from __future__ import annotations

from ..reglages import charger
from .commun import ALERTE, MOTEURS, NOM_SENSIBLE, OK, USAGE
from .demande import construire_parser_demande
from .executer import executer
from .parser import EPILOGUE, GROUPES, construire_parser, main

__all__ = [
    "ALERTE",
    "EPILOGUE",
    "GROUPES",
    "MOTEURS",
    "NOM_SENSIBLE",
    "OK",
    "USAGE",
    "charger",
    "construire_parser",
    "construire_parser_demande",
    "executer",
    "main",
]
