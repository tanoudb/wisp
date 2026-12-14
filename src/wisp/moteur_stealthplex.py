"""Moteur `stealthplex` : un client HTTP de repli qui change de bibliothèque de récupération, sans rien résoudre.

Il délègue chaque requête à la bibliothèque StealthPlex, limitée à ses sous-moteurs HTTP `curl_cffi` puis `wreq`.
Les sous-moteurs qui résolvent des défis ou masquent un navigateur automatisé (`cloudscraper`, `scrapling`,
`seleniumbase`) sont refusés à la construction : ce moteur ne résout aucun CAPTCHA, ne forge aucun jeton et ne
contourne aucun défi. Il se contente de relire la même adresse avec un autre client HTTP.

Comme le moteur `rapide` :
- le périmètre est vérifié avant chaque requête (`perimetre.verifier_url`) ;
- les redirections ne sont PAS suivies : `Reponse.location` les rend au parcours, qui les contrôle une à une ;
- il ne reprend jamais seul sur 429 ou 503 (le parcours possède cette reprise) ;
- un refus explicite d'accès (`gardes.refus_explicite` : 401, 451, 403 au motif `bannissement`) arrête la chaîne
  aussitôt : aucun autre sous-moteur n'est essayé.

On ne passe au sous-moteur suivant que si le verdict de `blocage.juger` demande une montée (`Verdict.escalade`) ou si
le sous-moteur a levé une erreur. La dernière réponse est toujours rendue telle quelle : c'est `escalade.py` qui la
juge à nouveau et décide de la suite.

`engine` nomme le sous-moteur qui a donné la dernière réponse (journaux, `resume.json`).
"""

from __future__ import annotations

import logging
import time
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from .blocage import juger
from .gardes import refus_explicite
from .magasins import magasin
from .moteur import Chrono, _en_fermant
from .parcours import Reponse
from .perimetre import DestinationRefusee, verifier_url

log = logging.getLogger(__name__)

# Les seuls sous-moteurs permis : des clients HTTP, sans résolution de défi ni navigateur masqué.
SOUS_MOTEURS_PERMIS = ("curl_cffi", "wreq")
SOUS_MOTEURS_DEFAUT = SOUS_MOTEURS_PERMIS


