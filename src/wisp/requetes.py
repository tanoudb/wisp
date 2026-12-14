"""Débit : ne jamais demander deux fois la même page au site dans une commande, et savoir combien on en demande.

- `CachePages` : la réponse 200 d'une page déjà lue (même méthode, même adresse, même corps) est reprise pendant
  `DUREE_S` secondes au lieu d'être retéléchargée. Le profil, l'essai et la récolte d'une même commande se la passent.
  Une réponse d'erreur n'est jamais gardée ; une lecture conditionnelle (« inchangée ? ») ne passe jamais par lui.
- `Compteur` : les requêtes réellement envoyées, par étape (robots.txt, profil, essai, récolte), et celles que le
  cache a évitées. Sûr entre fils (la récolte lit en parallèle)."""

from __future__ import annotations

import json
import threading
import time
from collections import Counter
from collections.abc import Callable, Mapping
from typing import Any

DUREE_S = 300.0  # « quelques minutes » : assez pour une commande entière, trop peu pour servir une page périmée
ETAPES = ("robots.txt", "profil", "essai", "récolte")


class Compteur:
    def __init__(self, horloge: Callable[[], float] = time.perf_counter) -> None:
        self.etape = "profil"
        self._envoyees: Counter[str] = Counter()
        self._evitees: Counter[str] = Counter()
        self._verrou = threading.Lock()
        self._horloge = horloge
        self._passages: list[tuple[str, float]] = [("profil", horloge())]  # (étape, instant d'entrée)

    def passer_a(self, etape: str) -> None:
        self.etape = etape
        self._passages.append((etape, self._horloge()))

    def durees(self) -> dict[str, float]:
        """Le temps passé dans chaque étape (la dernière court jusqu'à maintenant) : où part la durée de la commande."""
        fin = self._horloge()
        rendues: dict[str, float] = {}
        for (nom, debut), (_, suivant) in zip(self._passages, [*self._passages[1:], ("", fin)], strict=True):
            rendues[nom] = rendues.get(nom, 0.0) + (suivant - debut)
        return {nom: round(s, 2) for nom, s in rendues.items()}

    def ligne_des_durees(self) -> str:
        return " · ".join(f"{nom} {s:.1f} s" for nom, s in self.durees().items())

    def envoyee(self, etape: str | None = None) -> None:
        with self._verrou:
            self._envoyees[etape or self.etape] += 1

    def evitee(self) -> None:
        with self._verrou:
            self._evitees[self.etape] += 1

    @property
    def total(self) -> int:
        return sum(self._envoyees.values())

    @property
    def total_evitees(self) -> int:
        return sum(self._evitees.values())

    def par_etape(self) -> dict[str, int]:
        return {e: self._envoyees[e] for e in (*ETAPES, *(k for k in self._envoyees if k not in ETAPES))}

    def ligne(self) -> str:
        etapes = " · ".join(f"{e} {n}" for e, n in self.par_etape().items())
        evitees = f", {self.total_evitees} évitée(s) par la mémoire des pages" if self.total_evitees else ""
        return f"{etapes} — {self.total} au total{evitees}"

    def en_dict(self) -> dict[str, Any]:
        return {
            "par_etape": self.par_etape(),
            "total": self.total,
            "evitees": self.total_evitees,
            "secondes_par_etape": self.durees(),
        }


class HorlogeHote:
    """Une seule horloge par hôte et par commande : le `Crawl-delay` du site vaut pour **chaque** requête vers lui,
    qu'elle vienne du profil, de l'essai ou de la récolte, et même quand plusieurs fils lisent à la fois. Chaque départ
    réserve sa place (le précédent + le délai) sous verrou, puis dort jusque-là hors du verrou. Une page déjà en
    mémoire ne passe jamais par ici. Sans délai réglé pour un hôte, aucune attente."""

    def __init__(
        self,
        horloge: Callable[[], float] = time.monotonic,
        dormir: Callable[[float], None] = time.sleep,
    ) -> None:
        self._horloge, self._dormir = horloge, dormir
        self._delais: dict[str, float] = {}
        self._prochain: dict[str, float] = {}
        self._derniers: dict[str, float] = {}
        self._verrou = threading.Lock()

    def regler_delai(self, hote: str, secondes: float | None) -> None:
        """Le `Crawl-delay` de l'hôte (None ou 0 : aucun). Il ne baisse jamais en cours de commande."""
        if secondes and secondes > 0:
            with self._verrou:
                self._delais[hote.lower()] = max(secondes, self._delais.get(hote.lower(), 0.0))

    def attendre(self, hote: str) -> float:
        """Dort ce qu'il faut avant un départ vers `hote` ; rend la durée dormie.

        Un réveil peut arriver **après** la place réservée (machine chargée) : le départ réel doit alors passer un
        délai après le dernier départ **réel**, pas après la place d'un autre fil. L'attente se reprend donc une fois
        réveillée si le dernier départ réel est plus proche que le délai ; un sommeil qui n'avance pas l'horloge (un
        faux sommeil de test) garde la place réservée telle quelle."""
        cle = hote.lower()
        dormi = 0.0
        while True:
            with self._verrou:
                delai = self._delais.get(cle)
                if delai is None:
                    return dormi
                maintenant = self._horloge()
                depart = max(maintenant, self._prochain.get(cle, 0.0))
                dernier = self._derniers.get(cle)
                if dernier is not None:
                    depart = max(depart, dernier + delai)
                self._prochain[cle] = depart + delai
            attente = depart - maintenant
            if attente > 0:
                self._dormir(attente)
                dormi += attente
                if self._horloge() < depart:
                    return dormi
            with self._verrou:
                maintenant = self._horloge()
                dernier = self._derniers.get(cle)
                if dernier is None or maintenant - dernier >= delai:
                    self._derniers[cle] = maintenant
                    return dormi

    def terminer(self, hote: str) -> None:
        """La réponse est reçue : le prochain départ vers `hote` est au plus tôt un délai après cet instant."""
        cle = hote.lower()
        with self._verrou:
            delai = self._delais.get(cle)
            if delai is not None:
                self._prochain[cle] = max(self._prochain.get(cle, 0.0), self._horloge() + delai)


class CachePages:
    def __init__(self, duree_s: float = DUREE_S, horloge: Callable[[], float] = time.monotonic) -> None:
        self._duree, self._horloge = duree_s, horloge
        self._pages: dict[str, tuple[float, Any]] = {}
        self._verrou = threading.Lock()

    @staticmethod
    def cle(
        methode: str,
        adresse: str,
        corps: Any = None,
        borne: int | None = None,
        en_tetes: Mapping[str, str] | None = None,
    ) -> str:
        base: list[Any] = [methode, adresse, corps, borne]
        if en_tetes:  # la clé d'une lecture sans en-tête de recette ne change pas
            base.append(sorted((k.lower(), v) for k, v in en_tetes.items()))
        return json.dumps(base, sort_keys=True, default=str)

    def prendre(self, cle: str) -> Any | None:
        with self._verrou:
            gardee = self._pages.get(cle)
            if gardee is None:
                return None
            if self._horloge() - gardee[0] >= self._duree:
                del self._pages[cle]
                return None
            return gardee[1]

    def garder(self, cle: str, reponse: Any) -> None:
        if getattr(reponse, "statut", None) == 200:
            with self._verrou:
                self._pages[cle] = (self._horloge(), reponse)
