"""Le producteur d'épisodes : ce que le moteur `auto` (une tentative par cran essayé) et le parcours (moteurs `http` et
`navigateur`) appellent autour de chaque requête.

Il fige l'observation **avant** l'action (bloc explicite : ce que Wisp sait de l'hôte dans la passe), puis, la réponse
jugée, calcule l'observation **après** (avec le bloc structurel de la réponse), l'issue, le motif en code fermé, le
coût, l'écart avec la tentative précédente de la même trajectoire (identité, hôte) et son numéro de séquence.

Aucune méthode publique ne lève : une panne de la mémoire ne change rien à la récolte. `Producteur(None, …)` ne fait
rien (`--sans-memoire`) : aucun fichier n'est créé, pas même le sel.
"""

from __future__ import annotations

import re
import subprocess
import time
import uuid
from collections import deque
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any
from urllib.parse import urldefrag, urlsplit

from ..blocage import Verdict
from ..hotes import normaliser
from ..reglages import RACINE
from .ecrivain import Ecrivain
from .projection import fournisseur_code, hacher, motif_code
from .regles import VERSIONS_POLITIQUE
from .schema import (
    BALISES_SUIVIES_V1,
    CRANS,
    ENTETES_SUIVIS_V1,
    SOURCES,
    VERSION_OBSERVATION,
    VERSION_SCHEMA,
    Episode,
    LigneDecision,
    Observation,
)

HOTES_LOCAUX = frozenset({"127.0.0.1", "localhost", "::1"})
BORNE_BALISES = 512 * 1024  # les balises sont comptées dans les 512 premiers kilo-octets, sans arbre DOM
_BALISES = re.compile(r"<(script|form|iframe|a|img|noscript)[\s/>]", re.IGNORECASE)
_JSON_EMBARQUE = re.compile(r"<script[^>]{0,200}type\s*=\s*[\"']?application/(?:ld\+)?json", re.IGNORECASE)
_STATUTS_REDIRECTION = frozenset({301, 302, 303, 307, 308})


@lru_cache(maxsize=1)
def commit_de_wisp() -> str:
    """Le commit du code de Wisp (12 caractères), ou `inconnu` hors d'un dépôt git."""
    try:
        sortie = subprocess.run(
            ["git", "rev-parse", "--short=12", "HEAD"], cwd=RACINE, capture_output=True, text=True, timeout=5
        )
    except (OSError, subprocess.SubprocessError):
        return "inconnu"
    texte = sortie.stdout.strip()
    return texte if sortie.returncode == 0 and re.fullmatch(r"[0-9a-f]{4,40}", texte) else "inconnu"


def adresse_hachee(adresse: str) -> str:
    """L'empreinte salée d'une adresse (sans fragment) : elle relie les tentatives d'une même page sans rien en dire
    (ni chemin, ni valeur de requête ne sont lisibles dans la mémoire)."""
    return hacher(urldefrag(adresse)[0])


def source_par_defaut(hote: str) -> str:
    """`synthetique` pour un hôte local (faux site, `*.localhost` compris), `reel` sinon."""
    h = normaliser(hote)
    return "synthetique" if h in HOTES_LOCAUX or h.endswith(".localhost") else "reel"


def _type_contenu(entetes: Mapping[str, str]) -> str:
    genre = next((str(v).lower() for k, v in entetes.items() if str(k).lower() == "content-type"), None)
    if genre is None:
        return "aucun"
    if "html" in genre:
        return "html"
    if "json" in genre:
        return "json"
    if "xml" in genre:
        return "xml"
    if genre.startswith("text/"):
        return "texte"
    return "autre"