class MoteurStealthplex:
    """Un `Moteur` du parcours qui lit chaque adresse avec les sous-moteurs HTTP de StealthPlex (voir le module)."""

    nom = "stealthplex"
    reessaie_les_limites = False  # c'est le parcours qui possède la reprise sur 429 (voir `Parcours._lire_une`)

    def __init__(
        self,
        hotes_autorises: tuple[str, ...],
        hotes_recette: tuple[str, ...] = (),
        *,
        sous_moteurs: Iterable[str] = SOUS_MOTEURS_DEFAUT,
        timeout: float = 30.0,
        cafile: str | Path | None = None,
        entetes: Mapping[str, str] | None = None,
    ) -> None:
        choisis = tuple(sous_moteurs)
        interdits = [s for s in choisis if s not in SOUS_MOTEURS_PERMIS]
        if interdits:
            raise ValueError(f"sous-moteur refusé : {', '.join(interdits)} (permis : {', '.join(SOUS_MOTEURS_PERMIS)})")
        if not choisis:
            raise ValueError("aucun sous-moteur choisi")
        self.hotes_autorises = tuple(hotes_autorises)
        self.hotes_recette = tuple(hotes_recette)
        self.sous_moteurs = choisis
        self._timeout = timeout
        # Le magasin de CA de la vérification (chemin nommé, sinon celui du venv) : jamais un booléen.
        self._magasin = magasin(cafile)
        self._entetes = dict(entetes or {})
        self._clients: dict[str, Any] = {}
        self._cookies: dict[str, str] = {}
        self.engine: str | None = None  # le sous-moteur qui a donné la dernière réponse
        self.essais: tuple[str, ...] = ()  # les sous-moteurs essayés pour la dernière adresse, dans l'ordre

    @classmethod
    def manque(cls) -> str | None:
        """Ce qui manque pour lancer ce moteur, ou None."""
        try:
            import StealthPlex  # noqa: F401  # pyright: ignore[reportMissingImports] — paquet optionnel (voir `manque`)
        except ImportError:
            return "paquet stealthplex absent (uv sync)"
        return None

    # ── Cycle de vie ───────────────────────────────────────────────────────────────────────────────────────────

    def ouvrir(self) -> None:
        # Paquets optionnels : absents du dépôt par défaut (`manque()` le dit avant tout lancement).
        from StealthPlex.engines.registry import create_engine  # pyright: ignore[reportMissingImports]
        from StealthPlex.exceptions import StealthPlexError  # pyright: ignore[reportMissingImports]

        for nom in self.sous_moteurs:
            try:
                self._clients[nom] = create_engine(nom)  # type: ignore[arg-type]
            except StealthPlexError as erreur:
                log.warning("stealthplex : sous-moteur %s indisponible (%s)", nom, erreur)
        if not self._clients:
            raise RuntimeError(f"stealthplex : aucun sous-moteur installé parmi {', '.join(self.sous_moteurs)}")

    def fermer(self) -> None:
        chrono = Chrono()
        for nom, client in self._clients.items():
            session = getattr(client, "_session", None) or getattr(client, "_client", None)
            fermer = getattr(session, "close", None)
            if callable(fermer):
                try:
                    # Une fermeture de session HTTP n'a, elle non plus, aucune borne : elle est annoncée à
                    # `SEUIL_ETAPE_S` comme celle du navigateur, et notée sous le nom du sous-moteur.
                    _en_fermant(f"la session de {nom}", fermer, chrono, f"fermeture_{nom}")
                except Exception:  # noqa: BLE001 — fermer ne doit jamais masquer l'erreur d'origine
                    log.debug("stealthplex : fermeture de %s en erreur", client, exc_info=True)
        self._clients.clear()
        self._cookies.clear()
        if chrono.etapes_ms and log.isEnabledFor(logging.DEBUG):
            log.debug("stealthplex : fermeture en %.0f ms (%s)", chrono.total_ms, chrono.detail())

    # ── Lecture ────────────────────────────────────────────────────────────────────────────────────────────────

    def lire(self, adresse: str) -> Reponse:
        verifier_url(adresse, self.hotes_autorises)
        if not self._clients:
            raise RuntimeError("stealthplex : moteur non ouvert (appeler ouvrir())")
        essais: list[str] = []
        derniere: Reponse | None = None
        derniere_erreur: Exception | None = None
        for nom, client in self._clients.items():
            essais.append(nom)
            try:
                reponse = self._demander(nom, client, adresse)
            except DestinationRefusee:
                raise
            except Exception as erreur:  # noqa: BLE001 — une erreur de transport fait essayer le sous-moteur suivant
                log.debug("stealthplex : %s en erreur sur %s (%s)", nom, adresse, erreur)
                derniere_erreur = erreur
                continue
            derniere, self.engine = reponse, nom
            if refus_explicite(reponse.statut, reponse.entetes, reponse.html) is not None:
                break  # refus explicite : l'hôte est arrêté par le parcours, aucun autre client n'est essayé
            if not juger(reponse.statut, reponse.entetes, reponse.html).escalade:
                break
            log.debug("stealthplex : %s refusé sur %s, sous-moteur suivant", nom, adresse)
        self.essais = tuple(essais)
        if derniere is None:
            assert derniere_erreur is not None
            raise derniere_erreur
        return derniere

    def _demander(self, nom: str, client: Any, adresse: str) -> Reponse:
        options: dict[str, Any] = {"allow_redirects": False}
        if nom == "curl_cffi":
            options["verify"] = self._magasin
        debut = time.perf_counter()
        brute = client.request(
            "GET",
            adresse,
            headers=self._entetes or None,
            cookies=dict(self._cookies) or None,
            timeout=self._timeout,
            **options,
        )
        duree_ms = (time.perf_counter() - debut) * 1000
        # Filet : si un client a suivi une redirection malgré `allow_redirects=False`, la destination doit rester
        # dans le périmètre, sinon la réponse est refusée.
        finale = str(brute.url or adresse)
        if urlsplit(finale).hostname != urlsplit(adresse).hostname:
            verifier_url(finale, self.hotes_autorises)
        self._cookies.update(brute.cookies or {})
        entetes = {str(k).lower(): str(v) for k, v in (brute.headers or {}).items()}
        return Reponse(
            int(brute.status_code),
            finale,
            brute.text or "",
            duree_ms,
            entetes.get("location"),
            entetes,
            etapes_ms={nom: duree_ms},
        )

    def relire(self) -> Reponse | None:
        return None  # pas de JavaScript : la page ne change pas seule

    def description(self) -> dict[str, Any]:
        return {
            "nom": self.nom,
            "sous_moteurs": list(self.sous_moteurs),
            "engine": self.engine,
            "essais": list(self.essais),
            "perimetre": list(self.hotes_autorises),
            "hotes_recette": list(self.hotes_recette),
        }
