"""Rythme d'une récolte : combien de temps on laisse entre deux pages (§ 5 du document de conception).

`libre` (nos sites : aucun délai), `prudent` (sites tiers) ou le détail écrit dans la recette. Le délai compte
depuis le DÉBUT de la page précédente : le temps déjà passé par le moteur est déduit, pour ne pas doubler les
pauses. Le `Crawl-delay` du robots.txt s'applique s'il est plus long que le délai tiré.
"""

from __future__ import annotations

import math
import random
import time
from collections import deque
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC
from email.utils import parsedate_to_datetime
from typing import Any, NamedTuple

from .recettes import CLES_RYTHME, Recette, RecetteInvalide, _est_local


@dataclass(frozen=True)
class Rythme:
    delai_s: tuple[float, float, float] = (0, 0, 0)  # minimum, médiane, maximum (tirage log-normal)
    pages_par_heure_max: int | None = None
    pause_minutes: tuple[float, float] | None = None  # durée d'une pause longue
    pause_toutes_les: tuple[int, int] | None = None  # une pause longue toutes les n à m pages
    # Rythme adaptatif : le délai tiré est multiplié par le facteur de l'hôte (`DebitHote`), qui monte sur un 429,
    # un 503, un refus ou un temps de réponse qui grimpe, et redescend à chaque succès. Faux : le délai tiré tel quel.
    adaptatif: bool = False
    # Au plus ce nombre de départs de requête par seconde et par hôte (jamais plus vite, quel que soit le facteur).
    plafond_par_seconde: float | None = None


PRUDENT = Rythme((3, 8, 30), 300, (2, 5), (40, 80))
# Rythmes nommés (`rythme: normal` dans une recette, `--rythme` de la commande). `normal` : une demi-seconde par page ;
# il respecte toujours le `Crawl-delay` du robots.txt et ralentit seul au moindre signe du site. Le défaut de la
# commande `wisp "<demande>" <adresse>` est `rapide` (`RYTHME_PAR_DEFAUT`).
NORMAL = Rythme((0.2, 0.5, 1.5), adaptatif=True, plafond_par_seconde=4.0)
# `rapide` : aussi vite que le site répond. Les freins sont la concurrence (8 pages à la fois au plus), le `Crawl-delay`
# de robots.txt, et le ralentissement seul sur un 429, un 503, un refus ou un temps de réponse qui monte (le plafond de
# concurrence est alors divisé). Avant le 05/12/2026 : 0,05 / 0,15 / 0,6 s et 10 pages par seconde au plus, ce qui
# plafonnait la commande à un septième du débit d'un client nu sur un site qui répond en 100 ms.
RAPIDE = Rythme((0.0, 0.005, 0.02), adaptatif=True, plafond_par_seconde=100.0)
RYTHMES_NOMMES: dict[str, Rythme] = {"prudent": PRUDENT, "normal": NORMAL, "rapide": RAPIDE}
NOMS_DE_RYTHME = ("libre", *RYTHMES_NOMMES)
RYTHME_PAR_DEFAUT = "rapide"  # décision du 05/12/2026 : le défaut de la commande ; `normal` reste au choix
_CLES = CLES_RYTHME


def _faute(message: str) -> RecetteInvalide:
    return RecetteInvalide(f"recette fautive : rythme : {message}")


def _intervalle(valeur: Any, nom: str, n: int, entier: bool = False) -> tuple[Any, ...]:
    if not isinstance(valeur, list) or len(valeur) != n or any(isinstance(v, bool) for v in valeur):
        raise _faute(f"{nom} : une liste de {n} nombres")
    nombres = tuple(valeur)
    types = (int,) if entier else (int, float)
    if not all(isinstance(v, types) for v in nombres) or any(v < 0 for v in nombres):
        raise _faute(f"{nom} : des nombres{' entiers' if entier else ''} positifs ou nuls")
    if list(nombres) != sorted(nombres):
        raise _faute(f"{nom} : dans l'ordre croissant")
    return nombres