def structurel(reponse: Any, ressources: Sequence | None = None) -> dict[str, float | str]:
    """Le bloc structurel d'une réponse : nombres et énumérations du vocabulaire fixe, jamais un texte ni une valeur."""
    entetes = {str(k).lower(): str(v) for k, v in (getattr(reponse, "entetes", None) or {}).items()}
    html = getattr(reponse, "html", "") or ""
    corps = getattr(reponse, "corps", None)
    statut = getattr(reponse, "statut", None)
    octets = len(corps) if isinstance(corps, bytes | bytearray) else len(html.encode("utf-8", "ignore"))
    cookies = entetes.get("set-cookie")
    bloc: dict[str, float | str] = {
        "statut": int(statut) if isinstance(statut, int) else 0,
        "octets_corps": octets,
        "ms_total": round(max(0.0, float(getattr(reponse, "duree_ms", 0.0) or 0.0)), 1),
        "redirections": 1 if statut in _STATUTS_REDIRECTION or getattr(reponse, "location", None) else 0,
        "type_contenu": _type_contenu(entetes),
        "cookies_poses": 0 if not cookies else len([c for c in cookies.split("\n") if c.strip()]),
        # Compteurs de la réponse (le navigateur les relève ; un moteur sans navigateur n'en charge aucune : 0).
        "ressources_demandees": int(getattr(reponse, "ressources_demandees", 0) or 0),
        "ressources_refusees": len(ressources) if ressources else int(getattr(reponse, "ressources_refusees", 0) or 0),
    }
    for nom in ENTETES_SUIVIS_V1:
        bloc[f"entete_{nom}"] = 1 if nom in entetes else 0
    comptes = dict.fromkeys(BALISES_SUIVIES_V1, 0)
    for trouve in _BALISES.finditer(html, 0, min(len(html), BORNE_BALISES)):
        comptes[trouve.group(1).lower()] += 1
    for nom in BALISES_SUIVIES_V1:
        bloc[f"balises_{nom}"] = comptes[nom]
    return bloc


@dataclass
class _Hote:
    """Ce que le producteur sait d'un hôte dans la passe (rien n'est lu dans la mémoire)."""

    pages: int = 0
    defis: int = 0
    refus: int = 0
    limites: int = 0
    derniere: float | None = None
    recentes: deque = field(default_factory=lambda: deque(maxlen=1000))
    fournisseur: str = "aucun"
    json_vu: int = 0
    api_vue: int = 0


@dataclass
class Avant:
    """Ce qui est figé avant l'action : la tentative, son observation, l'heure de départ."""

    adresse: str
    type_page: str
    cran: str
    tentative: int
    observation: Observation
    debut: float
    politique: str = "regles-fixes"
    possibles: tuple[str, ...] = ()  # les crans disponibles au moment du choix (vide : le seul cran tenté)
    propension: float = 1.0  # probabilité de l'action choisie (1.0 : politique déterministe)
    distribution: dict[str, float] | None = None  # probabilité de chaque cran possible (None : déterministe)
    version_politique: str | None = None  # None : la version de la politique (`regles.VERSIONS_POLITIQUE`)
    action: str | None = None  # le cran tenté par la décision, s'il diffère de `cran` (ouverture échouée : repli)


