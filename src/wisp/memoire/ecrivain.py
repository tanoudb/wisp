"""L'écrivain de la mémoire : une file bornée et un fil d'écriture, qui ne bloquent ni n'arrêtent jamais une récolte.

`noter` pose l'épisode dans la file et rend la main (aucune entrée-sortie, aucune exception). Le fil d'écriture (démon)
insère par lots de 200, ou toutes les 0,5 s. Ce qui ne peut pas être écrit est **perdu, compté, et dit** (une alerte
par sorte), jamais caché :
- file pleine : le plus ancien épisode en attente est perdu ;
- base illisible (fichier corrompu), disque plein, erreur SQLite : le lot est perdu ;
- épisode invalide (`schema.valider`) : perdu ;
- verrou tenu par un autre processus : le lot attend et réessaie (aucune perte) ;
- à la fermeture, ce qui n'a pas pu être écrit dans le délai est perdu.
"""

from __future__ import annotations

import queue
import sqlite3
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

from . import base
from .schema import Episode, LigneDecision, valider, valider_decision

TAILLE_LOT = 200
PERIODE_S = 0.5
PAUSE_VERROU_S = 0.05
PAS_ATTENTE_S = 0.02  # le fil regarde la fermeture au moins toutes les 20 ms


@dataclass
class Bilan:
    ecrits: int = 0
    doublons: int = 0
    perdus: int = 0
    alertes: list[str] = field(default_factory=list)


def _verrou(erreur: BaseException) -> bool:
    texte = str(erreur).lower()
    return isinstance(erreur, sqlite3.OperationalError) and ("locked" in texte or "busy" in texte)


