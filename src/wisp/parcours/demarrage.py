"""Les entrées du parcours : `lancer` (nouvelle passe), `reprendre` (passe coupée, arrêtée ou limitée),
`visiter` (une visite à état durable) et la commande `reprendre` conseillée.
"""

from __future__ import annotations

import random
import threading
import time
from collections import deque
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from typing import Any

from ..etat import Etat, Page
from ..godmode import neutraliser_recette
from ..lecture import PlanDeLecture
from ..memoire.producteur import Producteur
from ..recettes import (
    Recette,
)
from ..reglage_defis import ReglageDefis, defis_effectifs
from ..robots import Robots
from ..robots_lecteur import LecteurRobots
from ..sentinelle import Alerte
from ._base import PASSES_NON_FINIES, Moteur, Reponse, Verrou
from .options import (
    Bilan,
    Options,
    _empreinte,
    _maintenant,
    mode_sensible_de_la_reprise,
    nettoyer,
    robots_respecte_dans,
)
from .socle import Socle


class _Demarrage(Socle):
    def __init__(
        self,
        recette: Recette,
        texte_recette: str,
        chemin_recette: str,
        moteur: Moteur,
        dossier: Path,
        options: Options | None = None,
        *,
        ecran: Callable[[str], None] = print,
        horloge: Callable[[], float] = time.monotonic,
        dormir: Callable[[float], None] = time.sleep,
        alea: random.Random | None = None,
        horodatage: Callable[[], str] = _maintenant,
        options_reprise: str = "",
        murale: Callable[[], float] = time.time,
        lecteur_robots: LecteurRobots | None = None,
    ) -> None:
        """`options_reprise` : les options (`--sortie …`) à rappeler dans la commande `reprendre` conseillée.
        `lecteur_robots` : le lecteur de robots.txt (par défaut celui de la recette : voir `_lecteur_robots`)."""
        self.recette = recette
        self.texte_recette = texte_recette
        self.chemin_recette = chemin_recette
        self.empreinte = _empreinte(texte_recette)
        self.moteur = moteur
        self.dossier = dossier
        self.options = options or Options()
        if self.options.godmode:  # appliqué après la recette et les options : godmode l'emporte
            recette = neutraliser_recette(recette)
            self.options = replace(self.options, respecter_robots=False)
        self.recette = recette
        if recette.robots.respecter and not self.options.respecter_robots:  # la recette peut le demander aussi
            self.options = replace(self.options, respecter_robots=True)
        self._ecran = lambda message: ecran(nettoyer(message))
        self._horloge = horloge
        self._dormir = dormir
        self._murale = murale  # l'heure murale (date d'un `Retry-After`)
        self._alea = alea or random.Random()
        self._horodatage = horodatage
        self._robots: dict[str, Robots] = {}
        self._robots_resume: dict[str, dict[str, Any]] = {}
        self._robots_texte: dict[str, str] = {}  # le texte lu de chaque robots.txt (lignes `Sitemap:`)
        self._lecteur = lecteur_robots
        self._meme_ip_notee = False  # « même adresse IP que la récolte » : noté une fois par passe
        self._alerte_sitemap: Alerte | None = None  # un refus reçu en lisant un fichier de sitemap
        self._requetes_sitemap = 0  # fichiers de sitemap demandés (rythme et débit comme des pages)
        self._courante: Page | None = None
        self._options_reprise = options_reprise
        self._decalage = 0  # pages déjà lues au début d'une reprise : `--pages-max N` en lit N de plus
        # Lecture humaine (`Options.lecture`) : plan de la visite, pages revues, attente cumulée.
        self._plan: PlanDeLecture | None = None
        self._liste: Page | None = None  # la dernière page du type de départ (la liste) lue
        self._feuilles: list[Page] = []  # les autres pages lues, dans l'ordre
        self._relectures: list[dict[str, Any]] = []
        self._pause_totale = 0.0
        self._duree_voulue = 0.0
        # Récolte partagée entre identités (`visiter_partage`, étape 4.2) : l'identité de la visite, la page prise avant
        # d'ouvrir le navigateur, l'heure du début de la visite, ses pages lues et échecs au début de la visite.
        self._identite_partage: str | None = None
        self._refus_ressource_vu: Alerte | None = None  # le dernier refus franc d'une ressource (compteur d'usure)
        self._reservee: Page | None = None
        # Concurrence (`concurrence` de la recette, moteur http) : les pages prises ensemble, leur lecture déjà lancée
        # (par adresse) et le fil de lecture. `_largeur` est le plafond de pages lues ensemble : divisé par deux à un
        # 429 ou 503 (une rafale de refus compte pour un seul, `_epoque`), jamais remonté, retenu par la mémoire.
        self._lot: deque[Page] = deque()
        self._prelues: dict[str, Future[Reponse | None]] = {}
        # En-têtes de recette résolus, par type de page, une fois par passe (un jeton relevé change à chaque passe).
        self._entetes_passe: dict[str, dict[str, str]] = {}
        # Statuts que la recette lit comme « plus de page » (tous types) : jamais un refus, jamais une alerte.
        self._fins = frozenset(s for p in self.recette.pages.values() for s in p.statuts_de_fin)
        # Barrière : posée par le fil de lecture dès qu'un refus (429, 503, 401, 403 de refus, verdict limite ou bloque)
        # est REÇU ; aucune lecture anticipée ne part tant que le fil principal ne l'a pas examiné et levée.
        self._refus_recu = threading.Event()
        self._fils: ThreadPoolExecutor | None = None
        self._largeur = 1
        self._restant: int | None = None  # pages que la limite permet encore, la page en cours comprise
        self._largeur_depart = 1  # le plafond du début de passe (le `N` de la recette, ou le niveau sûr retenu)
        self._epoque = 0  # +1 à chaque division du plafond
        self._epoques: dict[str, int] = {}  # l'époque où la lecture de chaque adresse a été lancée
        self._epoque_de_la_lecture = 0
        self._debut_visite = ""
        self._cloture_partagee = False  # `cloturer_partage` : la durée affichée est celle de toute la passe
        self._lues_identite_debut = (0, 0)
        self._pauses_humaines: list[dict[str, Any]] = []  # les défis laissés à une personne, et ce qu'il en est advenu
        # Multi-source : le budget de volume par hôte (chaque page demandée y est comptée) et les sources candidates
        # (`Options.budget` / `sources_ordre` / `source_courante`, posés par `_preparer`).
        self._budget = None
        self._sources_ordre = ()
        self._source_courante = None
        self._memoire: Producteur | None = None  # la mémoire des sites de ce lancement (`_ouvrir_memoire`)
        self._cran_memoire = "rapide"
        self._lues: tuple[Any, Any] = (None, None)  # mémoires lues par les règles (lecture seule)
        self._faits_cache: dict[tuple[str, str], Any] = {}
        self._multiplicateur_max = 1.0
        # Partie 2 : le décideur appris (aucun par défaut) et la collecte à exploration de ce lancement.
        self._decideur: Any = None
        self._exploration: Any = None

    @property
    def reglage_defis(self) -> ReglageDefis:
        """L'option des défis de CETTE récolte : celle des options, sinon celle de la recette."""
        return self.options.defis or defis_effectifs(self.recette)

    def _commande_reprendre(self, *options: str) -> str:
        """La commande qui retrouve CETTE récolte (`--sortie` compris s'il a servi), avec les `options` en plus."""
        return " ".join(["uv run wisp recolte reprendre", self.recette.nom + self._options_reprise, *options]).strip()

    # ── Entrées ─────────────────────────────────────────────────────────
    def lancer(self, *, fermer_moteur: bool = True) -> Bilan:
        """Nouvelle passe. Refuse (`RefusParcours`) avant toute page si quelque chose ne va pas. `fermer_moteur` :
        faux, la visite se ferme sans fermer le navigateur (`fermer_visite`) : Chrome chaud (plafond 3), la fenêtre
        est gardée entre deux passes de la même commande et le moteur se ferme à la fin de la commande."""
        self._controles()
        verrou = Verrou(self.dossier / "verrou")
        verrou.prendre()
        etat = Etat(self.dossier / "etat.sqlite3")
        try:
            derniere = self._refus_lancer(etat)
            self._verifier_le_depart()  # robots.txt est lu par le lecteur à part, avant que le moteur ne s'ouvre
            self._ouvrir_le_moteur()
            if self.options.tout_refaire and derniere:
                if derniere["statut"] in PASSES_NON_FINIES:
                    etat.terminer_passe(derniere["numero"], "abandonnee", derniere["arret"], self._horodatage())
                etat.effacer_enregistrements()
            elif self.options.nouvelle_passe and derniere and derniere["statut"] in PASSES_NON_FINIES:
                # Cycle suivant d'une veille : la passe d'avant est close, ses enregistrements restent (nouveautés).
                etat.terminer_passe(derniere["numero"], "abandonnee", derniere["arret"], self._horodatage())
            passe = etat.ouvrir_passe(
                self.recette.nom,
                self.empreinte,
                self.texte_recette,
                self.chemin_recette,
                self.moteur.description(),
                self._options_gardees(),
                self._horodatage(),
            )
            etat.empiler(
                passe,
                [(d.url, d.type) for d in self.recette.depart if d.url is not None],
                self.recette.parametres_ignores,
                self.recette.bornes.par_type,
            )
            self._evenement(etat, passe, "debut", {"moteur": self.moteur.description()["nom"]})
            return self._executer(etat, passe, reprise=False)
        finally:
            etat.fermer()
            if fermer_moteur:
                self.moteur.fermer()
            else:
                fermer_visite = getattr(self.moteur, "fermer_visite", None)
                if fermer_visite is not None:
                    fermer_visite()  # Chrome chaud : la fenêtre reste pour la passe suivante
            verrou.liberer()

    def reprendre(
        self, *, maintenant: bool = False, recette_modifiee: bool = False, pages_max: int | None = None
    ) -> Bilan:
        """Continue la dernière passe (coupée, arrêtée ou limitée), avec ses options de départ, sauf la limite de
        pages : elle valait pour le lancement. Sans `pages_max`, la reprise va jusqu'au bout ; avec, elle lit
        `pages_max` pages de plus."""
        self._controles(reprise=True)
        verrou = Verrou(self.dossier / "verrou")
        verrou.prendre()
        etat = Etat(self.dossier / "etat.sqlite3")
        try:
            passe = self._refus_reprendre(etat, maintenant, recette_modifiee)
            gardees = passe["options"]
            self.options = Options(
                tranche=dict(gardees.get("tranche", {})),
                pages_max=pages_max,
                sans=tuple(gardees.get("sans", ())),
                respecter_robots=robots_respecte_dans(gardees),
                sans_cache=bool(gardees.get("sans_cache", False)),
                proxy_robots=gardees.get("proxy_robots"),
                user_agent_robots=gardees.get("user_agent_robots"),
                tout_refaire=bool(gardees.get("tout_refaire", False)),  # une passe « tout refaire » reste complète
                # la façon de lire et la porte à chaque lancement sont celles de CE lancement (non gardées dans l'état)
                lecture=self.options.lecture,
                entree_a_chaque_lancement=self.options.entree_a_chaque_lancement,
                # le réglage des défis est celui de la passe (même s'il vient d'une autre ligne de commande)
                defis=ReglageDefis.depuis_dict(gardees["defis"]) if "defis" in gardees else self.options.defis,
                # le périmètre de la passe, plus les `--hote` de cette reprise (déjà dans `recette.hotes`)
                hotes_en_plus=tuple(dict.fromkeys([*gardees.get("hotes_en_plus", ()), *self.options.hotes_en_plus])),
                # la mémoire : coupée si la passe ou cette reprise la coupe ; la provenance est celle de la passe
                memoire=bool(gardees.get("memoire", True)) and self.options.memoire,
                source=gardees.get("source", self.options.source),
                sensible=mode_sensible_de_la_reprise(gardees, self.options.sensible),
                # les règles de mémoire : celles de cette reprise si elle le dit, sinon celles de la passe
                cerveau=self.options.cerveau if self.options.cerveau is not None else gardees.get("cerveau"),
                # partie 2 : une passe lancée sans modèle ou avec exploration reprend de même (jamais le modèle actif)
                exploration=self.options.exploration
                if self.options.exploration is not None
                else gardees.get("exploration"),
                sans_modele=bool(gardees.get("sans_modele", False)) or self.options.sans_modele,
                godmode=bool(gardees.get("godmode", False)) or self.options.godmode,
            )
            if self.options.godmode:  # une passe lancée en godmode reprend en godmode (idempotent)
                self.recette = neutraliser_recette(self.recette)
                self.options = replace(self.options, respecter_robots=False)
            self._verifier_perimetre_exploration()
            if self.options.sensible is not None:
                self._ecran(
                    f"Mission sensible « {self.options.sensible} » (mode gardé dans l'état de la passe) : la mémoire "
                    "partagée n'est que lue, les épisodes vont dans la mémoire à part."
                )
            if list(self.options.hotes_en_plus) != list(gardees.get("hotes_en_plus", ())):
                etat.noter_options(passe["numero"], {**gardees, "hotes_en_plus": list(self.options.hotes_en_plus)})
            self._controles(reprise=True)
            self._verifier_le_depart(reprise=True)
            self._ouvrir_le_moteur()
            remises = etat.reprendre_passe(passe["numero"])
            if recette_modifiee and passe["empreinte"] != self.empreinte:
                etat.changer_recette(passe["numero"], self.empreinte, self.texte_recette)
            self._evenement(etat, passe["numero"], "reprise", {"pages_remises_en_file": remises})
            return self._executer(etat, passe["numero"], reprise=True)
        finally:
            etat.fermer()
            self.moteur.fermer()
            verrou.liberer()

    def visiter(self, pages_max: int) -> Bilan:
        """Une visite d'une récolte qui dure (scénario `visite` à état durable, I9) : au plus `pages_max` pages.

        Aucune passe, ou la dernière finie : une nouvelle passe (incrémentale dès la deuxième). Sinon la dernière
        passe reprend là où elle s'est arrêtée (`limitee` le plus souvent, `arretee` après une alerte : l'identité garde
        sa propre attente d'une heure). Une reprise qui finit la passe sans rien lire (il ne restait que des pages déjà
        lues, évitées) enchaîne une nouvelle passe dans la même visite, pour ne pas faire une visite vide."""
        etat = Etat(self.dossier / "etat.sqlite3")
        try:
            derniere = etat.derniere_passe()
        finally:
            etat.fermer()
        if derniere is None or derniere["statut"] not in PASSES_NON_FINIES:
            self.options.pages_max = pages_max
            return self.lancer()
        bilan = self.reprendre(maintenant=True, pages_max=pages_max)
        lancement = bilan.resume["lancement"]
        if bilan.statut == "terminee" and lancement["pages"] == 0 and lancement["relectures"] == 0:
            self.options.pages_max = pages_max
            self.options.tout_refaire = False
            return self.lancer()
        return bilan