class Producteur:
    """Écrit une tentative par requête. `ecrivain` None : ne fait rien. `type_de` : le type de page d'une adresse
    (`autre` si aucun). `identite` : le nom de l'identité de la passe (haché ; n'est porté que par le cran
    `navigateur-identite`)."""

    def __init__(
        self,
        ecrivain: Ecrivain | None,
        mission: str,
        passe: str,
        source: str | None,
        commit: str,
        empreinte_recette: str,
        *,
        identite: str | None = None,
        type_de: Callable[[str], str] | None = None,
        horloge: Callable[[], float] = time.time,
        taire_identite: bool = False,
    ) -> None:
        self.ecrivain = ecrivain
        self.mission, self.passe, self.commit, self.empreinte_recette = mission, passe, commit, empreinte_recette
        self.source = source if source in SOURCES else None
        self._identite = identite
        # Une identité marquée sensible, hors mission sensible : ses tentatives ne sont jamais versées à la mémoire.
        self._taire_identite = taire_identite
        self._alias: str | None = None
        self._type_de = type_de or (lambda adresse: "autre")
        self._horloge = horloge
        self._hotes: dict[str, _Hote] = {}
        self._tentatives: dict[str, int] = {}
        self._sequences: dict[tuple[str, str], tuple[int, float]] = {}

    @property
    def actif(self) -> bool:
        return self.ecrivain is not None

    # ── Bloc explicite ──────────────────────────────────────────────────
    def instant(self) -> float:
        """L'heure du producteur (pour figer un contexte avant un choix : voir `avant(instant=...)`)."""
        return self._horloge()

    def observation(
        self, hote: str, type_page: str, cran: str, tentative: int, instant: float | None = None
    ) -> Observation:
        """Le bloc explicite, figé à `instant` (par défaut maintenant : avant l'action)."""
        h = self._hotes.get(normaliser(hote)) or _Hote()
        maintenant = self._horloge() if instant is None else instant
        recentes = sum(1 for t in h.recentes if maintenant - t <= 60)
        return Observation(
            VERSION_OBSERVATION,
            {
                "cran": cran if cran in CRANS else "rapide",
                "numero_tentative": tentative,
                "pages_hote_passe": h.pages,
                "defis_hote_passe": h.defis,
                "refus_hote_passe": h.refus,
                "limites_hote_passe": h.limites,
                "secondes_depuis_derniere": 0.0 if h.derniere is None else round(max(0.0, maintenant - h.derniere), 3),
                "debit_recent_par_min": recentes,
                "type_page": type_page,
                "fournisseur": h.fournisseur,
                "json_vu": h.json_vu,
                "api_vue": h.api_vue,
            },
            None,
        )

    def contexte(self, adresse: str) -> dict[str, float | str]:
        """Le contexte d'une décision de départ : le bloc explicite d'avant action, sans le cran (c'est l'action) ni
        le type de page (nom choisi par la recette, non transférable d'un hôte à l'autre). Ne lève jamais."""
        try:
            hote = normaliser(urlsplit(adresse).hostname or "")
            explicite = dict(self.observation(hote, "autre", "rapide", 1).explicite)
            return {k: v for k, v in explicite.items() if k not in ("cran", "type_page")}
        except Exception:  # noqa: BLE001
            return {}

    # ── Autour d'une requête ────────────────────────────────────────────
    def avant(
        self,
        adresse: str,
        cran: str,
        *,
        politique: str = "regles-fixes",
        possibles: Sequence[str] = (),
        propension: float = 1.0,
        distribution: Mapping[str, float] | None = None,
        version_politique: str | None = None,
        action: str | None = None,
        instant: float | None = None,
        attente: float = 0.0,
    ) -> Avant | None:
        """Fige l'observation avant l'action ; None si la mémoire est coupée ou en panne. `politique` : qui a choisi
        le cran ; `possibles` : les crans disponibles à ce moment (vide : le cran tenté est le seul).
        `action` : le cran tiré par la décision quand il n'a pas pu s'ouvrir et que `cran` lit la page à sa place
        (repli). L'action journalisée est « tenter ce cran » : l'issue de cette page est l'issue de cette action.
        `instant` : l'heure où le contexte a été figé, avant le choix du cran (le modèle a vu ce contexte, l'épisode
        doit porter le même ; le coût d'ouverture du cran choisi reste dans la durée de l'épisode). `attente` :
        secondes de pause de rythme écoulées depuis, qui ne sont pas un coût de requête."""
        if self.ecrivain is None:
            return None
        try:
            hote = normaliser(urlsplit(adresse).hostname or "")
            try:
                type_page = self._type_de(adresse)
            except Exception:  # noqa: BLE001 — adresse hors des types de la recette
                type_page = "autre"
            if not re.fullmatch(r"[a-z0-9_-]{1,64}", type_page or ""):
                type_page = "autre"
            cle = adresse_hachee(adresse)
            tentative = self._tentatives.get(cle, 0) + 1
            self._tentatives[cle] = tentative
            debut = self._horloge() if instant is None else instant + attente
            return Avant(adresse, type_page, cran, tentative,
                         self.observation(hote, type_page, cran, tentative, instant),
                         debut, politique, tuple(possibles), propension,
                         None if distribution is None else dict(distribution), version_politique, action)  # fmt: skip
        except Exception:  # noqa: BLE001 — la mémoire ne casse jamais une récolte
            return None

    def apres(self, avant: Avant | None, verdict: Verdict | None, reponse: Any, ressources: Sequence | None = None):
        """La réponse est jugée : la tentative est écrite. `verdict` None et `reponse` None : panne réseau."""
        if avant is None:
            return
        try:
            self.tentative(
                avant.adresse, avant.type_page, avant.cran, avant.tentative, avant.observation, verdict, reponse,
                avant.debut, self._horloge(), ressources=ressources, politique=avant.politique,
                possibles=avant.possibles, propension=avant.propension, distribution=avant.distribution,
                version_politique=avant.version_politique, tentee=avant.action,
            )  # fmt: skip
        except Exception:  # noqa: BLE001
            pass

    def interrompue(self, avant: Avant | None) -> None:
        """La requête a été coupée (Ctrl-C) : la tentative est écrite sans issue (trajectoire incomplète)."""
        if avant is None:
            return
        try:
            self.tentative(
                avant.adresse, avant.type_page, avant.cran, avant.tentative, avant.observation, None, None,
                avant.debut, self._horloge(), interrompue=True, politique=avant.politique, possibles=avant.possibles,
                propension=avant.propension, distribution=avant.distribution,
                version_politique=avant.version_politique, tentee=avant.action,
            )  # fmt: skip
        except Exception:  # noqa: BLE001
            pass

    def tentative(
        self,
        adresse: str,
        type_page: str,
        cran: str,
        tentative: int,
        observation_avant: Observation,
        verdict: Verdict | None,
        reponse: Any,
        debut: float,
        fin: float,
        *,
        ressources: Sequence | None = None,
        interrompue: bool = False,
        politique: str = "regles-fixes",
        possibles: Sequence[str] = (),
        propension: float = 1.0,
        distribution: Mapping[str, float] | None = None,
        version_politique: str | None = None,
        tentee: str | None = None,
    ) -> None:
        """Écrit l'épisode d'une tentative (sans rien lever). `tentee` : voir `avant(action=...)`."""
        if self.ecrivain is None:
            return
        try:
            self._tentative(adresse, type_page, cran, tentative, observation_avant, verdict, reponse, debut, fin,
                            ressources, interrompue, politique, tuple(possibles), propension,
                            None if distribution is None else dict(distribution), version_politique,
                            tentee)  # fmt: skip
        except Exception:  # noqa: BLE001
            pass

    def decision(
        self,
        d: Any,
        hote: str,
        *,
        identite: str | None = None,
        id_episode: str = "",
        jour: int = 0,
        horodatage: float | None = None,
    ) -> None:
        """Journalise une décision (`wisp.ia.decision.Decision`, lue par ses attributs) dans la partition de l'hôte.
        `identite` : le nom de l'identité concernée (haché ici). Ne lève jamais."""
        if self.ecrivain is None:
            return
        try:
            if identite is not None and self._taire_identite:
                return
            hote = normaliser(hote)
            self.ecrivain.noter(
                LigneDecision(
                    id=str(uuid.uuid4()),
                    passe=self.passe,
                    mission=self.mission,
                    source=self.source or source_par_defaut(hote),
                    hote=hote,
                    point=d.point,
                    horodatage=self._horloge() if horodatage is None else horodatage,
                    action=str(d.action),
                    actions_possibles=tuple(str(a) for a in d.possibles),
                    propension=d.propension,
                    distribution=dict(d.distribution),
                    politique=d.politique,
                    version_politique=d.version_politique,
                    contexte=dict(d.contexte),
                    identite="" if identite is None else hacher("identite\n" + identite),
                    id_episode=id_episode,
                    jour=jour,
                )
            )
        except Exception:  # noqa: BLE001 — la mémoire ne casse jamais une récolte
            pass

    def _alias_identite(self, cran: str) -> str:
        if self._identite is None or cran != "navigateur-identite":
            return ""
        if self._alias is None:
            self._alias = hacher("identite\n" + self._identite)
        return self._alias

    def _tentative(
        self,
        adresse: str,
        type_page: str,
        cran: str,
        tentative: int,
        observation_avant: Observation,
        verdict: Verdict | None,
        reponse: Any,
        debut: float,
        fin: float,
        ressources: Sequence | None,
        interrompue: bool,
        politique: str,
        possibles: tuple[str, ...],
        propension: float = 1.0,
        distribution: dict[str, float] | None = None,
        version_politique: str | None = None,
        tentee: str | None = None,
    ) -> None:
        assert self.ecrivain is not None
        if self._taire_identite and cran == "navigateur-identite":
            return
        hote = normaliser(urlsplit(adresse).hostname or "")
        statut = getattr(reponse, "statut", None) if reponse is not None else None
        if interrompue:
            issue, motif = None, "aucun"
        elif reponse is None:
            issue, motif = "erreur_reseau", "reseau"
        elif statut == 304:
            issue, motif = "304", "aucun"
        else:
            etat = verdict.etat if verdict is not None else "ok"
            motif = motif_code(verdict, statut)
            if etat == "ok" and isinstance(statut, int) and statut >= 500:
                issue, motif = "erreur_reseau", "statut_5xx"
            elif etat == "ok" and isinstance(statut, int) and statut >= 400:
                issue, motif = "ok", "statut_4xx"
            else:
                issue = etat
        bloc = structurel(reponse, ressources) if reponse is not None else None
        alias = self._alias_identite(cran)
        cle = (alias, hote)
        precedente = self._sequences.get(cle)
        sequence = 1 if precedente is None else precedente[0] + 1
        ecart = None if precedente is None else round(max(0.0, debut - precedente[1]), 3)
        self._sequences[cle] = (sequence, debut)

        # Ce que Wisp sait maintenant de l'hôte (pour les observations suivantes).
        h = self._hotes.setdefault(hote, _Hote())
        h.pages += 1
        h.defis += issue == "defi"
        h.refus += issue == "bloque"
        h.limites += issue == "limite"
        h.derniere = fin
        h.recentes.append(fin)
        if verdict is not None and verdict.fournisseur:
            h.fournisseur = fournisseur_code(verdict.fournisseur)
        if bloc is not None:
            h.api_vue = h.api_vue or int(bloc["type_contenu"] == "json")
            html = getattr(reponse, "html", "") or ""
            h.json_vu = h.json_vu or int(_JSON_EMBARQUE.search(html, 0, min(len(html), BORNE_BALISES)) is not None)
        apres = None
        if not interrompue:
            explicite = dict(self.observation(hote, type_page, cran, tentative).explicite)
            apres = Observation(VERSION_OBSERVATION, explicite, bloc)
        octets = int(bloc["octets_corps"]) if bloc is not None else 0
        action = tentee if tentee in CRANS else (cran if cran in CRANS else "rapide")
        if action not in possibles:
            possibles = (action,)  # aucun autre cran n'était disponible (parcours sans moteur `auto`)
        politique = politique if politique in VERSIONS_POLITIQUE else "regles-fixes"
        if distribution is None:
            # Politique déterministe : l'action choisie a la probabilité 1 et chaque autre cran possible, 0.
            propension, distribution = 1.0, {a: 1.0 if a == action else 0.0 for a in possibles}
        episode = Episode(
            id=str(uuid.uuid4()),
            version_schema=VERSION_SCHEMA,
            mission=self.mission,
            passe=self.passe,
            source=self.source or source_par_defaut(hote),
            commit=self.commit,
            empreinte_recette=self.empreinte_recette,
            hote=hote,
            type_page=type_page,
            identite=alias,
            sequence=sequence,
            adresse_hachee=adresse_hachee(adresse),
            tentative=tentative,
            observation_avant=observation_avant,
            action=action,
            politique=politique,
            version_politique=version_politique or VERSIONS_POLITIQUE[politique],
            actions_possibles=possibles,
            propension=propension,
            distribution=distribution,
            issue=issue,
            motif=motif,
            cout_ms=int(max(0.0, fin - debut) * 1000),
            cout_octets=octets,
            cout_requetes=0 if interrompue else 1,
            observation_apres=apres,
            ecart_s=ecart,
            horodatage=debut,
        )
        self.ecrivain.noter(episode)
