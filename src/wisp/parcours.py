"""Parcours d'un site par requêtes HTTP : file, ordre, dédoublonnage, reprise, rythme, robots.txt, arrêt sur alerte.

Ce que fait `Parcours` pour une recette : partir des adresses de départ, lire chaque page (le moteur), en tirer
enregistrements et liens (`recettes.extraire`), mettre les liens neufs en file, écrire le tout page par page dans
l'état (`etat.Etat`, SQLite). Profondeur d'abord : les fiches d'une liste avant la page suivante.

Le moteur est derrière une interface simple (`Moteur.lire`) : l'étape 4 y branche le navigateur sans toucher au
parcours. La décision d'arrêt est dans `sentinelle.Sentinelle`, que l'étape 4 complète.
Format et déroulement : `docs/recherche/recolte-generale-2026-11-12.md` § 3 et § 5.
"""

from __future__ import annotations

import fcntl
import hashlib
import json
import logging
import os
import random
import re
import threading
import time
import uuid
import zlib
from collections import Counter, deque
from collections.abc import Callable, Iterable, Mapping, Sequence
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime
from pathlib import Path
from typing import Any, Protocol
from urllib.parse import parse_qsl, urldefrag, urlencode, urljoin, urlsplit, urlunsplit

from . import pages_gardees, qualite
from .base import Driver
from .blocage import contenu_attendu_present, juger
from .devinette import deviner_la_suite, valeur_du_parametre
from .entetes import relever, source_de, valeur_valide
from .etat import Etat, Page, canonique
from .export import FORMAT_CSV, ecrire_exports
from .extraction import Signatures
from .gardes import multiplicateur_permis, refus_explicite
from .godmode import AVERTISSEMENT, neutraliser_recette
from .hotes import correspond, lignes_hors_site
from .identite import IdentiteRefusee
from .lecture import LECTURE_REDUITE, LectureHumaine, PlanDeLecture
from .memoire.producteur import Producteur
from .perimetre import DestinationRefusee
from .proxy_identite import ProxyInvalide
from .recettes import (
    SITEMAP_ROBOTS,
    Depart,
    Recette,
    ReleveEntete,
    Resultat,
    _est_local,
    chemin_et_parametres,
    contenu_json,
    corps_avec_valeur,
    extraire,
    niveaux_par_collection,
)
from .reglage_defis import MOTIF_OPTION_DESACTIVEE, ReglageDefis, defis_effectifs
from .reglages import charger, origine_seuils, seuils
from .robots import Robots, phrase_non_lu
from .robots_lecteur import NOTE_MEME_IP, SORTIE_DIRECTE, LecteurRobots, controler_proxy, refuser_proxy_d_identite
from .rythme import ATTENTE_MAX_S, STATUTS_LIMITE, Cadence, rythme_de
from .sentinelle import FENETRE, STATUTS_ALERTE, Alerte, Sentinelle, detecter_defi, verdict_identite
from .sitemap import ADRESSES_TOTAL_MAX, OCTETS_MAX, Lecture, filtrer, lire_sitemap, sitemaps_annonces

NOUVEAUX_ESSAIS = 2  # sur panne réseau, 500, 502, 504 (après le premier essai), attente croissante
STATUTS_A_RETENTER = frozenset({500, 502, 504})
# 429 et 503 portant `Retry-After` : on attend l'échéance du serveur (`DebitHote`) et on relit, au plus NOUVEAUX_ESSAIS
# fois ; au-delà de cette attente, ou sans `Retry-After`, la réponse est rendue à la sentinelle (arrêt, comme avant).
ATTENTE_RETRY_MAX_S = ATTENTE_MAX_S
ATTENTE_APRES_ALERTE_S = 3600  # « reprendre » conseille d'attendre 1 h (choix du document, § 5)
PAS_AFFICHAGE = 25
SITEMAP_FACTEUR_PAGES = 10  # `--pages-max N` : au plus 10 × N adresses de sitemap mises en file ...
SITEMAP_PLANCHER = 20  # ... et au moins 20 (de quoi filtrer sans relire le fichier)
LECTURE_AVANCE_MAX = 4  # pages d'après lues d'avance au plus quand la suite se devine (`devinette.py`)
PAS_ATTENTE_PORTE_S = 1.0  # la porte d'entrée relit la page toutes les secondes, sans rien faire d'autre
PAS_ATTENTE_HUMAIN_S = 1.0  # la pause d'un défi laissé à une personne relit la page toutes les secondes
# Repasser la porte en cours de passe : une protection pose parfois plusieurs laissez-passer à quelques secondes d'écart
# (l'Arena : défi, Turnstile, reCAPTCHA, CAPTCHA), qui expirent de même. Les défis vus moins de RAFALE_PORTE_S après le
# premier passage d'une porte, RAFALE_PORTE_MAX au plus ce premier compris, font partie de ce passage : ils ne comptent
# pas comme repassages et ne sont pas soumis à `ecart_min_s`.
RAFALE_PORTE_S = 120.0
RAFALE_PORTE_MAX = 4
REDIRECTIONS = frozenset({301, 302, 303, 307, 308})
REDIRECTIONS_MAX = 5  # sauts suivis un à un, chacun contrôlé avant d'être demandé
PASSES_NON_FINIES = ("en_cours", "arretee", "interrompue", "limitee")
# Porte déclarée avec sa durée (`porte_entree.duree_s`, identité persistante) : le défi revenu au plus TOLERANCE_PORTE_S
# avant la fin de cette durée est encore attendu. L'heure du passage est notée par le moteur quelques secondes APRÈS la
# pose du cookie par le site (défi validé, page rechargée, puis relue) : sans marge, un cookie de 24 h qui expire
# pendant une visite, à l'heure exacte, serait pris pour un oubli du visiteur. Au-delà de la marge, c'est une alerte.
TOLERANCE_PORTE_S = 60


class _SautRefuse(Exception):
    """Une redirection mène à un endroit qu'on ne demandera pas (alerte, ou interdit par robots.txt)."""

    def __init__(self, alerte: Alerte | None) -> None:
        super().__init__(alerte.detail if alerte else "interdit par robots.txt")
        self.alerte = alerte


class RefusParcours(Exception):
    """Refus avant toute page lue (recette, autorisation, robots.txt, verrou, passe non finie) : code de sortie 2."""


# ═══ Verrou ════════════════════════════════════════════════════════════════════════════════════