def rythme_de(recette: Recette) -> Rythme:
    """Le rythme de la recette. Par défaut : libre si tous les hôtes sont locaux, prudent sinon."""
    brut = recette.rythme
    if brut is None:
        return Rythme() if all(_est_local(h) for h in recette.hotes) else PRUDENT
    if brut == "libre":
        return Rythme()
    if isinstance(brut, str) and brut in RYTHMES_NOMMES:
        return RYTHMES_NOMMES[brut]
    assert isinstance(brut, dict)
    inconnues = sorted(set(brut) - _CLES)
    if inconnues:
        raise _faute(f"clé inconnue « {inconnues[0]} » (admises : {', '.join(sorted(_CLES))})")
    delai: tuple[float, float, float] = (0, 0, 0)
    if "delai_s" in brut:
        delai = _intervalle(brut["delai_s"], "delai_s", 3)  # type: ignore[assignment]
    par_heure = brut.get("pages_par_heure_max")
    if par_heure is not None and (isinstance(par_heure, bool) or not isinstance(par_heure, int) or par_heure < 1):
        raise _faute("pages_par_heure_max : un entier d'au moins 1")
    minutes = toutes_les = None
    if "pause_longue" in brut:
        pause = brut["pause_longue"]
        if not isinstance(pause, dict) or set(pause) != {"minutes", "toutes_les"}:
            raise _faute("pause_longue : minutes et toutes_les, tous deux nécessaires")
        minutes = _intervalle(pause["minutes"], "pause_longue.minutes", 2)
        toutes_les = _intervalle(pause["toutes_les"], "pause_longue.toutes_les", 2, entier=True)
        if toutes_les[0] < 1:
            raise _faute("pause_longue.toutes_les : au moins 1 page")
    return Rythme(delai, par_heure, minutes, toutes_les)  # type: ignore[arg-type]


def tirer_lognormal(bornes: tuple[float, float, float], alea: random.Random) -> float:
    """Tirage log-normal (minimum, médiane, maximum), borné. Partagé par la cadence d'une récolte et l'ordonnanceur des
    visites (`visites.py`) : une seule loi pour tous les tirages de durée."""
    minimum, mediane, maximum = bornes
    if maximum <= 0:
        return 0.0
    sigma = math.log(maximum / mediane) / 2 if mediane > 0 and maximum > mediane else 0.5
    valeur = mediane * math.exp(sigma * alea.gauss(0, 1))
    return min(max(valeur, minimum), maximum)


# ── Débit adaptatif par hôte ─────────────────────────────────────────────────────────────────────────────────────────
BASE_BACKOFF_S = 2.0  # attente après le premier blocage ; double à chaque blocage consécutif
PLAFOND_BACKOFF_S = 300.0  # plafond de la part exponentielle (jamais celui d'un `Retry-After` du serveur)
ATTENTE_MAX_S = 600.0  # au-delà, une passe n'attend pas dans la même requête : elle rend la main (voir `trop_longue`)
RETRY_AFTER_MAX_S = 86400.0  # un `Retry-After` au-delà d'un jour n'est pas une échéance crédible : il est ignoré
GIGUE_MAX = 0.25  # fraction ajoutée à l'attente, jamais retirée
STATUTS_LIMITE = frozenset({429, 503})
LISSAGE_LATENCE = 0.3
FACTEUR_MIN = 0.5  # un hôte qui répond bien : jusqu'à moitié moins de délai
FACTEUR_MAX = 8.0  # un hôte qui peine : jusqu'à huit fois plus
FACTEUR_MONTEE = 2.0  # blocage (429, 503, refus)
FACTEUR_LATENCE = 1.5  # temps de réponse qui monte
FACTEUR_DESCENTE = 0.85  # chaque succès
LATENCE_QUI_MONTE = 2.0  # une réponse deux fois plus lente que la moyenne glissante (et d'au moins une demi-seconde)


def lire_retry_after(valeur: str | None, maintenant: float | None = None) -> float | None:
    """`Retry-After` en secondes : un nombre de secondes, ou une date HTTP (temps qui reste jusqu'à elle). Jamais
    négatif ; une date sans fuseau est lue en UTC ; une valeur illisible ou au-delà d'un jour rend None. `maintenant` :
    l'heure murale (secondes depuis 1970), injectable pour les tests."""
    if valeur is None or not valeur.strip():
        return None
    texte = valeur.strip()
    try:
        secondes = float(texte)
    except ValueError:
        pass
    else:
        return max(0.0, secondes) if math.isfinite(secondes) and secondes <= RETRY_AFTER_MAX_S else None
    try:
        date = parsedate_to_datetime(texte)
    except (TypeError, ValueError, IndexError, OverflowError):
        return None
    if date is None:
        return None
    if date.tzinfo is None:
        date = date.replace(tzinfo=UTC)
    reference = time.time() if maintenant is None else maintenant
    reste = max(0.0, date.timestamp() - reference)
    return reste if reste <= RETRY_AFTER_MAX_S else None


def delai_backoff(
    consecutifs: int,
    retry_after_s: float | None = None,
    base_s: float = BASE_BACKOFF_S,
    plafond_s: float = PLAFOND_BACKOFF_S,
    alea: random.Random | None = None,
) -> float:
    """`max(retry_after, base × 2^n)` : `n` = blocages consécutifs AVANT celui-ci (0 au premier), la part exponentielle
    plafonnée ; une gigue s'AJOUTE (jusqu'à 25 %), elle ne retire jamais rien : on ne revient pas avant l'échéance du
    serveur. Un `Retry-After` plus grand que le plafond est obéi en entier."""
    exponentiel = min(plafond_s, base_s * 2 ** max(0, consecutifs))
    attente = max(retry_after_s or 0.0, exponentiel)
    return attente * (1 + (alea or random).uniform(0, GIGUE_MAX))


