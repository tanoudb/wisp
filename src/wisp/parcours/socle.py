"""Le contrat commun des modules du parcours : ce qu'un module pose et ce qu'un autre lit ou appelle.

Le parcours est assemblé (`Parcours`, dans `__init__`) de treize modules, et aucun d'eux ne voit les attributs ni
les méthodes des autres : sans ce contrat, un module qui appelle `self._evenement(…)` d'un autre module ne se
vérifie pas, et pyright y voit une erreur. Ce fichier redit une fois les attributs (avec leur type) et les
méthodes que les modules partagent ; chacun hérite de `Socle`, et sa propre définition l'emporte (elle est
déclarée après dans l'ordre des classes). Une signature qui change d'un côté sans l'autre est signalée
(`reportIncompatibleMethodOverride`), donc ce contrat ne peut pas se périmer en silence.
"""

from __future__ import annotations

import random
import threading
from collections import deque
from collections.abc import Callable, Iterable, Mapping, Sequence
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:  # types seulement : ces modules importent `socle`, un import à l'exécution ferait un cycle
    from ..etat import Etat, Page
    from ..extraction import Signatures
    from ..lecture import PlanDeLecture
    from ..memoire.producteur import Producteur
    from ..recettes import Recette
    from ..reglage_defis import ReglageDefis
    from ..robots import Robots
    from ..robots_lecteur import LecteurRobots
    from ..rythme import Cadence
    from ..sentinelle import Alerte, Sentinelle
    from ..sources import BudgetVolume, SourceCandidate
    from ._base import Moteur, Reponse
    from .options import Bilan, Options


