"""Les options d'une passe (`Options`), son bilan (`Bilan`) et les fonctions qui les servent : réglage de
robots.txt d'une passe gardée, pages faites, alertes de lecture, nettoyage d'un texte, refus explicite que
la sentinelle ne juge pas.
"""

from __future__ import annotations

import hashlib
import logging
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from ..blocage import juger
from ..etat import Etat
from ..gardes import refus_explicite
from ..lecture import LectureHumaine
from ..proxy_identite import ProxyInvalide
from ..recettes import (
    SITEMAP_ROBOTS,
    Depart,
)
from ..reglage_defis import ReglageDefis
from ..rythme import STATUTS_LIMITE
from ..sentinelle import Alerte, detecter_defi
from ..sources import BudgetVolume, SourceCandidate
from ._base import RefusParcours, Reponse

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
    # passe, pour
    # qu'une reprise garde le même périmètre.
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
    # Multi-source (`recettes.Recette.sources`, `wisp.multisource`) : le budget de volume par hôte, partagé par les
    # sources (`sources.BudgetVolume`) — chaque page demandée y est comptée (`enregistrer`), et avant la page suivante
    # `sources.choisir_source` décide : la source à son seuil arrête la passe (`statut` « budget ») au lieu
    # d'insister. `sources_ordre` : les sources candidates **depuis celle de cette passe** (dans l'ordre de
    # `sources.selectionner`, la première étant la source courante : la bascule vise la suivante), `source_courante` :
    # le nom de la source que cette passe récolte. None et vides (défaut) : rien ne change.
    budget: BudgetVolume | None = None
    sources_ordre: tuple[SourceCandidate, ...] = ()
    source_courante: str | None = None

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
    from ..identite import lire_proxy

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