@dataclass
class EtatHote:
    """Ce que le moteur sait d'un hôte : latence glissante, blocages de suite, échéance du serveur, espacement."""

    latence_s: float | None = None
    blocages: int = 0  # blocages consécutifs (remis à 0 par un succès)
    blocages_total: int = 0
    retry_after_s: float | None = None  # dernier `Retry-After` lu
    echeance: float = 0.0  # instant (horloge monotone) avant lequel aucune requête ne part
    ecart_s: float = 0.0  # espacement de prudence après un blocage ; il se résorbe à chaque succès
    derniere_fin: float | None = None
    facteur: float = 1.0  # multiplicateur du délai d'un rythme adaptatif : entre FACTEUR_MIN et FACTEUR_MAX


class Penalite(NamedTuple):
    """Ce qu'un blocage impose : attente, `Retry-After` lu, rang du blocage, et `trop_longue` si l'attente dépasse ce
    qu'une passe veut attendre (l'appelant rend alors la main au lieu de dormir)."""

    attente_s: float
    retry_after_s: float | None
    consecutifs: int
    trop_longue: bool


class DebitHote:
    """État de débit par hôte (Scrapling `spiders/throttle.py`, Scrapy AutoThrottle : mécanisme réécrit, voir
    `PROVENANCE.md`). Sans signal de blocage, aucune attente : le rythme reste celui de `Cadence`. Après un blocage
    (429, 503, verdict `limite` ou `bloque`), la prochaine requête vers l'hôte attend `max(Retry-After, base × 2^n)`,
    puis un espacement de prudence qui se résorbe de moitié à chaque succès."""

    def __init__(
        self,
        *,
        base_s: float = BASE_BACKOFF_S,
        plafond_s: float = PLAFOND_BACKOFF_S,
        attente_max_s: float = ATTENTE_MAX_S,
        horloge: Callable[[], float] = time.monotonic,
        horloge_murale: Callable[[], float] = time.time,
        alea: random.Random | None = None,
    ) -> None:
        self.base_s, self.plafond_s, self.attente_max_s = base_s, plafond_s, attente_max_s
        self._horloge, self._murale = horloge, horloge_murale
        self._alea = alea or random.Random()
        self._hotes: dict[str, EtatHote] = {}

    def etat(self, hote: str) -> EtatHote:
        return self._hotes.setdefault(hote.lower(), EtatHote())

    def attente(self, hote: str) -> float:
        """Le temps qu'il reste à attendre avant la prochaine requête vers `hote` (0 si rien ne s'y oppose)."""
        e = self._hotes.get(hote.lower())
        if e is None:
            return 0.0
        maintenant = self._horloge()
        reste = max(0.0, e.echeance - maintenant)
        if e.ecart_s > 0 and e.derniere_fin is not None:
            ecart = max(e.ecart_s, e.latence_s or 0.0)  # jamais plus vite que le serveur ne répond (AutoThrottle)
            reste = max(reste, e.derniere_fin + ecart - maintenant)
        return min(reste, self.attente_max_s)  # au-delà, l'appelant rend la main (`Penalite.trop_longue`)

    def attendre(self, hote: str, dormir: Callable[[float], None] = time.sleep) -> float:
        """Dort ce qu'il faut ; rend la durée dormie."""
        duree = self.attente(hote)
        if duree > 0:
            dormir(duree)
        return duree

    def noter(
        self,
        hote: str,
        statut: int | None,
        entetes: Mapping[str, object] | None,
        duree_s: float | None,
        verdict: str | None = None,
    ) -> Penalite | None:
        """Note une réponse reçue. Rend la pénalité si c'est un blocage de débit, sinon None."""
        e = self.etat(hote)
        maintenant = self._horloge()
        e.derniere_fin = maintenant
        lente = (
            duree_s is not None
            and e.latence_s is not None
            and duree_s > 0.5
            and duree_s > LATENCE_QUI_MONTE * e.latence_s
        )
        if duree_s is not None:
            e.latence_s = duree_s if e.latence_s is None else e.latence_s + LISSAGE_LATENCE * (duree_s - e.latence_s)
        etat_verdict = getattr(verdict, "etat", verdict)
        if statut in STATUTS_LIMITE or etat_verdict in ("limite", "bloque"):
            brut = next((str(v) for k, v in (entetes or {}).items() if str(k).lower() == "retry-after"), None)
            retry_after = lire_retry_after(brut, self._murale())
            attente = delai_backoff(e.blocages, retry_after, self.base_s, self.plafond_s, self._alea)
            e.facteur = min(FACTEUR_MAX, e.facteur * FACTEUR_MONTEE)
            e.blocages += 1
            e.blocages_total += 1
            e.retry_after_s = retry_after
            e.echeance = maintenant + attente
            e.ecart_s = min(self.plafond_s, self.base_s * 2 ** (e.blocages - 1))
            return Penalite(attente, retry_after, e.blocages, attente > self.attente_max_s)
        if statut is not None and (statut < 400 or statut in (404, 410)):  # un succès (les 5xx ne disent rien du débit)
            e.blocages = 0
            e.retry_after_s = None
            e.ecart_s = 0.0 if e.ecart_s < self.base_s / 8 else e.ecart_s / 2
            e.facteur = (
                min(FACTEUR_MAX, e.facteur * FACTEUR_LATENCE)
                if lente
                else max(FACTEUR_MIN, e.facteur * FACTEUR_DESCENTE)
            )
        return None

    def facteur(self, hote: str) -> float:
        """Le multiplicateur de délai appris pour cet hôte (1 tant qu'il n'a rien répondu)."""
        e = self._hotes.get(hote.lower())
        return 1.0 if e is None else e.facteur

    def bilan(self) -> dict[str, dict[str, Any]]:
        """L'état de chaque hôte, pour le compte rendu de la passe."""
        return {
            hote: {
                "blocages_consecutifs": e.blocages,
                "blocages_total": e.blocages_total,
                "retry_after_s": e.retry_after_s,
                "latence_ms": None if e.latence_s is None else round(e.latence_s * 1000, 1),
                "ecart_s": round(e.ecart_s, 2),
                "facteur_delai": round(e.facteur, 2),
            }
            for hote, e in sorted(self._hotes.items())
        }