class Socle:
    """Les attributs et les méthodes que les modules du parcours partagent (rien n'est exécuté ici)."""

    # ═══ Posés par `_Demarrage.__init__`, lus partout ════════════════════════════════════════════
    recette: Recette
    texte_recette: str
    chemin_recette: str
    empreinte: str
    moteur: Moteur
    dossier: Path
    options: Options
    _ecran: Callable[[str], None]
    _horloge: Callable[[], float]
    _dormir: Callable[[float], None]
    _murale: Callable[[], float]  # l'heure murale (date d'un `Retry-After`)
    _alea: random.Random
    _horodatage: Callable[[], str]
    _robots: dict[str, Robots]
    _robots_resume: dict[str, dict[str, Any]]
    _robots_texte: dict[str, str]
    _lecteur: LecteurRobots | None
    _meme_ip_notee: bool
    _alerte_sitemap: Alerte | None
    _requetes_sitemap: int
    _courante: Page | None
    _options_reprise: str
    _decalage: int
    # Lecture humaine (`Options.lecture`) : plan de la visite, pages revues, attente cumulée.
    _plan: PlanDeLecture | None
    _liste: Page | None
    _feuilles: list[Page]
    _relectures: list[dict[str, Any]]
    _pause_totale: float
    _duree_voulue: float
    # Récolte partagée entre identités (`visiter_partage`) et refus d'une ressource de la page.
    _identite_partage: str | None
    _refus_ressource_vu: Alerte | None
    _reservee: Page | None
    # Concurrence (`concurrence` de la recette, moteur http) : pages prises ensemble, lectures lancées, fils.
    _lot: deque[Page]
    _prelues: dict[str, Future[Reponse | None]]
    _entetes_passe: dict[str, dict[str, str]]
    _fins: frozenset[int]
    _refus_recu: threading.Event
    _fils: ThreadPoolExecutor | None
    _largeur: int
    _restant: int | None
    _largeur_depart: int
    _epoque: int
    _epoques: dict[str, int]
    _epoque_de_la_lecture: int
    _debut_visite: str
    _cloture_partagee: bool
    _lues_identite_debut: tuple[int, int]
    _pauses_humaines: list[dict[str, Any]]
    # Mémoire des sites (`_ouvrir_memoire`), son cran et ce que les règles y ont lu.
    _memoire: Producteur | None
    _cran_memoire: str
    _lues: tuple[Any, Any]
    _faits_cache: dict[tuple[str, str], Any]
    _multiplicateur_max: float
    # Partie 2 : le décideur appris (aucun par défaut) et la collecte à exploration de ce lancement.
    _decideur: Any
    _exploration: Any

    # ═══ Posés par `_Boucle._preparer` (état d'une passe) ════════════════════════════════════════
    _debut: float
    _etat: Etat
    _passe: int
    _sentinelle: Sentinelle
    _cadence: Cadence
    _signatures: Signatures
    _plafonds: dict[str, int]
    _ignores: list[str]
    _sans: set[str]
    _hotes: tuple[str, ...]
    _base: int
    _incrementale: bool
    _lues_debut: int
    _echecs_debut: int
    _premiere_page: bool
    _porte: dict[str, Any] | None
    _alerte_en_premiere: bool
    _repasser: bool
    _repassages: list[dict[str, Any]]
    _dernier_passage: str
    _rafale: tuple[str, int] | None
    _entree_par_la_liste: bool
    # Multi-source (`Options.budget`, `Options.sources_ordre`, `Options.source_courante`) : le budget de volume par
    # hôte (chaque page demandée y est comptée) et les sources candidates, dans l'ordre de `selectionner`.
    _budget: BudgetVolume | None
    _sources_ordre: tuple[SourceCandidate, ...]
    _source_courante: str | None

    # ═══ Les méthodes d'un module qu'un autre appelle ═════════════════════════════════════════════
    def _a_revisiter(self, page: Page) -> bool: ...

    def _annoncer(self, etat: Etat, passe: int, reprise: bool) -> None: ...

    def _apres_la_page(self, page: Page, debut: float, lues: int, limite: int | None) -> tuple[Alerte | None, int]: ...

    def _arret(self, alerte: Alerte) -> dict[str, Any]: ...

    def _arret_du_budget(self) -> dict[str, Any]: ...

    def _budget_permis(self) -> bool: ...

    def _compter_la_page(self, adresse: str) -> None: ...

    def _bilan_repassages(self) -> dict[str, Any] | None: ...

    def _borne_partagee_atteinte(self) -> bool: ...

    def _boucle_gardee(self) -> tuple[str, dict[str, Any] | None]: ...

    def _brancher_memoire(self) -> None: ...

    def _commande_reprendre(self, *options: str) -> str: ...

    def _conclure(self, etat: Etat, passe: int, statut: str, arret: dict[str, Any] | None) -> Bilan: ...

    def _conditionnel_de(
        self, page: Page, changement: bool | None
    ) -> tuple[dict[str, str] | None, tuple[str | None, str | None, int | None] | None]: ...

    def _controler_ressources(self) -> Alerte | None: ...

    def _controles(self, reprise: bool = False) -> None: ...

    def _corps_post_de(self, type_page: str, adresse: str) -> tuple[Any | None, str]: ...

    def _derniere_liste(self, etat: Etat, passe: int) -> Page | None: ...

    def _detail_porte_revenue(self, quoi: str, defi: str, ecoule: float) -> str: ...

    def _deviner_la_suite(
        self, page: Page, liens: Sequence[tuple[str, str]], suites_max: Mapping[str, int]
    ) -> None: ...

    def _ecoule_depuis_la_porte(self) -> float | None: ...

    def _ecrire_sorties(self, dossier_passe: Path, resume: Mapping[str, Any]) -> None: ...

    def _empiler_sitemaps(self, etat: Etat, passe: int) -> Alerte | None: ...

    def _entetes_de(self, type_page: str) -> dict[str, str]: ...

    def _entree_due(self, page: Page, limite: int | None, lues: int) -> bool: ...

    def _entrer_par_la_liste(self) -> tuple[Alerte | None, int]: ...

    def _evenement(self, etat: Etat, passe: int, genre: str, detail: Mapping[str, Any]) -> None: ...

    def _executer(self, etat: Etat, passe: int, reprise: bool) -> Bilan: ...

    def _exporter(self, etat: Etat, dossier_passe: Path, passe: int, resume: dict[str, Any]) -> list[str]: ...

    def _fermer_memoire(self) -> None: ...

    def _file_vide(self) -> str: ...

    def _finir_visite_partagee(
        self, etat: Etat, passe: int, statut: str, arret: dict[str, Any] | None, *, travail_fini: bool = False
    ) -> Bilan: ...

    def _garder_la_porte(
        self, page: Page, reponse: Reponse, *, relecture: bool = False
    ) -> tuple[Reponse, Alerte | None]: ...

    def _identite_tombee(self) -> str | None: ...

    def _juger_le_retour(self, vu: str) -> tuple[bool, float | None, tuple[str, str] | None]: ...

    def _largeur_voulue(self) -> int: ...

    def _lecteur_robots(self) -> LecteurRobots: ...

    def _limite_atteinte(self) -> str: ...

    def _lire(
        self,
        adresse: str,
        borne: int | None = None,
        conditionnel: Mapping[str, str] | None = None,
        corps_post: Any | None = None,
        entetes: Mapping[str, str] | None = None,
    ) -> Reponse: ...

    def _lire_la_page(self, page: Page, reponse: Reponse, total_ms: Callable[[], float]) -> str: ...

    def _lire_une(
        self,
        adresse: str,
        borne: int | None = None,
        conditionnel: Mapping[str, str] | None = None,
        corps_post: Any | None = None,
        entetes: Mapping[str, str] | None = None,
    ) -> Reponse: ...

    def _nombre_repassages(self) -> int: ...

    def _noter_alerte_identite(self, alerte: Alerte) -> None: ...

    def _noter_debit(
        self, hote: str, reponse: Reponse, memoire: Producteur | None = None, avant: Any = None
    ) -> None: ...

    def _noter_montees(self) -> None: ...

    def _noter_porte_identite(self) -> None: ...

    def _noter_rendue(self, page: Page, alerte: Alerte | None) -> None: ...

    def _noter_robots_du_lancement(self, etat: Etat, passe: int) -> None: ...

    def _noter_sortie_robots(self) -> None: ...

    def _options_gardees(self) -> dict[str, Any]: ...

    def _ouvrir_le_moteur(self) -> None: ...

    def _ouvrir_memoire(self) -> None: ...

    def _page_non_modifiee(
        self,
        page: Page,
        reponse: Reponse,
        gardes: Sequence[tuple[str, str]],
        anciens: tuple[str | None, str | None, int | None],
        debut: float,
    ) -> Alerte | None: ...

    def _pages_max(self) -> int | None: ...

    def _porte_d_entree(self, page: Page, reponse: Reponse) -> tuple[Reponse, Alerte | None]: ...

    def _porte_en_cours(
        self, page: Page, reponse: Reponse, *, relecture: bool = False
    ) -> tuple[Reponse, Alerte | None]: ...

    def _preparer(self, etat: Etat, passe: int, reprise: bool) -> None: ...

    def _prochaine_du_lot(self) -> Page: ...

    def _progression(self, lues: int) -> None: ...

    def _ralentir_selon_les_faits(self, adresse: str) -> None: ...

    def _reduire_le_plafond(self, hote: str) -> None: ...

    def _refus_en_avance(self, reponse: Reponse) -> bool: ...

    def _refus_lancer(self, etat: Etat) -> dict[str, Any] | None: ...

    def _refus_reprendre(self, etat: Etat, maintenant: bool, recette_modifiee: bool) -> dict[str, Any]: ...

    def _refuser_proxy_robots_du_partage(
        self, identites: Iterable[str | None], politique: Mapping[str, Any] | None
    ) -> None: ...

    def _refuser_sitemap_partage(self) -> None: ...

    def _regler_lecture(self) -> None: ...

    def _relire_les_passages(self, etat: Etat, passe: int) -> None: ...

    def _remplir_lot(self, restant: int | None) -> None: ...

    def _rendre_le_lot(self) -> None: ...

    def _reprendre_apres_limite(self, reponse: Reponse, penalite) -> bool: ...

    def _resume(self, etat: Etat, passe: int, statut: str, arret: dict[str, Any] | None) -> dict[str, Any]: ...

    def _robots_de(self, adresse: str) -> Robots: ...

    def _tracer_repassage(self, trace: dict[str, Any]) -> None: ...

    def _traiter(self, page: Page) -> tuple[Alerte | None, int]: ...

    def _trop_tot(self, ecoule: float) -> bool: ...

    def _verifier_le_depart(self, reprise: bool = False) -> None: ...

    def _verifier_perimetre_exploration(self) -> None: ...

    @property
    def reglage_defis(self) -> ReglageDefis: ...

    @property
    def regles_actives(self) -> bool: ...