class Verrou:
    """Empêche deux passes en même temps sur la même recette (verrou de fichier : il disparaît avec le processus)."""

    def __init__(self, chemin: Path) -> None:
        self.chemin = chemin
        self._fichier: Any = None

    def prendre(self) -> None:
        self.chemin.parent.mkdir(parents=True, exist_ok=True)
        fichier = self.chemin.open("a+")
        try:
            fcntl.flock(fichier, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            fichier.seek(0)
            pid = fichier.read().strip()
            fichier.close()
            raise RefusParcours(
                f"verrou pris : une passe tourne déjà sur cette recette{f' (processus {pid})' if pid else ''}"
                f" ({self.chemin})"
            ) from None
        fichier.seek(0)
        fichier.truncate()
        fichier.write(str(os.getpid()))
        fichier.flush()
        self._fichier = fichier

    def liberer(self) -> None:
        if self._fichier is not None:
            fcntl.flock(self._fichier, fcntl.LOCK_UN)
            self._fichier.close()
            self._fichier = None

    def pris(self) -> bool:
        """Vrai si quelqu'un d'autre tient le verrou (essai non bloquant, aussitôt relâché)."""
        if not self.chemin.exists():
            return False
        with self.chemin.open("a+") as fichier:
            try:
                fcntl.flock(fichier, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                return True
            fcntl.flock(fichier, fcntl.LOCK_UN)
            return False


# ═══ Moteur ════════════════════════════════════════════════════════════════════════════════════


@dataclass
class Reponse:
    statut: int | None
    adresse_finale: str
    html: str
    duree_ms: float
    location: str | None = None  # destination d'une redirection que le moteur n'a pas suivie
    entetes: dict[str, str] = field(
        default_factory=dict
    )  # en-têtes de la réponse (clés en minuscules), si le moteur les donne
    corps: bytes | None = None  # le corps tel que reçu (`lire_borne`) : un fichier de sitemap peut être compressé
    tronque: bool = False  # `corps` coupé à la borne demandée
    # Sous-ressources de la page (hors navigation) : demandées, et refusées par un 403 du même hôte. Un moteur sans
    # navigateur n'en charge aucune : 0 est alors exact. Seul le navigateur les compte (`ressources_de_la_page`).
    ressources_demandees: int = 0
    ressources_refusees: int = 0
    # Durée de chaque étape d'une lecture de la façade (`wisp.api`), en millisecondes, dans l'ordre où elle a été
    # mesurée : `lancement`, `onglet`, `goto`, `défi`, `chargement`, `attente`, `pose`, `état`, `lecture`,
    # `fermeture`. Dit où passe une lecture lente (~31 s au lieu de 1,6 s, mesurée le 14/12/2026) ; vide pour une
    # `Reponse` qui ne vient pas de la façade (moteur, recette, projet qui la construit à la main).
    etapes_ms: dict[str, float] = field(default_factory=dict)


class Moteur(Protocol):
    """Ce que le parcours demande à un moteur : ouvrir, lire une adresse, fermer, se décrire."""

    def ouvrir(self) -> None: ...

    def fermer(self) -> None: ...

    def lire(self, adresse: str) -> Reponse: ...

    def relire(self) -> Reponse | None:
        """La page courante telle qu'elle est maintenant, SANS nouvelle requête ; None si le moteur ne peut pas
        (pas de JavaScript : la page ne change pas seule). Sert à la porte (entrée et repassages)."""
        ...

    def description(self) -> dict[str, Any]: ...

    # Facultatifs (le parcours les cherche avec `getattr`) :
    #   regler_lecture(legere: bool) : la prochaine page est parcourue vite (interaction légère) ou lue en entier ;
    #   refus_ressources() -> list[(adresse, statut, nature du défi ou None, motif ou None)] : les 403 reçus depuis le
    #   dernier appel pour des ressources de la page (photo, appel de données) du même hôte, que la sentinelle traite
    #   comme un refus, ou comme un défi si leur corps en est un (`RefusRessource`) ; le motif `bannissement` bannit
    #   l'identité ; un couple (adresse, statut) vaut un refus franc ;
    #   lire_borne(adresse, octets) -> Reponse : comme `lire`, mais le corps (`Reponse.corps`, octets bruts) n'est
    #   jamais lu au-delà de `octets` (`Reponse.tronque`) : ce qu'exige un fichier de sitemap (départ `sitemap`).


class MoteurDriver:
    """Un `engines.base.Driver` vu comme un `Moteur`. `verifier` (périmètre) est appelé avant chaque requête."""

    def __init__(self, driver: Driver, nom: str) -> None:
        self.driver = driver
        self.nom = nom
        self._session = False

    def ouvrir(self) -> None:
        self.driver.open()
        self.driver.start_session()  # une seule session : les cookies passent d'une page à l'autre
        self._session = True

    def fermer(self) -> None:
        try:
            if self._session:
                self.driver.close_session()
        finally:
            self._session = False
            self.driver.close()

    def lire(self, adresse: str) -> Reponse:
        self.driver.verifier(adresse)
        navigation = self.driver.navigate(adresse)
        self._apres_navigation(adresse, navigation)
        etat_page = getattr(self.driver, "etat_page", None)
        entetes = dict(etat_page()[2]) if etat_page is not None else {}
        html = self._corps_de_page(entetes)
        # Après la lecture du DOM : l'API synchrone de Playwright ne livre ses événements que pendant un appel.
        relever = getattr(self.driver, "ressources_de_la_page", None)
        demandees, refusees = relever() if relever is not None else (0, 0)
        # Le HTML rendu par Chrome est gardé tel que lu (`--garder-pages`) : c'est lui que l'extraction a vu.
        pages_gardees.noter(
            adresse,
            moteur=pages_gardees.CHROME,
            statut=navigation.status,
            type_contenu=entetes.get("content-type", "text/html"),
            corps=html,
            location=getattr(self.driver, "location", None),
        )
        return Reponse(
            navigation.status,
            navigation.url,
            html,
            navigation.duration_ms,
            getattr(self.driver, "location", None),
            entetes,
            ressources_demandees=demandees,
            ressources_refusees=refusees,
        )

    def _apres_navigation(self, adresse: str, navigation: Any) -> None:
        """Crochet : ce que le moteur fait de la page chargée avant de la lire (rien ici ; le moteur `navigateur` y joue
        le `chargement` de la recette)."""

    def _corps_de_page(self, entetes: dict[str, str]) -> str:
        """Le texte de la page : son DOM rendu, sauf pour une réponse JSON, que le navigateur enveloppe dans du HTML
        (`<pre>`) et échappe : le corps brut de la réponse de navigation est alors rendu (`Driver.content`)."""
        if "json" in entetes.get("content-type", "").lower():
            return self.driver.content()
        return self.driver.dom()

    def relire(self) -> Reponse | None:
        etat_page = getattr(self.driver, "etat_page", None)
        if etat_page is None or not self.driver.executes_javascript:
            return None
        statut, adresse, entetes = etat_page()
        return Reponse(statut, adresse, self._corps_de_page(dict(entetes)), 0.0, None, dict(entetes))

    def regler_lecture(self, legere: bool) -> None:
        """Dit au pilote comment lire la prochaine page : vite (interaction légère) ou en entier. Sans effet pour un
        pilote qui n'a pas ce réglage (`lecture_legere`)."""
        if hasattr(self.driver, "lecture_legere"):
            self.driver.lecture_legere = legere

    def regler_sans_geste(self, sans: bool) -> None:
        """Dit au pilote de ne jouer aucun geste de visiteur (souris, défilement, pauses) pour la page qu'il lit :
        la lecture d'un profil sur un site sans protection. Sans effet pour un pilote qui n'a pas ce réglage."""
        if hasattr(self.driver, "lecture_sans_geste"):
            self.driver.lecture_sans_geste = sans

    def lire_fiche(self, adresse: str, *, legere: bool = True) -> Reponse:
        """Lit une page avec le même pilote (mêmes cookies, même contexte) : la fiche d'une liste lue derrière un
        défi. Un défi sur la fiche se passe comme sur la liste (le passage existant du pilote). L'interaction est la
        légère par défaut (celle d'une page parcourue vite, 2,8 s au lieu de 7,2 s) ; `legere=False` : l'interaction
        complète, quand le plan de lecture des fiches (`pages_lues`) le veut. Six fiches tiennent dans l'essai."""
        ancienne = getattr(self.driver, "lecture_legere", None)
        self.regler_lecture(legere)
        try:
            return self.lire(adresse)
        finally:
            if ancienne is not None:
                self.regler_lecture(ancienne)

    def refus_ressources(self) -> list[tuple]:
        """Les 403 reçus pour des ressources de la page depuis le dernier appel (rien si le pilote ne les relève) :
        (adresse, statut, nature du défi ou None) pour le moteur `wisp`."""
        relever = getattr(self.driver, "refus_ressources", None)
        return list(relever()) if relever is not None else []

    @property
    def reessaie_les_limites(self) -> bool:
        """Le pilote retente-t-il lui-même un 429 ou 503 (`nb_essais` > 1) ? Alors le parcours ne le refait pas."""
        return getattr(self.driver, "_nb_essais", 1) > 1

    @property
    def fenetre_visible(self) -> bool:
        """Une personne peut-elle voir la page et agir dessus ? Faux pour un client HTTP ou sans fenêtre."""
        return False

    @property
    def identite(self):
        """L'identité persistante du pilote (moteur `wisp` en mode `identite`), ou None."""
        return getattr(self.driver, "identite_courante", None)

    def description(self) -> dict[str, Any]:
        return {
            "nom": self.nom,
            "pilote": self.driver.name,
            "configuration": self.driver.configuration(),
            "versions": self.driver.versions(),
        }


# ═══ Parcours ══════════════════════════════════════════════════════════════════════════════════


@dataclass
class Options:
    tranche: dict[str, str] = field(default_factory=dict)
    pages_max: int | None = None
    sans: tuple[str, ...] = ()
    tout_refaire: bool = False
    # Veille (`wisp recolte veiller`) : chaque cycle est une passe neuve. Une passe d'avant non finie (`limitee`,
    # `interrompue`, `arretee`) est close en `abandonnee` au lieu de faire refuser le cycle ; ses enregistrements
    # restent (ils servent à dire les nouveautés). Jamais posé par une commande one-shot.
    nouvelle_passe: bool = False
    # `--robots` : respecter robots.txt (pages interdites, `Crawl-delay` strict). Par défaut il est ignoré, comme dans
    # Scrapling et Crawl4AI ; la recette peut le demander aussi (`robots: {respecter: true}`).
    respecter_robots: bool = False
    sans_cache: bool = False  # `--sans-cache` : aucune requête conditionnelle (ETag, Last-Modified), robots.txt relu
    proxy_robots: str | None = (
        None  # `--proxy-robots` : sortie de la lecture de robots.txt (sinon la recette, sinon direct)
    )
    user_agent_robots: str | None = None  # `--user-agent-robots` : en-tête User-Agent de la lecture de robots.txt
    # Lecture humaine (`lecture.py`) : durées de page dispersées et retours à la liste pris sur le budget de pages.
    # Éteinte par défaut : seul le scénario `visite` l'allume ; la récolte générale ne change pas.
    lecture: LectureHumaine | None = None
    # Chaque lancement (`lancer` ou `reprendre`) est une visite neuve d'un navigateur relancé (scénario `visite` à état
    # durable, I9) : sa première page passe par la porte d'entrée (attente sans action, porte revenue trop tôt), et un
    # 403 y vaut bannissement, comme à la première page d'une passe. Éteinte par défaut : une reprise reste une reprise.
    entree_a_chaque_lancement: bool = False
    # Défis (`reglage_defis.py`) : None = ce que dit la recette (clic vrai par défaut). Posé, la valeur est gardée dans
    # l'état de la passe : une reprise garde le même réglage.
    defis: ReglageDefis | None = None
    # `--hote` : hôtes (ou jokers `*.domaine`) ajoutés à ceux de la recette pour cette récolte. Déjà fondus dans
    # `recette.hotes` par la ligne de commande (`cli.commun.recette_elargie`) ; gardés ici, dans l'état de la
    # passe, pour qu'une reprise garde le même périmètre.
    hotes_en_plus: tuple[str, ...] = ()
    # Mémoire des sites (`wisp.memoire`) : chaque tentative est notée (vrai par défaut, ne change aucune conduite) ;
    # `--sans-memoire` coupe lecture et écriture. `source` : `--source` impose la provenance des épisodes (sinon
    # `synthetique` pour un hôte local, `reel` ailleurs). Gardées dans l'état de la passe.
    memoire: bool = True
    source: str | None = None
    # Mission sensible (`--sensible [NOM]`) : son identifiant. Les épisodes vont dans une mémoire à part, la mémoire
    # partagée n'est que lue (lecture seule) ; gardé dans l'état de la passe, une reprise le retrouve et le dit.
    sensible: str | None = None
    # Règles de mémoire : `--cerveau` (vrai), `--sans-cerveau` (faux), None : la clé `cerveau` de la recette.
    cerveau: bool | None = None
    # Partie 2 : `--exploration ε` (collecte avec exploration journalisée, hôtes d'expérience seulement) et
    # `--sans-modele` (aucun modèle appris, même actif). Lus par `wisp.ia`, jamais par les gardes.
    exploration: float | None = None
    sans_modele: bool = False
    # `--godmode` (`godmode.py`) : lève les garde-fous configurables (robots.txt, autorisation exigée, rythme,
    # plafonds, abandons mous de la sentinelle) ; jamais les lignes dures (aucun solveur). Éteint par défaut,
    # gardé dans l'état de la passe : une reprise reste en godmode.
    godmode: bool = False
    # `--strict` : une page attendue qui n'a rien rendu (échec de lecture : `compteurs()['echecs']`) rend le code de
    # sortie non nul (1), même quand la passe est terminée. Éteint par défaut : Stok décide sur le code (0 fini, 127
    # introuvable, 130 interrompu, autre = nouvel essai), et un 404 n'est pas à réessayer. Gardé dans l'état de la
    # passe : une reprise garde le même réglage.
    strict: bool = False

    @property
    def ignorer_robots(self) -> bool:
        """Le défaut : robots.txt n'est pas lu (ni `Disallow`, ni `Crawl-delay`). Seul `--robots` le fait respecter."""
        return not self.respecter_robots


@dataclass
class Bilan:
    code: int  # 0 terminée (ou limite atteinte) ; 3 arrêtée sur alerte ; 1 interrompue
    statut: str  # terminee, limitee, arretee, interrompue
    passe: int
    arret: dict[str, Any] | None
    resume: dict[str, Any]
    dossier_passe: Path


SANS_ROBOTS = "défaut : robots.txt non appliqué (sans --robots)"


def robots_respecte_dans(gardees: Mapping[str, Any]) -> bool:
    """Le réglage robots.txt d'une passe déjà écrite. Une passe d'avant le 05/12 ne dit que `ignorer_robots` (alors
    absent = respecté) : elle garde sa conduite à la reprise."""
    if "respecter_robots" in gardees:
        return bool(gardees["respecter_robots"])
    return not bool(gardees.get("ignorer_robots", False))


def _empreinte(texte: str) -> str:
    return "sha256:" + hashlib.sha256(texte.encode("utf-8")).hexdigest()


def pages_faites(n: int) -> str:
    """« 0 page faite », « 1 page faite », « 2 pages faites » (le pluriel français commence à 2)."""
    return f"{n} page faite" if n < 2 else f"{n} pages faites"


def nettoyer(texte: str) -> str:
    """Retire les caractères de contrôle (une adresse ou un texte du site ne doit pas piloter le terminal)."""
    return "".join(c if c.isprintable() else "?" for c in str(texte))


def _hote(adresse: str) -> str:
    return (urlsplit(adresse).hostname or "").lower()


def _origine(adresse: str) -> str:
    morceaux = urlsplit(adresse)
    return f"{morceaux.scheme.lower()}://{morceaux.netloc.lower()}"


def proxy_masque_de(nom_identite: str) -> str | None:
    """Le proxy (masqué) d'une identité persistante, ou None. Une lecture impossible n'est pas notre refus à nous : le
    moteur de l'identité la refusera avec son vrai motif."""
    from .identite import lire_proxy

    try:
        proxy = lire_proxy(nom_identite)
    except (ProxyInvalide, OSError, ValueError):
        return None
    return None if proxy is None else proxy.masque()


def _adresse_du_depart(depart: Depart) -> str:
    """L'adresse dont l'origine donne le robots.txt d'un départ : l'adresse, le sitemap, ou le site (`robots`)."""
    return depart.url or (depart.site if depart.sitemap == SITEMAP_ROBOTS else depart.sitemap) or ""


def _chemin_et_requete(adresse: str) -> str:
    morceaux = urlsplit(adresse)
    return (morceaux.path or "/") + (f"?{morceaux.query}" if morceaux.query else "")


_JOURNAL = logging.getLogger("wisp.recolte")


def lignes_alertes(alertes: Mapping[str, Any]) -> list[str]:
    """Les alertes de lecture d'une passe, prêtes à afficher : le total, puis les plus fréquentes avec un exemple."""
    total, groupes = alertes["total"], alertes["groupes"]
    if not total:
        return ["Alertes de lecture : aucune."]
    lignes = [f"Alertes de lecture : {total} au total, {len(groupes)} sorte(s) parmi les plus fréquentes :"]
    for g in groupes:
        lignes.append(nettoyer(f"  {g['nb']} × {g['type']} · {g['exemple_message']} (ex. {g['exemple_adresse']})"))
    return lignes


def _maintenant() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _secondes(depuis: str, jusqu_a: str) -> float:
    """Secondes entre deux horodatages ISO (l'horloge de la porte : elle survit à une reprise, comme l'état)."""
    return (datetime.fromisoformat(jusqu_a) - datetime.fromisoformat(depuis)).total_seconds()


def _valider(entetes: Mapping[str, str], nom: str) -> str | None:
    """Un validateur de cache (`etag`, `last-modified`) dans les en-têtes d'une réponse, sans tenir compte de la casse ;
    `None` s'il est absent, vide, trop long ou porteur d'un caractère de contrôle (il serait renvoyé tel quel au
    serveur : un site hostile n'écrit pas dans nos requêtes)."""
    for cle, valeur in entetes.items():
        if str(cle).lower() == nom:
            texte = str(valeur).strip()
            if not texte or len(texte) > 512 or any(ord(c) < 32 or ord(c) == 127 for c in texte):
                return None
            return texte
    return None


def mode_sensible_de_la_reprise(gardees: Mapping[str, Any], demande: str | None) -> str | None:
    """Le mode sensible d'une reprise : celui gardé dans l'état de la passe, même sans `--sensible`. Une passe ne
    change jamais de mémoire en route : `--sensible` sur une passe qui ne l'était pas, ou un autre nom, est refusé.
    `demande` vide (`--sensible` sans nom) : la mission de la passe, quelle qu'elle soit."""
    garde = gardees.get("sensible")
    if demande is None or (demande == "" and garde is not None) or demande == garde:
        return garde
    if garde is None:
        raise RefusParcours(
            "la passe n'a pas été lancée en mission sensible : elle se reprend sans --sensible (une passe ne change "
            "pas de mémoire en route)"
        )
    raise RefusParcours(f"la passe est la mission sensible « {garde} » : --sensible {demande} ne la reprend pas")


SIGNE_REFUS_EXPLICITE = "refus_explicite"


def _est_un_refus(reponse: Reponse) -> bool:
    """Une réponse qui interdit d'envoyer d'autres requêtes avant examen : limite de débit, refus explicite d'accès,
    verdict `limite` ou `bloque`."""
    if reponse.statut in STATUTS_LIMITE or refus_explicite(reponse.statut, reponse.entetes, reponse.html):
        return True
    return juger(reponse.statut, reponse.entetes, reponse.html).etat in ("limite", "bloque")


def _alerte_refus_explicite(adresse: str, reponse: Reponse) -> Alerte | None:
    """L'alerte d'un refus explicite d'accès (`gardes.refus_explicite`), qui arrête l'hôte pour la passe, ou None. Son
    motif est le code du refus : `bannissement` vaut bannissement de l'identité (`verdict_identite`)."""
    code = refus_explicite(reponse.statut, reponse.entetes, reponse.html)
    if code is None:
        return None
    detail = f"refus explicite d'accès ({code}) : statut {reponse.statut}"
    return Alerte(SIGNE_REFUS_EXPLICITE, detail, adresse, reponse.statut, motif=code)


def _refus_explicite_de(etat: Etat, passe: int) -> dict[str, Any] | None:
    """Le refus explicite d'accès noté dans la passe (son arrêt, ou l'arrêt d'une visite partagée), ou None."""
    arret = etat.passe(passe).get("arret")
    if isinstance(arret, dict) and arret.get("signe") == SIGNE_REFUS_EXPLICITE:
        return arret
    for evenement in etat.evenements(passe):
        detail = evenement.get("detail")
        if evenement["genre"] == "arret" and isinstance(detail, dict) and detail.get("signe") == SIGNE_REFUS_EXPLICITE:
            return detail
    return None


def _page_ordinaire(reponse: Reponse | None) -> bool:
    """Vrai si la page relue est en 2xx et sans défi : la vraie page est là."""
    return (
        reponse is not None
        and reponse.statut is not None
        and 200 <= reponse.statut < 300
        and detecter_defi(reponse.html, reponse.entetes) is None
    )


class Parcours:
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
    def lancer(self) -> Bilan:
        """Nouvelle passe. Refuse (`RefusParcours`) avant toute page si quelque chose ne va pas."""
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
            self.moteur.fermer()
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

    def visiter_partage(self, identite: str, pages_max: int) -> Bilan:
        """Une visite de l'identité `identite` sur une récolte partagée par plusieurs identités (étape 4.2) : au plus
        `pages_max` pages de la file commune, chacune prise par une seule identité à la fois.

        La passe est ouverte par la première visite, rejointe par les suivantes, jamais rouverte une fois finie
        (`Etat.passe_partagee`). Avant toute requête : les pages que l'identité tenait encore (coupure) et celles des
        identités qui ne travaillent plus (verrou de travail libre) reviennent en file ; puis la première page est
        prise. Rien à prendre : aucun navigateur n'est ouvert (`attente` si d'autres identités tiennent encore des
        pages, `terminee` si la récolte est finie). Chaque visite est un navigateur relancé : sa première page passe la
        porte d'entrée, un refus y vaut bannissement.

        Au premier signe de la sentinelle (`alerte` ou `banni`), l'identité s'arrête tout de suite : aucun nouvel
        essai, aucune page de plus ; la page qu'elle tenait revient en file (événement `rendue`) et la passe continue
        pour les autres identités (elle n'est jamais notée `arretee` par une identité). La visite qui finit la passe
        écrit les exports et `resume.json` ; les autres ne les touchent pas (une seule écriture).
        `resume.travail_fini` : plus rien à faire pour personne (passe finie, ou borne `pages_max` de la recette
        atteinte pour la récolte entière)."""
        from .gestionnaire import travailleur_vivant, verrou_travailleur  # le gestionnaire importe ce module

        self._controles()
        self._refuser_sitemap_partage()
        self._refuser_proxy_robots_du_partage([proxy_masque_de(identite)], None)
        self._identite_partage = identite
        self.options.pages_max = pages_max
        self._debut_visite = self._horodatage()
        travail = verrou_travailleur(self.dossier, identite)
        etat = Etat(self.dossier / "etat.sqlite3")
        passe: int | None = None
        ouvert = False
        try:
            passe, sorte = etat.passe_partagee(
                recette=self.recette.nom,
                empreinte=self.empreinte,
                texte_recette=self.texte_recette,
                chemin_recette=self.chemin_recette,
                moteur=self.moteur.description(),
                options={**self._options_gardees(), "pages_max": None, "partagee": True},
                quand=self._horodatage(),
                departs=[(d.url, d.type) for d in self.recette.depart if d.url is not None],
                ignores=self.recette.parametres_ignores,
                plafonds=self.recette.bornes.par_type,
            )
            if not (etat.passe(passe)["options"] or {}).get("partagee"):
                raise RefusParcours(
                    f"la passe {passe} de ce dossier a été lancée sans identités (`recolte lancer`) : une récolte "
                    "partagée ne la rejoint jamais (sa reprise remettrait en file les pages des identités) ; autre "
                    "dossier, ou la finir d'abord"
                )
            if etat.passe(passe)["empreinte"] != self.empreinte:
                raise RefusParcours(
                    f"la recette a changé depuis le début de la passe partagée {passe} : une récolte partagée garde "
                    "la même recette jusqu'au bout"
                )
            etat.noter_identite(passe, identite, self._horodatage())
            etat.rendre_de(passe, identite)
            rendues = etat.liberer_orphelines(
                passe, lambda nom: nom == identite or travailleur_vivant(self.dossier, nom)
            )
            if rendues:
                etat.evenement(passe, "orphelines", {"identite": identite, "rendues": rendues}, self._horodatage())
            reprise = sorte != "ouverte"
            self._preparer(etat, passe, reprise)
            if sorte == "finie":
                return self._finir_visite_partagee(etat, passe, "finie", None)
            refus = _refus_explicite_de(etat, passe)
            if refus is not None:  # une autre identité a reçu un refus explicite d'accès : plus aucune page
                self._ecran(f"Hôte arrêté pour la passe : {refus['detail']}. Aucune page de plus.")
                return self._finir_visite_partagee(etat, passe, "arretee", None, travail_fini=True)
            self._reservee = None if self._borne_partagee_atteinte() else etat.prochaine(passe, identite=identite)
            if self._reservee is None:
                statut = "limitee" if self._borne_partagee_atteinte() else self._file_vide()
                return self._finir_visite_partagee(etat, passe, statut, None)
            self._verifier_le_depart(reprise=reprise)  # robots.txt (cache du disque) avant que le navigateur ne s'ouvre
            self._ouvrir_memoire()  # chaque visite, dans son processus, a son écrivain et sa passe de la mémoire
            self._brancher_memoire()
            ouvert = True
            self._ouvrir_le_moteur()
            self._annoncer(etat, passe, reprise)
            statut, arret = self._boucle_gardee()
            return self._finir_visite_partagee(etat, passe, statut, arret)
        finally:
            try:
                if passe is not None:
                    etat.rendre_de(passe, identite)  # rien ne reste tenu par une visite finie (ou coupée)
                self._reservee = None
                self._fermer_memoire()
                if ouvert:
                    self.moteur.fermer()
            finally:
                etat.fermer()
                travail.close()

    def ouvrir_passe_partagee(
        self, identites: Mapping[str, str | None], politique: Mapping[str, Any] | None = None
    ) -> Verrou:
        """Lancement d'une récolte partagée (`recolte lancer --identites`), sans aucune requête : les refus de `lancer`,
        puis une passe neuve (ses départs en file, ses identités notées avec leur proxy masqué). Rend le verrou de la
        récolte, PRIS : aucun autre lancement, seul ou partagé, tant que les identités travaillent. Chaque visite lit
        robots.txt et passe la porte d'entrée elle-même."""
        self._controles()
        self._refuser_sitemap_partage()
        self._refuser_proxy_robots_du_partage(identites.values(), politique)
        self._verifier_le_depart()  # robots.txt lu UNE fois ici (cache disque) : les visites le reprennent
        verrou = Verrou(self.dossier / "verrou")
        verrou.prendre()
        etat = Etat(self.dossier / "etat.sqlite3")
        try:
            derniere = self._refus_lancer(etat)
            if self.options.tout_refaire and derniere:
                if derniere["statut"] in PASSES_NON_FINIES:
                    etat.terminer_passe(derniere["numero"], "abandonnee", derniere["arret"], self._horodatage())
                etat.effacer_enregistrements()
            passe = etat.ouvrir_passe(
                self.recette.nom,
                self.empreinte,
                self.texte_recette,
                self.chemin_recette,
                self.moteur.description(),
                {**self._options_gardees(), "pages_max": None, "partagee": True},
                self._horodatage(),
            )
            etat.empiler(
                passe,
                [(d.url, d.type) for d in self.recette.depart if d.url is not None],
                self.recette.parametres_ignores,
                self.recette.bornes.par_type,
            )
            etat.enregistrer_identites(passe, identites, self._horodatage())
            if politique is not None:
                etat.noter_politique(passe, politique)  # budget et seuil du renouvellement : la reprise les retrouve
            self._evenement(etat, passe, "debut", {"moteur": "navigateur", "identites": list(identites)})
            self._noter_robots_du_lancement(etat, passe)
        except BaseException:
            verrou.liberer()
            raise
        finally:
            etat.fermer()
        return verrou

    def reprendre_passe_partagee(
        self, identites: Mapping[str, str | None], politique: Mapping[str, Any] | None = None
    ) -> Verrou:
        """Reprise d'une récolte partagée (`recolte reprendre`) : verrou de la récolte pris ; refus si une identité de
        la passe travaille encore (son verrou de travail est tenu : un processus resté en vie après une coupure) ; sinon
        les pages « en cours » d'une coupure reviennent toutes en file, la passe est remise en cours et les nouvelles
        identités sont notées. Rend le verrou, PRIS."""
        from .gestionnaire import travailleur_vivant  # le gestionnaire importe ce module

        self._refuser_proxy_robots_du_partage(identites.values(), politique)
        self._verifier_le_depart(reprise=True)  # robots.txt lu une fois ici (cache) : les visites le reprennent
        verrou = Verrou(self.dossier / "verrou")
        verrou.prendre()
        etat = Etat(self.dossier / "etat.sqlite3")
        try:
            passe = etat.derniere_passe()
            if passe is None or not (passe["options"] or {}).get("partagee"):
                raise RefusParcours("la dernière passe de cette récolte n'est pas partagée entre identités")
            if passe["statut"] not in PASSES_NON_FINIES:
                raise RefusParcours(f"la passe {passe['numero']} est {passe['statut']} : rien à reprendre")
            if passe["empreinte"] != self.empreinte:
                raise RefusParcours(
                    f"la recette a changé depuis le début de la passe partagée {passe['numero']} : une récolte "
                    "partagée garde la même recette jusqu'au bout"
                )
            noms = {i["nom"] for i in etat.identites(passe["numero"])} | set(
                etat.en_cours_par_identite(passe["numero"])
            )
            vivantes = sorted(nom for nom in noms if travailleur_vivant(self.dossier, nom))
            if vivantes:
                raise RefusParcours(
                    f"l'identité {', '.join(vivantes)} travaille encore sur cette récolte (verrou de travail tenu) : "
                    "attendre la fin de son processus avant de reprendre"
                )
            remises = etat.reprendre_passe(passe["numero"])
            if list(self.options.hotes_en_plus) != list((passe["options"] or {}).get("hotes_en_plus", ())):
                etat.noter_options(
                    passe["numero"], {**passe["options"], "hotes_en_plus": list(self.options.hotes_en_plus)}
                )  # `--hote` de cette reprise : le périmètre de la passe s'élargit, et le reste
            etat.enregistrer_identites(passe["numero"], identites, self._horodatage())
            if politique is not None:
                etat.noter_politique(passe["numero"], politique)
            detail = {"pages_remises_en_file": remises, "identites": list(identites)}
            self._evenement(etat, passe["numero"], "reprise", detail)
            self._noter_robots_du_lancement(etat, passe["numero"])
        except BaseException:
            verrou.liberer()
            raise
        finally:
            etat.fermer()
        return verrou

    # ── Renouvellement des identités tombées (`gestionnaire.Renouveleur`) ─
    def _passe_partagee(self, etat: Etat) -> int:
        passe = etat.derniere_passe()
        assert passe is not None
        return passe["numero"]

    def passe_finie(self) -> bool:
        """La récolte partagée est-elle déjà finie (terminée, ou limite de la recette atteinte) ? Une identité qui tombe
        alors n'a pas à être remplacée."""
        etat = Etat(self.dossier / "etat.sqlite3")
        try:
            passe = etat.derniere_passe()
            return passe is not None and passe["statut"] in ("terminee", "limitee")
        finally:
            etat.fermer()

    def refus_explicite(self) -> dict[str, Any] | None:
        """Le refus explicite d'accès (`gardes`) reçu dans la dernière passe, tel que noté à l'arrêt, ou None. Après
        lui, aucune identité neuve pour cet hôte dans la passe (`gestionnaire.Renouveleur`) et plus aucune visite."""
        etat = Etat(self.dossier / "etat.sqlite3")
        try:
            passe = etat.derniere_passe()
            return None if passe is None else _refus_explicite_de(etat, passe["numero"])
        finally:
            etat.fermer()

    def noms_identites(self) -> list[str]:
        """Toutes les identités de la récolte, tombées comprises : leurs noms et leurs proxys ne resservent pas."""
        etat = Etat(self.dossier / "etat.sqlite3")
        try:
            return [i["nom"] for i in etat.identites(self._passe_partagee(etat))]
        finally:
            etat.fermer()

    def nb_renouvellements(self) -> int:
        """Le budget déjà consommé : les identités neuves créées dans cette récolte, avant et après une reprise."""
        etat = Etat(self.dossier / "etat.sqlite3")
        try:
            return sum(1 for e in etat.evenements(self._passe_partagee(etat)) if e["genre"] == "renouvellement")
        finally:
            etat.fermer()

    def identites_remplacees(self) -> set[str]:
        """Les identités tombées qui ont déjà leur remplaçante (événements `renouvellement` de la passe)."""
        etat = Etat(self.dossier / "etat.sqlite3")
        try:
            evenements = etat.evenements(self._passe_partagee(etat))
            return {e["detail"]["ancienne"] for e in evenements if e["genre"] == "renouvellement"}
        finally:
            etat.fermer()

    def noter_renouvellement(self, ancienne: str, fin: str, neuve: str, proxy: str | None) -> None:
        """Note dans l'état de la passe l'identité neuve et le remplacement, en un seul geste."""
        etat = Etat(self.dossier / "etat.sqlite3")
        try:
            etat.noter_renouvellement(self._passe_partagee(etat), ancienne, fin, neuve, proxy, self._horodatage())
        finally:
            etat.fermer()

    def noter_renouvellement_refuse(self, ancienne: str, fin: str, motif: str) -> None:
        """Une identité tombée n'est pas remplacée : l'événement garde le motif (budget épuisé, plus de proxy…)."""
        etat = Etat(self.dossier / "etat.sqlite3")
        try:
            detail = {"ancienne": ancienne, "fin": fin, "motif": motif}
            etat.evenement(self._passe_partagee(etat), "renouvellement_refuse", detail, self._horodatage())
        finally:
            etat.fermer()

    def cloturer_partage(self, fins: Mapping[str, str], motif_renouvellement: str | None = None) -> Bilan:
        """Après la dernière identité (`recolte lancer --identites`, `reprendre`) : les pages encore tenues reviennent
        en file, la passe est notée (terminée ; `arretee` si toutes les identités sont tombées, bannies ou retirées,
        avec le motif du renouvellement qui n'a pas eu lieu ; `interrompue` sinon), puis les exports et `resume.json`
        sont écrits, comme à la fin d'une passe seule. Aucune requête."""
        from .gestionnaire import travailleur_vivant  # le gestionnaire importe ce module

        etat = Etat(self.dossier / "etat.sqlite3")
        try:
            passe = etat.derniere_passe()
            assert passe is not None
            numero = passe["numero"]
            etat.liberer_orphelines(numero, lambda nom: travailleur_vivant(self.dossier, nom))
            self._identite_partage = None
            self._cloture_partagee = True
            self._preparer(etat, numero, reprise=True)
            statut, arret = passe["statut"], passe["arret"]
            refus = _refus_explicite_de(etat, numero)
            if statut not in ("terminee", "limitee"):
                if etat.terminer_si_finie(numero, self._horodatage()):
                    statut, arret = "terminee", None
                elif refus is not None:  # l'hôte a refusé l'accès : la passe s'est arrêtée là, pour tous
                    statut, arret = "arretee", refus
                    etat.terminer_passe(numero, statut, arret, self._horodatage())
                else:
                    tombees = bool(fins) and all(f in ("bannie", "retiree") for f in fins.values())
                    statut = "arretee" if tombees else "interrompue"
                    if statut == "arretee":
                        sorte = "bannies" if all(f == "bannie" for f in fins.values()) else "bannies ou retirées"
                        arret = {
                            "signe": "identites",
                            "detail": f"toutes les identités sont {sorte} ({', '.join(fins)})"
                            + (f" ; aucune identité neuve : {motif_renouvellement}" if motif_renouvellement else ""),
                            "adresse": "",
                            "statut": None,
                            "quand": self._horodatage(),
                        }
                    etat.terminer_passe(numero, statut, arret, self._horodatage())
                    if arret:
                        self._evenement(etat, numero, "arret", arret)
            for nom, fin in fins.items():
                self._ecran(f"Identité {nom} : {fin}")
            return self._conclure(etat, numero, statut, arret)
        finally:
            etat.fermer()

    def _evenement(self, etat: Etat, passe: int, genre: str, detail: Mapping[str, Any]) -> None:
        """Un événement de la passe : dans l'état, et dans le journal du labo (niveau DEBUG, fichier seulement). Dans
        une récolte partagée, il porte le nom de l'identité de la visite."""
        if self._identite_partage is not None and "identite" not in detail:
            detail = {**detail, "identite": self._identite_partage}
        etat.evenement(passe, genre, detail, self._horodatage())
        _JOURNAL.debug(
            "récolte %s passe %s : %s %s", self.recette.nom, passe, genre, json.dumps(detail, ensure_ascii=False)
        )

    # ── Refus qui ne demandent aucune requête ───────────────────────────
    def _refus_lancer(self, etat: Etat) -> dict[str, Any] | None:
        derniere = etat.derniere_passe()
        if (
            derniere
            and derniere["statut"] in PASSES_NON_FINIES
            and not (self.options.tout_refaire or self.options.nouvelle_passe)
        ):
            raise RefusParcours(
                f"la passe {derniere['numero']} n'est pas finie ({derniere['statut']}) : "
                f"`{self._commande_reprendre()}`, ou `lancer … --tout-refaire` pour tout recommencer"
            )
        return derniere

    def _refus_reprendre(self, etat: Etat, maintenant: bool, recette_modifiee: bool) -> dict[str, Any]:
        passe = etat.derniere_passe()
        if passe is None:
            raise RefusParcours(f"aucune passe à reprendre pour « {self.recette.nom} »")
        if passe["statut"] not in PASSES_NON_FINIES:
            raise RefusParcours(f"la passe {passe['numero']} est {passe['statut']} : rien à reprendre")
        if (passe["options"] or {}).get("partagee"):  # la reprendre seule remettrait en file les pages des identités
            raise RefusParcours(
                f"la passe {passe['numero']} est partagée entre identités : elle se reprend avec ses identités "
                f"(`uv run wisp recolte reprendre {self.recette.nom}`), jamais seule"
            )
        if passe["empreinte"] != self.empreinte and not recette_modifiee:
            raise RefusParcours(
                f"la recette a changé depuis le début de la passe {passe['numero']} : "
                f"`{self._commande_reprendre('--recette-modifiee')}` pour continuer avec la nouvelle"
            )
        if passe["statut"] == "arretee" and not maintenant and passe["fin"]:
            ecoule = (datetime.fromisoformat(self._horodatage()) - datetime.fromisoformat(passe["fin"])).total_seconds()
            if ecoule < ATTENTE_APRES_ALERTE_S:
                raise RefusParcours(
                    f"la passe {passe['numero']} s'est arrêtée sur alerte il y a {int(ecoule // 60)} min : "
                    f"attendre {ATTENTE_APRES_ALERTE_S // 3600} h, ou `{self._commande_reprendre('--maintenant')}`"
                )
        return passe

    def _avec_etat(self, controle: Callable[[Etat], object]) -> None:
        verrou = Verrou(self.dossier / "verrou")
        verrou.prendre()
        etat = Etat(self.dossier / "etat.sqlite3")
        try:
            controle(etat)
        finally:
            etat.fermer()
            verrou.liberer()

    def verifier_avant_lancer(self) -> None:
        """Tous les refus de `lancer` qui ne demandent aucune requête (recette, autorisation, tranche, verrou, passe
        non finie) : à appeler AVANT de démarrer quoi que ce soit (site du labo). Seul robots.txt, qu'il faut lire,
        est contrôlé plus tard."""
        self._controles()
        self._avec_etat(self._refus_lancer)

    def verifier_avant_reprendre(self, *, maintenant: bool = False, recette_modifiee: bool = False) -> None:
        """Idem pour `reprendre` (rien à reprendre, recette changée, attente après alerte, verrou)."""
        self._controles(reprise=True)
        self._avec_etat(lambda etat: self._refus_reprendre(etat, maintenant, recette_modifiee))

    def _verifier_perimetre_exploration(self) -> None:
        """Une exploration reprise (ou gardée de la passe) ne sort jamais des hôtes d'expérience : un `--hote` ajouté à
        la reprise, ou une recette changée, ne l'étend pas à un site public."""
        if self.options.exploration is None:
            return
        from .ia.exploration import ExperienceRefusee, charger_sites_autorises, hote_d_experience

        try:
            sites = charger_sites_autorises()
        except ExperienceRefusee as erreur:
            raise RefusParcours(str(erreur)) from None
        interdits = sorted(h for h in self.recette.hotes if not hote_d_experience(h, sites))
        if interdits:
            raise RefusParcours(
                f"exploration reprise refusée : {', '.join(interdits)} n'est pas un hôte d'expérience "
                "(la passe a été lancée avec `--exploration`)"
            )

    # ── Contrôles de départ ─────────────────────────────────────────────
    def _controles(self, reprise: bool = False) -> None:
        recette = self.recette
        if not self.options.godmode and not recette.autorisation and not all(_est_local(h) for h in recette.hotes):
            raise RefusParcours("autorisation obligatoire : la recette vise un site qui n'est pas local")
        for nom in self.options.tranche:
            if nom not in recette.variables:
                raise RefusParcours(
                    f"variable inconnue : « {nom} » (déclarées : {', '.join(recette.variables) or 'aucune'})"
                )
        for type_page in self.options.sans:
            if type_page not in recette.pages:
                raise RefusParcours(
                    f"--sans : type de page inconnu « {type_page} » (connus : {', '.join(recette.pages)})"
                )
        try:
            rythme_de(recette)
        except ValueError as erreur:
            raise RefusParcours(str(erreur)) from erreur
        self.refuser_proxy_robots()
        if any(d.sitemap is not None for d in recette.depart):
            nom = str(self.moteur.description().get("nom", ""))
            if nom.startswith("navigateur"):  # `auto` lit le fichier par son cran HTTP (`MoteurAuto.lire_borne`)
                raise RefusParcours(
                    f"un départ par sitemap se lit avec le moteur http ou auto (le moteur « {nom} » ne rend pas le "
                    "fichier tel quel : Chrome affiche un fichier XML dans sa propre page) : `--moteur http`"
                )

    def refuser_proxy_robots(self, proxys_identites: Iterable[str | None] = ()) -> None:
        """Le proxy « robots » n'est jamais un proxy déjà donné à une identité (ni `WISP_PROXY`, que le navigateur
        utilise) : refus avant toute requête. `proxys_identites` : leurs adresses, masquées ou non."""
        try:
            controler_proxy(self._proxy_robots())  # l'option de la ligne de commande n'est pas passée par la recette
            refuser_proxy_d_identite(self._proxy_robots(), [*proxys_identites, os.environ.get("WISP_PROXY")])
        except (ProxyInvalide, ValueError) as erreur:
            raise RefusParcours(str(erreur)) from None

    def _refuser_proxy_robots_du_partage(
        self, identites: Iterable[str | None], politique: Mapping[str, Any] | None
    ) -> None:
        """Récolte partagée : les proxys des identités et ceux de la réserve des identités neuves."""
        from .identite import lire_reserve_proxy

        reserve: list[str | None] = []
        for fichier in (politique or {}).get("proxys") or ():
            try:
                reserve.append(lire_reserve_proxy(fichier)[1].masque())
            except ProxyInvalide:
                pass  # un fichier de réserve inutilisable est refusé ailleurs (gestionnaire), avec son vrai motif
        self.refuser_proxy_robots([*identites, *reserve])

    def _refuser_sitemap_partage(self) -> None:
        if any(d.sitemap is not None for d in self.recette.depart):
            raise RefusParcours(
                "un départ par sitemap ne se partage pas entre identités (ses fichiers sont lus par une seule passe, "
                "sans identité) : `recolte lancer` sans `--identites`"
            )

    def _options_gardees(self) -> dict[str, Any]:
        o = self.options
        return {
            "tranche": o.tranche,
            "pages_max": o.pages_max,
            "sans": list(o.sans),
            "respecter_robots": o.respecter_robots,
            "sans_cache": o.sans_cache,
            "proxy_robots": o.proxy_robots,
            "user_agent_robots": o.user_agent_robots,
            "tout_refaire": o.tout_refaire,
            "defis": self.reglage_defis.en_dict(),
            "hotes_en_plus": list(o.hotes_en_plus),
            "memoire": o.memoire,
            "source": o.source,
            "sensible": o.sensible,
            "cerveau": o.cerveau,
            "exploration": o.exploration,
            "sans_modele": o.sans_modele,
            "godmode": o.godmode,
            "strict": o.strict,
        }

    def _pages_max(self) -> int | None:
        """Le nombre de pages lues (échecs compris) où la passe s'arrête, en comptant depuis le début de la passe.
        Récolte partagée : la limite de la visite seule ; la borne de la recette vaut pour toute la récolte et se compte
        à part (`_borne_partagee_atteinte`), les autres identités lisant en même temps."""
        option = None if self.options.pages_max is None else self._decalage + self.options.pages_max
        recette = None if self._identite_partage is not None else self.recette.bornes.pages_max
        bornes = [b for b in (option, recette) if b is not None]
        return min(bornes) if bornes else None

    def _borne_partagee_atteinte(self) -> bool:
        """Récolte partagée : la borne `pages_max` de la recette est-elle atteinte par les identités ensemble ?"""
        borne = self.recette.bornes.pages_max
        if self._identite_partage is None or borne is None:
            return False
        return self._etat.compteurs(self._passe)["lues"] >= borne

    # ── robots.txt ──────────────────────────────────────────────────────
    def _proxy_robots(self) -> str | None:
        return self.options.proxy_robots or self.recette.robots.proxy

    def _lecteur_robots(self) -> LecteurRobots:
        """LE lecteur de robots.txt de la passe : jamais le moteur de la récolte (navigateur, identité, relais).
        Dans une récolte partagée, la lecture forcée de `--sans-cache` est faite une fois au lancement : les visites
        des identités prennent le cache qu'elle vient d'écrire."""
        if self._lecteur is None:
            self._lecteur = lecteur_de_recette(
                self.recette,
                proxy=self._proxy_robots(),
                user_agent=self.options.user_agent_robots,
                sans_cache=self.options.sans_cache and self._identite_partage is None,
                alerte=lambda message: self._ecran(f"ATTENTION : {message}"),
            )
        return self._lecteur

    def _robots_de(self, adresse: str) -> Robots:
        """robots.txt de l'origine de l'adresse, lu une fois par passe (par le lecteur à part, cache disque compris).
        Inaccessible = rien de permis."""
        origine = _origine(adresse)
        if origine not in self._robots:
            lecture = self._lecteur_robots().lire(origine)  # `DestinationRefusee` : une origine hors périmètre
            robots = lecture.robots(self.recette.robots.agent)
            self._robots_texte[origine] = lecture.texte_permis() if robots.etat == "lu" else ""
            self._robots[origine] = robots
            regler = getattr(self.moteur, "regler_crawl_delay", None)
            if regler is not None and robots.crawl_delay:  # l'horloge de l'hôte vaut pour toutes les étapes
                regler(urlsplit(origine).hostname or "", robots.crawl_delay)
            self._robots_resume[origine] = {**robots.resume(f"{origine}/robots.txt"), **lecture.resume()}
            self._noter_sortie_robots()
        return self._robots[origine]

    def _noter_robots_du_lancement(self, etat: Etat, passe: int) -> None:
        """Récolte partagée : le lancement a lu robots.txt (une seule fois pour toutes les identités) ; l'état de la
        passe garde cette lecture. Les visites des identités ne la remplacent pas par leur lecture du cache."""
        if self._robots_resume:
            etat.enregistrer_robots(passe, {**(etat.passe(passe)["robots"] or {}), **self._robots_resume})
            self._etat, self._passe = etat, passe
            self._noter_sortie_robots()

    def _noter_sortie_robots(self) -> None:
        """Une lecture réseau par accès direct sort par l'adresse IP de la récolte : écrit une fois dans le journal de
        la passe (dès qu'elle est ouverte)."""
        etat = getattr(self, "_etat", None)
        if self._meme_ip_notee or etat is None or getattr(self, "_passe", None) is None:
            return
        directes = [
            r
            for r in self._robots_resume.values()
            if r.get("lecture") == "réseau" and r.get("sortie") == SORTIE_DIRECTE
        ]
        if directes:
            self._meme_ip_notee = True
            self._evenement(etat, self._passe, "robots_sortie", {"sortie": SORTIE_DIRECTE, "note": NOTE_MEME_IP})
            self._ecran(f"robots.txt lu par le lecteur à part, sortie directe : {NOTE_MEME_IP}.")

    def _verifier_le_depart(self, reprise: bool = False) -> None:
        """Refuse avant toute page si robots.txt est inaccessible, ou (nouvelle passe) interdit le départ."""
        if self.options.ignorer_robots:
            return
        for depart in self.recette.depart:
            adresse = _adresse_du_depart(depart)
            robots = self._robots_de(adresse)
            if robots.etat == "inaccessible":
                raise RefusParcours(
                    f"robots.txt inaccessible (statut {robots.statut}) pour {_origine(adresse)} : "
                    "rien n'est permis pour cette passe (sans `--robots`, robots.txt est ignoré)"
                )
            if robots.etat == "non lu":  # une page à la place du fichier : rien n'est lu, donc rien n'est permis
                raise RefusParcours(
                    f"{phrase_non_lu(robots.statut)} pour {_origine(adresse)} : rien n'est permis pour cette passe "
                    "(sans `--robots`, robots.txt est ignoré)"
                )
            interdit = depart.sitemap != SITEMAP_ROBOTS and not robots.permis(_chemin_et_requete(adresse))
            if not reprise and interdit:
                raise RefusParcours(f"robots.txt interdit le départ : {adresse}")

    # ── Départs par sitemap ─────────────────────────────────────────────
    def _empiler_sitemaps(self, etat: Etat, passe: int) -> Alerte | None:
        """Lit le sitemap de chaque départ `sitemap` et met ses adresses en file, avec leur `lastmod`. Un départ lu est
        noté (événement `sitemap`) : une reprise ne relit que ceux qui ne l'étaient pas. Rend l'alerte qui arrête la
        passe (refus du site, ou aucune adresse lisible), sans rien avoir mis en file pour ce départ."""
        lus: dict[int, dict[str, Any]] = {}  # la dernière lecture de chaque départ (une reprise en ajoute une)
        for e in etat.evenements(passe):
            if e["genre"] == "sitemap":
                lus[e["detail"]["depart"]] = e["detail"]
        limite = self._limite_sitemap()
        for i, depart in enumerate(self.recette.depart):
            if depart.sitemap is None:
                continue
            dernier = lus.get(i)
            # Un départ déjà lu n'est relu que s'il avait été borné et que la limite d'aujourd'hui est plus large :
            # la reprise continue le sitemap là où il s'était arrêté (les adresses déjà en file ne sont pas remises).
            if dernier is not None and not (
                (dernier.get("restantes") or 0) > 0 and (limite is None or limite > (dernier.get("bornee_a") or 0))
            ):
                continue
            alerte = self._lire_depart_sitemap(etat, passe, i, depart)
            if alerte is not None:
                return alerte
        return None

    def _limite_sitemap(self) -> int | None:
        """Combien d'adresses d'un sitemap sont mises en file : quelques fois les pages que ce lancement doit lire
        (`--essai`, `--pages-max N`), jamais le sitemap entier pour en lire cinq. Sans `--pages-max` : aucune borne."""
        if self.options.pages_max is None:
            return None
        return max(SITEMAP_PLANCHER, SITEMAP_FACTEUR_PAGES * (self._decalage + self.options.pages_max))

    def _lire_depart_sitemap(self, etat: Etat, passe: int, rang: int, depart: Depart) -> Alerte | None:
        origine = _origine(_adresse_du_depart(depart))
        if depart.sitemap == SITEMAP_ROBOTS:
            sitemaps = list(sitemaps_annonces(self._texte_robots(origine), f"{origine}/robots.txt"))
            cible = f"{origine}/robots.txt"
        else:
            sitemaps = [str(depart.sitemap)]
            cible = sitemaps[0]
        self._alerte_sitemap = None
        requetes_avant = self._requetes_sitemap
        entrees, fichiers, hors_hotes, invalides = [], [], 0, 0
        par_hote_sitemap: Counter[str] = Counter()
        for adresse in sitemaps:
            restant = depart.fichiers_max - len(fichiers)
            budget = ADRESSES_TOTAL_MAX - len(entrees)  # le budget d'adresses est celui de toute la boucle
            if restant <= 0 or budget <= 0:
                break
            lu = lire_sitemap(
                adresse,
                self._lire_fichier_sitemap,
                self._hotes,
                fichiers_max=restant,
                adresses_total_max=budget,
                arret=lambda: self._alerte_sitemap is not None,
            )
            entrees += lu.entrees
            fichiers += lu.fichiers
            hors_hotes += lu.hors_hotes
            par_hote_sitemap.update(lu.hors_hotes_par_hote)
            invalides += lu.invalides
        etat.noter_hors_site_hotes(passe, par_hote_sitemap)
        motifs = [f"{f.adresse} : {f.motif}" for f in fichiers if f.motif]
        for motif in motifs:
            self._ecran(f"Sitemap : {motif}")
        if self._alerte_sitemap is not None:
            return self._alerte_sitemap
        if not entrees and (motifs or not sitemaps):
            raison = "; ".join(motifs) or "robots.txt n'annonce aucun sitemap"
            return Alerte("sitemap", f"aucune adresse lue depuis le sitemap ({raison})", cible)
        filtre = re.compile(depart.filtre) if depart.filtre else None  # regex-recette
        gardees, ecartees = filtrer(entrees, filtre)
        exclues_sans = 0
        if depart.type in self._sans:
            exclues_sans, gardees = len(gardees), []
        limite = self._limite_sitemap()
        restantes = 0
        if limite is not None and len(gardees) > limite:  # le fichier est lu en entier, la file seulement en partie
            restantes, gardees = len(gardees) - limite, gardees[:limite]
        empilement = etat.empiler(
            passe,
            [(e.adresse, depart.type) for e in gardees],
            self._ignores,
            self._plafonds,
            lastmods={e.adresse: e.lastmod for e in gardees if e.lastmod},
            depuis_lastmod=depart.depuis_lastmod,
        )
        detail = {
            "depart": rang,
            "sitemap": cible,
            "fichiers": [asdict(f) for f in fichiers],
            "requetes": self._requetes_sitemap - requetes_avant,
            "adresses_lues": len(entrees),
            "avec_lastmod": sum(1 for e in entrees if e.lastmod),
            "ecartees_par_filtre": ecartees,
            "ecartees_par_sans": exclues_sans,
            "hors_hotes": hors_hotes,
            "invalides": invalides,
            "mises_en_file": empilement.neufs,
            "deja_vues": empilement.deja_vus,
            "exclues_par_plafond": empilement.exclus,
            "depuis_lastmod": depart.depuis_lastmod,
            "bornee_a": limite,  # la file n'a reçu que ces adresses (`--pages-max`) ; None : aucune borne
            "restantes": restantes,  # les adresses du sitemap pas encore mises en file : `reprendre` les lit
        }
        self._evenement(etat, passe, "sitemap", detail)
        self._ecran(
            f"Sitemap {cible} : {len(fichiers)} fichier(s), {len(entrees)} adresse(s) dont {detail['avec_lastmod']} "
            f"avec lastmod, {ecartees} écartée(s) par le filtre, {hors_hotes} d'un autre hôte, "
            f"{empilement.neufs} mise(s) en file"
        )
        return None

    def _texte_robots(self, origine: str) -> str:
        """Le texte du robots.txt de l'origine (lignes `Sitemap:`), lu même quand robots.txt est ignoré."""
        if not self.options.ignorer_robots:
            self._robots_de(origine)
            return self._robots_texte.get(origine, "")
        lecture = self._lecteur_robots().lire(origine)  # le lecteur à part, jamais le moteur : aucune règle appliquée
        resume = self._robots_resume.setdefault(origine, {"respecte": False, "ignore_par": SANS_ROBOTS})
        resume.update(lecture.resume())
        self._noter_sortie_robots()
        return lecture.texte_permis()

    def _lire_fichier_sitemap(self, adresse: str) -> Lecture:
        """Un fichier de sitemap, par le chemin d'une page : hôte de la recette, `robots.txt`, rythme et débit,
        redirections contrôlées une à une. Ce n'est pas une page de récolte (ni comptée dans `pages_max`, ni notée dans
        l'état). Un statut d'alerte ou un défi arrête la passe (`_alerte_sitemap`) ; toute autre panne est un motif."""
        if not correspond(_hote(adresse), self._hotes):
            return Lecture(None, motif="hôte hors de la recette")
        crawl_delay = None
        if not self.options.ignorer_robots:
            robots = self._robots_de(adresse)
            if not robots.permis(_chemin_et_requete(adresse)):
                return Lecture(None, motif="interdit par robots.txt")
            crawl_delay = robots.crawl_delay
        self._cadence.attendre(crawl_delay, hote=_hote(adresse))
        self._requetes_sitemap += 1
        try:
            reponse = self._lire(adresse, OCTETS_MAX + 1)
        except DestinationRefusee as erreur:
            return Lecture(None, motif=f"hors périmètre : {erreur}")
        except _SautRefuse as refus:
            if refus.alerte is None:
                return Lecture(None, motif="redirection interdite par robots.txt")
            self._alerte_sitemap = refus.alerte
            return Lecture(None, motif=refus.alerte.detail)
        except (IdentiteRefusee, RefusParcours):
            raise
        except Exception as erreur:  # noqa: BLE001 — panne réseau qui dure : ce fichier n'est pas lu, la passe continue
            return Lecture(None, motif=f"lecture impossible ({type(erreur).__name__})")
        self._noter_montees()
        corps = reponse.corps if reponse.corps is not None else reponse.html.encode("utf-8")
        if reponse.statut in STATUTS_ALERTE:
            self._alerte_sitemap = Alerte("statut", f"statut {reponse.statut}", adresse, reponse.statut)
        elif not corps.startswith(b"\x1f\x8b"):
            defi = detecter_defi(corps[:200_000].decode("utf-8", "replace"), reponse.entetes)
            if defi is not None:
                self._alerte_sitemap = Alerte("defi", f"page de défi ({defi})", adresse, reponse.statut)
        return Lecture(reponse.statut, corps, tronque=reponse.tronque)

    # ── Boucle ──────────────────────────────────────────────────────────
    def _executer(self, etat: Etat, passe: int, reprise: bool) -> Bilan:
        self._ouvrir_memoire()
        try:
            self._preparer(etat, passe, reprise)
            self._annoncer(etat, passe, reprise)
            try:
                alerte = self._empiler_sitemaps(etat, passe)
            except KeyboardInterrupt:  # rien n'est perdu : les départs déjà lus sont notés, les autres se relisent
                self._ecran("INTERROMPU : état gardé, la passe peut être reprise.")
                statut, arret = "interrompue", None
            else:
                if alerte is not None:
                    statut, arret = "arretee", self._arret(alerte)
                else:
                    statut, arret = self._boucle_gardee()
        finally:
            self._fermer_memoire()
        etat.terminer_passe(passe, statut, arret, self._horodatage())
        if arret:
            self._evenement(etat, passe, "arret", arret)
        return self._conclure(etat, passe, statut, arret)

    # ── Mémoire des sites (`wisp.memoire`) ──────────────────────────────
    def _identite_du_moteur(self) -> str | None:
        """Le nom de l'identité persistante de ce lancement (récolte partagée, ou `--identite`), ou None."""
        if self._identite_partage is not None:
            return self._identite_partage
        try:
            d = self.moteur.description()
        except Exception:  # noqa: BLE001
            return None
        return (
            (d.get("options") or {}).get("identite")
            or (d.get("configuration") or {}).get("identite")
            or d.get("identite_demandee")
        )

    def _cran_du_moteur(self) -> str:
        """Le cran d'un moteur qui n'est pas `auto` : `rapide` (http), `navigateur`, `navigateur-identite`."""
        try:
            nom = str(self.moteur.description().get("nom", ""))
        except Exception:  # noqa: BLE001
            return "rapide"
        if nom.startswith("navigateur"):
            return "navigateur-identite" if self._identite_du_moteur() is not None else "navigateur"
        return "rapide"

    def _ecrivain_memoire(self, passe: str) -> Any:
        """L'écrivain de la mémoire de ce lancement : la mémoire partagée, ou la mémoire privée d'une mission sensible
        (`outputs/memoire/sensible/<identifiant>.sqlite3` ; la partagée n'est alors jamais écrite)."""
        from . import memoire as memoire_des_sites
        from .memoire.ecrivain import Ecrivain

        chemins = memoire_des_sites.chemins(self.options.sensible)
        ecrivain = Ecrivain(chemins.privee or chemins.partagee)
        ecrivain.debut_passe(passe, self.recette.nom, sensible=chemins.privee is not None)
        return ecrivain

    def _memoires_lues(self) -> tuple[Any, Any]:
        """Les mémoires à LIRE (faits) : la partagée, TOUJOURS en lecture seule, et la privée d'une mission sensible
        (lecture seule aussi). Une mémoire absente ou illisible : None."""
        from . import memoire as memoire_des_sites
        from .memoire import base as base_memoire

        chemins = memoire_des_sites.chemins(self.options.sensible)
        lues: list[Any] = []
        for chemin in (chemins.partagee, chemins.privee):
            con = None
            if chemin is not None and chemin.exists():
                try:
                    con = base_memoire.ouvrir(chemin, lecture_seule=True)
                except Exception:  # noqa: BLE001
                    con = None
            lues.append(con)
        return lues[0], lues[1]

    def _marquer_identite_sensible(self) -> None:
        """Mission sensible : l'identité utilisée est marquée dans son dossier (`identite.json`, clé `sensible`)."""
        nom = self._identite_du_moteur()
        if self.options.sensible is None or nom is None:
            return
        try:
            from .identite import marquer_sensible

            marquer_sensible(nom, self.options.sensible)
        except Exception:  # noqa: BLE001 — une marque impossible ne casse pas la récolte (elle est retentée à la fin)
            pass

    def _identite_taire(self) -> bool:
        """Hors mission sensible, une identité déjà marquée sensible ne verse rien à la mémoire partagée."""
        nom = self._identite_du_moteur()
        if self.options.sensible is not None or nom is None:
            return False
        try:
            from .identite import lire_etat

            return bool((lire_etat(nom) or {}).get("sensible"))
        except Exception:  # noqa: BLE001
            return True  # dans le doute, rien de cette identité n'est versé

    def _ouvrir_memoire(self) -> None:
        """Le producteur d'épisodes de ce lancement (une passe de la mémoire par lancement). Rien si la mémoire est
        coupée ; une panne à l'ouverture laisse la récolte sans mémoire, jamais arrêtée."""
        self._memoire = None
        if not self.options.memoire:
            return
        self._marquer_identite_sensible()
        try:
            from .memoire.producteur import commit_de_wisp

            recette = self.recette

            def type_de(adresse: str) -> str:
                try:
                    return type_de_page(recette, adresse)
                except RefusParcours:
                    return "autre"

            passe = str(uuid.uuid4())
            self._memoire = Producteur(
                self._ecrivain_memoire(passe), recette.nom, passe, self.options.source, commit_de_wisp(),
                self.empreinte, identite=self._identite_du_moteur(), type_de=type_de,
                taire_identite=self._identite_taire(),
            )  # fmt: skip
            self._cran_memoire = self._cran_du_moteur()
        except Exception:  # noqa: BLE001 — la mémoire ne casse jamais une récolte
            self._memoire = None
            self._ecran("Mémoire des sites indisponible : la récolte continue sans elle.")
        if self.regles_actives:
            self._lues = self._memoires_lues()
            self._faits_cache = {}
        self._exploration = self._creer_exploration()
        self._decideur = self._charger_decideur()

    def _charger_decideur(self) -> Any:
        """Le modèle actif du registre (`wisp modele activer`), ou None : `--sans-modele`, aucun modèle actif, ou un
        modèle illisible (alerte écrite, règles fixes). Jamais d'exception."""
        if self.options.sans_modele:
            return None
        try:
            from .ia.chargeur import charger_decideur

            return charger_decideur(alerte=self._ecran)
        except Exception:  # noqa: BLE001
            return None

    def _creer_exploration(self) -> Any:
        """La collecte à exploration de ce lancement (`--exploration ε`), ou None. Les hôtes d'expérience sont
        revérifiés à chaque décision : hors faux site, laboratoire local et sites listés, rien n'est jamais tiré."""
        epsilon = self.options.exploration
        if epsilon is None or self._memoire is None:
            return None
        try:
            from .ia.exploration import Exploration, charger_sites_autorises

            return Exploration(epsilon, zlib.crc32(self._memoire.passe.encode()), charger_sites_autorises())
        except Exception:  # noqa: BLE001 — sans exploration, la récolte garde ses règles
            return None

    # ── Règles de mémoire (`--cerveau`) ─────────────────────────────────
    @property
    def regles_actives(self) -> bool:
        """Les règles de mémoire : `--cerveau` / `--sans-cerveau`, sinon `cerveau` de la recette, sinon éteintes ;
        jamais sans mémoire (`--sans-memoire` coupe aussi la lecture)."""
        voulu = self.options.cerveau if self.options.cerveau is not None else self.recette.cerveau
        return bool(voulu) and self.options.memoire

    def _faits_de(self, adresse: str) -> Any:
        """Les faits de la clé (hôte, type de page, recette) de l'adresse, lus une fois par lancement."""
        from .memoire.faits import faits

        try:
            type_page = type_de_page(self.recette, adresse)
        except RefusParcours:
            return None
        cle = (_hote(adresse), type_page)
        if cle not in self._faits_cache:
            partagee, privee = self._lues
            self._faits_cache[cle] = faits(partagee, privee, cle[0], type_page, self.empreinte, self._murale())
        return self._faits_cache[cle]

    def _cran_conseille(self, adresse: str) -> str | None:
        from .memoire.regles import cran_de_depart

        crans = getattr(self.moteur, "crans", None) or []
        return cran_de_depart(self._faits_de(adresse), crans)

    def _ralentir_selon_les_faits(self, adresse: str) -> None:
        """Règles actives : le multiplicateur (≥ 1) du délai de la prochaine page ; sinon il reste 1. Avec un décideur
        appris ou une exploration (partie 2), le point `rythme` choisit, derrière `gardes.multiplicateur_permis`."""
        if not self.regles_actives and self._decideur is None and self._exploration is None:
            return
        from .memoire.regles import multiplicateur_rythme

        regle = 1.0
        if self.regles_actives:
            try:
                regle = multiplicateur_rythme(self._faits_de(adresse))
            except Exception:  # noqa: BLE001 — un fait illisible : le rythme de la recette, tel quel
                regle = 1.0
        self._cadence.multiplicateur = self._decider_le_rythme(adresse, regle)
        self._multiplicateur_max = max(self._multiplicateur_max, self._cadence.multiplicateur)

    def _decider_le_rythme(self, adresse: str, regle: float) -> float:
        """Le multiplicateur de délai : celui des règles, ou celui du point `rythme` (jamais sous 1, jamais sur plus que
        `gardes.MULTIPLICATEUR_MAX`). La décision est journalisée."""
        if self._decideur is None and self._exploration is None:
            return regle
        from .ia.contexte import champs_faits
        from .ia.decision import ACTIONS_RYTHME, decision_deterministe

        hote = _hote(adresse)
        exploration = self._exploration
        permise = exploration is not None and exploration.permise(hote)  # avant tout tirage
        contexte = self._memoire.contexte(adresse) if self._memoire is not None else {}
        faits = None
        if self.regles_actives:
            try:
                faits = self._faits_de(adresse)
            except Exception:  # noqa: BLE001
                faits = None
        contexte = {**contexte, **champs_faits(faits)}  # le même vocabulaire qu'à l'entraînement et au point `cran`
        d = None
        if self._decideur is not None:
            try:
                d = self._decideur.decider("rythme", contexte, ACTIONS_RYTHME, faits, exploration_permise=permise)
            except Exception:  # noqa: BLE001 — un modèle qui plante : les règles
                d = None
        if permise:
            if d is None:
                base = next((a for a in ACTIONS_RYTHME if a >= regle), ACTIONS_RYTHME[-1])
                d = decision_deterministe(
                    "rythme", base, ACTIONS_RYTHME, contexte, politique="regles-fixes", version_politique="1"
                )
            try:
                d = exploration.choisir("rythme", hote, d, ACTIONS_RYTHME)
            except Exception:  # noqa: BLE001
                pass
        if d is None or d.point != "rythme":
            return regle
        if self._memoire is not None:
            self._memoire.decision(d, hote)
        return multiplicateur_permis(d.action)

    def _brancher_memoire(self) -> None:
        """Moteur `auto` : il note lui-même une tentative par cran essayé et, règles actives, part du cran conseillé."""
        brancher = getattr(self.moteur, "brancher_memoire", None)
        if brancher is not None:
            brancher(self._memoire, self._cran_conseille if self.regles_actives else None)
        decideur = getattr(self.moteur, "brancher_decideur", None)
        if decideur is not None and (self._decideur is not None or self._exploration is not None):
            decideur(self._decideur, self._faits_de if self.regles_actives else None, self._exploration)

    def _fermer_memoire(self) -> None:
        """Fin de la passe de la mémoire ; les épisodes perdus sont dits (jamais une erreur de la récolte)."""
        producteur, self._memoire = self._memoire, None
        for con in self._lues:
            if con is not None:
                try:
                    con.close()
                except Exception:  # noqa: BLE001
                    pass
        self._lues = (None, None)
        brancher = getattr(self.moteur, "brancher_memoire", None)
        if brancher is not None:
            try:
                brancher(None)
            except Exception:  # noqa: BLE001
                pass
        if producteur is None or producteur.ecrivain is None:
            return
        self._marquer_identite_sensible()  # moteur `auto` : l'identité n'existe qu'une fois son cran ouvert
        try:
            producteur.ecrivain.fin_passe(producteur.passe)
            bilan = producteur.ecrivain.fermer()
            if bilan.perdus or bilan.alertes:
                self._ecran(f"Mémoire des sites : {bilan.perdus} épisode(s) perdu(s) ({'; '.join(bilan.alertes)}).")
        except Exception:  # noqa: BLE001
            pass

    def _boucle_gardee(self) -> tuple[str, dict[str, Any] | None]:
        """La boucle ; un Ctrl-C rend la page en route à la file (« interrompue »)."""
        try:
            return self._boucle()
        except KeyboardInterrupt:
            if self._courante is not None:
                self._etat.rendre(self._courante)
                self._noter_rendue(self._courante, None)
            self._ecran("INTERROMPU : état gardé, la passe peut être reprise.")
            return "interrompue", None

    def _preparer(self, etat: Etat, passe: int, reprise: bool) -> None:
        """L'état de la boucle pour une passe, ou pour une visite d'une passe partagée. Aucune requête."""
        recette = self.recette
        partage = self._identite_partage
        self._debut = self._horloge()
        self._etat = etat
        self._passe = passe
        self._sentinelle = Sentinelle(recette.hotes, abandons_mous=not self.options.godmode)
        # Récolte partagée : la sentinelle d'une identité ne rejoue que ses propres pages (pas les échecs des autres).
        self._sentinelle.rejouer(etat.dernieres_lues(passe, FENETRE, identite=partage))
        self._cadence = Cadence(rythme_de(recette), self._alea, self._horloge, self._dormir, self._murale)
        self._signatures = Signatures(self.dossier / "signatures.json")
        self._plafonds = recette.bornes.par_type
        self._ignores = recette.parametres_ignores
        self._sans = set(self.options.sans)
        self._hotes = tuple(recette.hotes)
        # Récolte incrémentale : les pages lues par les passes d'avant (depuis le dernier --tout-refaire) ne sont
        # redemandées que si la recette le dit (`revisiter`). Aucune passe d'avant, ou --tout-refaire : tout est lu.
        self._base = etat.passe_de_base()
        self._incrementale = not self.options.tout_refaire and passe > self._base
        depart = etat.compteurs(passe)
        # La limite de pages compte depuis le début de CE lancement (reprise, visite d'une passe partagée).
        self._decalage = depart["lues"] if reprise or partage is not None else 0
        self._lues_debut, self._echecs_debut = (
            depart["lues"],
            depart["echecs"],
        )  # ce que CE lancement a lu (`lancement`)
        if partage is not None:
            a_moi = etat.pages_par_identite(passe).get(partage, {"lues": 0, "echecs": 0})
            self._lues_identite_debut = (a_moi["lues"], a_moi["echecs"])
        # La porte d'entrée : première page de la passe, ou de chaque lancement (`entree_a_chaque_lancement`), ou de
        # chaque visite d'une passe partagée (un navigateur relancé).
        self._premiere_page = (
            partage is not None
            or (not reprise and depart["lues"] == 0)
            or (reprise and self.options.entree_a_chaque_lancement)
        )
        self._porte: dict[str, Any] | None = None
        self._alerte_en_premiere = False  # la réponse examinée est celle de la première page de la passe
        # Repasser la porte en cours de passe (option `porte_entree.repassages_max`) : passages tracés, heure du
        # dernier passage franchi, rafale en cours (heure de son premier passage, nombre de défis).
        porte = recette.porte_entree
        self._repasser = porte is not None and porte.repassages_max > 0
        self._repassages: list[dict[str, Any]] = []
        self._dernier_passage = ""
        self._rafale: tuple[str, int] | None = None
        brancher = getattr(self.moteur, "brancher_debit", None)
        if brancher is not None:  # moteur `auto` : ses montées passent par le même état de débit par hôte
            brancher(self._cadence.debit, self._dormir)
        self._brancher_memoire()
        lecture = self.options.lecture
        if lecture is not None and self.recette.flanerie == "reduite":
            lecture = LECTURE_REDUITE  # demandé par la recette (défaut 11) ; sans lecture humaine, rien à réduire
        self._plan = PlanDeLecture(lecture, self._alea) if lecture is not None else None
        self._largeur = self._largeur_voulue()
        self._liste, self._feuilles, self._relectures, self._pause_totale = None, [], [], 0.0
        # Une visite qui reprend la passe entre par la dernière liste lue, puis y revient.
        self._entree_par_la_liste = self._plan is not None and reprise
        if self._entree_par_la_liste:
            self._liste = self._derniere_liste(etat, passe)
        if self._repasser and partage is None:
            self._relire_les_passages(etat, passe)
        elif self._repasser:
            # Récolte partagée : chaque identité a son propre laissez-passer ; les repassages se comptent par visite,
            # depuis son début (les événements de la passe sont ceux de toutes les identités).
            self._dernier_passage = self._horodatage()

    def _annoncer(self, etat: Etat, passe: int, reprise: bool) -> None:
        recette = self.recette
        moteur = self.moteur.description()["nom"]
        autorisation = recette.autorisation or (
            "aucune (godmode : limites techniques levées, pas le droit)"
            if self.options.godmode
            else "aucune (hôtes locaux)"
        )
        self._ecran(f"Recette {recette.nom} · moteur {moteur} · autorisation : {autorisation}")
        self._ecran(f"Seuils : {seuils()} ({origine_seuils()})")
        if self.options.godmode:
            self._ecran(AVERTISSEMENT)
        if self.options.ignorer_robots:
            agent = recette.robots.agent
            for depart in recette.depart:
                self._robots_resume[_origine(_adresse_du_depart(depart))] = {
                    "respecte": False,
                    "agent": agent,
                    "ignore_par": SANS_ROBOTS,
                }
            self._ecran("robots.txt ignoré (sans `--robots`) : ni pages interdites ni Crawl-delay.")
        else:
            for depart in recette.depart:
                self._robots_de(_adresse_du_depart(depart))
            for resume in self._robots_resume.values():
                regles = {
                    "absent": "aucune règle (tout est permis)",
                    "lu": f"lu, groupe {resume['groupe'] or 'aucun'} (le reste est permis)",
                    "inaccessible": "inaccessible (rien n'est permis)",
                    "non lu": "non lu, page de vérification (rien n'est permis)",
                }[resume["etat"]]
                lu = (
                    f"lu le {resume['lu_le']}"
                    if resume["lecture"] == "réseau"
                    else f"cache de {resume['age_s'] // 60} min"
                )
                self._ecran(
                    f"robots.txt : {resume['adresse']} → {resume['statut']}, {regles} ({lu}, {resume['sortie']})"
                )
        self._noter_sortie_robots()
        if self._identite_partage is None:
            etat.enregistrer_robots(passe, self._robots_resume)
        else:  # récolte partagée : la lecture du lancement (réseau) reste ; la visite n'ajoute que ce qui manque
            etat.enregistrer_robots(passe, {**self._robots_resume, **(etat.passe(passe)["robots"] or {})})
        self._ecran(f"{'Reprise de la passe' if reprise else 'Passe'} {passe} · état : {etat.chemin}")

    def _boucle(self) -> tuple[str, dict[str, Any] | None]:
        try:
            return self._boucle_pages()
        finally:
            self._rendre_le_lot()  # quelle que soit la sortie (arrêt, limite, Ctrl-C) : rien ne reste « en cours »

    def _boucle_pages(self) -> tuple[str, dict[str, Any] | None]:
        etat = self._etat
        limite = self._pages_max()
        lues = self._lues_debut
        while True:
            alerte = self._controler_ressources()  # un refus reçu pendant la page, avant toute nouvelle navigation
            if alerte is not None:
                self._noter_alerte_identite(alerte)
                return "arretee", self._arret(alerte)
            if (limite is not None and lues >= limite) or self._borne_partagee_atteinte():
                return self._limite_atteinte(), None
            page = self._prendre(None if limite is None else limite - lues)
            if page is None:
                return self._file_vide(), None
            self._restant = None if limite is None else limite - lues
            self._courante = page
            if self._entree_due(page, limite, lues):
                alerte, ajout = self._entrer_par_la_liste()
                lues += ajout
                if alerte is not None:
                    etat.rendre(page)  # rien n'a été demandé pour elle : elle reste à faire
                    self._noter_rendue(page, alerte)
                    self._courante = None
                    self._noter_alerte_identite(alerte)
                    return "arretee", self._arret(alerte)
            debut = self._horloge()
            alerte, lue = self._traiter(page)
            self._courante = None
            lues += lue
            if alerte is not None:
                if not lue:  # `_traiter` a rendu la page à la file : rien n'en a été lu
                    self._noter_rendue(page, alerte)
                self._noter_alerte_identite(alerte)
                return "arretee", self._arret(alerte)
            if lue and self._plan is not None:
                alerte, ajout = self._apres_la_page(page, debut, lues, limite)
                lues += ajout
                if alerte is not None:
                    self._noter_alerte_identite(alerte)
                    return "arretee", self._arret(alerte)
            if lue and lues % PAS_AFFICHAGE == 0:
                self._progression(lues)

    # ── Récolte partagée entre identités (étape 4.2) ────────────────────
    def _prendre(self, restant: int | None = None) -> Page | None:
        """La page suivante : celle prise avant d'ouvrir le navigateur (récolte partagée), sinon la file. Dans une
        récolte partagée, la page est prise au nom de l'identité : aucune autre ne peut la prendre. `restant` : pages
        encore permises par la limite (None : sans limite), pour ne pas en prendre plus que la visite n'en lira."""
        if self._reservee is not None:
            page, self._reservee = self._reservee, None
            return page
        if self._largeur > 1:
            self._remplir_lot(
                restant
            )  # fenêtre glissante : complétée à chaque page prise, pas seulement quand elle est vide
        if self._lot:
            return self._prochaine_du_lot()
        if self._largeur > 1:
            return None  # la file est vide
        return self._etat.prochaine(self._passe, identite=self._identite_partage)

    def _prochaine_du_lot(self) -> Page:
        """La page du lot dont la lecture est finie (la plus ancienne d'abord) ; si aucune ne l'est, on attend
        la première qui finit. Une lecture lente (une page qui traîne, une connexion à refaire) ne retient donc jamais
        les autres pages du lot. Une page dont aucune lecture n'est partie est prise telle quelle (lue plus tard, comme
        sans concurrence)."""
        while True:
            for i, page in enumerate(self._lot):
                futur = self._prelues.get(page.adresse)
                if futur is None or futur.done():
                    del self._lot[i]
                    return page
            wait([self._prelues[p.adresse] for p in self._lot], return_when=FIRST_COMPLETED)

    # ── Concurrence (`concurrence` de la recette) ───────────────────────
    def _largeur_voulue(self) -> int:
        """Combien de pages lire à la fois : la clé de la recette (1 par défaut). Seul le moteur http sait lire de
        plusieurs fils ; la lecture humaine (une page à la fois, à la durée d'un visiteur) et la porte d'entrée (une
        première page lue seule) n'y vont pas."""
        voulue = self.recette.concurrence
        if voulue > 1 and not getattr(self.moteur, "lecture_parallele", False):
            raise RefusParcours("concurrence : plusieurs pages à la fois demande le moteur http")
        if self._plan is not None or self.recette.porte_entree is not None or self._identite_partage is not None:
            return 1
        if voulue > 1:
            voulue = min(voulue, self._plafond_retenu() or voulue)  # jamais plus que le `N` de la recette
        self._largeur_depart = voulue
        return voulue

    # ── Plafond de l'hôte (appris au 429, gelé, retenu par la mémoire) ───
    def _partition_memoire(self, hote: str) -> str:
        from .memoire.producteur import source_par_defaut
        from .memoire.schema import PARTITION, SOURCES

        source = self.options.source if self.options.source in SOURCES else source_par_defaut(hote)
        return PARTITION[source]

    def _plafond_retenu(self) -> int | None:
        """Le plus bas plafond que la mémoire retient pour les hôtes de départ de la recette (None : aucun). Une mémoire
        illisible, ou coupée (`--sans-memoire`), ne retient rien."""
        if not self.options.memoire:
            return None
        from . import memoire as memoire_des_sites
        from .memoire import base as base_memoire
        from .memoire import plafonds

        chemins = memoire_des_sites.chemins(self.options.sensible)
        trouves: list[int] = []
        for chemin in (chemins.partagee, chemins.privee):
            if chemin is None or not chemin.exists():
                continue
            try:
                con = base_memoire.ouvrir(chemin, lecture_seule=True)
            except Exception:  # noqa: BLE001 — une mémoire illisible ne retient rien
                continue
            try:
                for hote in {_hote(d.url) for d in self.recette.depart}:
                    plafond = plafonds.lire(con, hote, self._partition_memoire(hote), self.empreinte, self._murale())
                    if plafond is not None:
                        trouves.append(plafond)
            finally:
                con.close()
        return min(trouves) if trouves else None

    def _reduire_le_plafond(self, hote: str) -> None:
        """Un 429 ou 503 : le plafond est divisé par deux (au moins 1), puis **gelé** : aucune remontée, jamais de
        sonde. Les refus d'une même rafale (lectures lancées avant la division) comptent pour un seul. Le niveau est
        retenu."""
        if self._epoque_de_la_lecture != self._epoque or self._largeur <= 1:
            return
        self._epoque += 1
        self._largeur = max(1, self._largeur // 2)
        if self._largeur_depart > 1 and self.options.memoire:
            self._retenir_le_plafond(hote, self._largeur)

    def _retenir_le_plafond(self, hote: str, plafond: int) -> None:
        from . import memoire as memoire_des_sites
        from .memoire import plafonds

        try:
            chemins = memoire_des_sites.chemins(self.options.sensible)
            plafonds.retenir(
                chemins.privee or chemins.partagee, hote, self._partition_memoire(hote), self.empreinte, plafond,
                self._murale(),
            )  # fmt: skip
        except Exception:  # noqa: BLE001 — la mémoire ne casse jamais une récolte
            pass

    def _remplir_lot(self, restant: int | None) -> None:
        """Complète le lot jusqu'à `_largeur` pages en lecture et lance la lecture de chacune des nouvelles. Une place
        libérée est reprise tout de suite : une lecture lente ne retient pas les autres (un lot qui attendrait sa plus
        lente avant le suivant rendrait le quart du débit du réseau). Le départ de chaque requête passe par la cadence
        de la recette (délai, plafond par heure, attente d'un 429) : la concurrence recouvre les durées de réponse, elle
        n'accélère jamais le rythme que la recette fixe. `restant` : pages encore permises par la limite, celles du
        lot déjà comptées."""
        en_cours = len(self._lot)
        place = self._largeur - en_cours
        if restant is not None:
            place = min(place, restant - en_cours)
        if not self._lot:
            place = max(place, 1)
        for _ in range(place):
            page = self._etat.prochaine(self._passe)
            if page is None:
                break
            self._lot.append(page)
            self._lancer_la_lecture(page)

    def _lancer_la_lecture(self, page: Page) -> None:
        """Lance dans un fil la lecture d'une page qui sera lue telle quelle (GET simple, hôte et robots permis) ; toute
        autre page est lue plus tard, comme sans concurrence."""
        self._lancer_la_lecture_de(page.adresse, page.type)

    def _lancer_la_lecture_de(self, adresse: str, type_page: str) -> bool:
        """Le même départ pour une adresse et son type. Rend vrai si la lecture est partie."""
        if adresse in self._prelues:
            return True  # déjà demandée d'avance : jamais une seconde fois
        if (
            self._incrementale
            or self.recette.pages[type_page].post is not None
            or not correspond(_hote(adresse), self._hotes)
        ):
            return False
        crawl_delay = None
        if not self.options.ignorer_robots:
            robots = self._robots_de(adresse)
            if not robots.permis(_chemin_et_requete(adresse)):
                return False
            crawl_delay = robots.crawl_delay
        entetes = self._entetes_de(
            type_page
        )  # relevés une fois, ici dans le fil principal ; jamais dans un fil de lecture
        self._ralentir_selon_les_faits(adresse)
        self._cadence.attendre(crawl_delay, hote=_hote(adresse))
        if self._refus_recu.is_set():
            return False  # un refus est arrivé pendant l'attente : la page sera lue plus tard, après examen du refus
        if self._fils is None:
            self._fils = ThreadPoolExecutor(max_workers=self._largeur, thread_name_prefix="wisp-lecture")
        self._epoques[adresse] = self._epoque
        self._prelues[adresse] = self._fils.submit(self._lire_en_avance, adresse, entetes)
        return True

    def _deviner_la_suite(self, page: Page, liens: Sequence[tuple[str, str]], suites_max: Mapping[str, int]) -> None:
        """Lecture d'avance des pages d'après. Quand la page suivante que le site annonce suit un modèle évident (un
        seul numéro qui avance : `devinette.deviner_la_suite`), les pages encore d'après sont demandées tout de
        suite, dans le rythme et le Crawl-delay, au plus `LECTURE_AVANCE_MAX` et jamais plus que la fenêtre. Ce ne
        sont que des lectures d'avance : aucune n'entre dans la récolte tant qu'un vrai lien ne la désigne, et une
        réponse jamais réclamée est jetée. Jamais au-delà de la dernière page que la réponse annonce, ni de la limite
        de pages."""
        if self._largeur <= 1 or self._incrementale or self._refus_recu.is_set():
            return
        regle = next((r.suite for r in self.recette.pages[page.type].suivre if r.suite is not None), None)
        pas = regle.pas if regle is not None else 1
        combien = min(LECTURE_AVANCE_MAX, self._largeur - 1)
        if self._restant is not None:
            combien = min(combien, self._restant - 2)  # la page en cours et la suivante sont déjà comptées
        if combien < 1:
            return
        for adresse, type_page in liens:
            if type_page != page.type or adresse == page.adresse:
                continue
            for devinee in deviner_la_suite(page.adresse, adresse, combien, pas):
                if regle is not None and regle.parametre in suites_max:
                    valeur = valeur_du_parametre(devinee, regle.parametre)
                    if valeur is None or valeur > suites_max[regle.parametre]:
                        break
                cible = chemin_et_parametres(devinee, self._ignores)
                if re.search(self.recette.pages[page.type].url, cible) is None:
                    break
                en_vol = sum(1 for futur in self._prelues.values() if not futur.done())
                if devinee in self._prelues or en_vol >= self._largeur:
                    continue
                self._lancer_la_lecture_de(devinee, page.type)

    def _lire_en_avance(self, adresse: str, entetes: Mapping[str, str] | None = None) -> Reponse | None:
        """Dans le fil de lecture : ne part pas si un refus a été reçu (rend None : la page sera lue normalement) ; pose
        la barrière dès qu'une réponse est un refus, sans attendre que le fil principal l'examine."""
        if self._refus_recu.is_set():
            return None
        reponse = self.moteur.lire(adresse, entetes=entetes) if entetes else self.moteur.lire(adresse)
        if self._refus_en_avance(reponse):
            self._refus_recu.set()
        return reponse

    def _rendre_le_lot(self) -> None:
        """Fin de boucle : les pages prises en avance et non lues repartent en file ; les lectures en route sont
        attendues (le moteur se ferme après)."""
        for futur in self._prelues.values():
            futur.cancel()
        self._refus_recu.clear()
        if self._fils is not None:
            self._fils.shutdown(wait=True)
            self._fils = None
        self._prelues.clear()
        while self._lot:
            self._etat.rendre(self._lot.popleft())

    def _file_vide(self) -> str:
        """Plus rien à prendre. Seul : la passe est terminée. Récolte partagée : terminée si plus aucune page n'est à
        faire ni en cours (cette visite la termine), `finie` si une autre identité vient de la terminer, `attente` si
        d'autres identités tiennent encore des pages (elles peuvent revenir en file, ou en ajouter)."""
        if self._identite_partage is None:
            return "terminee"
        if self._etat.terminer_si_finie(self._passe, self._horodatage()):
            return "terminee"
        return "finie" if self._etat.passe(self._passe)["statut"] == "terminee" else "attente"

    def _limite_atteinte(self) -> str:
        """Limite de pages atteinte. Récolte partagée : si plus rien n'est à faire, cette visite termine la passe ; si
        c'est la borne de la recette (toute la récolte), la passe est notée `limitee` : aucune identité n'ira plus
        loin."""
        if self._identite_partage is None:
            return "limitee"
        if self._etat.terminer_si_finie(self._passe, self._horodatage()):
            return "terminee"
        if self._borne_partagee_atteinte() and self._etat.passe(self._passe)["statut"] != "limitee":
            self._etat.terminer_passe(self._passe, "limitee", None, self._horodatage())
        return "limitee"

    def _identite_tombee(self) -> str | None:
        """Récolte partagée : pourquoi l'identité de cette visite ne peut plus servir (bannie, retirée), ou None. Une
        page lue par une identité qui tombe n'est jamais un échec de la page : elle revient en file."""
        if self._identite_partage is None:
            return None
        from .identite import lire_etat

        donnees = lire_etat(self._identite_partage) or {}
        if donnees.get("etat") in ("banni", "retiree"):
            return f"identité {self._identite_partage} {donnees['etat']} : {donnees.get('raison', '')}"
        return None

    def _noter_rendue(self, page: Page, alerte: Alerte | None) -> None:
        """Récolte partagée : la page que tenait l'identité est revenue en file sans être lue (elle tombe, ou la visite
        est interrompue) ; une autre identité la lira. Tracé (événement `rendue`)."""
        if self._identite_partage is None:
            return
        detail = {"adresse": page.adresse, "type": page.type, "signe": alerte.signe if alerte else "interruption"}
        self._evenement(self._etat, self._passe, "rendue", detail)

    def _finir_visite_partagee(
        self, etat: Etat, passe: int, statut: str, arret: dict[str, Any] | None, *, travail_fini: bool = False
    ) -> Bilan:
        """Fin d'une visite d'une récolte partagée : la visite est notée (`visites_identites`), la passe n'est jamais
        notée `arretee` par une identité ; seule la visite qui a fini la passe écrit les exports et `resume.json`."""
        nom = self._identite_partage
        assert nom is not None
        etat.rendre_de(passe, nom)
        if arret:
            self._evenement(etat, passe, "arret", arret)
        a_moi = etat.pages_par_identite(passe).get(nom, {"lues": 0, "echecs": 0})
        lancement = {
            "pages": a_moi["lues"] - self._lues_identite_debut[0],
            "echecs": a_moi["echecs"] - self._lues_identite_debut[1],
            "relectures": len(self._relectures),
        }
        etat.noter_visite(
            passe, nom, debut=self._debut_visite, fin=self._horodatage(), pages=lancement["pages"], statut=statut,
            arret=arret,
        )  # fmt: skip
        a_faire, en_cours = etat.pages_restantes(passe)
        resume = self._resume(etat, passe, statut, arret)
        resume.update(
            identite=nom,
            lancement=lancement,
            passe_statut=etat.passe(passe)["statut"],
            travail_fini=travail_fini
            or statut in ("terminee", "finie")
            or (arret or {}).get("signe") == SIGNE_REFUS_EXPLICITE  # l'hôte a refusé : plus rien à faire pour personne
            or self._borne_partagee_atteinte(),
            file={"a_faire": a_faire, "en_cours": en_cours, "en_cours_par_identite": etat.en_cours_par_identite(passe)},
        )
        dossier_passe = self.dossier / f"passe-{passe:03d}"
        if arret:
            self._ecran(
                f"ARRÊT de l'identité {nom} : signe d'alerte ({arret['detail']}) sur {arret['adresse']}. Aucun nouvel "
                "essai, aucune page de plus ; sa page revient en file, les autres identités continuent."
            )
        self._ecran(
            f"Visite de {nom} : {pages_faites(lancement['pages'])} ({statut}) · file : {a_faire} à faire, "
            f"{en_cours} en cours"
        )
        if statut == "terminee":
            resume["fichiers"] = self._exporter(etat, dossier_passe, passe, resume)
            resume["csv"] = FORMAT_CSV
            self._ecrire_sorties(dossier_passe, resume)
            c = etat.compteurs(passe)
            self._ecran(
                f"Récolte terminée : {pages_faites(c['faites'])}, {c['echecs']} échec(s) de lecture"
                + (", voir echecs.jsonl" if c["echecs"] else "")
                + f". Données : {dossier_passe}"
            )
            for ligne in lignes_hors_site(resume["hors_site_hotes"]):
                self._ecran(ligne)
        code = {"terminee": 0, "limitee": 0, "attente": 0, "finie": 0, "arretee": 3}.get(statut, 1)
        if code == 0 and self.options.strict and resume["pages"]["echecs"]:
            code = 1  # `--strict` : une page attendue qui n'a rien rendu n'est pas un succès
        return Bilan(code, statut, passe, arret, resume, dossier_passe)

    # ── Sentinelle : ressources de la page ──────────────────────────────
    def _controler_ressources(self) -> Alerte | None:
        """Un 403 reçu pour une photo ou un appel de données du même hôte est un refus (au même titre que celui de la
        page) : la passe s'arrête avant toute nouvelle navigation. Sur la première page de la passe, c'est un
        bannissement (`verdict_identite`). Sauf si son corps est un défi : alerte `defi`, jamais un bannissement, et
        rien du tout si c'est le défi de la porte qui peut être repassée (`_defi_de_porte_sur_ressource`)."""
        relever = getattr(self.moteur, "refus_ressources", None)
        if relever is None:
            return None
        alerte = self._sentinelle.examiner_ressources(relever())
        if alerte is not None and alerte.defi is None:
            self._refus_ressource_vu = alerte  # un refus franc : `_noter_alerte_identite` le compte à part
        if alerte is not None and alerte.defi == "arena":  # le moins grave en dernier : il n'y a que des défis de porte
            return self._defi_de_porte_sur_ressource(alerte)
        return alerte

    def _defi_de_porte_sur_ressource(self, alerte: Alerte) -> Alerte | None:
        """Le défi de la porte de l'Arena servi à la place d'une ressource (photo, appel de données) : le laissez-passer
        a expiré pendant la page (répétition 2 de la course I9). Il est jugé comme le même défi servi en page à ce
        moment (`_juger_le_retour`), SANS RIEN demander ni attendre : un humain ne recharge pas la page pour une photo
        manquante. Acceptable : aucune alerte, la visite continue ; la prochaine page rencontre le défi et repasse la
        porte par `_porte_en_cours` (comptée, tracée) ; si la visite finit avant, la suivante passe la porte d'entrée.
        Sinon (porte non repassable, défi revenu trop tôt, repassages épuisés, écart trop court) : l'alerte (`defi`, ou
        `porte_revenue`), jamais un bannissement. Tracé (événement `porte_ressource`) ; pas un passage de la porte."""
        if not self._repasser:
            return alerte
        vu = self._horodatage()
        en_rafale, trop_tot, refus = self._juger_le_retour(vu)
        trace: dict[str, Any] = {
            "adresse": alerte.adresse,
            "defi": alerte.defi,
            "ecart_s": _secondes(self._dernier_passage, vu),
            "rafale": en_rafale,
        }
        if trop_tot is not None:
            trace.update(refus="duree_s", revenue_apres_s=trop_tot)
            self._evenement(self._etat, self._passe, "porte_ressource", trace)
            detail = self._detail_porte_revenue("porte (sur une ressource de la page)", "arena", trop_tot)
            return Alerte("porte_revenue", detail, alerte.adresse, alerte.statut)
        if refus is not None:
            trace["refus"], raison = refus
            self._evenement(self._etat, self._passe, "porte_ressource", trace)
            self._ecran(f"Porte : défi (arena) sur une ressource ({alerte.adresse}), pas de passage : {raison}.")
            return alerte
        self._evenement(self._etat, self._passe, "porte_ressource", trace)
        self._ecran(
            f"Porte : défi (arena) servi à la place d'une ressource ({alerte.adresse}), {trace['ecart_s']:g} s après "
            "le passage précédent : la visite continue, la porte sera repassée à la page suivante, sans action."
        )
        return None

    # ── Lecture humaine (`lecture.py`) ──────────────────────────────────
    def _regler_lecture(self) -> None:
        """Choisit la durée de la page qui va être lue et dit au moteur de la parcourir vite ou en entier."""
        if self._plan is None:
            return
        self._duree_voulue = self._plan.duree_suivante()
        regler = getattr(self.moteur, "regler_lecture", None)
        if regler is not None:
            regler(self._plan.legere(self._duree_voulue))

    def _attendre_la_lecture(self, debut: float) -> None:
        """Reste sur la page jusqu'à la durée choisie (le moteur en a déjà passé une partie à lire et à bouger)."""
        reste = self._duree_voulue - (self._horloge() - debut)
        if reste > 0:
            self._pause_totale += reste
            self._dormir(reste)

    def _derniere_liste(self, etat: Etat, passe: int) -> Page | None:
        """La dernière page du type de départ (la liste) lue avec succès dans la passe, ou None."""
        type_liste = self.recette.depart[0].type
        for ligne in reversed(etat.lignes_pages(passe)):
            if ligne["type"] == type_liste and ligne["etat"] == "faite" and ligne["decision"] == "ok":
                return Page(
                    ligne["id"], ligne["passe"], ligne["adresse"], ligne["type"], ligne["canon"],
                    profondeur=ligne["profondeur"],
                )  # fmt: skip
        return None

    def _apres_la_page(self, page: Page, debut: float, lues: int, limite: int | None) -> tuple[Alerte | None, int]:
        """Attend la fin de la lecture, puis, parfois, revient à la liste ou revoit une fiche : une vraie requête, prise
        sur le budget de pages. Rend (alerte éventuelle, nombre de pages demandées en plus : 0 ou 1).

        Dans une passe incrémentale, les fiches déjà lues sont évitées : une visite ne lit presque que des listes.
        Une page de liste (sauf la première) s'y lit alors comme une fiche, et le retour se fait à la page de liste
        d'avant : sans cela, une suite de pages de liste toutes distinctes serait une navigation linéaire."""
        assert self._plan is not None
        self._attendre_la_lecture(debut)
        retour = self._liste
        if page.type == self.recette.depart[0].type:
            precedente, self._liste = self._liste, page
            if not self._incrementale or precedente is None or precedente.canon == page.canon:
                return None, 0
            retour = precedente
        self._feuilles.append(page)
        action = self._plan.action(len(self._feuilles), None if limite is None else limite - lues)
        if action == "liste":
            cible = retour
        elif action == "revoir" and len(self._feuilles) >= 2:
            cible = self._plan.feuille_a_revoir(self._feuilles)
        else:
            cible = None
        if cible is None:
            return None, 0
        alerte = self._controler_ressources()
        if alerte is not None:
            return alerte, 0
        alerte, debut, demandee = self._relire(cible)
        if not demandee:
            return None, 0  # interdite par robots.txt ou hors des hôtes : rien n'a été demandé, rien n'est compté
        if alerte is None:
            self._attendre_la_lecture(debut)
        return alerte, 1

    def _relire(self, cible: Page) -> tuple[Alerte | None, float, bool]:
        """Demande une page déjà lue (retour à la liste, fiche revue). Même garde que `_traiter` (périmètre, sauts,
        porte, sentinelle) ; rien n'est écrit dans l'état de la passe (une page n'y est qu'une fois). Comme `_traiter` :
        jamais un hôte hors recette, robots.txt revérifié, son `Crawl-delay` respecté, et un défi revenu en cours de
        passe traité par `_porte_en_cours` (répétition de la course I9 : la porte de 600 s expirait sur un retour à la
        liste, l'Arena servait son défi en 403 et la sentinelle s'arrêtait sur le statut). Rend (alerte, début, page
        demandée)."""
        if not correspond(_hote(cible.adresse), self._hotes):
            return None, self._horloge(), False
        crawl_delay = None
        if not self.options.ignorer_robots:
            robots = self._robots_de(cible.adresse)
            if not robots.permis(_chemin_et_requete(cible.adresse)):
                return None, self._horloge(), False
            crawl_delay = robots.crawl_delay
        self._alerte_en_premiere = False
        self._regler_lecture()
        self._cadence.attendre(crawl_delay, hote=_hote(cible.adresse))
        debut = self._horloge()
        try:
            reponse = self._lire(cible.adresse)
        except DestinationRefusee as erreur:
            return Alerte("hors_site", f"hors périmètre : {erreur}", cible.adresse), debut, True
        except _SautRefuse as refus:
            return refus.alerte, debut, True
        except (IdentiteRefusee, RefusParcours):
            raise  # refus du moteur : la passe s'arrête visiblement, ce n'est pas un échec de page
        except Exception as erreur:  # noqa: BLE001 — panne réseau qui dure : échec noté, la passe continue
            self._evenement(self._etat, self._passe, "echec", {"adresse": cible.adresse, "erreur": str(erreur)})
            return self._sentinelle.noter(cible.type, "echec", cible.adresse), debut, True
        # Une relecture n'est la première page que pour l'entrée par la liste d'une visite qui reprend la passe (porte
        # d'entrée) ; sinon seule la porte en cours de passe s'applique.
        reponse, alerte = self._garder_la_porte(cible, reponse, relecture=True)
        if alerte is not None:
            return alerte, debut, True
        reussie = reponse.statut is not None and 200 <= reponse.statut < 300
        dans_le_motif = True
        if reussie:
            cible_finale = chemin_et_parametres(reponse.adresse_finale, self._ignores)
            dans_le_motif = re.search(self.recette.pages[cible.type].url, cible_finale) is not None  # regex-recette
        alerte = self._sentinelle.examiner(
            type_page=cible.type,
            adresse=cible.adresse,
            statut=reponse.statut,
            adresse_finale=reponse.adresse_finale,
            dans_le_motif=dans_le_motif,
            html=reponse.html,
            entetes=reponse.entetes,
            contenu_attendu=contenu_attendu_present(
                reponse.statut,
                reponse.html,
                self.recette.pages[cible.type].requis,
                contenu_json(self.recette.pages[cible.type]),
            ),
        )
        if alerte is not None:
            return alerte, debut, True
        self._relectures.append({"adresse": cible.adresse, "type": cible.type, "statut": reponse.statut})
        return self._sentinelle.noter(cible.type, "ok" if reussie else "echec", cible.adresse), debut, True

    def _entree_due(self, page: Page, limite: int | None, lues: int) -> bool:
        """Faut-il entrer par la liste avant `page` ? Seulement au début d'une visite qui reprend la passe avec la
        lecture humaine, quand la première page de la file n'est pas une liste, qu'elle sera vraiment demandée (pas
        évitée par une passe incrémentale) et que le budget laisse la liste ET elle."""
        if not self._entree_par_la_liste:
            return False
        self._entree_par_la_liste = False  # une fois par visite, au plus
        return (
            self._liste is not None
            and page.type != self.recette.depart[0].type
            and (limite is None or limite - lues >= 2)
            and (not self._incrementale or self._a_revisiter(page))
        )

    def _entrer_par_la_liste(self) -> tuple[Alerte | None, int]:
        """Une visite qui reprend la passe commence par la dernière liste lue, comme un visiteur qui revient sur la
        liste qu'il parcourait, puis lit la fiche suivante de la file. Sans cela, elle commençait sur cette
        fiche, et la liste revue juste après était un chemin neuf pour la session : dès la deuxième fiche, quatre
        pages distinctes (`navigation_lineaire`). La liste est une relecture (rien n'est écrit dans l'état de la
        passe), prise sur le budget ; c'est la première page de la visite : la porte d'entrée s'y applique, et un refus
        y vaut bannissement, comme à la première page d'une passe. Rend (alerte éventuelle, pages demandées : 0 ou
        1)."""
        assert self._liste is not None
        alerte, debut, demandee = self._relire(self._liste)
        if not demandee:
            return None, 0
        if alerte is None:
            self._attendre_la_lecture(debut)
            alerte = self._controler_ressources()  # un refus reçu pendant la liste, avant la page suivante
        return alerte, 1

    def _garder_la_porte(
        self, page: Page, reponse: Reponse, *, relecture: bool = False
    ) -> tuple[Reponse, Alerte | None]:
        """La porte, pour toute page demandée (lue ou relue) : à la première page de la passe ou du lancement, la porte
        d'entrée (un refus y vaut bannissement : `_alerte_en_premiere`) ; ensuite, si la recette le permet, la porte en
        cours de passe."""
        self._alerte_en_premiere = self._premiere_page
        if self._premiere_page:
            self._premiere_page = False
            reponse, alerte = self._porte_d_entree(page, reponse)
            if alerte is None and self._repasser and self._porte is not None and self._porte["franchie"]:
                self._dernier_passage = self._horodatage()  # l'entrée compte comme un passage de la porte
                self._rafale = (self._dernier_passage, 1)
            return reponse, alerte
        if self._repasser:
            return self._porte_en_cours(page, reponse, relecture=relecture)
        return reponse, None

    def _noter_alerte_identite(self, alerte: Alerte) -> None:
        """Moteur en mode identité : l'alerte (ou le bannissement) est écrit dans l'état de l'identité. Rien d'autre :
        aucune requête, aucune action, aucun nouvel essai."""
        identite = getattr(self.moteur, "identite", None)
        if identite is not None:
            verdict = verdict_identite(alerte, self._alerte_en_premiere)
            identite.marquer(verdict, f"{alerte.signe} : {alerte.detail}", datetime.fromisoformat(self._horodatage()))
            # Usure (`usure.py`) : l'alerte est comptée par `marquer` ; ici, sa nature (défi, refus de ressource).
            if alerte.signe in ("defi", "porte_revenue"):
                identite.compter("defis")
            elif alerte is self._refus_ressource_vu:
                identite.compter("refus_ressources")

    def _noter_porte_identite(self) -> None:
        identite = getattr(self.moteur, "identite", None)
        if identite is not None:
            identite.noter_porte(datetime.fromisoformat(self._horodatage()))
            identite.compter("defis")  # un défi franchi use l'identité comme un défi qui l'arrête (`usure.py`)

    def _arret(self, alerte: Alerte) -> dict[str, Any]:
        return {
            "signe": alerte.signe,
            "detail": alerte.detail,
            "adresse": alerte.adresse,
            "statut": alerte.statut,
            "quand": self._horodatage(),
        }

    def _traiter(self, page: Page) -> tuple[Alerte | None, int]:
        """Lit une page. Rend (alerte éventuelle, 1 si une requête a été faite et la page notée)."""
        etat, recette = self._etat, self.recette
        quand = self._horodatage
        self._alerte_en_premiere = False
        if not correspond(_hote(page.adresse), self._hotes):  # défense en profondeur : jamais d'hôte hors recette
            etat.terminer_page(page, etat="interdite", decision="hors_hotes", quand=quand())
            return None, 0
        changement = self._changement_lastmod(page) if self._incrementale else None
        if changement is False:  # son sitemap donne la même date de modification qu'à sa dernière lecture
            etat.terminer_page(page, etat="evitee", decision="inchangee", quand=quand())
            return None, 0
        if self._incrementale and changement is None and not self._a_revisiter(page):
            etat.terminer_page(page, etat="evitee", decision="deja_lue", quand=quand())
            return None, 0
        if not self.options.ignorer_robots:
            robots = self._robots_de(page.adresse)
            if not robots.permis(_chemin_et_requete(page.adresse)):
                etat.terminer_page(page, etat="interdite", decision="interdite", quand=quand())
                return None, 0
            crawl_delay = robots.crawl_delay
        else:
            crawl_delay = None
        # La durée de lecture se tire ici, pour une page vraiment demandée : une fiche évitée (passe incrémentale) ne
        # prend rien au plan, sinon les blocs de trois de la lecture humaine ne valent plus pour les pages lues.
        self._regler_lecture()
        conditionnel, anciens = self._conditionnel_de(page, changement)
        corps_post, adresse_lue = self._corps_post_de(page.type, page.adresse)
        if corps_post is not None:
            conditionnel = anciens = None  # un POST n'est jamais conditionnel
        # Une lecture déjà lancée (concurrence) a passé la cadence à son départ ; une page déjà en mémoire (lue par le
        # profil ou l'essai) ne part pas vers le site : rien à ménager, donc aucune attente de Crawl-delay.
        entetes = self._entetes_de(
            page.type
        )  # les en-têtes de recette (relevés une fois par passe) ; vide sans `entetes`
        en_memoire = getattr(self.moteur, "en_memoire", None)
        deja_lue = bool(
            en_memoire is not None and not conditionnel and en_memoire(adresse_lue, corps_post, entetes or None)
        )
        if page.adresse not in self._prelues and not deja_lue:
            self._ralentir_selon_les_faits(page.adresse)
            self._cadence.attendre(crawl_delay, hote=_hote(page.adresse))
        debut = self._horloge()
        try:
            reponse = self._lire(adresse_lue, conditionnel=conditionnel, corps_post=corps_post, entetes=entetes or None)
            if adresse_lue != page.adresse and reponse.statut is not None and 200 <= reponse.statut < 300:
                reponse.adresse_finale = page.adresse  # la suite (`suivre: suite`) repart de l'adresse virtuelle
        except DestinationRefusee as erreur:
            etat.rendre(page)
            return Alerte("hors_site", f"hors périmètre : {erreur}", page.adresse), 0
        except _SautRefuse as refus:
            if refus.alerte is not None:
                etat.rendre(page)  # rien n'a été lu : la page reste à faire
                return refus.alerte, 0
            etat.terminer_page(page, etat="interdite", decision="interdite", quand=quand())
            return None, 0
        except (IdentiteRefusee, RefusParcours):
            etat.rendre(page)  # rien n'a été lu : la page reste à faire pour la reprise
            raise
        except Exception as erreur:  # noqa: BLE001 — panne réseau qui dure : échec noté, la passe continue
            tombee = self._identite_tombee()
            if (
                tombee is not None
            ):  # l'identité tombe : la panne est la sienne, pas celle de la page ; une autre la lira
                etat.rendre(page)
                return Alerte("identite_tombee", tombee, page.adresse), 0
            etat.terminer_page(page, etat="echec", decision="echec", quand=quand())
            self._evenement(etat, self._passe, "echec", {"adresse": page.adresse, "erreur": str(erreur)})
            return self._sentinelle.noter(page.type, "echec", page.adresse), 1

        self._noter_montees()
        reponse, alerte = self._garder_la_porte(page, reponse)
        if alerte is not None:
            etat.rendre(page)
            return alerte, 0
        if reponse.statut == 304 and conditionnel is not None and anciens is not None:
            gardes = etat.liens_gardes(page.canon)
            if gardes is not None:
                return self._page_non_modifiee(page, reponse, gardes, anciens, debut), 1
            reponse = self._lire(page.adresse, entetes=entetes or None)  # liens perdus : la page est relue en entier

        fins = recette.pages[page.type].statuts_de_fin

        def juger_la_reponse(rep: Reponse) -> Alerte | None:
            refus = _alerte_refus_explicite(page.adresse, rep)  # avant tout : jamais contourné (`gardes`)
            if refus is not None:
                return refus
            if rep.statut in fins:
                return None  # `statuts_de_fin` : le site dit « plus de page » ; la page est faite, sans alerte
            dans_le_motif = True
            if rep.statut is not None and 200 <= rep.statut < 300:
                cible = chemin_et_parametres(rep.adresse_finale, self._ignores)
                dans_le_motif = (
                    page.donnee or re.search(recette.pages[page.type].url, cible) is not None
                )  # regex-recette
            return self._sentinelle.examiner(
                type_page=page.type,
                adresse=page.adresse,
                statut=rep.statut,
                adresse_finale=rep.adresse_finale,
                dans_le_motif=dans_le_motif,
                html=rep.html,
                entetes=rep.entetes,
                contenu_attendu=contenu_attendu_present(
                    rep.statut, rep.html, recette.pages[page.type].requis, contenu_json(recette.pages[page.type])
                ),
            ) or self._alerte_escalade(page, rep)

        alerte = juger_la_reponse(reponse)
        if not self.reglage_defis.resoudre and reponse.statut not in fins:
            if alerte is None:  # un défi que la sentinelle ne reconnaît pas, mais le détecteur de blocage si
                alerte = self._defi_du_detecteur(page, reponse)
            if alerte is not None and self._est_un_defi(reponse, alerte):
                reponse, alerte = self._defi_non_resolu(page, reponse, alerte, juger_la_reponse)
        if alerte is not None:
            etat.rendre(page)  # la page n'a pas été lue : elle reste à faire
            return alerte, 0
        reussie = reponse.statut is not None and 200 <= reponse.statut < 300

        total_ms = lambda: (self._horloge() - debut) * 1000  # noqa: E731
        if reponse.statut in fins:
            # `statuts_de_fin` : la recette a déclaré que ce statut veut dire « plus de page » : une fin attendue,
            # pas un échec de lecture (elle reste « faite »).
            decision = "fin"
            etat.terminer_page(
                page, etat="faite", statut=reponse.statut, decision=decision, quand=quand(),
                duree_chargement_ms=reponse.duree_ms, duree_totale_ms=total_ms(),
            )  # fmt: skip
        elif reponse.statut in (404, 410):
            # La page attendue n'existe pas : un échec de lecture (compté, tracé dans `echecs.jsonl`).
            decision = "introuvable"
            etat.terminer_page(
                page, etat="faite", statut=reponse.statut, decision=decision, quand=quand(),
                duree_chargement_ms=reponse.duree_ms, duree_totale_ms=total_ms(),
            )  # fmt: skip
        elif not reussie:
            decision = "echec"
            etat.terminer_page(
                page, etat="echec", statut=reponse.statut, decision=decision, quand=quand(),
                duree_chargement_ms=reponse.duree_ms, duree_totale_ms=total_ms(),
            )  # fmt: skip
        else:
            decision = self._lire_la_page(page, reponse, total_ms)
        return self._sentinelle.noter(page.type, decision, page.adresse), 1

    # ── Défi non résolu (option `resoudre_defis` fausse) ────────────────
    @staticmethod
    def _est_un_defi(reponse: Reponse, alerte: Alerte) -> bool:
        """La réponse refusée est-elle un défi (et pas un refus franc) ? L'alerte `defi` de la sentinelle, ou un statut
        d'alerte dont la page est un défi (un 403 de Cloudflare en est un), par la sentinelle ou par le détecteur de
        blocage."""
        if alerte.signe == "defi":
            return True
        if alerte.signe != "statut":
            return False
        if detecter_defi(reponse.html, reponse.entetes) is not None:
            return True
        return juger(reponse.statut, reponse.entetes, reponse.html, integrite=False).etat == "defi"

    def _defi_du_detecteur(self, page: Page, reponse: Reponse) -> Alerte | None:
        """Option `resoudre_defis` fausse : une page servie sans alerte (2xx) que `blocage.juger` reconnaît comme un
        défi (AWS WAF, widget de CAPTCHA seul sur la page…) est un défi, pas une page à extraire. Le contenu attendu du
        type de page (`requis`) distingue le widget d'un formulaire d'une page de défi."""
        requis = self.recette.pages[page.type].requis
        verdict = juger(
            reponse.statut,
            reponse.entetes,
            reponse.html,
            attendu=[requis] if requis else None,
            integrite=False,
            contenu_json=contenu_json(self.recette.pages[page.type]),
        )
        if verdict.etat != "defi":
            return None
        nature = verdict.fournisseur or verdict.motif
        return Alerte("defi", f"page de défi ({nature})", page.adresse, reponse.statut)

    def _defi_non_resolu(
        self, page: Page, reponse: Reponse, alerte: Alerte, juger_la_reponse: Callable[[Reponse], Alerte | None]
    ) -> tuple[Reponse, Alerte | None]:
        """Un défi, alors que le moteur ne clique rien. Fenêtre visible et `intervention_humaine` : pause, une personne
        le résout, la récolte reprend sur la page qui apparaît (jugée comme toute page). Sinon, ou si l'attente est
        épuisée : arrêt propre, alerte `defi` au motif « défi non résolu (option désactivée) »."""
        reglage = self.reglage_defis
        if reglage.attend_l_humain and getattr(self.moteur, "fenetre_visible", False):
            levee, arret = self._attendre_l_humain(page, reponse, alerte)
            if levee is not None:
                return levee, juger_la_reponse(levee)
            return reponse, arret
        return reponse, Alerte(
            "defi", f"{MOTIF_OPTION_DESACTIVEE} : {alerte.detail}", alerte.adresse, alerte.statut, defi=alerte.defi
        )

    def _attendre_l_humain(self, page: Page, reponse: Reponse, alerte: Alerte) -> tuple[Reponse | None, Alerte | None]:
        """Pause : regarde la page sur place, puis après chaque seconde, `attente_humain_s` au plus, SANS AUCUNE action
        (ni clic, ni rechargement). Rend la page apparue une fois le défi levé (et l'alerte None), ou None et l'alerte
        d'arrêt (le défi est toujours là, ou le moteur ne sait pas relire la page)."""
        attente = self.reglage_defis.attente_humain_s
        sans_regard = Alerte(
            "defi", f"{MOTIF_OPTION_DESACTIVEE} : {alerte.detail}", alerte.adresse, alerte.statut, defi=alerte.defi
        )
        courante = self.moteur.relire()
        if courante is None:  # un moteur qui ne sait pas regarder la page ne saura pas quand la personne a fini
            return None, sans_regard
        trace: dict[str, Any] = {
            "adresse": page.adresse,
            "defi": alerte.detail,
            "attente_max_s": attente,
            "attente_s": 0.0,
            "levee": False,
        }
        self._pauses_humaines.append(trace)
        self._evenement(self._etat, self._passe, "defi_attente_humaine", {**trace, "phase": "debut"})
        self._ecran(
            f"PAUSE : défi sur {page.adresse} ({alerte.detail}). Résolvez-le vous-même dans la fenêtre du navigateur : "
            f"Wisp ne clique rien. Attente de {attente:g} s au plus, puis arrêt."
        )
        ecoule = 0.0
        while courante is not None:
            if self._page_sans_defi(courante):
                break
            if ecoule >= attente:
                courante = None
                break
            pas = min(PAS_ATTENTE_HUMAIN_S, attente - ecoule)
            self._dormir(pas)
            ecoule += pas
            courante = self.moteur.relire()
        trace["attente_s"] = ecoule
        trace["levee"] = courante is not None
        self._evenement(self._etat, self._passe, "defi_attente_humaine", {**trace, "phase": "fin"})
        if courante is None:
            self._ecran(f"ARRÊT : le défi sur {page.adresse} n'a pas été résolu en {ecoule:g} s.")
            detail = (
                f"{MOTIF_OPTION_DESACTIVEE} après {ecoule:g} s d'attente d'une intervention humaine ({alerte.detail})"
            )
            return None, Alerte("defi", detail, alerte.adresse, alerte.statut, defi=alerte.defi)
        self._ecran(f"Défi levé après {ecoule:g} s : la récolte reprend.")
        courante.duree_ms = reponse.duree_ms
        return courante, None

    @staticmethod
    def _page_sans_defi(reponse: Reponse) -> bool:
        """La vraie page est-elle apparue ? En 2xx, sans défi reconnu (sentinelle ou détecteur de blocage)."""
        return (
            _page_ordinaire(reponse)
            and juger(reponse.statut, reponse.entetes, reponse.html, integrite=False).etat != "defi"
        )

    def _noter_montees(self) -> None:
        """Moteur `auto` : chaque montée de cran est écrite dans l'état de la passe (événement `escalade`)."""
        for montee in getattr(self.moteur, "montees_a_noter", lambda: [])():
            self._evenement(self._etat, self._passe, "escalade", montee)

    def _alerte_escalade(self, page: Page, reponse: Reponse) -> Alerte | None:
        """Moteur `auto` : un défi ou un refus encore là au DERNIER cran arrête la passe, avec une alerte (jamais un
        clic, jamais un nouvel essai). Seulement si la réponse est celle que le moteur vient de juger (la porte
        d'entrée a pu la remplacer par la page validée)."""
        verdict = getattr(self.moteur, "dernier_verdict", None)
        if (
            verdict is None
            or verdict.etat not in ("defi", "bloque")
            or not getattr(self.moteur, "au_dernier_cran", False)
            or reponse is not getattr(self.moteur, "derniere_reponse", None)
        ):
            return None
        dernier = self.moteur.description()["niveau"]
        nom = f"{verdict.motif}" + (f" [{verdict.fournisseur}]" if verdict.fournisseur else "")
        detail = f"{nom} : dernier cran de l'escalade ({dernier}), rien de plus à tenter"
        return Alerte("defi" if verdict.etat == "defi" else "blocage", detail, page.adresse, reponse.statut)

    def _changement_lastmod(self, page: Page) -> bool | None:
        """Ce que dit la date de modification du sitemap (départ `depuis_lastmod`, adresse déjà lue) :
        `True` elle a changé (ou n'existait pas à la dernière lecture) : relire, même si `revisiter` dirait non ;
        `False` elle n'a pas changé : ne pas relire, même si `revisiter` dirait oui ;
        `None` rien à comparer : la règle `revisiter` décide."""
        if not page.depuis_lastmod or not page.lastmod:
            return None
        lue, avant = self._etat.lastmod_de_la_derniere_lecture(page.canon, self._base, self._passe)
        return None if not lue else avant != page.lastmod

    def _a_revisiter(self, page: Page) -> bool:
        """Vrai si la page doit être demandée dans cette passe : jamais lue (réussie) avant, ou `revisiter` de son
        type la rend due (`toujours`, ou `<n>j` : dernière lecture plus vieille que n jours)."""
        derniere = self._etat.derniere_lecture(page.canon, self._base, self._passe)
        if derniere is None:
            return True
        regle = self.recette.pages[page.type].revisiter
        if regle == "toujours":
            return True
        if regle == "jamais":
            return False
        age = datetime.fromisoformat(self._horodatage()) - datetime.fromisoformat(derniere)
        return age.total_seconds() >= int(regle[:-1]) * 86400

    def _porte_d_entree(self, page: Page, reponse: Reponse) -> tuple[Reponse, Alerte | None]:
        """Première page de la passe, `porte_entree` déclarée : un défi qui se valide seul est attendu SANS AUCUNE
        action (ni clic, ni rechargement, ni résolution), `attendre_s` secondes au plus. Il passe : la page lue est
        celle qui est apparue, la porte est comptée à part dans `resume.json`. Il ne passe pas : alerte, arrêt.
        Un défi qui arrive plus tard dans la passe : `_porte_en_cours` si la recette permet de repasser la porte
        (`repassages_max`), sinon `Sentinelle.examiner` l'arrête sans attendre."""
        porte = self.recette.porte_entree
        defi = detecter_defi(reponse.html, reponse.entetes)
        if porte is not None and defi is None and reponse.statut in STATUTS_ALERTE:
            franchie = self._porte_deja_franchie(reponse)
            if self._porte is not None and self._porte["franchie"]:
                self._noter_porte_identite()
            return franchie, None
        if porte is None or defi is None:
            return reponse, None
        revenue = self._porte_revenue_trop_tot(page, reponse, defi, porte)
        if revenue is not None:
            return reponse, revenue
        courante, attendu = self._attendre_sans_action()
        if courante is not None:
            courante.duree_ms = reponse.duree_ms
            self._porte = {"defi": defi, "franchie": True, "attente_s": attendu}
            self._noter_porte_identite()
            self._evenement(self._etat, self._passe, "porte_entree", self._porte)
            self._ecran(f"Porte d'entrée : défi ({defi}) validé seul après {attendu:g} s, sans action.")
            return courante, None
        self._porte = {"defi": defi, "franchie": False, "attente_s": attendu}
        self._evenement(self._etat, self._passe, "porte_entree", self._porte)
        detail = f"page de défi ({defi}) toujours là après {attendu:g} s d'attente sans action"
        return reponse, Alerte("defi", detail, page.adresse, reponse.statut)

    def _porte_revenue_trop_tot(self, page: Page, reponse: Reponse, defi: str, porte: Any) -> Alerte | None:
        """Identité persistante et `porte_entree.duree_s` déclarée : le défi revenu avant la fin de sa durée veut
        dire que le site ne reconnaît plus le visiteur (§ 5.5). Alerte tout de suite,
        SANS attendre ni agir sur le défi."""
        ecoule = self._ecoule_depuis_la_porte()
        if ecoule is None or not self._trop_tot(ecoule):
            return None
        self._porte = {"defi": defi, "franchie": False, "attente_s": 0.0, "revenue_apres_s": ecoule}
        self._evenement(self._etat, self._passe, "porte_entree", self._porte)
        return Alerte(
            "porte_revenue", self._detail_porte_revenue("porte d'entrée", defi, ecoule), page.adresse, reponse.statut
        )

    def _ecoule_depuis_la_porte(self) -> float | None:
        """Secondes depuis le dernier passage de la porte, lu dans l'identité persistante ; None sans identité, sans
        durée déclarée (`porte_entree.duree_s`) ou sans passage connu : la règle de durée ne s'applique pas."""
        identite = getattr(self.moteur, "identite", None)
        porte = self.recette.porte_entree
        if identite is None or porte is None or porte.duree_s is None:
            return None
        dernier = identite.porte_franchie_le()
        if dernier is None:
            return None
        return (datetime.fromisoformat(self._horodatage()) - dernier).total_seconds()

    def _trop_tot(self, ecoule: float) -> bool:
        """La porte revient-elle avant sa durée déclarée, marge de `TOLERANCE_PORTE_S` comprise ?"""
        porte = self.recette.porte_entree
        assert porte is not None and porte.duree_s is not None
        return ecoule < porte.duree_s - TOLERANCE_PORTE_S

    def _detail_porte_revenue(self, quoi: str, defi: str, ecoule: float) -> str:
        porte = self.recette.porte_entree
        assert porte is not None and porte.duree_s is not None
        return (
            f"{quoi} revenue (défi {defi}) {ecoule / 3600:.1f} h ({ecoule:g} s) après le dernier passage, avant les "
            f"{porte.duree_s / 3600:g} h déclarées ({porte.duree_s:g} s, marge {TOLERANCE_PORTE_S} s) : le site ne "
            "reconnaît plus l'identité"
        )

    def _porte_deja_franchie(self, reponse: Reponse) -> Reponse:
        """Statut d'alerte à la première page, aucun défi dans le DOM lu : le défi a pu se valider PENDANT la lecture
        (le statut est alors celui de la page de défi, périmé). On regarde la page sur place, sans requête ni attente.
        État actuel en 2xx et sans défi : la porte est franchie, la page lue est l'état actuel. Sinon la réponse
        reste telle quelle et la sentinelle arrête sur le statut. La nature du défi n'est plus connue : `defi` porte
        le statut périmé (« statut 403 »)."""
        courante = self.moteur.relire()  # None : un moteur sans JavaScript, rien n'a pu changer
        if courante is None or not _page_ordinaire(courante):
            return reponse
        courante.duree_ms = reponse.duree_ms
        self._porte = {"defi": f"statut {reponse.statut}", "franchie": True, "attente_s": 0.0}
        self._evenement(self._etat, self._passe, "porte_entree", self._porte)
        self._ecran(
            f"Porte d'entrée : déjà franchie pendant la lecture (premier statut {reponse.statut}), sans action."
        )
        return courante

    def _attendre_sans_action(self, premiere: Reponse | None = None) -> tuple[Reponse | None, float]:
        """Regarde la page sur place (`premiere`, sinon une relecture), puis après chaque seconde, `attendre_s` au plus,
        SANS AUCUNE action (ni clic, ni rechargement, ni résolution). Rend la page apparue sans défi (None : le défi
        est toujours là, ou le moteur ne sait pas relire) et le temps attendu."""
        porte = self.recette.porte_entree
        assert porte is not None
        attendu = 0.0
        courante = premiere if premiere is not None else self.moteur.relire()
        while courante is not None:  # None : un moteur sans JavaScript, rien ne changera tout seul
            if detecter_defi(courante.html, courante.entetes) is None:
                return courante, attendu
            if attendu >= porte.attendre_s:
                break
            pas = min(PAS_ATTENTE_PORTE_S, porte.attendre_s - attendu)
            self._dormir(pas)
            attendu += pas
            courante = self.moteur.relire()
        return None, attendu

    # ── Repasser la porte en cours de passe (option `repassages_max`) ───
    def _porte_en_cours(
        self, page: Page, reponse: Reponse, *, relecture: bool = False
    ) -> tuple[Reponse, Alerte | None]:
        """En cours de passe, la recette permettant de repasser la porte : un défi qui revient (le laissez-passer a
        expiré) est traité comme à l'entrée, SANS AUCUNE action : attente sur place (`attendre_s`), ou statut d'alerte
        périmé d'un défi franchi pendant la lecture (aucun défi dans la page, page actuelle en 2xx et sans défi).
        Borné : au plus `repassages_max` repassages, jamais moins de `ecart_min_s` après le passage précédent
        (entrée comprise) ; les défis d'une même rafale (`RAFALE_PORTE_S`, `RAFALE_PORTE_MAX`) font un seul passage.
        Hors des bornes, ou avec un moteur sans JavaScript, la réponse est rendue telle quelle : la sentinelle arrête
        avec la même alerte que sans l'option. Un défi qui ne se lève pas : alerte, arrêt. Chaque défi vu ici est tracé
        (événement `porte_repassage`, `resume.json`). `relecture` : la page est une relecture de la lecture humaine
        (`_relire`) ; la trace le dit (`relecture: true`), son `rang` est celui de la prochaine page lue."""
        defi = detecter_defi(reponse.html, reponse.entetes)
        if defi is None and reponse.statut not in STATUTS_ALERTE:
            return reponse, None  # une page ordinaire
        courante = self.moteur.relire()
        if courante is None:
            return reponse, None  # un moteur sans JavaScript : rien ne changera tout seul
        if defi is None and not _page_ordinaire(courante):
            return reponse, None  # un vrai refus, pas une porte : la sentinelle arrête sur le statut
        porte = self.recette.porte_entree
        assert porte is not None
        vu = self._horodatage()
        rafale = self._rafale
        en_rafale, trop_tot, refus = self._juger_le_retour(vu)
        trace: dict[str, Any] = {
            "adresse": page.adresse,
            "rang": self._etat.compteurs(self._passe)["lues"] + 1,  # le rang de lecture qu'aura la page
            "defi": defi or f"statut {reponse.statut}",
            "franchie": False,
            "attente_s": 0.0,
            "ecart_s": _secondes(self._dernier_passage, vu),  # depuis le passage précédent, ou le début de la passe
            "rafale": en_rafale,
        }
        if relecture:
            trace["relecture"] = True
        ou = f"en relecture ({page.adresse})" if relecture else f"en page {trace['rang']}"
        if trop_tot is not None:
            trace.update(refus="duree_s", revenue_apres_s=trop_tot)
            self._tracer_repassage(trace)
            detail = self._detail_porte_revenue("porte", trace["defi"], trop_tot)
            return reponse, Alerte("porte_revenue", detail, page.adresse, reponse.statut)
        if refus is not None:
            trace["refus"], raison = refus
            self._tracer_repassage(trace)
            self._ecran(f"Porte : défi ({trace['defi']}) {ou}, pas de nouveau passage : {raison}.")
            return reponse, None
        if defi is not None:
            apparue, attendu = self._attendre_sans_action(courante)
            trace["attente_s"] = attendu
            if apparue is None:
                self._tracer_repassage(trace)
                detail = f"page de défi ({defi}) toujours là après {attendu:g} s d'attente sans action"
                return reponse, Alerte("defi", detail, page.adresse, reponse.statut)
            if not _page_ordinaire(apparue):  # le défi a disparu sur un statut d'alerte : la sentinelle en juge
                self._tracer_repassage(trace)
                return reponse, None
            courante = apparue
        courante.duree_ms = reponse.duree_ms
        trace["franchie"] = True
        self._tracer_repassage(trace)
        self._dernier_passage = self._horodatage()
        self._noter_porte_identite()
        self._rafale = (rafale[0], rafale[1] + 1) if en_rafale and rafale else (self._dernier_passage, 1)
        quel = (
            "même passage que le précédent"
            if en_rafale
            else f"repassage {self._nombre_repassages()} sur {porte.repassages_max} au plus"
        )
        self._ecran(
            f"Porte repassée {ou} ({quel}) : défi ({trace['defi']}) levé seul après "
            f"{trace['attente_s']:g} s, sans action, {trace['ecart_s']:g} s après le passage précédent."
        )
        return courante, None

    def _juger_le_retour(self, vu: str) -> tuple[bool, float | None, tuple[str, str] | None]:
        """Le jugement d'un défi revenu à `vu` en cours de passe, SANS rien demander ni attendre (commun à une page,
        `_porte_en_cours`, et à une ressource, `_defi_de_porte_sur_ressource`). Rend (en rafale ; durée depuis le
        dernier passage si le défi revient trop tôt, sinon None ; refus de repassage (borne, raison), sinon None).

        Identité persistante et durée de porte déclarée : c'est la durée depuis le dernier passage (souvent la veille)
        qui juge, pas l'écart depuis le début de la passe. Un cookie de 24 h peut expirer quelques minutes après le
        début d'une visite : il se repasse sans alerte. Revenu bien avant : alerte tout de suite, sans attente."""
        rafale = self._rafale
        if rafale is not None and _secondes(rafale[0], vu) < RAFALE_PORTE_S and rafale[1] < RAFALE_PORTE_MAX:
            return True, None, None
        ecoule = self._ecoule_depuis_la_porte()
        if ecoule is not None and self._trop_tot(ecoule):
            return False, ecoule, None
        return False, None, self._refus_repassage(_secondes(self._dernier_passage, vu), ecart=ecoule is None)

    def _refus_repassage(self, ecart_s: float, *, ecart: bool = True) -> tuple[str, str] | None:
        """(borne, raison) si la porte ne doit pas être repassée : maximum atteint, ou défi revenu trop tôt (`ecart` :
        l'écart minimal s'applique ; faux quand la durée déclarée de la porte a déjà jugé)."""
        porte = self.recette.porte_entree
        assert porte is not None
        faits = self._nombre_repassages()
        if faits >= porte.repassages_max:
            return "repassages_max", f"déjà {faits} repassage(s), le maximum de la recette ({porte.repassages_max})"
        if ecart and ecart_s < porte.ecart_min_s:
            return "ecart_min_s", (
                f"défi revenu {ecart_s:g} s après le passage précédent, moins que les {porte.ecart_min_s:g} s exigées"
            )
        return None

    def _tracer_repassage(self, trace: dict[str, Any]) -> None:
        self._repassages.append(trace)
        self._evenement(self._etat, self._passe, "porte_repassage", trace)

    def _nombre_repassages(self) -> int:
        """Repassages franchis ; un défi d'une rafale ne compte pas (il fait partie du passage en cours)."""
        return sum(1 for p in self._repassages if p["franchie"] and not p["rafale"])

    def _relire_les_passages(self, etat: Etat, passe: int) -> None:
        """Compte et horloge de la porte d'après les événements de la passe (une reprise les retrouve) : les défis déjà
        tracés en cours de passe, et l'heure du dernier passage franchi (entrée comprise), ou du début de la passe s'il
        n'y en a pas eu. Une reprise ouvre une session neuve : aucune rafale ne se prolonge au-delà."""
        self._dernier_passage = etat.passe(passe)["debut"]
        for evenement in etat.evenements(passe):
            if evenement["genre"] == "porte_repassage":
                self._repassages.append(evenement["detail"])
            if evenement["genre"] in ("porte_entree", "porte_repassage") and evenement["detail"].get("franchie"):
                self._dernier_passage = evenement["quand"]

    def _bilan_repassages(self) -> dict[str, Any] | None:
        """Le bloc `porte_repassages` de `resume.json` (None : la recette ne permet pas de repasser la porte)."""
        porte = self.recette.porte_entree
        if not self._repasser or porte is None:
            return None
        return {
            "repassages_max": porte.repassages_max,
            "ecart_min_s": porte.ecart_min_s,
            "nombre": self._nombre_repassages(),
            "passages": list(self._repassages),
        }

    def _lire_la_page(self, page: Page, reponse: Reponse, total_ms: Callable[[], float]) -> str:
        etat = self._etat
        try:
            resultat = extraire(
                self.recette,
                reponse.html,
                reponse.adresse_finale,
                page.type,
                self.options.tranche,
                self._signatures,
                hors_motif_permis=page.donnee,
            )
        except (DestinationRefusee, IdentiteRefusee, RefusParcours):
            raise  # un refus voulu n'est pas un défaut de lecture : la passe s'arrête visiblement
        except Exception as erreur:  # noqa: BLE001 — le HTML est hostile par hypothèse : une page qui casse la lecture est un échec de cette page, pas de la passe
            etat.terminer_page(
                page, etat="echec", statut=reponse.statut, decision="echec", quand=self._horodatage(),
                duree_chargement_ms=reponse.duree_ms, duree_totale_ms=total_ms(),
            )  # fmt: skip
            self._evenement(etat, self._passe, "echec", {"adresse": page.adresse, "erreur": f"extraction : {erreur}"})
            return "echec"
        if resultat.alertes:
            self._evenement(etat, self._passe, "extraction", {"adresse": page.adresse, "alertes": resultat.alertes})
        if not resultat.conforme:
            etat.terminer_page(
                page, etat="faite", statut=reponse.statut, decision="anormale", quand=self._horodatage(),
                duree_chargement_ms=reponse.duree_ms, duree_totale_ms=total_ms(),
            )  # fmt: skip
            return "anormale"
        if resultat.alertes:  # alertes de lecture d'une page conforme (une page anormale a déjà son compteur)
            etat.noter_alertes(self._passe, page.type, reponse.adresse_finale, resultat.alertes)
        liens: list[tuple[str, str]] = []
        donnees: list[str] = []  # les adresses que la liste donne pour ses fiches (`hors_motif`)
        trouves: list[tuple[str, str]] = []  # tous les liens du site, `--sans` compris : gardés pour un 304
        hors_site, exclus = resultat.hors_site, 0  # l'extraction écarte déjà les liens hors de `hotes` et les compte
        par_hote: Counter[str] = Counter(resultat.hors_site_hotes)
        for lien in resultat.liens:
            if not correspond(_hote(lien.adresse), self._hotes):  # défense en profondeur : un lien passé autrement
                hors_site += 1
                par_hote[_hote(lien.adresse)] += 1
                continue
            trouves.append((lien.adresse, lien.type))
            if lien.type in self._sans:
                exclus += 1
            else:
                liens.append((lien.adresse, lien.type))
                if lien.hors_motif:
                    donnees.append(lien.adresse)
        etag, modifiee = _valider(reponse.entetes, "etag"), _valider(reponse.entetes, "last-modified")
        with etat.transaction():
            etat.terminer_page(
                page,
                etat="faite",
                statut=reponse.statut,
                decision="ok",
                quand=self._horodatage(),
                duree_chargement_ms=reponse.duree_ms,
                duree_totale_ms=total_ms(),
                enregistrements=resultat.enregistrements,
                liens=liens,
                ignores=self._ignores,
                plafonds=self._plafonds,
                hors_site=hors_site,
                exclus=exclus,
                etag=etag,
                last_modified=modifiee,
                octets=len(reponse.html.encode("utf-8")),
                profondeur_max=self.recette.bornes.profondeur,
            )
            etat.noter_hors_site_hotes(self._passe, par_hote)
            etat.marquer_donnees(self._passe, donnees, self._ignores)
            if etag or modifiee:  # sans validateur, la page ne sera jamais demandée conditionnellement
                etat.garder_liens(page.canon, trouves)
        self._deviner_la_suite(page, liens, resultat.suites_max)
        return "ok"

    # ── Cache conditionnel (ETag, Last-Modified) ────────────────────────
    def _conditionnel_de(
        self, page: Page, changement: bool | None
    ) -> tuple[dict[str, str] | None, tuple[str | None, str | None, int | None] | None]:
        """(en-têtes à envoyer, validateurs de la dernière lecture) pour relire `page` : `If-None-Match` avec son ETag,
        `If-Modified-Since` avec son Last-Modified. `(None, None)` : lecture ordinaire (mécanisme coupé par la recette
        ou `--sans-cache`, moteur qui ne sait pas, première passe ou `--tout-refaire`, page jamais lue ou sans
        validateur, sitemap qui dit qu'elle a changé, première page d'une récolte à porte d'entrée)."""
        if (
            not self.recette.conditionnel
            or self.options.sans_cache
            or not getattr(self.moteur, "accepte_conditionnel", False)
            or not self._incrementale
            or changement is True
            or (self._premiere_page and self.recette.porte_entree is not None)
        ):
            return None, None
        anciens = self._etat.validateurs(page.canon, self._base, self._passe)
        if anciens is None:
            return None, None
        etag, modifiee, _ = anciens
        entetes = {}
        if etag:
            entetes["If-None-Match"] = etag
        if modifiee:
            entetes["If-Modified-Since"] = modifiee
        return entetes, anciens

    def _page_non_modifiee(
        self,
        page: Page,
        reponse: Reponse,
        gardes: Sequence[tuple[str, str]],
        anciens: tuple[str | None, str | None, int | None],
        debut: float,
    ) -> Alerte | None:
        """Le serveur a répondu 304 : la page est lue avec succès (décision « ok », statut 304), ses enregistrements
        restent ceux déjà connus, et ses liens à suivre sont ceux de sa dernière lecture (`Etat.liens_gardes`),
        filtrés comme à la lecture (hôtes de la recette, `--sans`). Jamais une alerte : un 304 n'est pas un refus."""
        liens: list[tuple[str, str]] = []
        hors_site = exclus = 0
        par_hote: Counter[str] = Counter()
        for adresse, type_page in gardes:
            if not correspond(_hote(adresse), self._hotes):
                hors_site += 1
                par_hote[_hote(adresse)] += 1
            elif type_page in self._sans:
                exclus += 1
            else:
                liens.append((adresse, type_page))
        etag, modifiee, octets = anciens
        self._etat.terminer_page(
            page,
            etat="faite",
            statut=304,
            decision="ok",
            quand=self._horodatage(),
            duree_chargement_ms=reponse.duree_ms,
            duree_totale_ms=(self._horloge() - debut) * 1000,
            liens=liens,
            ignores=self._ignores,
            plafonds=self._plafonds,
            hors_site=hors_site,
            exclus=exclus,
            etag=_valider(reponse.entetes, "etag") or etag,  # un 304 peut renouveler le validateur
            last_modified=_valider(reponse.entetes, "last-modified") or modifiee,
            octets=octets,
            profondeur_max=self.recette.bornes.profondeur,
        )
        self._etat.noter_hors_site_hotes(self._passe, par_hote)
        return self._sentinelle.noter(page.type, "ok", page.adresse)

    def _corps_post_de(self, type_page: str, adresse: str) -> tuple[Any | None, str]:
        """Le corps JSON que la recette écrit pour l'API en POST de ce type de page, avec l'adresse à demander ; (None,
        adresse) pour une lecture en GET, comme toujours : jamais un POST deviné. Un moteur qui ne sait pas rappeler une
        API est refusé. Avec `post.variable`, la valeur du paramètre virtuel de l'adresse est écrite dans le corps, et
        ce paramètre est retiré de l'adresse demandée : le site ne le voit jamais."""
        post = self.recette.pages[type_page].post
        if post is None:
            return None, adresse
        if not getattr(self.moteur, "accepte_post", False):
            raise RefusParcours("post (API en POST JSON) demande le moteur http ou auto")
        variable = post.variable
        if variable is None:
            return post.corps, adresse
        morceaux = urlsplit(adresse)
        parametres = parse_qsl(morceaux.query, keep_blank_values=True)
        valeur = next((v for k, v in parametres if k == variable.parametre), None)
        if valeur is None:
            return post.corps, adresse  # première page : le corps de la recette, tel qu'écrit
        gardes = [(k, v) for k, v in parametres if k != variable.parametre]
        reelle = urlunsplit(morceaux._replace(query=urlencode(gardes), fragment=""))
        return corps_avec_valeur(post.corps, variable, valeur), reelle

    def _ouvrir_le_moteur(self) -> None:
        """Ouvre le moteur et lui dit les statuts de fin de la recette (sinon il les lirait comme un refus)."""
        self.moteur.ouvrir()
        regler = getattr(self.moteur, "regler_statuts_de_fin", None)
        if self._fins and regler is not None:
            regler(self._fins)

    def _refus_en_avance(self, reponse: Reponse) -> bool:
        """`_est_un_refus`, sauf pour un statut que la recette lit comme « plus de page » (`statuts_de_fin`)."""
        if reponse.statut in self._fins and not refus_explicite(reponse.statut, reponse.entetes, reponse.html):
            return False
        return _est_un_refus(reponse)

    def _entetes_de(self, type_page: str) -> dict[str, str]:
        """Les en-têtes de recette de ce type de page, valeurs prêtes à partir : les fixes telles qu'écrites, les
        relevés sur la page de départ (une lecture, avec robots.txt et cadence, une fois par passe). Vide sans
        `entetes`. Un moteur qui ne sait pas les envoyer, ou une source introuvable, arrête la passe avant toute page
        lue."""
        voulus = self.recette.pages[type_page].entetes
        if not voulus:
            return {}
        if type_page in self._entetes_passe:
            return self._entetes_passe[type_page]
        if not getattr(self.moteur, "accepte_entetes", False):
            raise RefusParcours("entetes (en-têtes de recette) demande le moteur http ou auto")
        resolus: dict[str, str] = {}
        pages: dict[str, Reponse] = {}
        for nom, contenu in voulus.items():
            if not isinstance(contenu, ReleveEntete):
                resolus[nom] = contenu
                continue
            depart = self._depart_des_entetes(contenu)
            if depart not in pages:
                pages[depart] = self._lire_la_page_de_depart(depart)
            lire_cookies = getattr(self.moteur, "cookies", None)
            valeur = relever(contenu, pages[depart].html, lire_cookies() if lire_cookies else [])
            if valeur is None or valeur_valide(valeur) is None:
                raise RefusParcours(
                    f"en-tête « {nom} » : introuvable sur la page de départ {depart} ({source_de(contenu)}) ; "
                    "la page a changé, ou la source est à refaire"
                )
            resolus[nom] = valeur
        self._entetes_passe[type_page] = resolus
        return resolus

    def _depart_des_entetes(self, releve: ReleveEntete) -> str:
        """L'adresse de la page où un en-tête se relève : celle que la recette donne, sinon le premier départ du type
        `page`, sinon le premier départ."""
        if releve.adresse is not None:
            return releve.adresse
        departs = [d for d in self.recette.depart if d.url is not None]
        voulus = [d for d in departs if releve.page is None or d.type == releve.page]
        if not voulus:
            raise RefusParcours(f"entetes : aucun départ de type « {releve.page} » où relever l'en-tête")
        return voulus[0].url or ""

    def _lire_la_page_de_depart(self, adresse: str) -> Reponse:
        """Lit la page de départ d'un jeton, comme toute page : périmètre, robots.txt, cadence. Une page déjà en
        mémoire (lue par le profil ou l'essai) ne repart pas vers le site."""
        if not self.options.ignorer_robots:
            robots = self._robots_de(adresse)
            if not robots.permis(_chemin_et_requete(adresse)):
                raise RefusParcours(f"en-tête relevé sur {adresse} : page interdite par robots.txt")
            crawl_delay = robots.crawl_delay
        else:
            crawl_delay = None
        en_memoire = getattr(self.moteur, "en_memoire", None)
        if not (en_memoire is not None and en_memoire(adresse)):
            self._cadence.attendre(crawl_delay, hote=_hote(adresse))
        reponse = self._lire(adresse)
        if reponse.statut is None or not 200 <= reponse.statut < 300:
            raise RefusParcours(f"en-tête relevé sur {adresse} : la page répond {reponse.statut}")
        return reponse

    def _lire(
        self,
        adresse: str,
        borne: int | None = None,
        conditionnel: Mapping[str, str] | None = None,
        corps_post: Any | None = None,
        entetes: Mapping[str, str] | None = None,
    ) -> Reponse:
        """Lit une page. Les redirections sont suivies une à une, chacune contrôlée AVANT d'être demandée. `borne` :
        lire le corps en octets bruts, jamais au-delà (fichier de sitemap : `Moteur.lire_borne`). `conditionnel` : les
        en-têtes `If-None-Match` / `If-Modified-Since` (le serveur peut répondre 304). `entetes` : les en-têtes de
        recette du type de page."""
        courante = adresse
        for saut in range(REDIRECTIONS_MAX + 1):
            reponse = self._lire_une(courante, borne, conditionnel, corps_post, entetes)
            if corps_post is not None and reponse.statut in REDIRECTIONS:
                return reponse  # une redirection d'un POST n'est pas suivie : la page est notée telle qu'elle est
            if reponse.statut not in REDIRECTIONS or not reponse.location:
                # Un navigateur suit lui-même les redirections : son adresse finale est la vraie. Si elle sort des hôtes
                # de la recette, c'est une redirection vers un autre hôte, même avec un statut 200.
                if reponse.adresse_finale:
                    morceaux = urlsplit(reponse.adresse_finale)
                    if morceaux.scheme not in ("http", "https") or not correspond(
                        _hote(reponse.adresse_finale), self._hotes
                    ):
                        hote = _hote(reponse.adresse_finale) or reponse.adresse_finale
                        raise _SautRefuse(Alerte("hors_site", f"redirection vers un autre hôte : {hote}", adresse))
                else:
                    reponse.adresse_finale = courante
                return reponse
            if saut == REDIRECTIONS_MAX:
                raise _SautRefuse(Alerte("hors_motif", f"plus de {REDIRECTIONS_MAX} redirections de suite", adresse))
            courante = self._autoriser_saut(urldefrag(urljoin(courante, reponse.location))[0], adresse)
        raise AssertionError("inatteignable")  # pragma: no cover

    def _autoriser_saut(self, cible: str, adresse: str) -> str:
        """Hôte dans la recette, puis robots.txt de l'origine ; le périmètre est vérifié par le moteur à la demande."""
        morceaux = urlsplit(cible)
        if morceaux.scheme not in ("http", "https") or not correspond(_hote(cible), self._hotes):
            hote = _hote(cible) or cible
            raise _SautRefuse(Alerte("hors_site", f"redirection vers un autre hôte : {hote}", adresse))
        if not self.options.ignorer_robots and not self._robots_de(cible).permis(_chemin_et_requete(cible)):
            raise _SautRefuse(None)
        return cible

    def _noter_debit(self, hote: str, reponse: Reponse, memoire: Producteur | None = None, avant: Any = None):
        """Note la réponse dans l'état de débit de l'hôte (statut, `Retry-After`, latence, verdict limite ou bloque),
        et la tentative dans la mémoire des sites (le même verdict : aucun jugement de plus)."""
        verdict = juger(reponse.statut, reponse.entetes, reponse.html)
        if reponse.statut in STATUTS_LIMITE or verdict.etat == "limite":
            self._reduire_le_plafond(hote)  # le site demande de ralentir : moitié moins de pages ensemble, gelé
        elif verdict.etat == "bloque" and not (
            reponse.statut in self._fins and not refus_explicite(reponse.statut, reponse.entetes, reponse.html)
        ):
            self._largeur = 1  # un refus n'est pas une limite de débit : une page à la fois, jusqu'à la fin de la passe
        if memoire is not None:
            memoire.apres(avant, verdict, reponse)
        return self._cadence.debit.noter(hote, reponse.statut, reponse.entetes, reponse.duree_ms / 1000, verdict.etat)

    def _reprendre_apres_limite(self, reponse: Reponse, penalite) -> bool:
        """Faut-il attendre l'échéance du serveur et relire ? Seulement pour un 429 ou 503 qui dit quand revenir
        (`Retry-After`), une attente raisonnable, un moteur qui ne retente pas lui-même (une seule couche possède les
        429) et qui n'est pas une identité qui revient (elle ne réessaie jamais : un 429 n'est pas relancé)."""
        return (
            penalite is not None
            and reponse.statut in STATUTS_LIMITE
            and any(str(k).lower() == "retry-after" for k in reponse.entetes)
            and not penalite.trop_longue
            and getattr(self.moteur, "identite", None) is None
            and not getattr(self.moteur, "reessaie_les_limites", False)
        )

    def _lire_une(
        self,
        adresse: str,
        borne: int | None = None,
        conditionnel: Mapping[str, str] | None = None,
        corps_post: Any | None = None,
        entetes: Mapping[str, str] | None = None,
    ) -> Reponse:
        """Une requête, avec 2 nouveaux essais (attente croissante) sur panne réseau, 500, 502 ou 504, et 2 sur un 429
        ou 503 qui porte `Retry-After` (attente : `max(Retry-After, base × 2^n)`, jamais avant l'échéance)."""
        essai = limites = 0
        hote = _hote(adresse)
        # Mémoire des sites : le moteur `auto` note lui-même chaque cran essayé ; pour les autres, le parcours note
        # chaque requête ici. Ses appels ne lèvent jamais ; ils sont HORS du `try` des nouveaux essais (une panne de la
        # mémoire n'est jamais prise pour une panne réseau).
        memoire = None if getattr(self.moteur, "note_sa_memoire", False) else self._memoire
        while True:
            avant = memoire.avant(adresse, self._cran_memoire) if memoire is not None else None
            try:
                prelue = self._prelues.pop(adresse, None) if essai == 0 and limites == 0 else None
                # l'époque du plafond quand cette lecture a été lancée (une lecture sans avance : l'époque présente)
                self._epoque_de_la_lecture = (
                    self._epoques.pop(adresse, self._epoque) if prelue is not None else self._epoque
                )
                reponse = prelue.result() if prelue is not None else None  # lancée en avance (concurrence)
                if reponse is not None:
                    pass  # seule sa première tentative ; une lecture qui n'est pas partie (None) se fait ci-dessous
                elif corps_post is not None:
                    reponse = self.moteur.lire(adresse, corps_post=corps_post)
                elif borne is not None:
                    reponse = self.moteur.lire_borne(adresse, borne)
                elif entetes:
                    reponse = self.moteur.lire(adresse, conditionnel, entetes=entetes)
                elif conditionnel:
                    reponse = self.moteur.lire(adresse, conditionnel)
                else:
                    reponse = self.moteur.lire(adresse)
            except (DestinationRefusee, IdentiteRefusee, RefusParcours):
                raise  # un refus (adresse, identité, moteur absent) n'est pas une panne réseau : on ne le rejoue pas
            except Exception:
                if memoire is not None:
                    memoire.apres(avant, None, None)
                if essai >= NOUVEAUX_ESSAIS or self._identite_tombee() is not None:
                    raise  # une identité tombée (bannie, retirée) ne redemande aucune page, même pour un nouvel essai
            except BaseException:
                if memoire is not None:
                    memoire.interrompue(avant)  # Ctrl-C pendant la requête : tentative sans issue
                raise
            else:
                if getattr(self.moteur, "note_son_debit", False):
                    penalite = self.moteur.derniere_penalite  # le moteur `auto` a déjà noté chacune de ses requêtes
                else:
                    penalite = self._noter_debit(hote, reponse, memoire, avant)
                if self._refus_recu.is_set() and self._refus_en_avance(reponse):
                    self._refus_recu.clear()  # refus examiné (débit noté) : la barrière des lectures anticipées tombe
                if limites < NOUVEAUX_ESSAIS and self._reprendre_apres_limite(reponse, penalite):
                    limites += 1
                    self._cadence.debit.attendre(hote, self._dormir)
                    continue
                if reponse.statut not in STATUTS_A_RETENTER or essai >= NOUVEAUX_ESSAIS:
                    return reponse
            self._dormir(min(0.5 * 2**essai, 8.0) + self._alea.uniform(0, 0.3))
            essai += 1

    # ── Fin de passe ────────────────────────────────────────────────────
    def _progression(self, lues: int) -> None:
        c = self._etat.compteurs(self._passe)
        enregistrements = ", ".join(f"{n} {nom}" for nom, n in self._etat.nb_enregistrements().items()) or "0"
        alertes = self._etat.alertes_lecture(self._passe, 0)["total"]
        self._ecran(
            f"  pages lues {lues} · {enregistrements} · échecs {c['echecs']} · à faire {c['a_faire']}"
            f" · alertes de lecture {alertes}"
        )

    def _conclure(self, etat: Etat, passe: int, statut: str, arret: dict[str, Any] | None) -> Bilan:
        c = etat.compteurs(passe)
        enregistrements = etat.nb_enregistrements()
        duree = self._horloge() - self._debut
        if self._cloture_partagee:  # récolte partagée : la durée de la passe, pas celle d'une visite (ou de la clôture)
            duree = max(duree, _secondes(etat.passe(passe)["debut"], self._horodatage()))
        dossier_passe = self.dossier / f"passe-{passe:03d}"
        resume = self._resume(etat, passe, statut, arret)
        resume["fichiers"] = self._exporter(etat, dossier_passe, passe, resume)
        resume["csv"] = FORMAT_CSV
        self._ecrire_sorties(dossier_passe, resume)
        par_type = ", ".join(f"{n} {t}" for t, n in etat.faites_par_type(passe).items())
        lignes = ", ".join(f"{n} {nom}" for nom, n in enregistrements.items()) or "aucun enregistrement"
        if statut == "terminee":
            self._ecran(
                f"Terminée : {c['faites']} page{'s' if c['faites'] > 1 else ''} ({par_type}), {lignes}, "
                f"{c['echecs']} échec(s)"
                + (
                    " de lecture (voir echecs.jsonl"
                    + (f" ; {c['fins']} fin(s) déclarée(s) à part" if c["fins"] else "")
                    + ")"
                    if c["echecs"]
                    else ""
                )
                + f", {c['relocalisations']} relocalisation(s), {c['interdites_robots']} interdite(s) par robots.txt, "
                f"durée {duree:.1f} s"
            )
        elif statut == "limitee":
            limite = self._pages_max()
            if self.recette.bornes.pages_max == limite:  # la limite est celle de la recette : seule elle la lève
                relancer = self._commande_reprendre("--recette-modifiee")
                suite = f"relever `bornes.pages_max` dans la recette, puis `{relancer}`"
            else:
                suite = (
                    f"`{self._commande_reprendre()}` (sans limite) "
                    f"ou `{self._commande_reprendre('--pages-max <N>')}` (N pages de plus)"
                )
            self._ecran(
                f"Limite atteinte ({limite} pages lues, échecs compris) : {pages_faites(c['faites'])}, {lignes}, "
                f"{c['a_faire']} à faire. Suite : {suite}"
            )
        elif statut == "arretee" and arret and arret.get("signe") == "identites":  # récolte partagée
            self._ecran(f"ARRÊT : {arret['detail']}. État gardé : {pages_faites(c['faites'])}, {c['a_faire']} à faire.")
            relancer = self._commande_reprendre("--identites <nouvelles>")
            self._ecran(f"Suite : `{relancer}` (une identité bannie ne resservira jamais)")
        elif statut == "arretee" and arret:
            self._ecran(f"ARRÊT : signe d'alerte ({arret['detail']}) sur {arret['adresse']} à {arret['quand']}.")
            self._ecran(f"Aucun nouvel essai. État gardé : {pages_faites(c['faites'])}, {c['a_faire']} à faire.")
            self._ecran(f"Reprise conseillée après {ATTENTE_APRES_ALERTE_S // 3600} h : {self._commande_reprendre()}")
        incr = resume["incrementale"]
        if incr["active"]:
            self._ecran(
                f"Incrémental : {incr['pages_relues']} page(s) relue(s), {incr['pages_evitees']} évitée(s) "
                f"dont {incr['pages_inchangees']} inchangée(s) (lastmod), "
                f"{incr['pages_non_modifiees']} page(s) non modifiée(s) (304, ~{incr['octets_evites']} octets évités), "
                f"{incr['pages_nouvelles']} page(s) neuve(s) · {incr['nouveautes']} nouveauté(s), "
                f"{incr['modifies']} modifié(s)"
            )
        for ligne in lignes_alertes(resume["alertes_lecture"]):
            self._ecran(ligne)
        for ligne in lignes_hors_site(resume["hors_site_hotes"]):
            self._ecran(ligne)
        self._ecran(f"Données : {dossier_passe}")
        code = {"terminee": 0, "limitee": 0, "arretee": 3}.get(statut, 1)
        if code == 0 and (resume.get("qualite") or {}).get("verdict") == qualite.BLOQUE:
            code = 1  # des données non écrites par le contrôle de qualité : jamais un succès silencieux
        if code == 0 and self.options.strict and c["echecs"]:
            code = 1  # `--strict` : une page attendue qui n'a rien rendu n'est pas un succès
        return Bilan(code, statut, passe, arret, resume, dossier_passe)

    def _resume(self, etat: Etat, passe: int, statut: str, arret: dict[str, Any] | None) -> dict[str, Any]:
        # un robots.txt par hôte lu : ceux des sous-domaines lus après le départ sont gardés aussi
        if self._robots_resume:
            etat.enregistrer_robots(passe, {**(etat.passe(passe)["robots"] or {}), **self._robots_resume})
        ligne = etat.passe(passe)
        c = etat.compteurs(passe)
        origines = ligne["robots"] or {}
        premiere = next(iter(origines.values()), None)
        resume: dict[str, Any] = {
            "recette": self.recette.nom,
            "recette_empreinte": ligne["empreinte"],
            "passe": passe,
            "statut": statut,
            "debut": ligne["debut"],
            "fin": ligne["fin"],
            "moteur": ligne["moteur"],
            "autorisation": self.recette.autorisation or "aucune (hôtes locaux)",
            "godmode": self.options.godmode,
            "strict": self.options.strict,
            "robots": premiere,
            "tranche": self.options.tranche,
            "bornes": {"pages_max": self._pages_max(), "par_type": self.recette.bornes.par_type},
            "sans": list(self.options.sans),
            "pages": {
                "faites": c["faites"],
                "echecs": c["echecs"],
                "fins": c["fins"],
                "interdites_robots": c["interdites_robots"],
                "hors_site": c["hors_site"],
                "anormales": c["anormales"],
                "introuvables": c["introuvables"],
                "liens_exclus": c["liens_exclus"],
                "evitees": c["evitees"],
                "a_faire": c["a_faire"],
                "par_type": etat.faites_par_type(passe),
            },
            "enregistrements": etat.nb_enregistrements(),
            "incrementale": self._bilan_incremental(etat, passe, c["lues"]),
            "relocalisations": c["relocalisations"],
            "defis": {
                **{
                    "resoudre": self.reglage_defis.resoudre,
                    "intervention_humaine": self.reglage_defis.humain,
                    "attente_humain_s": self.reglage_defis.attente_humain_s,
                },
                "pauses_humaines": list(self._pauses_humaines),
            },
            "porte_entree": self._porte,
            "porte_repassages": self._bilan_repassages(),
            "debit": self._cadence.debit.bilan(),
            "alertes_lecture": etat.alertes_lecture(passe),
            "hotes": list(self.recette.hotes),
            "hotes_en_plus": list(self.options.hotes_en_plus),
            "hors_site_hotes": etat.hors_site_par_hote(passe),
            "arret": arret,
            # Ce que CE lancement a demandé (une visite d'une récolte qui dure) : pages de la passe lues (échecs
            # compris), échecs, relectures de la lecture humaine. Passe neuve : les compteurs de la passe.
            "lancement": {
                "pages": c["lues"] - self._lues_debut,
                "echecs": c["echecs"] - self._echecs_debut,
                "relectures": len(self._relectures),
            },
        }
        resume["memoire"] = {
            "active": self.options.memoire,
            "sensible": self.options.sensible,
            "cerveau": self.regles_actives,
            "multiplicateur_rythme_max": self._multiplicateur_max,
        }
        bilan_escalade = getattr(self.moteur, "bilan_escalade", None)
        if bilan_escalade is not None:  # moteur `auto` : le cran atteint, les montées et leur motif
            resume["escalade"] = bilan_escalade()
        chargements = getattr(self.moteur, "chargements", None)
        if chargements:  # moteur `navigateur` : ce que le défilement ou le bouton « voir plus » a chargé, page par page
            resume["chargements"] = list(chargements)
        if self._plan is not None:
            resume["lecture_humaine"] = {
                "relectures": len(self._relectures),
                "pages": self._relectures,
                "attente_s": round(self._pause_totale, 1),
            }
        sitemaps = [e["detail"] for e in etat.evenements(passe) if e["genre"] == "sitemap"]
        if sitemaps:  # départs par sitemap : fichiers lus, adresses trouvées, écartées, mises en file
            resume["sitemaps"] = {"requetes": sum(d["requetes"] for d in sitemaps), "departs": sitemaps}
        if len(origines) > 1:
            resume["robots_origines"] = origines
        if (ligne["options"] or {}).get("partagee"):  # récolte partagée : chaque identité, son état et ses pages
            from .gestionnaire import decrire_identites  # le gestionnaire importe ce module

            resume.update(decrire_identites(etat, passe, ligne["options"]))  # `identites` et `renouvellement`
        return resume

    def _bilan_incremental(self, etat: Etat, passe: int, lues: int) -> dict[str, Any]:
        """Ce que la passe a relu, évité, trouvé de neuf ou de changé (`active` : la passe s'appuie sur les
        précédentes ; faux à la première passe et avec --tout-refaire)."""
        relues = etat.pages_relues(passe, self._base)
        nouveautes = etat.nouveautes(passe)
        non_modifiees, octets_evites = etat.pages_non_modifiees(passe)
        return {
            "active": self._incrementale,
            "pages_relues": relues,
            "pages_evitees": etat.compteurs(passe)["evitees"],
            "pages_inchangees": etat.compteurs(passe)["inchangees"],
            "pages_non_modifiees": non_modifiees,  # le serveur a répondu 304 : rien n'a été retéléchargé
            "octets_evites": octets_evites,  # taille de leur dernière lecture (estimation)
            "pages_nouvelles": lues - relues,
            "nouveautes": sum(1 for n in nouveautes if n["_changement"] == "nouveau"),
            "modifies": sum(1 for n in nouveautes if n["_changement"] == "modifie"),
        }

    def _exporter(self, etat: Etat, dossier_passe: Path, passe: int, resume: dict[str, Any]) -> list[str]:
        """Contrôle de qualité (`qualite.py`) puis exports. `rapport.md` et `qualite.csv` sont toujours écrits. Verdict
        BLOQUÉ : les fichiers de données ne sont pas écrits (elles restent dans l'état, reprenables). Sinon, les lignes
        retenues (doublons retirés, valeurs douteuses mises de côté) sont écrites. `resume["qualite"]` : le verdict et
        les chiffres."""
        specs = qualite.specs_de_recette(self.recette)
        niveaux = niveaux_par_collection(self.recette)
        collections: dict[str, list[dict[str, Any]]] = {}
        attente: set[tuple[str, str]] = set()
        for nom in etat.collections():
            if nom not in specs:
                continue
            if nom in niveaux:  # liste puis fiche : une ligne dont la fiche reste à lire n'est ni écrite ni jugée
                collections[nom], cles = etat.separer_en_attente(nom, niveaux[nom], passe, self._ignores)
                attente |= {(nom, cle) for cle in cles}
            else:
                collections[nom] = etat.enregistrements(nom)
        controle = qualite.controler(
            collections,
            specs,
            hotes=tuple(self.recette.hotes),
            precedent=qualite.volumes_precedents(self.dossier, passe),
            echecs=etat.echecs_lecture(passe),
        )
        controle.en_attente = {nom: sum(1 for c, _ in attente if c == nom) for nom in sorted({c for c, _ in attente})}
        resume["qualite"] = controle.resume()
        if controle.en_attente:
            resume["en_attente"] = controle.en_attente
        fichiers = qualite.ecrire_rapport(controle, dossier_passe, self.recette.nom, passe)
        fichiers += qualite.ecrire_echecs(controle, dossier_passe)  # la trace des pages qui n'ont rien rendu
        if controle.verdict == qualite.BLOQUE:
            self._ecran(f"Qualité : BLOQUÉ, données non écrites ({'; '.join(controle.bloquants)}). Voir rapport.md.")
            return sorted(fichiers)
        if controle.alertes:
            self._ecran(f"Qualité : {controle.verdict} ({len(controle.alertes)} avertissement(s)). Voir rapport.md.")
        if controle.en_attente:
            self._ecran(f"{controle.phrase_en_attente()} (`reprendre` les lit) : leurs lignes ne sont pas écrites.")
        return sorted(fichiers + ecrire_exports(etat, dossier_passe, passe, controle.retenues, attente))

    def _ecrire_sorties(self, dossier_passe: Path, resume: Mapping[str, Any]) -> None:
        dossier_passe.mkdir(parents=True, exist_ok=True)
        (dossier_passe / "resume.json").write_text(
            json.dumps(resume, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )


@dataclass
class Essai:
    """Une page lue pour voir : rien n'est écrit, aucune file."""

    adresse: str
    type: str
    statut: int | None
    adresse_finale: str
    resultat: Resultat | None  # None : statut hors 2xx, rien n'a été lu


def type_de_page(recette: Recette, adresse: str) -> str:
    """Le premier type de page dont le motif `url` correspond à l'adresse."""
    cible = chemin_et_parametres(adresse, recette.parametres_ignores)
    for nom, page in recette.pages.items():
        if re.search(page.url, cible):  # regex-recette
            return nom
    raise RefusParcours(
        f"aucun type de page de la recette « {recette.nom} » ne correspond à {cible} (`--type` pour en imposer un)"
    )


def lecteur_de_recette(
    recette: Recette,
    *,
    cafile: str | Path | None = None,
    proxy: str | None = None,
    user_agent: str | None = None,
    sans_cache: bool = False,
    alerte: Callable[[str], None] | None = None,
    session: Callable[[], Any] | None = None,
    compteur: Any | None = None,
) -> LecteurRobots:
    """Le lecteur de robots.txt d'une recette : ses hôtes, son en-tête `User-Agent` (`user_agent`, sinon
    `robots.user_agent`, sinon celui de httpx), son cache (`robots.cache_h`) et sa sortie (`proxy`, sinon
    `robots.proxy`, sinon direct). Le seul moyen de lire un robots.txt hors du parcours. `session` : la session de la
    commande, pour lire sur la même connexion que les pages (sans proxy). `cafile` : le magasin de CA de la
    vérification TLS (sinon `cafile` de la recette, sinon `WISP_CAFILE`, sinon celui du venv) ; la vérification
    n'est jamais coupée (voir `magasins.py`)."""
    r = recette.robots
    return LecteurRobots(
        recette.hotes,
        charger().hotes_autorises,
        agent=r.agent,
        user_agent=user_agent or r.user_agent,
        proxy=proxy or r.proxy,
        cache_h=r.cache_h,
        sans_cache=sans_cache,
        cafile=cafile or recette.cafile,
        alerte=alerte,
        session=session,
        compteur=compteur,
    )


def essayer(
    recette: Recette,
    moteur: Moteur | None,
    adresse: str,
    *,
    type_page: str | None = None,
    tranche: Mapping[str, str] | None = None,
    respecter_robots: bool = False,
    html: str | None = None,
    lecteur_robots: LecteurRobots | None = None,
) -> Essai:
    """Lit UNE page (par le moteur, ou le `html` donné) et rend ce que la recette y trouve. N'écrit rien."""
    type_page = type_page or type_de_page(recette, adresse)
    if type_page not in recette.pages:
        raise RefusParcours(f"type de page inconnu : « {type_page} » (connus : {', '.join(recette.pages)})")
    if html is not None:
        return Essai(adresse, type_page, None, adresse, extraire(recette, html, adresse, type_page, tranche))
    assert moteur is not None
    if respecter_robots or recette.robots.respecter:  # lu par le lecteur à part, avant que le moteur ne s'ouvre
        lecteur = lecteur_robots or lecteur_de_recette(recette)
        robots = lecteur.lire(adresse).robots(recette.robots.agent)
        if robots.etat == "non lu":  # une page à la place du fichier : rien n'est lu, donc rien n'est permis
            raise RefusParcours(f"{phrase_non_lu(robots.statut)} : {adresse} (sans `--robots`, robots.txt est ignoré)")
        if robots.etat == "inaccessible" or not robots.permis(_chemin_et_requete(adresse)):
            raise RefusParcours(
                f"robots.txt ne permet pas cette page : {adresse} (sans `--robots`, robots.txt est ignoré)"
            )
    moteur.ouvrir()
    try:
        reponse = moteur.lire(adresse)
    finally:
        moteur.fermer()
    if reponse.statut is None or not 200 <= reponse.statut < 300:
        return Essai(adresse, type_page, reponse.statut, reponse.adresse_finale, None)
    resultat = extraire(recette, reponse.html, reponse.adresse_finale, type_page, tranche)
    return Essai(adresse, type_page, reponse.statut, reponse.adresse_finale, resultat)


__all__ = [
    "Bilan",
    "Essai",
    "Moteur",
    "MoteurDriver",
    "Options",
    "Parcours",
    "RefusParcours",
    "Verrou",
    "canonique",
    "essayer",
    "lignes_alertes",
    "nettoyer",
    "pages_faites",
    "type_de_page",
]