class Cadence:
    """Fait attendre ce qu'il faut avant chaque page. Horloge et sommeil sont injectables (tests)."""

    def __init__(
        self,
        rythme: Rythme,
        alea: random.Random | None = None,
        horloge: Callable[[], float] = time.monotonic,
        dormir: Callable[[float], None] = time.sleep,
        murale: Callable[[], float] = time.time,
    ) -> None:
        self.rythme = rythme
        # Ralentissement choisi par les règles de mémoire (`memoire.regles`) : toujours ≥ 1, il allonge le délai tiré
        # (et le `Crawl-delay`), jamais il ne le raccourcit ; 1 sans règles actives.
        self.multiplicateur = 1.0
        self._alea = alea or random.Random()
        self._horloge = horloge
        self._dormir = dormir
        # Débit adaptatif par hôte : sans blocage reçu, il n'ajoute aucune attente (le plancher reste le rythme).
        self.debit = DebitHote(horloge=horloge, horloge_murale=murale, alea=self._alea)
        self._debut_precedent: float | None = None
        self._debuts: deque[float] = deque(maxlen=rythme.pages_par_heure_max or 1)
        self._depuis_pause = 0
        self._prochaine_pause = self._tirer_pause()

    def _tirer_pause(self) -> int | None:
        return None if self.rythme.pause_toutes_les is None else self._alea.randint(*self.rythme.pause_toutes_les)

    def _tirer_delai(self) -> float:
        return tirer_lognormal(self.rythme.delai_s, self._alea)

    def attendre(self, crawl_delay: float | None = None, hote: str | None = None) -> float:
        """Dort le temps voulu avant la prochaine page ; rend la durée dormie. `hote` : l'attente imposée par un blocage
        récent de cet hôte (`debit`) s'ajoute au rythme sans jamais le raccourcir (le plus long des deux)."""
        maintenant = self._horloge()
        attente = 0.0
        if self._debut_precedent is not None:
            delai = self._tirer_delai()
            if self.rythme.adaptatif and hote is not None:
                delai *= self.debit.facteur(hote)
            if self.rythme.plafond_par_seconde:
                delai = max(delai, 1 / self.rythme.plafond_par_seconde)
            delai = max(delai, crawl_delay or 0.0)
            if self.multiplicateur > 1.0:
                delai *= self.multiplicateur
            attente = max(0.0, delai - (maintenant - self._debut_precedent))
            plafond = self.rythme.pages_par_heure_max
            if plafond and len(self._debuts) >= plafond:
                attente = max(attente, 3600 - (maintenant - self._debuts[0]))
        if hote is not None:
            attente = max(attente, self.debit.attente(hote))
        if self._prochaine_pause is not None and self._depuis_pause >= self._prochaine_pause:
            attente += self._alea.uniform(*self.rythme.pause_minutes) * 60  # type: ignore[misc]
            self._depuis_pause = 0
            self._prochaine_pause = self._tirer_pause()
        if attente > 0:
            self._dormir(attente)
        self._debut_precedent = self._horloge()
        if self.rythme.pages_par_heure_max:
            self._debuts.append(self._debut_precedent)
        self._depuis_pause += 1
        return attente
