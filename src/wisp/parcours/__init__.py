"""Parcours d'un site par requêtes HTTP : file, ordre, dédoublonnage, reprise, rythme, robots.txt, arrêt sur alerte.

Ce que fait `Parcours` pour une recette : partir des adresses de départ, lire chaque page (le moteur), en tirer
enregistrements et liens (`recettes.extraire`), mettre les liens neufs en file, écrire le tout page par page dans
l'état (`etat.Etat`, SQLite). Profondeur d'abord : les fiches d'une liste avant la page suivante.

Le moteur est derrière une interface simple (`Moteur.lire`) : l'étape 4 y branche le navigateur sans toucher au
parcours. La décision d'arrêt est dans `sentinelle.Sentinelle`, que l'étape 4 complète.
Format et déroulement : `docs/recherche/recolte-generale-2026-11-12.md` § 3 et § 5.

Les parties du parcours sont des modules du paquet : les entrées (`demarrage`), la récolte partagée (`partage`), les
gardes (`gardes`), les sitemaps (`sitemaps`), le branchement du lancement (`lancement`), la boucle (`boucle`), le lot
(`lot`), la page (`pages`), le traitement (`traitement`), la porte (`portes`), les repassages (`repassages`), les
requêtes HTTP (`http`), le bilan (`bilan`) ; le socle (`_base`), les options (`options`), le pilote du moteur
(`moteurs`) et l'essai (`essai`) sont à part. Les noms publics du module d'avant restent ici.
"""

from __future__ import annotations

from ..etat import canonique as canonique
from ._base import ATTENTE_APRES_ALERTE_S as ATTENTE_APRES_ALERTE_S
from ._base import ATTENTE_RETRY_MAX_S as ATTENTE_RETRY_MAX_S
from ._base import LECTURE_AVANCE_MAX as LECTURE_AVANCE_MAX
from ._base import SITEMAP_FACTEUR_PAGES as SITEMAP_FACTEUR_PAGES
from ._base import SITEMAP_PLANCHER as SITEMAP_PLANCHER
from ._base import Moteur as Moteur
from ._base import RefusParcours as RefusParcours
from ._base import Reponse as Reponse
from ._base import Verrou as Verrou
from .bilan import _Bilan
from .boucle import _Boucle
from .demarrage import _Demarrage
from .essai import Essai as Essai
from .essai import essayer as essayer
from .essai import lecteur_de_recette as lecteur_de_recette
from .essai import type_de_page as type_de_page
from .gardes import _Gardes
from .http import _Http
from .lancement import _Lancement
from .lot import _Lot
from .moteurs import MoteurDriver as MoteurDriver
from .options import SANS_ROBOTS as SANS_ROBOTS
from .options import Bilan as Bilan
from .options import Options as Options
from .options import _empreinte as _empreinte
from .options import lignes_alertes as lignes_alertes
from .options import mode_sensible_de_la_reprise as mode_sensible_de_la_reprise
from .options import nettoyer as nettoyer
from .options import pages_faites as pages_faites
from .options import proxy_masque_de as proxy_masque_de
from .options import robots_respecte_dans as robots_respecte_dans
from .pages import _Pages
from .partage import _Partage
from .portes import _Portes
from .repassages import _Repassages
from .sitemaps import _Sitemaps
from .traitement import _Traitement


class Parcours(
    _Demarrage,
    _Partage,
    _Gardes,
    _Sitemaps,
    _Lancement,
    _Boucle,
    _Lot,
    _Pages,
    _Traitement,
    _Portes,
    _Repassages,
    _Http,
    _Bilan,
):
    """Une passe de récolte, en modules : les entrées, les refus de départ, les sitemaps, le branchement du moteur
    et de la mémoire, la boucle et son lot, la page et son traitement, la porte et ses repassages, les requêtes HTTP
    et le bilan."""


__all__ = [
    "ATTENTE_APRES_ALERTE_S",
    "ATTENTE_RETRY_MAX_S",
    "Bilan",
    "Essai",
    "LECTURE_AVANCE_MAX",
    "Moteur",
    "MoteurDriver",
    "Options",
    "Parcours",
    "RefusParcours",
    "Reponse",
    "SANS_ROBOTS",
    "SITEMAP_FACTEUR_PAGES",
    "SITEMAP_PLANCHER",
    "Verrou",
    "_empreinte",
    "canonique",
    "essayer",
    "lecteur_de_recette",
    "lignes_alertes",
    "mode_sensible_de_la_reprise",
    "nettoyer",
    "pages_faites",
    "proxy_masque_de",
    "robots_respecte_dans",
    "type_de_page",
]