class Ecrivain:
    """Écrit les épisodes d'une récolte dans le fichier `chemin`. `demarrer=False` : le fil n'est lancé qu'à
    `demarrer()` (tests de la file pleine)."""

    def __init__(self, chemin: Path, capacite: int = 10_000, *, demarrer: bool = True) -> None:
        self.chemin = Path(chemin)
        self._file: queue.Queue[Episode | LigneDecision] = queue.Queue(maxsize=max(1, capacite))
        self._verrou = threading.Lock()
        self._debuts: list[tuple[str, str, float, bool]] = []
        self._fins: list[tuple[str, float]] = []
        self._bilan = Bilan()
        self._arret = threading.Event()
        self._fil: threading.Thread | None = None
        self._ferme = False
        self._abandon = False  # délai de fermeture dépassé : le fil n'écrit plus rien (ce qui reste est compté perdu)
        self._en_cours = 0  # taille du lot que le fil tient
        if demarrer:
            self.demarrer()

    # ── Côté récolte : jamais d'exception, jamais d'attente ──────────────
    def noter(self, e: Episode | LigneDecision) -> None:
        try:
            if self._ferme:
                self._perdre(1, "épisode noté après la fermeture de la mémoire")
                return
            try:
                self._file.put_nowait(e)
            except queue.Full:
                try:
                    self._file.get_nowait()  # le plus ancien est perdu, le plus récent est gardé
                    self._perdre(1, "file de la mémoire pleine : les plus anciens épisodes en attente sont perdus")
                except queue.Empty:
                    pass
                try:
                    self._file.put_nowait(e)
                except queue.Full:
                    self._perdre(1, "file de la mémoire pleine : les plus anciens épisodes en attente sont perdus")
        except Exception:  # noqa: BLE001 — la mémoire ne casse jamais une récolte
            pass

    def debut_passe(self, passe: str, mission: str, sensible: bool) -> None:
        try:
            with self._verrou:
                self._debuts.append((passe, mission, time.time(), bool(sensible)))
        except Exception:  # noqa: BLE001
            pass

    def fin_passe(self, passe: str) -> None:
        try:
            with self._verrou:
                self._fins.append((passe, time.time()))
        except Exception:  # noqa: BLE001
            pass

    # ── Cycle de vie ────────────────────────────────────────────────────
    def demarrer(self) -> None:
        if self._fil is None:
            self._fil = threading.Thread(target=self._boucle, name="wisp-memoire", daemon=True)
            self._fil.start()

    def fermer(self, delai_s: float = 2.0) -> Bilan:
        """Écrit ce qui reste dans le délai, puis rend le bilan (ce qui n'a pas pu être écrit est compté perdu)."""
        try:
            self._ferme = True
            self._arret.set()
            restants = 0
            if self._fil is not None:
                self._fil.join(max(0.0, delai_s))
                if self._fil.is_alive():
                    self._abandon = True
                    restants += self._en_cours
            while True:
                try:
                    self._file.get_nowait()
                    restants += 1
                except queue.Empty:
                    break
            if restants or (self._fil is not None and self._fil.is_alive()):
                self._perdre(restants, "mémoire fermée avant d'avoir tout écrit (délai dépassé)")
            with self._verrou:
                return Bilan(self._bilan.ecrits, self._bilan.doublons, self._bilan.perdus, list(self._bilan.alertes))
        except Exception:  # noqa: BLE001
            return Bilan(alertes=["bilan de la mémoire illisible"])

    @property
    def bilan(self) -> Bilan:
        with self._verrou:
            return Bilan(self._bilan.ecrits, self._bilan.doublons, self._bilan.perdus, list(self._bilan.alertes))

    # ── Fil d'écriture ──────────────────────────────────────────────────
    def _perdre(self, nombre: int, alerte: str) -> None:
        with self._verrou:
            self._bilan.perdus += nombre
            if alerte not in self._bilan.alertes:
                self._bilan.alertes.append(alerte)

    def _alerter(self, alerte: str) -> None:
        with self._verrou:
            if alerte not in self._bilan.alertes:
                self._bilan.alertes.append(alerte)

    def _ouvrir(self) -> sqlite3.Connection | None:
        """La connexion, ou None tant qu'un verrou l'empêche ; lève pour une base illisible."""
        try:
            return base.ouvrir(self.chemin)
        except sqlite3.Error as erreur:
            if _verrou(erreur):
                return None
            raise

    def _prendre_lot(self, attente_s: float) -> list[Episode | LigneDecision]:
        lot: list[Episode | LigneDecision] = []
        limite = time.monotonic() + attente_s
        while len(lot) < TAILLE_LOT:
            reste = limite - time.monotonic()
            presse = reste <= 0 or self._arret.is_set()  # la fermeture n'attend jamais la période entière
            try:
                lot.append(self._file.get_nowait() if presse else self._file.get(timeout=min(reste, PAS_ATTENTE_S)))
            except queue.Empty:
                if presse:
                    break
        return lot

    def _boucle(self) -> None:
        con: sqlite3.Connection | None = None
        cassee = False  # base illisible : plus aucune tentative d'ouverture, tout est compté perdu
        en_attente: list[Episode | LigneDecision] = []
        try:
            while not self._abandon:
                arret = self._arret.is_set()
                if not en_attente:
                    en_attente = self._prendre_lot(0.0 if arret else PERIODE_S)
                self._en_cours = len(en_attente)
                with self._verrou:
                    debuts, fins = list(self._debuts), list(self._fins)
                if not en_attente and not debuts and not fins:
                    if arret and self._file.empty():
                        break
                    continue
                if cassee:
                    self._perdre(len(en_attente), "mémoire illisible : épisodes perdus, la récolte continue")
                    en_attente = []
                    with self._verrou:
                        self._debuts.clear()
                        self._fins.clear()
                    continue
                try:
                    if con is None:
                        con = self._ouvrir()
                        if con is None:
                            time.sleep(PAUSE_VERROU_S)
                            continue
                    for passe, mission, debut, sensible in debuts:
                        base.debut_passe(con, passe, mission, debut, sensible)
                    with self._verrou:
                        del self._debuts[: len(debuts)]
                    if en_attente:
                        valides = [e for e in en_attente if isinstance(e, Episode) and not valider(e)]
                        decisions = [d for d in en_attente if isinstance(d, LigneDecision) and not valider_decision(d)]
                        refuses = len(en_attente) - len(valides) - len(decisions)
                        if refuses:
                            self._perdre(refuses, "épisode ou décision invalide refusé par le schéma")
                        if self._abandon:
                            break
                        ecrits = base.inserer(con, valides) if valides else 0
                        ecrites = base.inserer_decisions(con, decisions) if decisions else 0
                        with self._verrou:
                            self._bilan.ecrits += ecrits + ecrites
                            self._bilan.doublons += len(valides) + len(decisions) - ecrits - ecrites
                        en_attente = []
                        self._en_cours = 0
                    if self._file.empty():  # la fin d'une passe s'écrit après ses épisodes
                        for passe, fin in fins:
                            base.fin_passe(con, passe, fin)
                        with self._verrou:
                            del self._fins[: len(fins)]
                except sqlite3.Error as erreur:
                    if _verrou(erreur):
                        time.sleep(PAUSE_VERROU_S)  # le lot attend : aucune perte
                        continue
                    texte = str(erreur).lower()
                    if "full" in texte:
                        self._perdre(len(en_attente), "disque plein : épisodes perdus, la récolte continue")
                    elif isinstance(erreur, sqlite3.DatabaseError) and (
                        "not a database" in texte or "malformed" in texte or "corrupt" in texte
                    ):
                        cassee = True
                        self._perdre(len(en_attente), "mémoire illisible : épisodes perdus, la récolte continue")
                    else:
                        self._perdre(len(en_attente), "erreur de la mémoire : épisodes perdus, la récolte continue")
                    en_attente = []
                except Exception:  # noqa: BLE001 — le fil ne meurt jamais sur une erreur d'un lot
                    self._perdre(len(en_attente), "erreur de la mémoire : épisodes perdus, la récolte continue")
                    en_attente = []
        except Exception:  # noqa: BLE001
            self._alerter("fil d'écriture de la mémoire arrêté sur une erreur")
        finally:
            if con is not None:
                try:
                    con.close()
                except Exception:  # noqa: BLE001
                    pass
